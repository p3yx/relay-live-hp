#!/usr/bin/env python3
"""
Panel GUI PC untuk Relay Live — mengelola engine tanpa script/batch.

Jalankan:  python relay_gui.py        (atau dobel-klik RelayLive.bat / RelayLive.exe)

Yang bisa dilakukan dari sini:
  - Jalankan/berhentikan server engine_control.py (port 8770)
  - Jalankan/berhentikan obs_engine.py (mode Relay ke HP / Direct ke platform)
    dengan pilihan scene/profile/collection yang dibaca dari config OBS.
    Setting encode (encoder/bitrate/preset/resolusi) mengikuti OBS — tidak
    di-override oleh panel ini.
  - Deteksi HP, mulai/berhentikan relay di HP, mulai/berhentikan relay di HP,
    tambah/hapus tujuan RTMP, lihat log engine & log relay.

Hanya memakai library standar Python (tkinter + urllib), tanpa instalasi.
Konfigurasi panel disimpan di relay_gui.json di folder ini.
"""
import configparser
import ctypes
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import tkinter as tk
from tkinter import messagebox, ttk

def _app_dir():
    """Folder aplikasi: folder EXE saat beku (PyInstaller), folder script saat dev.

    File pendamping (engine_control.py, engine.log, relay_gui.json) harus dicari
    di folder EXE/script — BUKAN di folder ekstrak sementara _MEIPASS.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


HERE = _app_dir()


def resource_path(name):
    """Path resource saat jalan sebagai script maupun EXE (PyInstaller)."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        bundled = Path(base) / name
        if bundled.is_file():
            return bundled
    return HERE / name


ICON_PNG = resource_path("relay_icon.png")

ENGINE_CONTROL = HERE / "engine_control.py"
ENGINE_LOG = HERE / "engine.log"
SETTINGS_FILE = HERE / "relay_gui.json"
ENGINE_PORT = 8770
PHONE_PORT = 8768
FALLBACK_IPS = ["192.168.0.232"]
DEFAULT_OPTION = "(Default OBS)"

WIN = sys.platform == "win32"
OBS_CONFIG = (Path(os.environ.get("APPDATA", "")) / "obs-studio" if WIN
              else Path.home() / ".config/obs-studio")

BG = "#0B0E14"
SURFACE = "#151B26"
SURFACE2 = "#1E2635"
BORDER = "#2A3348"
TEXT = "#F2F4F8"
MUTED = "#8A94A6"
GREEN = "#3ECF6E"
RED = "#E62117"
LIME = "#A6B56C"
AMBER = "#F5A524"


# --------------------------------------------------------------------- util

def http_get(url, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def http_post(url, timeout=5):
    req = urllib.request.Request(url, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def is_admin():
    if not WIN:
        return True
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def read_ini(path):
    ini = configparser.ConfigParser(interpolation=None, strict=False)
    ini.optionxform = str
    ini.read(path, encoding="utf-8-sig")
    return ini


def obs_defaults():
    """profile & collection aktif dari user.ini OBS."""
    profile, collection = "", ""
    for fname in ("user.ini", "global.ini"):
        ini = read_ini(OBS_CONFIG / fname)
        if ini.has_option("Basic", "SceneCollectionFile"):
            profile = ini.get("Basic", "ProfileDir", fallback="")
            collection = ini.get("Basic", "SceneCollectionFile", fallback="")
            break
    return profile, collection


def obs_profiles():
    base = OBS_CONFIG / "basic" / "profiles"
    try:
        return sorted(p.name for p in base.iterdir() if p.is_dir())
    except OSError:
        return []


def obs_collections():
    base = OBS_CONFIG / "basic" / "scenes"
    try:
        return sorted(p.name for p in base.iterdir()
                      if p.is_file() and p.suffix == ".json")
    except OSError:
        return []


def obs_scenes(collection_file):
    """Nama scene (source id=scene) dari file collection."""
    path = Path(collection_file)
    if not path.is_file():
        path = OBS_CONFIG / "basic" / "scenes" / collection_file
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return [], ""
    names = []
    for src in data.get("sources") or []:
        if src.get("id") == "scene" and src.get("name") and src["name"] not in names:
            names.append(src["name"])
    current = data.get("current_program_scene") or data.get("current_scene") or ""
    return names, current


def find_adb():
    local = HERE / ("adb.exe" if WIN else "adb")
    toolchain = Path(r"D:\apk tools\toolchain\android-sdk\platform-tools\adb.exe")
    for cand in (shutil.which("adb"), str(local) if local.is_file() else None,
                 str(toolchain) if toolchain.is_file() else None):
        if cand:
            return cand
    return None


def adb_ips():
    adb = find_adb()
    if not adb:
        return []
    ips = []
    try:
        out = subprocess.run([adb, "devices"], capture_output=True, text=True,
                             errors="ignore", timeout=10).stdout
        ips += re.findall(r"^(\d+(?:\.\d+){3}):\d+\s+device\b", out, re.M)
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        text = subprocess.run([adb, "mdns", "services"], capture_output=True,
                              text=True, errors="ignore", timeout=10).stdout
        ips += re.findall(r"_adb\S*\s+(\d+(?:\.\d+){3}):\d+", text)
    except (OSError, subprocess.TimeoutExpired):
        pass
    seen, out = set(), []
    for ip in ips:
        if ip not in seen:
            seen.add(ip)
            out.append(ip)
    return out


def adb_serial_for(ip):
    """Serial adb device yang IP-nya sama (mis. 192.168.0.232:5555), atau device pertama."""
    adb = find_adb()
    if not adb:
        return None
    try:
        out = subprocess.run([adb, "devices"], capture_output=True, text=True,
                             errors="ignore", timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    serials = re.findall(r"^(\S+)\s+device\b", out, re.M)
    for s in serials:
        if ip and s.startswith(ip + ":"):
            return s
    return serials[0] if serials else None


def adb_device_info(ip):
    """Model, versi Android, baterai HP lewat adb (kosong bila tidak terhubung)."""
    adb = find_adb()
    serial = adb_serial_for(ip)
    info = {}
    if not adb or not serial:
        return info

    def prop(name):
        try:
            return subprocess.run([adb, "-s", serial, "shell", "getprop", name],
                                  capture_output=True, text=True, errors="ignore",
                                  timeout=8).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            return ""

    info["serial"] = serial
    info["model"] = prop("ro.product.model") or prop("ro.product.marketname")
    info["android"] = prop("ro.build.version.release")
    info["device"] = prop("ro.product.device")
    try:
        bat = subprocess.run([adb, "-s", serial, "shell", "dumpsys", "battery"],
                             capture_output=True, text=True, errors="ignore",
                             timeout=8).stdout
        m = re.search(r"level:\s*(\d+)", bat)
        if m:
            info["battery"] = int(m.group(1))
        p = re.search(r"status:\s*(\d+)", bat)
        info["charging"] = bool(p and p.group(1) == "2")
    except (OSError, subprocess.TimeoutExpired):
        pass
    return info


def local_lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return ""


def scale_label(scale):
    return {
        "1080v": "1080×1920 vertikal", "1080h": "1920×1080 horizontal",
        "720v": "720×1280 vertikal", "720h": "1280×720 horizontal",
        "asli": "Resolusi sumber",
    }.get(scale, scale or "—")


def platform_of(url):
    u = url.lower()
    if "youtube.com" in u or "youtu.be" in u:
        return "YouTube"
    if "tiktok" in u:
        return "TikTok"
    if "twitch" in u or "live-video.net" in u or "ttvnw" in u or "jtvnw" in u:
        return "Twitch"
    if "kick" in u:
        return "Kick"
    if "facebook.com" in u or "fbcdn" in u:
        return "Facebook"
    if "shopee" in u:
        return "Shopee"
    if "bigo" in u:
        return "Bigo"
    if "restream" in u:
        return "Restream"
    return "RTMP"


# --------------------------------------------------------------------- GUI

class RelayGui(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Relay Live — Panel PC")
        self.geometry("1040x720")
        self.minsize(900, 620)
        self.configure(bg=BG)
        self.poll_stop = threading.Event()
        self.dest_urls = []
        self.phone_loaded_once = False
        self.last_phone = None
        self.last_engine = None
        self.adb_info = {}
        self.phone_latency_ms = None
        self.direct_proc = None
        self.direct_started_at = 0.0
        self.direct_log_file = None
        self._poll_count = 0
        self._app_icon = None
        try:
            if ICON_PNG.is_file():
                full = tk.PhotoImage(file=str(ICON_PNG))
                self.iconphoto(True, full)
                factor = max(1, full.width() // 44)
                self._app_icon = full.subsample(factor, factor)
        except Exception:
            pass

        self.cfg = self._load_settings()
        self._build_style()
        self._build_vars()
        self._build_ui()
        self._refresh_scenes()
        self._apply_loaded_phone_settings()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        # Titlebar Windows mengikuti tema gelap aplikasi (bukan putih default).
        self.after(150, self._apply_dark_titlebar)
        threading.Thread(target=self._poll_loop, daemon=True).start()
        threading.Thread(target=self._detect_phone_background, daemon=True).start()

    # ------------------------------------------------------------- settings
    def _load_settings(self):
        try:
            return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_settings(self):
        data = {
            "phone_ip": self.phone_ip.get().strip(),
            "engine_mode": self.engine_mode.get(),
            "local_key": self.local_key.get().strip(),
            "scene": self.scene.get(),
            "profile": self.profile.get(),
            "collection": self.collection.get(),
        }
        try:
            SETTINGS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False),
                                     encoding="utf-8")
        except OSError:
            pass

    def _apply_loaded_phone_settings(self):
        # nilai tersimpan untuk HP cukup ditampilkan; pertama kali status HP
        # diterima, status HP pertama akan menyelaraskan stream key lokal.
        pass

    def _apply_dark_titlebar(self):
        """Paksa titlebar Windows jadi gelap (DWM immersive dark mode)."""
        if not WIN:
            return
        try:
            self.update_idletasks()
            wid = self.winfo_id()
            handles = {wid}
            try:
                parent = ctypes.windll.user32.GetParent(wid)
                if parent:
                    handles.add(parent)
            except Exception:
                pass
            val = ctypes.c_int(1)
            size = ctypes.sizeof(val)
            for hwnd in handles:
                for attr in (20, 19):  # 20 = Win11/Win10 baru, 19 = Win10 lama
                    try:
                        ctypes.windll.dwmapi.DwmSetWindowAttribute(
                            hwnd, attr, ctypes.byref(val), size)
                    except Exception:
                        pass
        except Exception:
            pass

    # --------------------------------------------------------------- style
    def _build_style(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=SURFACE)
        style.configure("TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("CardTitle.TLabel", background=SURFACE, foreground=TEXT,
                        font=("Segoe UI", 13, "bold"))
        style.configure("CardLabel.TLabel", background=SURFACE, foreground=MUTED,
                        font=("Segoe UI", 9))
        style.configure("CardValue.TLabel", background=SURFACE, foreground=TEXT,
                        font=("Segoe UI", 11, "bold"))
        style.configure("TButton", background=SURFACE2, foreground=TEXT,
                        font=("Segoe UI", 10, "bold"), borderwidth=0, padding=(10, 7))
        style.map("TButton",
                  background=[("pressed", "#3D4E6E"), ("active", "#2A3348"),
                              ("disabled", "#12161F")],
                  foreground=[("pressed", "white"), ("disabled", MUTED)],
                  relief=[("pressed", "sunken")])
        style.configure("Accent.TButton", background=RED, foreground="white",
                        font=("Segoe UI", 11, "bold"), borderwidth=0, padding=(12, 9))
        style.map("Accent.TButton",
                  background=[("pressed", "#9E130C"), ("active", "#FF3B30"),
                              ("disabled", "#12161F")],
                  foreground=[("disabled", MUTED)],
                  relief=[("pressed", "sunken")])
        style.configure("Pressed.TButton", background="#3D4E6E", foreground="white",
                        font=("Segoe UI", 10, "bold"), borderwidth=0, padding=(10, 7),
                        relief="sunken")
        style.configure("TEntry", fieldbackground=SURFACE2, foreground=TEXT,
                        insertcolor=TEXT, borderwidth=1, padding=(7, 5))
        style.configure("TCombobox", fieldbackground=SURFACE2, background=SURFACE2,
                        foreground=TEXT, borderwidth=1, padding=(6, 4))
        style.map("TCombobox",
                  fieldbackground=[("readonly", SURFACE2), ("disabled", SURFACE2)],
                  foreground=[("readonly", TEXT), ("disabled", MUTED)],
                  background=[("readonly", SURFACE2)])
        style.configure("TRadiobutton", background=SURFACE, foreground=TEXT,
                        font=("Segoe UI", 10))
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=SURFACE, foreground=MUTED,
                        font=("Segoe UI", 10, "bold"), padding=(16, 7), borderwidth=0)
        style.map("TNotebook.Tab", background=[("selected", SURFACE2)],
                  foreground=[("selected", TEXT)])

    # ---------------------------------------------------------- button feedback
    def _button(self, parent, **kw):
        """ttk.Button dengan efek tekan yang jelas (warna berubah saat diklik)."""
        style_used = kw.get("style", "TButton")
        kw.setdefault("cursor", "hand2")
        b = ttk.Button(parent, **kw)
        b._orig_style = style_used

        def press(_e):
            try:
                if str(b.cget("state")) != "disabled":
                    b.configure(style="Pressed.TButton")
            except Exception:
                pass

        def release(_e):
            try:
                if str(b.cget("state")) != "disabled":
                    b.configure(style=getattr(b, "_orig_style", "TButton"))
            except Exception:
                pass

        b.bind("<ButtonPress-1>", press)
        b.bind("<ButtonRelease-1>", release)
        b.bind("<Leave>", release)
        return b

    # ---------------------------------------------------------------- vars
    def _build_vars(self):
        c = self.cfg
        self.phone_ip = tk.StringVar(value=c.get("phone_ip", ""))
        self.engine_mode = tk.StringVar(value=c.get("engine_mode", "relay"))
        self.local_key = tk.StringVar(value=c.get("local_key", "streampx"))
        self.scene = tk.StringVar(value=c.get("scene", DEFAULT_OPTION))
        self.profile = tk.StringVar(value=c.get("profile", DEFAULT_OPTION))
        self.collection = tk.StringVar(value=c.get("collection", DEFAULT_OPTION))
        self.new_url = tk.StringVar()
        self.auto_log = tk.BooleanVar(value=True)

    # ------------------------------------------------------------------ UI
    def _card(self, parent):
        fr = tk.Frame(parent, bg=SURFACE, highlightbackground=BORDER,
                      highlightthickness=1)
        return fr

    def _entry_row(self, parent, label, var, width=22):
        row = tk.Frame(parent, bg=SURFACE)
        tk.Label(row, text=label, bg=SURFACE, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")
        e = tk.Entry(row, textvariable=var, width=width, bg=SURFACE2, fg=TEXT,
                     insertbackground=TEXT, relief="flat", font=("Segoe UI", 11),
                     highlightbackground=BORDER, highlightthickness=1)
        e.pack(fill="x", pady=(3, 0))
        return row

    def _combo_row(self, parent, label, var, values):
        row = tk.Frame(parent, bg=SURFACE)
        tk.Label(row, text=label, bg=SURFACE, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")
        cb = ttk.Combobox(row, textvariable=var, values=values, state="readonly", width=30)
        cb.pack(fill="x", pady=(3, 0))
        return cb

    def _combo_cell(self, grid, row_idx, col_idx, label, var, values):
        cell = tk.Frame(grid, bg=SURFACE)
        cell.grid(row=row_idx, column=col_idx, sticky="ew",
                  padx=(0, 10) if col_idx < 2 else 0, pady=(10, 0) if row_idx else 0)
        tk.Label(cell, text=label, bg=SURFACE, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")
        ttk.Combobox(cell, textvariable=var, values=values, state="readonly", width=16
                     ).pack(fill="x", pady=(3, 0))
        return cell

    def _entry_cell(self, grid, row_idx, col_idx, label, var):
        cell = tk.Frame(grid, bg=SURFACE)
        cell.grid(row=row_idx, column=col_idx, sticky="ew",
                  padx=(0, 10) if col_idx < 2 else 0, pady=(10, 0) if row_idx else 0)
        tk.Label(cell, text=label, bg=SURFACE, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")
        tk.Entry(cell, textvariable=var, bg=SURFACE2, fg=TEXT, insertbackground=TEXT,
                 relief="flat", font=("Segoe UI", 11), highlightbackground=BORDER,
                 highlightthickness=1).pack(fill="x", pady=(3, 0))
        return cell

    def _build_ui(self):
        # header
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=16, pady=(14, 4))
        if self._app_icon is not None:
            try:
                tk.Label(head, image=self._app_icon, bg=BG).pack(side="left", padx=(0, 10))
            except Exception:
                pass
        title_box = tk.Frame(head, bg=BG)
        title_box.pack(side="left")
        tk.Label(title_box, text="Relay Live", bg=BG, fg=TEXT,
                 font=("Segoe UI", 20, "bold")).pack(anchor="w")
        tk.Label(title_box, text="Panel PC · kelola engine & relay dari satu jendela",
                 bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")
        if is_admin():
            tk.Label(head, text="  ADMINISTRATOR  ", bg="#14301B", fg=GREEN,
                     font=("Segoe UI", 9, "bold")).pack(side="right", pady=(6, 0))
        else:
            b = self._button(head, text="Jalankan sebagai Administrator",
                           style="Accent.TButton", command=self._relaunch_admin)
            b.pack(side="right")
            tk.Label(head, text="Game Capture butuh Admin. ", bg=BG, fg=AMBER,
                     font=("Segoe UI", 9)).pack(side="right")

        # status cards
        cards = tk.Frame(self, bg=BG)
        cards.pack(fill="x", padx=16, pady=8)
        self.lbl_ctrl, self.det_ctrl = self._status_card(cards, "ENGINE CONTROL (8770)", "—", MUTED)
        self.lbl_engine, self.det_engine = self._status_card(cards, "ENGINE OBS (PC)", "—", MUTED)
        self.lbl_relay, self.det_relay = self._status_card(cards, "RELAY HP (8768)", "—", MUTED)

        self.msg = tk.Label(self, text="Siap. Panel membaca status tiap 2,5 detik.",
                            bg=BG, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.msg.pack(fill="x", padx=18, pady=(0, 6))

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        self._tab_engine(nb)
        self._tab_relay(nb)
        self._tab_detail(nb)
        self._tab_log(nb)

    def _status_card(self, parent, title, value, color):
        card = self._card(parent)
        card.pack(side="left", fill="x", expand=True, padx=(0, 10))
        inner = tk.Frame(card, bg=SURFACE)
        inner.pack(padx=14, pady=10, anchor="w", fill="x")
        tk.Label(inner, text=title, bg=SURFACE, fg=MUTED,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w")
        lbl = tk.Label(inner, text=value, bg=SURFACE, fg=color,
                       font=("Segoe UI", 13, "bold"))
        lbl.pack(anchor="w", pady=(2, 0))
        det = tk.Label(inner, text="", bg=SURFACE, fg=MUTED, font=("Segoe UI", 8))
        det.pack(anchor="w", pady=(2, 0))
        return lbl, det

    # ------------------------------------------------------------ tab Engine
    def _tab_engine(self, nb):
        tab = tk.Frame(nb, bg=BG)
        nb.add(tab, text="Engine PC")
        wrap = tk.Frame(tab, bg=BG)
        wrap.pack(fill="both", expand=True, padx=10, pady=10)

        left = self._card(wrap)
        left.pack(side="left", fill="both", expand=True, padx=(0, 10))
        body = tk.Frame(left, bg=SURFACE)
        body.pack(padx=16, pady=14, fill="both", expand=True)
        tk.Label(body, text="Mode kirim", bg=SURFACE, fg=TEXT,
                 font=("Segoe UI", 12, "bold")).pack(anchor="w")
        radios = tk.Frame(body, bg=SURFACE)
        radios.pack(anchor="w", pady=(6, 2))
        ttk.Radiobutton(radios, text="Relay ke HP (diteruskan ke platform)",
                        variable=self.engine_mode, value="relay").pack(anchor="w")
        ttk.Radiobutton(radios, text="Direct ke platform (profil OBS)",
                        variable=self.engine_mode, value="direct").pack(anchor="w", pady=(3, 0))
        tk.Label(body, text="Kualitas stream mengikuti setting OBS.",
                 bg=SURFACE, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 10))

        self._entry_row(body, "IP HP (kosong = auto)", self.phone_ip, width=30).pack(fill="x", pady=(0, 10))
        self._entry_row(body, "Stream key lokal PC→HP", self.local_key, width=24).pack(fill="x", pady=(0, 10))

        default_profile, default_collection = obs_defaults()
        profiles = [DEFAULT_OPTION] + obs_profiles()
        collections = [DEFAULT_OPTION] + obs_collections()
        if self.profile.get() not in profiles:
            self.profile.set(default_profile or DEFAULT_OPTION)
        if self.collection.get() not in collections:
            self.collection.set(default_collection or DEFAULT_OPTION)

        self.cb_profile = self._combo_row(body, "Profil OBS", self.profile, profiles)
        self.cb_profile.pack(fill="x", pady=(0, 10))
        self.cb_collection = self._combo_row(body, "Scene collection", self.collection, collections)
        self.cb_collection.pack(fill="x", pady=(0, 10))
        self.cb_collection.bind("<<ComboboxSelected>>", lambda _e: self._refresh_scenes())
        self.scene_combo_holder = tk.Frame(body, bg=SURFACE)
        self.scene_combo_holder.pack(fill="x", pady=(0, 6))

        right = self._card(wrap)
        right.pack(side="left", fill="both")
        rbody = tk.Frame(right, bg=SURFACE)
        rbody.pack(padx=16, pady=14)
        tk.Label(rbody, text="Kontrol", bg=SURFACE, fg=TEXT,
                 font=("Segoe UI", 12, "bold")).pack(anchor="w")
        tk.Label(rbody, text="Direct jalan langsung dari panel (tanpa Engine Control). "
                             "Relay memakai Engine Control 8770.",
                 bg=SURFACE, fg=MUTED, font=("Segoe UI", 9),
                 justify="left").pack(anchor="w", pady=(2, 12))
        # Satu tombol toggle: server 8770 terjangkau (SIAP) = tombol Hentikan.
        self.btn_control_toggle = self._button(rbody, text="▶  Jalankan Engine Control",
                                             width=30, command=self._toggle_control_server)
        self.btn_control_toggle.pack(fill="x", pady=(0, 8))
        # Satu tombol toggle: label & aksi mengikuti status engine.
        self.btn_engine_toggle = self._button(rbody, text="▶  Jalankan Engine",
                                            style="Accent.TButton", width=30,
                                            command=self._toggle_engine)
        self.btn_engine_toggle.pack(fill="x", pady=(0, 8))
        self.btn_restart = self._button(rbody, text="⟳  Restart Engine",
                                        width=30, command=self._restart_engine)
        self.btn_restart.pack(fill="x", pady=(0, 16))
        tk.Label(rbody, text="Status & log engine tersedia di tab Detail HP & PC dan Log.",
                 bg=SURFACE, fg=MUTED, font=("Segoe UI", 9),
                 justify="left").pack(anchor="w")

    def _refresh_scenes(self):
        for child in self.scene_combo_holder.winfo_children():
            child.destroy()
        coll = self.collection.get()
        if coll == DEFAULT_OPTION:
            _, coll = obs_defaults()
            coll_file = coll or ""
        else:
            coll_file = coll
        names, current = obs_scenes(coll_file)
        values = [DEFAULT_OPTION] + names
        if self.scene.get() not in values:
            self.scene.set(current if current in names else DEFAULT_OPTION)
        self._combo_row(self.scene_combo_holder, "Scene", self.scene, values).pack(fill="x")

    # ------------------------------------------------------------- tab Relay
    def _tab_relay(self, nb):
        tab = tk.Frame(nb, bg=BG)
        nb.add(tab, text="Relay HP")
        wrap = tk.Frame(tab, bg=BG)
        wrap.pack(fill="both", expand=True, padx=10, pady=10)

        left = self._card(wrap)
        left.pack(side="left", fill="both", expand=True, padx=(0, 10))
        body = tk.Frame(left, bg=SURFACE)
        body.pack(padx=16, pady=14, fill="both", expand=True)
        tk.Label(body, text="Koneksi HP", bg=SURFACE, fg=TEXT,
                 font=("Segoe UI", 12, "bold")).pack(anchor="w")

        row = tk.Frame(body, bg=SURFACE)
        row.pack(fill="x", pady=(8, 4))
        e = tk.Entry(row, textvariable=self.phone_ip, bg=SURFACE2, fg=TEXT,
                     insertbackground=TEXT, relief="flat", font=("Segoe UI", 11),
                     highlightbackground=BORDER, highlightthickness=1)
        e.pack(side="left", fill="x", expand=True)
        self._button(row, text="Deteksi HP", command=self._detect_phone).pack(side="left", padx=(8, 0))

        self.lbl_pc_url = tk.Label(body, text="URL PC: —", bg=SURFACE, fg=MUTED,
                                   font=("Segoe UI", 9))
        self.lbl_pc_url.pack(anchor="w", pady=(4, 10))

        btns = tk.Frame(body, bg=SURFACE)
        btns.pack(fill="x", pady=(0, 14))
        # Satu tombol toggle: label & aksi mengikuti status relay HP.
        self.btn_relay_toggle = self._button(btns, text="▶  Mulai Relay di HP",
                                           style="Accent.TButton",
                                           command=self._toggle_relay)
        self.btn_relay_toggle.pack(side="left", padx=(0, 8))
        self._button(btns, text="Salin URL PC", command=self._copy_pc_url).pack(side="left")

        tk.Label(body, text="Relay", bg=SURFACE, fg=TEXT,
                 font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(4, 6))
        tk.Label(body, text="Stream dari PC diteruskan ke tujuan di HP. "
                            "Atur kualitas/resolusi di PC (OBS/engine).",
                 bg=SURFACE, fg=MUTED, font=("Segoe UI", 9), justify="left").pack(anchor="w")
        tk.Label(body, text="Kelola tujuan RTMP di panel kanan / tab TUJUAN di HP.",
                 bg=SURFACE, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(4, 0))

        right = self._card(wrap)
        right.pack(side="left", fill="both", expand=True)
        rbody = tk.Frame(right, bg=SURFACE)
        rbody.pack(padx=16, pady=14, fill="both", expand=True)
        tk.Label(rbody, text="Tujuan RTMP di HP", bg=SURFACE, fg=TEXT,
                 font=("Segoe UI", 12, "bold")).pack(anchor="w")
        tk.Label(rbody, text="Daftar dibaca dari aplikasi HP. Toggle ON/OFF tujuan diatur di HP.",
                 bg=SURFACE, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 8))

        self.dest_list = tk.Listbox(rbody, bg=SURFACE2, fg=TEXT, relief="flat",
                                    highlightbackground=BORDER, highlightthickness=1,
                                    font=("Segoe UI", 9), activestyle="none")
        self.dest_list.pack(fill="both", expand=True)

        addrow = tk.Frame(rbody, bg=SURFACE)
        addrow.pack(fill="x", pady=(10, 0))
        tk.Entry(addrow, textvariable=self.new_url, bg=SURFACE2, fg=TEXT,
                 insertbackground=TEXT, relief="flat", font=("Segoe UI", 10),
                 highlightbackground=BORDER, highlightthickness=1).pack(side="left", fill="x", expand=True)
        self._button(addrow, text="Tambah", command=self._add_destination).pack(side="left", padx=(8, 0))
        self._button(rbody, text="Hapus Tujuan Terpilih", command=self._remove_destination
                   ).pack(anchor="w", pady=(8, 0))

    # ------------------------------------------------------------ tab Detail
    def _detail_card(self, parent, title):
        card = self._card(parent)
        body = tk.Frame(card, bg=SURFACE)
        body.pack(padx=16, pady=14, fill="both", expand=True)
        tk.Label(body, text=title, bg=SURFACE, fg=TEXT,
                 font=("Segoe UI", 13, "bold")).pack(anchor="w", pady=(0, 10))
        fields = {}
        for key, label in [
            ("status", "Status"), ("ip", "IP"), ("model", "Model HP"),
            ("android", "Android"), ("device", "Device"), ("battery", "Baterai"),
            ("latency", "Respon HP"), ("pc_url", "URL PC"),
            ("uptime", "Uptime"), ("dests", "Tujuan aktif"),
            ("mode", "Mode engine"), ("pid", "PID engine"),
            ("scene", "Scene / profil"), ("args", "Argumen engine"),
            ("pcname", "Nama PC"), ("lanip", "IP LAN PC"), ("admin", "Hak akses"),
            ("python", "Python"), ("obsdir", "Folder OBS"),
        ]:
            row = tk.Frame(body, bg=SURFACE)
            row.pack(fill="x", pady=2)
            tk.Label(row, text=label, bg=SURFACE, fg=MUTED,
                     font=("Segoe UI", 9), width=16, anchor="w").pack(side="left")
            val = tk.Label(row, text="—", bg=SURFACE, fg=TEXT,
                           font=("Consolas", 9), anchor="w")
            val.pack(side="left", fill="x", expand=True)
            fields[key] = val
        return fields

    def _tab_detail(self, nb):
        tab = tk.Frame(nb, bg=BG)
        nb.add(tab, text="Detail HP & PC")
        wrap = tk.Frame(tab, bg=BG)
        wrap.pack(fill="both", expand=True, padx=10, pady=10)
        left_card = self._card(wrap)
        left_card.pack(side="left", fill="both", expand=True, padx=(0, 10))
        self.hp_fields = self._detail_card(left_card, "HP Terhubung")
        right_card = self._card(wrap)
        right_card.pack(side="left", fill="both", expand=True)
        self.pc_fields = self._detail_card(right_card, "PC Ini")
        # tombol refresh detail manual
        btns = tk.Frame(right_card, bg=SURFACE)
        btns.pack(padx=16, pady=(0, 14))
        self._button(btns, text="Segarkan Detail (ADB)", command=self._refresh_adb_info
                   ).pack(anchor="w")

    def _set_fields(self, fields, values):
        for key, val in values.items():
            lbl = fields.get(key)
            if lbl is not None:
                lbl.configure(text="—" if val in (None, "") else str(val))

    def _refresh_adb_info(self):
        ip = self._known_phone_ip()

        def fn():
            return adb_device_info(ip)
        self._run_bg(fn, lambda r, e: self._adb_done(r or {}))

    def _adb_done(self, info):
        self.adb_info = info or {}
        try:
            box = self.engine_status_text
            box.delete("1.0", "end")
            if self.engine_mode.get() == "direct":
                mode = "Direct (PC -> platform, tanpa Engine Control)"
            else:
                mode = "Relay (PC -> HP -> platform)"
            st = engine or {}
            lines = [
                f"Mode          : {mode}",
                f"Engine        : {'BERJALAN' if st.get('running') else 'BERHENTI'}"
                + (f" (PID {st.get('pid')}, {st.get('uptime_sec', 0)} dtk)" if st.get('running') else ""),
                f"Engine Control: {'BERJALAN' if self.last_engine is not None and self.engine_mode.get() != 'direct' else 'TIDAK DIPERLUKAN / MATI'}",
                f"Relay HP      : {'BERJALAN' if phone and phone.get('running') else 'BERHENTI / TIDAK TERJANGKAU'}",
            ]
            box.insert("end", "\n".join(lines))
        except Exception:
            pass
        self._update_detail_cards()

    # --------------------------------------------------------------- tab Log
    def _tab_log(self, nb):
        tab = tk.Frame(nb, bg=BG)
        nb.add(tab, text="Log")
        wrap = tk.Frame(tab, bg=BG)
        wrap.pack(fill="both", expand=True, padx=10, pady=10)

        self.engine_status_text = tk.Text(wrap, bg=SURFACE2, fg=TEXT, relief="flat",
                                          font=("Consolas", 9), height=4, wrap="word",
                                          highlightbackground=BORDER, highlightthickness=1)
        self.engine_status_text.pack(fill="x", pady=(0, 8))

        top = tk.Frame(wrap, bg=BG)
        top.pack(fill="x", pady=(0, 8))
        self._button(top, text="Muat Log Engine", command=self._refresh_engine_log).pack(side="left")
        self._button(top, text="Muat Log HP", command=self._refresh_phone_log).pack(side="left", padx=(8, 0))
        tk.Checkbutton(top, text="Auto-refresh log", variable=self.auto_log, bg=BG, fg=TEXT,
                       activebackground=BG, activeforeground=TEXT,
                       selectcolor=SURFACE2, font=("Segoe UI", 9)).pack(side="left", padx=(14, 0))

        self.engine_log_text = self._log_box(wrap, "Log Engine (engine.log)")
        self.engine_log_text.pack(fill="both", expand=True, pady=(0, 10))
        self.phone_log_text = self._log_box(wrap, "Log Relay HP")
        self.phone_log_text.pack(fill="both", expand=True)

    def _log_box(self, parent, title):
        frame = self._card(parent)
        body = tk.Frame(frame, bg=SURFACE)
        body.pack(padx=12, pady=10, fill="both", expand=True)
        tk.Label(body, text=title, bg=SURFACE, fg=MUTED,
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 6))
        txt = tk.Text(body, bg="#0D1117", fg="#C9D1D9", relief="flat",
                      font=("Consolas", 9), wrap="none", highlightbackground=BORDER,
                      highlightthickness=1)
        txt.pack(fill="both", expand=True)
        return txt

    # ------------------------------------------------------------ networking
    def _engine_status(self):
        data = json.loads(http_get(f"http://127.0.0.1:{ENGINE_PORT}/status", timeout=2))
        return data

    def _phone_status(self, ip):
        return json.loads(http_get(f"http://{ip}:{PHONE_PORT}/status.json", timeout=2))

    def _resolve_phone_ip(self, manual_only=False):
        """Cari HP: IP manual -> adb -> fallback. Kembalikan ip atau None."""
        manual = self.phone_ip.get().strip()
        candidates = []
        if manual:
            candidates.append(manual)
        if not manual_only:
            candidates += adb_ips()
        for ip in FALLBACK_IPS:
            if ip not in candidates:
                candidates.append(ip)
        for ip in candidates:
            try:
                self._phone_status(ip)
                return ip
            except Exception:
                continue
        return None

    def _detect_phone_background(self):
        ip = self._resolve_phone_ip()
        if ip:
            self.after(0, lambda: self._set_phone_ip(ip))

    def _set_phone_ip(self, ip):
        if not self.phone_ip.get().strip():
            self.phone_ip.set(ip)
        self._set_msg(f"HP ditemukan: {ip}")

    def _detect_phone(self):
        self._set_msg("Mendeteksi HP…")
        threading.Thread(target=self._detect_thread, daemon=True).start()

    def _detect_thread(self):
        ip = self._resolve_phone_ip()
        self.after(0, lambda: self._detect_done(ip))

    def _detect_done(self, ip):
        if ip:
            self.phone_ip.set(ip)
            self._set_msg(f"HP ditemukan: {ip}")
            self._save_settings()
        else:
            self._set_msg("HP tidak ditemukan. Isi IP HP manual, buka aplikasi Relay Live, pastikan satu jaringan.")
            messagebox.showwarning("HP tidak ditemukan",
                                   "Buka aplikasi Relay Live di HP dulu,\npastikan satu WiFi/LAN,\nlalu coba Deteksi HP lagi.")

    def _known_phone_ip(self):
        ip = self.phone_ip.get().strip()
        return ip or None

    # -------------------------------------------------------------- actions
    def _set_msg(self, text):
        self.msg.configure(text=text)

    def _run_bg(self, fn, done=None):
        def worker():
            try:
                result = fn()
                err = None
            except Exception as e:  # noqa: BLE001 - tampilkan ke user
                result, err = None, str(e)
            self.after(0, lambda: done(result, err) if done else None)
        threading.Thread(target=worker, daemon=True).start()

    def _toggle_control_server(self):
        # Server terjangkau (status SIAP/berjalan) -> hentikan; selain itu jalankan.
        if self.last_engine is not None:
            self._stop_control_server()
        else:
            self._start_control_server()

    # --------------------------------------------------------- proses & stop bersih
    @staticmethod
    def _hidden_flag():
        return getattr(subprocess, "CREATE_NO_WINDOW", 0) if WIN else 0

    @classmethod
    def _kill_pid_tree(cls, pid):
        """Hentikan PID beserta anaknya (CEF/obs-browser) tanpa jendela console."""
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            return
        if pid <= 0 or pid == os.getpid():
            return
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, text=True, errors="ignore",
                           timeout=10, creationflags=cls._hidden_flag())
        except (OSError, subprocess.TimeoutExpired):
            pass

    @classmethod
    def _hidden_ps(cls, script):
        try:
            return subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, errors="ignore", timeout=20,
                creationflags=cls._hidden_flag()).stdout or ""
        except (OSError, subprocess.TimeoutExpired):
            return ""

    @classmethod
    def _pids_matching(cls, pattern):
        if not WIN:
            return []
        out = cls._hidden_ps(
            "Get-CimInstance Win32_Process | "
            "Where-Object { $_.Name -match 'python' -and "
            f"$_.CommandLine -match '{pattern}' }} | "
            "Select-Object -ExpandProperty ProcessId")
        return [int(x) for x in re.findall(r"\d+", out) if int(x) != os.getpid()]

    @classmethod
    def _obs_engine_pids(cls):
        return cls._pids_matching(r"obs_engine\.py")

    @classmethod
    def _control_server_pids(cls):
        return cls._pids_matching(r"engine_control\.py")

    @classmethod
    def _kill_obs_engine_processes(cls):
        for pid in cls._obs_engine_pids():
            cls._kill_pid_tree(pid)

    @classmethod
    def _kill_all_engine_processes(cls):
        for pid in cls._obs_engine_pids() + cls._control_server_pids():
            cls._kill_pid_tree(pid)

    def _stop_control_server(self):
        def fn():
            # 1) minta API stop, 2) pastikan proses engine & server 8770 benar-benar mati
            try:
                http_post(f"http://127.0.0.1:{ENGINE_PORT}/stop", timeout=6)
            except Exception:
                pass
            if WIN:
                self._kill_all_engine_processes()
                out = self._hidden_ps(
                    "(Get-NetTCPConnection -State Listen -LocalPort "
                    f"{ENGINE_PORT} -ErrorAction SilentlyContinue | "
                    "Select-Object -ExpandProperty OwningProcess -Unique) -join ','")
                for pid in re.findall(r"\d+", out):
                    self._kill_pid_tree(pid)
            time.sleep(0.5)
            return True
        self._run_bg(fn, lambda r, e: self._set_msg(
            "Engine Control dihentikan." if not e else f"Gagal menghentikan Engine Control: {e}"))

    def _start_control_server(self):
        def fn():
            try:
                self._engine_status()
                return "already"
            except Exception:
                pass
            if not ENGINE_CONTROL.is_file():
                raise RuntimeError(f"engine_control.py tidak ditemukan di {HERE}")
            pyw = shutil.which("pyw") or shutil.which("pythonw")
            exe = pyw or shutil.which("python") or shutil.which("pythonw") or sys.executable
            kwargs = {"cwd": str(HERE)}
            kwargs["creationflags"] = self._hidden_flag()
            subprocess.Popen([exe, "-u", str(ENGINE_CONTROL)], **kwargs)
            time.sleep(1.2)
            self._engine_status()
            return "started"
        self._run_bg(fn, lambda r, e: self._set_msg(
            "Engine Control sudah berjalan." if r == "already" else
            "Engine Control dijalankan." if r == "started" else
            f"Gagal menjalankan Engine Control: {e}"))

    def _start_engine(self):
        mode = self.engine_mode.get()
        if mode == "direct":
            self._save_settings()
            self._start_engine_direct()
            return
        params = {"mode": mode, "bitrate": "4000",
                  "width": "0", "height": "0"}
        if mode == "relay":
            params["hp"] = self.phone_ip.get().strip() or "auto"
            params["key"] = self.local_key.get().strip() or "streampx"
        if self.scene.get() != DEFAULT_OPTION:
            params["scene"] = self.scene.get()
        if self.profile.get() != DEFAULT_OPTION:
            params["profile"] = self.profile.get()
        if self.collection.get() != DEFAULT_OPTION:
            params["collection"] = self.collection.get()
        self._save_settings()
        url = f"http://127.0.0.1:{ENGINE_PORT}/start?" + urllib.parse.urlencode(params)

        def fn():
            # Pastikan Engine Control (8770) jalan dulu - otomatis bila belum.
            try:
                self._engine_status()
            except Exception:
                if not ENGINE_CONTROL.is_file():
                    raise RuntimeError(f"engine_control.py tidak ditemukan di {HERE}")
                pyw = shutil.which("pyw") or shutil.which("pythonw")
                exe = pyw or shutil.which("python") or sys.executable
                kwargs = {"cwd": str(HERE)}
                if pyw:
                    kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                subprocess.Popen([exe, "-u", str(ENGINE_CONTROL)], **kwargs)
                for _ in range(24):
                    time.sleep(0.25)
                    try:
                        self._engine_status()
                        break
                    except Exception:
                        continue
            http_post(url, timeout=15)
            time.sleep(2)
            st = self._engine_status()
            if not st.get("running"):
                tail = "\n".join((st.get("log_tail") or [])[-8:])
                raise RuntimeError("Engine berhenti saat mulai:\n" + (tail or "lihat engine.log"))
            return st
        self._run_bg(fn, lambda r, e: self._set_msg(
            f"Engine dijalankan (mode {mode})." if not e else
            f"Gagal menjalankan engine: {str(e)[:400]}"))

    def _stop_engine(self):
        if self.engine_mode.get() == "direct" or self._direct_running():
            self._stop_engine_direct()
            return
        def fn():
            try:
                http_post(f"http://127.0.0.1:{ENGINE_PORT}/stop", timeout=10)
            except Exception:
                pass
            # Pastikan benar-benar berhenti walau engine jalan di proses lain
            self._kill_obs_engine_processes()
            return True
        self._run_bg(fn, lambda r, e: self._set_msg(
            "Engine dihentikan." if not e else f"Gagal menghentikan engine: {e}"))

    # --------------------------------------------------- mode direct (tanpa 8770)
    def _direct_running(self):
        return self.direct_proc is not None and self.direct_proc.poll() is None

    def _engine_script(self):
        script = HERE / "obs_engine.py"
        if not script.is_file():
            raise RuntimeError(f"obs_engine.py tidak ditemukan di {HERE}")
        return script

    def _direct_status(self):
        running = self._direct_running()
        return {
            "running": running,
            "pid": self.direct_proc.pid if running else None,
            "uptime_sec": int(time.time() - self.direct_started_at) if running else 0,
            "args": ["DIRECT"] + (["--scene", self.scene.get()] if self.scene.get() != DEFAULT_OPTION else []),
            "exit_code": (self.direct_proc.returncode
                          if self.direct_proc is not None and not running else None),
            "log_tail": log_tail(40),
        }

    def _start_engine_direct(self):
        def fn():
            if self._direct_running():
                return "already"
            # hentikan engine_control bila jalan supaya tidak tabrakan
            try:
                http_post(f"http://127.0.0.1:{ENGINE_PORT}/stop", timeout=3)
            except Exception:
                pass
            cmd = [shutil.which("pyw") or shutil.which("python") or sys.executable,
                   "-u", str(self._engine_script())]
            if self.scene.get() != DEFAULT_OPTION:
                cmd += ["--scene", self.scene.get()]
            if self.profile.get() != DEFAULT_OPTION:
                cmd += ["--profile", self.profile.get()]
            if self.collection.get() != DEFAULT_OPTION:
                cmd += ["--collection", self.collection.get()]
            self.direct_log_file = open(ENGINE_LOG, "a", encoding="utf-8")
            self.direct_log_file.write(
                f"\n===== direct start {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n"
                + "CMD: " + " ".join(cmd) + "\n")
            self.direct_log_file.flush()
            kwargs = {"cwd": str(HERE), "stdout": self.direct_log_file,
                      "stderr": subprocess.STDOUT}
            kwargs["creationflags"] = self._hidden_flag()
            self.direct_proc = subprocess.Popen(cmd, **kwargs)
            self.direct_started_at = time.time()
            time.sleep(2)
            if not self._direct_running():
                tail = "\n".join(log_tail(8))
                raise RuntimeError("Engine berhenti saat mulai:\n" + (tail or "lihat engine.log"))
            return "started"
        self._run_bg(fn, lambda r, e: self._set_msg(
            "Engine langsung dijalankan (mode Direct, tanpa Engine Control)."
            if not e else f"Gagal menjalankan engine: {str(e)[:400]}"))

    def _stop_engine_direct(self):
        def fn():
            proc = self.direct_proc
            self.direct_proc = None
            if proc and proc.poll() is None:
                self._kill_pid_tree(proc.pid)
                try:
                    proc.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    pass
            self._kill_all_engine_processes()
            if self.direct_log_file:
                try:
                    self.direct_log_file.close()
                except Exception:
                    pass
                self.direct_log_file = None
            return True
        self._run_bg(fn, lambda r, e: self._set_msg(
            "Engine dihentikan." if not e else f"Gagal menghentikan engine: {e}"))

    def _restart_engine(self):
        def fn():
            if self.engine_mode.get() == "direct":
                proc = self.direct_proc
                self.direct_proc = None
                if proc and proc.poll() is None:
                    self._kill_pid_tree(proc.pid)
                    try:
                        proc.wait(timeout=6)
                    except subprocess.TimeoutExpired:
                        pass
                self._kill_all_engine_processes()
                if self.direct_log_file:
                    try:
                        self.direct_log_file.close()
                    except Exception:
                        pass
                    self.direct_log_file = None
            else:
                try:
                    http_post(f"http://127.0.0.1:{ENGINE_PORT}/stop", timeout=8)
                except Exception:
                    pass
            time.sleep(1)
            return True
        self._run_bg(fn, lambda r, e: self.after(0, self._start_engine))

    def _toggle_engine(self):
        # Aksi mengikuti status terakhir dari polling.
        if self.engine_mode.get() == "direct":
            if self._direct_running():
                self._stop_engine_direct()
            else:
                self._start_engine_direct()
            return
        if self.last_engine and self.last_engine.get("running"):
            self._stop_engine()
        else:
            self._start_engine()

    def _toggle_relay(self):
        if self.last_phone and self.last_phone.get("running"):
            self._phone_stop()
        else:
            self._phone_start()

    def _phone_start(self):
        ip = self._known_phone_ip()
        if not ip:
            self._set_msg("IP HP belum terisi. Isi manual atau tekan Deteksi HP.")
            return

        def fn():
            http_post(f"http://{ip}:{PHONE_PORT}/start", timeout=8)
            return True
        self._run_bg(fn, lambda r, e: self._set_msg(
            "Relay di HP diminta mulai." if not e else f"Gagal mulai relay: {e}"))

    def _phone_stop(self):
        ip = self._known_phone_ip()
        if not ip:
            self._set_msg("IP HP belum terisi.")
            return

        def fn():
            http_post(f"http://{ip}:{PHONE_PORT}/stop", timeout=8)
            return True
        self._run_bg(fn, lambda r, e: self._set_msg(
            "Relay di HP dihentikan." if not e else f"Gagal henti relay: {e}"))

    def _add_destination(self):
        url = self.new_url.get().strip()
        ip = self._known_phone_ip()
        if not url or "://" not in url:
            messagebox.showwarning("URL tidak valid", "Tempel URL RTMP lengkap, contoh:\nrtmp://a.rtmp.youtube.com/live2/KEY")
            return
        if not ip:
            self._set_msg("IP HP belum terisi.")
            return

        def fn():
            q = urllib.parse.urlencode({"url": url})
            return json.loads(http_get(f"http://{ip}:{PHONE_PORT}/add?{q}", timeout=5))
        self._run_bg(fn, lambda r, e: (
            self.new_url.set(""), self._set_msg("Tujuan ditambah." if not e else f"Gagal: {e}")))

    def _remove_destination(self):
        sel = self.dest_list.curselection()
        ip = self._known_phone_ip()
        if not sel or not ip:
            return
        url = self.dest_urls[sel[0]]

        def fn():
            q = urllib.parse.urlencode({"url": url})
            return json.loads(http_get(f"http://{ip}:{PHONE_PORT}/remove?{q}", timeout=5))
        self._run_bg(fn, lambda r, e: self._set_msg(
            "Tujuan dihapus." if not e else f"Gagal: {e}"))

    def _copy_pc_url(self):
        text = self.lbl_pc_url.cget("text").replace("URL PC: ", "").strip()
        if text and text != "—":
            self.clipboard_clear()
            self.clipboard_append(text)
            self._set_msg("URL PC disalin.")

    def _relaunch_admin(self):
        if WIN:
            params = f'"{str(Path(__file__).resolve())}"'
            ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, str(HERE), 1)
        self._on_close(destroy_only=True)

    # ------------------------------------------------------------------ log
    def _refresh_engine_log(self):
        text = ""
        try:
            lines = ENGINE_LOG.read_text(encoding="utf-8", errors="replace").splitlines()
            text = "\n".join(lines[-300:])
        except OSError:
            text = "(engine.log belum ada)"
        self._set_log(self.engine_log_text, text)

    def _refresh_phone_log(self):
        ip = self._known_phone_ip()
        if not ip:
            return

        def fn():
            return http_get(f"http://{ip}:{PHONE_PORT}/log.txt", timeout=4)
        self._run_bg(fn, lambda r, e: self._set_log(
            self.phone_log_text, "\n".join((r or "").splitlines()[-200:]) if not e
            else f"(gagal memuat log HP: {e})"))

    @staticmethod
    def _set_log(widget, text):
        widget.delete("1.0", "end")
        widget.insert("end", text)
        widget.see("end")

    # --------------------------------------------------------------- polling
    def _poll_loop(self):
        while not self.poll_stop.is_set():
            self._poll_count += 1
            engine = phone = None
            latency = None
            if self.engine_mode.get() == "direct" or self._direct_running():
                engine = self._direct_status()
            else:
                try:
                    engine = self._engine_status()
                except Exception:
                    engine = None
            ip = self._known_phone_ip()
            if ip:
                try:
                    t0 = time.time()
                    phone = self._phone_status(ip)
                    latency = int((time.time() - t0) * 1000)
                except Exception:
                    phone = None
            self.last_engine, self.last_phone, self.phone_latency_ms = engine, phone, latency
            self.after(0, lambda e=engine, p=phone: self._update_status(e, p))
            # info ADB (model/baterai) tidak perlu tiap poll: tiap ~15 detik
            if phone is not None and self._poll_count % 6 == 0:
                self.after(0, self._refresh_adb_info)
            if self.auto_log.get():
                self.after(0, self._refresh_engine_log)
                self.after(0, self._refresh_phone_log)
            self.poll_stop.wait(2.5)

    @staticmethod
    def _fmt_uptime(sec):
        sec = int(sec or 0)
        if sec < 60:
            return f"{sec} dtk"
        if sec < 3600:
            return f"{sec // 60}m {sec % 60:02d}d"
        return f"{sec // 3600}j {(sec % 3600) // 60:02d}m"

    def _update_status(self, engine, phone):
        if engine is None:
            self.lbl_ctrl.configure(text="TIDAK BERJALAN", fg=RED)
            self.det_ctrl.configure(text="Klik Jalankan Engine Control di tab Engine PC")
        elif engine.get("running"):
            up = engine.get("uptime_sec") or 0
            self.lbl_ctrl.configure(text=f"● AKTIF · {self._fmt_uptime(up)}", fg=GREEN)
            self.det_ctrl.configure(
                text=f"Server 8770 · PID engine {engine.get('pid') or '—'}")
        else:
            self.lbl_ctrl.configure(text="○ SIAP (server jalan)", fg=LIME)
            self.det_ctrl.configure(text="Engine belum dijalankan")

        if engine is not None and engine.get("running"):
            args = engine.get("args") or []
            mode = "direct" if "--hp" not in args else "relay"
            self.lbl_engine.configure(
                text=f"● BERJALAN ({mode}) · PID {engine.get('pid')}", fg=GREEN)
            scene = ""
            if "--scene" in args:
                scene = args[args.index("--scene") + 1]
            self.det_engine.configure(
                text=(f"Scene: {scene} · " if scene else "")
                + f"Uptime {self._fmt_uptime(engine.get('uptime_sec'))}")
        else:
            self.lbl_engine.configure(text="○ BERHENTI", fg=MUTED)
            self.det_engine.configure(text="obs_engine.py tidak berjalan")

        # Tombol Engine Control: server terjangkau (SIAP) berarti tampil Hentikan.
        # Mode direct tidak memerlukan Engine Control.
        if self.engine_mode.get() == "direct":
            self.btn_control_toggle.configure(text="Engine Control (tidak diperlukan)",
                                              style="TButton")
        elif engine is None:
            self.btn_control_toggle.configure(text="▶  Jalankan Engine Control",
                                              style="Accent.TButton")
        else:
            self.btn_control_toggle.configure(text="■  Hentikan Engine Control",
                                              style="TButton")

        # Tombol engine: satu tombol, label mengikuti status.
        if engine is not None and engine.get("running"):
            self.btn_engine_toggle.configure(text="■  Hentikan Engine", style="TButton")
        else:
            self.btn_engine_toggle.configure(text="▶  Jalankan Engine", style="Accent.TButton")

        if phone is None:
            self.lbl_relay.configure(text="✕ HP TIDAK TERJANGKAU", fg=RED)
            self.det_relay.configure(text="Cek IP HP / satu jaringan WiFi")
            self.btn_relay_toggle.configure(text="▶  Mulai Relay di HP",
                                            style="Accent.TButton")
            self.lbl_pc_url.configure(text="URL PC: —")
            self._update_dest_list([])
        else:
            if phone.get("running") and not phone.get("waiting_for_pc"):
                txt = f"● LIVE · {phone.get('stats') or 'terhubung PC'}"
                color = GREEN
            elif phone.get("running"):
                txt = "● BERJALAN · menunggu PC"
                color = AMBER
            else:
                txt = "○ BERHENTI"
                color = MUTED
            self.lbl_relay.configure(text=txt, fg=color)
            if phone.get("running"):
                self.btn_relay_toggle.configure(text="■  Hentikan Relay", style="TButton")
            else:
                self.btn_relay_toggle.configure(text="▶  Mulai Relay di HP",
                                                style="Accent.TButton")
            self.det_relay.configure(
                text=f"{len(phone.get('destinations') or [])} platform aktif")
            self.lbl_pc_url.configure(text=f"URL PC: {phone.get('pc_url', '—')}")
            if not self.phone_loaded_once:
                self.phone_loaded_once = True
                if phone.get("local_key"):
                    self.local_key.set(phone["local_key"])
            self._update_dest_list(phone.get("destinations") or [])
        self._update_detail_cards()

    def _update_detail_cards(self):
        phone, engine = self.last_phone, self.last_engine
        adb = self.adb_info or {}
        results = {}
        if phone:
            if phone.get("running") and not phone.get("waiting_for_pc"):
                results["status"] = "LIVE — terhubung ke PC"
            elif phone.get("running"):
                results["status"] = "Berjalan — menunggu PC"
            else:
                results["status"] = "Berhenti"
            results["ip"] = phone.get("ip") or self._known_phone_ip() or ""
            results["pc_url"] = phone.get("pc_url") or ""
            results["uptime"] = self._fmt_uptime(phone.get("uptime_sec"))
            dests = phone.get("destinations") or []
            results["dests"] = f"{len(dests)} aktif" + (
                " (" + ", ".join(platform_of(u) for u in dests) + ")" if dests else "")
        else:
            results.update({"status": "Tidak terjangkau", "ip": self._known_phone_ip() or ""})
        results["model"] = adb.get("model") or ""
        results["android"] = (f"Android {adb['android']}" if adb.get("android") else "")
        results["device"] = adb.get("device") or adb.get("serial") or ""
        if adb.get("battery") is not None:
            results["battery"] = f"{adb['battery']}%" + (" (mengisi)" if adb.get("charging") else "")
        results["latency"] = (f"{self.phone_latency_ms} ms"
                              if self.phone_latency_ms is not None else "")
        self._set_fields(self.hp_fields, results)

        pc = {}
        pc["pcname"] = socket.gethostname()
        pc["lanip"] = local_lan_ip()
        pc["admin"] = "Administrator" if is_admin() else "Bukan admin (Game Capture bisa hitam)"
        pc["python"] = f"{platform.python_implementation()} {platform.python_version()}"
        pc["obsdir"] = str(OBS_CONFIG)
        if engine and engine.get("running"):
            args = engine.get("args") or []
            pc["status"] = f"Berjalan · PID {engine.get('pid')}"
            pc["pid"] = str(engine.get("pid") or "")
            pc["mode"] = "direct" if "--hp" not in args else "relay ke HP"
            scene = args[args.index("--scene") + 1] if "--scene" in args else "(default OBS)"
            prof = args[args.index("--profile") + 1] if "--profile" in args else "(default OBS)"
            pc["scene"] = f"{scene} · profil {prof}"
            pc["args"] = " ".join(str(a) for a in args)
            pc["uptime"] = self._fmt_uptime(engine.get("uptime_sec"))
        elif engine:
            pc.update({"status": "Server jalan, engine berhenti", "mode": "—", "pid": "—"})
        else:
            pc.update({"status": "Engine Control tidak jalan", "mode": "—", "pid": "—"})
        self._set_fields(self.pc_fields, pc)

    def _update_dest_list(self, urls):
        if urls == self.dest_urls:
            return
        self.dest_urls = list(urls)
        self.dest_list.delete(0, "end")
        for u in self.dest_urls:
            self.dest_list.insert("end", f"{platform_of(u)} — {u}")

    # ----------------------------------------------------------------- close
    def _on_close(self, destroy_only=False):
        self._save_settings()
        self.poll_stop.set()
        if not destroy_only:
            pass
        self.destroy()


def main():
    RelayGui().mainloop()


if __name__ == "__main__":
    main()
