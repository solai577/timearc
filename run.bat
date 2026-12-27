@echo off
setlocal
cd /d "%~dp0"

rem Preferred path: the desktop launcher opens TimeArc in its own app window.
if exist "%~dp0TimeArc.exe" (
  start "" "%~dp0TimeArc.exe"
  exit /b 0
)

rem Fallback if the launcher was not built: open the dashboard in a browser.
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 'http://127.0.0.1:8787/api/health'; if ($r.StatusCode -eq 200) { Start-Process 'http://127.0.0.1:8787/'; exit 0 } } catch {}; exit 1" >nul 2>&1
if %errorlevel%==0 exit /b 0

if not exist "data" mkdir "data"
start "TimeArc" /min python "%~dp0server.py"
exit /b 0
