#!/usr/bin/env bash
set -euo pipefail

VM_NAME="${1:-ubuntu}"
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

if ! command -v limactl >/dev/null 2>&1; then
  echo "Error: limactl tidak ditemukan. Install via: brew install lima"
  exit 1
fi

echo "==> Mengecek VM Lima '$VM_NAME'..."
if ! limactl list -q | grep -qx "$VM_NAME"; then
  echo "VM '$VM_NAME' belum ada. Membuat VM Ubuntu baru..."
  limactl create --name="$VM_NAME" template://ubuntu
fi

STATUS="$(limactl list --format '{{.Status}}' "$VM_NAME" 2>/dev/null || true)"
if [ "$STATUS" != "Running" ]; then
  echo "==> Menyalakan VM '$VM_NAME'..."
  limactl start "$VM_NAME"
fi

echo "==> Menyiapkan Python venv & menginstall requirements.txt di dalam '$VM_NAME'..."
limactl shell "$VM_NAME" --workdir "$APP_DIR" -- bash -lc '
  set -euo pipefail
  if ! command -v python3 >/dev/null 2>&1 || ! python3 -m venv --help >/dev/null 2>&1; then
    sudo apt-get update -y
    sudo apt-get install -y python3 python3-venv python3-pip
  fi
  if [ ! -d .venv-ubuntu ]; then
    python3 -m venv .venv-ubuntu
  fi
  source .venv-ubuntu/bin/activate
  python -m pip install --upgrade pip
  pip install -r requirements.txt
  python -m unittest discover -s tests -v
  echo "==> Semua requirements & test OK! Menjalankan server di http://0.0.0.0:8000 ..."
  python run_forever.py
'
