"""Satu pintu untuk memanggil LLM, apa pun penyedianya.

Bagian lain proyek cukup memanggil `tanya_llm(...)`, jadi mengganti model
tidak perlu mengubah logika Text-to-SQL. (Disalin dari proyek Asisten HR.) Pola ini disebut "provider abstraction".

Penyedia yang didukung:
  ollama  - model lokal di laptop, gratis, data tidak keluar
  claude  - Anthropic
  openai  - OpenAI
  gemini  - Google
"""
import os
import re
import time

import app.config  # noqa: F401  (memuat isi .env ke environment)

PENYEDIA = ["ollama", "claude", "openai", "gemini"]


def penyedia_aktif() -> list[str]:
    """Penyedia yang dinyalakan lewat PENYEDIA_AKTIF di .env (bawaan: semua).

    Penyedia yang tidak aktif tidak muncul di halaman, tidak ikut eval, dan
    ditolak oleh API, walaupun kodenya tetap ada dan bisa dinyalakan lagi.
    """
    isi = os.getenv("PENYEDIA_AKTIF", "")
    aktif = [p.strip().lower() for p in isi.split(",") if p.strip()]
    return [p for p in PENYEDIA if p in aktif] or PENYEDIA

# Nama model bisa diganti di .env tanpa menyentuh kode.
def nama_model(penyedia: str) -> str:
    bawaan = {
        "ollama": "qwen2.5:3b",
        "claude": "claude-opus-5-5",
        "openai": "gpt-5-mini",
        "gemini": "gemini-2.5-flash",
    }
    return os.getenv(f"{penyedia.upper()}_MODEL") or bawaan[penyedia]


def penyedia_bawaan() -> str:
    return os.getenv("LLM_PROVIDER", "ollama").lower()


def siap(penyedia: str) -> bool:
    """Apakah penyedia ini bisa dipakai (key ada / server Ollama hidup)?"""
    if penyedia == "claude":
        return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))
    if penyedia == "openai":
        return bool(os.getenv("OPENAI_API_KEY"))
    if penyedia == "gemini":
        return bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
    if penyedia == "ollama":
        try:
            import ollama
            ollama.Client(host=os.getenv("OLLAMA_HOST")).list()
            return True
        except Exception:
            return False
    return False


class LLMMenolak(Exception):
    """Model menolak menjawab karena filter keamanan penyedia."""


def tanya_llm(penyedia: str, system: str, pesan: str) -> str:
    if penyedia == "claude":
        return _claude(system, pesan)
    if penyedia == "openai":
        return _openai(system, pesan)
    if penyedia == "gemini":
        return _gemini(system, pesan)
    if penyedia == "ollama":
        return _ollama(system, pesan)
    raise ValueError(f"Penyedia tidak dikenal: {penyedia}. Pilihan: {', '.join(PENYEDIA)}")


def _claude(system: str, pesan: str) -> str:
    import anthropic
    respons = anthropic.Anthropic().beta.messages.create(
        model=nama_model("claude"),
        max_tokens=2000,
        # Kalau ditolak filter keamanan, API otomatis mencoba model cadangan.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        # Menulis satu query SQL tidak butuh berpikir panjang: effort rendah = cepat & hemat.
        output_config={"effort": "low"},
        # System prompt selalu sama, jadi di-cache agar request berikutnya lebih murah.
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": pesan}],
    )
    if respons.stop_reason == "refusal":
        raise LLMMenolak()
    return "".join(b.text for b in respons.content if b.type == "text").strip()


def _openai(system: str, pesan: str) -> str:
    from openai import OpenAI
    respons = OpenAI().responses.create(
        model=nama_model("openai"),
        instructions=system,
        input=pesan,
        max_output_tokens=2000,
    )
    return respons.output_text.strip()


def _gemini(system: str, pesan: str) -> str:
    from google import genai
    from google.genai import types
    from google.genai.errors import ClientError
    client = genai.Client()  # harus disimpan di variabel; kalau tidak, koneksinya ditutup sebelum dipakai
    for percobaan in range(4):
        try:
            respons = client.models.generate_content(
                model=nama_model("gemini"),
                contents=pesan,
                config=types.GenerateContentConfig(system_instruction=system, max_output_tokens=2000,
                                                   temperature=0),
            )
            break
        except ClientError as e:
            # 429 = kena batas kuota per menit (paket gratis: 15 permintaan/menit). Tunggu lalu ulangi.
            if e.code != 429 or percobaan == 3:
                raise
            time.sleep(_jeda_dari_error(e))
    if not respons.text:
        raise LLMMenolak()
    return respons.text.strip()


def _jeda_dari_error(e) -> float:
    """Ambil saran waktu tunggu (mis. "36s") dari pesan error Gemini; bawaan 30 detik."""
    cocok = re.search(r"retry in ([\d.]+)s", str(e))
    return float(cocok.group(1)) + 1 if cocok else 30.0


def _ollama(system: str, pesan: str) -> str:
    import ollama
    respons = ollama.Client(host=os.getenv("OLLAMA_HOST")).chat(
        model=nama_model("ollama"),
        messages=[{"role": "system", "content": system}, {"role": "user", "content": pesan}],
        # Suhu 0: untuk menulis SQL kita ingin hasil yang sama setiap kali, bukan kreatif.
        # num_ctx: panjang konteks; bawaan Ollama terlalu pendek untuk deskripsi skema lengkap.
        options={"temperature": 0, "num_ctx": 8192},
    )
    return respons.message.content.strip()
