#!/usr/bin/env python3
"""
Unduh binary ffmpeg Android (arm64-v8a) untuk backend Termux di aplikasi.

Binary diambil dari release Tyrrrz/FFmpegBin (ffmpeg-android-arm64.zip,
build static: hanya butuh lib sistem + libc++_shared.so). libc++_shared.so
diambil dari paket Termux "libc++" agar cocok dengan binary-nya.

Hasil ditaruh di app/src/main/jniLibs/arm64-v8a/ (ffmpeg + libc++_shared.so).
File hasil unduhan TIDAK ikut git (lihat .gitignore) — jalankan script ini
sebelum build bila jniLibs kosong.

  python scripts/download-termux-ffmpeg.py
"""
import gzip
import io
import os
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "src" / "main" / "jniLibs" / "arm64-v8a"
CACHE = Path(os.environ.get("TEMP", "/tmp")) / "relay-termux-ffmpeg-cache"
OUT.mkdir(parents=True, exist_ok=True)
CACHE.mkdir(parents=True, exist_ok=True)

FFMPEG_ZIP_URL = (
    "https://github.com/Tyrrrz/FFmpegBin/releases/download/9.1/"
    "ffmpeg-android-arm64.zip"
)
TERMUX_BASE = "https://packages.termux.dev/apt/termux-main"


def download(url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    print(f"download {url.split('/')[-1]}", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "relay-live-hp/downloader"})
    with urllib.request.urlopen(req, timeout=180) as resp, open(dest, "wb") as fh:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            fh.write(chunk)
    return dest


def read_ar(data: bytes):
    if not data.startswith(b"!<arch>\n"):
        raise ValueError("bukan arsip ar/deb")
    off = 8
    while off + 60 <= len(data):
        header = data[off:off + 60]
        name = header[0:16].decode("utf-8", "replace").strip().rstrip("/")
        try:
            size = int(header[48:58].decode().strip())
        except ValueError:
            break
        yield name, data[off + 60:off + 60 + size]
        off += 60 + size + (size % 2)


def fetch_libcxx():
    idx = download(
        f"{TERMUX_BASE}/dists/stable/main/binary-aarch64/Packages.gz",
        CACHE / "Packages.gz",
    )
    text = gzip.open(idx, "rt", encoding="utf-8", errors="ignore").read()
    filename = None
    for stanza in text.split("\n\n"):
        fields = {}
        for line in stanza.splitlines():
            if ": " in line:
                k, v = line.split(": ", 1)
                fields[k.strip()] = v.strip()
        if fields.get("Package") == "libc++":
            filename = fields.get("Filename")
            break
    if not filename:
        print("paket libc++ tidak ditemukan di index Termux")
        return False
    deb = download(f"{TERMUX_BASE}/{filename}", CACHE / Path(filename).name)
    for name, blob in read_ar(deb.read_bytes()):
        if not name.startswith("data.tar"):
            continue
        mode = "r:xz" if name.endswith(".xz") else "r:gz" if name.endswith(".gz") else "r:"
        with tarfile.open(fileobj=io.BytesIO(blob), mode=mode) as tar:
            for member in tar.getmembers():
                if member.name.rstrip("/").endswith("lib/libc++_shared.so") and member.isfile():
                    data = tar.extractfile(member).read()
                    (OUT / "libc++_shared.so").write_bytes(data)
                    print(f"libc++_shared.so: {len(data)} bytes")
                    return True
    print("libc++_shared.so tidak ditemukan di dalam paket libc++")
    return False


def main():
    zpath = download(FFMPEG_ZIP_URL, CACHE / "ffmpeg-android-arm64.zip")
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        target = next((n for n in names if n.rstrip("/").endswith("ffmpeg")), None)
        if not target:
            print(f"binary ffmpeg tidak ada di zip: {names[:10]}")
            return 1
        data = z.read(target)
    # Dinamai .so agar AGP menyertakannya ke nativeLibraryDir saat packaging.
    dest = OUT / "libtermuxffmpeg.so"
    dest.write_bytes(data)
    print(f"libtermuxffmpeg.so: {len(data)} bytes")
    ok = fetch_libcxx()
    total = sum(p.stat().st_size for p in OUT.iterdir() if p.is_file())
    print(f"total jniLibs: {total / 1048576:.1f} MB")
    return 0 if ok and dest.exists() else 1


if __name__ == "__main__":
    sys.exit(main())
