"""Titik masuk: jalankan server lalu buka aplikasi di jendela sendiri (Chrome mode aplikasi).

Kalau aplikasi sudah berjalan, cukup buka jendelanya lagi.
Saat jendela aplikasi ditutup, server ikut berhenti (menunggu dulu kalau masih ada video yang diproses/antre).
"""
import json
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent

# Saat dijalankan lewat pythonw (tanpa jendela hitam), tulis output ke data/app.log
if sys.stdout is None or sys.stderr is None:
    (BASE / "data").mkdir(exist_ok=True)
    _log = open(BASE / "data" / "app.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _log
CFG = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
PORT = int(CFG.get("port", 8787))
URL = f"http://127.0.0.1:{PORT}/"


def port_open():
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def open_window():
    """Buka UI sebagai jendela aplikasi (tanpa tab & address bar). Mengembalikan proses Chrome-nya."""
    try:
        from app.chrome import find_chrome

        chrome = find_chrome(CFG)
        win_dir = BASE / "data" / "app_window"
        win_dir.mkdir(parents=True, exist_ok=True)
        return subprocess.Popen([
            chrome, f"--app={URL}", f"--user-data-dir={win_dir}", "--no-first-run",
            "--no-default-browser-check", "--window-size=1500,920",
        ])
    except Exception:
        webbrowser.open(URL)
        return None


def running_version():
    import urllib.request

    try:
        with urllib.request.urlopen(URL + "api/version", timeout=2) as r:
            return json.loads(r.read()).get("version")
    except Exception:
        return None


def stop_old_server():
    import urllib.request

    try:
        urllib.request.urlopen(urllib.request.Request(URL + "api/quit", data=b"{}", method="POST",
                                                      headers={"Content-Type": "application/json"}), timeout=3)
    except Exception:
        pass
    for _ in range(50):
        if not port_open():
            return
        time.sleep(0.2)


def main():
    if "--wait-free" in sys.argv:  # dipanggil dari /api/restart: tunggu server lama berhenti dulu
        for _ in range(100):
            if not port_open():
                break
            time.sleep(0.2)
    if port_open():
        from app.version import APP_VERSION

        if running_version() == APP_VERSION:  # versi yang sama sudah berjalan → cukup buka jendelanya
            open_window()
            return
        stop_old_server()  # versi lama masih berjalan di latar belakang → hentikan, lalu jalankan versi baru
    import uvicorn
    from app.main import app, worker

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if port_open():
            break
        time.sleep(0.1)
    if "--no-window" not in sys.argv:
        open_window()
    if "--stay" in sys.argv:
        while True:
            time.sleep(3600)
    # Berhenti otomatis kalau tidak ada jendela aplikasi yang terbuka (tidak ada ping ~20 detik)
    # dan tidak ada video yang sedang diproses / mengantre.
    from app.main import LAST_SEEN, store

    while True:
        time.sleep(3)
        idle = time.time() - LAST_SEEN["t"] > 20
        pending = any(j["status"] == "queued" for j in store.jobs)
        if idle and not worker.busy() and not pending:
            break
    server.should_exit = True
    time.sleep(1)


if __name__ == "__main__":
    main()
