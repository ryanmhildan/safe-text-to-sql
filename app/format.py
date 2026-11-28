"""Format angka untuk manusia (dan untuk AI peringkas).

Pelajaran dari percobaan pertama: model 3B diminta meringkas angka 19448000 lalu menulis
"Rp 194,48 juta" (salah 10 kali lipat). LLM buruk dalam berhitung dan memindahkan koma.
Solusinya: jangan suruh LLM berhitung. Angka diformat dulu oleh kode ("Rp 19,4 juta"),
baru diberikan ke AI, sehingga AI cukup menyalin.
"""
import re

# Kolom yang namanya mengandung kata ini dianggap nilai rupiah.
KATA_RUPIAH = re.compile(r"omzet|total|nilai|penjualan|pendapatan|laba|target|rupiah|harga|subtotal|piutang|diskon_rp|tagihan", re.I)
KATA_BUKAN_RUPIAH = re.compile(r"jumlah_transaksi|transaksi|unit|persen|qty|jumlah$|banyak|count", re.I)


def adalah_rupiah(nama_kolom: str) -> bool:
    return bool(KATA_RUPIAH.search(nama_kolom)) and not KATA_BUKAN_RUPIAH.search(nama_kolom)


def _koma(x: float, digit: int) -> str:
    return f"{x:,.{digit}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def rupiah(x: float) -> str:
    """19448000 -> 'Rp 19,4 juta';  2461726775 -> 'Rp 2,46 miliar'"""
    if abs(x) >= 1e12:
        return f"Rp {_koma(x / 1e12, 2)} triliun"
    if abs(x) >= 1e9:
        return f"Rp {_koma(x / 1e9, 2)} miliar"
    if abs(x) >= 1e6:
        return f"Rp {_koma(x / 1e6, 1)} juta"
    return f"Rp {_koma(x, 0)}"


def nilai(v, nama_kolom: str) -> str:
    if isinstance(v, bool) or v is None:
        return "-" if v is None else str(v)
    if isinstance(v, (int, float)):
        if adalah_rupiah(nama_kolom):
            return rupiah(v)
        if isinstance(v, float) and not v.is_integer():
            return _koma(v, 2)
        return _koma(v, 0)
    return str(v)
