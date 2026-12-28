#!/usr/bin/env python3
"""
Kontrol Relay Live HP (aplikasi native, pengganti Termux + relay.sh)
dari desktop PC. Berbicara dengan server kontrol HTTP aplikasi di HP
(port 8768) — API yang sama yang dipakai UI di aplikasi mobile.

  python relay_phone.py status
  python relay_phone.py start
  python relay_phone.py stop
  python relay_phone.py add rtmp://push-rtmp-live3.tiktok.com/rtmp/KEY
  python relay_phone.py remove rtmp://...
  python relay_phone.py clear
  python relay_phone.py config scale=720v fps=30 bitrate=3500 encoder=auto
  python relay_phone.py log
  python relay_phone.py engine-status
  python relay_phone.py engine-start            # obs_engine.py di PC (encode di HP)
  python relay_phone.py engine-stop

IP HP dicari otomatis (mDNS wireless debugging lewat adb), fallback ke
192.168.0.232. Pakai --ip untuk memaksa IP tertentu.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

WIN = sys.platform == "win32"
CONTROL_PORT = 8768
ENGINE_PORT = 8770  # engine_control.py di PC yang sama
FALLBACK_IPS = ["192.168.0.232"]


def find_adb():
    local = Path(__file__).resolve().with_name("adb.exe" if WIN else "adb")
    candidates = [
        shutil.which("adb"),
        str(local) if local.is_file() else None,
        r"D:\apk tools\toolchain\android-sdk\platform-tools\adb.exe",
    ]
    return next((c for c in candidates if c), None)


def adb_ips():
    adb = find_adb()
    if not adb:
        return []
    for _ in range(3):
        try:
            text = subprocess.run([adb, "mdns", "services"], capture_output=True,
                                  text=True, errors="ignore", timeout=10).stdout
        except (OSError, subprocess.TimeoutExpired):
            return []
        ips = re.findall(r"_adb\S*\s+(\d+(?:\.\d+){3}):\d+", text)
        if ips:
            return ips
        time.sleep(2)
    return []


def http(ip, path, method="GET", timeout=5):
    req = urllib.request.Request(f"http://{ip}:{CONTROL_PORT}{path}", method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def find_phone(wanted):
    candidates = [wanted] if wanted != "auto" else []
    if wanted == "auto":
        for ip in adb_ips() + FALLBACK_IPS:
            if ip not in candidates:
                candidates.append(ip)
    for ip in candidates:
        try:
            http(ip, "/status.json", timeout=2)
            return ip
        except (OSError, urllib.error.URLError):
            continue
    sys.exit(
        "HP tidak ditemukan. Buka aplikasi Relay Live HP di HP dulu "
        "(kontrol HTTP port 8768), atau isi --ip <IP-HP>."
    )


def show_status(data):
    state = "BERHENTI"
    if data.get("running"):
        state = "MENUNGGU PC" if data.get("waiting_for_pc") else "LIVE"
    print(f"Status    : {state}")
    print(f"IP HP     : {data.get('ip')}")
    print(f"URL PC    : {data.get('pc_url')}")
    print(f"Encoder   : {data.get('encoder')} (pilihan: {data.get('encoder_choice')}) "
          f"[mediacodec={data.get('has_mediacodec')}, libx264={data.get('has_libx264')}]")
    print(f"Mode      : {data.get('mode')} | Scale: {data.get('scale')} | "
          f"{data.get('fps')} fps | {data.get('bitrate')} kbps | preset {data.get('preset')}")
    dests = data.get("destinations") or []
    print(f"Tujuan    : {len(dests)} URL")
    for i, u in enumerate(dests, 1):
        print(f"  {i}. {u}")
    if data.get("stats"):
        print(f"Stats     : {data['stats']}")
    if data.get("uptime_sec"):
        print(f"Uptime    : {data['uptime_sec']} detik")


def call(ip, path, method="GET"):
    return http(ip, path, method=method)


def engine_call(path, method="GET"):
    # engine_control.py berjalan di PC ini sendiri (port 8770).
    req = urllib.request.Request(f"http://127.0.0.1:{ENGINE_PORT}{path}", method=method)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.read().decode("utf-8", "replace")


def show_engine(data):
    state = "BERJALAN" if data.get("running") else "BERHENTI"
    print(f"Engine PC : {state}" + (f" (PID {data.get('pid')})" if data.get("pid") else ""))
    if data.get("args"):
        print(f"Args      : {' '.join(str(a) for a in data['args'])}")
    for line in (data.get("log_tail") or [])[-8:]:
        print(line)


def main():
    p = argparse.ArgumentParser(description="Kontrol Relay Live HP dari desktop")
    p.add_argument("--ip", default="auto", help="IP HP (default: auto)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("start")
    sub.add_parser("stop")
    sub.add_parser("engine-status")
    es = sub.add_parser("engine-start")
    es.add_argument("--mode", default="relay", choices=["relay", "direct"])
    es.add_argument("--bitrate", default="4000")
    es.add_argument("--width", default="", help="lebar output engine (kosong=default server, 0=profil asli)")
    es.add_argument("--height", default="", help="tinggi output engine")
    sub.add_parser("engine-stop")
    sub.add_parser("clear")
    sub.add_parser("log")
    a = sub.add_parser("add"); a.add_argument("url")
    r = sub.add_parser("remove"); r.add_argument("url")
    c = sub.add_parser("config"); c.add_argument("pairs", nargs="+",
                                                  help="key=value, contoh: scale=720v fps=30 bitrate=3500")
    args = p.parse_args()

    if args.cmd == "engine-status":
        show_engine(json.loads(engine_call("/status")))
        return
    if args.cmd == "engine-start":
        params = {"mode": args.mode, "bitrate": args.bitrate}
        if args.width:
            params["width"] = args.width
        if args.height:
            params["height"] = args.height
        q = urllib.parse.urlencode(params)
        print(engine_call(f"/start?{q}", "POST"))
        time.sleep(1)
        show_engine(json.loads(engine_call("/status")))
        return
    if args.cmd == "engine-stop":
        print(engine_call("/stop", "POST"))
        show_engine(json.loads(engine_call("/status")))
        return

    ip = find_phone(args.ip)

    if args.cmd == "log":
        print(call(ip, "/log.txt"))
        return

    if args.cmd == "status":
        show_status(json.loads(call(ip, "/status.json")))
        return

    if args.cmd == "start":
        call(ip, "/start", "POST")
        time.sleep(1)
        show_status(json.loads(call(ip, "/status.json")))
        return

    if args.cmd == "stop":
        call(ip, "/stop", "POST")
        time.sleep(1)
        show_status(json.loads(call(ip, "/status.json")))
        return

    if args.cmd == "clear":
        show_status(json.loads(call(ip, "/clear", "POST")))
        return

    if args.cmd == "add":
        q = urllib.parse.urlencode({"url": args.url})
        show_status(json.loads(call(ip, f"/add?{q}", "POST")))
        return

    if args.cmd == "remove":
        q = urllib.parse.urlencode({"url": args.url})
        show_status(json.loads(call(ip, f"/remove?{q}", "POST")))
        return

    if args.cmd == "config":
        pairs = dict(pair.split("=", 1) for pair in args.pairs if "=" in pair)
        q = urllib.parse.urlencode(pairs)
        show_status(json.loads(call(ip, f"/config?{q}", "POST")))
        return


if __name__ == "__main__":
    main()
