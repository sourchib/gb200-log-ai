# NVIDIA GB200 Log Collector, Generator & AI Triage

Aplikasi web siap-production berbasis **Python (FastAPI + Uvicorn)** dan **SQLite** (bawaan Python, tanpa perlu install database eksternal) yang dapat dijalankan langsung di **Windows**, **macOS**, maupun **Linux/Docker**.

Aplikasi ini dirancang khusus untuk pengambilan log universal (`onekeylog`, `nvidia-bug-report`, `BMC SEL`, `SDR`, `XID`, dan format file apa pun), generator log GB200 berbasis *live time*, pemetaan XID ke **SOP & Action Taken** berdasarkan `Xid-Catalog.xlsx`, serta **Chatbot AI** terintegrasi **Gemini API** (dengan fallback lokal otomatis jika `GEMINI_API_KEY` belum diisi atau offline).

---

## Fitur Utama

1. **Pengambilan & Ekstraksi Log Universal**:
   - Mendukung *drag & drop* multi-file untuk `.tar.gz`, `.tgz`, `.tar`, `.zip`, `.gz`, `.xz`, `.bz2`, `.log`, `.txt`, `.json`, `.csv`, `.out`, hingga file tanpa ekstensi.
   - Mendukung pengambilan dari direktori/path lokal server yang tervalidasi keamanannya (`LOCAL_COLLECTOR_ROOTS`).
   - Proteksi *path traversal*, skip symlink/hardlink pada arsip tar, batas ukuran arsip/dekompresi (*zip-bomb protection*), dan fallback decoding UTF-8 / Latin-1.
   - Masking IPv4, IPv6, dan MAC address secara default (dapat dinonaktifkan dengan opsi **Nonaktifkan redaksi IP/MAC (khusus internal)**).

2. **Mesin Aturan `Xid-Catalog.xlsx` & Fallback Bawaan**:
   - Memuat sheet `XIDs`, `Guidance Classes`, `XID 144-150 Decode`, dan `XID Parsing Policy`.
   - Otomatis melakukan bitmask decode `IntrInfo` (`V1 <R575` & `V2 >=R575`) dan `Error Status` hex untuk XID NVLink5 `144–150`.
   - Mencocokkan kombinasi XID pada `XID Parsing Policy` sesuai `Priority Order` (termasuk override `XID 154`).
   - Menghasilkan urutan **SOP & Action Taken** (`Tenant In-Operation Action`, `Tenant Investigatory Action`, dan Verifikasi) beserta resolusi lengkap dari `Guidance Classes`.
   - Dilengkapi **fallback katalog bawaan** (`app/fallback_catalog.py`) agar aplikasi tetap berjalan walau file `Xid-Catalog.xlsx` belum diletakkan di folder kerja.

3. **Live Log Generator & Chatbot AI**:
   - Generator log GB200 berbasis timestamp ISO-8601 *live time* untuk `SEL`, `SDR`, `onekeylog`, `nvidia-bug-report`, dan `XID` dengan mode *Auto-Tick*, unduh `.tar.gz`, serta analisa langsung ke AI Triage.
   - Chatbot AI terintegrasi Gemini API (`GEMINI_API_KEY` via `.env` atau modal **AI Config** di UI) dengan konteks diagnosa aktif, SOP, dan cuplikan log terpilih.

4. **Database Ringan (SQLite Saja)**:
   - Seluruh riwayat hasil diagnosa disimpan otomatis di file SQLite lokal (`data/triage_history.db`) dengan mode WAL (*Write-Ahead Logging*). Tidak memerlukan PostgreSQL, MySQL, atau Redis.

---

## Struktur Proyek

```text
.
├── main.py                              # Entrypoint FastAPI + Uvicorn
├── requirements.txt                     # Dependensi Python
├── .env.example                         # Contoh konfigurasi environment
├── Xid-Catalog.xlsx                     # Katalog resmi aturan XID NVIDIA
├── Dockerfile                           # Container image production (non-root)
├── docker-compose.yml                   # Orkestrasi Docker + healthcheck
├── app/
│   ├── __init__.py
│   ├── config.py                        # Settings, AI runtime config & structured logging
│   ├── models.py                        # Skema Pydantic
│   ├── fallback_catalog.py              # Snapshot fallback katalog XID bawaan
│   ├── xid_catalog.py                   # Loader Excel + bitmask decoder + policy matcher
│   ├── log_parser.py                    # Universal archive extractor, redactor & parser
│   ├── log_generator.py                 # Live-time GB200 log & bundle generator
│   ├── ai_service.py                    # Gemini REST client & fallback lokal deterministik
│   ├── storage.py                       # SQLite persistence (data/triage_history.db)
│   └── sample_data.py                   # Sample bundle untuk "Uji Sample GB200"
├── templates/index.html                 # UI dark-mode modern
├── static/
│   ├── css/styles.css
│   └── js/app.js
├── deploy/
│   ├── systemd/gb200-triage.service     # Unit systemd production (Linux)
│   └── nginx/gb200-triage.conf          # Reverse proxy Nginx
├── data/
│   ├── triage_history.db                # Database SQLite (otomatis dibuat saat start)
│   └── generated/                       # Bundle .tar.gz hasil Live Log Generator
└── tests/test_app.py                    # Pengujian unit & integrasi API
```

---

## Panduan Menjalankan di Windows (SQLite Saja)

### Prasyarat di Windows
- **Windows 10 / Windows 11 / Windows Server**
- **Python 3.10+** (rekomendasi Python 3.11 atau 3.12 dari [python.org](https://www.python.org/downloads/windows/) — pastikan mencentang **"Add python.exe to PATH"** saat instalasi).
- Tidak perlu menginstall database apa pun karena **SQLite sudah terpasang otomatis di dalam Python (`sqlite3`)**.

### Langkah 1: Persiapan Virtual Environment & Dependensi (PowerShell)
Buka **PowerShell** di folder proyek (misal `C:\Apps\log-analis`), lalu jalankan:

```powershell
# 1. Masuk ke folder proyek
cd C:\Apps\log-analis

# 2. Buat virtual environment
python -m venv .venv

# 3. Aktifkan virtual environment
.\.venv\Scripts\Activate.ps1
# (Jika muncul error ExecutionPolicy, jalankan:
#  Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser)

# 4. Upgrade pip & install dependensi
python -m pip install --upgrade pip
pip install -r requirements.txt
```

> **Catatan untuk Command Prompt (CMD):**
> Untuk mengaktifkan venv di CMD, gunakan `.\.venv\Scripts\activate.bat`.
> Jika `pip install -r requirements.txt` di Windows gagal meng-compile salah satu extra opsional pada `uvicorn[standard]` karena tidak ada C++ Build Tools, install versi pure-Python berikut:
> ```powershell
> pip install fastapi uvicorn pydantic python-dotenv python-multipart httpx openpyxl jinja2 pytest
> ```

### Langkah 2: Konfigurasi `.env` di Windows
Salin `.env.example` menjadi `.env`:

```powershell
Copy-Item .env.example .env
```

Buka `.env` dengan Notepad/VS Code, lalu sesuaikan seperlunya untuk Windows:

```ini
APP_ENV=production
HOST=0.0.0.0
PORT=8000
LOG_LEVEL=INFO

# Opsional: isi Gemini API Key (bisa juga diisi langsung melalui tombol "AI Config" di UI)
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.5-flash

# Penyimpanan SQLite & Katalog
DATA_DIR=.\data
XID_CATALOG_PATH=.\Xid-Catalog.xlsx
DEFAULT_RACK_IDENTITY=CGK3A-RACK04-TRAY02

# Direktori lokal yang diizinkan untuk fitur "Ambil dari Direktori / Path Lokal"
ALLOW_LOCAL_COLLECTOR=true
LOCAL_COLLECTOR_ROOTS=.\data,C:\gb200-logs

# CORS (tambahkan IP/hostname server jika diakses dari komputer lain di jaringan)
CORS_ORIGINS=http://localhost:8000,http://127.0.0.1:8000
```

> **Catatan:** Pastikan folder `C:\gb200-logs` dibuat jika Anda memasukkannya ke `LOCAL_COLLECTOR_ROOTS`, atau cukup pakai default (tanpa baris `LOCAL_COLLECTOR_ROOTS`, aplikasi otomatis mengizinkan `.\data` dan folder `%TEMP%` Windows).

### Langkah 3: Pengujian Awal (Unit & Integration Test)
Sebelum menjalankan server, verifikasi bahwa seluruh modul (SQLite, `Xid-Catalog.xlsx`, parser, dan FastAPI endpoint) berjalan normal di Windows:

```powershell
python -m unittest discover -s tests -v
```

Pastikan semua test berstatus `ok` (`Ran 9 tests ... OK`).

### Langkah 4: Menjalankan Aplikasi di Windows
Untuk menjalankan server FastAPI + Uvicorn (SQLite langsung aktif di `data\triage_history.db`):

```powershell
uvicorn main:app --host 0.0.0.0 --port 8000
```

Atau langsung via Python:

```powershell
python main.py
```

Setelah server berjalan:
1. Buka browser dan akses: **`http://localhost:8000`**
2. Cek healthcheck API: **`http://localhost:8000/health`**
3. Klik **"Uji Sample GB200"** di panel kiri untuk menguji ekstraksi bundle `.tar.gz`, masking IP/MAC, bitmask decode `XID 149/145`, pencocokan `XID Parsing Policy`, dan penyimpanan ke SQLite **Riwayat Hasil Diagnosa**.
4. Buka tab **"Live Log Generator & Chatbot"** untuk mencoba generator log *live time* dan Chatbot AI (jika `GEMINI_API_KEY` belum diisi, Chatbot otomatis menggunakan engine fallback lokal berbasis `Xid-Catalog.xlsx`).
5. Untuk mengisi `GEMINI_API_KEY` tanpa restart server, klik tombol **"AI Config"** di pojok kanan atas UI.

### Langkah 5: Menjalankan Sebagai Background Service di Windows (Production)
Karena SQLite paling optimal dijalankan dengan 1 proses writer atau WAL mode pada satu host Windows, jalankan dengan `--workers 1` (default) agar tidak ada contention file lock di Windows:

**Opsi A — Menggunakan NSSM (Non-Sucking Service Manager, direkomendasikan):**
1. Unduh [NSSM](https://nssm.cc/download) dan ekstrak `nssm.exe` (misal ke `C:\Tools\nssm.exe`).
2. Jalankan PowerShell sebagai **Administrator**:
   ```powershell
   nssm install GB200Triage "C:\Apps\log-analis\.venv\Scripts\python.exe" "-m uvicorn main:app --host 0.0.0.0 --port 8000"
   nssm set GB200Triage AppDirectory "C:\Apps\log-analis"
   nssm set GB200Triage AppStdout "C:\Apps\log-analis\data\service_stdout.log"
   nssm set GB200Triage AppStderr "C:\Apps\log-analis\data\service_stderr.log"
   nssm start GB200Triage
   ```
3. Buka port `8000` di Windows Defender Firewall jika perlu diakses dari jaringan internal:
   ```powershell
   New-NetFirewallRule -DisplayName "NVIDIA GB200 Triage 8000" -Direction Inbound -LocalPort 8000 -Protocol TCP -Action Allow
   ```

**Opsi B — Menggunakan Windows Task Scheduler (tanpa tool tambahan):**
1. Buka **Task Scheduler** → **Create Task**.
2. Tab **General**: beri nama `GB200Triage`, pilih **Run whether user is logged on or not**.
3. Tab **Triggers**: tambahkan trigger **At startup**.
4. Tab **Actions**:
   - Program/script: `C:\Apps\log-analis\.venv\Scripts\python.exe`
   - Add arguments: `-m uvicorn main:app --host 0.0.0.0 --port 8000`
   - Start in: `C:\Apps\log-analis`

### Backup & Reset Database SQLite di Windows
- Lokasi database: `data\triage_history.db`.
- **Backup**: cukup salin `data\triage_history.db` (pastikan server berhenti atau salin bersama `triage_history.db-wal` jika ada).
- **Reset riwayat**: hentikan server, hapus `data\triage_history.db*`, lalu jalankan ulang server — database baru akan otomatis dibuat.

---

## Panduan Menjalankan di Linux / macOS / Docker

### 1. Lokal (Linux / macOS)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python3 -m unittest discover -s tests -v
uvicorn main:app --host 0.0.0.0 --port 8000
```

### 2. Docker Compose (Production)
```bash
export GEMINI_API_KEY="AIzaSy..."
docker compose up -d --build
docker compose ps
docker compose logs -f gb200-triage
```

### 3. Production Native Linux (`systemd` + `Nginx`)
1. Salin proyek ke `/opt/gb200-triage` dan siapkan `.venv` serta `.env`.
2. Pasang service systemd dari [deploy/systemd/gb200-triage.service](deploy/systemd/gb200-triage.service):
   ```bash
   sudo useradd --system --no-create-home --shell /usr/sbin/nologin gb200
   sudo chown -R gb200:gb200 /opt/gb200-triage
   sudo cp deploy/systemd/gb200-triage.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now gb200-triage
   ```
3. Pasang reverse proxy Nginx dari [deploy/nginx/gb200-triage.conf](deploy/nginx/gb200-triage.conf):
   ```bash
   sudo cp deploy/nginx/gb200-triage.conf /etc/nginx/sites-available/gb200-triage.conf
   sudo ln -s /etc/nginx/sites-available/gb200-triage.conf /etc/nginx/sites-enabled/
   sudo nginx -t && sudo systemctl reload nginx
   ```
