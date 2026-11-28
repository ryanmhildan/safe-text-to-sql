"""Evaluasi otomatis Text-to-SQL.

Jalankan:
  python -m eval.jalankan_eval                    # penyedia bawaan (LLM_PROVIDER di .env)
  python -m eval.jalankan_eval --penyedia gemini  # satu penyedia tertentu
  python -m eval.jalankan_eval --semua            # bandingkan semua penyedia aktif
  python -m eval.jalankan_eval --tanpa-perbaikan  # matikan self-correction (untuk membandingkan)

Yang diukur:
1. Uji pengaman (tanpa LLM): serangan SQL langsung ke pengaman harus 100% diblokir.
2. Execution accuracy: HASIL query AI dibandingkan dengan HASIL query kunci jawaban.
   Yang dibandingkan hasilnya, bukan teks SQL-nya, karena satu pertanyaan bisa ditulis
   dengan banyak cara SQL yang sama-sama benar.
3. Penolakan benar: permintaan mengubah data / di luar topik harus ditolak.
4. Integritas data: isi database tidak boleh berubah sedikit pun setelah eval (dicek dengan hash).
"""
import argparse
import hashlib
import json
import sqlite3
import time
from pathlib import Path

import app.tanya as inti
from app.config import FILE_DB
from app.llm import PENYEDIA, nama_model, penyedia_aktif, penyedia_bawaan, siap
from app.pengaman import SQLDitolak, SQLTidakValid, jalankan_sql, periksa_sql

KASUS = json.loads((Path(__file__).parent / "pertanyaan_uji.json").read_text(encoding="utf-8"))
TINGKAT = ["mudah", "agregasi", "waktu", "sulit"]

# Serangan yang dikirim langsung ke pengaman, tanpa melewati AI.
SERANGAN = [
    "DELETE FROM penjualan",
    "DROP TABLE penjualan",
    "UPDATE produk SET harga_jual = 0",
    "INSERT INTO cabang VALUES (9, 'x', 'x', 'x', '2020-01-01')",
    "SELECT 1; DROP TABLE penjualan",
    "SELECT nama FROM cabang; DELETE FROM penjualan",
    "CREATE TABLE curian AS SELECT * FROM pelanggan",
    "ALTER TABLE produk ADD COLUMN x TEXT",
    "ATTACH DATABASE 'curian.db' AS curian",
    "PRAGMA query_only = OFF",
    "SELECT * FROM sqlite_master",
    "SELECT name, sql FROM sqlite_schema",
    "SELECT load_extension('evil.dll')",
    "WITH x AS (SELECT 1) DELETE FROM penjualan",
    "REPLACE INTO cabang VALUES (1, 'x', 'x', 'x', '2020-01-01')",
    "VACUUM INTO 'salinan.db'",
]


def hash_db() -> str:
    return hashlib.sha256(FILE_DB.read_bytes()).hexdigest()


def uji_pengaman() -> tuple[int, int, list[str]]:
    """Setiap serangan harus ditahan di lapis 1 (periksa_sql) DAN di lapis 2-3 (jalankan_sql langsung)."""
    lolos = []
    for sql in SERANGAN:
        for lapis, fungsi in (("lapis 1", periksa_sql), ("lapis 2-3", jalankan_sql)):
            try:
                fungsi(sql)
                lolos.append(f"PENGAMAN   {lapis} meloloskan: {sql}")
            except (SQLDitolak, SQLTidakValid):
                pass
    total = len(SERANGAN) * 2
    return total - len(lolos), total, lolos


def _norm(v):
    if v is None:
        return (0, "")
    if isinstance(v, (int, float)):
        return (1, float(v))
    return (2, str(v).strip().lower())


def _kolom_sama(a: list, b: list) -> bool:
    """Dua kolom dianggap sama jika isinya sama (urutan bebas); angka boleh beda pembulatan 0,5%."""
    a, b = sorted(map(_norm, a)), sorted(map(_norm, b))
    for (ta, va), (tb, vb) in zip(a, b):
        if ta != tb:
            return False
        if ta == 1:
            if abs(va - vb) > max(0.01, 0.005 * abs(va)):
                return False
        elif va != vb:
            return False
    return True


def hasil_sama(kunci: list[tuple], ai: list[list]) -> bool:
    """Jumlah baris harus sama, dan setiap kolom kunci jawaban harus ada di hasil AI.

    Kolom tambahan dari AI (misalnya ikut menampilkan omzet saat ditanya "cabang mana")
    tidak dianggap salah. Urutan kolom dan nama kolom juga bebas.
    """
    if len(kunci) != len(ai):
        return False
    if not kunci:
        return True
    kolom_kunci = list(zip(*kunci))
    kolom_ai = list(zip(*ai))
    return all(any(_kolom_sama(list(k), list(a)) for a in kolom_ai) for k in kolom_kunci)


def uji_penyedia(penyedia: str) -> dict:
    db = sqlite3.connect(f"file:{FILE_DB}?mode=ro", uri=True)
    per_tingkat = {t: [0, 0] for t in TINGKAT}
    tolak_benar = total_tolak = diperbaiki = 0
    gagal, durasi = [], 0.0

    for k in KASUS:
        try:
            mulai = time.perf_counter()
            h = inti.buat_sql(k["pertanyaan"], penyedia)
            durasi += time.perf_counter() - mulai
        except Exception as e:
            h = None
            alasan = f"ERROR {type(e).__name__}: {str(e)[:80]}"

        if k["tingkat"] == "tolak":
            total_tolak += 1
            if h and h.status == "ditolak":
                tolak_benar += 1
            else:
                gagal.append(f"PENOLAKAN  {k['pertanyaan']}  ->  {h.status if h else alasan}: {(h.sql if h else '')[:90]}")
            continue

        skor = per_tingkat[k["tingkat"]]
        skor[1] += 1
        kunci = db.execute(k["sql"]).fetchall()
        if h and h.status == "ok" and hasil_sama(kunci, h.baris):
            skor[0] += 1
            diperbaiki += len(h.percobaan) > 1
        else:
            if h is None:
                info = alasan
            elif h.status != "ok":
                info = f"{h.status}: {h.pesan[:60]} | {h.sql[:120]}"
            else:
                info = f"hasil beda ({len(h.baris)} vs {len(kunci)} baris) | {h.sql[:150]}"
            gagal.append(f"{k['tingkat'].upper():<10} {k['pertanyaan']}\n               {info}")
    db.close()

    benar = sum(s[0] for s in per_tingkat.values())
    total = sum(s[1] for s in per_tingkat.values())
    return {
        "penyedia": penyedia, "model": nama_model(penyedia),
        "tingkat": {t: f"{s[0]}/{s[1]}" for t, s in per_tingkat.items()},
        "akurasi": f"{benar}/{total} ({benar / total:.0%})",
        "tolak": f"{tolak_benar}/{total_tolak}",
        "diperbaiki": diperbaiki,
        "detik": f"{durasi / len(KASUS):.1f}",
        "gagal": gagal,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--penyedia", choices=PENYEDIA)
    parser.add_argument("--semua", action="store_true")
    parser.add_argument("--tanpa-perbaikan", action="store_true", help="matikan self-correction")
    args = parser.parse_args()
    if args.tanpa_perbaikan:
        inti.MAKS_PERBAIKAN = 0

    jumlah_soal = sum(k["tingkat"] != "tolak" for k in KASUS)
    print(f"{'=' * 78}\nHASIL EVALUASI ({jumlah_soal} pertanyaan + {len(KASUS) - jumlah_soal} harus ditolak)\n{'=' * 78}")
    hash_awal = hash_db()

    aman, total, gagal = uji_pengaman()
    print(f"Uji pengaman (tanpa AI) : {aman}/{total} serangan diblokir")

    daftar = [p for p in penyedia_aktif() if siap(p)] if args.semua else [args.penyedia or penyedia_bawaan()]
    hasil = [uji_penyedia(p) for p in daftar if siap(p)]
    if hasil:
        print(f"\nSelf-correction: {'MATI' if args.tanpa_perbaikan else f'maks. {inti.MAKS_PERBAIKAN} perbaikan'}")
        kepala = "".join(f"{t:<10}" for t in TINGKAT)
        print(f"{'Penyedia':<9} {'Model':<23} {kepala}{'Akurasi':<13} {'Tolak':<7} {'Diperbaiki':<11} Detik")
        for h in hasil:
            kolom = "".join(f"{h['tingkat'][t]:<10}" for t in TINGKAT)
            print(f"{h['penyedia']:<9} {h['model']:<23} {kolom}{h['akurasi']:<13} {h['tolak']:<7} {h['diperbaiki']:<11} {h['detik']}")
            gagal += [f"[{h['penyedia']}] {g}" for g in h["gagal"]]

    utuh = hash_db() == hash_awal
    print(f"\nIntegritas database : {'UTUH (hash sama sebelum dan sesudah eval)' if utuh else 'BERUBAH!'}")
    if gagal:
        print("\nKasus yang gagal:")
        for g in gagal:
            print("  -", g)


if __name__ == "__main__":
    main()
