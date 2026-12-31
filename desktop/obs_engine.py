#!/usr/bin/env python3
"""
Live memakai mesin OBS (libobs) langsung dari Python, tanpa membuka aplikasi OBS.
OBS harus tetap terpasang karena DLL dan plugin-nya yang dipakai.

  python obs_engine.py                 # live dengan scene dan setting terakhir OBS
  python obs_engine.py --test tes.flv  # rekam 15 detik, tidak live
"""
import argparse, configparser, ctypes as C, json, os, re, shutil, socket, subprocess, sys, time
import urllib.error
import urllib.request
from pathlib import Path

WIN = os.name == "nt"
CONFIG = (Path(os.environ.get("APPDATA", "")) / "obs-studio" if WIN
          else Path.home() / ".config/obs-studio")
# modul yang butuh jendela aplikasi OBS
SKIP = {"frontend-tools", "obs-websocket", "decklink-output-ui", "decklink-captions",
        "aja-output-ui", "obs-vst", "linux-pipewire"}


class VideoInfo(C.Structure):
    _fields_ = [("graphics_module", C.c_char_p), ("fps_num", C.c_uint32),
                ("fps_den", C.c_uint32), ("base_width", C.c_uint32),
                ("base_height", C.c_uint32), ("output_width", C.c_uint32),
                ("output_height", C.c_uint32), ("output_format", C.c_int),
                ("adapter", C.c_uint32), ("gpu_conversion", C.c_bool),
                ("colorspace", C.c_int), ("range", C.c_int), ("scale_type", C.c_int)]


class AudioInfo(C.Structure):
    _fields_ = [("samples_per_sec", C.c_uint32), ("speakers", C.c_int)]


def read_ini(path):
    ini = configparser.ConfigParser(interpolation=None, strict=False)
    ini.optionxform = str
    ini.read(path, encoding="utf-8-sig")
    return ini


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}


def load_config(args):
    for fname in ("user.ini", "global.ini"):
        ini = read_ini(CONFIG / fname)
        if ini.has_option("Basic", "SceneCollectionFile"):
            break
    collection = args.collection or ini.get("Basic", "SceneCollectionFile", fallback="")
    if collection and not collection.endswith(".json"):
        collection += ".json"
    scenes = Path(collection) if Path(collection).is_file() else CONFIG / "basic/scenes" / collection
    if not scenes.is_file():
        sys.exit("Scene collection tidak ditemukan. Buka OBS sekali, lalu tutup.")
    profile = CONFIG / "basic/profiles" / (args.profile or
                                           ini.get("Basic", "ProfileDir", fallback="Untitled"))
    return scenes.resolve(), profile.resolve()


def load_library(obs_root):
    if not WIN:
        return C.CDLL("libobs.so.0", mode=C.RTLD_GLOBAL)
    root = Path(obs_root or os.path.join(os.environ.get("ProgramFiles", ""), "obs-studio"))
    bindir = root / "bin/64bit"
    if not (bindir / "obs.dll").is_file():
        sys.exit('OBS tidak ditemukan, isi dengan --obs "D:/obs-studio"')
    os.add_dll_directory(str(bindir))
    os.environ["PATH"] = str(bindir) + os.pathsep + os.environ["PATH"]
    os.chdir(bindir)  # libobs mencari datanya relatif ke folder ini
    return C.CDLL(str(bindir / "obs.dll"))


class OBS:
    def __init__(self, lib):
        self.lib = lib

    def call(self, name, restype, *args):
        fn = getattr(self.lib, name)
        fn.restype = restype
        kinds = {str: C.c_char_p, bytes: C.c_char_p, int: C.c_int, bool: C.c_bool,
                 float: C.c_double, type(None): C.c_void_p}
        values = [a.encode() if isinstance(a, str) else a for a in args]
        fn.argtypes = [kinds.get(type(a), type(a)) for a in values]
        return fn(*values)

    def ptr(self, name, *args):
        value = self.call(name, C.c_void_p, *args)
        return C.c_void_p(value) if value else None

    def data(self, values):
        return self.ptr("obs_data_create_from_json", json.dumps(values))


def linux_opengl(obs):
    # paket distro memberi nomor versi, mis. libobs-opengl.so.30
    major = obs.call("obs_get_version", C.c_uint32) >> 24
    name = f"libobs-opengl.so.{major}"
    return name.encode() if Path("/usr/lib/x86_64-linux-gnu", name).exists() else b"libobs-opengl"


def start_graphics(obs, profile, out_width=0, out_height=0):
    ini = read_ini(profile / "basic.ini")

    def get(section, key, default):
        return ini.get(section, key, fallback=str(default))

    kind = get("Video", "FPSType", 0)
    num, den = int(get("Video", "FPSCommon", "30").split()[0].split(".")[0]), 1
    if kind == "1":
        num = int(get("Video", "FPSInt", 30))
    elif kind == "2":
        num, den = int(get("Video", "FPSNum", 30)), int(get("Video", "FPSDen", 1))
    scale = {"point": 1, "bicubic": 2, "bilinear": 3, "lanczos": 4, "area": 5}
    video = VideoInfo(
        b"libobs-d3d11" if WIN else linux_opengl(obs), num, den,
        int(get("Video", "BaseCX", 1920)), int(get("Video", "BaseCY", 1080)),
        out_width or int(get("Video", "OutputCX", 1280)),
        out_height or int(get("Video", "OutputCY", 720)),
        2,  # NV12
        int(get("Video", "AdapterIdx", 0)), True, 2, 1,
        scale.get(get("Video", "ScaleType", "bicubic"), 2))
    code = obs.call("obs_reset_video", C.c_int, C.pointer(video))
    if code != 0:
        sys.exit(f"Grafis gagal dimulai (kode {code})")
    rate = int(get("Audio", "SampleRate", 48000))
    if not obs.call("obs_reset_audio", C.c_bool, C.pointer(AudioInfo(rate, 2))):
        sys.exit("Audio gagal dimulai")
    print(f"Video {video.output_width}x{video.output_height}@{num / den:g}, audio {rate} Hz")
    return ini


def windows_plugins(root, shared):
    # OBS 33+: bawaan di core/<nama>, pihak ketiga di plugins/<nama>. Sisanya lokasi lama.
    old = root / "data/obs-plugins"
    found = [(p, p.parent / "data") for p in sorted(root.glob("core/*/*.dll"))
             if p.stem == p.parent.name]
    found += [(p, p.parent / "data") for p in sorted(shared.glob("*/*.dll"))
              if p.stem == p.parent.name]
    found += [(p, p.parents[2] / "data") for p in sorted(shared.glob("*/bin/64bit/*.dll"))]
    found += [(p, old / p.stem) for p in sorted(root.glob("obs-plugins/64bit/*.dll"))]
    unique = {}
    for path, data_dir in found:
        unique.setdefault(path.stem, (path, data_dir))  # lokasi baru didahulukan
    return list(unique.values())


def load_modules(obs, obs_root, skip):
    if WIN:
        shared = Path(os.environ.get("ProgramData", "C:/ProgramData")) / "obs-studio/plugins"
        found = windows_plugins(Path.cwd().parent.parent, shared)
    else:
        plugins = Path("/usr/lib/x86_64-linux-gnu/obs-plugins")
        data = Path("/usr/share/obs/obs-plugins")
        found = [(path, data / path.stem) for path in sorted(plugins.glob("*.so"))]
    for path, data_dir in found:
        if path.stem in skip:
            continue
        # plugin berjendela (Qt) membuat crash tanpa aplikasi OBS; browser source tetap dimuat
        if WIN and path.stem != "obs-browser" and b"Qt6Widgets.dll" in path.read_bytes():
            print(f"Plugin dilewati (butuh jendela OBS): {path.stem}")
            continue
        module = C.c_void_p()
        # libobs mengambil nama plugin dari "/" terakhir, jadi jangan pakai backslash
        code = obs.call("obs_open_module", C.c_int, C.pointer(module), path.as_posix(),
                        data_dir.as_posix())
        if code == 0:
            obs.call("obs_init_module", C.c_bool, module)
    obs.call("obs_post_load_modules", None)
    if not obs.ptr("obs_get_encoder_codec", "ffmpeg_aac"):
        sys.exit("Plugin bawaan OBS tidak termuat, cek folder instalasi (--obs)")


def scene_source_names(content, scene_name):
    """Kumpulkan nama source yang dipakai scene aktif (termasuk group/nested scene)."""
    by_name = {s.get("name"): s for s in content.get("sources", [])}
    by_name.update({g.get("name"): g for g in content.get("groups", [])})
    wanted = set()

    def visit(name):
        if not name or name in wanted:
            return
        src = by_name.get(name)
        if not src:
            return
        wanted.add(name)
        if src.get("id") in ("scene", "group"):
            for item in (src.get("settings") or {}).get("items") or []:
                if item.get("visible", True) is False:
                    continue
                visit(item.get("name"))

    visit(scene_name)
    return wanted


def load_scenes(obs, path, wanted):
    content = read_json(path)
    keep = []
    name = _active_scene_name(content, wanted)
    # Hanya source yang dipakai scene aktif (scene lain tidak diinstansiasi).
    names = scene_source_names(content, name)
    selected = [s for s in content.get("sources", []) if s.get("name") in names]
    selected += [g for g in content.get("groups", []) if g.get("name") in names]

    # Satukan browser source yang visible menjadi SATU browser source di memori.
    # Posisi & ukuran tiap widget dibaca otomatis dari item scene OBS asli.
    vis_browser = [it["name"] for it, _, _ in _visible_browser_items(content, name)]
    if vis_browser:
        selected = [s for s in selected
                    if s.get("name") not in vis_browser or s.get("id") != "browser_source"]
        combined = {
            "name": OVERLAY_NAME, "id": "browser_source",
            "settings": {"url": f"http://127.0.0.1:{OVERLAY_PORT}/overlay.html",
                         "width": OVERLAY_W, "height": OVERLAY_H,
                         "fps": 30, "shutdown": False},
        }
        selected.append(combined)
        for s in content.get("sources", []):
            if s.get("name") == name and s.get("id") == "scene":
                items = (s.get("settings") or {}).get("items") or []
                first = next((k for k, it in enumerate(items)
                              if it.get("name") in vis_browser), len(items))
                items = [it for it in items if it.get("name") not in vis_browser]
                items.insert(first, {
                    "name": OVERLAY_NAME, "visible": True, "rot": 0.0, "align": 5,
                    "bounds_type": 0, "bounds_align": 0, "bounds_crop": False,
                    "crop_left": 0, "crop_top": 0, "crop_right": 0, "crop_bottom": 0,
                    "pos": {"x": 0.0, "y": 0.0},
                    "scale": {"x": 1.0, "y": 1.0},
                    "bounds": {"x": 0.0, "y": 0.0},
                    "scale_filter": "disable", "blend_method": "default",
                    "blend_type": "normal",
                })
                s["settings"]["items"] = items
                break

    root = obs.ptr("obs_data_create_from_json", json.dumps({"sources": selected}))
    sources = obs.ptr("obs_data_get_array", root, "sources")

    callback_type = C.CFUNCTYPE(None, C.c_void_p, C.c_void_p)
    callback = callback_type(
        lambda _, src: keep.append(obs.ptr("obs_source_get_ref", C.c_void_p(src))))
    obs.call("obs_load_sources", None, sources, callback, None)

    channels = ("DesktopAudioDevice1", "DesktopAudioDevice2", "AuxAudioDevice1",
                "AuxAudioDevice2", "AuxAudioDevice3", "AuxAudioDevice4")
    for channel, key in enumerate(channels, 1):
        if key not in content:
            continue
        source = obs.ptr("obs_load_source", obs.data(content[key]))
        if source:
            obs.call("obs_set_output_source", None, channel, source)
            keep.append(source)
            state = "mute" if content[key].get("muted") else "aktif"
            print(f"Audio: {content[key].get('name')} ({state})")

    scene = obs.ptr("obs_get_source_by_name", name)
    if not scene:
        sys.exit(f"Scene '{name}' tidak ditemukan")
    obs.call("obs_set_output_source", None, 0, scene)
    keep.append(scene)
    print(f"Scene: {name}")
    return keep, callback


def gateways():
    if WIN:
        text = subprocess.run(["route", "print", "-4", "0.0.0.0"], capture_output=True,
                              text=True, errors="ignore").stdout
        return re.findall(r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+(?:\.\d+){3})", text, re.M)
    text = subprocess.run(["ip", "-4", "route"], capture_output=True, text=True).stdout
    return re.findall(r"^default via (\S+)", text, re.M)


def adb_ips():
    # HP dengan Wireless debugging aktif: mDNS + device serial TCP (IP:port).
    local = Path(__file__).resolve().with_name("adb.exe" if WIN else "adb")
    toolchain = Path(r"D:\apk tools\toolchain\android-sdk\platform-tools\adb.exe")
    adb = (shutil.which("adb") or (str(local) if local.is_file() else None)
           or (str(toolchain) if toolchain.is_file() else None))
    if not adb:
        return []
    ips = []
    # 1) Serial TCP yang sudah terhubung (paling andal): "192.168.0.232:5555  device"
    try:
        out = subprocess.run([adb, "devices"], capture_output=True, text=True,
                             errors="ignore", timeout=10).stdout
        ips += re.findall(r"^(\d+(?:\.\d+){3}):\d+\s+device\b", out, re.M)
    except (OSError, subprocess.TimeoutExpired):
        pass
    # 2) mDNS (wireless debugging / pairing)
    for _ in range(2):
        try:
            text = subprocess.run([adb, "mdns", "services"], capture_output=True, text=True,
                                  errors="ignore", timeout=10).stdout
        except (OSError, subprocess.TimeoutExpired):
            break
        ips += re.findall(r"_adb\S*\s+(\d+(?:\.\d+){3}):\d+", text)
        if ips:
            break
        time.sleep(1)
    # unik, pertahankan urutan
    seen = set()
    out_ips = []
    for ip in ips:
        if ip not in seen:
            seen.add(ip)
            out_ips.append(ip)
    return out_ips


def _relay_http(ip, path, method="GET", timeout=3):
    # Kontrol HTTP aplikasi native "Relay Live HP" di port 8768.
    try:
        req = urllib.request.Request(f"http://{ip}:8768{path}", method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except Exception:
        return None


def _port_open(ip, port=1935, timeout=2):
    try:
        socket.create_connection((ip, port), timeout=timeout).close()
        return True
    except OSError:
        return False


def find_phone(wanted):
    # auto: IP dari mDNS adb, lalu gateway (USB tethering / hotspot HP)
    for ip in ([wanted] if wanted != "auto" else dict.fromkeys(adb_ips() + gateways())):
        # 1) Aplikasi native Relay Live HP: nyalakan relay dari jauh via HTTP.
        if _relay_http(ip, "/status.json") is not None:
            print(f"HP ditemukan: {ip} (Relay Live HP), menyalakan relay...")
            _relay_http(ip, "/start", method="POST", timeout=5)
            for _ in range(15):
                if _port_open(ip):
                    print("Relay siap menerima dari PC.")
                    time.sleep(1)
                    return ip
                time.sleep(1)
            # port belum terbuka: lanjut ke cara lama di bawah
        # 2) Cara lama: relay Termux (relay.sh) yang sudah berjalan manual.
        if _port_open(ip):
            print(f"HP ditemukan: {ip}, menunggu relay siap lagi...")
            time.sleep(5)  # cek tadi membuat ffmpeg di HP memulai ulang
            return ip
    sys.exit("HP tidak ditemukan. Buka aplikasi Relay Live HP di HP, "
             "jalankan relay.sh di Termux dulu, atau isi HP_IP di live-hp.bat.")


def make_output(obs, ini, profile, test, phone=None, bitrate=4000, key="streampx"):
    def get(section, key_name, default):
        return ini.get(section, key_name, fallback=str(default))

    if get("Output", "Mode", "Simple") == "Advanced":
        encoder = get("AdvOut", "Encoder", "obs_x264")
        video_set = read_json(profile / "streamEncoder.json")
        track = int(get("AdvOut", "TrackIndex", 1))
        abit = int(get("AdvOut", f"Track{track}Bitrate", 160))
    else:
        choice = get("SimpleOutput", "StreamEncoder", "x264")
        encoder = ("obs_nvenc_h264_tex" if "nvenc" in choice else
                   "obs_qsv11_v2" if "qsv" in choice else
                   "h264_texture_amf" if "amd" in choice else "obs_x264")
        preset = get("SimpleOutput", "NVENCPreset2" if "nvenc" in choice else "Preset",
                     "veryfast")
        video_set = {"bitrate": int(get("SimpleOutput", "VBitrate", 2500)),
                     "rate_control": "CBR", "keyint_sec": 2, "preset": preset}
        abit, track = int(get("SimpleOutput", "ABitrate", 160)), 1

    if not obs.ptr("obs_get_encoder_codec", encoder):
        old = "jim_nvenc" if "nvenc" in encoder else ""
        encoder = old if old and obs.ptr("obs_get_encoder_codec", old) else "obs_x264"
        print(f"Encoder diganti ke {encoder} (pilihan di profile tidak tersedia)")

    # Pakai setting encoder/bitrate/preset dari OBS (tidak di-override/hardcode).
    # Server/key relay tetap diarahkan ke HP saat mode --hp.
    print(f"[OBS] Pakai setting OBS: encoder={encoder} bitrate={video_set.get('bitrate', '?')} preset={video_set.get('preset', '-') }")

    venc = obs.ptr("obs_video_encoder_create", encoder, "video", obs.data(video_set), None)
    aenc = obs.ptr("obs_audio_encoder_create", "ffmpeg_aac", "audio",
                   obs.data({"bitrate": abit}), C.c_size_t(track - 1), None)
    if not venc or not aenc:
        sys.exit(f"Encoder '{encoder}' tidak tersedia")
    obs.call("obs_encoder_set_video", None, venc, obs.ptr("obs_get_video"))
    obs.call("obs_encoder_set_audio", None, aenc, obs.ptr("obs_get_audio"))

    if test:
        output = obs.ptr("obs_output_create", "flv_output", "test",
                         obs.data({"path": test}), None)
    else:
        saved = ({"type": "rtmp_custom",
                  "settings": {"server": f"rtmp://{phone}:1935/live", "key": key}}
                 if phone else read_json(profile / "service.json"))
        if not saved.get("settings", {}).get("key"):
            sys.exit("Stream key belum ada di profile OBS")
        service = obs.ptr("obs_service_create", saved.get("type", "rtmp_common"), "service",
                          obs.data(saved["settings"]), None)
        output = obs.ptr("obs_output_create", "rtmp_output", "stream", None, None)
        obs.call("obs_output_set_service", None, output, service)
        obs.call("obs_output_set_reconnect_settings", None, output, 25, 2)
    if not output:
        sys.exit("Output tidak bisa dibuat")
    obs.call("obs_output_set_video_encoder", None, output, venc)
    obs.call("obs_output_set_audio_encoder", None, output, aenc, C.c_size_t(0))
    print(f"Encoder: {encoder} {video_set.get('bitrate', '?')}k, audio {abit}k")
    return output




# ------------------------------------------------------- overlay gabungan (baca OBS)
ALLOWED_OVERLAY_HOSTS = ("sociabuzz.com", "overlay.sociabuzz.com",
                         "streamlabs.com", "vdo.ninja")
OVERLAY_PORT = 8781
OVERLAY_NAME = "Overlay Gabungan"
OVERLAY_W, OVERLAY_H = 1920, 1080  # ruang koordinat item scene OBS
DEFAULT_BROWSER_W, DEFAULT_BROWSER_H = 800, 600  # default browser source OBS


def _active_scene_name(content, wanted):
    return wanted or content.get("current_program_scene") or content.get("current_scene")


def _visible_browser_items(content, scene_name):
    """Ambil browser source yang visible di scene, beserta posisi/skala dari OBS."""
    by = {s["name"]: s for s in content.get("sources", [])}
    by.update({g["name"]: g for g in content.get("groups", [])})
    scene = by.get(scene_name, {})
    out = []
    for it in (scene.get("settings") or {}).get("items") or []:
        if not it.get("visible", True):
            continue
        src = by.get(it.get("name"))
        if not src or src.get("id") != "browser_source":
            continue
        st = src.get("settings") or {}
        url = st.get("url")
        if not url or not url.startswith(("http://", "https://")):
            continue
        out.append((it, st, url))
    return out


def combined_overlay_html(scene_path, scene_name):
    """Buat HTML gabungan dengan posisi/ukuran yang diambil LANGSUNG dari OBS."""
    import html
    import urllib.parse
    try:
        content = read_json(scene_path)
    except (OSError, ValueError):
        content = {}
    frames = []
    for it, st, url in _visible_browser_items(content, scene_name):
        w = int(st.get("width") or DEFAULT_BROWSER_W)
        h = int(st.get("height") or DEFAULT_BROWSER_H)
        pos = it.get("pos") or {"x": 0, "y": 0}
        scale = it.get("scale") or {"x": 1, "y": 1}
        crop = (int(it.get("crop_left") or 0), int(it.get("crop_top") or 0),
                int(it.get("crop_right") or 0), int(it.get("crop_bottom") or 0))
        # bounding box khusus (bila ada) dihitung dari pos+scale
        wrapped = (
            f'<div style="left:{pos["x"]}px;top:{pos["y"]}px;'
            f'width:{max(1, w - crop[0] - crop[2])}px;'
            f'height:{max(1, h - crop[1] - crop[3])}px;'
            f'transform:scale({scale["x"]},{scale["y"]});overflow:hidden;">'
            f'<iframe src="http://127.0.0.1:{OVERLAY_PORT}/proxy?u='
            + urllib.parse.quote(url, safe="")
            + '" style="position:absolute;left:-' + str(crop[0]) + 'px;top:-' + str(crop[1])
            + f'px;width:{w}px;height:{h}px;border:0;background:transparent;"></iframe></div>'
        )
        frames.append('  ' + wrapped)
    return (
        '<!doctype html><html><head><meta charset="utf-8"><style>'
        f'html,body{{margin:0;padding:0;width:{OVERLAY_W}px;height:{OVERLAY_H}px;'
        'overflow:hidden;background:transparent;}'
        'div{position:absolute;transform-origin:0 0;}'
        'iframe{pointer-events:none;}'
        '</style></head><body>\n' + "\n".join(frames) + '\n</body></html>'
    )


def start_overlay_proxy(scene_path, scene_name, port=OVERLAY_PORT):
    """Server lokal: /overlay.html dibuat dinamis dari scene OBS (posisi otomatis),
    /proxy melepas X-Frame-Options dan link manifest PWA Sociabuzz.
    """
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading
    import urllib.parse

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, body, ctype="text/html; charset=utf-8"):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path in ("/overlay.html", "/"):
                self._send(combined_overlay_html(scene_path, scene_name))
                return
            if parsed.path == "/proxy":
                qs = urllib.parse.parse_qs(parsed.query)
                url = (qs.get("u") or [""])[0]
                p = urllib.parse.urlparse(url)
                host = (p.hostname or "").lower()
                if p.scheme not in ("http", "https") or not any(
                        host == h or host.endswith("." + h) for h in ALLOWED_OVERLAY_HOSTS):
                    self.send_error(403, "host tidak diizinkan")
                    return
                try:
                    req = urllib.request.Request(url, headers={
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                      "AppleWebKit/537.36 Chrome/150.0 Safari/537.36"
                    })
                    with urllib.request.urlopen(req, timeout=12) as resp:
                        data = resp.read()
                        ctype = resp.headers.get("Content-Type", "text/html; charset=utf-8")
                except Exception as e:
                    self.send_error(502, str(e))
                    return
                if "html" in ctype.lower():
                    text = data.decode("utf-8", "replace")
                    base = f"{p.scheme}://{p.netloc}{p.path.rsplit('/', 1)[0]}/"
                    text = re.sub(r"(<head[^>]*>)",
                                  r'\1<base href="' + base + '">', text,
                                  count=1, flags=re.I)
                    text = re.sub(r"<link[^>]*rel=[\"']manifest[\"'][^>]*>",
                                  "", text, flags=re.I)
                    self._send(text, ctype)
                else:
                    self._send(data, ctype)
                return
            self.send_error(404)

    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, name="overlay-proxy", daemon=True).start()
    print(f"Overlay gabungan aktif: http://127.0.0.1:{port}/overlay.html "
          f"(posisi dari OBS: {scene_name})", flush=True)
    return srv


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--scene")
    p.add_argument("--collection")
    p.add_argument("--profile")
    p.add_argument("--obs", help="folder instalasi OBS")
    p.add_argument("--no-browser", action="store_true", help="bila browser source membuat crash")
    p.add_argument("--test", metavar="FILE.flv", help="rekam 15 detik, tidak live")
    p.add_argument("--hp", nargs="?", const="auto", metavar="IP",
                   help="kirim ke relay.sh di HP (IP dicari otomatis)")
    p.add_argument("--bitrate", type=int, default=4000,
                   help="bitrate kbps transport PC->HP (mode relay). Default 4000.")
    p.add_argument("--key", default="streampx",
                   help="stream key RTMP lokal (harus sama dengan Local Key di app HP)")
    p.add_argument("--width", type=int, default=0,
                   help="override lebar output (0 = profil). Relay: 720 meringankan decode HP")
    p.add_argument("--height", type=int, default=0,
                   help="override tinggi output (0 = profil). Relay: 1280 meringankan decode HP")
    args = p.parse_args()

    scenes, profile = load_config(args)
    try:
        _sc = read_json(scenes)
        _sn = _active_scene_name(_sc, args.scene)
    except (OSError, ValueError):
        _sn = args.scene or ''
    start_overlay_proxy(scenes, _sn)
    phone = find_phone(args.hp) if args.hp and not args.test else None
    test = str(Path(args.test).resolve()) if args.test else None
    obs = OBS(load_library(args.obs))

    if WIN:  # prioritas di atas normal, seperti OBS
        C.windll.user32.SetProcessDpiAwarenessContext(C.c_void_p(-4))
        k = C.windll.kernel32
        k.GetCurrentProcess.restype = C.c_void_p
        k.SetPriorityClass.argtypes = [C.c_void_p, C.c_uint32]
        k.SetPriorityClass(k.GetCurrentProcess(), 0x8000)
        # Game Capture hanya bisa menyuntikkan hook ke proses selevel integritasnya:
        # game yang jalan sebagai Administrator tidak tertangkap dari proses biasa.
        if not C.windll.shell32.IsUserAnAdmin():
            print("PERINGATAN: TIDAK Administrator - Game Capture TIDAK akan tertangkap "
                  "untuk game yang berjalan sebagai Administrator (layar hitam). "
                  "Hentikan engine ini, jalankan lewat start-relay.bat / live-hp.bat "
                  "dan klik Yes di UAC.", flush=True)
        else:
            print("Administrator: OK (Game Capture siap)", flush=True)
    else:
        x11 = C.CDLL("libX11.so.6")
        x11.XOpenDisplay.restype = C.c_void_p
        obs.call("obs_set_nix_platform", None, 1)
        obs.call("obs_set_nix_platform_display", None, C.c_void_p(x11.XOpenDisplay(None)))

    if not obs.call("obs_startup", C.c_bool, "en-US", str(CONFIG / "plugin_config"), None):
        sys.exit("libobs gagal dimulai")
    if WIN:
        obs.call("obs_add_data_path", None, "../../data/libobs/")
    ini = start_graphics(obs, profile, args.width, args.height)
    load_modules(obs, args.obs, SKIP | ({"obs-browser"} if args.no_browser else set()))
    keep = load_scenes(obs, scenes, args.scene)
    output = make_output(obs, ini, profile, test, phone, args.bitrate, args.key)

    # output live tersambung di latar belakang, jadi tunggu sampai aktif atau gagal
    stopped = []
    signal_type = C.CFUNCTYPE(None, C.c_void_p, C.c_void_p)
    on_stop = signal_type(lambda *_: stopped.append(True))
    handler = obs.ptr("obs_output_get_signal_handler", output)
    obs.call("signal_handler_connect", None, handler, "stop", on_stop, None)

    if not obs.call("obs_output_start", C.c_bool, output):
        error = obs.call("obs_output_get_last_error", C.c_char_p, output)
        sys.exit(f"Gagal mulai: {(error or b'lihat log di atas').decode()}")
    start = time.time()
    try:
        while not obs.call("obs_output_active", C.c_bool, output):
            if stopped or time.time() - start > 30:
                error = obs.call("obs_output_get_last_error", C.c_char_p, output)
                sys.exit(f"Gagal tersambung: {(error or b'cek server, stream key, internet').decode()}")
            time.sleep(0.2)
        print("Berjalan. Tekan Ctrl+C untuk berhenti.")
        start = time.time()
        while obs.call("obs_output_active", C.c_bool, output):
            time.sleep(5)
            print(f"fps {obs.call('obs_get_active_fps', C.c_double):.1f} | "
                  f"terkirim {obs.call('obs_output_get_total_bytes', C.c_uint64, output) // 1024} KB | "
                  f"frame telat {obs.call('obs_get_lagged_frames', C.c_uint32)} | "
                  f"dibuang jaringan {obs.call('obs_output_get_frames_dropped', C.c_int, output)}")
            if test and time.time() - start >= 15:
                break
    except KeyboardInterrupt:
        pass
    obs.call("obs_output_stop", None, output)
    for _ in range(50):
        if not obs.call("obs_output_active", C.c_bool, output):
            break
        time.sleep(0.1)
    time.sleep(0.5)  # beri waktu file / koneksi ditutup rapi
    print("Selesai.")
    sys.stdout.flush()
    if WIN:  # os._exit masih menjalankan penutupan DLL (CEF) yang bisa crash
        k = C.windll.kernel32
        k.TerminateProcess.argtypes = [C.c_void_p, C.c_uint]
        k.TerminateProcess(k.GetCurrentProcess(), 0)
    os._exit(0)  # semua ikut ditutup bersama proses


if __name__ == "__main__":
    main()
