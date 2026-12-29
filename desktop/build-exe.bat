@echo off
rem Build RelayLiveHP.exe dari relay_gui.py (PyInstaller).
rem Hasil: desktop\dist\RelayLiveHP.exe  (onefile, ikon khusus, minta Admin/UAC untuk Game Capture)
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py") || (set "PY=python")
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --uac-admin ^
  --name RelayLiveHP --icon relay_icon.ico ^
  --add-data "relay_icon.png;." relay_gui.py
echo.
echo Selesai: %~dp0dist\RelayLiveHP.exe
pause
