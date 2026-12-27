@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo Stopping TimeArc...

rem Stop the tray agent first so it cannot reopen the app while we are closing.
taskkill /IM TimeArcTray.exe /F >nul 2>&1

rem Close only TimeArc's own app window (never your normal Chrome/Edge windows).
powershell -NoProfile -Command "$app = Get-CimInstance Win32_Process | Where-Object { ($_.Name -eq 'chrome.exe' -or $_.Name -eq 'msedge.exe') -and $_.CommandLine -match '(TimeArc|StayFree)\\AppProfile' }; $app | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1

rem Stop the background tracker using its recorded PID.
python -c "import tracker, subprocess; s=tracker.status(); p=s.get('pid'); alive=p and tracker._pid_alive(p); alive and subprocess.run(['taskkill','/PID',str(p),'/F'], capture_output=True); print('tracker stopped' if alive else 'tracker was not running')" 2>nul

rem Stop only our local server (python on 8787-8794); leaves other apps alone.
powershell -NoProfile -Command "$ports = 8787..8794; $pids = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $ports -contains $_.LocalPort } | Select-Object -ExpandProperty OwningProcess -Unique); $procs = @(Get-CimInstance Win32_Process | Where-Object { $pids -contains $_.ProcessId -and $_.Name -match '^python' }); $procs | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
echo Done. Your history stays in data\usage.db.
