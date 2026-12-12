# GB200 Log AI
AQ.Ab8RN6I9WdaDzREzmrnWtxd7_P87uRG_nX1PFMA7BQO0rq031w

GB200 Log AI adalah aplikasi untuk menganalisis arsip diagnostik NVIDIA GB200
berformat `.tar.gz`, melakukan triase otomatis, menyimpan hasil diagnosis, dan
menyediakan forum kolaborasi untuk eskalasi NOC / L1 / L2.

Aplikasi dapat berjalan sepenuhnya dengan pre-filter lokal. Gemini API
Opsional digunakan untuk korelasi bukti dan analisis yang lebih mendalam.

## Fitur Utama

- Ekstraksi aman arsip `.tar.gz`
- Deteksi anomali pada log GPU, NVLink, host OS, BMC, daya, dan thermal
- Diagnosis berbasis knowledge base untuk link/transceiver, GPU, fan/rail/thermal, dan PSU/power shelf
- Langkah penanganan L1 berurutan dengan verifikasi dan batas eskalasi OEM
- Inventaris keberadaan file SDR, SDL, dan SEL di arsip diagnostik
- Redaksi IP dan MAC secara default
- Analisis AI terstruktur menggunakan Gemini
- Fallback analisis lokal bila API key belum tersedia atau terjadi error API
- Laporan output dalam format Markdown dan JSON
- Dashboard web untuk upload, diagnosis, riwayat, dan forum insiden
- Penyimpanan diagnosis dan thread diskusi menggunakan SQLite
- GitHub Actions untuk analisis batch arsip yang masuk ke folder `incoming`

## Struktur Repositori

```text
.
|-- README.md
`-- gb200-log-ai/
    |-- .github/workflows/     # Workflow analisis batch GitHub Actions
    |-- data/                  # Database SQLite runtime
    |-- incoming/              # Arsip .tar.gz yang akan diproses
    |-- outputs/               # Laporan Markdown dan JSON
    |-- prompts/               # Prompt sistem untuk triase GB200
    |-- samples/               # Contoh arsip diagnostik
    |-- src/                   # CLI, analisis AI, ekstraktor, dan web app
    |-- webapp/                # Antarmuka web
    `-- requirements.txt
```

## Persyaratan

- Python 3.11 atau lebih baru
- `pip`
- Gemini API key hanya diperlukan untuk analisis AI

## Pengaturan di macOS (MacBox OS)

Instal Homebrew dan Python jika belum tersedia:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
brew install python@3.13
```

Masuk ke direktori proyek, buat virtual environment, lalu instal dependensi:

```bash
cd gb200-log-ai
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip3 install -r requirements.txt
```

Mulai web app dengan:

```bash
source .venv/bin/activate
uvicorn src.web_app:app --host 127.0.0.1 --port 8000 --reload
```

Buka `http://localhost:8000` di browser macOS.

## Instalasi

```bash
cd gb200-log-ai
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Pada Windows PowerShell, aktifkan virtual environment dengan:

```powershell
.venv\Scripts\Activate.ps1
```

## Konfigurasi Gemini

Analisis dapat dijalankan tanpa API key melalui mode pre-filter lokal. Untuk
mengaktifkan analisis Gemini, export environment variable berikut:

```bash
export GEMINI_API_KEY="YOUR_GEMINI_API_KEY"
# Opsional, default: gemini-2.5-flash
export GEMINI_MODEL="gemini-2.5-flash"
```

Jangan menyimpan API key di source code atau commit `.env` ke repositori.

## Menjalankan Web App

```bash
cd gb200-log-ai
source .venv/bin/activate
uvicorn src.web_app:app --host 0.0.0.0 --port 8000 --reload
```

Buka `http://localhost:8000`.

Web app menyediakan:

- Upload satu atau beberapa arsip `.tar.gz`
- Pemilihan identitas rack / node / tray
- Redaksi IP/MAC atau override untuk penggunaan internal
- Hasil diagnosis beserta severity dan subsistem
- Penyimpanan SQLite
- Forum diskusi insiden dan status eskalasi

Tombol **Uji Sample GB200** dapat digunakan untuk mencoba diagnosis dengan
arsip contoh `samples/sample-gb200-diag.tar.gz`.

## Menjalankan CLI

Memproses satu atau beberapa arsip:

```bash
python -m src.main \
  --archives incoming/23E400537-after-onekeylog.tar.gz \
  --out-dir outputs
```

Memproses seluruh arsip dalam satu folder:

```bash
python -m src.main --input-dir incoming --out-dir outputs
```

Menggunakan model Gemini tertentu:

```bash
python -m src.main \
  --input-dir incoming \
  --out-dir outputs \
  --model gemini-2.5-flash
```

Opsi `--no-redact` menonaktifkan redaksi IP/MAC:

```bash
python -m src.main --input-dir incoming --no-redact
```

## Struktur Output

Setiap arsip menghasilkan folder berdasarkan nama file:

```text
outputs/
|-- <nama-arsip>/
|   |-- report.md
|   `-- report.json
`-- BATCH_SUMMARY.md
```

Laporan JSON memuat severity, subsistem, dugaan root cause, komponen terdampak,
bukti log, checklist verifikasi L1, dan catatan eskalasi L2.

## GitHub Actions

Workflow `.github/workflows/analyze-gb200-logs.yml` dijalankan ketika:

- Ada arsip `.tar.gz` baru atau diperbarui di `incoming/`
- Workflow dijalankan secara manual melalui **Actions**
- Arsip dipilih dari folder yang ditentukan pada input manual

Tambahkan `GEMINI_API_KEY` sebagai repository secret agar workflow menggunakan
analisis Gemini:

1. Buka **Settings > Secrets and variables > Actions**
2. Buat repository secret bernama `GEMINI_API_KEY`
3. Jalankan workflow **Batch Analyze GB200 Log Archives**

Workflow mengunggah seluruh isi `outputs/` sebagai artifact GitHub Actions.

## Subsistem yang Didukung

- `GPU_COMPUTE`
- `NVLINK_FABRIC`
- `GRACE_HOST_OS`
- `BMC_POWER_THERMAL`
- `HEALTHY_OR_INCONCLUSIVE`

## Keamanan dan Privasi

- Arsip diproses secara lokal atau melalui Gemini hanya untuk operasi analisis.
- Redaksi IP dan MAC aktif secara default.
- API key tidak boleh dikomit ke Git.
- Arsip diagnostik dapat berisi data operasional sensitif. Gunakan environment
  internal yang sesuai dengan kebijakan organisasi.

## Lisensi

Tambahkan lisensi proyek sebelum penggunaan atau distribusi publik.
