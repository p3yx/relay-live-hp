#!/usr/bin/env python3
"""
Panel GUI PC untuk Relay Live HP — mengelola engine tanpa script/batch.

Jalankan:  python relay_gui.py        (atau dobel-klik RelayLiveGUI.bat)

Yang bisa dilakukan dari sini:
  - Jalankan/berhentikan server engine_control.py (port 8770)
  - Jalankan/berhentikan obs_engine.py (mode Relay ke HP / Direct ke platform)
    dengan pilihan scene/profile/collection yang dibaca dari config OBS.
    Setting encode (encoder/bitrate/preset/resolusi) mengikuti OBS — tidak
    di-override oleh panel ini.
  - Deteksi HP, mulai/berhentikan relay di HP, atur setting encode HP,
    tambah/hapus tujuan RTMP, lihat log engine & log relay.

Hanya memakai library standar Python (tkinter + urllib), tanpa instalasi.
Konfigurasi panel disimpan di relay_gui.json di folder ini.
"""
import configparser
import ctypes
import json
import os
import re
import shutil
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

HERE = Path(__file__).resolve().parent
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
        self.title("Relay Live HP — Panel PC")
        self.geometry("1040x720")
        self.minsize(900, 620)
        self.configure(bg=BG)
        self.poll_stop = threading.Event()
        self.dest_urls = []
        self.phone_loaded_once = False

        self.cfg = self._load_settings()
        self._build_style()
        self._build_vars()
        self._build_ui()
        self._refresh_scenes()
        self._apply_loaded_phone_settings()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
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
            "bitrate": self.bitrate.get().strip(),
            "local_key": self.local_key.get().strip(),
            "scene": self.scene.get(),
            "profile": self.profile.get(),
            "collection": self.collection.get(),
            "enc_encoder": self.enc_encoder.get(),
            "enc_mode": self.enc_mode.get(),
            "enc_scale": self.enc_scale.get(),
            "enc_fps": self.enc_fps.get().strip(),
            "enc_bitrate": self.enc_bitrate.get().strip(),
            "enc_preset": self.enc_preset.get(),
        }
        try:
            SETTINGS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False),
                                     encoding="utf-8")
        except OSError:
            pass

    def _apply_loaded_phone_settings(self):
        # nilai tersimpan untuk HP cukup ditampilkan; pertama kali status HP
        # diterima, _load_phone_into_form() akan menimpanya dengan nilai asli.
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
        style.map("TButton", background=[("active", "#2A3348"), ("disabled", "#12161F")],
                  foreground=[("disabled", MUTED)])
        style.configure("Accent.TButton", background=RED, foreground="white",
                        font=("Segoe UI", 11, "bold"), borderwidth=0, padding=(12, 9))
        style.map("Accent.TButton", background=[("active", "#C71E14"), ("disabled", "#12161F")],
                  foreground=[("disabled", MUTED)])
        style.configure("TEntry", fieldbackground=SURFACE2, foreground=TEXT,
                        insertcolor=TEXT, borderwidth=1, padding=(7, 5))
        style.configure("TCombobox", fieldbackground=SURFACE2, foreground=TEXT,
                        borderwidth=1, padding=(6, 4))
        style.configure("TRadiobutton", background=SURFACE, foreground=TEXT,
                        font=("Segoe UI", 10))
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=SURFACE, foreground=MUTED,
                        font=("Segoe UI", 10, "bold"), padding=(16, 7), borderwidth=0)
        style.map("TNotebook.Tab", background=[("selected", SURFACE2)],
                  foreground=[("selected", TEXT)])

    # ---------------------------------------------------------------- vars
    def _build_vars(self):
        c = self.cfg
        self.phone_ip = tk.StringVar(value=c.get("phone_ip", ""))
        self.engine_mode = tk.StringVar(value=c.get("engine_mode", "relay"))
        self.bitrate = tk.StringVar(value=c.get("bitrate", "4000"))
        self.local_key = tk.StringVar(value=c.get("local_key", "streampx"))
        self.scene = tk.StringVar(value=c.get("scene", DEFAULT_OPTION))
        self.profile = tk.StringVar(value=c.get("profile", DEFAULT_OPTION))
        self.collection = tk.StringVar(value=c.get("collection", DEFAULT_OPTION))
        self.enc_encoder = tk.StringVar(value=c.get("enc_encoder", "auto"))
        self.enc_mode = tk.StringVar(value=c.get("enc_mode", "encode"))
        self.enc_scale = tk.StringVar(value=c.get("enc_scale", "1080v"))
        self.enc_fps = tk.StringVar(value=c.get("enc_fps", "30"))
        self.enc_bitrate = tk.StringVar(value=c.get("enc_bitrate", "7000"))
        self.enc_preset = tk.StringVar(value=c.get("enc_preset", "veryfast"))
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
        tk.Label(head, text="Relay Live HP", bg=BG, fg=TEXT,
                 font=("Segoe UI", 20, "bold")).pack(side="left")
        tk.Label(head, text="  Panel PC", bg=BG, fg=MUTED,
                 font=("Segoe UI", 13)).pack(side="left", pady=(8, 0))
        if is_admin():
            tk.Label(head, text="  ADMINISTRATOR  ", bg="#14301B", fg=GREEN,
                     font=("Segoe UI", 9, "bold")).pack(side="right", pady=(6, 0))
        else:
            b = ttk.Button(head, text="Jalankan sebagai Administrator",
                           style="Accent.TButton", command=self._relaunch_admin)
            b.pack(side="right")
            tk.Label(head, text="Game Capture butuh Admin. ", bg=BG, fg=AMBER,
                     font=("Segoe UI", 9)).pack(side="right")

        # status cards
        cards = tk.Frame(self, bg=BG)
        cards.pack(fill="x", padx=16, pady=8)
        self.lbl_ctrl = self._status_card(cards, "ENGINE CONTROL (8770)", "—", MUTED)
        self.lbl_engine = self._status_card(cards, "ENGINE OBS (PC)", "—", MUTED)
        self.lbl_relay = self._status_card(cards, "RELAY HP (8768)", "—", MUTED)

        self.msg = tk.Label(self, text="Siap. Panel membaca status tiap 2,5 detik.",
                            bg=BG, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.msg.pack(fill="x", padx=18, pady=(0, 6))

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        self._tab_engine(nb)
        self._tab_relay(nb)
        self._tab_log(nb)

    def _status_card(self, parent, title, value, color):
        card = self._card(parent)
        card.pack(side="left", fill="x", expand=True, padx=(0, 10))
        inner = tk.Frame(card, bg=SURFACE)
        inner.pack(padx=14, pady=10, anchor="w")
        tk.Label(inner, text=title, bg=SURFACE, fg=MUTED,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w")
        lbl = tk.Label(inner, text=value, bg=SURFACE, fg=color,
                       font=("Segoe UI", 13, "bold"))
        lbl.pack(anchor="w", pady=(2, 0))
        return lbl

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
        ttk.Radiobutton(radios, text="Relay ke HP (encode final di HP)",
                        variable=self.engine_mode, value="relay").pack(anchor="w")
        ttk.Radiobutton(radios, text="Direct ke platform (profil OBS)",
                        variable=self.engine_mode, value="direct").pack(anchor="w", pady=(3, 0))
        tk.Label(body, text="Setting encode/resolusi mengikuti OBS (tidak di-override).",
                 bg=SURFACE, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 10))

        self._entry_row(body, "IP HP (kosong = auto)", self.phone_ip, width=30).pack(fill="x", pady=(0, 10))
        self._entry_row(body, "Bitrate transport PC→HP (kbps, parameter engine)",
                        self.bitrate, width=14).pack(fill="x", pady=(0, 10))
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
        tk.Label(rbody, text="Server kontrol dulu, baru engine.",
                 bg=SURFACE, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 12))
        ttk.Button(rbody, text="Jalankan Engine Control", width=30,
                   command=self._start_control_server).pack(fill="x", pady=(0, 8))
        ttk.Button(rbody, text="▶  Jalankan Engine", style="Accent.TButton",
                   width=30, command=self._start_engine).pack(fill="x", pady=(0, 8))
        ttk.Button(rbody, text="■  Hentikan Engine", width=30,
                   command=self._stop_engine).pack(fill="x", pady=(0, 16))
        ttk.Button(rbody, text="Buka status engine (browser)", width=30,
                   command=lambda: self._open_url(f"http://127.0.0.1:{ENGINE_PORT}/status")
                   ).pack(fill="x", pady=(0, 8))
        ttk.Button(rbody, text="Buka folder log", width=30,
                   command=self._open_folder).pack(fill="x")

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
        ttk.Button(row, text="Deteksi HP", command=self._detect_phone).pack(side="left", padx=(8, 0))

        self.lbl_pc_url = tk.Label(body, text="URL PC: —", bg=SURFACE, fg=MUTED,
                                   font=("Segoe UI", 9))
        self.lbl_pc_url.pack(anchor="w", pady=(4, 10))

        btns = tk.Frame(body, bg=SURFACE)
        btns.pack(fill="x", pady=(0, 14))
        ttk.Button(btns, text="▶  Mulai Relay di HP", style="Accent.TButton",
                   command=self._phone_start).pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="■  Hentikan Relay", command=self._phone_stop).pack(side="left")
        ttk.Button(btns, text="Salin URL PC", command=self._copy_pc_url).pack(side="left", padx=(8, 0))

        tk.Label(body, text="Setting encode HP", bg=SURFACE, fg=TEXT,
                 font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(4, 6))
        grid = tk.Frame(body, bg=SURFACE)
        grid.pack(fill="x")
        self._combo_cell(grid, 0, 0, "Encoder", self.enc_encoder,
                         ["auto", "mediacodec", "libx264"])
        self._combo_cell(grid, 0, 1, "Mode", self.enc_mode, ["encode", "copy"])
        self._combo_cell(grid, 0, 2, "Preset (libx264)", self.enc_preset,
                         ["ultrafast", "superfast", "veryfast"])
        self._combo_cell(grid, 1, 0, "Skala", self.enc_scale,
                         ["1080v", "1080h", "720v", "720h", "asli"])
        self._entry_cell(grid, 1, 1, "FPS", self.enc_fps)
        self._entry_cell(grid, 1, 2, "Bitrate HP (kbps)", self.enc_bitrate)
        for col in range(3):
            grid.columnconfigure(col, weight=1)
        ttk.Button(body, text="Terapkan Setting ke HP", command=self._phone_apply_config
                   ).pack(anchor="w", pady=(14, 0))
        tk.Label(body, text="Filter video (Lanczos/Bilinear/Off) diatur di aplikasi HP pada encoder CPU.",
                 bg=SURFACE, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(8, 0))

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
        ttk.Button(addrow, text="Tambah", command=self._add_destination).pack(side="left", padx=(8, 0))
        ttk.Button(rbody, text="Hapus Tujuan Terpilih", command=self._remove_destination
                   ).pack(anchor="w", pady=(8, 0))

    # --------------------------------------------------------------- tab Log
    def _tab_log(self, nb):
        tab = tk.Frame(nb, bg=BG)
        nb.add(tab, text="Log")
        wrap = tk.Frame(tab, bg=BG)
        wrap.pack(fill="both", expand=True, padx=10, pady=10)

        top = tk.Frame(wrap, bg=BG)
        top.pack(fill="x", pady=(0, 8))
        ttk.Button(top, text="Muat Log Engine", command=self._refresh_engine_log).pack(side="left")
        ttk.Button(top, text="Muat Log HP", command=self._refresh_phone_log).pack(side="left", padx=(8, 0))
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
            self._set_msg("HP tidak ditemukan. Isi IP HP manual, buka aplikasi Relay Live HP, pastikan satu jaringan.")
            messagebox.showwarning("HP tidak ditemukan",
                                   "Buka aplikasi Relay Live HP di HP dulu,\npastikan satu WiFi/LAN,\nlalu coba Deteksi HP lagi.")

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
            exe = pyw or sys.executable
            kwargs = {"cwd": str(HERE)}
            if pyw:
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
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
        params = {"mode": mode, "bitrate": self.bitrate.get().strip() or "4000",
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
            http_post(url, timeout=10)
            time.sleep(1)
            return self._engine_status()
        self._run_bg(fn, lambda r, e: self._set_msg(
            f"Engine dijalankan (mode {mode})." if not e else
            f"Gagal menjalankan engine: {e} — pastikan Engine Control berjalan."))

    def _stop_engine(self):
        def fn():
            http_post(f"http://127.0.0.1:{ENGINE_PORT}/stop", timeout=10)
            return True
        self._run_bg(fn, lambda r, e: self._set_msg(
            "Engine dihentikan." if not e else f"Gagal menghentikan engine: {e}"))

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

    def _phone_apply_config(self):
        ip = self._known_phone_ip()
        if not ip:
            self._set_msg("IP HP belum terisi.")
            return
        params = {
            "encoder": self.enc_encoder.get(),
            "mode": self.enc_mode.get(),
            "scale": self.enc_scale.get(),
            "fps": self.enc_fps.get().strip() or "30",
            "bitrate": self.enc_bitrate.get().strip() or "7000",
            "preset": self.enc_preset.get(),
        }
        self._save_settings()
        url = f"http://{ip}:{PHONE_PORT}/config?" + urllib.parse.urlencode(params)

        def fn():
            return json.loads(http_get(url, timeout=5))
        self._run_bg(fn, lambda r, e: self._set_msg(
            "Setting HP diterapkan." if not e else f"Gagal menerapkan setting: {e}"))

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

    def _open_url(self, url):
        try:
            os.startfile(url)  # type: ignore[attr-defined]
        except OSError:
            self.clipboard_clear()
            self.clipboard_append(url)
            self._set_msg(f"URL disalin: {url}")

    def _open_folder(self):
        try:
            os.startfile(str(HERE))  # type: ignore[attr-defined]
        except OSError:
            pass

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
            engine = phone = None
            try:
                engine = self._engine_status()
            except Exception:
                engine = None
            ip = self._known_phone_ip()
            if ip:
                try:
                    phone = self._phone_status(ip)
                except Exception:
                    phone = None
            self.after(0, lambda e=engine, p=phone: self._update_status(e, p))
            if self.auto_log.get():
                self.after(0, self._refresh_engine_log)
                self.after(0, self._refresh_phone_log)
            self.poll_stop.wait(2.5)

    def _update_status(self, engine, phone):
        if engine is None:
            self.lbl_ctrl.configure(text="TIDAK BERJALAN", fg=RED)
        elif engine.get("running"):
            up = engine.get("uptime_sec") or 0
            self.lbl_ctrl.configure(text=f"AKTIF · {up // 60}m {up % 60:02d}d", fg=GREEN)
        else:
            self.lbl_ctrl.configure(text="SIAP (server jalan)", fg=LIME)

        if engine is not None and engine.get("running"):
            args = engine.get("args") or []
            mode = "direct" if "--hp" not in args else "relay"
            self.lbl_engine.configure(
                text=f"BERJALAN ({mode}) · PID {engine.get('pid')}", fg=GREEN)
        else:
            self.lbl_engine.configure(text="BERHENTI", fg=MUTED)

        if phone is None:
            self.lbl_relay.configure(text="HP TIDAK TERJANGKAU", fg=RED)
        else:
            if phone.get("running") and not phone.get("waiting_for_pc"):
                txt = f"LIVE · {phone.get('stats') or 'terhubung PC'}"
                color = GREEN
            elif phone.get("running"):
                txt = "BERJALAN · menunggu PC"
                color = AMBER
            else:
                txt = "BERHENTI"
                color = MUTED
            self.lbl_relay.configure(text=txt, fg=color)
            self.lbl_pc_url.configure(text=f"URL PC: {phone.get('pc_url', '—')}")
            if not self.phone_loaded_once:
                self.phone_loaded_once = True
                self._load_phone_into_form(phone)
            self._update_dest_list(phone.get("destinations") or [])

    def _load_phone_into_form(self, phone):
        try:
            if phone.get("encoder_choice") in ("auto", "mediacodec", "libx264"):
                self.enc_encoder.set(phone["encoder_choice"])
            if phone.get("mode") in ("encode", "copy"):
                self.enc_mode.set(phone["mode"])
            if phone.get("scale"):
                self.enc_scale.set(phone["scale"])
            if phone.get("fps"):
                self.enc_fps.set(str(phone["fps"]))
            if phone.get("bitrate"):
                self.enc_bitrate.set(str(phone["bitrate"]))
            if phone.get("preset") in ("ultrafast", "superfast", "veryfast"):
                self.enc_preset.set(phone["preset"])
            if phone.get("local_key"):
                self.local_key.set(phone["local_key"])
        except Exception:
            pass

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
