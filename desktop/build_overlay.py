#!/usr/bin/env python3
"""Buat overlay.html gabungan dari browser source yang visible di scene aktif OBS.

Jalankan ulang setelah mengubah posisi/ukuran browser source di OBS:
    python build_overlay.py

Yang dihasilkan: overlay.html di folder ini (dipanggil obs_engine.py lewat
proxy lokal http://127.0.0.1:8781/overlay.html).
"""
import html
import json
import os
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCENES = Path(os.environ.get("APPDATA", "")) / "obs-studio" / "basic" / "scenes" / "Untitled.json"
OUT = HERE / "overlay.html"
BASE_W, BASE_H = 1920, 1080  # koordinat asli item scene (sebelum kanvas vertikal)
DEFAULT_W, DEFAULT_H = 800, 600  # ukuran default browser source OBS


def main():
    data = json.loads(SCENES.read_text(encoding="utf-8-sig"))
    by_name = {s["name"]: s for s in data.get("sources", [])}
    scene_name = data.get("current_program_scene") or data.get("current_scene")
    scene = by_name[scene_name]
    items = [it for it in scene["settings"]["items"] if it.get("visible", True)]

    frames = []
    uris = []
    for it in items:
        src = by_name.get(it["name"])
        if not src or src.get("id") != "browser_source":
            continue
        st = src.get("settings") or {}
        url = st.get("url")
        if not url:
            continue
        w = int(st.get("width") or DEFAULT_W)
        h = int(st.get("height") or DEFAULT_H)
        pos = it.get("pos") or {"x": 0, "y": 0}
        scale = it.get("scale") or {"x": 1, "y": 1}
        # proxy lokal menghapus X-Frame-Options & link manifest Sociabuzz
        proxied = "http://127.0.0.1:8781/proxy?u=" + urllib.parse.quote(url, safe="")
        uris.append(url)
        frames.append(
            f'  <iframe src="{html.escape(proxied, quote=True)}" '
            f'style="left:{pos["x"]}px;top:{pos["y"]}px;width:{w}px;height:{h}px;'
            f'transform:scale({scale["x"]},{scale["y"]});" '
            f'data-name="{html.escape(it["name"], quote=True)}"></iframe>'
        )

    page = f"""<!doctype html>
<html><head><meta charset="utf-8">
<style>
  html,body {{ margin:0; padding:0; width:{BASE_W}px; height:{BASE_H}px;
               overflow:hidden; background:transparent; }}
  iframe {{ position:absolute; border:0; background:transparent;
            transform-origin:0 0; pointer-events:none; }}
</style></head>
<body>
{chr(10).join(frames)}
</body></html>
"""
    OUT.write_text(page, encoding="utf-8")
    print(f"overlay.html dibuat: {len(frames)} widget visible -> {OUT}")
    for u in uris:
        print("  -", u[:90])


if __name__ == "__main__":
    main()
