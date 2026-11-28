"""API web: tanya data, daftar model, contoh skema, dan halaman.

Jalankan:  uvicorn app.main:app --port 8001
"""
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.format import adalah_rupiah
from app.llm import nama_model, penyedia_aktif, penyedia_bawaan, siap
from app.skema import DESKRIPSI
from app.tanya import tanya

app = FastAPI(title="Tanya Data (Text-to-SQL)")
HALAMAN = Path(__file__).parent / "static" / "index.html"


class Pertanyaan(BaseModel):
    pertanyaan: str = Field(min_length=3, max_length=500)
    penyedia: Literal["ollama", "claude", "openai", "gemini"] | None = None  # kosong = LLM_PROVIDER


def _jenis_kolom(nama: str, nilai: list) -> str:
    """Dipakai halaman untuk memformat angka: rupiah | angka | teks."""
    if nilai and all(isinstance(v, (int, float)) or v is None for v in nilai):
        return "rupiah" if adalah_rupiah(nama) else "angka"
    return "teks"


@app.post("/api/tanya")
def api_tanya(data: Pertanyaan):
    try:
        hasil = tanya(data.pertanyaan, data.penyedia)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    keluaran = asdict(hasil)
    keluaran["jenis_kolom"] = [_jenis_kolom(k, [b[i] for b in hasil.baris])
                               for i, k in enumerate(hasil.kolom)]
    return keluaran


@app.get("/api/penyedia")
def daftar_penyedia():
    return {
        "bawaan": penyedia_bawaan(),
        "daftar": [{"id": p, "model": nama_model(p), "siap": siap(p)} for p in penyedia_aktif()],
    }


@app.get("/api/skema")
def skema():
    """Ringkasan tabel untuk panel "Data yang tersedia" di halaman."""
    return [{"tabel": t, "keterangan": ket} for t, (ket, _) in DESKRIPSI.items()]


@app.get("/")
def halaman():
    return FileResponse(HALAMAN)
