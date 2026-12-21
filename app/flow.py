"""Otomasi Google Flow (flow.google.com) – dipetakan dari tampilan Flow bahasa Indonesia (Nov 2026).

Elemen penting (lihat config.json -> "flow_ui" untuk mengubahnya tanpa menyentuh kode):
- Akun      : button[aria-label="Detail akun"]  → dialog berisi "50 kredit Google Flow · Direset pada 25 Nov pukul 22.44"
- Project   : button.new-project-button ("Project baru")
- Prompt    : div[role=textbox][aria-label="Apa yang ingin Anda buat?"] (ProseMirror)
- Setelan   : button[aria-label="Pemicu setelan"] → toggle Gambar/Video, Frame/Bahan, 16:9/9:16, 360p/720p,
              model (button[aria-label="Pilih rangkaian model"]), slider input[aria-label=Durasi] (nilai = detik - 3), x1..x4,
              teks "Pembuatan akan menggunakan N kredit"
- Kirim     : button[aria-label="Mulai pembuatan"]; kalau kredit kurang berubah jadi "Peringatan poin tidak cukup"
- Frame     : button[aria-label=Awal] / [aria-label=Akhir];  Bahan: [aria-label="Tambahkan bahan ke kotak perintah"]
              → pemilih aset → tombol "Upload media"
- Hasil     : flow-video-tile (img.thumbnail) → tombol "Opsi lainnya" → "Download" → "720p Ukuran asli" / "1080p" / "4K"
"""
import json
import re
from collections import Counter
import time
from urllib.parse import urlparse
from datetime import datetime, timedelta
from pathlib import Path


class OutOfCredits(Exception):
    pass


class Cancelled(Exception):
    pass


class FlowError(Exception):
    pass


class FlowRejected(FlowError):
    """Flow menolak/gagal membuat video dan menampilkan alasannya di kartu.
    kind: 'unusual' (aktivitas tidak biasa), 'busy' (server Flow penuh, kredit dikembalikan),
    'policy' (prompt melanggar kebijakan), 'other'."""

    def __init__(self, kind, reason, text=""):
        self.kind, self.reason, self.text = kind, reason, (text or "").strip()
        super().__init__(reason)


_ICON_WORDS = r"(?:warning|error|error_outline|info|refresh|close|more_vert|report|block|replay|redo)"


def clean_fail_text(t):
    """Rapikan teks kartu gagal: buang kata ikon Material (mis. 'warning') dan spasi berlebih."""
    t = re.sub(r"\s+", " ", t or "").strip()
    t = re.sub(rf"^(?:{_ICON_WORDS}\b\s*)+", "", t, flags=re.I)
    t = re.sub(rf"\s(?:{_ICON_WORDS})$", "", t, flags=re.I)
    return t.strip()


def classify_fail(t):
    low = (t or "").lower()
    if "tidak biasa" in low or "unusual activity" in low:
        return "unusual"
    if any(k in low for k in ("banyak sekali permintaan", "high demand", "too many requests",
                              "experiencing a high", "banyak permintaan", "sedang sibuk")):
        return "busy"
    if any(k in low for k in ("melanggar", "violate", "kebijakan", "polic", "tokoh berpengaruh", "prominent")):
        return "policy"
    return "other"


def fail_message(kind, text):
    if kind == "unusual":
        return ("Flow mendeteksi aktivitas tidak biasa di akun ini, jadi permintaan ditolak. "
                "Video diulang otomatis; kalau tetap ditolak, pindah ke akun lain.")
    if kind == "busy":
        return "Server Flow sedang penuh (kredit dikembalikan oleh Flow). Coba lagi nanti."
    if kind == "policy":
        return ("Prompt ditolak Flow karena dianggap melanggar kebijakan (mis. tokoh terkenal/berpengaruh). "
                "Ubah prompt atau gambarnya lalu coba lagi.")
    return f"Flow gagal membuat video: {text[:200]}" if text else "Flow gagal membuat video."


class ImageLimit(FlowError):
    """Batas pembuatan gambar harian akun (Flow: maks. ±40 gambar/akun/hari, tanpa kredit)."""


class NotLoggedIn(FlowError):
    pass


def is_google_login_url(url):
    try:
        return urlparse(url).hostname == "accounts.google.com"
    except ValueError:
        return False


def is_flow_login_url(url, configured=""):
    """Cocokkan asal dan jalur Flow, tanpa membaca potongan dari query atau hostname lain."""
    try:
        page, base = urlparse(url), urlparse(configured)
        if page.scheme == "https" and page.port in (None, 443):
            if page.hostname == "flow.google.com":
                return True
            if page.hostname == "labs.google" and re.match(r"^/fx/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:tools/)?flow(?:/|$)",
                                                         page.path, re.I):
                return True
        prefix = base.path.rstrip("/")
        return bool(base.hostname and page.scheme in ("http", "https")
                    and (page.scheme, page.hostname, page.port) == (base.scheme, base.hostname, base.port)
                    and (not prefix or page.path == prefix or page.path.startswith(prefix + "/")))
    except ValueError:
        return False


def _visible_match(locator):
    return next((item for item in locator.all() if item.is_visible()), None)


MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "mei": 5, "may": 5, "jun": 6, "jul": 7, "agu": 8, "agt": 8, "aug": 8,
    "sep": 9, "okt": 10, "oct": 10, "nov": 11, "des": 12, "dec": 12,
}

DEFAULT_UI = {
    # "Detail akun" adalah DIV role=button (bukan <button>) — divalidasi di Chrome user, Nov 2026
    "account_button": ".header-user-button, [role='button'][aria-label='Detail akun'], [role='button'][aria-label='Account details']",
    "logged_in_marker": ".header-user-button, a[href*='SignOutOptions']",
    "logged_out_marker": "a[href*='ServiceLogin'], a[href*='accounts.google.com/signin']",
    "account_panel": ".flow-account-panel-overlay, [role='dialog'][aria-label='Setelan akun']",
    "account_panel_close": "[aria-label='Tutup panel akun'], [aria-label='Close account panel']",
    "credits_count": ".credits-count",
    "reset_label": ".refresh-daily-label",
    "account_email": ".flow-account-panel-overlay .user-email",
    "account_name": ".flow-account-panel-overlay .user-name",
    # Beranda Flow baru (Des 2026, dicek di Chrome pemilik): tombol "add Project baru" ada di grid project di bawah
    # tab "Project" (button.projects-grid-new-project-button). Tombol lama tetap dicoba.
    "new_project": "button.projects-grid-new-project-button, button.new-project-button",
    "home_projects_tab": "button.home-tab-pill:has-text('Project'), button.home-tab-pill:has-text('Projects')",
    "prompt": "div[role='textbox'][contenteditable='true']",
    "settings": "button.settings-trigger-button, button[aria-label='Pemicu setelan'], button[aria-label='Settings trigger']",
    # Mode "Agen" (asisten obrolan) menyembunyikan chip setelan → harus dimatikan dulu
    "agent_chip_on": ("button.switch[aria-pressed='true'][aria-label='Agen Flow'], "
                      "button.switch[aria-pressed='true'][aria-label='Flow Agent'], "
                      "button.agent-mode-chip[aria-pressed='true'], button.agent-mode-chip-checked"),
    # Tampilan Flow baru: agen bisa dipindah ke panel samping kanan ("Untitled session" / "Apa yang ingin Anda buat?").
    # Di sana tidak ada sakelar Agen maupun chip setelan → panel ditutup dulu (ikon right_panel_close), composer
    # kembali ke bawah dengan sakelar Agen menyala, lalu sakelar itu dimatikan seperti biasa. (Dicek di Flow asli.)
    "agent_side_panel_close": ("button:has-text('right_panel_close'), "
                               "button[aria-label='Tutup panel samping'], button[aria-label='Close side panel']"),
    "model_button": "button[aria-label='Pilih rangkaian model'], button[aria-label='Select model family']",
    "duration": "input[type='range'][aria-label='Durasi'], input[type='range'][aria-label='Duration'], input[type='range'][aria-label='Length']",
    "submit": ("button.generate-icon-button, button[aria-label='Mulai pembuatan'], "
               "button[aria-label='Start generation'], button[aria-label='Start creating']"),
    "insufficient": "button[aria-label='Peringatan poin tidak cukup'], button[aria-label*='not enough' i], button[aria-label*='insufficient' i]",
    "frame_start": "div.frame-trigger button.empty-chip:has-text('Awal'), div.frame-trigger button.empty-chip:has-text('Start'), button[aria-label='Awal'], button[aria-label='Start'], button[aria-label='First']",
    "frame_end": "div.frame-trigger button.empty-chip:has-text('Akhir'), div.frame-trigger button.empty-chip:has-text('End'), button[aria-label='Akhir'], button[aria-label='End'], button[aria-label='Last']",
    "add_ingredient": "button[aria-label='Tambahkan bahan ke kotak perintah'], button[aria-label='Add ingredients to the prompt box'], button[aria-label*='Add ingredient' i], button[aria-label*='Tambahkan bahan' i]",
    "add_to_prompt": ["Add to prompt", "Tambahkan ke perintah", "Tambahkan ke kotak perintah", "Add to prompt box"],
    # tombol unggah DI DALAM pemilih aset. Label "Upload" saja tidak dipakai: cocok juga dengan menu Upload di kiri.
    "upload_media": ["Upload media"],
    # Dialog sekali per akun saat upload pertama: "Hak untuk menggunakan gambar ini" → disetujui atas izin user
    "consent_buttons": ["Saya setuju", "I agree", "Agree"],
    # Pop-up perkenalan/pengumuman (mis. "Introducing Omni 1.2!" → tombol "Mulai") yang aman ditutup
    "dismiss_buttons": ["Mulai", "Mengerti", "Oke", "OK", "Tutup", "Lewati", "Nanti", "Nanti saja", "Selesai",
                        "Got it", "Get started", "Start", "Dismiss", "Close", "Skip", "Not now", "No thanks",
                        "Tidak, terima kasih"],
    # Banner cookie di bawah halaman Flow ("flow.google.com menggunakan cookie ..." → Setuju / Tidak, terima kasih).
    # Selalu dipilih yang MENOLAK (pilihan paling menjaga privasi; permintaan pemilik). "Setuju" tidak pernah diklik.
    "cookie_reject": ["Tidak, terima kasih", "No thanks", "Tolak semua", "Tolak", "Reject all", "Reject"],
    # Tur "Welcome to the new Flow homepage" (Des 2026, dicek di Chrome pemilik): div.walkthrough-dialog dengan
    # tombol .walkthrough-action-button "Next"/"Skip" + div.walkthrough-click-shield yang menahan SEMUA klik di
    # beranda (tab "Project" & "Project baru" tidak bisa diklik). Selalu "Skip"; cadangan: "Next" sampai habis.
    "walkthrough_skip": ["Skip", "Lewati", "Lewatkan"],
    "walkthrough_next": ["Next", "Berikutnya", "Selanjutnya", "Done", "Selesai", "Got it", "Mengerti", "Oke", "OK"],
    # Pop-up hadiah harian Flow ("Klaim 20 poin Flow" → "Klaim poin bonus"): diklaim otomatis atas permintaan
    # pemilik akun, karena poinnya gratis dan pop-up ini menutupi halaman. "Lain kali" tidak pernah diklik.
    "claim_buttons": ["Klaim poin bonus", "Klaim poin", "Klaim bonus", "Klaim", "Claim bonus points",
                      "Claim points", "Claim bonus", "Claim"],
    "model_fallbacks": ["Omni 1.1 Flash"],
    "tile": "flow-video-tile",
    # daftar project di halaman awal (divalidasi di Flow): kartu → link + judul "Nov 18 - 11:17"
    "project_card": "div.project-card",
    "project_link": "a.project-thumbnail-container[href*='/project/']",
    "project_title": ".project-title-text",
    "tile_container": "flow-grid-tile-container",
    "tile_menu": "button[aria-label='Opsi lainnya'], button[aria-label='More options']",
    "download_item": ["Download", "Unduh"],
    "download_720": ["720p"],
    "download_1080": ["1080p"],
    "download_4k": ["4K"],
    "download_360": ["360p"],
    "toggle_video": ["Video"],
    # ---- mode Gambar (dicek di Flow asli, 24 Nov 2026): panel setelan → radio "Gambar"/"Image",
    # rasio 16:9/4:3/1:1/3:4/9:16, x1–x4, model "🍌 Nano Banana 2.1" (juga Pro / 2 Lite), "menggunakan 0 kredit".
    # Hasil: flow-image-tile (saat proses berisi flow-pending-tile + div.loading-percentage), img.image.
    # Unduh: "Opsi lainnya" → "Download" → "1K Ukuran asli" / "2K" / "4K".
    "toggle_image": ["Gambar", "Image"],
    "image_tile": "flow-image-tile",
    "image_model": "Nano Banana 2.1",
    "image_download": ["1K", "Ukuran asli", "Original size"],
    # Teks batas harian gambar belum pernah terlihat langsung → dicocokkan longgar (ID + EN).
    "image_limit_texts": ["batas harian", "batas pembuatan", "mencapai batas", "kuota", "coba lagi besok",
                          "daily limit", "reached your limit", "limit reached", "quota", "try again tomorrow"],
    "toggle_frame": ["Frame", "Frames"],
    "toggle_ingredients": ["Bahan", "Ingredients", "Ingredient"],
    # Mode Gambar Flow baru (Des 2026, dicek di Chrome pemilik): rasio = menu tarik-turun
    # (button.aspect-ratio-menu-trigger aria-label "Rasio aspek: 9:16" → menuitemradio "16:9 Layar lebar" /
    # "9:16 Story"), bukan tombol radio lagi. Chip setelan lalu berisi "crop_16_9" / "crop_9_16".
    "image_ratio_menu": ("button.aspect-ratio-menu-trigger, button[aria-label^='Rasio aspek'], "
                         "button[aria-label^='Aspect ratio']"),
    "toggle_landscape": ["16:9", "Landscape"],
    "toggle_portrait": ["9:16", "Portrait"],
    "toggle_360": ["360p", "360P"],
    "toggle_720": ["720p", "720P"],
    "toggle_x1": ["x1"],
    "credits_regex": r"([0-9][0-9.,]*)\s*(?:Google\s+Flow\s+|AI\s+)?(?:kredit|credits?)",
    "cost_regex": r"(?:menggunakan|use[s]?)\s+([0-9][0-9.,]*)\s*(?:kredit|credits?)",
    # Teks reset di panel akun (divalidasi di Flow, Nov 2026):
    #   ID gratis : "Kredit diperbarui setiap hari pukul 14.04"
    #   ID bayar  : "Direset pada 25 Nov pukul 22.44"
    #   EN bayar  : "Resets Nov 25 at 10:44 PM"   (bulan dulu, jam 12 + AM/PM, tanpa "on")
    #   EN gratis : "Credits refresh daily at 2:04 PM" / "...every day at 14:04"
    "reset_daily_regex": r"(?:setiap hari|tiap hari|every day|each day|daily)\D{0,25}?" + r"(\d{1,2})[.:](\d{2})\s*([AaPp]\.?\s?[Mm]\.?)?",
    "reset_regex": r"(?:Direset|Diperbarui|Resets?|Renews?|Refresh(?:es)?)\b[^\d]{0,20}?"
                   r"(?:(\d{1,2})\s+([A-Za-z]{3,})\.?|([A-Za-z]{3,})\.?\s+(\d{1,2}))"
                   r"(?:,?\s*\d{4})?\s*(?:pukul|at|,)?\s*(\d{1,2})[.:](\d{2})\s*([AaPp]\.?\s?[Mm]\.?)?",
    "failed_texts": ["Gagal membuat", "gagal", "Failed", "couldn't generate", "Tidak dapat membuat", "melanggar"],
    "duration_offset": 3,
}

CHANGELOG_FRAME = "iframe[src^='https://www.gstatic.com/aitestkitchen/website/flow/changelogs/']"
FLOW_DIALOGS = "[role=dialog], [role=alertdialog], mat-dialog-container, .mat-mdc-dialog-container, .cdk-overlay-pane"
CHANGELOG_FINISH = re.compile(r"^(?:Mulai|Get started|Start)$", re.I)
CHANGELOG_NEXT = re.compile(r"^(?:Next|Berikutnya|Selanjutnya)$", re.I)


def _num(s):
    s = re.sub(r"[.,](?=\d{3}\b)", "", s).replace(",", ".")
    return int(float(s))


def parse_project_title(text, now=None):
    """Judul project bawaan Flow 'Nov 18 - 11:17' (waktu dibuat, jam lokal) → timestamp. Tahun ditebak."""
    m = re.search(r"([A-Za-z]{3})\w*\s+(\d{1,2})\s*-\s*(\d{1,2})[.:](\d{2})", text or "")
    if not m or not MONTHS.get(m.group(1)[:3].lower()):
        return None
    now = now or datetime.now()
    mon, day, hh, mm = MONTHS[m.group(1)[:3].lower()], int(m.group(2)), int(m.group(3)), int(m.group(4))
    try:
        dt = datetime(now.year, mon, day, hh, mm)
        if dt > now + timedelta(days=1):  # mis. project Desember dibaca di bulan Januari
            dt = dt.replace(year=now.year - 1)
    except ValueError:
        return None
    return dt.timestamp()


def _hour24(hh, ampm):
    """Jam 12 (AM/PM) → jam 24. Tanpa AM/PM dianggap sudah jam 24."""
    hh = int(hh)
    ap = (ampm or "").lower().replace(".", "").replace(" ", "")
    if ap == "pm" and hh < 12:
        hh += 12
    elif ap == "am" and hh == 12:
        hh = 0
    return hh


def parse_daily_reset(text):
    """Jam isi ulang harian akun gratis → 'HH.MM' (24 jam).
    'Kredit diperbarui setiap hari pukul 14.04' / 'Credits refresh daily at 2:04 PM' → '14.04'"""
    m = re.search(DEFAULT_UI["reset_daily_regex"], text or "", re.I)
    if not m:
        return None
    hh = _hour24(m.group(1), m.group(3))
    return f"{hh:02d}.{m.group(2)}" if 0 <= hh < 24 and 0 <= int(m.group(2)) < 60 else None


def parse_reset(text, now=None):
    """Waktu isi ulang kredit berikutnya → timestamp.
    - harian (akun gratis): jam itu hari ini, atau besok kalau sudah lewat
    - bertanggal (akun berbayar): 'Direset pada 25 Nov pukul 22.44' / 'Resets Nov 25 at 10:44 PM'"""
    now = now or datetime.now()
    daily = parse_daily_reset(text)
    if daily:
        hh, mm = map(int, daily.split("."))
        dt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if dt <= now:
            dt += timedelta(days=1)
        return dt.timestamp()
    m = re.search(DEFAULT_UI["reset_regex"], text or "", re.I)
    if not m:
        return None
    day_s, mon_s = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
    mon = MONTHS.get((mon_s or "")[:3].lower())
    if not mon:
        return None
    hh = _hour24(m.group(5), m.group(7))
    try:
        dt = datetime(now.year, mon, int(day_s), hh, int(m.group(6)))
    except ValueError:
        return None
    if dt < now - timedelta(days=2):
        try:
            dt = dt.replace(year=now.year + 1)
        except ValueError:   # 29 Februari di tahun berikutnya yang bukan kabisat
            dt = dt.replace(year=now.year + 1, day=28)
    if dt <= now:
        # Jam reset dari Flow sudah lewat (jam PC lebih cepat / Flow telat reset): jangan kembalikan waktu lampau,
        # karena akun langsung diaktifkan lagi lalu Chrome akun kosong dibuka berulang. Coba lagi 15 menit lagi.
        dt = now + timedelta(minutes=15)
    return dt.timestamp()


def _labels(value):
    """Label teks Flow boleh string atau daftar alternatif (ID/EN) → selalu daftar string."""
    items = [value] if isinstance(value, str) else list(value or [])
    return [str(x).strip() for x in items if str(x).strip()]


class FlowRunner:
    def __init__(self, page, cfg, log, is_cancelled):
        self.p = page
        self.cfg = cfg
        self.ui = {**DEFAULT_UI, **(cfg.get("flow_ui") or {})}
        self.log = log
        self.is_cancelled = is_cancelled
        self.project_url = None
        self.last_shot = None  # screenshot (PNG) saat Flow menolak, diambil SEBELUM project dihapus
        self.cost = None
        self.tiles_before = 0
        self.model_used = None
        self.duration_used = None
        self.account = {}  # email & nama Google yang terbaca dari panel akun

    # ------------------------------------------------------------ helpers
    CLOSED = "Target page, context or browser has been closed"

    def _closed(self, exc=None):
        """Halaman/Chrome sudah tertutup? (pesan error ini dikenali worker._browser_closed → diulang otomatis)"""
        is_closed = getattr(self.p, "is_closed", None)
        try:
            if is_closed is not None and is_closed():
                return True
        except Exception:
            return True
        t = str(exc or "")
        return any(k in t for k in ("has been closed", "Target closed", "Browser closed", "Connection closed"))

    def check(self):
        if self.is_cancelled():
            raise Cancelled()
        # Chrome tertutup/crash: berhenti SEKARANG dengan pesan yang dikenali worker. Dulu loop menunggu (open_flow,
        # open_project, cari tombol) menelan errornya lalu melempar NotLoggedIn → akun sehat ditandai belum login,
        # atau "Tidak menemukan … di Flow" → tidak diulang otomatis.
        if self._closed():
            raise FlowError(self.CLOSED)

    def _visible_css(self, css):
        return self.p.locator(css).and_(self.p.locator(":visible")).first

    def visible(self, css, timeout=0):
        loc = self._visible_css(css)
        try:
            if timeout:
                loc.wait_for(state="visible", timeout=timeout)
            return loc.is_visible()
        except Exception as e:
            if self._closed(e):
                raise FlowError(self.CLOSED) from None
            return False

    def click_css(self, css, timeout=15000, what=""):
        loc = self._visible_css(css)
        try:
            self.check()
            loc.wait_for(state="visible", timeout=timeout)
            loc.click(timeout=timeout)
            return True
        except (Cancelled, FlowError):
            raise
        except Exception as e:
            if self._closed(e):
                raise FlowError(self.CLOSED) from None
            if what:
                raise FlowError(f"Tidak menemukan {what} di Flow.")
            return False

    def click_text(self, texts, roles=("menuitem", "button"), timeout=8000, scope=None):
        """Klik item menu/tombol pertama yang teksnya mengandung salah satu kandidat."""
        texts = [texts] if isinstance(texts, str) else texts
        rx = re.compile("|".join(re.escape(t) for t in texts), re.I)
        root = scope or self.p
        end = time.time() + timeout / 1000
        while True:  # minimal sekali dicek (timeout=0 = cek sekali tanpa menunggu)
            self.check()
            for role in roles:
                loc = root.get_by_role(role).filter(has_text=rx)
                for i in range(min(loc.count(), 40)):
                    el = loc.nth(i)
                    try:
                        if el.is_visible() and el.is_enabled():
                            el.click()
                            return True
                    except Exception:
                        pass
            if time.time() >= end:
                return False
            time.sleep(0.3)

    def toggle(self, label):
        """Klik toggle di panel setelan berdasarkan teks label (Indonesia/Inggris).

        Label bisa berupa string atau daftar alternatif. Teks radio Flow sering membawa
        ikon/nilai tambahan ("crop_free Frames", "360p info"), jadi dicocokkan per kata.
        """
        needles = [" ".join(x.lower().split()) for x in _labels(label)]
        loc = self.p.locator("[role=radio]:visible")
        for i in range(loc.count()):
            el = loc.nth(i)
            try:
                txt = " ".join(el.inner_text().split())
            except Exception:
                continue
            low = txt.lower()
            matched = False
            for n in needles:
                if low == n or low.endswith(" " + n):
                    matched = True
                    break
                if re.search(r"(?:^|[\s\-_/])" + re.escape(n) + r"(?:$|[\s\-_/])", low):
                    matched = True
                    break
            if matched:
                if not el.is_enabled():
                    continue
                if el.get_attribute("aria-checked") != "true":
                    el.click()
                    time.sleep(0.4)
                return True
        self.log(f"Pilihan '{needles[0] if needles else label}' tidak ditemukan di setelan Flow.", "warn")
        return False

    def body_text(self):
        try:
            return self.p.inner_text("body", timeout=5000)
        except Exception:
            return ""

    def screenshot(self, path):
        try:
            self.p.screenshot(path=str(path))
            return True
        except Exception:
            return False

    # ------------------------------------------------------------ akun
    def looks_logged_out(self):
        """Halaman Google atau kontrol masuk yang sedang terlihat."""
        try:
            if is_google_login_url(self.p.url):
                return True
            forms = "input[type='email'], input[type='password'], input[name='identifier'], input[autocomplete='username']"
            if _visible_match(self.p.locator(f"{self.ui['logged_out_marker']}, {forms}")) is not None:
                return True
            name = re.compile(r"^(Login|Masuk|Sign in|Log in|Continue with Google|Lanjutkan dengan Google)\b", re.I)
            return any(_visible_match(self.p.get_by_role(role, name=name)) is not None for role in ("button", "link"))
        except Exception:
            return False

    def is_logged_in(self):
        try:
            return (_visible_match(self.p.locator(self.ui["logged_in_marker"])) is not None
                    and not self.looks_logged_out())
        except Exception:
            return False

    def open_flow(self):
        self._go_home(timeout=60000)
        start = time.time()
        end = start + 40
        while time.time() < end:
            self.check()
            if is_google_login_url(self.p.url):
                raise NotLoggedIn("Akun ini belum login. Buka menu Akun lalu klik 'Login'.")
            if self.is_logged_in():
                time.sleep(1.5)
                self.dismiss_popups()
                return
            if time.time() - start > 8 and self.looks_logged_out():
                raise NotLoggedIn("Akun ini belum login. Buka menu Akun lalu klik 'Login'.")
            time.sleep(0.5)
        raise NotLoggedIn("Akun ini belum login (tombol akun Flow tidak muncul). Klik 'Login' di menu Akun Flow.")

    def _open_account_panel(self):
        if _visible_match(self.p.locator(self.ui["account_panel"])) is not None:
            return True
        # Klik pada DIV 'Detail akun' lewat event langsung ke elemennya (bukan koordinat), supaya
        # tidak mengenai tautan avatar Google di dalamnya.
        self.p.evaluate("(css) => { const e = document.querySelector(css); if (e) e.click(); }",
                        self.ui["account_button"].split(",")[0].strip())
        try:
            self.p.locator(self.ui["account_panel"]).first.wait_for(state="visible", timeout=5000)
            return True
        except Exception:
            pass
        # cadangan: klik label tier (mis. "PLUS") yang aman diklik
        for css in ("flow-user-tier-chip", ".tier-chip", self.ui["account_button"]):
            loc = self.p.locator(css).first
            try:
                if loc.count() and loc.is_visible():
                    loc.click()
                    self.p.locator(self.ui["account_panel"]).first.wait_for(state="visible", timeout=5000)
                    return True
            except Exception:
                continue
        return False

    def _close_account_panel(self):
        try:
            btn = self.p.locator(self.ui["account_panel_close"]).first
            if btn.count() and btn.is_visible():
                btn.click()
            else:
                self.p.keyboard.press("Escape")
            time.sleep(0.5)
        except Exception:
            pass

    def read_account(self):
        """Buka panel 'Detail akun' → (sisa kredit, waktu reset). Nilai bisa None kalau tidak terbaca."""
        credits = reset = None
        opened = False
        try:
            if is_google_login_url(self.p.url):
                return None, None
            if not self._open_account_panel():
                self.log("Panel akun Flow tidak bisa dibuka.", "warn")
                return None, None
            opened = True
            panel = _visible_match(self.p.locator(self.ui["account_panel"]))
            if panel is None:
                return None, None
            end = time.time() + 6
            while time.time() < end and credits is None:
                cc = _visible_match(self.p.locator(self.ui["credits_count"]))
                txt = cc.inner_text(timeout=2000) if cc is not None else ""
                if not txt:
                    txt = panel.inner_text(timeout=2000)
                m = re.search(self.ui["credits_regex"], txt or "", re.I)
                if m:
                    credits = _num(m.group(1))
                else:
                    time.sleep(0.4)
            self._read_identity()
            rl = _visible_match(self.p.locator(self.ui["reset_label"]))
            rtxt = rl.inner_text(timeout=2000) if rl is not None else panel.inner_text(timeout=2000)
            reset = parse_reset(rtxt)
            daily = parse_daily_reset(rtxt)
            self.account["reset_daily"] = daily  # None untuk akun berbayar (tanggal reset tertentu)
            if credits is None:
                self.log("Angka kredit tidak ditemukan di panel akun.", "warn")
        except Exception as e:
            self.log(f"Gagal membaca kredit: {e}", "warn")
        finally:
            if opened and is_flow_login_url(self.p.url, self.cfg.get("flow_url") or ""):
                self._close_account_panel()
        return credits, reset

    def _read_identity(self):
        """Email & nama akun Google dari panel akun (span.user-email / span.user-name, divalidasi di Flow)."""
        for key, css in (("email", self.ui["account_email"]), ("google_name", self.ui["account_name"])):
            try:
                el = _visible_match(self.p.locator(css))
                val = el.inner_text(timeout=2000).strip() if el is not None else ""
                if key == "email" and "@" not in val:
                    val = ""
                if val:
                    self.account[key] = val
            except Exception:
                pass

    # ------------------------------------------------------------ project & setelan
    _DELETE_JS = """({pid, labels}) => {
        const cards = [...document.querySelectorAll('flow-project-card')];
        const card = cards.find(c => [...c.querySelectorAll('a[href]')].some(a => a.getAttribute('href').includes('/project/' + pid))
                                     || (c.closest('a[href]') && c.closest('a[href]').getAttribute('href').includes('/project/' + pid)));
        if (!card) return cards.length ? 'tidak-ada' : 'belum-muat';
        const b = [...card.querySelectorAll('button')].find(x => labels.includes((x.getAttribute('aria-label') || '').trim()));
        if (!b) return 'tanpa-tombol';
        b.click();
        return 'ok';
    }"""
    _CONFIRM_JS = """(labels) => {
        const dlg = [...document.querySelectorAll('flow-confirmation-dialog, mat-dialog-container, [role=dialog]')]
            .find(d => /menghapus project|delete (this )?project/i.test(d.innerText || ''));
        if (!dlg) return false;
        const b = [...dlg.querySelectorAll('button')].find(x => labels.includes((x.innerText || '').trim()));
        if (!b) return false;
        b.click();
        return true;
    }"""

    def delete_project(self, url):
        """Hapus project Flow (beranda → kartu project → 'Hapus project' → konfirmasi 'Hapus project'), supaya
        project di akun tidak menumpuk. True kalau terhapus / sudah tidak ada."""
        m = re.search(r"/project/([0-9a-zA-Z-]+)", url or "")
        if not m:
            return False
        pid = m.group(1)
        self._go_home()
        self._show_projects(20)
        end = time.time() + 25
        state = None
        while time.time() < end:
            self.check()
            self.dismiss_popups(rounds=1)
            state = self.p.evaluate(self._DELETE_JS, {"pid": pid, "labels": ["Hapus project", "Delete project"]})
            if state in ("ok", "tidak-ada", "tanpa-tombol"):
                break
            time.sleep(1)
        if state == "tidak-ada":
            return True  # sudah tidak ada di beranda
        if state != "ok":
            raise FlowError(f"Kartu project Flow tidak bisa dihapus ({state}).")
        self._confirm_delete(pid)
        if self._still_listed([pid]):
            raise FlowError("Project masih ada setelah beranda dimuat ulang (Flow tidak benar-benar menghapusnya).")
        return True

    DELETE_RPC = "QI2zvc"  # rpcids batchexecute 'hapus project' di Flow (dilihat langsung Nov 2026)

    def _confirm_delete(self, pid):
        """Tombol 'Hapus project' di kartu sudah diklik: konfirmasi dialognya, lalu tunggu JAWABAN SERVER Flow.
        Kartu langsung hilang dari layar sebelum server selesai menghapus, jadi hilangnya kartu saja tidak cukup:
        kalau Chrome ditutup / kartu berikutnya diklik terlalu cepat, project-nya tidak benar-benar terhapus."""
        rpc = self.ui.get("delete_rpc") or self.DELETE_RPC
        seen = []

        def on_resp(r):
            try:
                if "batchexecute" in r.url and r.request.method == "POST":
                    seen.append(r)
            except Exception:
                pass

        self.p.on("response", on_resp)
        try:
            end = time.time() + 8
            while not self.p.evaluate(self._CONFIRM_JS, ["Hapus project", "Delete project", "Hapus", "Delete"]):
                if time.time() > end:
                    raise FlowError("Dialog konfirmasi hapus project tidak muncul.")
                self.p.wait_for_timeout(500)
            end = time.time() + 20  # tunggu jawaban server
            hit = []
            while time.time() < end:
                self.check()
                hit = [r for r in seen if f"rpcids={rpc}" in r.url]
                if hit:
                    break
                self.p.wait_for_timeout(300)
            if not hit:
                if not seen:
                    raise FlowError("Flow tidak mengirim permintaan hapus ke server.")
                hit = seen[-1:]  # nama rpc di Flow mungkin berubah: pakai jawaban terakhir
            r = hit[-1]
            try:
                body = r.text()
            except Exception:
                body = ""
            if r.status != 200 or re.search(r'"wrb\.fr","[^"]*",null,null,null,\[\d+', body):
                code = re.search(r'"wrb\.fr","[^"]*",null,null,null,\[(\d+)', body)
                raise FlowError(f"Server Flow menolak hapus project (HTTP {r.status}"
                                f"{', kode ' + code.group(1) if code else ''}).")
            end = time.time() + 10  # kartunya hilang dari beranda
            while time.time() < end:
                if self.p.evaluate(self._DELETE_JS, {"pid": pid, "labels": []}) in ("tidak-ada", "belum-muat"):
                    return True
                self.p.wait_for_timeout(500)
            raise FlowError("Project Flow belum terhapus setelah dikonfirmasi.")
        finally:
            self.p.remove_listener("response", on_resp)

    def _still_listed(self, ids, wait=12):
        """Muat ulang beranda Flow, lalu kembalikan id project yang ternyata MASIH ada (= tidak terhapus di server)."""
        self._go_home()
        self._show_projects(wait)
        end = time.time() + wait
        cards = []
        while time.time() < end:
            self.check()
            cards = self.p.evaluate(self._LIST_JS, ["Hapus project", "Delete project"])
            if cards:
                self.p.wait_for_timeout(1500)  # biarkan kartu lain selesai dimuat
                cards = self.p.evaluate(self._LIST_JS, ["Hapus project", "Delete project"])
                break
            self.p.wait_for_timeout(1000)
        return [i for i in ids if i in set(cards)]

    _LIST_JS = """(labels) => [...document.querySelectorAll('flow-project-card')].map(c => {
        const a = c.querySelector('a[href*="/project/"]') || c.closest('a[href*="/project/"]');
        const m = a && a.getAttribute('href').match(/\\/project\\/([0-9a-zA-Z-]+)/);
        const ok = [...c.querySelectorAll('button')].some(x => labels.includes((x.getAttribute('aria-label') || '').trim()));
        return m && ok ? m[1] : null;
    }).filter(Boolean)"""
    _SCROLL_JS = """() => {
        const els = [document.scrollingElement || document.documentElement,
                     ...[...document.querySelectorAll('*')].filter(e => e.scrollHeight > e.clientHeight + 20
                         && /(auto|scroll)/.test(getComputedStyle(e).overflowY))];
        els.forEach(e => { e.scrollTop = e.scrollHeight; });
        window.scrollTo(0, document.body.scrollHeight);
        return document.querySelectorAll('flow-project-card').length;
    }"""

    def delete_all_projects(self, progress=None, max_count=1000, max_secs=3600):
        """Hapus SEMUA project di beranda Flow akun ini, satu per satu. Beranda memuat kartu bertahap saat
        digulir, jadi kalau kartu habis: gulir ke bawah → tunggu → muat ulang beranda, baru dianggap selesai.
        Mengembalikan (terhapus, gagal)."""
        labels = ["Hapus project", "Delete project"]
        deleted, failed, skip, fails = 0, 0, set(), {}
        pending, verified = [], [False]

        def verify():
            """Muat ulang beranda: project yang 'terhapus' tapi masih ada = tidak terhapus di server."""
            nonlocal deleted, failed
            if not pending:
                return
            still = self._still_listed(pending)
            if still:
                deleted -= len(still)
                failed += len(still)
                skip.update(still)
                if progress:
                    progress(deleted)
                if not verified[0] and len(still) == len(pending):
                    raise FlowError("Flow tidak benar-benar menghapus project: setelah beranda dimuat ulang, "
                                    "project-nya masih ada.")
                self.log(f"{len(still)} project masih ada setelah dimuat ulang, dilewati.", "warn")
            verified[0] = True
            pending.clear()

        self._go_home()
        self._show_projects(25)
        end = time.time() + max_secs
        empty_rounds = 0
        while time.time() < end and deleted < max_count:
            self.check()
            self.dismiss_popups(rounds=1)
            ids = [i for i in self.p.evaluate(self._LIST_JS, labels) if i not in skip]
            if not ids:
                if pending:
                    verify()  # sekalian memuat ulang beranda
                    continue
                empty_rounds += 1
                if empty_rounds > 4:
                    break  # gulir 2x + muat ulang 1x + tunggu: tetap kosong → selesai
                if empty_rounds == 3:
                    self._go_home()
                    self._show_projects(15)
                else:
                    self.p.evaluate(self._SCROLL_JS)
                time.sleep(3)
                continue
            empty_rounds = 0
            pid = ids[0]
            try:
                if self.p.evaluate(self._DELETE_JS, {"pid": pid, "labels": labels}) != "ok":
                    raise FlowError("tombol hapus tidak bisa diklik")
                self._confirm_delete(pid)
                deleted += 1
                pending.append(pid)
                if progress:
                    progress(deleted)
            except Cancelled:
                raise
            except Exception as e:
                fails[pid] = fails.get(pid, 0) + 1
                if fails[pid] >= 2:
                    skip.add(pid)
                    failed += 1
                    self.log(f"Project {pid[:8]}… dilewati, tidak bisa dihapus: {e}", "warn")
                if sum(fails.values()) >= 6 and deleted == 0:
                    raise FlowError(f"Project Flow tidak bisa dihapus (gagal berulang kali): {e}")
                self.p.keyboard.press("Escape")
                time.sleep(1)
            if pending and (not verified[0] or len(pending) >= 10):
                verify()  # di luar try: kalau Flow sama sekali tidak menghapus, langsung berhenti dengan pesan jelas
        verify()
        return deleted, failed

    def cleanup_project(self, url=None):
        """Hapus project Flow yang baru dipakai (kalau diaktifkan, bawaan aktif). Tidak pernah menggagalkan job."""
        url = url or self.project_url
        if not url or not self.cfg.get("delete_flow_project", True):
            return False
        try:
            ok = self.delete_project(url)
        except Cancelled:
            raise
        except Exception as e:
            self.log(f"Project Flow tidak bisa dihapus: {e}", "warn")
            return False
        if ok:
            self.log("Project Flow dihapus supaya project di akun tidak menumpuk.")
            if url == self.project_url:
                self.project_url = None
        return ok

    # Beranda Flow (Des 2026) punya tab "Alur cepat" dan "Project". Tab terakhir DIINGAT per profil Chrome di
    # localStorage 'flow-home-selected-tab' ({"tab":"quick-flows"|"projects",...}); profil baru mulai di "Alur
    # cepat" yang TIDAK berisi kartu project maupun tombol 'Project baru'. Dulu tab "Project" baru diklik setelah
    # menunggu 4 dtk dan hanya 1x (3 dtk): kalau beranda lambat dimuat, klik itu gagal → "Tombol 'Project baru'
    # tidak ditemukan", dan hapus/cari project tidak menemukan kartu apa pun. Sekarang nilainya ditulis SEBELUM
    # halaman Flow dimuat (init script), dan _show_projects() tetap mengklik tab-nya kalau masih salah.
    _HOME_PREFS_JS = """(() => { try {
        if (location.hostname !== %s) return;
        const k = 'flow-home-selected-tab';
        let v = {}; try { v = JSON.parse(localStorage.getItem(k) || '{}') || {}; } catch (e) { v = {}; }
        if (v.tab !== 'projects') localStorage.setItem(k, JSON.stringify(Object.assign({hasQuickFlowsTab: true}, v, {tab: 'projects'})));
        if (localStorage.getItem('flow-home-walkthrough-seen') !== 'true') localStorage.setItem('flow-home-walkthrough-seen', 'true');
    } catch (e) {} })()"""

    _HOME_STATE_JS = """() => {
        const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
        const np = [...document.querySelectorAll('button.projects-grid-new-project-button, button.new-project-button')].some(vis);
        const cards = document.querySelectorAll('flow-project-card').length;
        const tab = [...document.querySelectorAll('button.home-tab-pill')].filter(vis)
            .find(b => /(^|\\s)(projects?)\\s*$/i.test((b.innerText || '').replace(/\\s+/g, ' ').trim()));
        const active = tab ? /unelevated|active|selected/.test(String(tab.className)) || tab.getAttribute('aria-selected') === 'true'
                                                                                   || tab.getAttribute('aria-pressed') === 'true' : false;
        return {np, cards, tab: !!tab, active};
    }"""
    _CLICK_PROJECTS_TAB_JS = """() => {
        const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
        const tab = [...document.querySelectorAll('button.home-tab-pill')].filter(vis)
            .find(b => /(^|\\s)(projects?)\\s*$/i.test((b.innerText || '').replace(/\\s+/g, ' ').trim()));
        if (!tab) return false;
        tab.click();
        return true;
    }"""

    def _prefer_projects_tab(self):
        """Pasang init script (sekali per halaman) yang memilih tab 'Project' & menandai tur beranda sudah dilihat."""
        if getattr(self, "_home_prefs_done", False):
            return
        self._home_prefs_done = True
        host = urlparse(self.cfg.get("flow_url") or "").hostname or "flow.google.com"
        try:
            self.p.add_init_script(self._HOME_PREFS_JS % json.dumps(host))
        except Exception:
            pass   # bukan masalah: _show_projects() tetap mengklik tab-nya

    def _go_home(self, timeout=None):
        """Buka beranda Flow (dengan tab 'Project' terpilih)."""
        self.check()
        self._prefer_projects_tab()
        kw = {"wait_until": "domcontentloaded"}
        if timeout:
            kw["timeout"] = timeout
        self.p.goto(self.cfg["flow_url"], **kw)

    def _home_state(self):
        try:
            return self.p.evaluate(self._HOME_STATE_JS) or {}
        except Cancelled:
            raise
        except Exception as e:
            if self._closed(e):
                raise FlowError(self.CLOSED) from None
            return {}

    def _show_projects(self, wait=25):
        """Pastikan beranda Flow menampilkan tab 'Project' (kartu project / tombol 'Project baru'). Menunggu beranda
        selesai dimuat, menutup tur/pop-up, dan mengklik tab 'Project' kalau tab lain yang aktif. True kalau siap."""
        end = time.time() + wait
        clicks = 0
        while True:
            self.check()
            st = self._home_state()
            if st.get("np") or st.get("cards") or (st.get("tab") and st.get("active")):
                return True
            if time.time() > end:
                return False
            if self.dismiss_walkthrough():
                continue
            if st.get("tab") and not st.get("active") and clicks < 4:
                try:
                    if self.p.evaluate(self._CLICK_PROJECTS_TAB_JS):
                        clicks += 1
                        self.log("Beranda Flow: tab 'Project' dipilih.")
                        self.p.wait_for_timeout(800)
                        continue
                except Cancelled:
                    raise
                except Exception:
                    pass
            self.p.wait_for_timeout(400)

    def _wait_project_url(self, sec):
        end = time.time() + sec
        while "/project/" not in self.p.url and time.time() < end:
            self.check()
            # BUKAN time.sleep: Flow membuka project tanpa memuat ulang halaman (pushState), dan page.url di
            # Playwright (sync) baru diperbarui saat ada panggilan ke browser. Dengan time.sleep alamatnya tidak
            # pernah berubah, jadi dulu langkah ini selalu menunggu sampai batas 30 dtk.
            self.p.wait_for_timeout(200)
        return "/project/" in self.p.url

    def new_project(self):
        if "/project/" in (self.p.url or ""):
            # tombol 'Project baru' hanya ada di beranda (mis. setelah membuat gambar referensi di sesi yang sama)
            self._go_home()
        self._close_account_panel() if self.p.locator(self.ui["account_panel"]).count() else None
        if not self._show_projects(25):
            # beranda tidak termuat sempurna (koneksi lambat / Flow tersendat) → muat ulang sekali
            self.log("Beranda Flow belum menampilkan daftar project → dimuat ulang.", "warn")
            self._go_home()
            self._show_projects(15)
        opened = False
        for attempt in range(3):
            # tur/pop-up bisa muncul terlambat dan menahan klik → ditutup, lalu dicoba lagi (maks. 3x)
            self.dismiss_popups(rounds=1)
            if not self.click_css(self.ui["new_project"], timeout=5000):
                if not self.click_text(["Project baru", "New project"], roles=("button",), timeout=1500):
                    if attempt == 2:
                        raise FlowError("Tombol 'Project baru' tidak ditemukan." + self._blocker_note())
                    self._show_projects(4)
                    continue
            if self._wait_project_url(20 if attempt < 2 else 30):
                opened = True
                break
            self.log("Project Flow belum terbuka setelah 'Project baru' diklik → dicoba lagi.", "warn")
            self._show_projects(5)
        self.project_url = self.p.url if opened else None
        if not self.project_url:
            # Beranda Flow baru juga punya kotak perintah (agen) → tanpa cek ini prompt video bisa terketik di
            # beranda dan dikirim ke agen, bukan ke project.
            raise FlowError("Project Flow baru tidak terbuka setelah tombol 'Project baru' diklik." + self._blocker_note())
        self.dismiss_popups()
        if not self.visible(self.ui["prompt"], timeout=30000):
            self.dismiss_popups()
            if not self.visible(self.ui["prompt"], timeout=10000):
                raise FlowError("Halaman project tidak terbuka (kolom prompt tidak muncul)." + self._blocker_note())
        time.sleep(0.5)  # di Flow asli kolom prompt siap ±1 dtk setelah klik 'Project baru'
        self.dismiss_popups()

    def _panel_open(self):
        """Panel setelan terbuka = toggle (role=radio) 'Video' terlihat.

        Dicek lewat innerText yang dirapikan, karena textContent tombol Flow menempelkan nama ikon
        ('videocamVideo') sehingga pencocokan kata biasa gagal.
        """
        try:
            return bool(self.p.evaluate(
                """(labels) => [...document.querySelectorAll('[role=radio]')].some(r => {
                     const t = r.innerText.replace(/\\s+/g, ' ').trim();
                     const rect = r.getBoundingClientRect();
                     return rect.width > 0 && rect.height > 0 &&
                            labels.some(l => t === l || t.endsWith(' ' + l) || t.endsWith(l));
                   })""",
                _labels(self.ui["toggle_video"]),
            ))
        except Exception:
            return False

    def _changelog_dialog(self):
        return (self.p.locator(FLOW_DIALOGS).filter(has=self.p.locator(CHANGELOG_FRAME))
                .filter(has=self.p.get_by_role("button", name=CHANGELOG_FINISH))
                .and_(self.p.locator(":visible")).last)

    def _dismiss_changelog(self):
        dialog = self._changelog_dialog()
        if not dialog.is_visible():
            return False
        finish = dialog.get_by_role("button", name=CHANGELOG_FINISH).first
        next_page = (dialog.frame_locator(CHANGELOG_FRAME)
                     .get_by_role("button", name=CHANGELOG_NEXT).first)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            self.check()
            if not dialog.is_visible():
                return True
            try:
                if finish.is_visible() and finish.is_enabled(timeout=750):
                    finish.click(timeout=1500)
                    dialog.wait_for(state="hidden", timeout=2500)
                    return True
                if next_page.is_visible() and next_page.is_enabled(timeout=750):
                    next_page.click(timeout=1500)
            except Cancelled:
                raise
            except Exception:
                # Iframe bisa dimuat lebih lambat dari dialog induknya.
                pass
            time.sleep(0.25)
        return False

    def dismiss_cookie_bar(self):
        """Banner cookie Flow (divalidasi di Chrome pemilik, Des 2026: div.glue-cookie-notification-bar dengan
        tombol .glue-cookie-notification-bar__reject "Tidak, terima kasih"). Banner ini menutupi kotak perintah di
        bawah halaman. Selalu klik tombol MENOLAK; tidak pernah "Setuju". Pilihan disimpan Flow di profil Chrome,
        jadi biasanya hanya muncul sekali per akun."""
        try:
            hit = self.p.evaluate(
                """(labels) => {
                  const want = new Set(labels.map(t => t.toLowerCase()));
                  const vis = e => {
                    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
                    return r.width > 0 && r.height > 0 && s.visibility === 'visible' && s.display !== 'none';
                  };
                  const bars = [...document.querySelectorAll('.glue-cookie-notification-bar, [class*=cookie-notification]')]
                    .filter(b => vis(b) && b.getAttribute('aria-hidden') !== 'true'
                                 && /cookie/i.test(b.innerText || ''));
                  for (const bar of bars) {
                    const btns = [...bar.querySelectorAll('button, [role=button], a[role=button]')].filter(vis);
                    const target = btns.find(b => /__reject/.test(b.className || ''))
                      || btns.find(b => want.has((b.innerText || '').trim().toLowerCase()));
                    if (target) { target.click(); return (target.innerText || '').trim() || 'tolak'; }
                  }
                  return null;
                }""",
                self.ui["cookie_reject"],
            )
        except Cancelled:
            raise
        except Exception as e:
            if self._closed(e):
                raise FlowError(self.CLOSED) from None
            return False
        if hit:
            self.log(f'Banner cookie Flow ditutup ("{hit}").')
            time.sleep(0.6)
        return bool(hit)

    _WALKTHROUGH_JS = """([skip, next]) => {
      const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
      const dlg = [...document.querySelectorAll('.walkthrough-dialog')].find(vis);
      if (!dlg) return null;
      const btns = [...dlg.querySelectorAll('button')].filter(vis);
      const norm = b => (b.innerText || '').trim().toLowerCase();
      const pick = btns.find(b => skip.includes(norm(b))) || btns.find(b => next.includes(norm(b)))
                || btns.find(b => /walkthrough-action-button/.test(b.className || ''));
      if (!pick) return 'tanpa-tombol';
      pick.click();
      return (pick.innerText || '').trim() || 'tombol';
    }"""

    def dismiss_walkthrough(self):
        """Tutup tur beranda Flow (lihat ui["walkthrough_skip"]). Mengembalikan True kalau ada yang ditutup."""
        labels = [[t.lower() for t in self.ui["walkthrough_skip"]], [t.lower() for t in self.ui["walkthrough_next"]]]
        done = False
        for _ in range(6):   # "Skip" sekali cukup; "Next" bisa 3 langkah
            try:
                hit = self.p.evaluate(self._WALKTHROUGH_JS, labels)
            except Cancelled:
                raise
            except Exception as e:
                if self._closed(e):
                    raise FlowError(self.CLOSED) from None
                return done
            if not hit or hit == "tanpa-tombol":
                break
            if not done:
                self.log(f'Tur beranda Flow ditutup ("{hit}").')
            done = True
            time.sleep(0.7)
        return done

    def dismiss_popups(self, rounds=3):
        """Tutup pop-up perkenalan/pengumuman Flow yang menutupi halaman. Mengembalikan judul yang ditutup."""
        closed = []
        if self.dismiss_cookie_bar():
            closed.append("Banner cookie")
        if self.dismiss_walkthrough():
            closed.append("Tur beranda")
        if self._dismiss_changelog():
            closed.append("Log Perubahan")
            self.log('Pop-up Flow ditutup: "Log Perubahan"')
        for _ in range(rounds):
            self.check()
            claimed = self.claim_bonus()
            if claimed:
                closed.append(claimed)
                time.sleep(1.5)
                continue
            res = self.p.evaluate(
                """({labels, changelogFrame, dialogs}) => {
                  const want = new Set(labels.map(t => t.toLowerCase()));
                  const vis = e => {
                    const r = e.getBoundingClientRect();
                    return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility === 'visible';
                  };
                  const boxes = [...document.querySelectorAll(dialogs)].filter(vis);
                  for (const box of boxes) {
                    if (box.querySelector(changelogFrame)) continue;
                    const txt = (box.innerText || '');
                    if (/Hak untuk menggunakan gambar|Saya setuju|I agree/i.test(txt)) continue;
                    if (/kredit Google Flow|Logout|Ganti akun/i.test(txt)) continue;                // panel akun
                    const title = (box.querySelector('h1,h2,h3,[mat-dialog-title]') || {}).innerText || txt.split('\\n')[0];
                    if (!/memperkenalkan|introducing|apa yang baru|what['’]s new|welcome|selamat datang/i.test(title)) continue;
                    const btns = [...box.querySelectorAll('button, [role=button], a[role=button]')]
                      .filter(b => vis(b) && !b.disabled && b.getAttribute('aria-disabled') !== 'true');
                    let target = btns.find(b => want.has(b.innerText.trim().toLowerCase()));
                    if (!target) target = btns.find(b => /^(tutup|close)/i.test(b.getAttribute('aria-label') || '') ||
                                                       b.innerText.trim() === 'close');
                    if (target) { target.click(); return (title || '').trim().slice(0, 80) || 'pop-up'; }
                  }
                  return null;
                }""",
                {"labels": self.ui["dismiss_buttons"], "changelogFrame": CHANGELOG_FRAME, "dialogs": FLOW_DIALOGS},
            )
            if not res:
                break
            closed.append(res)
            self.log(f"Pop-up Flow ditutup: \"{res}\"")
            time.sleep(1.2)
        return closed

    def claim_bonus(self):
        """Klik "Klaim poin bonus" pada pop-up hadiah poin Flow. Setelah diklaim, pop-up konfirmasinya
        (mis. "Poin berhasil diklaim" → "Oke") juga ditutup. Mengembalikan judul pop-up, atau None."""
        try:
            res = self.p.evaluate(
                """({claims, oks}) => {
                  const vis = e => {
                    const r = e.getBoundingClientRect();
                    return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility === 'visible';
                  };
                  const norm = s => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
                  const claimSet = new Set(claims.map(norm)), okSet = new Set(oks.map(norm));
                  const aboutPoints = /\\bpoin\\b|\\bpoints?\\b|bonus/i;
                  const btns = [...document.querySelectorAll('button, [role=button], a[role=button]')]
                    .filter(b => vis(b) && !b.disabled && b.getAttribute('aria-disabled') !== 'true');
                  // wadah pop-up terdekat yang membicarakan poin (bukan panel akun)
                  const boxOf = b => {
                    for (let e = b.parentElement, i = 0; e && i < 8; e = e.parentElement, i++) {
                      const t = e.innerText || '';
                      if (aboutPoints.test(t) && t.length < 1500) return e;
                    }
                    return null;
                  };
                  const titleOf = box => ((box.querySelector('h1,h2,h3,[mat-dialog-title]') || {}).innerText
                                          || (box.innerText || '').split('\\n')[0] || '').trim().slice(0, 80);
                  for (const b of btns) {
                    const t = norm(b.innerText);
                    if (!claimSet.has(t)) continue;
                    const box = boxOf(b);
                    if (!box || /kredit Google Flow|Logout|Ganti akun/i.test(box.innerText)) continue;
                    b.click();
                    return {kind: 'claim', title: titleOf(box)};
                  }
                  // konfirmasi setelah klaim: "Poin ... diklaim" / "points claimed" → Oke/Tutup
                  for (const b of btns) {
                    if (!okSet.has(norm(b.innerText))) continue;
                    const box = boxOf(b);
                    if (!box || !/diklaim|berhasil|claimed|added|ditambahkan/i.test(box.innerText)) continue;
                    if (/kredit Google Flow|Logout|Ganti akun/i.test(box.innerText)) continue;
                    b.click();
                    return {kind: 'ok', title: titleOf(box)};
                  }
                  return null;
                }""",
                {"claims": self.ui["claim_buttons"], "oks": self.ui["dismiss_buttons"]},
            )
        except Exception:
            return None
        if not res:
            return None
        title = res.get("title") or "Klaim poin Flow"
        if res.get("kind") == "claim":
            self.log(f'Bonus poin Flow diklaim otomatis: "{title}"')
        else:
            self.log(f'Pop-up Flow ditutup: "{title}"')
        return title

    def _blocker_note(self):
        b = self.describe_blockers()
        return f" Halaman tertutup pop-up: {', '.join(b)}." if b else ""

    def describe_blockers(self):
        """Judul pop-up/dialog yang masih terlihat (untuk pesan gagal yang jelas)."""
        try:
            return self.p.evaluate(
                """() => [...document.querySelectorAll('[role=dialog], [role=alertdialog], mat-dialog-container, .cdk-overlay-pane')]
                     .filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; })
                     .map(e => ((e.querySelector('h1,h2,h3') || {}).innerText || e.innerText.split('\\n')[0] || '').trim().slice(0, 80))
                     .filter(Boolean)"""
            ) or []
        except Exception:
            return []

    def ensure_classic_mode(self):
        """Gunakan composer standar dengan mematikan sakelar Agen yang aktif."""
        self.dismiss_popups(rounds=2)
        side_panel = self._visible_css(self.ui["agent_side_panel_close"])
        if side_panel.is_visible():
            self.check()
            side_panel.click(timeout=5000)
            self.log("Panel samping Agen Flow ditutup.")
            self.visible(self.ui["agent_chip_on"], timeout=4000)   # tunggu composer kembali ke bawah
        active_agent = self._visible_css(self.ui["agent_chip_on"])
        if active_agent.is_visible():
            self.check()
            active_agent.click(timeout=5000)
            active_agent.wait_for(state="hidden", timeout=5000)
            self.log("Mode Agen Flow dimatikan.")
        return self.visible(self.ui["settings"], timeout=3000)

    def _open_settings(self):
        if self._changelog_dialog().is_visible():
            self.dismiss_popups(rounds=1)
            if self._changelog_dialog().is_visible():
                raise FlowError("Log Perubahan Flow masih terbuka. Selesaikan pengumuman sampai tombol 'Mulai' bisa ditekan.")
        if self.visible(self.ui["agent_chip_on"]) or (not self.visible(self.ui["settings"]) and not self._panel_open()):
            self.ensure_classic_mode()
        if not self._panel_open():
            if not self.click_css(self.ui["settings"], timeout=10000):
                self.dismiss_popups()
                if not self.click_css(self.ui["settings"], timeout=5000):
                    raise FlowError("Tidak menemukan tombol setelan (chip di sebelah tombol kirim) di Flow."
                                    + self._blocker_note())
            end = time.time() + 6
            while not self._panel_open() and time.time() < end:
                time.sleep(0.3)
            if not self._panel_open():
                self.dismiss_popups()
                raise FlowError("Panel setelan Flow tidak terbuka." + self._blocker_note())
        # Profil baru sering terbuka di mode 'Gambar' → pindah ke 'Video' dulu, lalu tunggu tombol model.
        # (Slider Durasi baru ada setelah model diganti ke Omni; Veo Lite tidak punya slider durasi.)
        self.toggle(self.ui["toggle_video"])
        if not self.visible(self.ui["model_button"], timeout=6000):
            raise FlowError("Mode Video tidak aktif (pilihan model tidak muncul).")

    def _read_duration(self):
        trig = self._visible_css(self.ui["settings"]).inner_text()
        m = re.search(r"(\d+)\s*(?:dtk|s|sec)", trig, re.I)
        return int(m.group(1)) if m else None

    def _apply_duration(self, seconds):
        """Atur durasi sesuai cara model di Flow (divalidasi di Flow asli):
        - Omni 1.2 Flash: slider 3–15 dtk (nilai slider = detik − 3)
        - Omni 1.1 Flash: tombol 4 / 6 / 8 / 10 dtk → dipilih yang terdekat di atas permintaan
        - Veo 3.1: durasi tetap (8 dtk), tidak bisa diatur
        Durasi yang benar-benar dipakai disimpan di self.duration_used."""
        if self.visible(self.ui["duration"], timeout=3000):
            self._set_duration(seconds)
        elif opts := self._duration_buttons():
            pick = min((n for n in opts if n >= seconds), default=max(opts))
            opts[pick].click()
            time.sleep(0.5)
            if pick != seconds:
                self.log(f"Model '{self.model_used}' hanya punya durasi {', '.join(map(str, sorted(opts)))} dtk; dipakai {pick} dtk.", "warn")
        else:
            self.log(f"Model '{self.model_used}' memakai durasi tetap ({self._read_duration()} dtk).", "warn")
        self.duration_used = self._read_duration()

    def _duration_buttons(self):
        """Tombol durasi berupa pilihan (mis. '4 dtk', '6 dtk') → {detik: elemen}."""
        found = {}
        loc = self.p.locator("[role=radio]")
        for i in range(loc.count()):
            el = loc.nth(i)
            try:
                m = re.fullmatch(r"(\d+)\s*(?:dtk|detik|s|sec)", " ".join(el.inner_text().split()), re.I)
                if m and el.is_visible():
                    found[int(m.group(1))] = el
            except Exception:
                pass
        return found

    def _set_duration(self, seconds):
        """Geser slider durasi pakai keyboard (Home lalu panah kanan) — divalidasi di Flow: 7x kanan = 10 dtk.
        Kalau durasi di chip setelan sudah sama, slider tidak disentuh."""
        if self._read_duration() == seconds:
            return
        off = int(self.ui.get("duration_offset", 3))
        slider = self._visible_css(self.ui["duration"])
        for attempt in range(3):
            try:
                slider.click()
                self.p.keyboard.press("Home")
                steps = max(0, seconds - off)
                for _ in range(steps):
                    self.p.keyboard.press("ArrowRight")
                time.sleep(0.6)
            except Exception as e:
                self.log(f"Slider durasi tidak bisa digeser: {e}", "warn")
                return
            got = self._read_duration()
            if got is None or got == seconds:
                return
            off += got - seconds  # skala slider berbeda (model lain): koreksi lalu ulangi
        self.log(f"Durasi tidak bisa tepat {seconds} dtk (terbaca {got} dtk).", "warn")

    def _set_model(self, model):
        btn = self._visible_css(self.ui["model_button"])
        try:
            cur = btn.inner_text().split("\n")[0].strip()
        except Exception:
            cur = ""
        if cur.lower() == model.lower():
            self.model_used = cur
            return
        btn.click()
        time.sleep(0.6)
        for i, name in enumerate([model] + [m for m in self.ui.get("model_fallbacks", []) if m.lower() != model.lower()]):
            if self.click_text([name], roles=("menuitem",), timeout=5000 if i == 0 else 2000):
                self.model_used = name
                if i > 0:
                    self.log(f"Model '{model}' belum tersedia di akun ini; dipakai '{name}'.", "warn")
                break
        else:
            self.p.keyboard.press("Escape")
            self.model_used = cur
            self.log(f"Model '{model}' tidak ditemukan; dipakai '{cur}'.", "warn")
        time.sleep(0.6)

    def apply_settings(self, mode, orientation, model, duration, quality="720p"):
        self._open_settings()
        self.toggle(self.ui["toggle_ingredients"] if mode == "ingredients" else self.ui["toggle_frame"])
        self.toggle(self.ui["toggle_landscape"] if orientation == "landscape" else self.ui["toggle_portrait"])
        self._set_model(model)
        self._open_settings()
        # 360p = kredit lebih ringan; 720p = kualitas penuh. Pilihan ini yang dibaca Flow saat menghitung biaya.
        self.toggle(self.ui["toggle_360"] if str(quality).lower() == "360p" else self.ui["toggle_720"])
        self._apply_duration(int(duration))
        self.toggle(self.ui["toggle_x1"])
        time.sleep(0.5)
        m = re.search(self.ui["cost_regex"], self.body_text(), re.I)
        self.cost = _num(m.group(1)) if m else None
        trig = self._visible_css(self.ui["settings"]).inner_text().replace("\n", " ")
        # Pengaman: wajib x1 (1 video per generate). Coba sekali lagi, kalau tetap bukan x1 → batal.
        if not re.search(r"\bx1\b", trig):
            self.toggle(self.ui["toggle_x1"])
            time.sleep(0.5)
            trig = self._visible_css(self.ui["settings"]).inner_text().replace("\n", " ")
            if not re.search(r"\bx1\b", trig):
                raise FlowError(f"Gagal memilih x1 (setelan terbaca: {trig}). Generate dibatalkan agar kredit tidak terbuang.")
        m = re.search(self.ui["cost_regex"], self.body_text(), re.I)
        self.cost = _num(m.group(1)) if m else self.cost
        self.log(f"Setelan Flow: {trig} · biaya {self.cost} kredit")
        self.p.keyboard.press("Escape")
        time.sleep(0.6)
        if self._panel_open():
            self.click_css(self.ui["settings"], timeout=3000)
            time.sleep(0.5)

    # ------------------------------------------------------------ gambar
    def _picker_upload_button(self):
        """Tombol 'Upload media' DI DALAM jendela pemilih aset (bukan menu 'Upload' di samping kiri)."""
        rx = self._upload_media_rx()
        for css in (".cdk-overlay-pane button", "[role=dialog] button", "button"):
            loc = self.p.locator(css).filter(has_text=rx)
            for i in range(loc.count() - 1, -1, -1):
                el = loc.nth(i)
                try:
                    if el.is_visible():
                        return el
                except Exception:
                    pass
        return None

    def accept_upload_consent(self):
        """Klik 'Saya setuju' pada dialog hak penggunaan gambar Flow (user sudah mengizinkan)."""
        rx = re.compile(r"^\s*(" + "|".join(re.escape(t) for t in self.ui["consent_buttons"]) + r")\s*$", re.I)
        loc = self.p.get_by_role("button", name=rx)
        for i in range(loc.count()):
            el = loc.nth(i)
            try:
                if el.is_visible():
                    el.click()
                    self.log("Dialog 'Hak untuk menggunakan gambar ini' disetujui (Saya setuju).")
                    time.sleep(0.5)
                    return True
            except Exception:
                pass
        return False

    def _picker_confirm(self):
        """Tombol konfirmasi picker (mis. 'Add to prompt') yang aktif."""
        labels = _labels(self.ui.get("add_to_prompt"))
        if not labels:
            return None
        rx = re.compile("|".join(re.escape(t) for t in labels), re.I)
        loc = self.p.get_by_role("button").filter(has_text=rx)
        for i in range(loc.count() - 1, -1, -1):
            el = loc.nth(i)
            try:
                if el.is_visible() and el.is_enabled():
                    return el
            except Exception:
                pass
        return None

    _PICKER_IMGS_JS = """() => { const p = [...document.querySelectorAll('.cdk-overlay-pane')].pop();
        return p ? [...p.querySelectorAll('img')].map(i => i.currentSrc || i.src || '') : []; }"""

    def _upload_media_rx(self):
        labels = [t for t in _labels(self.ui.get("upload_media")) if t.strip().lower() != "upload"] or ["Upload media"]
        return re.compile("|".join(re.escape(t) for t in labels), re.I)

    def _picker_open(self):
        # tombol "Upload media" yang TERLIHAT (dulu hanya yang pertama dicek: kalau yang pertama tersembunyi,
        # pemilih yang masih terbuka dianggap sudah tertutup)
        return self._picker_upload_button() is not None

    def _upload_via_picker(self, path):
        """Unggah 1 gambar lewat jendela pemilih aset Flow. Dipercepat (1.17.11): status unggahan diperiksa
        setiap ±0,4 dtk, bukan 1,5 dtk + jeda tetap; jeda 'setelah unggah' (Pengaturan) tetap menjadi pengaman."""
        end = time.time() + 25
        btn = None
        while time.time() < end and btn is None:
            self.accept_upload_consent()
            btn = self._picker_upload_button()
            if btn is None:
                time.sleep(0.25)
        if btn is None:
            raise FlowError("Tombol 'Upload media' di jendela pemilih aset tidak ditemukan.")
        try:
            old_imgs = set(self.p.evaluate(self._PICKER_IMGS_JS))
        except Exception:
            old_imgs = set()
        self._upload_errors(mark=True)
        name = Path(path).name
        chosen = False
        for attempt in range(2):
            consented = False
            try:
                with self.p.expect_file_chooser(timeout=15000) as fc:
                    btn.click()
                    time.sleep(0.3)
                    consented = self.accept_upload_consent()  # kalau dialog muncul sebelum jendela pilih file
                fc.value.set_files(str(path))
                chosen = True
                break
            except Exception as e:
                # dialog persetujuan sudah ditutup di dalam blok di atas (lalu Flow tidak membuka pemilih file):
                # klik tombol unggah sekali lagi
                if attempt == 0 and (consented or self.accept_upload_consent()):
                    btn = self._picker_upload_button() or btn
                    continue
                raise FlowError(f"Gagal membuka jendela upload: {str(e).splitlines()[0]}")
        if not chosen:
            raise FlowError("Gagal memilih file untuk diunggah.")
        # tunggu upload selesai: pemilih aset tertutup sendiri, atau pilih aset yang BARU diunggah
        t0 = time.time()
        end = t0 + 60
        selected = False
        selected_at = 0.0
        while time.time() < end:
            self.check()
            time.sleep(0.4)
            if self.accept_upload_consent():
                continue
            if self.click_text(["Pangkas dan simpan", "Crop and save"], roles=("button",), timeout=0):
                time.sleep(0.8)
                continue
            errs = self._upload_errors()
            if errs and not selected and (any(name in t for t in errs) or not any("." in t for t in errs)):
                raise self._upload_rejected([name], errs)
            if not self._picker_open():
                time.sleep(0.3)
                return
            if selected and time.time() - selected_at > 5 and self._picker_confirm() is None:
                selected = False   # klik pilih aset tidak terdaftar (pemilih masih terbuka): klik lagi
            if not selected:
                # Pilih aset BARU (gambar yang belum ada sebelum unggah). Di Flow asli unggahan butuh ±10 dtk dan
                # pemilih tidak menutup sendiri; aset lama di daftar tidak boleh terpilih. Hanya kalau sebelumnya
                # daftar kosong dan src tidak bisa dibedakan, setelah 6 dtk pilih gambar pertama.
                pane = self.p.locator(".cdk-overlay-pane").last
                imgs = pane.locator("img")
                try:
                    srcs = self.p.evaluate(self._PICKER_IMGS_JS)
                except Exception:
                    srcs = []
                idx = next((i for i, src in enumerate(srcs) if src and src not in old_imgs), None)
                if idx is None and srcs and not old_imgs and time.time() - t0 > 6:
                    idx = 0
                if idx is not None and imgs.count() > idx:
                    try:
                        imgs.nth(idx).click()
                        time.sleep(0.4)
                        selected, selected_at = True, time.time()
                    except Exception:
                        pass
                if not selected:
                    continue
            confirm = self._picker_confirm()
            if confirm is not None:
                try:
                    confirm.click()
                except Exception:
                    pass
                for _ in range(32):  # tunggu picker tertutup (maks 8 detik)
                    if not self._picker_open():
                        return
                    time.sleep(0.25)
                return
        raise FlowError("Upload gambar tidak selesai dalam 60 detik.")

    _ASSET_STATE_JS = """(names) => {
        const p = [...document.querySelectorAll('.cdk-overlay-pane')].pop();
        if (!p) return {open: false};
        const items = [...p.querySelectorAll('button.asset-item, [role=option].asset-item')].map(b => (b.innerText || '').replace(/\\s+/g, ' '));
        const has = n => items.some(t => {
            if (t.includes(n)) return true;
            if (!t.includes('…')) return false;
            const pref = t.split('…')[0].trim().split(' ').pop() || '';
            return pref.length >= 6 && n.startsWith(pref);   // nama terpotong: awalan kosong/pendek tidak dihitung
        });
        const st = rx => names.filter(n => items.some(t => t.includes(n) && rx.test(t)));
        return {open: true, found: names.map(has),
                uploading: st(/^(mengupload|mengunggah|uploading)\b/i),
                failed: st(/gagal|failed|error/i),
                busy: p.querySelectorAll('mat-progress-spinner, [role=progressbar], mat-progress-bar').length};
    }"""

    # Upload yang DITOLAK Flow (diuji Des 2026): snackbar merah <flow-snackbar class="error"> "Gagal mengupload
    # <nama file>" muncul ±0,5 dtk setelah file dipilih, dan file itu TIDAK pernah muncul di pemilih aset. Dulu
    # tidak dibaca → aplikasi menunggu 90 dtk penuh untuk tiap job yang memakai gambar itu.
    # Snackbar yang sudah ada SEBELUM unggahan ditandai (data-kd-seen) lalu diabaikan: yang dihitung hanya elemen
    # snackbar baru, jadi penolakan kedua dengan teks yang sama (setelah unggah ulang) tetap terbaca.
    _UPLOAD_ERRORS_JS = """(mark) => [...document.querySelectorAll(
            'flow-snackbar, mat-snack-bar-container, .mat-mdc-snack-bar-container')]
        .filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; })
        .filter(e => { const old = e.hasAttribute('data-kd-seen'); if (mark) e.setAttribute('data-kd-seen', '1'); return !old; })
        .map(e => (e.innerText || '').replace(/\\s+/g, ' ').replace(/^(error|warning)\\s+/i, '').replace(/\\s*(Tutup|Close)$/i, '').trim())
        .filter(t => /gagal (mengupload|mengunggah|upload)|failed to upload|upload failed|couldn.t upload|tidak dapat (mengupload|mengunggah)/i.test(t))"""

    def _upload_errors(self, mark=False):
        """Pesan 'gagal upload' dari snackbar Flow yang BELUM ditandai. mark=True: tandai semua yang tampil sekarang."""
        try:
            return list(dict.fromkeys(self.p.evaluate(self._UPLOAD_ERRORS_JS, bool(mark)) or []))
        except Cancelled:
            raise
        except Exception:
            return []

    @staticmethod
    def _upload_rejected(names, texts):
        """FlowRejected untuk gambar yang upload-nya ditolak Flow (nama file dari pesan snackbar)."""
        names = list(names) or ["?"]
        flow_text = "; ".join(texts)
        which = ", ".join(names)
        return FlowRejected(
            "upload",
            f"Flow menolak upload gambar {which}" + (f' ("{flow_text}")' if flow_text else "") + ". Biasanya karena "
            "gambarnya ditolak kebijakan Flow (mis. wajah anak/tokoh terkenal), rusak, atau terlalu besar. "
            "Ganti/buat ulang gambar itu lalu klik Ulangi.",
            flow_text)

    def _upload_many_via_picker(self, paths):
        """Unggah beberapa gambar sekaligus lewat 1 jendela pilih file, lalu tunggu semuanya selesai diproses Flow
        (nama filenya muncul di pemilih aset dan tidak ada indikator unggah). Pemilih tetap terbuka."""
        names = [Path(x).name for x in paths]
        by_name = {Path(x).name: x for x in paths}
        self._upload_errors(mark=True)   # snackbar lama (sebelum unggah ini) tidak dihitung
        self._pick_files(paths)
        self.log(f"{len(paths)} gambar diunggah sekaligus.")
        retried = False
        end = time.time() + 90
        ready_since = None
        st = {}
        while time.time() < end:
            self.check()
            self.p.wait_for_timeout(400)
            if self.accept_upload_consent():
                continue
            self.click_text(["Pangkas dan simpan", "Crop and save"], roles=("button",), timeout=0)
            st = self.p.evaluate(self._ASSET_STATE_JS, names)
            errs = self._upload_errors()
            found = st.get("found") or [False] * len(names)
            # gambar yang ditolak: disebut di snackbar 'Gagal mengupload …' / berstatus gagal di pemilih, dan
            # belum ada di daftar aset (yang sudah selesai tidak dihitung walau namanya mirip)
            bad = [n for n, ok in zip(names, found)
                   if (n in (st.get("failed") or []) or any(n in t for t in errs)) and not (ok and n not in (st.get("uploading") or []))]
            if errs and not bad and not any(any(n in t for n in names) for t in errs):
                # pesan gagal tanpa nama file: hanya dipercaya kalau masih ada gambar yang belum muncul
                bad = [n for n, ok in zip(names, found) if not ok]
            if bad:
                if not retried and st.get("open", True):
                    # bisa jadi gangguan sesaat: unggah ulang SEKALI hanya gambar yang ditolak
                    retried = True
                    self.log(f"Flow menolak upload {', '.join(bad)} ({'; '.join(errs) or 'gagal'}) → diunggah ulang 1x.",
                             "warn")
                    self.p.wait_for_timeout(1500)
                    self._upload_errors(mark=True)
                    self._pick_files([by_name[n] for n in bad])
                    end = max(end, time.time() + 60)
                    ready_since = None
                    continue
                raise self._upload_rejected(bad, errs)
            if not st.get("open"):
                return  # pemilih tertutup sendiri
            if all(found) and not st.get("busy"):
                ready_since = ready_since or time.time()
                if time.time() - ready_since >= 0.5:  # stabil sebentar
                    return
            else:
                ready_since = None
        missing = [n for n, ok in zip(names, (st or {}).get("found") or []) if not ok]
        still = [n for n in (st or {}).get("uploading") or [] if n in missing]
        raise FlowError("Upload gambar tidak selesai dalam 90 detik" + (f" ({', '.join(missing)})" if missing else "")
                        + (". Flow masih mengunggahnya: koneksi internet mungkin lambat." if still else "."))

    def _pick_files(self, paths):
        """Klik 'Upload media' di pemilih aset yang terbuka lalu pilih file-file ini (1 jendela pilih file)."""
        end = time.time() + 25
        btn = None
        while time.time() < end and btn is None:
            self.check()
            self.accept_upload_consent()
            btn = self._picker_upload_button()
            if btn is None:
                time.sleep(0.25)
        if btn is None:
            raise FlowError("Tombol 'Upload media' di jendela pemilih aset tidak ditemukan.")
        for attempt in range(2):
            consented = False
            try:
                with self.p.expect_file_chooser(timeout=15000) as fc:
                    btn.click()
                    time.sleep(0.3)
                    consented = self.accept_upload_consent()
                fc.value.set_files([str(x) for x in paths])
                return
            except Exception as e:
                if attempt == 0 and (consented or self.accept_upload_consent()):
                    btn = self._picker_upload_button() or btn
                    continue
                raise FlowError(f"Gagal membuka jendela upload: {str(e).splitlines()[0]}")

    def _choose_asset(self, name, timeout=20):
        """Di pemilih aset yang terbuka: klik aset bernama `name` lalu 'Tambahkan ke perintah'."""
        end = time.time() + timeout
        while time.time() < end:
            self.check()
            self.accept_upload_consent()
            # selektor & aturan nama terpotong SAMA dengan _ASSET_STATE_JS
            items = self.p.locator(".cdk-overlay-pane").last.locator("button.asset-item, [role=option].asset-item")
            idx = None
            try:
                texts = [" ".join(t.split()) for t in items.all_inner_texts()]
                idx = next((i for i, t in enumerate(texts) if name in t), None)
                if idx is None:  # nama panjang terpotong "…": awalan >= 6 huruf & cocok dengan TEPAT 1 aset
                    prefs = [(i, (t.split("…")[0].split() or [""])[-1]) for i, t in enumerate(texts) if "…" in t]
                    cand = [i for i, pref in prefs if len(pref) >= 6 and name.startswith(pref)]
                    idx = cand[0] if len(cand) == 1 else None
            except Exception:
                pass
            if idx is not None:
                # Di Flow asli (diuji Nov 2026) klik aset LANGSUNG memasukkannya ke prompt dan menutup pemilih;
                # tombol 'Tambahkan ke perintah' hanya diklik kalau pemilih masih terbuka.
                items.nth(idx).click()
                confirm = None
                for _ in range(10):  # Bahan: langsung masuk & pemilih tertutup; Frame: perlu 'Tambahkan ke perintah'
                    self.p.wait_for_timeout(200)
                    if not self._picker_open():
                        return
                    confirm = self._picker_confirm()
                    if confirm is not None:
                        break
                if confirm is not None:
                    confirm.click()
                    for _ in range(32):
                        if not self._picker_open():
                            return
                        self.p.wait_for_timeout(250)
                    return
            self.p.wait_for_timeout(400)
        raise FlowError(f"Gambar '{name}' tidak ditemukan di pemilih aset Flow.")

    def _pause(self, key, default, why):
        """Jeda yang bisa diatur di Pengaturan (detik), tetap bisa dibatalkan."""
        try:
            sec = max(0.0, float(self.cfg.get(key, default)))
        except (TypeError, ValueError):
            sec = float(default)
        if sec <= 0:
            return
        self.log(f"Jeda {sec:g} detik {why}.")
        end = time.time() + sec
        while time.time() < end:
            self.check()
            time.sleep(min(0.5, max(0.0, end - time.time())))

    def pause_after_upload(self):
        self._pause("delay_after_upload_sec", 10, "setelah unggah gambar selesai, sebelum mengisi prompt")

    def pause_before_generate(self):
        self._pause("delay_before_generate_sec", 5, "sebelum klik generate")

    def attach_images(self, mode, images):
        if images:
            self._attach_images(mode, images)
            self.pause_after_upload()

    def max_inputs(self):
        """Batas gambar yang dilampirkan per video/gambar. Diuji di Flow asli (Omni 1.2 Flash, Des 2026): kotak
        prompt menerima 8 bahan, tombol generate tetap aktif, biaya sama. Bisa diubah di config (max_video_inputs)."""
        try:
            return max(1, min(int(self.cfg.get("max_video_inputs", 8)), 14))
        except (TypeError, ValueError):
            return 8

    def add_ingredients(self, images):
        """Lampirkan gambar ke kotak prompt sebagai bahan, sesuai urutan (maks. max_inputs())."""
        # nama file sama = gambar sama (nama berbasis hash isi): aset yang sudah dipilih hilang dari pemilih Flow,
        # jadi pilihan kedua dengan nama yang sama pasti gagal "tidak ditemukan"
        seen = set()
        imgs = [p for p in images if not (Path(p).name in seen or seen.add(Path(p).name))][:self.max_inputs()]
        if len(imgs) > 1 and self.cfg.get("upload_together", True):
            # Semua gambar diunggah SEKALIGUS (input file Flow menerima banyak file) → proses unggah ±10 dtk per
            # gambar berjalan bersamaan. Pemilih aset hanya bisa memilih 1 aset per klik, jadi tiap gambar
            # dimasukkan ke prompt satu per satu berdasarkan nama filenya (urutan tetap).
            self.click_css(self.ui["add_ingredient"], timeout=10000, what="tombol 'Tambahkan bahan'")
            self._upload_many_via_picker(imgs)
            for i, img in enumerate(imgs):
                self.check()
                if i or not self._picker_open():   # pemilih bisa tertutup sendiri setelah unggah
                    self.click_css(self.ui["add_ingredient"], timeout=10000, what="tombol 'Tambahkan bahan'")
                self._choose_asset(Path(img).name)
            return
        for img in imgs:
            self.check()
            self.click_css(self.ui["add_ingredient"], timeout=10000, what="tombol 'Tambahkan bahan'")
            self._upload_via_picker(img)

    def _attach_images(self, mode, images):
        images = list(images)
        together = len(images) > 1 and self.cfg.get("upload_together", True)
        if mode == "ingredients":
            self.add_ingredients(images)
            return
        if mode == "frames" and together:
            self.click_css(self.ui["frame_start"], timeout=10000, what="slot frame 'Awal'")
            self._upload_many_via_picker(images[:2])
            if not self._picker_open():   # pemilih bisa tertutup sendiri setelah unggah
                self.click_css(self.ui["frame_start"], timeout=10000, what="slot frame 'Awal'")
            self._choose_asset(Path(images[0]).name)
            self.click_css(self.ui["frame_end"], timeout=10000, what="slot frame 'Akhir'")
            self._choose_asset(Path(images[1]).name)
            return
        if mode == "frames":
            if images:
                self.click_css(self.ui["frame_start"], timeout=10000, what="slot frame 'Awal'")
                self._upload_via_picker(images[0])
            if len(images) > 1:
                self.click_css(self.ui["frame_end"], timeout=10000, what="slot frame 'Akhir'")
                self._upload_via_picker(images[1])

    # ------------------------------------------------------------ prompt & generate
    def enter_prompt(self, prompt):
        """Ketik prompt lengkap (multi-baris) ke kolom Flow, lalu pastikan semuanya masuk."""
        prompt = prompt.replace("\r\n", "\n").replace("\r", "\n").strip()
        box = self._visible_css(self.ui["prompt"])
        box.click()
        self.p.keyboard.press("Control+A")
        self.p.keyboard.press("Delete")
        self.p.keyboard.insert_text(prompt)
        time.sleep(0.8)

        def norm(t):
            return re.sub(r"\s+", "", t or "")

        want = norm(prompt)
        got = norm(box.inner_text())
        if len(got) < len(want) * 0.98:
            self.log(f"Prompt baru masuk {len(got)}/{len(want)} karakter; mengisi ulang.", "warn")
            box.fill(prompt)
            time.sleep(0.8)
            got = norm(box.inner_text())
            if len(got) < len(want) * 0.98:
                raise FlowError(f"Prompt tidak masuk utuh ke Flow ({len(got)}/{len(want)} karakter). "
                                "Mungkin melebihi batas panjang prompt Flow.")
        self.log(f"Prompt terisi ({len(prompt)} karakter).")

    def _tile_count(self):
        return self.p.evaluate(
            "(css) => [...document.querySelectorAll(css)].filter(t => { const i=t.querySelector('img'); return i && i.src; }).length",
            self.ui["tile"],
        )

    def submit(self, known_credits=None, before_click=None):
        """before_click(): dipanggil TEPAT sebelum tombol Generate diklik (setelah cek kredit & jeda), dipakai worker
        untuk menandai langkah "generate" — tanda bahwa kredit mungkin sudah terpakai."""
        self.check()
        if self.p.locator(self.ui["insufficient"]).count():
            raise OutOfCredits()
        if self.cost is not None and known_credits is not None and known_credits < self.cost:
            raise OutOfCredits()
        self.pause_before_generate()
        self.check()
        self.tiles_before = self._tile_count()
        self.fails_before = self._fail_texts()
        if before_click is not None:
            before_click()
        self.click_css(self.ui["submit"], timeout=10000, what="tombol 'Mulai pembuatan'")
        time.sleep(2)

    _FAIL_JS = """(css) => {
        const out = [], seen = new Set();
        const iconSel = 'mat-icon, .material-icons, .material-icons-outlined, .material-symbols-outlined, .material-symbols-rounded, .google-symbols';
        for (const t of document.querySelectorAll(css)) {
            const c = t.closest('flow-grid-tile-container') || t;
            if (seen.has(c)) continue;
            seen.add(c);
            if (c.querySelector('img[src], video[src]')) continue;  // kartu video yang berhasil
            const parts = [];
            const w = document.createTreeWalker(c, NodeFilter.SHOW_TEXT);
            let n;
            while ((n = w.nextNode())) {
                const el = n.parentElement;
                if (!el || el.closest(iconSel) || !el.getClientRects().length) continue;
                if (/symbol|icon/i.test(getComputedStyle(el).fontFamily || '')) continue;
                const s = n.textContent.trim();
                if (s) parts.push(s);
            }
            out.push(parts.join(' '));
        }
        return out;
    }"""

    def _fail_texts(self):
        """Teks kartu yang berisi pesan gagal (tanpa kata ikon)."""
        fails = [t.lower() for t in self.ui["failed_texts"]]
        try:
            raw = self.p.evaluate(self._FAIL_JS, self.ui["tile"]) or []
        except Exception:
            return []
        out = []
        for t in raw:
            t = clean_fail_text(t)
            if t and (any(f in t.lower() for f in fails) or classify_fail(t) != "other"):
                out.append(t)
        return out

    _RETRY_JS = """({css, needle}) => {
        const iconSel = 'mat-icon, .material-icons, .material-icons-outlined, .material-symbols-outlined, .material-symbols-rounded, .google-symbols';
        const norm = s => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
        const icons = ['refresh', 'replay', 'autorenew', 'restart_alt', 'rotate_right', 'sync', 'redo'];
        const isRetry = b => {
            const lab = norm([b.getAttribute('aria-label'), b.getAttribute('title'), b.getAttribute('data-tooltip')].join(' '));
            if (/coba lagi|retry|try again|ulangi|buat ulang|regenerate/.test(lab)) return true;
            const ic = b.querySelector(iconSel);
            return icons.includes(norm(ic ? ic.textContent : ''));
        };
        const cards = [...document.querySelectorAll(css)].map(t => t.closest('flow-grid-tile-container') || t);
        for (const c of cards) {
            if (c.querySelector('img[src], video[src]')) continue;  // kartu yang berhasil
            if (!norm(c.innerText).includes(needle)) continue;
            c.dispatchEvent(new MouseEvent('mouseover', {bubbles: true}));
            const btns = [...c.querySelectorAll('button, [role=button]')];
            let b = btns.find(isRetry);
            // Cadangan sesuai tampilan kartu gagal Flow: [↻ coba lagi] [↶ pakai lagi prompt] [🗑 hapus].
            // Hanya dipakai kalau tombol terakhir memang tombol hapus, supaya tidak salah klik.
            if (!b && btns.length >= 2) {
                const last = btns[btns.length - 1];
                const lab = norm([last.getAttribute('aria-label'), last.getAttribute('title'),
                                  (last.querySelector(iconSel) || {}).textContent].join(' '));
                if (/delete|hapus|trash|sampah/.test(lab)) b = btns[0];
            }
            if (!b || b.disabled || b.getAttribute('aria-disabled') === 'true') return null;
            b.scrollIntoView({block: 'center'});
            b.click();
            return 'ok';
        }
        return null;
    }"""

    def _click_tile_retry(self, css, text, kind, fail_fn, n, maxn):
        """Kartu Flow "Gagal" (aktivitas tidak biasa / server sibuk) → klik tombol ↻ (coba lagi) di kartu itu,
        di project yang sama. Mengembalikan None kalau tombolnya tidak ada (lalu job ditangani seperti biasa),
        selain itu PATOKAN kartu gagal yang baru (Counter) untuk dibandingkan berikutnya:
        - kartu gagal lama berubah jadi proses lagi (diganti di tempat) → hitungan sesudahnya;
        - kartu gagal lama tetap ada / muncul kegagalan BARU dalam 15 dtk → hitungan SEBELUM klik, jadi kegagalan
          baru langsung terdeteksi (tidak ikut "ditelan" patokan lalu menunggu sampai timeout)."""
        needle = re.sub(r"\s+", " ", text).strip().lower()[:40]
        snap = Counter(fail_fn())
        cur = snap[text]
        try:
            ok = self.p.evaluate(self._RETRY_JS, {"css": css, "needle": needle})
        except Exception:
            ok = None
        if not ok:
            return None
        why = "aktivitas tidak biasa" if kind == "unusual" else "server sibuk"
        self.log(f"Kartu Flow gagal ({why}) → klik ↻ coba lagi di kartu itu (percobaan {n + 1}/{maxn + 1}).", "warn")
        end = time.time() + 15  # tunggu kartu gagal itu berubah jadi proses lagi
        while time.time() < end:
            self.check()
            now = Counter(fail_fn())
            if now - snap:
                # kegagalan BARU (juga kalau pesannya lain, mis. sibuk → aktivitas tidak biasa) → jangan masuk patokan;
                # kartu lama yang sudah hilang dibuang dari patokan (snap & now)
                return snap & now
            if now[text] < cur:
                return now        # diganti di tempat: kegagalan berikutnya menaikkan hitungan lagi
            time.sleep(1)
        return snap

    def _retry_limit(self):
        try:
            return max(0, int(self.cfg.get("flow_retry_clicks", 1)))
        except (TypeError, ValueError):
            return 1

    def snap(self):
        """Simpan screenshot halaman sekarang di memori (dipakai worker saat Flow menolak)."""
        try:
            self.last_shot = self.p.screenshot()
        except Exception:
            self.last_shot = None
        return self.last_shot

    def wait_for_video(self, timeout_sec):
        end = time.time() + timeout_sec
        before = Counter(getattr(self, "fails_before", []))
        clicks, maxn = 0, self._retry_limit()
        while time.time() < end:
            self.check()
            if self._tile_count() > self.tiles_before:
                time.sleep(2)
                return
            # kartu gagal yang BARU muncul (kartu gagal lama di project ini diabaikan)
            new = Counter(self._fail_texts()) - before
            if new:
                text = next(iter(new))
                kind = classify_fail(text)
                base = (self._click_tile_retry(self.ui["tile"], text, kind, self._fail_texts, clicks + 1, maxn)
                        if kind in ("unusual", "busy") and clicks < maxn else None)
                if base is not None:
                    clicks += 1
                    # Kartu gagal lama bisa tetap ada setelah ↻ (Flow membuat kartu baru): patokan dari
                    # _click_tile_retry, supaya yang dideteksi berikutnya hanya kegagalan BARU.
                    before = base
                    continue
                self.snap()
                raise FlowRejected(kind, fail_message(kind, text), text)
            time.sleep(3)
        raise FlowError(f"Video tidak selesai dalam {timeout_sec} detik.")

    # ------------------------------------------------------------ pembuatan gambar (Nano Banana)
    def _image_tiles_done(self):
        return self.p.evaluate(
            "(css) => [...document.querySelectorAll(css)].filter(t => { const i = t.querySelector('img');"
            " return i && i.src && !t.querySelector('flow-pending-tile'); }).length",
            self.ui["image_tile"],
        )

    _IMG_SRCS_JS = """(css) => [...document.querySelectorAll(css)].map(t => {
        const i = t.querySelector('img'); return i ? (i.currentSrc || i.src || '') : ''; })"""

    def _image_srcs(self):
        try:
            return [x for x in self.p.evaluate(self._IMG_SRCS_JS, self.ui["image_tile"]) if x]
        except Exception:
            return []

    def _new_image_tile(self, old_srcs):
        """Kartu gambar HASIL generate: gambarnya belum ada sebelum generate. Gambar referensi yang diunggah dan
        kartu gagal (setelah ↻) juga ada di project, jadi 'kartu pertama' bisa salah."""
        conts = self.p.locator(self.ui["tile_container"]).filter(has=self.p.locator(self.ui["image_tile"]))
        try:
            srcs = self.p.evaluate(
                """({cont, tile}) => [...document.querySelectorAll(cont)].filter(c => c.querySelector(tile)).map(c => {
                    const i = c.querySelector(tile + ' img'); return i ? (i.currentSrc || i.src || '') : ''; })""",
                {"cont": self.ui["tile_container"], "tile": self.ui["image_tile"]})
            idx = next((i for i, x in enumerate(srcs) if x and x not in old_srcs), None)
            if idx is not None and idx < conts.count():
                return conts.nth(idx)
        except Exception:
            pass
        done = conts.filter(has=self.p.locator(f"{self.ui['image_tile']} img[src]"))
        return done.first if done.count() else conts.first

    # Teks halaman TANPA kotak isian: prompt pengguna bisa memuat "try again tomorrow", "kuota", "daily limit".
    # Hanya teks yang TERLIHAT di DOM asli (salinan DOM yang terlepas ikut membaca teks tersembunyi/display:none).
    _PAGE_TEXT_NO_INPUT_JS = """() => {
        const skip = 'textarea, input, [contenteditable], [role=textbox], script, style, noscript, template';
        const parts = [];
        const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
        let n;
        while ((n = w.nextNode())) {
            const el = n.parentElement;
            if (!el || el.closest(skip) || !n.nodeValue.trim()) continue;
            if (!el.getClientRects().length || getComputedStyle(el).visibility === 'hidden') continue;
            parts.push(n.nodeValue);
        }
        return parts.join(' ');
    }"""

    def _image_limit_hit(self, prompt=None):
        try:
            text = self.p.evaluate(self._PAGE_TEXT_NO_INPUT_JS) or ""
        except Exception:
            text = self.body_text()
        text = " ".join(text.split()).lower()
        if prompt:  # prompt juga bisa tampil di kartu hasil → buang dulu
            text = text.replace(" ".join(str(prompt).split()).lower(), " ")
        return next((t for t in self.ui["image_limit_texts"] if t.lower() in text), None)

    def _image_limit(self, message):
        """Batas gambar harian: project yang baru dibuat kosong → hapus dulu supaya tidak menumpuk di Flow."""
        try:
            self.cleanup_project()
        except Cancelled:
            raise
        except Exception:
            pass
        return ImageLimit(message)

    def apply_image_settings(self, orientation, model=None):
        """Panel setelan → Gambar · rasio · x1 · Nano Banana 2.1. Tidak memakai cadangan model video."""
        model = model or self.ui["image_model"]
        if self.visible(self.ui["agent_chip_on"]) or (not self.visible(self.ui["settings"]) and not self._panel_open()):
            self.ensure_classic_mode()

        def open_panel():
            if self._panel_open():
                return
            if not self.click_css(self.ui["settings"], timeout=10000):
                raise FlowError("Tidak menemukan tombol setelan (chip di sebelah tombol kirim) di Flow." + self._blocker_note())
            end = time.time() + 6
            while not self._panel_open() and time.time() < end:
                time.sleep(0.3)
            if not self._panel_open():
                raise FlowError("Panel setelan Flow tidak terbuka." + self._blocker_note())

        open_panel()
        if not self.toggle(self.ui["toggle_image"]):
            raise FlowError("Mode Gambar tidak ditemukan di setelan Flow.")
        time.sleep(0.6)
        want = "16:9" if orientation == "landscape" else "9:16"
        if self.visible(self.ui["image_ratio_menu"], timeout=1500):
            self._pick_image_ratio(want)
        else:   # tampilan lama: rasio berupa tombol radio
            self.toggle(self.ui["toggle_landscape"] if orientation == "landscape" else self.ui["toggle_portrait"])
        self.toggle(self.ui["toggle_x1"])
        btn = self._visible_css(self.ui["model_button"])
        cur = (btn.inner_text().split("\n")[0] if btn.count() else "").strip()
        if model.lower() not in cur.lower():
            btn.click()
            time.sleep(0.6)
            if not self.click_text([model], roles=("menuitem", "option"), timeout=5000):
                self.p.keyboard.press("Escape")
                raise FlowError(f"Model gambar '{model}' tidak tersedia di akun ini.")
            time.sleep(0.6)
            open_panel()
        trig = self._visible_css(self.ui["settings"]).inner_text().replace("\n", " ")
        if not re.search(r"\bx1\b", trig):
            self.toggle(self.ui["toggle_x1"])
            time.sleep(0.4)
            trig = self._visible_css(self.ui["settings"]).inner_text().replace("\n", " ")
        if model.lower() not in trig.lower() or not re.search(r"\bx1\b", trig):
            raise FlowError(f"Setelan gambar tidak sesuai (terbaca: {trig}).")
        ratio_icon = "crop_16_9" if orientation == "landscape" else "crop_9_16"
        if "crop_" in trig and ratio_icon not in trig:
            raise FlowError(f"Rasio gambar tidak sesuai (terbaca: {trig}).")
        self.log(f"Setelan Flow (gambar): {trig}")
        self.p.keyboard.press("Escape")
        time.sleep(0.5)
        if self._panel_open():
            self.click_css(self.ui["settings"], timeout=3000)
            time.sleep(0.4)

    def _pick_image_ratio(self, want):
        """Pilih rasio gambar lewat menu tarik-turun Flow baru. Gagal = FlowError (gambar tidak boleh salah rasio)."""
        def current():
            try:
                return self._visible_css(self.ui["image_ratio_menu"]).get_attribute("aria-label", timeout=2000) or ""
            except Exception:
                return ""

        if re.search(r"(?:^|\s)" + re.escape(want) + r"\s*$", current()):
            return True
        for _ in range(2):
            self.check()
            self.click_css(self.ui["image_ratio_menu"], timeout=5000)
            time.sleep(0.6)
            item = self.p.locator("[role=menuitemradio]:visible, [role=menuitem]:visible").filter(
                has_text=re.compile(r"^\s*" + re.escape(want) + r"\b"))
            if item.count():
                item.first.click()
                time.sleep(0.6)
            else:
                self.p.keyboard.press("Escape")   # tutup menu rasio saja; panel setelan tetap terbuka
                time.sleep(0.4)
            if re.search(r"(?:^|\s)" + re.escape(want) + r"\s*$", current()):
                return True
        raise FlowError(f"Rasio gambar {want} tidak bisa dipilih di Flow (terbaca: {current() or '-'}).")

    def generate_image(self, prompt, refs, orientation, dest, timeout_sec=300):
        """Buat 1 gambar (x1) dari prompt + gambar referensi (mis. master), lalu unduh 1K ke dest.
        Tiap gambar di project Flow sendiri. Tombol 'Project baru' hanya ada di beranda Flow, jadi kalau
        sesi masih di dalam project (mis. baru membuat gambar master) → kembali ke beranda dulu."""
        self.new_project()   # dari dalam project: new_project() kembali ke beranda dulu
        self.apply_image_settings(orientation)
        if refs:
            self.add_ingredients(refs)
            self.pause_after_upload()
        self.enter_prompt(prompt)
        if self._image_limit_hit(prompt):
            raise self._image_limit("Batas gambar harian akun ini sudah tercapai.")
        self.pause_before_generate()
        old_srcs = set(self._image_srcs())
        before = self._image_tiles_done()
        fails_before = Counter(self._fail_texts_css(self.ui["image_tile"]))
        if self._image_limit_hit(prompt):
            raise self._image_limit("Batas gambar harian akun ini sudah tercapai.")
        self.click_css(self.ui["submit"], timeout=10000, what="tombol 'Mulai pembuatan'")
        end = time.time() + timeout_sec
        clicks, maxn = 0, self._retry_limit()
        img_fails = lambda: self._fail_texts_css(self.ui["image_tile"])  # noqa: E731
        time.sleep(2)
        while time.time() < end:
            self.check()
            if self._image_tiles_done() > before:
                time.sleep(1.5)
                break
            hit = self._image_limit_hit(prompt)
            if hit:
                raise self._image_limit(f"Flow: batas gambar tercapai ({hit}).")
            new = Counter(img_fails()) - fails_before
            if new:
                text = next(iter(new))
                if any(t.lower() in text.lower() for t in self.ui["image_limit_texts"]):
                    raise self._image_limit(f"Flow: {text}")
                kind = classify_fail(text)
                base = (self._click_tile_retry(self.ui["image_tile"], text, kind, img_fails, clicks + 1, maxn)
                        if kind in ("unusual", "busy") and clicks < maxn else None)
                if base is not None:
                    clicks += 1
                    fails_before = base   # lihat wait_for_video
                    continue
                self.snap()  # sebelum project dihapus, supaya screenshot menampilkan kartu yang ditolak
                self.cleanup_project()  # project gagal tidak berguna → hapus supaya tidak menumpuk
                raise FlowRejected(kind, fail_message(kind, text), text)
            time.sleep(2)
        else:
            raise FlowError(f"Gambar tidak selesai dalam {timeout_sec} detik.")
        tile = self._new_image_tile(old_srcs)
        for attempt in range(3):
            self.check()
            try:
                self.close_menus()
                tile.scroll_into_view_if_needed()
                tile.hover()
                time.sleep(0.4)
                tile.locator(self.ui["tile_menu"]).first.click()
                time.sleep(0.6)
                if not self.click_text(self.ui["download_item"], roles=("menuitem",), timeout=5000):
                    raise FlowError("Menu Download gambar tidak ditemukan.")
                time.sleep(0.6)
                self._save_download("image_download", dest, 90)
                self.cleanup_project()  # gambar sudah tersimpan di PC → project Flow-nya dihapus
                return
            except (Cancelled, ImageLimit):
                raise
            except Exception as e:
                if attempt == 2:
                    raise FlowError(f"Gambar gagal diunduh: {e}") from None
                time.sleep(1.5)

    def _fail_texts_css(self, css):
        fails = [t.lower() for t in self.ui["failed_texts"]]
        try:
            raw = self.p.evaluate(self._FAIL_JS, css) or []
        except Exception:
            return []
        out = []
        for t in raw:
            t = clean_fail_text(t)
            if t and (any(f in t.lower() for f in fails) or classify_fail(t) != "other"
                      or any(x.lower() in t.lower() for x in self.ui["image_limit_texts"])):
                out.append(t)
        return out

    def find_project(self, started, exclude=()):
        """Cari project yang dibuat untuk sebuah job dari daftar di halaman awal Flow.
        Project dibuat beberapa detik–menit setelah job mulai, jadi dipilih judul (jam:menit) terdekat
        sesudah waktu mulai job (maks. 15 menit). Mengembalikan alamat project atau None."""
        self._go_home()
        self._show_projects(25)
        self.visible(self.ui["project_link"], timeout=10000)
        self.dismiss_popups()
        cards = self.p.locator(self.ui["project_card"])
        best = None
        for i in range(min(cards.count(), 60)):
            self.check()
            card = cards.nth(i)
            try:
                href = card.locator(self.ui["project_link"]).first.get_attribute("href")
                ts = parse_project_title(card.locator(self.ui["project_title"]).first.inner_text())
            except Exception:
                continue
            if not href or ts is None or urlparse(href).path in exclude:
                continue
            gap = ts - (int(started) // 60 * 60)  # judul hanya sampai menit
            if 0 <= gap <= 900 and (best is None or gap < best[0]):
                best = (gap, href)
        if not best:
            return None
        return best[1] if best[1].startswith("http") else self.cfg["flow_url"].rstrip("/") + best[1]

    def wait_video_done(self, timeout_sec):
        """Unduh ulang video yang tadi terputus saat Flow masih membuatnya: tunggu kartu video yang sudah jadi."""
        end = time.time() + timeout_sec
        while time.time() < end:
            self.check()
            if self._tile_count() > 0:
                time.sleep(2)
                return
            fails = len(self._fail_texts())
            try:
                tiles = self.p.locator(self.ui["tile_container"]).filter(has=self.p.locator(self.ui["tile"])).count()
            except Exception:
                tiles = fails + 1
            # Semua kartu gagal (tidak ada yang masih diproses) → selesai di sini. Kartu gagal dari ↻ sebelumnya
            # boleh ada selama masih ada kartu lain yang sedang dibuat.
            if fails and tiles <= fails:
                self.snap()
                raise FlowError("Flow gagal membuat video ini (kartu 'Gagal' di project). Klik 'Ulangi'.")
            time.sleep(3)
        raise FlowError(f"Video belum selesai di Flow setelah {timeout_sec} detik. Coba 'Unduh ulang' lagi nanti.")

    def open_project(self, url):
        """Buka project yang sudah ada dan tunggu video-nya tampil."""
        self.check()
        self.p.goto(url, wait_until="domcontentloaded")
        self.dismiss_popups()
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            self.check()
            if self.visible(self.ui["tile"]):
                time.sleep(1.5)
                return
            time.sleep(0.25)
        raise FlowError("Video tidak ditemukan di project Flow ini.")

    def close_menus(self):
        """Tutup menu/submenu Flow yang masih terbuka. Lapisan transparennya (cdk-overlay-backdrop)
        menghalangi klik ke video, dan Escape tidak selalu sampai ke menu."""
        for _ in range(4):
            self.check()
            back = self.p.locator(".cdk-overlay-backdrop.cdk-overlay-backdrop-showing")
            if back.count() == 0:
                return
            try:
                self.p.keyboard.press("Escape")
                time.sleep(0.3)
                if back.count():
                    back.last.click(position={"x": 2, "y": 2}, timeout=2000)
            except Exception:
                pass
            time.sleep(0.4)

    def _save_download(self, key, dest, timeout):
        """Tunggu event unduh sambil memeriksa pembatalan dari worker."""
        received = []

        def remember(download):
            received.append(download)

        self.p.on("download", remember)
        deadline = time.monotonic() + timeout
        try:
            if not self.click_text(self.ui[key], roles=("menuitem",), timeout=5000):
                raise FlowError(f"Pilihan {self.ui[key][0]} tidak ditemukan.")
            while not received:
                self.check()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise FlowError(f"Unduhan tidak dimulai dalam {timeout} detik.")
                # Playwright sinkron memproses event saat menunggu lewat halaman.
                self.p.wait_for_timeout(min(250, remaining * 1000))
            self.check()
            received[0].save_as(str(dest))
            self.check()
        except Cancelled:
            if received:
                try:
                    received[0].cancel()
                except Exception:
                    pass
            raise
        finally:
            self.p.remove_listener("download", remember)

    def download(self, dest, resolution, quality="720p"):
        keys = {
            "720p": ["download_720", "download_360"],
            "1080p": ["download_1080", "download_720", "download_360"],
            "4k": ["download_4k", "download_720", "download_360"],
            "360p": ["download_360", "download_720"],
        }
        order = keys.get(resolution.lower(), ["download_720", "download_360"])
        if str(quality).lower() == "360p":
            # video 360p: Flow hanya menyediakan unduhan 360p (+ peningkatan resolusi), 720p tidak ada
            order = [k for k in order if k != "download_720"]
        # Kartu video yang SUDAH JADI (punya gambar/video). Dulu diambil kartu video pertama, padahal setelah ↻
        # (coba lagi) kartu pertama bisa kartu gagal tanpa menu Download → timeout 20 dtk.
        tiles = self.p.locator(self.ui["tile_container"]).filter(has=self.p.locator(self.ui["tile"]))
        done = tiles.filter(has=self.p.locator(f"{self.ui['tile']} img[src], {self.ui['tile']} video[src]"))
        tile = done.first if done.count() else tiles.first
        last_err = None
        for key in order:
            try:
                self.close_menus()
                tile.scroll_into_view_if_needed()
                tile.hover()
                time.sleep(0.6)
                tile.locator(self.ui["tile_menu"]).first.click()
                time.sleep(0.6)
                if not self.click_text(self.ui["download_item"], roles=("menuitem",), timeout=5000):
                    raise FlowError("Menu 'Download' tidak ditemukan.")
                time.sleep(0.8)
                tmo = (int(self.cfg.get("download_720_timeout_sec", 120)) if key == "download_720"
                       else 60 if key == "download_360"
                       else int(self.cfg.get("download_1080_timeout_sec", 300)))
                self._save_download(key, dest, tmo)
                return {"download_720": "720p", "download_1080": "1080p", "download_4k": "4K",
                        "download_360": "360p"}[key]
            except Cancelled:
                raise
            except Exception as e:
                last_err = e
                self.log(f"Download {key.split('_')[1]} gagal ({str(e).splitlines()[0][:120]}); mencoba pilihan berikutnya.", "warn")
                self.close_menus()
                time.sleep(0.5)
        raise FlowError(f"Gagal mengunduh video: {last_err}")
