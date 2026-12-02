"""Menjalankan Google Chrome asli dengan profil terpisah, lalu mengendalikannya lewat CDP.

Chrome dijalankan sebagai proses biasa (bukan browser bawaan Playwright) supaya login Google
tetap normal. Playwright hanya "menempel" ke Chrome lewat port remote debugging.
"""
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

# Proses Chrome yang dibuka untuk login manual, per id profil
LOGIN_PROCS = {}
LOGIN_PORTS = {}
_LOGIN_STATE = threading.Condition()
_SESSION_PORTS = set()   # port CDP yang sedang dipakai ChromeSession (dijaga _LOGIN_STATE)
_LOGIN_OPENING = set()
_LOGIN_CLOSING = set()
_ANY_LOGIN = object()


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


# Cache Chrome per akun yang aman dihapus. Login/cookie (Network/Cookies, Login Data, Local Storage, IndexedDB,
# Preferences) TIDAK ada di sini, jadi akun tetap login. Chrome membuat ulang folder ini sendiri saat dibutuhkan.
PROFILE_CACHE_DIRS = ("Default/Cache", "Default/Code Cache", "Default/GPUCache", "Default/DawnGraphiteCache",
                      "Default/DawnWebGPUCache", "Default/Shared Dictionary/cache", "Default/Service Worker/CacheStorage",
                      "Default/Service Worker/ScriptCache", "GrShaderCache", "GraphiteDawnCache", "ShaderCache",
                      "GPUPersistentCache")


def _tree_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def clear_profile_cache(profile_dir):
    """Hapus semua cache di profil Chrome (Chrome-nya harus sudah tertutup). Mengembalikan byte yang terhapus.
    Cookie dan data login tidak disentuh, jadi akun tetap login."""
    base = Path(profile_dir)
    freed = 0
    for rel in PROFILE_CACHE_DIRS:
        path = base / rel
        if not path.is_dir():
            continue
        before = _tree_size(path)
        shutil.rmtree(path, ignore_errors=True)  # file yang masih terkunci dilewati
        freed += before - (_tree_size(path) if path.exists() else 0)
    return freed


# Supaya ringan di PC/laptop: tanpa suara, video di halaman tidak diputar otomatis (banner & pratinjau Flow),
# dan fitur Chrome yang tidak dipakai (terjemahan, Cast, update komponen) dimatikan.
LIGHT_ARGS = [
    "--mute-audio",
    "--autoplay-policy=user-gesture-required",
    "--disable-features=Translate,MediaRouter,OptimizationHints",
    "--disable-component-update",
]
OFFSCREEN_POS = -32000
OFFSCREEN_SIZE = (1280, 900)


def _no_focus_kw():
    """Windows: buka jendela tanpa merebut fokus dari aplikasi yang sedang dipakai pengguna."""
    if not sys.platform.startswith("win"):
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 4  # SW_SHOWNOACTIVATE
    return {"startupinfo": si}


def _base_args(profile_dir):
    return [
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-session-crashed-bubble",
        "--lang=id",
        "--start-maximized",
    ]


def kill_profile_chromes(path_part):
    """Hentikan Chrome yang memakai profil di bawah `path_part` (mis. folder profiles, atau satu profil).

    Dipakai untuk Chrome akun yang TERTINGGAL setelah aplikasi ditutup/dipaksa berhenti. Chrome seperti itu
    memegang profilnya, sehingga Chrome baru untuk akun yang sama langsung menyerahkan diri ke sana dan
    berhenti: generate gagal tersambung dan jendela login tidak pernah terlihat.
    Chrome pribadi pengguna dan jendela aplikasi (profil app_window) tidak tersentuh.
    """
    part = str(path_part).rstrip("\\/")
    if not part:
        return 0
    if sys.platform.startswith("win"):
        esc = part.lower().replace("'", "''")
        ps = ("$n=0; Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
              f"Where-Object {{ $_.CommandLine -and $_.CommandLine.ToLower().Contains('{esc}') }} | "
              "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $n++ }; $n")
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps],
                               capture_output=True, text=True, timeout=30,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return int((r.stdout or "0").strip().splitlines()[-1] or 0)
        except Exception:
            return 0
    n = 0
    for d in Path("/proc").glob("[0-9]*"):  # Linux/macOS dev: hanya proses Chrome, bukan proses lain
        try:
            if "chrom" not in (d / "comm").read_text().lower():
                continue
            if f"user-data-dir={part}" in (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="ignore"):
                os.kill(int(d.name), 9)
                n += 1
        except Exception:
            pass
    return n


def _handed_off(proc, wait=2.0):
    """True kalau Chrome baru langsung berhenti (menyerahkan diri ke Chrome lama yang memakai profil sama)."""
    end = time.time() + wait
    while time.time() < end:
        if proc.poll() is not None:
            return True
        time.sleep(0.2)
    return False


def login_process(pid):
    """Ambil identitas proses login, termasuk proses yang sudah berhenti."""
    with _LOGIN_STATE:
        return LOGIN_PROCS.get(pid)


def login_running(pid):
    proc = login_process(pid)
    return bool(proc and proc.poll() is None)


def _free_port(start, reserved=()):
    import socket

    for port in range(start, start + 200):
        if port in reserved:
            continue
        try:
            with socket.socket() as s:
                s.bind(("127.0.0.1", port))
                return port
        except OSError:
            continue
    raise RuntimeError("Port pemantauan Chrome tidak tersedia. Tutup sesi Flow yang lain lalu coba lagi.")


def open_for_login(cfg, prof_id, profile_dir, url):
    """Buka Chrome biasa supaya user login Google + Flow sendiri.

    Reservasi proses dan port tetap terpisah untuk setiap profil.
    """
    with _LOGIN_STATE:
        _LOGIN_STATE.wait_for(lambda: prof_id not in _LOGIN_OPENING and prof_id not in _LOGIN_CLOSING)
        proc = LOGIN_PROCS.get(prof_id)
        if proc and proc.poll() is None:
            return proc
        LOGIN_PROCS.pop(prof_id, None)
        LOGIN_PORTS.pop(prof_id, None)
        port = None
        if cfg.get("auto_detect_login", True):
            reserved = {
                port for pid, port in LOGIN_PORTS.items()
                if pid in _LOGIN_OPENING or pid in _LOGIN_CLOSING or login_running(pid)
            } | _SESSION_PORTS   # port Chrome akun yang sedang dibuka worker (belum tentu sudah terpakai)
            port = _free_port(int(cfg.get("cdp_port", 9333)) + 40, reserved)
            LOGIN_PORTS[prof_id] = port
        _LOGIN_OPENING.add(prof_id)

    try:
        chrome = find_chrome(cfg)
        Path(profile_dir).mkdir(parents=True, exist_ok=True)
        args = [chrome, *_base_args(profile_dir), "--disable-background-mode", "--new-window"]
        if port is not None:
            args.append(f"--remote-debugging-port={port}")
        proc = subprocess.Popen([*args, url])
        if _handed_off(proc):
            # Profil dapat masih dipegang Chrome sisa sesi sebelumnya. Coba buka ulang sekali.
            kill_profile_chromes(profile_dir)
            time.sleep(1)
            proc = subprocess.Popen([*args, url])
            if _handed_off(proc):
                raise RuntimeError("Jendela login Chrome tertutup saat dibuka. Coba klik Login kembali.")
        with _LOGIN_STATE:
            LOGIN_PROCS[prof_id] = proc
        return proc
    finally:
        with _LOGIN_STATE:
            if prof_id not in LOGIN_PROCS:
                LOGIN_PORTS.pop(prof_id, None)
            _LOGIN_OPENING.discard(prof_id)
            _LOGIN_STATE.notify_all()


def _login_endpoint(prof_id, expected):
    with _LOGIN_STATE:
        proc = LOGIN_PROCS.get(prof_id)
        if not proc or proc.poll() is not None or prof_id in _LOGIN_CLOSING:
            return None, None
        if expected is not _ANY_LOGIN and proc is not expected:
            return None, None
        return proc, LOGIN_PORTS.get(prof_id)


def login_page_urls(prof_id, *, expected=_ANY_LOGIN):
    """Daftar URL tab di jendela login (dibaca lewat HTTP, tanpa menyentuh halamannya)."""
    import json
    import urllib.request

    proc, port = _login_endpoint(prof_id, expected)
    if not port:
        return []
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as r:
            urls = [t.get("url", "") for t in json.loads(r.read()) if t.get("type") == "page"]
        return urls if _login_endpoint(prof_id, proc)[1] == port else []
    except Exception:
        return []


def attach_login(prof_id, *, expected=_ANY_LOGIN):
    """Sambungkan Playwright ke jendela login. Mengembalikan (pw, browser) atau (None, None)."""
    from playwright.sync_api import sync_playwright

    proc, port = _login_endpoint(prof_id, expected)
    if not port:
        return None, None
    pw = sync_playwright().start()
    try:
        browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=4000)
        if _login_endpoint(prof_id, proc)[1] == port:
            return pw, browser
    except Exception:
        pass
    pw.stop()
    return None, None


def _begin_login_close(prof_id, expected):
    with _LOGIN_STATE:
        proc = LOGIN_PROCS.get(prof_id)
        if prof_id in _LOGIN_OPENING or prof_id in _LOGIN_CLOSING or proc is None:
            return None
        if expected is not _ANY_LOGIN and proc is not expected:
            return None
        _LOGIN_CLOSING.add(prof_id)
        return proc


def _finish_login_close(prof_id, proc):
    with _LOGIN_STATE:
        if LOGIN_PROCS.get(prof_id) is proc and proc.poll() is not None:
            LOGIN_PROCS.pop(prof_id, None)
            LOGIN_PORTS.pop(prof_id, None)
        _LOGIN_CLOSING.discard(prof_id)
        _LOGIN_STATE.notify_all()


def close_login_via_cdp(prof_id, browser, *, expected=_ANY_LOGIN):
    """Tutup sesi yang sama dengan sesi CDP yang sudah diperiksa."""
    proc = _begin_login_close(prof_id, expected)
    if proc is None:
        return False
    try:
        if proc.poll() is not None:
            return True
        try:
            browser.new_browser_cdp_session().send("Browser.close")
        except Exception:
            return _close_login_process(proc)
        try:
            proc.wait(15)
        except subprocess.TimeoutExpired:
            return _close_login_process(proc)
        return True
    finally:
        _finish_login_close(prof_id, proc)


def _close_login_process(proc):
    if proc.poll() is not None:
        return True
    win = sys.platform.startswith("win")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        if win:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T"], capture_output=True,
                           timeout=10, creationflags=flags)
        else:
            proc.terminate()
        proc.wait(15)
    except (OSError, subprocess.TimeoutExpired):
        if proc.poll() is not None:
            return True
        try:
            if win:
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                               timeout=10, creationflags=flags)
            else:
                proc.kill()
            proc.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            return proc.poll() is not None
    return True


def close_login(prof_id, *, expected=_ANY_LOGIN):
    """Tutup jendela login yang masih cocok dan pertahankan reservasi sampai proses berhenti."""
    proc = _begin_login_close(prof_id, expected)
    if proc is None:
        return False
    try:
        return _close_login_process(proc)
    finally:
        _finish_login_close(prof_id, proc)


class ChromeSession:
    def __init__(self, cfg, profile_dir, log, port=None):
        self.log = log
        self.profile_dir = profile_dir
        self.proc = self.pw = self.browser = None
        # setelah Chrome ditutup, cache profil dibersihkan (login tetap) — bisa dimatikan: clear_cache_after=false
        self.clear_cache = bool(cfg.get("clear_cache_after", True))
        chrome = find_chrome(cfg)
        # Port bebas mulai dari cdp_port + slot. Port yang masih dipegang Chrome lain (mis. Chrome akun lain yang
        # dibiarkan terbuka setelah error) DILEWATI: kalau tidak, Chrome baru gagal memakai port itu dan aplikasi
        # tersambung ke Chrome lama = akun yang salah.
        with _LOGIN_STATE:
            port = _free_port(int(port or cfg.get("cdp_port", 9333)), set(LOGIN_PORTS.values()) | _SESSION_PORTS)
            _SESSION_PORTS.add(port)
        self.port = port
        try:
            self._start(cfg, chrome, port, log)
        except BaseException:
            self.close()   # jangan tinggalkan proses Chrome / driver Playwright yang setengah jalan
            raise

    def _start(self, cfg, chrome, port, log):
        from playwright.sync_api import sync_playwright  # impor di sini agar mode demo tidak butuh Playwright

        profile_dir = self.profile_dir
        Path(profile_dir).mkdir(parents=True, exist_ok=True)
        hidden = bool(cfg.get("headless", True))
        # "Chrome tersembunyi" punya 2 cara: jendela Chrome BIASA di luar layar (bawaan, hide_window=true) atau
        # headless. Jendela biasa = browser normal apa adanya; headless bisa dinyalakan lagi untuk dibandingkan.
        self.offscreen = hidden and bool(cfg.get("hide_window", True))
        self.headless = hidden and not self.offscreen
        base = _base_args(profile_dir)
        if self.offscreen:
            base = [a for a in base if a != "--start-maximized"]
        args = [chrome, *base, f"--remote-debugging-port={port}", *LIGHT_ARGS]
        if self.headless:
            # Chrome tersembunyi: tidak ada jendela yang muncul di layar
            args += ["--headless=new", "--window-size=1600,1000", "--hide-scrollbars"]
        elif self.offscreen:
            args += [f"--window-position={OFFSCREEN_POS},{OFFSCREEN_POS}", f"--window-size={OFFSCREEN_SIZE[0]},{OFFSCREEN_SIZE[1]}",
                     # jendela di luar layar dianggap "tertutup" oleh Chrome → tanpa ini halaman diperlambat/dihentikan
                     "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
                     "--disable-background-timer-throttling"]
        args.append("about:blank")
        self._popen_kw = _no_focus_kw() if self.offscreen else {}
        self.proc = subprocess.Popen(args, **self._popen_kw)
        self.pw = sync_playwright().start()
        self.browser = None
        last_err = None
        retried = False
        deadline = time.monotonic() + 60   # batas waktu nyata (dulu 60 percobaan × s/d 30 dtk = bisa 30 menit)
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                if retried:
                    break
                # Chrome langsung berhenti = profil masih dipegang Chrome lama yang tertinggal → tutup & buka ulang
                retried = True
                log("Chrome akun ini masih tertinggal dari sesi sebelumnya → ditutup, lalu dibuka ulang.", "warn")
                kill_profile_chromes(profile_dir)
                time.sleep(1)
                self.proc = subprocess.Popen(args, **self._popen_kw)
                continue
            try:
                self.browser = self.pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", slow_mo=cfg.get("slow_mo_ms", 0),
                                                                 timeout=5000)
                break
            except Exception as e:  # Chrome belum siap
                last_err = e
                time.sleep(0.5)
        if not self.browser:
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
        if self.offscreen:
            self._move_offscreen()
        else:
            try:
                self.page.bring_to_front()
            except Exception:
                pass

    def _move_offscreen(self):
        """Pastikan jendela berada di luar layar (Chrome kadang menggeser jendela agar terlihat)."""
        try:
            cdp = self.context.new_cdp_session(self.page)
            win = cdp.send("Browser.getWindowForTarget")["windowId"]
            cdp.send("Browser.setWindowBounds", {"windowId": win, "bounds": {"windowState": "normal"}})
            cdp.send("Browser.setWindowBounds", {"windowId": win, "bounds": {
                "left": OFFSCREEN_POS, "top": OFFSCREEN_POS, "width": OFFSCREEN_SIZE[0], "height": OFFSCREEN_SIZE[1]}})
        except Exception as e:
            self.log(f"Jendela Chrome tidak bisa dipindah ke luar layar: {e}", "warn")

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
                    self.proc.wait(5)
                except Exception:
                    pass
            try:
                self.pw.stop()
            except Exception:
                pass
            self._release_port()
            self._clear_cache_after_close()

    def _release_port(self):
        with _LOGIN_STATE:
            _SESSION_PORTS.discard(getattr(self, "port", None))

    def _clear_cache_after_close(self):
        if not self.clear_cache or getattr(self, "proc", None) is None or self.proc.poll() is None:
            return  # Chrome masih berjalan (atau dibiarkan terbuka) → file cache terkunci, lewati
        try:
            freed = clear_profile_cache(self.profile_dir)
            if freed >= 1024 * 1024:
                self.log(f"Cache Chrome akun ini dibersihkan ({freed / 1024 / 1024:.0f} MB); login tetap tersimpan.")
        except Exception as e:
            self.log(f"Cache Chrome tidak bisa dibersihkan: {e}", "warn")

    def detach(self):
        """Lepas kendali tapi biarkan Chrome tetap terbuka (dipakai saat error untuk dicek manual)."""
        try:
            self.pw.stop()
        except Exception:
            pass
        self._release_port()   # port tetap dipegang Chrome itu → _free_port melewatinya sendiri
