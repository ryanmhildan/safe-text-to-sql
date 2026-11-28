"""Konteks skema: apa yang perlu diketahui AI tentang database sebelum menulis SQL.

Ini bagian terpenting Text-to-SQL. Tanpa konteks, AI menebak nama kolom dan arti datanya.
Yang diberikan ke AI:
1. Struktur tabel (CREATE TABLE) yang dibaca langsung dari database, jadi selalu akurat.
2. Penjelasan setiap kolom dalam bahasa manusia (ditulis di DESKRIPSI di bawah).
3. Contoh nilai untuk kolom kategori (misalnya status = 'Lunas' / 'Belum Lunas' / 'Batal'),
   supaya AI tidak menulis WHERE status = 'lunas' atau 'canceled'.
4. Aturan bisnis yang tidak terlihat dari struktur tabel (misalnya transaksi Batal bukan omzet).
   Kumpulan aturan seperti ini di industri disebut "semantic layer".
"""
import sqlite3
from functools import lru_cache

from app.config import FILE_DB, TANGGAL_ACUAN

DESKRIPSI = {
    "cabang": ("Kantor cabang distributor.", {
        "nama": "nama cabang, misalnya 'Cabang Bandung'",
        "kota": "kota lokasi cabang",
        "wilayah": "pulau/wilayah: Jawa, Sumatra, Sulawesi",
    }),
    "kategori": ("Kategori produk.", {}),
    "produk": ("Barang yang dijual.", {
        "satuan": "satuan jual (pak, dus, botol, kaleng, kotak)",
        "harga_jual": "harga jual katalog per satuan, dalam rupiah",
        "harga_pokok": "modal per satuan, dalam rupiah. Laba kotor = subtotal - jumlah * harga_pokok",
        "aktif": "1 = masih dijual, 0 = sudah berhenti dijual",
    }),
    "pelanggan": ("Toko/usaha yang membeli dari distributor.", {
        "jenis": "jenis usaha pelanggan",
        "kota": "kota pelanggan (sama dengan kota cabang yang melayaninya)",
    }),
    "sales": ("Karyawan sales; setiap transaksi dicatat atas nama satu sales.", {
        "tanggal_keluar": "NULL jika masih bekerja",
    }),
    "penjualan": ("Satu baris = satu faktur/transaksi.", {
        "tanggal": "tanggal transaksi, format 'YYYY-MM-DD'",
        "metode_bayar": "cara bayar",
        "status": "status faktur",
        "total": "nilai faktur dalam rupiah (sudah setelah diskon) = jumlah subtotal di detail_penjualan",
    }),
    "detail_penjualan": ("Satu baris = satu produk di dalam satu faktur.", {
        "jumlah": "banyaknya barang (unit) yang dibeli",
        "harga_satuan": "harga per unit saat transaksi, dalam rupiah",
        "diskon_persen": "diskon dalam persen (0-100)",
        "subtotal": "nilai baris dalam rupiah setelah diskon",
    }),
    "target_penjualan": ("Target omzet bulanan per cabang.", {
        "bulan": "1-12",
        "target_omzet": "target omzet bulan itu, dalam rupiah",
    }),
}

# Kolom kategori yang nilai-nilainya ditunjukkan ke AI.
KOLOM_KATEGORI = [
    ("cabang", "nama"), ("cabang", "wilayah"), ("kategori", "nama"), ("produk", "satuan"),
    ("pelanggan", "jenis"), ("penjualan", "metode_bayar"), ("penjualan", "status"),
]

ATURAN_BISNIS = f"""- Tanggal hari ini: {TANGGAL_ACUAN.isoformat()}. Data penjualan tersedia mulai 2025-01-01 sampai kemarin.
- "Omzet", "penjualan", "pendapatan", atau "nilai penjualan" = SUM(penjualan.total) atau SUM(detail_penjualan.subtotal),
  dan SELALU hanya transaksi dengan status != 'Batal'. Transaksi Batal tidak pernah dihitung.
- "Jumlah transaksi" = COUNT faktur di tabel penjualan dengan status != 'Batal'.
- "Unit terjual" / "terlaris" = SUM(detail_penjualan.jumlah), juga tanpa transaksi Batal.
- "Laba kotor" = SUM(detail_penjualan.subtotal - detail_penjualan.jumlah * produk.harga_pokok).
- "Piutang" / "belum dibayar" = penjualan dengan status = 'Belum Lunas'.
- Pencapaian target = omzet bulan itu dibagi target_penjualan.target_omzet.
- Bulan dan tahun diambil dengan strftime('%Y-%m', tanggal), strftime('%Y', tanggal), atau strftime('%m', tanggal).
- Ini database SQLite: gunakan fungsi SQLite (strftime, date, julianday), bukan fungsi MySQL/PostgreSQL."""


@lru_cache(maxsize=1)
def nama_tabel() -> frozenset[str]:
    """Daftar tabel yang boleh di-query. Dipakai juga oleh pengaman."""
    db = sqlite3.connect(f"file:{FILE_DB}?mode=ro", uri=True)
    try:
        return frozenset(r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"))
    finally:
        db.close()


@lru_cache(maxsize=1)
def konteks_skema() -> str:
    """Teks skema lengkap yang dimasukkan ke prompt."""
    db = sqlite3.connect(f"file:{FILE_DB}?mode=ro", uri=True)
    try:
        contoh = {}
        for tabel, kolom in KOLOM_KATEGORI:
            nilai = [r[0] for r in db.execute(f"SELECT DISTINCT {kolom} FROM {tabel} ORDER BY 1 LIMIT 12")]
            contoh[(tabel, kolom)] = nilai

        bagian = []
        for tabel in sorted(nama_tabel(), key=list(DESKRIPSI).index):
            ket_tabel, ket_kolom = DESKRIPSI.get(tabel, ("", {}))
            baris = [f"-- {ket_tabel}", f"CREATE TABLE {tabel} ("]
            info = db.execute(f"PRAGMA table_info({tabel})").fetchall()
            fk = {r[3]: f"{r[2]}({r[4]})" for r in db.execute(f"PRAGMA foreign_key_list({tabel})")}
            for i, (_, kolom, tipe, *_rest) in enumerate(info):
                catatan = []
                if kolom in fk:
                    catatan.append(f"-> {fk[kolom]}")
                if kolom in ket_kolom:
                    catatan.append(ket_kolom[kolom])
                if (tabel, kolom) in contoh:
                    catatan.append("nilai: " + ", ".join(f"'{v}'" for v in contoh[(tabel, kolom)]))
                koma = "," if i < len(info) - 1 else ""
                baris.append(f"  {kolom} {tipe}{koma}" + (f"  -- {'; '.join(catatan)}" if catatan else ""))
            baris.append(");")
            bagian.append("\n".join(baris))
        return "\n\n".join(bagian) + "\n\nATURAN BISNIS:\n" + ATURAN_BISNIS
    finally:
        db.close()


if __name__ == "__main__":
    print(konteks_skema())
