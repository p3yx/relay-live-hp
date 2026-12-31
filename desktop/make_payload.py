#!/usr/bin/env python3
"""Bungkus file instalasi panel PC menjadi payload.zip untuk Setup.exe.

Jalankan setelah RelayLiveHP.exe dibangun (build-exe.bat):
  python make_payload.py
Hasil: desktop\\payload.zip (dipakai setup_installer.py saat di-build).
"""
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = [
    HERE / "dist" / "RelayLiveHP.exe",
    HERE / "engine_control.py",
    HERE / "obs_engine.py",
    HERE / "relay_gui.py",
    HERE / "relay_icon.ico",
    HERE / "relay_icon.png",
    HERE / "engine-control.bat",
    HERE / "start-relay.bat",
    HERE / "stop-relay.bat",
    HERE / "RelayLiveGUI.bat",
    HERE / "INSTALASI.txt",
    HERE / "overlay.html",
    HERE / "build_overlay.py",
]


def main():
    missing = [str(p) for p in FILES if not p.is_file()]
    if missing:
        raise SystemExit("File belum ada (build panel dulu dengan build-exe.bat):\n" + "\n".join(missing))
    out = HERE / "payload.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in FILES:
            z.write(p, p.name)
            print(f"  + {p.name} ({p.stat().st_size / 1e6:.1f} MB)")
    print(f"payload.zip dibuat: {out} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
