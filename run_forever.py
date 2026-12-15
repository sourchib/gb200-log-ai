"""Cross-platform auto-restart supervisor for NVIDIA GB200 Log Collector & AI Triage.

Keeps Uvicorn running continuously on Windows, Linux, and macOS:
- Sets keep-alive timeout to 65s so idle connections are not dropped every 5s.
- Automatically restarts Uvicorn if the process exits unexpectedly.
- Forces 1 worker when running on Windows/SQLite to prevent file lock contention.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _disable_windows_quick_edit() -> None:
    """Prevent Windows CMD/PowerShell QuickEdit clicks from freezing Uvicorn stdout."""
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-10)  # STD_INPUT_HANDLE
        mode = ctypes.c_ulong()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            # Clear ENABLE_QUICK_EDIT_MODE (0x0040), set ENABLE_EXTENDED_FLAGS (0x0080)
            new_mode = (mode.value & ~0x0040) | 0x0080
            kernel32.SetConsoleMode(handle, new_mode)
    except Exception:
        pass


def main() -> int:
    _disable_windows_quick_edit()

    try:
        import fastapi  # noqa: F401
        import uvicorn  # noqa: F401
    except ImportError as exc:
        print(
            f"[supervisor] Missing dependency ({exc}). "
            f"Run: \"{sys.executable}\" -m pip install -r requirements.txt",
            flush=True,
        )
        return 1

    host = os.getenv("HOST", "0.0.0.0")
    port = os.getenv("PORT", "8000")
    log_level = os.getenv("LOG_LEVEL", "info").lower()

    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "main:app",
        "--host",
        host,
        "--port",
        port,
        "--workers",
        "1",
        "--timeout-keep-alive",
        "65",
        "--timeout-graceful-shutdown",
        "30",
        "--proxy-headers",
        "--forwarded-allow-ips",
        "*",
        "--log-level",
        log_level,
    ]

    stop_requested = False
    child: subprocess.Popen | None = None

    def _handle_signal(signum, _frame):
        nonlocal stop_requested
        stop_requested = True
        if child and child.poll() is None:
            child.terminate()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    restart_delay = 2
    while not stop_requested:
        print(
            f"[supervisor] Starting GB200 Triage server on http://{host}:{port} ...",
            flush=True,
        )
        child = subprocess.Popen(cmd, cwd=str(BASE_DIR))
        exit_code = child.wait()
        if stop_requested:
            print("[supervisor] Shutdown requested. Exiting cleanly.", flush=True)
            return 0
        print(
            f"[supervisor] Uvicorn exited with code {exit_code}. "
            f"Restarting automatically in {restart_delay}s...",
            flush=True,
        )
        time.sleep(restart_delay)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
