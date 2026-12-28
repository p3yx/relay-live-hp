@echo off
rem Kontrol obs_engine.py dari aplikasi mobile Relay Live HP (port 8770).
rem Jalankan file ini di PC, lalu tekan "Jalankan Engine" di aplikasi HP.
rem Game Capture butuh Administrator - minta UAC dulu bila belum elevated.
net session >nul 2>&1 && goto :run
if "%~1"=="" (powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0'") else (powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0' -ArgumentList '%*'")
exit /b
:run
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py") || (set "PY=python")
%PY% -u engine_control.py %*
pause
