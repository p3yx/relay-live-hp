@echo off
rem Hentikan engine (obs_engine.py) lalu server background port 8770.
rem Server jalan elevated, jadi file ini minta UAC dulu bila belum elevated.
net session >nul 2>&1 && goto :run
powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0'"
exit /b
:run
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -Method Post -TimeoutSec 5 http://127.0.0.1:8770/stop | Out-Null } catch {}"
powershell -NoProfile -Command "Get-NetTCPConnection -State Listen -LocalPort 8770 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }"
echo Engine control background dihentikan.
exit /b
