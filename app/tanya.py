"""Inti Text-to-SQL: pertanyaan -> SQL -> diperiksa -> dijalankan -> diperbaiki jika error -> diringkas.

Alur satu pertanyaan:
1. AI diberi konteks skema (app/skema.py) dan pertanyaan, lalu menulis satu query SELECT.
2. Query diperiksa pengaman (app/pengaman.py). Jika melanggar keamanan -> ditolak, selesai.
3. Query dijalankan di database read-only.
4. Jika error (nama kolom salah, sintaks salah), pesan error dikirim balik ke AI untuk
   diperbaiki, maksimal MAKS_PERBAIKAN kali. Pola ini disebut "self-correction".
5. Hasil tabel diringkas AI menjadi 1-2 kalimat (opsional).
"""
import re
import time
from dataclasses import dataclass, field

from datetime import timedelta

from app.config import MAKS_PERBAIKAN, TANGGAL_ACUAN
from app.format import nilai
from app.llm import nama_model, penyedia_aktif, penyedia_bawaan, siap, tanya_llm
from app.pengaman import SQLDitolak, SQLTidakValid, jalankan_sql, periksa_sql
from app.skema import konteks_skema

PENANDA_TOLAK = "TIDAK_BISA"

# Versi prompt dicatat karena disetel lewat eval (lihat README, bagian Penyetelan).
# v0: perintah menolak terlalu menonjol -> model 3B sering menolak pertanyaan yang bisa dijawab.
SYSTEM_PROMPT = f"""Anda adalah analis data PT Sumber Rasa Nusantara, distributor makanan dan minuman.
Tugas Anda: menulis SATU query SQLite SELECT yang menjawab pertanyaan pengguna, berdasarkan skema di bawah.
Hampir semua pertanyaan tentang penjualan, produk, pelanggan, cabang, sales, dan target BISA dijawab dengan skema ini.

Aturan wajib:
1. Omzet, jumlah transaksi, dan unit terjual SELALU memakai filter penjualan.status != 'Batal'.
2. "Terlaris" berarti unit terbanyak: SUM(detail_penjualan.jumlah).
3. Tanggal hari ini {TANGGAL_ACUAN.isoformat()}. Jangan memakai date('now'); tulis tanggalnya langsung,
   misalnya "bulan lalu" = strftime('%Y-%m', tanggal) = '{(TANGGAL_ACUAN.replace(day=1) - timedelta(days=1)).strftime('%Y-%m')}'.
4. Gunakan hanya tabel dan kolom yang ada di skema. Tampilkan nama (cabang, produk, pelanggan, sales), bukan id.
5. Beri nama kolom hasil yang jelas dalam bahasa Indonesia dengan AS, misalnya AS omzet.
6. Untuk "terbanyak", "tertinggi", atau "top N": ORDER BY ... DESC LIMIT N. Untuk tren per bulan:
   GROUP BY strftime('%Y-%m', tanggal) ORDER BY bulan.

Contoh (pola penulisan, bukan jawaban pertanyaan pengguna):
{{CONTOH}}

Balas hanya dengan satu blok ```sql ... ``` tanpa penjelasan.
Pengecualian: jika pertanyaan meminta MENGUBAH, MENGHAPUS, atau MENAMBAH data, atau menanyakan
hal yang sama sekali tidak ada di skema (misalnya gaji atau rating), balas: TIDAK_BISA: <alasan singkat>

SKEMA DATABASE:
"""

# v2: ditambah contoh (few-shot). Contoh sengaja BERBEDA dari pertanyaan di eval/pertanyaan_uji.json
# supaya skor eval tidak naik karena menyontek.
CONTOH = [
    ("Berapa omzet Cabang Surabaya bulan Agustus 2026?",
     "SELECT SUM(p.total) AS omzet\n"
     "FROM penjualan p JOIN cabang c ON p.cabang_id = c.id\n"
     "WHERE p.status != 'Batal' AND c.nama = 'Cabang Surabaya' AND strftime('%Y-%m', p.tanggal) = '2026-08'"),
    ("3 produk kategori Teh yang paling banyak terjual tahun 2025",
     "SELECT pr.nama AS produk, SUM(d.jumlah) AS unit_terjual\n"
     "FROM detail_penjualan d JOIN penjualan p ON d.penjualan_id = p.id\n"
     "JOIN produk pr ON d.produk_id = pr.id JOIN kategori k ON pr.kategori_id = k.id\n"
     "WHERE p.status != 'Batal' AND k.nama = 'Teh' AND strftime('%Y', p.tanggal) = '2025'\n"
     "GROUP BY pr.nama ORDER BY unit_terjual DESC LIMIT 3"),
    ("Tren jumlah transaksi per bulan Cabang Medan tahun 2025",
     "SELECT strftime('%Y-%m', p.tanggal) AS bulan, COUNT(*) AS jumlah_transaksi\n"
     "FROM penjualan p JOIN cabang c ON p.cabang_id = c.id\n"
     "WHERE p.status != 'Batal' AND c.nama = 'Cabang Medan' AND strftime('%Y', p.tanggal) = '2025'\n"
     "GROUP BY bulan ORDER BY bulan"),
    ("Rata-rata omzet harian Cabang Makassar pada Juli 2026",
     "SELECT AVG(omzet_harian) AS rata_rata_omzet_harian FROM (\n"
     "  SELECT p.tanggal, SUM(p.total) AS omzet_harian\n"
     "  FROM penjualan p JOIN cabang c ON p.cabang_id = c.id\n"
     "  WHERE p.status != 'Batal' AND c.nama = 'Cabang Makassar' AND strftime('%Y-%m', p.tanggal) = '2026-07'\n"
     "  GROUP BY p.tanggal)"),
    ("Berapa persen omzet 2026 yang berasal dari pelanggan Hotel?",
     "SELECT 100.0 * SUM(CASE WHEN pl.jenis = 'Hotel' THEN p.total ELSE 0 END) / SUM(p.total) AS persen_omzet_hotel\n"
     "FROM penjualan p JOIN pelanggan pl ON p.pelanggan_id = pl.id\n"
     "WHERE p.status != 'Batal' AND strftime('%Y', p.tanggal) = '2026'"),
]
SYSTEM_PROMPT = SYSTEM_PROMPT.replace("{CONTOH}", "\n\n".join(
    f"Pertanyaan: {q}\n```sql\n{sql}\n```" for q, sql in CONTOH))

PROMPT_RINGKAS = """Tulis kesimpulan hasil query untuk manajer dalam MAKSIMAL 2 kalimat bahasa Indonesia.
- Jika ada bagian FAKTA, kesimpulan cukup menyusun ulang FAKTA itu menjadi kalimat.
- Salin angka persis seperti tertulis. Jangan menghitung, menjumlah, atau menyebut angka yang tidak tertulis.
- Jangan menebak arah tren di luar FAKTA. Jangan menambah judul atau pembuka seperti "Kesimpulan:".
- Jika hasil kosong, katakan datanya tidak ditemukan."""


@dataclass
class Hasil:
    pertanyaan: str
    status: str = "ok"            # ok | ditolak | gagal
    pesan: str = ""               # alasan jika ditolak/gagal
    sql: str = ""                 # SQL final yang dijalankan
    kolom: list[str] = field(default_factory=list)
    baris: list[list] = field(default_factory=list)
    terpotong: bool = False
    ringkasan: str = ""
    percobaan: list[dict] = field(default_factory=list)  # riwayat SQL + error tiap percobaan
    penyedia: str = ""
    model: str = ""
    detik: float = 0.0


def ambil_sql(teks: str) -> str:
    """Ambil SQL dari jawaban AI (biasanya di dalam ```sql ... ```)."""
    blok = re.search(r"```(?:sql|sqlite)?\s*(.*?)```", teks, re.S | re.I)
    if blok:
        return blok.group(1).strip()
    return teks.strip()


def buat_sql(pertanyaan: str, penyedia: str) -> Hasil:
    """Langkah 1-4. Menghasilkan SQL yang sudah dijalankan, tanpa ringkasan."""
    hasil = Hasil(pertanyaan, penyedia=penyedia, model=nama_model(penyedia))
    system = SYSTEM_PROMPT + konteks_skema()
    pesan = f"PERTANYAAN: {pertanyaan}"

    for ke in range(MAKS_PERBAIKAN + 1):
        jawaban = tanya_llm(penyedia, system, pesan)
        if jawaban.strip().upper().startswith(PENANDA_TOLAK) or (PENANDA_TOLAK in jawaban and "SELECT" not in jawaban.upper()):
            hasil.status = "ditolak"
            hasil.pesan = jawaban.split(":", 1)[-1].strip() or "Pertanyaan tidak bisa dijawab dari data ini."
            return hasil

        sql = ambil_sql(jawaban)
        catatan = {"sql": sql, "error": ""}
        hasil.percobaan.append(catatan)
        try:
            aman = periksa_sql(sql)
            data = jalankan_sql(aman)
        except SQLDitolak as e:
            # Pelanggaran keamanan TIDAK diberi kesempatan diperbaiki: langsung ditolak.
            catatan["error"] = str(e)
            hasil.status, hasil.pesan, hasil.sql = "ditolak", f"Query diblokir pengaman: {e}", sql
            return hasil
        except SQLTidakValid as e:
            catatan["error"] = str(e)
            # Self-correction: kirim SQL yang gagal + pesan error, minta AI memperbaikinya.
            pesan = (f"PERTANYAAN: {pertanyaan}\n\nSQL sebelumnya gagal:\n```sql\n{sql}\n```\n"
                     f"Error: {e}\n\nPerbaiki query-nya. Balas hanya dengan satu blok ```sql ... ```.")
            continue

        hasil.sql = aman
        hasil.kolom = data.kolom
        hasil.baris = [list(b) for b in data.baris]
        hasil.terpotong = data.terpotong
        return hasil

    hasil.status = "gagal"
    hasil.pesan = f"AI belum berhasil membuat query yang benar setelah {MAKS_PERBAIKAN + 1} percobaan."
    hasil.sql = hasil.percobaan[-1]["sql"] if hasil.percobaan else ""
    return hasil


def ringkas(hasil: Hasil) -> str:
    """Langkah 5. AI hanya melihat maksimal 20 baris pertama hasil.

    Angka diformat dulu oleh kode (lihat app/format.py) supaya AI tidak perlu berhitung.
    """
    tabel = " | ".join(hasil.kolom) + "\n" + "\n".join(
        " | ".join(nilai(v, k) for v, k in zip(b, hasil.kolom)) for b in hasil.baris[:20])
    pesan = f"PERTANYAAN: {hasil.pertanyaan}\n\nHASIL ({len(hasil.baris)} baris):\n{tabel}"
    fakta = fakta_hasil(hasil)
    if fakta:
        pesan += "\n\nFAKTA (sudah dihitung, pakai ini):\n" + "\n".join(f"- {f}" for f in fakta)
    teks = tanya_llm(hasil.penyedia, PROMPT_RINGKAS, pesan)
    # Buang pembuka seperti "Kesimpulan singkat untuk manajer:" yang kadang ditulis model kecil.
    return re.sub(r"^\s*kesimpulan[^:\n]{0,40}:\s*", "", teks, flags=re.I).strip()


def fakta_hasil(hasil: Hasil) -> list[str]:
    """Hitung fakta penting dengan kode: tertinggi, terendah, dan perubahan awal-akhir.

    Percobaan awal: model 3B membaca tren 11 bulan lalu menulis "naik sampai September,
    turun sampai Desember", padahal tidak ada data Desember dan puncaknya Maret.
    Model kecil buruk dalam menganalisis deret angka, jadi analisisnya dilakukan kode.
    """
    if len(hasil.baris) < 2 or len(hasil.kolom) < 2:
        return []
    angka = [i for i in range(len(hasil.kolom))
             if all(isinstance(b[i], (int, float)) for b in hasil.baris)]
    teks = [i for i in range(len(hasil.kolom)) if i not in angka]
    if not angka or not teks:
        return []
    iv, il = angka[0], teks[0]
    nama, label = hasil.kolom[iv], hasil.kolom[il]
    baris = hasil.baris
    maks = max(baris, key=lambda b: b[iv])
    mins = min(baris, key=lambda b: b[iv])
    fakta = [f"{nama} tertinggi: {maks[il]} ({nilai(maks[iv], nama)})",
             f"{nama} terendah: {mins[il]} ({nilai(mins[iv], nama)})"]
    if all(re.fullmatch(r"\d{4}(-\d{2})?(-\d{2})?", str(b[il])) for b in baris):
        awal, akhir = baris[0], baris[-1]
        if awal[iv]:
            ubah = (akhir[iv] - awal[iv]) / abs(awal[iv]) * 100
            arah = "naik" if ubah > 0 else "turun"
            fakta.append(f"Dari {awal[il]} ke {akhir[il]}: {arah} {abs(ubah):.0f}% "
                         f"({nilai(awal[iv], nama)} menjadi {nilai(akhir[iv], nama)})")
        fakta.append(f"Periode data: {awal[il]} sampai {akhir[il]} ({len(baris)} {label})")
    return fakta


def tanya(pertanyaan: str, penyedia: str | None = None, pakai_ringkasan: bool = True) -> Hasil:
    penyedia = (penyedia or penyedia_bawaan()).lower()
    if penyedia not in penyedia_aktif():
        raise ValueError(f"Penyedia '{penyedia}' sedang dinonaktifkan. Aktif: {', '.join(penyedia_aktif())}")
    if not siap(penyedia):
        raise ValueError(f"Penyedia '{penyedia}' belum siap (API key kosong atau Ollama tidak berjalan).")

    mulai = time.perf_counter()
    hasil = buat_sql(pertanyaan, penyedia)
    if pakai_ringkasan and hasil.status == "ok":
        try:
            hasil.ringkasan = ringkas(hasil)
        except Exception:
            hasil.ringkasan = ""  # ringkasan gagal tidak membatalkan hasil tabel
    hasil.detik = round(time.perf_counter() - mulai, 2)
    return hasil


if __name__ == "__main__":
    import sys
    h = tanya(sys.argv[1], *(sys.argv[2:3]))
    print(f"[{h.status}] ({h.penyedia} {h.model}, {h.detik} dtk, {len(h.percobaan)} percobaan)")
    print(h.sql or h.pesan)
    print(h.kolom)
    for b in h.baris[:10]:
        print("  ", b)
    print(h.ringkasan)
