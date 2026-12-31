#!/usr/bin/env python3
"""
Kontrol obs_engine.py dari aplikasi mobile "Relay Live" (dan browser).

Jalankan di PC:  python engine_control.py          (port 8770)
Lalu dari HP (tab Relay di aplikasi, kartu "Engine PC"):
  - Jalankan Engine  -> POST http://<IP-PC>:8770/start
  - Berhenti         -> POST http://<IP-PC>:8770/stop
  - Status           -> GET  http://<IP-PC>:8770/status

Engine berjalan sebagai subprocess `obs_engine.py --hp auto --bitrate ...`
dengan output ke engine.log di folder ini. Server ini hanya untuk LAN rumah.
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE = HERE / "obs_engine.py"
LOG_FILE = HERE / "engine.log"
PORT = int(os.environ.get("ENGINE_CONTROL_PORT", "8770"))

lock = threading.Lock()
proc = None
proc_started_at = 0.0
proc_args = []


def engine_running():
    return proc is not None and proc.poll() is None


def log_tail(lines=40):
    try:
        text = LOG_FILE.read_text(encoding="utf-8", errors="replace")
        return text.splitlines()[-lines:]
    except OSError:
        return []


def start_engine(params):
    global proc, proc_started_at, proc_args
    with lock:
        if engine_running():
            return {"ok": True, "already_running": True, "pid": proc.pid}
        # mode=direct: PC push langsung ke platform (profil OBS), HP tidak
        # menerima stream apa pun. mode=relay: PC -> HP -> platform.
        # test=<file.flv>: rekam 15 detik saja, tidak live (untuk verifikasi).
        mode = str(params.get("mode") or "relay")
        hp = str(params.get("hp") or "auto")
        bitrate = str(params.get("bitrate") or "4000")
        key = str(params.get("key") or "streampx")
        cmd = [sys.executable, "-u", str(ENGINE)]
        test = params.get("test")
        if test:
            cmd += ["--test", str(test)]
        elif mode == "direct":
            pass  # tanpa --hp: obs_engine memakai service/encoder profil OBS
        else:
            cmd += ["--hp", hp, "--bitrate", bitrate, "--key", key]
            # Ikuti setting OBS secara default. width/height hanya jika diberikan eksplisit.
            width = str(params.get("width", "0"))
            height = str(params.get("height", "0"))
            if width != "0" and height != "0":
                cmd += ["--width", width, "--height", height]
        scene = params.get("scene")
        if scene:
            cmd += ["--scene", str(scene)]
        profile = params.get("profile")
        if profile:
            cmd += ["--profile", str(profile)]
        collection = params.get("collection")
        if collection:
            cmd += ["--collection", str(collection)]
        log = open(LOG_FILE, "a", encoding="utf-8")
        log.write(f"\n===== engine_control start {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
        log.write("CMD: " + " ".join(cmd) + "\n")
        log.flush()
        proc = subprocess.Popen(
            cmd, cwd=str(HERE), stdout=log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        proc_started_at = time.time()
        proc_args = cmd
        return {"ok": True, "pid": proc.pid, "args": cmd}


def stop_engine():
    global proc
    with lock:
        pid = proc.pid if proc is not None else None
        if not engine_running():
            proc = None
            return {"ok": True, "already_stopped": True}
        if os.name == "nt":
            # Hentikan seluruh tree (obs_engine + anak CEF/browser) tanpa jendela.
            try:
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                               capture_output=True, text=True, errors="ignore",
                               timeout=10,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except (OSError, subprocess.TimeoutExpired):
                pass
        else:
            proc.terminate()
        try:
            proc.wait(timeout=6)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except OSError:
                pass
        proc = None
        return {"ok": True, "stopped_pid": pid}


def status():
    running = engine_running()
    return {
        "running": running,
        "pid": proc.pid if running else None,
        "started_at": int(proc_started_at) if running else None,
        "uptime_sec": int(time.time() - proc_started_at) if running else 0,
        "args": proc_args if running else [],
        "exit_code": (proc.returncode if proc is not None and not running else None),
        "log_tail": log_tail(),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _params(self):
        parsed = urllib.parse.urlparse(self.path)
        params = dict(urllib.parse.parse_qsl(parsed.query))
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = 0
        if n > 0:
            try:
                body = json.loads(self.rfile.read(n).decode("utf-8"))
                if isinstance(body, dict):
                    params.update({k: str(v) for k, v in body.items()})
            except Exception:
                pass
        return params

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/health", "/status", "/status.json"):
            self._json({"ok": True, **status()})
        else:
            self._json({"ok": False, "error": "not found"}, 404)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/start":
            self._json(start_engine(self._params()))
        elif path == "/stop":
            self._json(stop_engine())
        else:
            self._json({"ok": False, "error": "not found"}, 404)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


def main():
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    srv.daemon_threads = True
    print(f"Engine Control: http://0.0.0.0:{PORT}/status  (obs_engine.py = {ENGINE})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        stop_engine()
        print("Engine control berhenti.")


if __name__ == "__main__":
    main()
