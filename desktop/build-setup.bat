@echo off
rem Build RelayLive.exe lalu RelayLive-Setup.exe (installer untuk PC baru).
rem Hasil: desktop\dist\RelayLive.exe dan desktop\dist\RelayLive-Setup.exe
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py") || (set "PY=python")

echo [1/3] Build panel RelayLive.exe ...
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --uac-admin ^
  --name RelayLive --icon relay_icon.ico ^
  --add-data "relay_icon.png;." relay_gui.py
if errorlevel 1 goto :fail

echo [2/3] Bungkus payload instalasi ...
%PY% make_payload.py
if errorlevel 1 goto :fail

echo [3/3] Build RelayLive-Setup.exe ...
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name RelayLive-Setup --icon relay_icon.ico ^
  --add-data "payload.zip;." setup_installer.py
if errorlevel 1 goto :fail

echo.
echo Selesai:
echo   %~dp0dist\RelayLive.exe
echo   %~dp0dist\RelayLive-Setup.exe
pause
exit /b 0

:fail
echo BUILD GAGAL - lihat pesan di atas.
pause
exit /b 1
