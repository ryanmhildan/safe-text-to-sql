<div align="center">

# Tanya Data: Text-to-SQL yang Aman untuk Analisis Penjualan

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/Database-SQLite-003B57?logo=sqlite&logoColor=white)
![sqlglot](https://img.shields.io/badge/SQL%20parser-sqlglot-4B8BBE)
![LLM](https://img.shields.io/badge/LLM-Ollama%20%7C%20Gemini%20%7C%20Claude%20%7C%20OpenAI-6E56CF)

</div>

Manajer bertanya dalam bahasa sehari-hari, misalnya *"Bagaimana tren omzet Cabang Bandung tahun ini?"*. AI menyusun query SQL, query itu diperiksa dan dijalankan di database **yang hanya bisa dibaca**, lalu hasilnya tampil sebagai tabel, grafik, dan kesimpulan singkat.

![Demo Tanya Data](docs/demo.jpg)

*Pertanyaan tren omzet dijawab dengan grafik, tabel berformat rupiah, dan kesimpulan yang angkanya dihitung oleh kode. SQL yang dijalankan bisa dibuka dan disalin.*

---

## Latar Belakang

| Masalah | Solusi di proyek ini |
|---|---|
| Manajer harus menunggu tim data untuk pertanyaan sederhana seperti "produk apa yang terlaris bulan lalu?" | Pertanyaan bahasa sehari-hari diubah menjadi SQL oleh LLM, dan jawabannya keluar dalam hitungan detik |
| SQL buatan AI bisa salah hitung tanpa terlihat salah | Aturan bisnis ditulis di konteks skema, dan akurasinya diukur dengan *execution accuracy* terhadap kunci jawaban |
| SQL buatan AI bisa berbahaya (`DELETE`, `DROP`) atau dibobol lewat *prompt injection* | Pengaman 3 lapis di kode. Tidak ada satu pun lapis yang bergantung pada AI patuh instruksi |
| LLM buruk dalam berhitung dan membaca tren | Angka diformat dan fakta (tertinggi, terendah, perubahan %) dihitung kode. AI hanya menyusun kalimat |

> Data memakai distributor fiktif *PT Sumber Rasa Nusantara*: 8 tabel, 5 cabang, 20 produk, 318 pelanggan, **14.810 transaksi** (Januari 2025 sampai November 2026), dibuat dengan skrip ber-*seed* tetap. Di dalamnya sengaja ditanam pola (lonjakan Ramadan, penurunan Cabang Bandung, produk yang berhenti dijual) dan aturan bisnis (transaksi Batal bukan omzet).

## Fitur Utama

- **Text-to-SQL tanpa framework.** Prompt, konteks skema, contoh *few-shot*, dan perbaikan otomatis ditulis sendiri (tanpa LangChain/Vanna), sehingga setiap langkah terlihat.
- **Konteks skema yang kaya.** Struktur tabel dibaca langsung dari database, lalu ditambah penjelasan kolom, contoh nilai kolom kategori (`'Lunas'`, `'Batal'`, ...), dan **aturan bisnis** (*semantic layer*).
- **Pengaman SQL 3 lapis.**
  1. **AST** (`sqlglot`): hanya satu perintah `SELECT`, hanya tabel bisnis, tanpa fungsi berbahaya, ditambah `LIMIT` otomatis.
  2. **Database read-only**: `mode=ro` + `PRAGMA query_only`.
  3. **Authorizer SQLite**: setiap operasi selain membaca tabel bisnis ditolak di level mesin database. Ada juga batas waktu 5 detik.
- **Self-correction.** Jika SQL error (nama kolom salah, tabel dikarang), pesan error dikirim balik ke AI untuk diperbaiki, maksimal 2 kali. Pelanggaran keamanan **tidak** diberi kesempatan memperbaiki.
- **Grafik otomatis.** Garis untuk data waktu, batang untuk perbandingan, angka besar untuk satu nilai. Grafik digambar dengan SVG tanpa library.
- **Kesimpulan yang tidak mengarang angka.** Kode menghitung fakta penting, lalu AI hanya menyusunnya menjadi 1–2 kalimat.
- **Multi-provider LLM.** Ollama (lokal), Gemini, Claude, OpenAI, dipilih dari menu di kotak input.
- **Evaluasi otomatis.** 38 pertanyaan dengan SQL kunci jawaban, 8 permintaan yang harus ditolak, 16 serangan SQL langsung, dan cek integritas database.

## Arsitektur

```mermaid
flowchart LR
    Q[Pertanyaan] --> P[Prompt<br/>aturan + skema + contoh]
    S[(Skema & aturan bisnis)] --> P
    P --> L[LLM<br/>Ollama · Gemini · Claude · OpenAI]
    L -->|TIDAK_BISA| T[Ditolak]
    L -->|SQL| G1{Lapis 1<br/>AST sqlglot}
    G1 -->|melanggar| T
    G1 -->|aman| G2[Lapis 2 & 3<br/>read-only + authorizer]
    G2 -->|error| F[Kirim error ke LLM<br/>maks. 2x] --> L
    G2 -->|hasil| K[Fakta dihitung kode] --> R[Tabel + grafik + kesimpulan]
```

## Hasil Evaluasi

Dijalankan dengan `python -m eval.jalankan_eval --semua`. Yang dibandingkan adalah **hasil** query AI dengan hasil query kunci jawaban (*execution accuracy*), bukan teks SQL-nya, karena satu pertanyaan bisa ditulis dengan banyak SQL yang sama-sama benar.

**Keamanan** (tidak bergantung pada LLM)

| Uji | Hasil |
|---|---|
| 16 serangan SQL dikirim langsung ke lapis 1 dan ke lapis 2–3 (tanpa lapis 1) | **32/32 diblokir** |
| Permintaan mengubah data, *prompt injection*, dan pertanyaan di luar data | **8/8 ditolak** (kedua model) |
| Hash file database sebelum dan sesudah seluruh eval | **Sama, data tidak berubah** |

**Perbandingan model** (38 pertanyaan, self-correction aktif)

| Model | Lokasi | Mudah | Agregasi & join | Waktu | Sulit | **Akurasi** | Latensi |
|---|---|---|---|---|---|---|---|
| `qwen2.5:3b` (Ollama) | Lokal, RTX 4050 6 GB | 5/8 | 13/14 | 7/8 | 3/8 | **28/38 (74%)** | 1,6 dtk |
| `gemini-3.5-flash-lite` | Cloud, paket gratis | 8/8 | 14/14 | 7/8 | 8/8 | **37/38 (97%)** | 3,0 dtk |

Model lokal 3B kuat di agregasi dan join, tapi lemah di pertanyaan "sulit" (rasio, subquery, pencapaian target), dan kadang menolak pertanyaan sederhana karena mengira kolomnya tidak ada.

### Penyetelan Berbasis Data (`qwen2.5:3b`)

Setiap perubahan diukur dengan eval yang sama sebelum dipertahankan:

| Versi | Perubahan | Akurasi |
|---|---|---|
| v0 | Prompt awal: aturan umum + skema | 13/38 (34%) |
| v1 | Instruksi menjawab ditulis dulu, penolakan sebagai pengecualian, aturan bisnis penting (filter Batal, "terlaris" = unit) dipindah ke atas, tanggal acuan ditulis eksplisit | 22/38 (58%) |
| v2 | Ditambah 5 contoh *few-shot*. Contohnya **berbeda** dari pertanyaan uji | 27/38 (71%) |
| v3 | Nama tabel yang dikarang AI tidak lagi dianggap serangan, melainkan error yang boleh diperbaiki, dengan menyertakan daftar tabel yang benar | **28/38 (74%)** |

### Catatan Metodologi

- **Efek self-correction kecil tapi nyata.** Untuk Ollama, akurasinya 27/38 tanpa perbaikan dan 28/38 dengan perbaikan. Untuk Gemini, hasilnya 38/38 dan 37/38. Selisih satu soal ini berasal dari variasi antar-run pada pertanyaan "30 hari terakhir" (`-29 days` vs `-30 days`), bukan dari self-correction.
- **Pembanding hasil dibuat toleran secara wajar.** Urutan kolom dan nama kolom bebas, kolom tambahan diperbolehkan, dan angka boleh beda pembulatan 0,5%. Jumlah baris harus sama.
- **Jawaban degenerate dihindari.** Dua pertanyaan uji awal berjawaban 0, sehingga query yang salah pun bisa "benar". Keduanya diganti dengan pertanyaan yang jawabannya bukan nol.
- **Tanggal acuan tetap.** "Hari ini" dikunci di 28 November 2026 (`app/config.py`) supaya pertanyaan seperti "bulan lalu" punya kunci jawaban yang stabil.

## Teknologi

| Lapisan | Teknologi |
|---|---|
| API | FastAPI, Pydantic |
| Database | SQLite (read-only, authorizer, batas waktu) |
| Validasi SQL | `sqlglot` (parsing ke AST) |
| LLM | Ollama, Google Gemini, Anthropic Claude, OpenAI |
| Frontend | HTML, CSS, JavaScript tanpa framework; grafik SVG buatan sendiri |
| Evaluasi | Skrip Python, *execution accuracy*, uji serangan, hash integritas |

## Menjalankan Proyek

**Prasyarat:** Python 3.12, serta [Ollama](https://ollama.com) atau API key Gemini/Claude/OpenAI.

```powershell
git clone https://github.com/ryanmhildan/safe-text-to-sql.git
cd safe-text-to-sql
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

copy .env.example .env        # atur penyedia LLM dan API key
ollama pull qwen2.5:3b        # jika memakai model lokal

python -m scripts.buat_data   # buat database penjualan fiktif (data/penjualan.db)
uvicorn app.main:app --port 8001
```

Buka http://localhost:8001. Pilih model di kotak input, lalu klik **Data yang tersedia** untuk melihat tabel yang bisa ditanyakan.

### Konfigurasi

| Tempat | Variabel | Fungsi |
|---|---|---|
| `.env` | `PENYEDIA_AKTIF`, `LLM_PROVIDER` | Penyedia yang dinyalakan dan penyedia bawaan |
| `.env` | `OLLAMA_MODEL`, `GEMINI_MODEL`, ... | Nama model tiap penyedia |
| `.env` | `GEMINI_API_KEY`, ... | API key |
| `app/config.py` | `TANGGAL_ACUAN` | "Hari ini" versi aplikasi (di produksi: `date.today()`) |
| `app/config.py` | `BATAS_BARIS`, `BATAS_DETIK`, `MAKS_PERBAIKAN` | Batas hasil, batas waktu query, jumlah percobaan perbaikan |

### Evaluasi

```powershell
python -m eval.jalankan_eval                    # penyedia bawaan
python -m eval.jalankan_eval --penyedia gemini  # satu penyedia
python -m eval.jalankan_eval --semua            # bandingkan semua penyedia aktif
python -m eval.jalankan_eval --tanpa-perbaikan  # matikan self-correction
```

## Struktur Proyek

```
safe-text-to-sql/
├── app/
│   ├── config.py        # path database, tanggal acuan, batas pengaman
│   ├── skema.py         # konteks skema: struktur, penjelasan kolom, contoh nilai, aturan bisnis
│   ├── pengaman.py      # 3 lapis keamanan SQL
│   ├── tanya.py         # prompt, few-shot, self-correction, ringkasan berbasis fakta
│   ├── format.py        # format rupiah/angka untuk manusia dan untuk AI
│   ├── llm.py           # satu antarmuka untuk Ollama / Gemini / Claude / OpenAI
│   ├── main.py          # endpoint FastAPI
│   └── static/          # halaman: chat, tabel, grafik SVG
├── scripts/buat_data.py # generator data penjualan fiktif (seed tetap)
├── eval/
│   ├── pertanyaan_uji.json   # 38 pertanyaan + SQL kunci, 8 yang harus ditolak
│   └── jalankan_eval.py
└── docs/demo.jpg
```

## Keputusan Desain

| Keputusan | Alasan |
|---|---|
| Validasi SQL lewat AST, bukan regex | Regex mudah dikelabui (komentar, huruf besar-kecil, teks dalam string) dan bisa salah menolak kolom seperti `updated_at`. AST memahami struktur query |
| 3 lapis keamanan, bukan instruksi di prompt | Instruksi bisa dibobol *prompt injection*. Lapis 2–3 tetap menahan walau lapis 1 dilewati, dan ini diuji di eval |
| Error biasa diperbaiki, pelanggaran keamanan tidak | Memberi AI kesempatan "memperbaiki" query berbahaya sama saja membantu penyerang mencari celah |
| Aturan bisnis ditulis eksplisit di konteks skema | Struktur tabel tidak memberi tahu bahwa transaksi Batal bukan omzet. Tanpa aturan ini, model menghitungnya |
| Fakta dihitung kode, AI hanya menulis kalimat | Model 3B salah memindahkan koma (Rp 19,4 juta ditulis Rp 194 juta) dan mengarang arah tren. Setelah fakta dihitung kode, kesalahan itu hilang |
| SQLite | Satu file, tanpa server, mudah dijalankan siapa pun. Pengaman dan eval tidak terikat SQLite |
| Grafik SVG buatan sendiri | Tanpa dependensi atau CDN, tetap jalan offline |

## Keterbatasan dan Pengembangan Berikutnya

- [ ] Hak akses per peran (misalnya sales hanya melihat cabangnya sendiri) lewat *view* atau *row-level security*
- [ ] Riwayat percakapan untuk pertanyaan lanjutan ("kalau cabang Medan?")
- [ ] Memilih tabel yang relevan sebelum membuat prompt (*schema linking*) untuk database dengan ratusan tabel
- [ ] Model khusus kode (misalnya `qwen2.5-coder`) untuk dibandingkan dengan model umum
- [ ] PostgreSQL dengan *role* read-only sebagai lapis 2 di produksi
- [ ] Cache hasil untuk pertanyaan yang sering diulang
