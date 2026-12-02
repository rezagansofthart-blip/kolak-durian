"""Titik masuk: jalankan server lalu buka aplikasi di jendela sendiri (Chrome mode aplikasi).

Kalau aplikasi sudah berjalan, cukup buka jendelanya lagi.
Saat jendela aplikasi ditutup, server ikut berhenti (menunggu dulu kalau masih ada video yang diproses/antre).
"""
import json
import logging
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from app.paths import DATA_DIR, load_config

# Saat dijalankan tanpa jendela hitam (pythonw / .exe), tulis output ke data/app.log
if sys.stdout is None or sys.stderr is None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _logf = DATA_DIR / "app.log"
    try:  # jaga app.log tetap kecil: simpan satu cadangan saja
        if _logf.exists() and _logf.stat().st_size > 5 * 1024 * 1024:
            _logf.replace(DATA_DIR / "app.log.1")
    except OSError:
        pass
    _log = open(_logf, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _log


class _QuietDisconnect(logging.Filter):
    """Windows: koneksi yang ditutup Chrome/browser memicu ConnectionResetError (WinError 10054)
    di asyncio. Tidak berbahaya, hanya memenuhi log — dibuang."""

    def filter(self, record):
        exc = record.exc_info[1] if record.exc_info else None
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError)):
            return False
        msg = record.getMessage()
        return "WinError 10054" not in msg and "_call_connection_lost" not in msg


logging.getLogger("asyncio").addFilter(_QuietDisconnect())
CFG = load_config()
PORT = int(CFG.get("port", 8787))
URL = f"http://127.0.0.1:{PORT}/"
WINDOW = {"proc": None}


def port_open():
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def open_window():
    """Buka UI sebagai jendela aplikasi (tanpa tab & address bar). Mengembalikan proses Chrome-nya."""
    try:
        from app.chrome import find_chrome

        chrome = find_chrome(CFG)
        win_dir = DATA_DIR / "app_window"
        win_dir.mkdir(parents=True, exist_ok=True)
        return subprocess.Popen([
            chrome, f"--app={URL}", f"--user-data-dir={win_dir}", "--no-first-run",
            "--no-default-browser-check", "--window-size=1500,920",
            # Jangan perlambat jendela Kolak Durian saat tertutup jendela lain (mis. jendela login Chrome)
            "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows",
            # bingkai/judul jendela ikut gelap supaya menyatu dengan tema Kolak Durian
            "--force-dark-mode",
            # tanpa pop-up Google Translate (UI sudah berbahasa Indonesia)
            "--disable-features=Translate", "--lang=id",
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
    import urllib.error
    import urllib.request

    try:
        request = urllib.request.Request(URL + "api/quit", data=b"{}", method="POST",
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=3):
            pass
    except urllib.error.HTTPError as exc:
        if exc.code == 409:  # Versi lama masih memakai port untuk tugas Editor Video.
            return not port_open()
    except OSError:
        pass
    for _ in range(50):
        if not port_open():
            return True
        time.sleep(0.2)
    return not port_open()


_MUTEX = {}


def _hold_single_instance(timeout=20):
    """Windows: hanya SATU proses Kolak Durian yang boleh menjalankan worker. Tanpa ini, klik ikon dua kali dengan
    cepat menjalankan dua proses yang sama-sama lolos cek port (worker mulai saat app.main diimpor, sebelum port
    dipakai) → dua worker memproses data yang sama (job dikerjakan dua kali, jobs.json saling timpa).
    True = kunci didapat. False = proses lain sudah berjalan (jendelanya sudah dibuka)."""
    if not sys.platform.startswith("win"):
        return True
    import ctypes

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    handle = kernel32.CreateMutexW(None, False, "Local\\KolakDurian_App")
    if not handle:
        return True   # tidak bisa membuat kunci: jangan halangi aplikasi
    from app.version import APP_VERSION

    end = time.time() + timeout
    while True:
        if kernel32.WaitForSingleObject(handle, 500) in (0, 0x80):   # WAIT_OBJECT_0 / WAIT_ABANDONED
            _MUTEX["handle"] = handle   # dilepas otomatis saat proses selesai
            return True
        if port_open() and running_version() == APP_VERSION:
            if "--no-window" not in sys.argv:
                open_window()
            return False
        if time.time() > end:
            print("[Kolak Durian] Kolak Durian lain masih berjalan.")
            return False


def main():
    if "--wait-free" in sys.argv:  # dipanggil dari /api/restart: tunggu server lama berhenti dulu
        for _ in range(100):
            if not port_open():
                break
            time.sleep(0.2)
    if port_open():
        from app.version import APP_VERSION

        old_version = running_version()
        if old_version == APP_VERSION:  # versi yang sama sudah berjalan → cukup buka jendelanya
            if "--no-window" not in sys.argv:   # mulai ulang: jendela lama tetap dipakai, jangan buka jendela kedua
                open_window()
            return
        if old_version is None:
            if port_open():
                print(f"[Kolak Durian] Port {PORT} masih dipakai dan versi aplikasi tidak dapat diperiksa.")
                return
        elif not stop_old_server():
            print("[Kolak Durian] Versi sebelumnya masih berjalan. Tunggu tugasnya selesai sebelum mulai ulang.")
            if "--no-window" not in sys.argv:
                open_window()
            return
    if not _hold_single_instance():
        return
    # Chrome akun yang tertinggal dari sesi sebelumnya (aplikasi ditutup paksa / tombol power) memegang
    # profilnya → generate gagal & jendela login tak terlihat. Server baru mulai = semuanya pasti sisa.
    from app.chrome import kill_profile_chromes

    n = kill_profile_chromes(DATA_DIR / "profiles")
    if n:
        print(f"[Kolak Durian] {n} Chrome akun yang tertinggal ditutup.")
    import uvicorn
    from app.main import app, worker

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    srv_thread = threading.Thread(target=server.run, daemon=True)
    srv_thread.start()
    for _ in range(100):
        if port_open():
            break
        if not srv_thread.is_alive():   # port dipakai program lain / server gagal mulai
            print(f"[Kolak Durian] Server gagal berjalan di port {PORT}. Tutup program yang memakai port itu.")
            return
        time.sleep(0.1)
    if "--no-window" not in sys.argv:
        WINDOW["proc"] = open_window()
    if "--stay" in sys.argv:
        while True:
            time.sleep(3600)
    # Berhenti otomatis hanya kalau BENAR-BENAR tidak dipakai:
    # - jendela Kolak Durian yang dibuka dari sini sudah ditutup (atau tidak ada ping selama 10 menit),
    # - tidak ada jendela login akun yang masih terbuka,
    # - tidak ada video yang diproses / mengantre.
    from app import chrome as chrome_mod
    from app.main import LAST_SEEN, _merge_or_update_active, store

    win = WINDOW.get("proc")
    while True:
        time.sleep(3)
        window_open = bool(win and win.poll() is None)
        no_ping = time.time() - LAST_SEEN["t"] > (600 if win is None else 45)
        logins_open = any(chrome_mod.login_running(pid) for pid in list(chrome_mod.LOGIN_PROCS))
        pending = any(j["status"] == "queued" for j in store.jobs)
        if (not window_open and no_ping and not logins_open and not worker.busy() and not pending
                and not _merge_or_update_active()):
            break
    store.flush()
    server.should_exit = True
    chrome_mod.kill_profile_chromes(DATA_DIR / "profiles")  # jangan tinggalkan Chrome akun di latar belakang
    time.sleep(1)


if __name__ == "__main__":
    main()
