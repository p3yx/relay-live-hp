@echo off
rem Build RelayLiveHP.exe lalu RelayLiveHP-Setup.exe (installer untuk PC baru).
rem Hasil: desktop\dist\RelayLiveHP.exe dan desktop\dist\RelayLiveHP-Setup.exe
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py") || (set "PY=python")

echo [1/3] Build panel RelayLiveHP.exe ...
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --uac-admin ^
  --name RelayLiveHP --icon relay_icon.ico ^
  --add-data "relay_icon.png;." relay_gui.py
if errorlevel 1 goto :fail

echo [2/3] Bungkus payload instalasi ...
%PY% make_payload.py
if errorlevel 1 goto :fail

echo [3/3] Build RelayLiveHP-Setup.exe ...
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name RelayLiveHP-Setup --icon relay_icon.ico ^
  --add-data "payload.zip;." setup_installer.py
if errorlevel 1 goto :fail

echo.
echo Selesai:
echo   %~dp0dist\RelayLiveHP.exe
echo   %~dp0dist\RelayLiveHP-Setup.exe
pause
exit /b 0

:fail
echo BUILD GAGAL - lihat pesan di atas.
pause
exit /b 1
