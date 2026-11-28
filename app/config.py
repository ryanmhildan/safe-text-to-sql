"""Semua pengaturan proyek di satu tempat."""
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

FILE_DB = ROOT / "data" / "penjualan.db"

# "Hari ini" versi aplikasi. Dibuat tetap supaya pertanyaan seperti "bulan lalu" selalu
# punya jawaban yang sama, sehingga eval bisa diulang. Di produksi ini = date.today().
TANGGAL_ACUAN = date(2026, 11, 28)

# Batas pengaman eksekusi query.
BATAS_BARIS = 200          # LIMIT otomatis jika query tidak punya LIMIT
BATAS_DETIK = 5            # query yang lebih lama dari ini dihentikan
MAKS_PERBAIKAN = 2         # berapa kali AI boleh memperbaiki SQL yang error
