@echo off
rem HP_IP: auto = cari otomatis, atau isi IP HP, contoh: set "HP_IP=192.168.0.232"
set "HP_IP=192.168.0.232"
rem 4000 = relay.sh biasa, 8000 = relay.sh -e
set "BITRATE=4000"
call "%~dp0live.bat" --hp %HP_IP% --bitrate %BITRATE%
