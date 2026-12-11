# GB200 Log AI

GB200 Log AI adalah aplikasi untuk menganalisis arsip diagnostik NVIDIA GB200
berformat `.tar.gz`, melakukan triase otomatis, menyimpan hasil diagnosis, dan
menyediakan forum kolaborasi untuk eskalasi NOC / L1 / L2.

Aplikasi dapat berjalan sepenuhnya dengan pre-filter lokal. Deka LLM API
opsional digunakan untuk korelasi bukti dan analisis yang lebih mendalam.
Saat analisis AI aktif, aplikasi membaca
`gb200-log-ai/dokumen_xid/SOP GB200 All.pdf` dan
`gb200-log-ai/dokumen_xid/Xid-Catalog.xlsx` secara lokal, lalu mengirim cuplikan
yang relevan sebagai acuan SOP dan XID. Fallback lokal tetap berbasis aturan
deterministik dan tidak menggunakan seluruh isi dokumen.

## Fitur Utama

- Ekstraksi aman arsip `.tar.gz`
- Deteksi anomali pada log GPU, NVLink, host OS, BMC, daya, dan thermal
- Diagnosis berbasis knowledge base untuk link/transceiver, GPU, fan/rail/thermal, dan PSU/power shelf
- Langkah penanganan L1 berurutan dengan verifikasi dan batas eskalasi OEM
- Inventaris dan pembacaan file HMC, SDR, SDL, dan SEL berbasis teks di arsip diagnostik
- Redaksi IP dan MAC secara default
- Analisis AI terstruktur menggunakan endpoint OpenAI-compatible Deka LLM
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
    |-- dokumen_xid/           # SOP dan katalog XID lokal untuk referensi
    |   |-- SOP GB200 All.pdf
    |   `-- Xid-Catalog.xlsx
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
- Deka API key dan nama model hanya diperlukan untuk analisis AI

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

## Instalasi di Linux

```bash
cd gb200-log-ai
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## Instalasi di Windows (PowerShell)

```powershell
cd .\gb200-log-ai
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Jika aktivasi diblokir oleh execution policy, izinkan script hanya untuk sesi
PowerShell saat ini, lalu aktifkan ulang:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Setelah environment aktif, jalankan perintah dari direktori `gb200-log-ai`.

## Konfigurasi Gemini atau Deka

Tanpa API key, aplikasi memakai mode pre-filter lokal. Untuk memakai Gemini,
buat API key di [Google AI Studio](https://aistudio.google.com/apikey), lalu
atur variabel berikut di terminal yang sama sebelum menjalankan aplikasi. Model
default adalah `gemini-2.5-flash`; `GEMINI_BASE_URL` bersifat opsional.

```bash
export GEMINI_API_KEY="YOUR_GEMINI_API_KEY"
export GEMINI_MODEL="gemini-2.5-flash"
```

Di Windows PowerShell:

```powershell
$env:GEMINI_API_KEY = "YOUR_GEMINI_API_KEY"
$env:GEMINI_MODEL = "gemini-2.5-flash"
```

Jika ingin menggunakan Deka, atur variabel berikut sebagai gantinya. Gemini
dipilih bila `GEMINI_API_KEY` dan `DEKA_API_KEY` sama-sama tersedia.

```bash
export DEKA_API_KEY="YOUR_DEKA_API_KEY"
export DEKA_BASE_URL="https://dekallm.cloudeka.ai/v1"
export DEKA_MODEL="YOUR_DEKA_MODEL"
```

```powershell
$env:DEKA_API_KEY = "YOUR_DEKA_API_KEY"
$env:DEKA_BASE_URL = "https://dekallm.cloudeka.ai/v1"
$env:DEKA_MODEL = "YOUR_DEKA_MODEL"
```

Jangan menyimpan API key di source code atau commit `.env` ke repositori.
Pastikan model tersedia untuk akun Anda. Permintaan API berisi potongan log yang
telah direduksi serta cuplikan SOP/XID yang relevan; pastikan penggunaan layanan
eksternal sesuai kebijakan data Anda.

## Menjalankan Web App

Di Linux:

```bash
cd gb200-log-ai
source .venv/bin/activate
uvicorn src.web_app:app --host 0.0.0.0 --port 8000 --reload
```

Di Windows PowerShell:

```powershell
cd .\gb200-log-ai
.\.venv\Scripts\Activate.ps1
python -m uvicorn src.web_app:app --host 0.0.0.0 --port 8000 --reload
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

Jalankan dari direktori `gb200-log-ai` setelah mengaktifkan virtual
environment. Contoh berikut menggunakan satu baris agar bisa dipakai di Linux
dan Windows PowerShell.

Memproses satu atau beberapa arsip:

```text
python -m src.main --archives incoming/23E400537-after-onekeylog.tar.gz --out-dir outputs
```

Memproses seluruh arsip dalam satu folder:

```text
python -m src.main --input-dir incoming --out-dir outputs
```

Memilih model Deka tertentu (juga dapat diatur melalui `DEKA_MODEL`):

```text
python -m src.main --input-dir incoming --out-dir outputs --model YOUR_DEKA_MODEL
```

Opsi `--no-redact` menonaktifkan redaksi IP/MAC:

```text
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

Tambahkan `DEKA_API_KEY` sebagai repository secret agar workflow menggunakan
analisis Deka. Tambahkan repository variable `DEKA_MODEL` dengan model yang
diaktifkan di akun Anda; `DEKA_BASE_URL` opsional dan default-nya
`https://dekallm.cloudeka.ai/v1`:

1. Buka **Settings > Secrets and variables > Actions**
2. Buat repository secret bernama `DEKA_API_KEY`
3. Jalankan workflow **Batch Analyze GB200 Log Archives**

Workflow mengunggah seluruh isi `outputs/` sebagai artifact GitHub Actions.

## Subsistem yang Didukung

- `GPU_COMPUTE`
- `NVLINK_FABRIC`
- `GRACE_HOST_OS`
- `BMC_POWER_THERMAL`
- `HEALTHY_OR_INCONCLUSIVE`

## Keamanan dan Privasi

- Arsip diproses secara lokal atau dikirim ke Deka untuk operasi analisis jika API diaktifkan.
- Redaksi IP dan MAC aktif secara default.
- API key tidak boleh dikomit ke Git.
- Arsip diagnostik dapat berisi data operasional sensitif. Gunakan environment
  internal yang sesuai dengan kebijakan organisasi.

## Lisensi

Tambahkan lisensi proyek sebelum penggunaan atau distribusi publik.