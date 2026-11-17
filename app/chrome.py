"""Menjalankan Google Chrome asli dengan profil terpisah, lalu mengendalikannya lewat CDP.

Chrome dijalankan sebagai proses biasa (bukan browser bawaan Playwright) supaya login Google
tetap normal. Playwright hanya "menempel" ke Chrome lewat port remote debugging.
"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

# Proses Chrome yang dibuka untuk login manual, per id profil
LOGIN_PROCS = {}
LOGIN_PORTS = {}


def find_chrome(cfg):
    if cfg.get("chrome_path") and Path(cfg["chrome_path"]).exists():
        return cfg["chrome_path"]
    candidates = []
    for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            candidates.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
    candidates += [
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        Path("/usr/bin/google-chrome"),
        Path("/usr/bin/google-chrome-stable"),
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    found = shutil.which("chrome") or shutil.which("google-chrome")
    if found:
        return found
    raise RuntimeError("Google Chrome tidak ditemukan. Isi 'chrome_path' di Pengaturan.")


def _base_args(profile_dir):
    return [
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-session-crashed-bubble",
        "--lang=id",
        "--start-maximized",
    ]


def login_running(pid):
    proc = LOGIN_PROCS.get(pid)
    return bool(proc and proc.poll() is None)


def _free_port(start):
    import socket

    for port in range(start, start + 200):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return start


def open_for_login(cfg, prof_id, profile_dir, url):
    """Buka Chrome biasa supaya user login Google + Flow sendiri.

    Chrome diberi port pemantauan (tanpa dikendalikan) supaya aplikasi bisa tahu kapan login selesai.
    """
    if login_running(prof_id):
        return
    chrome = find_chrome(cfg)
    Path(profile_dir).mkdir(parents=True, exist_ok=True)
    args = [chrome, *_base_args(profile_dir)]
    if cfg.get("auto_detect_login", True):
        port = _free_port(int(cfg.get("cdp_port", 9333)) + 40)
        LOGIN_PORTS[prof_id] = port
        args.append(f"--remote-debugging-port={port}")
    LOGIN_PROCS[prof_id] = subprocess.Popen([*args, url])


def login_page_urls(prof_id):
    """Daftar URL tab di jendela login (dibaca lewat HTTP, tanpa menyentuh halamannya)."""
    import json
    import urllib.request

    port = LOGIN_PORTS.get(prof_id)
    if not port:
        return []
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as r:
            return [t.get("url", "") for t in json.loads(r.read()) if t.get("type") == "page"]
    except Exception:
        return []


def attach_login(prof_id):
    """Sambungkan Playwright ke jendela login. Mengembalikan (pw, browser) atau (None, None)."""
    from playwright.sync_api import sync_playwright

    port = LOGIN_PORTS.get(prof_id)
    if not port:
        return None, None
    pw = sync_playwright().start()
    try:
        return pw, pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
    except Exception:
        pw.stop()
        return None, None


def close_login_via_cdp(prof_id, browser):
    """Tutup jendela login dengan rapi lewat CDP (seperti menekan X)."""
    try:
        browser.new_browser_cdp_session().send("Browser.close")
    except Exception:
        pass
    proc = LOGIN_PROCS.get(prof_id)
    if proc:
        try:
            proc.wait(15)
        except Exception:
            close_login(prof_id)
    LOGIN_PROCS.pop(prof_id, None)
    LOGIN_PORTS.pop(prof_id, None)


def close_login(prof_id):
    """Tutup jendela login dengan rapi (seperti menekan X) supaya sesi login tersimpan."""
    proc = LOGIN_PROCS.pop(prof_id, None)
    LOGIN_PORTS.pop(prof_id, None)
    if not proc or proc.poll() is not None:
        return
    win = sys.platform.startswith("win")
    if win:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T"], capture_output=True)
    else:
        proc.terminate()
    try:
        proc.wait(15)
    except Exception:
        if win:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        else:
            proc.kill()


class ChromeSession:
    def __init__(self, cfg, profile_dir, log, port=None):
        from playwright.sync_api import sync_playwright  # impor di sini agar mode demo tidak butuh Playwright

        self.log = log
        chrome = find_chrome(cfg)
        port = int(port or cfg.get("cdp_port", 9333))
        Path(profile_dir).mkdir(parents=True, exist_ok=True)
        self.headless = bool(cfg.get("headless", True))
        args = [chrome, *_base_args(profile_dir), f"--remote-debugging-port={port}"]
        if self.headless:
            # Chrome tersembunyi: tidak ada jendela yang muncul di layar
            args += ["--headless=new", "--window-size=1600,1000", "--hide-scrollbars", "--mute-audio"]
        args.append("about:blank")
        self.proc = subprocess.Popen(args)
        self.pw = sync_playwright().start()
        self.browser = None
        last_err = None
        for _ in range(60):
            if self.proc.poll() is not None:
                break
            try:
                self.browser = self.pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", slow_mo=cfg.get("slow_mo_ms", 0))
                break
            except Exception as e:  # Chrome belum siap
                last_err = e
                time.sleep(0.5)
        if not self.browser:
            self.close()
            raise RuntimeError(
                "Gagal tersambung ke Chrome. Pastikan jendela Chrome untuk profil ini (misalnya jendela login) "
                f"sudah ditutup, lalu coba lagi. ({last_err})"
            )
        ctx = self.browser.contexts[0] if self.browser.contexts else self.browser.new_context()
        self.context = ctx
        self.page = ctx.pages[0] if ctx.pages else ctx.new_page()
        self.page.set_default_timeout(20000)
        if self.headless:
            # Chrome headless menulis "HeadlessChrome" di user-agent; ganti dengan user-agent Chrome biasa
            try:
                major = self.browser.version.split(".")[0]
                ua = (f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                      f"Chrome/{major}.0.0.0 Safari/537.36")
                self._ua = ua
                self._apply_ua(self.page)
                ctx.on("page", self._apply_ua)
            except Exception as e:
                log(f"Gagal mengatur user-agent headless: {e}", "warn")
        try:
            self.page.bring_to_front()
        except Exception:
            pass

    def _apply_ua(self, page):
        try:
            cdp = self.context.new_cdp_session(page)
            cdp.send("Emulation.setUserAgentOverride", {"userAgent": self._ua, "acceptLanguage": "id-ID,id;q=0.9,en;q=0.8",
                                                      "platform": "Win32"})
            page.set_viewport_size({"width": 1600, "height": 1000})
        except Exception:
            pass

    def close(self):
        try:
            if self.browser:
                try:
                    cdp = self.browser.new_browser_cdp_session()
                    cdp.send("Browser.close")
                except Exception:
                    pass
                try:
                    self.browser.close()
                except Exception:
                    pass
        finally:
            try:
                self.proc.wait(8)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            try:
                self.pw.stop()
            except Exception:
                pass

    def detach(self):
        """Lepas kendali tapi biarkan Chrome tetap terbuka (dipakai saat error untuk dicek manual)."""
        try:
            self.pw.stop()
        except Exception:
            pass
