@echo off
net session >nul 2>&1 && goto :run
echo Meminta izin administrator...
if "%~1"=="" (powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0'") else (powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0' -ArgumentList '%*'")
exit /b
:run
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py") || (set "PY=python")
%PY% -u obs_engine.py %*
echo.
echo Kode keluar: %errorlevel%
pause
