"""Membuat database penjualan fiktif PT Sumber Rasa Nusantara (distributor makanan & minuman).

Jalankan:  python -m scripts.buat_data

Data dibuat acak dengan seed tetap, jadi setiap kali dijalankan hasilnya sama persis.
Ini penting untuk eval: kunci jawaban (SQL rujukan) selalu menghasilkan angka yang sama.

Pola yang sengaja ditanam agar ada "cerita" yang bisa ditemukan lewat pertanyaan:
- Penjualan naik saat Ramadan (Maret 2025 dan Februari-Maret 2026).
- Cabang Bandung turun sejak pertengahan 2026 (karena salah satu sales keluar).
- Produk "Sirup Melon 600ml" berhenti dijual (aktif = 0) sejak Juli 2026.
- Sekitar 3% transaksi berstatus Batal; transaksi Batal tidak dihitung sebagai omzet.
"""
import random
import sqlite3
from datetime import date, timedelta

from app.config import FILE_DB, TANGGAL_ACUAN

SKEMA = """
CREATE TABLE cabang (
    id INTEGER PRIMARY KEY,
    nama TEXT NOT NULL,
    kota TEXT NOT NULL,
    wilayah TEXT NOT NULL,
    tanggal_buka DATE NOT NULL
);
CREATE TABLE kategori (
    id INTEGER PRIMARY KEY,
    nama TEXT NOT NULL
);
CREATE TABLE produk (
    id INTEGER PRIMARY KEY,
    nama TEXT NOT NULL,
    kategori_id INTEGER NOT NULL REFERENCES kategori(id),
    satuan TEXT NOT NULL,
    harga_jual INTEGER NOT NULL,
    harga_pokok INTEGER NOT NULL,
    aktif INTEGER NOT NULL
);
CREATE TABLE pelanggan (
    id INTEGER PRIMARY KEY,
    nama TEXT NOT NULL,
    jenis TEXT NOT NULL,
    kota TEXT NOT NULL,
    tanggal_daftar DATE NOT NULL
);
CREATE TABLE sales (
    id INTEGER PRIMARY KEY,
    nama TEXT NOT NULL,
    cabang_id INTEGER NOT NULL REFERENCES cabang(id),
    tanggal_masuk DATE NOT NULL,
    tanggal_keluar DATE
);
CREATE TABLE penjualan (
    id INTEGER PRIMARY KEY,
    nomor_faktur TEXT NOT NULL UNIQUE,
    tanggal DATE NOT NULL,
    cabang_id INTEGER NOT NULL REFERENCES cabang(id),
    pelanggan_id INTEGER NOT NULL REFERENCES pelanggan(id),
    sales_id INTEGER NOT NULL REFERENCES sales(id),
    metode_bayar TEXT NOT NULL,
    status TEXT NOT NULL,
    total INTEGER NOT NULL
);
CREATE TABLE detail_penjualan (
    id INTEGER PRIMARY KEY,
    penjualan_id INTEGER NOT NULL REFERENCES penjualan(id),
    produk_id INTEGER NOT NULL REFERENCES produk(id),
    jumlah INTEGER NOT NULL,
    harga_satuan INTEGER NOT NULL,
    diskon_persen INTEGER NOT NULL,
    subtotal INTEGER NOT NULL
);
CREATE TABLE target_penjualan (
    id INTEGER PRIMARY KEY,
    cabang_id INTEGER NOT NULL REFERENCES cabang(id),
    tahun INTEGER NOT NULL,
    bulan INTEGER NOT NULL,
    target_omzet INTEGER NOT NULL
);
CREATE INDEX idx_penjualan_tanggal ON penjualan(tanggal);
CREATE INDEX idx_detail_penjualan ON detail_penjualan(penjualan_id);
"""

CABANG = [  # nama, kota, wilayah, tanggal buka, bobot ukuran
    ("Cabang Jakarta", "Jakarta", "Jawa", "2018-03-01", 1.6),
    ("Cabang Bandung", "Bandung", "Jawa", "2019-07-15", 1.0),
    ("Cabang Surabaya", "Surabaya", "Jawa", "2019-01-10", 1.3),
    ("Cabang Medan", "Medan", "Sumatra", "2021-05-03", 0.8),
    ("Cabang Makassar", "Makassar", "Sulawesi", "2022-09-01", 0.6),
]

KATEGORI = ["Kopi", "Teh", "Gula & Pemanis", "Susu & Krimer", "Sirup", "Makanan Ringan"]

PRODUK = [  # nama, kategori, satuan, harga jual, popularitas
    ("Kopi Arabika Gayo 250g", "Kopi", "pak", 85_000, 1.4),
    ("Kopi Robusta Lampung 250g", "Kopi", "pak", 55_000, 1.6),
    ("Kopi Bubuk Toraja 500g", "Kopi", "pak", 120_000, 0.8),
    ("Kopi Sachet Original isi 20", "Kopi", "dus", 32_000, 2.0),
    ("Teh Melati Celup isi 50", "Teh", "dus", 18_000, 1.8),
    ("Teh Hijau Premium 100g", "Teh", "pak", 45_000, 0.7),
    ("Teh Tarik Sachet isi 10", "Teh", "dus", 28_000, 1.1),
    ("Gula Pasir 1kg", "Gula & Pemanis", "pak", 17_500, 2.2),
    ("Gula Aren Cair 500ml", "Gula & Pemanis", "botol", 38_000, 1.2),
    ("Gula Batu 500g", "Gula & Pemanis", "pak", 15_000, 0.6),
    ("Susu Kental Manis 370g", "Susu & Krimer", "kaleng", 13_500, 2.1),
    ("Krimer Bubuk 1kg", "Susu & Krimer", "pak", 62_000, 1.0),
    ("Susu UHT Full Cream 1L", "Susu & Krimer", "kotak", 19_000, 1.5),
    ("Sirup Cocopandan 600ml", "Sirup", "botol", 24_000, 1.0),
    ("Sirup Melon 600ml", "Sirup", "botol", 24_000, 0.7),
    ("Sirup Markisa 600ml", "Sirup", "botol", 32_000, 0.6),
    ("Keripik Singkong Balado 200g", "Makanan Ringan", "pak", 16_000, 1.3),
    ("Kacang Mete Panggang 250g", "Makanan Ringan", "pak", 68_000, 0.5),
    ("Biskuit Kelapa 300g", "Makanan Ringan", "pak", 14_000, 1.4),
    ("Rempeyek Kacang 150g", "Makanan Ringan", "pak", 12_000, 0.9),
]
PRODUK_BERHENTI = "Sirup Melon 600ml"
TANGGAL_BERHENTI = date(2026, 7, 1)

JENIS_PELANGGAN = [("Toko Kelontong", 0.45), ("Kafe", 0.25), ("Restoran", 0.15), ("Hotel", 0.05), ("Supermarket", 0.10)]
NAMA_DEPAN = ["Toko", "Warung", "Kedai", "Kafe", "Resto", "Hotel", "Mart", "Grosir"]
NAMA_BELAKANG = ["Berkah", "Sejahtera", "Makmur", "Sentosa", "Jaya", "Abadi", "Lestari", "Mulia", "Barokah",
                 "Sumber Rejeki", "Harapan", "Cahaya", "Pelangi", "Mekar", "Bintang", "Sinar", "Damai", "Ceria"]

NAMA_SALES = ["Andi Pratama", "Budi Santoso", "Citra Lestari", "Dewi Anggraini", "Eko Wibowo", "Fajar Nugroho",
              "Gita Permata", "Hendra Saputra", "Indah Sari", "Joko Susilo", "Kurniawan", "Lina Marlina",
              "Mega Puspita", "Nanda Putra", "Oki Setiawan"]

MULAI = date(2025, 1, 1)
AKHIR = TANGGAL_ACUAN - timedelta(days=1)  # data sampai kemarin

# Ramadan: penjualan naik
RAMADAN = [(date(2025, 3, 1), date(2025, 3, 31)), (date(2026, 2, 18), date(2026, 3, 19))]


def faktor_musim(t: date) -> float:
    if any(a <= t <= b for a, b in RAMADAN):
        return 1.45
    if t.month == 12:
        return 1.2  # akhir tahun
    if t.weekday() == 6:
        return 0.35  # Minggu sepi
    return 1.0


def main():
    rng = random.Random(42)
    FILE_DB.parent.mkdir(parents=True, exist_ok=True)
    FILE_DB.unlink(missing_ok=True)
    db = sqlite3.connect(FILE_DB)
    db.executescript(SKEMA)

    for i, (nama, kota, wilayah, buka, _) in enumerate(CABANG, start=1):
        db.execute("INSERT INTO cabang VALUES (?,?,?,?,?)", (i, nama, kota, wilayah, buka))
    for i, nama in enumerate(KATEGORI, start=1):
        db.execute("INSERT INTO kategori VALUES (?,?)", (i, nama))
    for i, (nama, kat, satuan, harga, _) in enumerate(PRODUK, start=1):
        pokok = round(harga * rng.uniform(0.62, 0.78) / 100) * 100
        db.execute("INSERT INTO produk VALUES (?,?,?,?,?,?,?)",
                   (i, nama, KATEGORI.index(kat) + 1, satuan, harga, pokok, 0 if nama == PRODUK_BERHENTI else 1))

    # Sales: 3 per cabang. Satu sales Bandung keluar Juni 2026 dan tidak diganti.
    sales = []  # (id, cabang_id, masuk, keluar)
    for c in range(1, len(CABANG) + 1):
        for k in range(3):
            sid = len(sales) + 1
            masuk = date(2023, 1, 1) + timedelta(days=rng.randint(0, 600))
            keluar = date(2026, 6, 15) if (c == 2 and k == 0) else None
            sales.append((sid, c, masuk, keluar))
            db.execute("INSERT INTO sales VALUES (?,?,?,?,?)",
                       (sid, NAMA_SALES[sid - 1], c, masuk.isoformat(), keluar.isoformat() if keluar else None))

    # Pelanggan: tersebar di kota cabang
    pelanggan_per_kota: dict[str, list[int]] = {}
    jenis, bobot = zip(*JENIS_PELANGGAN)
    pid = 0
    for _, kota, _, _, ukuran in CABANG:
        for _ in range(int(60 * ukuran)):
            pid += 1
            j = rng.choices(jenis, bobot)[0]
            nama = f"{rng.choice(NAMA_DEPAN)} {rng.choice(NAMA_BELAKANG)} {kota[:3].upper()}{pid:03d}"
            daftar = MULAI - timedelta(days=rng.randint(-300, 900))
            db.execute("INSERT INTO pelanggan VALUES (?,?,?,?,?)", (pid, nama, j, kota, daftar.isoformat()))
            pelanggan_per_kota.setdefault(kota, []).append((pid, daftar))

    # Transaksi harian
    pop = [p[4] for p in PRODUK]
    nomor = 0
    detail_id = 0
    t = MULAI
    while t <= AKHIR:
        bulan_ke = (t.year - MULAI.year) * 12 + t.month - 1
        tren = 1 + 0.012 * bulan_ke  # tumbuh ~1,2% per bulan
        for c, (_, kota, _, _, ukuran) in enumerate(CABANG, start=1):
            lambda_ = 4.5 * ukuran * tren * faktor_musim(t)
            if c == 2 and t >= date(2026, 6, 15):
                lambda_ *= 0.68  # Bandung turun setelah sales keluar
            n = max(0, round(rng.gauss(lambda_, lambda_ ** 0.5)))
            sales_aktif = [s for s in sales if s[1] == c and s[2] <= t and (s[3] is None or t < s[3])]
            calon = [p for p, daftar in pelanggan_per_kota[kota] if daftar <= t]
            if not sales_aktif or not calon:
                continue
            for _ in range(n):
                nomor += 1
                pj_id = nomor
                faktur = f"SRN/{t.year}/{t.month:02d}/{nomor:06d}"
                sid = rng.choice(sales_aktif)[0]
                pel = rng.choice(calon)
                metode = rng.choices(["Tunai", "Transfer", "Tempo"], [0.25, 0.5, 0.25])[0]
                status = rng.choices(["Lunas", "Belum Lunas", "Batal"], [0.9, 0.07, 0.03])[0]
                if status == "Belum Lunas" and (AKHIR - t).days > 60:
                    status = "Lunas"  # tagihan lama umumnya sudah dibayar
                total = 0
                baris = []
                for idx in rng.sample(range(len(PRODUK)), k=min(len(PRODUK), rng.choices([1, 2, 3, 4, 5], [2, 3, 3, 2, 1])[0])):
                    if PRODUK[idx][0] == PRODUK_BERHENTI and t >= TANGGAL_BERHENTI:
                        continue
                    if rng.random() > pop[idx] / 2.2:
                        continue
                    jumlah = rng.choices([5, 10, 12, 20, 24, 30, 48, 50], [3, 5, 3, 4, 3, 2, 1, 1])[0]
                    harga = PRODUK[idx][3]
                    diskon = rng.choices([0, 0, 0, 5, 10], [5, 3, 2, 2, 1])[0]
                    subtotal = round(jumlah * harga * (100 - diskon) / 100)
                    total += subtotal
                    detail_id += 1
                    baris.append((detail_id, pj_id, idx + 1, jumlah, harga, diskon, subtotal))
                if not baris:
                    nomor -= 1
                    continue
                db.execute("INSERT INTO penjualan VALUES (?,?,?,?,?,?,?,?,?)",
                           (pj_id, faktur, t.isoformat(), c, pel, sid, metode, status, total))
                db.executemany("INSERT INTO detail_penjualan VALUES (?,?,?,?,?,?,?)", baris)
        t += timedelta(days=1)

    # Target bulanan per cabang: sedikit di atas rata-rata realisasi, dibulatkan per juta
    realisasi = db.execute("""
        SELECT cabang_id, CAST(strftime('%Y', tanggal) AS INT), CAST(strftime('%m', tanggal) AS INT), SUM(total)
        FROM penjualan WHERE status != 'Batal' GROUP BY 1, 2, 3""").fetchall()
    rata = {}
    for c, th, bl, omzet in realisasi:
        rata.setdefault(c, []).append(omzet)
    tid = 0
    for th in (2025, 2026):
        for bl in range(1, 13):
            for c in range(1, len(CABANG) + 1):
                tid += 1
                dasar = sum(rata[c]) / len(rata[c]) * (1 + 0.012 * ((th - 2025) * 12 + bl - 7))
                target = round(dasar * rng.uniform(1.0, 1.12) / 1_000_000) * 1_000_000
                db.execute("INSERT INTO target_penjualan VALUES (?,?,?,?,?)", (tid, c, th, bl, target))

    db.commit()
    jml = {tb: db.execute(f"SELECT COUNT(*) FROM {tb}").fetchone()[0]
           for tb in ["cabang", "kategori", "produk", "pelanggan", "sales", "penjualan", "detail_penjualan", "target_penjualan"]}
    db.close()
    print(f"Database dibuat: {FILE_DB}")
    for tb, n in jml.items():
        print(f"  {tb:<18} {n:>7} baris")


if __name__ == "__main__":
    main()
