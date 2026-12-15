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
   - Generator log GB200 berbasis timestamp ISO-8601 *live time* lokal untuk `SEL`, `SDR`, `onekeylog`, `nvidia-bug-report`, `NVDebug` (`nvdebug_gb200_bundle`), dan `XID` dengan mode *Auto-Tick*, unduh `.tar.gz`, serta analisa langsung ke AI Triage.
   - Chatbot AI multi-provider (**Claude API (Anthropic)**, **Gemini API**, **Qwen API / Ollama Lokal**, **Qwen Code CLI**, dan **Local Fallback** otomatis) dengan dropdown **Konteks Rack** (`#chatRackSelect`) agar jawaban selalu terkunci pada file log rack yang dipilih. Konfigurasi API key & model (termasuk `ANTHROPIC_API_KEY` / `CLAUDE_MODEL`) dapat diatur melalui environment atau modal **AI Config** di UI.

4. **Database Ringan (SQLite Saja) & Anti-Disconnect**:
   - Seluruh riwayat hasil diagnosa disimpan otomatis di file SQLite lokal (`data/triage_history.db`) dengan mode WAL (*Write-Ahead Logging*), lengkap dengan tombol **🗑 Hapus** per item dan **🗑 Hapus Semua**.
   - Dilengkapi supervisor [run_forever.py](file:///Users/mmv/Documents/log-analis/run_forever.py) (`--timeout-keep-alive 65` + auto-restart) dan heartbeat UI.

5. **Dukungan Multi-Platform Terpisah (NVIDIA GB200 & KAYTUS Server)**:
   - **Sidebar & Dashboard Ringkasan**: Navigasi terpisah untuk **NVIDIA GB200 NVL72** dan **KAYTUS Server (NF5468/G7, KR2280V2, KR2290, KR4246)** beserta KPI ringkasan dan ringkasan `GET /api/dashboard/summary`.
   - **Katalog KAYTUS Terpisah (`app/kaytus_catalog.py`)**: Menggunakan *SNMP Trap Alert Reference Library for KAYTUS Servers V1.0* dan *SNMP Get & Set OID Reference Library for KAYTUS Servers V1.0* (Enterprise OID `1.3.6.1.4.1.37945`, endpoint `GET /api/catalog/kaytus`), terpisah dari `Xid-Catalog.xlsx` milik GB200.
   - **Take Action SOP KAYTUS (`SOP-STORAGE-SERVER-002`)**: Setiap diagnosa KAYTUS otomatis menyertakan langkah mitigasi SNMP Trap serta panduan **Verifikasi LED Indicator & Escalation Matrix** (Minor → L2, Major/Critical → Aivres/KAYTUS Support).
   - **Skenario Live Generator KAYTUS**: Termasuk `kaytus_onekeylog_psu_thermal`, `kaytus_pcie_gpu_aer`, `kaytus_memory_ecc`, dan `kaytus_onekeylog_ecc_pcie` (Memory Uncorrectable ECC + PCIe Bus Fatal).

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
│   ├── kaytus_catalog.py                # Katalog SNMP OID & Trap Alert KAYTUS V1.0 + SOP LED/Escalation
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

### Langkah 1B: Setup AI Provider Qwen di Windows (Opsional, Direkomendasikan)
Aplikasi mendukung **Qwen Code CLI** (`qwen -p`), **Qwen / DashScope API**, **Ollama lokal**, maupun **Gemini API**:

**Opsi 1 — Qwen Code CLI (via PowerShell):**
```powershell
irm https://qwen-code-assets.oss-cn-hangzhou.aliyuncs.com/installation/install-qwen-standalone.ps1 | iex
# Restart PowerShell, lalu jalankan:
qwen
# Di dalam sesi qwen ketik /auth untuk login akun Qwen Plus/Pro atau API key
```
Lalu di `.env`, set `AI_PROVIDER=qwen_cli` (dan kosongkan `GEMINI_API_KEY=`).

**Opsi 2 — Ollama Lokal di Windows (100% Offline, Tanpa API Key):**
1. Install Ollama di Windows ([ollama.com/download/windows](https://ollama.com/download/windows)) atau via PowerShell:
   ```powershell
   winget install Ollama.Ollama
   ```
2. Tarik model Qwen lokal dan pastikan layanan Ollama aktif di port `11434`:
   ```powershell
   ollama pull qwen2.5:7b
   # Cek model terpasang:
   ollama list
   ```
3. Set konfigurasi berikut di file `.env`:
   ```ini
   AI_PROVIDER=qwen_api
   QWEN_API_KEY=
   QWEN_BASE_URL=http://localhost:11434/v1
   QWEN_MODEL=qwen2.5:7b
   GEMINI_API_KEY=
   ```

**Opsi 3 — Qwen / DashScope Cloud API:**
- Di `.env` (atau langsung via tombol **AI Config** di UI), isi:
  - `AI_PROVIDER=qwen_api`
  - `QWEN_API_KEY=sk-...`
  - `QWEN_BASE_URL=https://dashscope-intl.aliyuncs.com/compatible-mode/v1`
  - `QWEN_MODEL=qwen-plus`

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

# AI Provider Mode: qwen_cli | qwen_api | auto | gemini
AI_PROVIDER=qwen_cli
QWEN_CLI_PATH=qwen
QWEN_API_KEY=
QWEN_BASE_URL=https://dashscope-intl.aliyuncs.com/compatible-mode/v1
QWEN_MODEL=qwen-plus

# Opsional: isi Gemini API Key jika ingin memakai Gemini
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

### Langkah 4: Menjalankan Aplikasi di Windows (Anti-Disconnect & Auto-Restart)
Secara bawaan Uvicorn menutup koneksi HTTP idle setelah 5 detik (`--timeout-keep-alive 5`). Selain itu, **jangan jalankan `uvicorn main:app --reload` tanpa `--reload-exclude "data/*"`**, karena penulisan database SQLite (`data\triage_history.db*`) atau hasil generate log di `data\` akan memicu reloader dan menghentikan/memutus web server saat proses berlangsung. Pada Windows CMD/PowerShell, mode *QuickEdit* atau terminal yang tertutup juga dapat membekukan/menghentikan proses server.

Gunakan **`run_forever.py`** (atau klik dua kali `deploy\windows\start_gb200_triage.bat`) yang sudah mengatur `--timeout-keep-alive 65`, menonaktifkan freeze *QuickEdit* Windows, dan otomatis me-restart Uvicorn jika berhenti:

```powershell
python run_forever.py
```

Atau langsung menjalankan `main.py` (sudah terkonfigurasi `timeout_keep_alive=65`):

```powershell
python main.py
```

Setelah server berjalan:
1. Buka browser dan akses: **`http://localhost:8000`**
2. Cek indikator **Server: Online** di pojok kanan atas UI (melakukan heartbeat otomatis ke `/health` setiap 25 detik).
3. Klik **"Uji Sample GB200"** di panel kiri untuk menguji ekstraksi bundle `.tar.gz`, masking IP/MAC, bitmask decode `XID 149/145`, pencocokan `XID Parsing Policy`, dan penyimpanan ke SQLite **Riwayat Hasil Diagnosa**.
4. Buka tab **"Live Log Generator & Chatbot"** untuk mencoba generator log *live time* dan Chatbot AI (jika `GEMINI_API_KEY` belum diisi, Chatbot otomatis menggunakan engine fallback lokal berbasis `Xid-Catalog.xlsx`).
5. Untuk mengisi `GEMINI_API_KEY` tanpa restart server, klik tombol **"AI Config"** di pojok kanan atas UI.

### Langkah 5: Menjalankan Otomatis di Background Windows (Service / Startup)
Agar server tetap hidup terus-menerus meskipun terminal ditutup, user logout, atau komputer restart:

**Opsi A — Script Otomatis Task Scheduler (1 Perintah PowerShell Administrator, tanpa tool tambahan):**
```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\windows\install_windows_task.ps1
```
Script ini otomatis mendaftarkan `NVIDIA_GB200_Log_Triage` agar berjalan di background saat Windows startup menggunakan `pythonw.exe run_forever.py` dengan auto-restart tanpa batas waktu.

**Opsi B — Menggunakan NSSM (Non-Sucking Service Manager):**
1. Unduh [NSSM](https://nssm.cc/download) dan ekstrak `nssm.exe` (misal ke `C:\Tools\nssm.exe`).
2. Jalankan PowerShell sebagai **Administrator**:
   ```powershell
   nssm install GB200Triage "C:\Apps\log-analis\.venv\Scripts\python.exe" "C:\Apps\log-analis\run_forever.py"
   nssm set GB200Triage AppDirectory "C:\Apps\log-analis"
   nssm set GB200Triage AppStdout "C:\Apps\log-analis\data\service_stdout.log"
   nssm set GB200Triage AppStderr "C:\Apps\log-analis\data\service_stderr.log"
   nssm start GB200Triage
   ```
3. Buka port `8000` di Windows Defender Firewall jika perlu diakses dari jaringan internal:
   ```powershell
   New-NetFirewallRule -DisplayName "NVIDIA GB200 Triage 8000" -Direction Inbound -LocalPort 8000 -Protocol TCP -Action Allow
   ```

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
