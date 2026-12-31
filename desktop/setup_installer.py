#!/usr/bin/env python3
"""
Setup installer Relay Live (panel PC).

Build:  python -m PyInstaller --onefile --windowed --name RelayLive-Setup ^
          --icon relay_icon.ico --add-data "payload.zip;." setup_installer.py
        (payload.zip dibuat make_payload.py)

Di PC baru pengguna tinggal menjalankan RelayLive-Setup.exe:
  - file panel + script engine diekstrak ke folder tujuan
    (default %LOCALAPPDATA%\\Programs\\RelayLive),
  - pintasan desktop & Start Menu dibuat,
  - terdaftar di Settings > Apps (bisa di-uninstall dari sana),
  - OBS Studio tetap harus terpasang terpisah (syarat engine).

Mode tanpa UI (untuk pengujian):
  RelayLive-Setup.exe --silent [--dest <folder>]
  Uninstall.exe --uninstall [--silent]
"""
import ctypes
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

APP_NAME = "Relay Live"
APP_VERSION = "1.2.0"
REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\RelayLive"
WIN = sys.platform == "win32"


def bundle_path(name):
    base = getattr(sys, "_MEIPASS", None) or str(Path(__file__).resolve().parent)
    return Path(base) / name


def default_dest():
    if WIN:
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Programs" / "RelayLive"
    return Path.home() / "RelayLive"


def desktop_link():
    return Path.home() / "Desktop" / "Relay Live.lnk"


def start_dir():
    return (Path(os.environ.get("APPDATA", str(Path.home()))) / "Microsoft" / "Windows"
            / "Start Menu" / "Programs" / "Relay Live")


def frozen_exe_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


# ------------------------------------------------------------------ powershell
def _run_shortcut_script(dest):
    env = dict(os.environ)
    env.update({
        "RLH_EXE": str(dest / "RelayLive.exe"),
        "RLH_DIR": str(dest),
        "RLH_ICON": str(dest / "relay_icon.ico"),
        "RLH_UNINST": str(dest / "Uninstall.exe"),
        "RLH_LNK_DESKTOP": str(desktop_link()),
        "RLH_LNK_START": str(start_dir() / "Relay Live.lnk"),
        "RLH_LNK_UNINST": str(start_dir() / "Uninstall Relay Live.lnk"),
    })
    ps = r"""
$ws = New-Object -ComObject WScript.Shell
function Mk($lnk, $tgt, $args) {
    $dir = Split-Path $lnk
    if (!(Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    $s = $ws.CreateShortcut($lnk)
    $s.TargetPath = $tgt
    if ($args) { $s.Arguments = $args }
    $s.WorkingDirectory = $env:RLH_DIR
    if (Test-Path $env:RLH_ICON) { $s.IconLocation = "$env:RLH_ICON,0" }
    $s.Description = "Relay Live"
    $s.Save()
}
Mk $env:RLH_LNK_DESKTOP $env:RLH_EXE ""
Mk $env:RLH_LNK_START $env:RLH_EXE ""
Mk $env:RLH_LNK_UNINST $env:RLH_UNINST "--uninstall"
"""
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                    "-Command", ps], env=env, capture_output=True, timeout=60,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if WIN else 0)


def _register_uninstall(dest):
    if not WIN:
        return
    import winreg
    key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_KEY)
    try:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
        winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, "PeyxDev Lab")
        winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(dest))
        winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, str(dest / "RelayLive.exe"))
        winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ,
                          f'"{dest / "Uninstall.exe"}" --uninstall')
        winreg.SetValueEx(key, "EstimatedSize", 0, winreg.REG_DWORD,
                          int(sum(f.stat().st_size for f in dest.rglob("*") if f.is_file()) // 1024))
    finally:
        winreg.CloseKey(key)


def _remove_registration():
    for link in (desktop_link(), start_dir() / "Relay Live.lnk",
                 start_dir() / "Uninstall Relay Live.lnk"):
        try:
            link.unlink()
        except OSError:
            pass
    try:
        shutil.rmtree(start_dir(), ignore_errors=True)
    except OSError:
        pass
    if WIN:
        try:
            import winreg
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, REG_KEY)
        except OSError:
            pass


# ------------------------------------------------------------------ install
def do_install(dest, shortcuts=True):
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    payload = bundle_path("payload.zip")
    if not payload.is_file():
        raise FileNotFoundError(f"payload.zip tidak ditemukan di bundle: {payload}")
    with zipfile.ZipFile(payload) as z:
        z.extractall(dest)
    # Salinan setup sendiri menjadi Uninstall.exe di folder tujuan.
    if getattr(sys, "frozen", False):
        try:
            shutil.copy2(sys.executable, dest / "Uninstall.exe")
        except shutil.SameFileError:
            pass
    _register_uninstall(dest)
    if shortcuts:
        _run_shortcut_script(dest)
    return dest


def do_uninstall(dest):
    dest = Path(dest)
    _remove_registration()
    # Uninstall.exe mungkin sedang berjalan dari folder tujuan: hapus isi dulu,
    # lalu jadwalkan penghapusan sisa (termasuk exe yang terkunci) setelah exit.
    shutil.rmtree(dest, ignore_errors=True)
    if dest.exists():
        exe = str(Path(sys.executable)) if getattr(sys, "frozen", False) else ""
        if WIN:
            # Proses ini mungkin masih mengunci Uninstall.exe: hapus setelah exit.
            ps = (
                f"Start-Sleep -Seconds 2; "
                f"Remove-Item -LiteralPath '{exe}' -Force -ErrorAction SilentlyContinue; "
                f"Remove-Item -LiteralPath '{dest}' -Recurse -Force -ErrorAction SilentlyContinue"
            )
            subprocess.Popen(["powershell", "-NoProfile", "-Command", ps],
                             creationflags=0x08000000)
        else:
            cmd = f'sleep 2; rm -f "{exe}"; rm -rf "{dest}"'
            subprocess.Popen(["sh", "-c", cmd])


def launch_app(dest):
    exe = Path(dest) / "RelayLive.exe"
    if exe.is_file():
        subprocess.Popen([str(exe)], cwd=str(dest))


# ------------------------------------------------------------------ wizard
def run_wizard():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    BG, SURFACE, SURFACE2 = "#0B0E14", "#151B26", "#1E2635"
    BORDER, TEXT, MUTED, GREEN = "#2A3348", "#F2F4F8", "#8A94A6", "#3ECF6E"

    root = tk.Tk()
    root.title("Setup Relay Live")
    root.geometry("560x420")
    root.minsize(520, 400)
    root.configure(bg=BG)
    try:
        icon = tk.PhotoImage(file=str(bundle_path("relay_icon.png")))
        root.iconphoto(True, icon)
    except Exception:
        pass

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TButton", background=SURFACE2, foreground=TEXT,
                    font=("Segoe UI", 10, "bold"), borderwidth=0, padding=(10, 7))
    style.configure("Accent.TButton", background="#E62117", foreground="white",
                    font=("Segoe UI", 11, "bold"), borderwidth=0, padding=(12, 9))
    style.map("Accent.TButton", background=[("active", "#C71E14")])

    body = tk.Frame(root, bg=BG)
    body.pack(fill="both", expand=True, padx=22, pady=18)
    card = tk.Frame(body, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1)
    card.pack(fill="both", expand=True)
    inner = tk.Frame(card, bg=SURFACE)
    inner.pack(padx=20, pady=18, fill="both", expand=True)

    tk.Label(inner, text="Relay Live — Panel PC", bg=SURFACE, fg=TEXT,
             font=("Segoe UI", 16, "bold")).pack(anchor="w")
    tk.Label(inner, text="Setup akan memasang panel dan script engine ke folder tujuan.\n"
                         "OBS Studio harus sudah terpasang (terpisah). Klik Yes pada UAC saat panel dibuka.",
             bg=SURFACE, fg=MUTED, font=("Segoe UI", 9), justify="left").pack(anchor="w", pady=(6, 14))

    tk.Label(inner, text="Folder tujuan", bg=SURFACE, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")
    row = tk.Frame(inner, bg=SURFACE)
    row.pack(fill="x", pady=(4, 12))
    dest_var = tk.StringVar(value=str(default_dest()))
    tk.Entry(row, textvariable=dest_var, bg=SURFACE2, fg=TEXT, insertbackground=TEXT,
             relief="flat", font=("Segoe UI", 10), highlightbackground=BORDER,
             highlightthickness=1).pack(side="left", fill="x", expand=True)

    def browse():
        picked = filedialog.askdirectory(initialdir=str(default_dest().parent))
        if picked:
            dest_var.set(str(Path(picked) / "RelayLive"))

    ttk.Button(row, text="Jelajahi…", command=browse).pack(side="left", padx=(8, 0))

    shortcut_var = tk.BooleanVar(value=True)
    launch_var = tk.BooleanVar(value=True)
    tk.Checkbutton(inner, text="Buat pintasan di Desktop & Start Menu", variable=shortcut_var,
                   bg=SURFACE, fg=TEXT, activebackground=SURFACE, activeforeground=TEXT,
                   selectcolor=SURFACE2, font=("Segoe UI", 10)).pack(anchor="w")
    tk.Checkbutton(inner, text="Jalankan Relay Live setelah instalasi", variable=launch_var,
                   bg=SURFACE, fg=TEXT, activebackground=SURFACE, activeforeground=TEXT,
                   selectcolor=SURFACE2, font=("Segoe UI", 10)).pack(anchor="w", pady=(2, 0))

    status = tk.Label(inner, text="", bg=SURFACE, fg=GREEN, font=("Segoe UI", 9))
    status.pack(anchor="w", pady=(12, 0))

    btns = tk.Frame(inner, bg=SURFACE)
    btns.pack(fill="x", pady=(14, 0), side="bottom")
    btn_install = ttk.Button(btns, text="Pasang", style="Accent.TButton")
    btn_install.pack(side="right")
    ttk.Button(btns, text="Batal", command=root.destroy).pack(side="right", padx=(0, 8))

    def install():
        btn_install.configure(state="disabled")
        status.configure(text="Memasang…", fg=MUTED)
        root.update_idletasks()
        try:
            dest = do_install(dest_var.get().strip(), shortcuts=shortcut_var.get())
        except Exception as e:  # noqa: BLE001
            btn_install.configure(state="normal")
            status.configure(text="", fg=MUTED)
            messagebox.showerror("Instalasi gagal", str(e), parent=root)
            return
        status.configure(text=f"Terpasang di {dest}", fg=GREEN)
        messagebox.showinfo("Selesai", f"{APP_NAME} terpasang.\n"
                                       "Buka pintasan Relay Live di desktop untuk mulai.",
                            parent=root)
        if launch_var.get():
            launch_app(dest)
        root.destroy()

    btn_install.configure(command=install)
    root.mainloop()


# ------------------------------------------------------------------ entry
def main():
    args = sys.argv[1:]
    silent = "--silent" in args
    if "--uninstall" in args:
        dest = frozen_exe_dir()
        if silent:
            do_uninstall(dest)
            print("uninstalled")
            return
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        if messagebox.askyesno("Uninstall Relay Live",
                               "Hapus Relay Live dari PC ini?"):
            do_uninstall(dest)
            messagebox.showinfo("Uninstall", "Relay Live dihapus.")
        root.destroy()
        return
    if silent:
        dest = default_dest()
        if "--dest" in args:
            dest = Path(args[args.index("--dest") + 1])
        do_install(dest, shortcuts="--no-shortcuts" not in args)
        print(f"installed to {dest}")
        return
    run_wizard()


if __name__ == "__main__":
    main()
