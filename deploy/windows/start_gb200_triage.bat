@echo off
setlocal
cd /d "%~dp0..\.."

if exist ".venv\Scripts\python.exe" (
    set "PY_EXE=.venv\Scripts\python.exe"
) else (
    set "PY_EXE=python"
)

echo Starting NVIDIA GB200 Log Collector ^& AI Triage (Auto-Restart Supervisor)...
"%PY_EXE%" run_forever.py
endlocal
