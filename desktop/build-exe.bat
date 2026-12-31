@echo off
rem Build RelayLive.exe dari relay_gui.py (PyInstaller).
rem Hasil: desktop\dist\RelayLive.exe  (onefile, ikon khusus, minta Admin/UAC untuk Game Capture)
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py") || (set "PY=python")
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --uac-admin ^
  --name RelayLive --icon relay_icon.ico ^
  --add-data "relay_icon.png;." relay_gui.py
echo.
echo Selesai: %~dp0dist\RelayLive.exe
pause
