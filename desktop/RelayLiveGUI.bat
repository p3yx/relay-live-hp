@echo off
rem ============================================================
rem  Relay Live HP - Panel PC (GUI)
rem  Game Capture butuh Administrator, jadi file ini minta UAC dulu.
rem  GUI ini yang menjalankan engine_control.py / obs_engine.py,
rem  tidak perlu lagi start/stop lewat script terpisah.
rem ============================================================
net session >nul 2>&1 && goto :run
powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0'"
exit /b
:run
cd /d "%~dp0"
where pyw >nul 2>nul && (set "PYW=pyw") || (set "PYW=")
if defined PYW (
    start "" %PYW% "%~dp0relay_gui.py"
) else (
    where py >nul 2>nul && (set "PY=py") || (set "PY=python")
    start "" %PY% "%~dp0relay_gui.py"
)
exit /b
