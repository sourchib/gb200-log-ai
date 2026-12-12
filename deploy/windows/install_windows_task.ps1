# Register NVIDIA GB200 Triage as an auto-starting, auto-restarting Windows Task
# Run PowerShell as Administrator:
#   powershell -ExecutionPolicy Bypass -File .\deploy\windows\install_windows_task.ps1

$ErrorActionPreference = "Stop"

$AppDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$VenvPy = Join-Path $AppDir ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $VenvPy)) {
    $VenvPy = Join-Path $AppDir ".venv\Scripts\python.exe"
}
if (-not (Test-Path $VenvPy)) {
    $VenvPy = (Get-Command python).Source
}

$Supervisor = Join-Path $AppDir "run_forever.py"
$TaskName = "NVIDIA_GB200_Log_Triage"

$Action = New-ScheduledTaskAction -Execute $VenvPy -Argument "`"$Supervisor`"" -WorkingDirectory $AppDir
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew

$Principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName

Write-Host "Task '$TaskName' berhasil dipasang dan dijalankan di background!" -ForegroundColor Green
Write-Host "Server akan tetap berjalan otomatis meski tidak ada request, terminal ditutup, atau Windows reboot."
Write-Host "Cek status: Get-ScheduledTask -TaskName $TaskName"
Write-Host "Akses Web UI: http://localhost:8000"
