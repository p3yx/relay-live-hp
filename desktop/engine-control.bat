@echo off
rem Kontrol obs_engine.py dari aplikasi mobile Relay Live HP (port 8770).
rem Jalankan file ini di PC, lalu tekan "Jalankan Engine" di aplikasi HP.
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py") || (set "PY=python")
%PY% -u engine_control.py %*
pause
