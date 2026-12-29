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


def load_scenes(obs, path, wanted):
    content = read_json(path)
    keep = []
    root = obs.ptr("obs_data_create_from_json_file", str(path))
    sources = obs.ptr("obs_data_get_array", root, "sources")
    groups = obs.ptr("obs_data_get_array", root, "groups")
    if groups:
        obs.call("obs_data_array_push_back_array", C.c_size_t, sources, groups)

    # simpan referensi, kalau tidak source langsung dilepas lagi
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

    name = wanted or content.get("current_program_scene") or content.get("current_scene")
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


def make_output(obs, ini, profile, test, phone=None, bitrate=4000, key="tes"):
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

    # MODE RELAY (ke HP): PC HANYA transport encode ringan (bitrate rendah)
    # supaya PC tidak terbebani encode berat. Encode FINAL ke platform dilakukan
    # di HP (aplikasi Relay Live HP). Ini inti arsitektur relay.
    # Prioritas encoder: Intel QSV (GPU Intel) > NVENC > AMD AMF > x264 CPU.
    if phone:
        qsv = "obs_qsv11_v2" if obs.ptr("obs_get_encoder_codec", "obs_qsv11_v2") else (
            "obs_qsv11" if obs.ptr("obs_get_encoder_codec", "obs_qsv11") else "")
        nvenc = "obs_nvenc_h264_tex" if obs.ptr("obs_get_encoder_codec", "obs_nvenc_h264_tex") else (
            "jim_nvenc" if obs.ptr("obs_get_encoder_codec", "jim_nvenc") else "")
        amf = "h264_texture_amf" if obs.ptr("obs_get_encoder_codec", "h264_texture_amf") else ""
        if qsv:
            encoder = qsv
            video_set = {
                "bitrate": max(500, int(bitrate)),
                "rate_control": "CBR",
                "keyint_sec": 2,
                "target_usage": "speed",  # paling ringan untuk transport
                "profile": "main",
            }
        elif nvenc:
            encoder = nvenc
            video_set = {
                "bitrate": max(500, int(bitrate)),
                "rate_control": "CBR",
                "keyint_sec": 2,
                "preset": "p1",
            }
        elif amf:
            encoder = amf
            video_set = {
                "bitrate": max(500, int(bitrate)),
                "rate_control": "CBR",
                "keyint_sec": 2,
            }
        else:
            sys.exit(
                "[RELAY] Tidak ada encoder GPU yang tersedia (Intel QSV / NVENC / AMF tidak ditemukan). "
                "CPU (x264) dimatikan sesuai kebijakan. Aktifkan iGPU Intel/NVENC/AMF yang didukung, "
                "atau pasang driver/GPU yang kompatibel."
            )
        print(f"[RELAY] PC transport-encode GPU: {encoder} {video_set['bitrate']}kbps "
              f"(encode final di HP, TANPA CPU/x264)")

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
    p.add_argument("--key", default="tes",
                   help="stream key RTMP lokal (harus sama dengan Local Key di app HP)")
    p.add_argument("--width", type=int, default=0,
                   help="override lebar output (0 = profil). Relay: 720 meringankan decode HP")
    p.add_argument("--height", type=int, default=0,
                   help="override tinggi output (0 = profil). Relay: 1280 meringankan decode HP")
    args = p.parse_args()

    scenes, profile = load_config(args)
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
