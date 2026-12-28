@echo off
rem ============================================================
rem  Relay Live HP - start kontrol desktop
rem  1) engine_control.py (port 8770) bila belum jalan
rem  2) tampilkan status relay di HP (port 8768)
rem  Pakai: start-relay.bat [nopause]
rem ============================================================
rem Game Capture butuh Administrator (integritas sama dengan game),
rem jadi file ini meminta UAC dulu bila belum elevated. Server yang
rem menyala dari sini otomatis elevated dan engine turunannya juga.
net session >nul 2>&1 && goto :run
if "%~1"=="" (powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0'") else (powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0' -ArgumentList '%*'")
exit /b
:run
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py") || (set "PY=python")

%PY% -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8770/health', timeout=2)" >nul 2>&1
if not errorlevel 1 goto already
echo Memulai engine_control.py (port 8770)...
start "Relay Engine Control" "%PY%" -u engine_control.py
timeout /t 2 /nobreak >nul
goto status

:already
echo Engine control sudah berjalan di port 8770.

:status
echo.
echo Status relay di HP:
%PY% relay_phone.py status
if errorlevel 1 echo HP belum terjangkau - buka aplikasi Relay Live HP di HP, pastikan satu WiFi/LAN dengan PC.

if /i "%~1"=="nopause" goto done
echo.
pause
:done
