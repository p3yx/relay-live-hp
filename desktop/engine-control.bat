@echo off
rem Kontrol obs_engine.py dari aplikasi mobile Relay Live HP (port 8770).
rem Versi BACKGROUND tanpa jendela: server jalan hidden (pythonw).
rem Game Capture butuh Administrator - minta UAC dulu bila belum elevated.
rem Berhenti: stop-relay.bat
net session >nul 2>&1 && goto :run
if "%~1"=="" (powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0'") else (powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0' -ArgumentList '%*'")
exit /b
:run
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py") || (set "PY=python")
powershell -NoProfile -Command "$w=(Get-Command pyw -ErrorAction SilentlyContinue); if(-not $w){$w=(Get-Command pythonw -ErrorAction SilentlyContinue)}; if($w){ Start-Process -FilePath $w.Source -ArgumentList '-u engine_control.py' -WorkingDirectory '%~dp0' -WindowStyle Hidden } else { Start-Process -FilePath '%PY%' -ArgumentList '-u engine_control.py' -WorkingDirectory '%~dp0' -WindowStyle Hidden }"
echo Engine control berjalan di background (port 8770), tanpa jendela.
exit /b
