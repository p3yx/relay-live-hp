@echo off
rem ============================================================
rem  Relay Live HP - start kontrol desktop (BACKGROUND, tanpa jendela)
rem  Server engine_control.py dijalankan hidden (pythonw) port 8770.
rem  Game Capture butuh Administrator, jadi file ini minta UAC dulu.
rem  Berhenti: jalankan stop-relay.bat
rem ============================================================
net session >nul 2>&1 && goto :run
if "%~1"=="" (powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0'") else (powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0' -ArgumentList '%*'")
exit /b
:run
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py") || (set "PY=python")

%PY% -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8770/health', timeout=2)" >nul 2>&1
if not errorlevel 1 goto already
powershell -NoProfile -Command "$w=(Get-Command pyw -ErrorAction SilentlyContinue); if(-not $w){$w=(Get-Command pythonw -ErrorAction SilentlyContinue)}; if($w){ Start-Process -FilePath $w.Source -ArgumentList '-u engine_control.py' -WorkingDirectory '%~dp0' -WindowStyle Hidden } else { Start-Process -FilePath '%PY%' -ArgumentList '-u engine_control.py' -WorkingDirectory '%~dp0' -WindowStyle Hidden }"
timeout /t 2 /nobreak >nul
goto status

:already
echo Engine control sudah berjalan di background (port 8770).

:status
%PY% relay_phone.py status > "%~dp0relay-status.txt" 2>&1
set "ST=%ERRORLEVEL%"
type "%~dp0relay-status.txt"
if not "%ST%"=="0" echo HP belum terjangkau - buka aplikasi Relay Live HP di HP, pastikan satu WiFi/LAN dengan PC.
exit /b
