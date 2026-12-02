"""Worker antrean: memproses job satu per satu dan memutar profil Chrome saat kredit habis."""
import queue
import random
import re
import threading
import time
import traceback
import uuid
from urllib.parse import urlparse
from datetime import datetime, timedelta

from . import chrome
from .merge import downscale_video, trim_video
from .store import RUNNING_STATES, safe_name
from .import_zip import max_inputs as import_max_inputs
from . import license as lic
from . import publish
from .flow import (
    Cancelled, FlowError, FlowRejected, FlowRunner, ImageLimit, NotLoggedIn, OutOfCredits,
    is_flow_login_url, is_google_login_url,
)


MAX_SLOTS = 6


IMAGE_DAILY_LIMIT = 40   # batas gambar Flow per akun per hari (tanpa kredit)
IMAGES_PER_ACCOUNT = 4   # bawaan "Gambar per akun": tiap akun mengerjakan 4 scene berbeda per proyek

# Ulang otomatis di akun yang sama kalau Flow menolak (project baru), baru pindah akun. 0 = langsung pindah:
# setiap akun dicoba maks. 2x (generate + 1x klik ↻ di kartu gagal, lihat flow_retry_clicks), lalu akun berikutnya.
MAX_REJECTS = 0
MAX_CLOSED_RETRIES = 2  # Chrome tertutup saat bekerja (mis. jendela ditutup manual) → job diulang otomatis


def _browser_closed(e):
    t = str(e)
    return "has been closed" in t or "Target closed" in t or "Browser closed" in t or "Connection closed" in t


class LoginOpen(Exception):
    """Jendela 'Login ulang' akun ini baru dibuka setelah akunnya dikunci untuk pekerjaan. Bukan tanda akun
    keluar dari Google → status login TIDAK diubah dan akun tidak dicatat 'sudah dicoba'; pekerjaan cukup
    dikembalikan ke antrean (pengambil berikutnya melewati akun yang sedang login)."""


WAIT_REJECTED = "Menunggu akun: akun lain ditolak Flow, nolkan hitungannya di halaman Akun"


def _ref_label(name):
    """Nama lampiran yang mudah dibaca di Aktivitas."""
    name = str(name)
    if name.startswith(("zipmaster", "zipmasterimg")):
        return "master"
    if name.startswith(("zipref", "zr")):   # zr… = gambar referensi schema 2.0 yang dibuat di Flow
        return "foto referensi"
    if name.startswith(("zipimg", "zipscene")):
        return "storyboard"
    return "gambar"


def can_redownload(job):
    """Unduh ulang (tanpa kredit) boleh kalau videonya sudah jadi di Flow, ATAU Generate sudah diklik dan project-nya
    tercatat (terputus saat Flow masih membuat video: pesan errornya menyuruh 'Unduh ulang', dan _redownload menunggu
    videonya selesai). Job lama tanpa flow_video_ready: sudah mencapai langkah unduh."""
    steps = job.get("steps_done") or []
    # flow_video_ready=False + project_url=None = project-nya sudah dihapus ("Hapus semua project Flow") → tidak bisa
    ready = (job.get("flow_video_ready", "download" in steps)
             or (bool(job.get("project_url")) and ("generate" in steps or "download" in steps)))
    return job["status"] == "failed" and bool(job.get("profile_id") and ready and not job.get("demo"))


def _video_path(directory, job):
    stamp = time.strftime("%Y%m%d_%H%M%S")
    return directory / "videos" / f"KolakDurian_{stamp}_{safe_name(job['prompt'])}_{uuid.uuid4().hex}.mp4"


def _remove_unpublished_video(output):
    if output is not None:
        try:
            output.unlink(missing_ok=True)
        except OSError:
            pass


class Worker:
    """Kumpulan beberapa 'slot'. Tiap slot = 1 Chrome = 1 akun Flow yang berjalan bersamaan."""

    def __init__(self, store, get_cfg):
        self.store = store
        self.get_cfg = get_cfg
        self.tasks = queue.Queue()  # cek kredit dan unduh ulang
        self.cancel_ids = set()
        self.claim_lock = threading.Lock()
        self.pause_dispatch = threading.Event()
        self.busy_profiles = {}  # id profil -> nomor slot
        self.running = {}  # nomor slot -> id job / tugas
        self.pending_redownloads = {}  # id job -> penanda permintaan yang belum diambil slot
        self.watch_logins = {}  # id profil -> proses Chrome login yang sedang dipantau
        self.starting_logins = set()
        self.finishing_logins = set()
        self.auto_checking = set()
        self.pending_checks = set()
        self.cleaning = {}  # id profil -> jumlah project Flow yang sudah dihapus (-1 = masih antre)
        self.cleaning_stop = set()  # id profil yang hapus-semua-project-nya dihentikan pengguna
        self.auto_last = {}
        # "Login ulang" akun yang ditolak Flow: id profil -> sudah melihat halaman login Google (= sudah logout)?
        # Selama belum, jendela TIDAK ditutup otomatis walau sesi lama masih login di Flow.
        self.relogins = {}
        self.threads = []

    def start(self):
        # thumbnail yang sedang dibuat saat aplikasi ditutup: kembali antre (diambil _claim_thumbnail)
        with self.store.lock:
            changed = False
            for rec in (self.store.meta.get("publish") or {}).values():
                thumb = rec.get("thumbnail") if isinstance(rec, dict) else None
                if isinstance(thumb, dict) and thumb.get("status") == "running":
                    thumb.update(status="pending", tried=[], run=None)
                    changed = True
            if changed:
                self.store.save_meta()
        threading.Thread(target=self._watch_loop, daemon=True).start()
        for i in range(MAX_SLOTS):
            t = threading.Thread(target=self._slot_loop, args=(i,), daemon=True)
            t.start()
            self.threads.append(t)

    @property
    def current_job(self):
        return next(iter(self.running_jobs()), None)

    def running_jobs(self):
        with self.store.lock:
            return [v for v in self.running.values() if not v.startswith("task:")]

    def job_active(self, jid):
        with self.store.lock:
            return jid in self.running.values()

    def max_parallel(self):
        return max(1, min(MAX_SLOTS, int(self.get_cfg().get("max_parallel", 3))))

    # ------------------------------------------------------------ util
    @staticmethod
    def gen_duration(duration):
        """Durasi yang diminta ke Flow. Flow minimal 3 dtk; video 1–2 dtk dibuat 3 dtk lalu dipotong."""
        return max(3, min(15, int(duration or 3)))

    def cost_for(self, model, duration=None, quality=None):
        """Perkiraan kredit per video, urutan: angka yang pernah dibaca dari Flow → tarif per detik
        di config (`credit_rate`) → biaya tetap per model → `default_credit_cost`."""
        cfg = self.get_cfg()
        dur = self.gen_duration(duration or cfg.get("default_duration_sec", 10))
        quality = str(quality or cfg.get("default_quality") or "720p").lower()
        costs = (self.store.meta.get("costs") or {}) if self.store else {}
        learned = costs.get(f"{model}|{dur}|{quality}")
        if learned is None and quality == "720p":
            learned = costs.get(f"{model}|{dur}")  # data lama (sebelum ada pilihan kualitas)
        if learned:
            return int(learned)
        rate = (cfg.get("credit_rate") or {}).get(model, {}).get(quality)
        if rate:
            # [kredit/detik s.d. 10 dtk, kredit/detik di atas 10 dtk] — dibaca dari Flow
            return int(min(dur, 10) * rate[0] + max(0, dur - 10) * rate[-1])
        return int(cfg.get("credit_cost", {}).get(model, cfg.get("default_credit_cost", 30)))

    def min_cost(self):
        """Video termurah (3 dtk, 360p). Akun dengan kredit di bawah ini dianggap habis sampai reset."""
        return self.cost_for(self.get_cfg()["default_model"], 3, "360p")

    def learn_cost(self, model, duration, cost, quality=None):
        if cost:
            key = f"{model}|{self.gen_duration(duration)}|{str(quality or '720p').lower()}"
            with self.store.lock:   # meta dibaca/ditulis thread lain (save_meta) → selalu di dalam kunci
                self.store.meta.setdefault("costs", {})[key] = int(cost)
                self.store.save_meta()

    def cancel(self, jid):
        with self.store.lock:
            job = self.store.get_job(jid)
            if not job:
                return
            if job["status"] == "queued" or self.pending_redownloads.pop(jid, None) is not None:
                self._finish_cancelled(jid)
            elif job["status"] in RUNNING_STATES and self.job_active(jid):
                self.cancel_ids.add(jid)
                if job["step"] != "Membatalkan…":
                    self.store.update_job(jid, step="Membatalkan…")

    def _is_cancelled(self, jid):
        with self.store.lock:
            return jid in self.cancel_ids

    def _finish_cancelled(self, jid):
        self.store.update_job(jid, status="cancelled", step="Dibatalkan", error=None, finished=time.time())

    def _finish_job(self, jid, **fields):
        """Simpan hasil atau pembatalan sebagai satu perubahan status."""
        with self.store.lock:
            if self._is_cancelled(jid):
                self._finish_cancelled(jid)
                return False
            return self.store.update_job(jid, **fields) is not None

    def queue_credit_check(self, pid):
        with self.store.lock:
            if pid in self.pending_checks:
                return  # sudah ada di antrean / sedang dicek
            self.pending_checks.add(pid)
            self.tasks.put(("check", pid))

    def queue_thumbnail(self, project, prompt=None):
        """Antrekan (ulang) pembuatan thumbnail proyek di Flow (gambar, tanpa kredit video). prompt: ganti prompt dulu.
        Thumbnail TIDAK masuk self.tasks: diambil _claim_thumbnail (setelah cek jeda aman), jadi thumbnail yang masih
        menunggu tidak membuat worker.busy() selalu True. Mengembalikan False kalau sedang dibuat."""
        with self.store.lock:
            rec = (self.store.meta.get("publish") or {}).get(project)
            thumb = rec.get("thumbnail") if isinstance(rec, dict) else None
            if not isinstance(thumb, dict) or thumb.get("status") == "running":
                return False
            if prompt is not None:
                thumb.update(prompt=prompt, edited=True)
            thumb.update(status="pending", error=None, tried=[], rejects=0, wait=None, run=None, closed_tries=None)
            self.store.save_meta()
            return True

    def _thumb(self, project):
        rec = (self.store.meta.get("publish") or {}).get(project)
        thumb = rec.get("thumbnail") if isinstance(rec, dict) else None
        return rec, (thumb if isinstance(thumb, dict) else None)

    def _thumb_refs(self, project, thumb):
        """Gambar referensi untuk thumbnail (wajah/lokasi sama dengan video) → (nama file, keterangan menunggu|None).
        Referensi/master yang belum jadi hanya DITUNGGU kalau ada scene aktif (antre/berjalan/tinjau) yang memang
        akan membuatnya; selain itu thumbnail dibuat tanpa gambar itu (mis. impor per rentang: referensinya baru
        dipakai scene rentang berikutnya)."""
        uploads = self.store.dir / "uploads"
        refs = (self.store.meta.get("image_refs") or {}).get(project) or {}
        active = [j for j in self.store.jobs if j.get("project_id") == project
                  and (j["status"] == "queued" or j["status"] in RUNNING_STATES)]
        names, waiting = [], None

        def remade(info):
            # belum jadi, ATAU "done" dari prompt tapi filenya hilang → scene-nya membuat ulang (lihat _v2_refs)
            return info.get("status") in ("pending", "running") or (info.get("status") == "done"
                                                                     and bool(info.get("prompt")))

        for rid in thumb.get("references") or []:
            info = refs.get(rid) or {}
            if info.get("file") and (uploads / info["file"]).is_file():
                names.append(info["file"])
            elif remade(info) and any(rid in (j.get("ref_ids") or []) for j in active):
                waiting = f"Menunggu gambar referensi '{rid}' dibuat oleh scene-nya"
        if thumb.get("attach_master"):
            master = (self.store.meta.get("image_masters") or {}).get(project) or {}
            if master.get("file") and (uploads / master["file"]).is_file():
                names.append(master["file"])
            elif remade(master) and any(j.get("attach_master") or j.get("image_master") for j in active):
                waiting = waiting or "Menunggu gambar master dibuat oleh scene-nya"
        return names, waiting

    def _claim_thumbnail(self, slot, logins):
        """Ambil satu thumbnail yang menunggu (dipanggil _claim SETELAH cek jeda aman, di dalam store.lock).
        Thumbnail yang belum bisa dibuat diberi keterangan `wait` dan dilewati; yang tidak punya akun sama sekali
        ditandai gagal."""
        table = self.store.meta.get("publish") or {}
        pending = sorted(((k, r) for k, r in table.items() if isinstance(r, dict)
                          and isinstance(r.get("thumbnail"), dict) and r["thumbnail"].get("status") == "pending"),
                         key=lambda kr: kr[1].get("updated") or 0)
        dummy = {"id": "", "project_id": None}
        changed = False
        for project, rec in pending:
            thumb = rec["thumbnail"]
            wait = self._thumb_refs(project, thumb)[1]
            tried = set(thumb.get("tried") or [])
            free = None if wait else self._pick_image_profile(dummy, tried | set(self.busy_profiles) | logins)
            if free:
                thumb.update(status="running", wait=None, run=uuid.uuid4().hex)
                self.store.save_meta()
                self.busy_profiles[free["id"]] = slot
                self.running[slot] = f"task:thumb:{project}"
                return ("thumbnail", free["id"], (project, thumb["run"]))
            if not wait:
                if self._pick_image_profile(dummy, tried) or self._waiting_for_login(logins, tried):
                    wait = "Menunggu akun Flow yang bebas"
                elif self.skip_rejected() and self._pick_image_profile(dummy, tried, skip_rejected=False):
                    wait = WAIT_REJECTED   # semua akun sedang diistirahatkan karena ditolak Flow
            if wait:
                if thumb.get("wait") != wait:
                    thumb["wait"] = wait
                    changed = True
                continue
            # pesan sesuai penyebab sebenarnya (sama seperti _claim_image)
            if int(thumb.get("rejects") or 0) > 0:
                msg = ("Flow menolak pembuatan thumbnail di semua akun yang dicoba (aktivitas tidak biasa atau server "
                       "sibuk). Kurangi 'Generate bersamaan' di Pengaturan, tunggu beberapa menit, lalu klik 'Buat ulang'.")
            elif not any(p["enabled"] and p.get("logged_in") is not False for p in self.store.profiles):
                msg = "Belum ada akun Flow aktif yang sudah login. Login akun di halaman Akun, lalu klik 'Buat ulang'."
            else:
                msg = ("Tidak ada akun Flow dengan jatah gambar tersisa. Tunggu reset harian atau tambah akun, lalu klik "
                       "'Buat ulang'.")
            thumb.update(status="failed", wait=None, error=msg)
            changed = True
            self.store.log(f"Thumbnail '{rec.get('title')}' gagal: {msg}", "error")
        if changed:
            self.store.save_meta()
        return None

    def _make_thumbnail(self, item, pid, slot):
        project, run = item
        S = self.store
        cfg = self.get_cfg()
        prof = S.get_profile(pid)

        def mine(cur):
            # pembuatan INI masih yang berlaku (bukan dibatalkan / diganti impor ulang / "Buat ulang" lain)
            return bool(cur) and cur.get("status") == "running" and cur.get("run") == run

        with S.lock:
            rec, thumb = self._thumb(project)
            if not mine(thumb):
                return
            prompt, aspect = thumb["prompt"], thumb.get("aspect_ratio") or "16:9"
            refs, _ = self._thumb_refs(project, thumb)
            refs = list(dict.fromkeys(refs))[:import_max_inputs(cfg)]   # tanpa duplikat, batas lampiran Flow (bawaan 8)
            title = rec.get("title") or project
        uploads = S.dir / "uploads"
        name = f"thumb_{uuid.uuid4().hex[:12]}.png"
        dest = uploads / name
        sess = None

        def retry(step, tried_pid=None, reject=False, closed=False):
            with S.lock:
                _, cur = self._thumb(project)
                if not mine(cur):
                    return
                tried = set(cur.get("tried") or []) | ({tried_pid} if tried_pid else set())
                cur.update(status="pending", tried=list(tried), wait=step, run=None,
                           rejects=int(cur.get("rejects") or 0) + reject,
                           closed_tries=(int(cur.get("closed_tries") or 0) + 1) if closed else cur.get("closed_tries"))
                S.save_meta()

        try:
            if not prof:
                raise RuntimeError("Akun Flow untuk thumbnail ini sudah dihapus.")
            S.log(f"Membuat thumbnail '{title}' ({aspect}, {len(refs)} gambar referensi)", profile=prof["name"])
            uploads.mkdir(parents=True, exist_ok=True)
            if cfg.get("demo_mode"):
                import shutil
                from .paths import STATIC_DIR
                time.sleep(1.5)
                shutil.copyfile(STATIC_DIR / "icon.png", dest)
            else:
                if pid in self.login_profiles():
                    raise LoginOpen()
                sess = chrome.ChromeSession(cfg, S.profile_dir(prof), S.log, self.port_for(slot))
                runner = FlowRunner(sess.page, cfg, lambda m, lvl="info": S.log(m, lvl, None, prof["name"]),
                                    lambda: not mine(self._thumb(project)[1]))
                runner.open_flow()
                runner.generate_image(prompt, [uploads / n for n in refs], publish.ASPECTS.get(aspect, "landscape"),
                                      dest, int(cfg.get("image_timeout_sec", 300)))
                try:   # gambar sudah di PC → project Flow-nya tidak diperlukan lagi
                    runner.cleanup_project()
                except Exception:
                    pass
            self._count_image(pid)
            with S.lock:
                rec, cur = self._thumb(project)
                if not mine(cur):
                    dest.unlink(missing_ok=True)   # proyek dihapus / dibuat ulang / diimpor ulang saat dibuat
                    return
                history = [h for h in [cur.get("file"), *(cur.get("history") or [])] if h][:5]
                cur.update(status="done", file=name, history=history, error=None, tried=[], rejects=0, wait=None,
                           run=None, made=time.time(), profile=prof["name"], closed_tries=None)
                S.save_meta()
            S.log(f"Thumbnail '{title}' jadi.", "success", profile=prof["name"])
            self._note_flow(pid, ok=True)
        except ImageLimit as e:
            S.update_profile(pid, images_day=self.last_reset_boundary().timestamp(), image_limited=True)
            S.log(f"'{prof['name']}': {e} → thumbnail dipindah ke akun lain.", "warn", profile=prof["name"])
            retry("Batas gambar akun habis · pindah akun", pid)
        except NotLoggedIn:
            S.update_profile(pid, logged_in=False, last_checked=time.time())
            retry("Akun belum login · pindah akun", pid)
        except LoginOpen:
            retry("Akun sedang login ulang · menunggu akun bebas")
        except Cancelled:
            dest.unlink(missing_ok=True)
        except FlowRejected as e:
            self._log_flow_text(None, prof, e)
            e.reason = (e.reason or "").split(" Video diulang")[0]   # kalimat "Video diulang..." khusus video
            if e.kind in ("unusual", "busy"):
                # hanya penolakan akun/server dihitung "Ditolak Flow"; prompt yang melanggar kebijakan bukan salah akun
                self._note_flow(pid, ok=False)
            _, cur = self._thumb(project)
            if e.kind in ("unusual", "busy") and mine(cur) and int(cur.get("rejects") or 0) < 2:
                S.log(f"Thumbnail ditolak Flow ({e.reason}) → dicoba lagi di akun lain.", "warn", profile=prof["name"])
                retry(e.reason, pid, reject=True)
            else:
                self._thumb_failed(project, e.reason, run)
        except Exception as e:
            dest.unlink(missing_ok=True)
            if _browser_closed(e):
                _, cur = self._thumb(project)
                n = int((cur or {}).get("closed_tries") or 0) + 1
                if mine(cur) and n <= MAX_CLOSED_RETRIES:
                    S.log(f"Jendela Chrome '{prof['name']}' tertutup saat membuat thumbnail → diulang otomatis "
                          f"({n}/{MAX_CLOSED_RETRIES}).", "warn", profile=prof["name"])
                    retry("Chrome tertutup · diulang", closed=True)   # akun ini tidak dicatat 'sudah dicoba'
                    return
                e = RuntimeError("Jendela Chrome akun ini tertutup saat membuat thumbnail. Jangan tutup jendela Chrome "
                                 "yang dibuka aplikasi, atau nyalakan 'Chrome tersembunyi' di Pengaturan.")
            self._thumb_failed(project, str(e) or "Thumbnail gagal dibuat.", run)
        finally:
            if sess:
                sess.close() if cfg.get("close_chrome_after", True) else sess.detach()

    def _thumb_failed(self, project, reason, run=None):
        with self.store.lock:
            rec, cur = self._thumb(project)
            if not cur or (run is not None and cur.get("run") != run):
                return   # sudah dibuat ulang / proyek dihapus
            cur.update(status="failed", error=reason, wait=None, run=None)
            self.store.save_meta()
        self.store.log(f"Thumbnail '{(rec or {}).get('title', project)}' gagal: {reason}", "error")

    def queue_delete_projects(self, pid):
        """Antrekan 'Hapus semua project Flow' untuk 1 akun (jalan saat akunnya tidak sedang dipakai)."""
        with self.store.lock:
            if pid in self.cleaning:
                if self.cleaning[pid] < 0 and pid in self.cleaning_stop:
                    self.cleaning_stop.discard(pid)  # dihentikan saat antre lalu diminta lagi
                    return True
                return False  # sudah antre / sedang berjalan
            self.cleaning[pid] = -1
            self.cleaning_stop.discard(pid)
            self.tasks.put(("delete_projects", pid))
            return True

    def stop_delete_projects(self, pid=None):
        with self.store.lock:
            ids = [pid] if pid else list(self.cleaning)
            for i in ids:
                if i in self.cleaning:
                    self.cleaning_stop.add(i)
            return len(ids)

    def queue_redownload(self, jid, pid):
        """Antrekan 'Unduh ulang': ambil video yang sudah jadi di Flow tanpa generate (tanpa kredit)."""
        with self.store.lock:
            if jid in self.pending_redownloads or not self.store.get_job(jid):
                return False
            ticket = object()
            self.store.update_job(jid, status="downloading", step="Menunggu akun untuk unduh ulang", error=None,
                                  finished=None)
            self.pending_redownloads[jid] = ticket
            self.tasks.put(("redownload", pid, jid, ticket))
            return True

    def busy(self):
        """Ada yang dikerjakan: video/gambar berjalan, jendela login, ATAU tugas yang masih antre (cek kredit,
        unduh ulang, hapus project Flow). Dipakai juga untuk menutup aplikasi otomatis & memasang update."""
        with self.store.lock:
            return bool(self.running or self.login_profiles() or self.pending_checks or self.cleaning
                        or self.pending_redownloads or not self.tasks.empty())

    def login_profiles(self):
        with self.store.lock:
            return (set(self.watch_logins) | self.starting_logins | self.finishing_logins | self.auto_checking
                    | {p["id"] for p in self.store.profiles if chrome.login_running(p["id"])})

    def _waiting_for_login(self, logins, tried):
        return any(p["enabled"] and p["id"] in logins and p["id"] not in tried for p in self.store.profiles)

    def port_for(self, slot):
        return int(self.get_cfg().get("cdp_port", 9333)) + slot

    # ------------------------------------------------------------ loop
    def _watch_loop(self):
        while True:
            try:
                self._watch_login_windows()
                self._daily_reset()
            except Exception:
                pass
            time.sleep(1)

    def last_reset_boundary(self, now=None):
        """Waktu reset kredit terakhir yang sudah lewat (default setiap hari jam 01:00 waktu komputer)."""
        try:   # config.json bisa diedit manual → nilai rusak tidak boleh membuat /api/state error
            hh, mm = (int(x) for x in str(self.get_cfg().get("credit_reset_time") or "01:00").split(":"))
            if not (0 <= hh < 24 and 0 <= mm < 60):
                raise ValueError
        except (ValueError, TypeError):
            hh, mm = 1, 0
        now = datetime.now() if now is None else now
        b = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if now < b:
            b -= timedelta(days=1)
        return b

    def next_reset(self):
        return self.last_reset_boundary() + timedelta(days=1)

    def _reset_due(self):
        """Akun yang jadwal reset dari Flow-nya (mis. 'Direset pada 25 Nov pukul 22.44') sudah lewat — termasuk akun
        yang tidak 'habis' tapi sisa kreditnya kurang untuk video 720p (mis. sisa 20 dari 50): tanpa ini akun itu
        tidak pernah dipilih lagi untuk video 30 kredit."""
        out = []
        now = time.time()
        for p in self.store.profiles:
            if p.get("reset_at") and now >= p["reset_at"]:
                self.store.update_profile(p["id"], depleted=False, credits=None, reset_at=None)
                out.append(p["name"])
        return out

    def _daily_reset(self):
        boundary = self.last_reset_boundary().timestamp()
        meta = self.store.meta
        if meta.get("last_credit_reset", 0) >= boundary:
            with self.store.lock:   # reset-depleted bisa mengosongkan reset_at bersamaan
                due = self._reset_due()
            if due:
                self.store.log(f"Reset kredit: {', '.join(due)} aktif lagi.", "success")
            return
        with self.store.lock:
            changed = self._daily_reset_locked(boundary)
        if changed:
            self.store.log(f"Reset kredit: {', '.join(changed)} aktif lagi.", "success")

    def _daily_reset_locked(self, boundary):
        meta = self.store.meta
        changed = self._reset_due()
        for p in self.store.profiles:
            # Akun 'habis' / sisa kredit sebagian tanpa jadwal reset dari Flow: pakai jam reset harian (default 01:00).
            # Kredit dikosongkan (= belum diketahui) supaya dicek ulang saat akun dipakai.
            if ((p.get("depleted") or p.get("credits") is not None) and not p.get("reset_at")
                    and (p.get("last_checked") or 0) < boundary):
                self.store.update_profile(p["id"], depleted=False, credits=None)
                changed.append(p["name"])
        meta["last_credit_reset"] = time.time()
        self.store.save_meta()
        return changed

    def rest_until(self):
        """Waktu (epoch) jeda aman berakhir, atau None. Panggil kapan saja. Jeda yang sedang berjalan langsung
        berhenti kalau Jeda aman dimatikan (batch_size 0) atau lama istirahatnya diperkecil."""
        batch = self.store.meta.get("batch") or {}
        until = batch.get("rest_until") or 0
        if until <= time.time():
            return None
        cfg = self.get_cfg()
        try:
            size, rest = int(cfg.get("batch_size") or 0), int(cfg.get("batch_rest_min") or 15)
        except (TypeError, ValueError):
            return None
        if size <= 0:
            return None
        start = batch.get("rest_start") or (until - rest * 60)
        end = min(until, start + max(1, rest) * 60)
        return end if end > time.time() else None   # menit diperkecil & sudah lewat → jeda selesai

    def stop_rest(self):
        """Akhiri jeda aman sekarang (tombol "Lanjut sekarang" / Jeda aman dimatikan)."""
        with self.store.lock:
            batch = self.store.meta.get("batch")
            if batch:
                batch.update(count=0, rest_until=0, rest_start=0)
                self.store.save_meta()

    def _count_batch(self):
        """Jeda aman (Pengaturan "batch_size" & "batch_rest_min"): setelah N video/gambar dimulai, antrean
        istirahat M menit (video yang sedang berjalan tetap diselesaikan) supaya proyek panjang tidak membuat
        ratusan generate beruntun dari satu IP. Dihitung saat generate BENAR-BENAR dimulai (klik Generate video /
        gambar selesai dibuat), bukan saat job diambil: pindah akun, menunggu login, atau kredit kurang tidak
        dihitung."""
        with self.store.lock:
            self._count_batch_locked()

    def _count_batch_locked(self):
        cfg = self.get_cfg()
        try:
            size, rest = int(cfg.get("batch_size") or 0), int(cfg.get("batch_rest_min") or 15)
        except (TypeError, ValueError):
            return
        if size <= 0:
            return
        batch = self.store.meta.setdefault("batch", {})
        batch["count"] = int(batch.get("count") or 0) + 1
        if batch["count"] >= size:
            t = time.time()
            batch.update(count=0, rest_start=t, rest_until=t + max(1, rest) * 60)
            self.store.log(f"Jeda aman: {size} generate sudah dimulai → antrean istirahat {rest} menit, lalu lanjut "
                           "otomatis.", "warn")
        self.store.save_meta()

    def _claim(self, slot):
        """Ambil 1 tugas/job + kunci akunnya secara atomik supaya 2 slot tidak memakai akun yang sama."""
        with self.claim_lock, self.store.lock:
            if self.pause_dispatch.is_set():
                return None
            logins = self.login_profiles()
            # 1) cek kredit atau unduh ulang
            try:
                item = self.tasks.get_nowait()
            except queue.Empty:
                item = None
            if item is not None:
                kind, pid, *details = item
                jid = f"task:{pid}"
                if kind == "redownload":
                    jid, ticket = details
                    if self.pending_redownloads.get(jid) is not ticket:
                        item = None  # sudah dibatalkan saat menunggu
                elif kind == "delete_projects" and pid in self.cleaning_stop:
                    self.cleaning.pop(pid, None)  # dihentikan saat masih antre
                    self.cleaning_stop.discard(pid)
                    prof = self.store.get_profile(pid)
                    self.store.log(f"Hapus project '{prof['name'] if prof else pid}' dibatalkan sebelum dimulai.", "warn")
                    item = None
                if item is not None:
                    if pid in self.busy_profiles or pid in logins:
                        self.tasks.put(item)
                    else:
                        self.pending_redownloads.pop(jid, None)
                        self.busy_profiles[pid] = slot
                        self.running[slot] = jid
                        return ("task", pid, item)
            # 2) job video (dilewati selama jeda aman: istirahat setelah N video, lihat _count_batch)
            if self.rest_until():
                return None
            # 3) thumbnail tab Publikasi (gambar Flow, juga ikut jeda aman)
            claimed = self._claim_thumbnail(slot, logins)
            if claimed:
                return claimed
            queued = sorted((j for j in self.store.jobs if j["status"] == "queued"), key=lambda j: j["created"])
            for job in queued:
                jid = job["id"]
                if self.job_active(jid):
                    continue
                if job.get("image_status") == "review":
                    continue  # menunggu pengguna menyetujui gambar
                if self._refs_blocked(job):
                    continue  # schema 2.0: gambar referensi sedang dibuat job lain / gagal
                if job.get("image_status") == "pending":
                    claimed = self._claim_image(job, slot, logins)
                    if claimed:
                        self._claim_refs(job)
                        return claimed
                    continue
                cost = self.cost_for(job["model"], job.get("duration"), job.get("quality"))
                tried = set(job.get("tried_profiles") or [])
                img_lim = self._image_limited_for(job)
                free = self.store.pick_profile(cost, exclude=tried | set(self.busy_profiles) | logins | img_lim,
                                               skip_rejected=self.skip_rejected())
                if free:
                    self.busy_profiles[free["id"]] = slot
                    self.running[slot] = jid
                    self.store.update_job(jid, status="opening", step=f"Menyiapkan ({free['name']})")
                    self._claim_refs(job)
                    return ("job", free["id"], job)
                if self._waiting_for_login(logins, tried):
                    if job["step"] != "Menunggu login akun Flow":
                        self.store.update_job(jid, step="Menunggu login akun Flow")
                    continue
                if (img_lim and self.store.pick_profile(cost, exclude=tried, skip_rejected=self.skip_rejected())
                        and not self.store.pick_profile(cost, exclude=tried | img_lim, skip_rejected=self.skip_rejected())):
                    # Semua akun yang kreditnya cukup sudah habis jatah gambar hariannya, padahal scene ini masih
                    # harus membuat gambar referensi/master. Tetap antre (lanjut sendiri setelah reset harian), tapi
                    # dengan keterangan jelas, bukan diam di "Menunggu antrean".
                    step = f"Menunggu jatah gambar harian (reset {self.next_reset():%H:%M}) atau tambah akun"
                    if job["step"] != step:
                        self.store.update_job(jid, step=step)
                    continue
                if not self.store.pick_profile(cost, exclude=tried, skip_rejected=self.skip_rejected()):
                    if self._only_rejected_left(cost, tried):
                        if job["step"] != WAIT_REJECTED:
                            self.store.update_job(jid, step=WAIT_REJECTED)
                        continue
                    # Tidak ada akun sama sekali (bukan sekadar sedang sibuk)
                    self.store.update_job(jid, status="failed", step="Tidak ada akun", finished=time.time(),
                                          error="Tidak ada akun Flow aktif yang kreditnya cukup. Tambah akun atau isi ulang kredit.")
                    self.store.log("Tidak ada akun Flow aktif dengan kredit cukup untuk video ini.", "error", jid)
                    break
                # Jika akun job ini masih sibuk, slot tetap bisa mengerjakan job berikutnya.
        return None

    # ------------------------------------------------------------ tahap gambar (Nano Banana di Flow)
    def image_quota(self, prof):
        """(terpakai, batas) gambar akun ini sejak reset harian terakhir."""
        limit = int(self.get_cfg().get("image_daily_limit") or IMAGE_DAILY_LIMIT)
        if prof.get("images_day") != self.last_reset_boundary().timestamp():
            return 0, limit
        if prof.get("image_limited"):
            return limit, limit
        return int(prof.get("images_used") or 0), limit

    def _count_image(self, pid, n=1):
        with self.store.lock:
            prof = self.store.get_profile(pid)
            if not prof:
                return
            day = self.last_reset_boundary().timestamp()
            used = (int(prof.get("images_used") or 0) if prof.get("images_day") == day else 0) + n
            self.store.update_profile(pid, images_day=day, images_used=used,
                                      image_limited=prof.get("image_limited") if prof.get("images_day") == day else False)
            self._count_batch_locked()

    def skip_rejected(self):
        """Akun yang sudah ditolak Flow tidak dipakai lagi sampai hitungannya dinolkan (Pengaturan, bawaan aktif)."""
        return bool(self.get_cfg().get("skip_rejected_accounts", True))

    def _only_rejected_left(self, cost, tried):
        """Masih ada akun yang bisa dipakai, tapi semuanya sedang 'diistirahatkan' karena pernah ditolak Flow."""
        return self.skip_rejected() and bool(self.store.pick_profile(cost, exclude=tried))

    # ------------------------------------------------------------------ referensi schema 2.0
    def _project_refs(self, job):
        return (self.store.meta.get("image_refs") or {}).get(job.get("project_id")) or {}

    def _ref_ok(self, info):
        return bool(info and info.get("status") == "done" and info.get("file")
                    and (self.store.dir / "uploads" / info["file"]).is_file())

    def _image_limited_for(self, job):
        """Akun yang jatah gambar hariannya habis — dilewati HANYA untuk job schema 2.0 yang masih harus membuat
        gambar referensi/master dari prompt di tahap video (job video biasa tetap boleh memakainya).
        Panggil di dalam store.lock."""
        if job.get("schema") != "2.0":
            return set()
        refs = self._project_refs(job)
        needs = any((refs.get(rid) or {}).get("status") in ("pending", "running") and (refs.get(rid) or {}).get("prompt")
                    and (refs.get(rid) or {}).get("owner") in (None, job["id"]) for rid in job.get("ref_ids") or [])
        master = self._v2_master(job)
        needs = needs or (master is not None and master.get("status") in ("pending", "running")
                          and master.get("owner") in (None, job["id"]))
        if not needs:
            return set()
        return {p["id"] for p in self.store.profiles if (lambda q: q[0] >= q[1])(self.image_quota(p))}

    def _v2_master(self, job):
        """Master dari master_prompt untuk scene schema 2.0 di TAHAP VIDEO (attach_master). Scene dengan tahap
        gambar membuat master di _process_image; scene tanpa gambar scene membuatnya sendiri di sini."""
        if job.get("schema") != "2.0" or not job.get("attach_master") or job.get("image_status") == "pending":
            return None
        master = (self.store.meta.get("image_masters") or {}).get(job.get("project_id"))
        return master if isinstance(master, dict) and master.get("prompt") else None

    def _refs_blocked(self, job):
        """True kalau job 2.0 belum boleh jalan: referensinya sedang dibuat job lain (menunggu) atau gagal (job
        digagalkan dengan pesan jelas). Referensi yang belum dibuat akan dibuat oleh job ini sendiri."""
        if job.get("schema") != "2.0":
            return False
        master = self._v2_master(job)
        if master is not None:
            if master.get("status") == "failed":
                self.store.update_job(job["id"], status="failed", step="Gambar master gagal", finished=time.time(),
                                      error=f"Gambar master gagal dibuat: {master.get('error') or 'coba lagi'}. "
                                            "Klik 'Generate ulang' untuk mencoba lagi.")
                return True
            if master.get("status") == "running" and master.get("owner") != job["id"]:
                if job.get("step") != "Menunggu gambar master":
                    self.store.update_job(job["id"], step="Menunggu gambar master")
                return True
            if master.get("status") == "done" and not self._master_file_ok(master):
                master.update(status="pending", file=None)   # file hilang → buat ulang dari prompt
                self.store.save_meta()
        refs = self._project_refs(job)
        for rid in job.get("ref_ids") or []:
            info = refs.get(rid)
            if info is None:
                self.store.update_job(job["id"], status="failed", step="Referensi tidak ada", finished=time.time(),
                                      error=f"Gambar referensi '{rid}' tidak ditemukan. Impor ulang ZIP proyek ini.")
                return True
            if info.get("status") == "done" and not self._ref_ok(info):
                if info.get("prompt"):
                    info.update(status="pending", file=None)  # file hilang → buat ulang dari prompt
                    self.store.save_meta()
                else:
                    self.store.update_job(job["id"], status="failed", step="Referensi tidak ada",
                                          finished=time.time(),
                                          error=f"File gambar referensi '{rid}' dari ZIP tidak ditemukan. "
                                                "Impor ulang ZIP proyek ini.")
                    return True
            if info.get("status") == "failed":
                self.store.update_job(job["id"], status="failed", step="Gambar referensi gagal", finished=time.time(),
                                      error=f"Gambar referensi '{rid}' gagal dibuat: {info.get('error') or 'coba lagi'}. "
                                            "Klik 'Generate ulang' untuk mencoba lagi.")
                return True
            if info.get("status") == "running" and info.get("owner") != job["id"]:
                if job.get("step") != "Menunggu gambar referensi":
                    self.store.update_job(job["id"], step="Menunggu gambar referensi")
                return True
        return False

    def _claim_refs(self, job):
        """Referensi yang belum dibuat dikunci untuk job ini (dipanggil di dalam store.lock saat klaim)."""
        if job.get("schema") != "2.0":
            return
        refs, changed = self._project_refs(job), False
        for rid in job.get("ref_ids") or []:
            info = refs.get(rid)
            if info and info.get("status") == "pending" and info.get("prompt"):
                info.update(status="running", owner=job["id"])
                changed = True
        master = self._v2_master(job)
        if master is not None and master.get("status") == "pending":
            master.update(status="running", owner=job["id"])
            changed = True
        if changed:
            self.store.save_meta()

    def _release_refs(self, job):
        """Referensi/master yang dikunci job ini tapi belum jadi dikembalikan ke antrean (mis. akun ditolak/dibatalkan).
        Master schema 1.0 (tahap gambar) juga dilepas di sini."""
        with self.store.lock:
            refs, changed = (self._project_refs(job) if job.get("schema") == "2.0" else {}), False
            for info in refs.values():
                if info.get("status") == "running" and info.get("owner") == job["id"]:
                    info.update(status="pending", owner=None)
                    changed = True
            master = (self.store.meta.get("image_masters") or {}).get(job.get("project_id"))
            if isinstance(master, dict) and master.get("status") == "running" and master.get("owner") == job["id"]:
                master.update(status="pending", owner=None)
                changed = True
            if changed:
                self.store.save_meta()

    def _ensure_refs(self, job, make):
        """Buat gambar referensi (dari prompt) yang dikunci job ini. make(prompt, dest, label) membuat 1 gambar."""
        if job.get("schema") != "2.0":
            return
        S = self.store
        refs = self._project_refs(job)
        with S.lock:
            library = S.meta.setdefault("ref_library", {})
        mine = [rid for rid in job.get("ref_ids") or []
                if (refs.get(rid) or {}).get("status") == "running" and refs[rid].get("owner") == job["id"]]
        for n, rid in enumerate(mine, 1):
            info = refs[rid]
            name = f"zr{uuid.uuid4().hex[:10]}_{re.sub(r'[^A-Za-z0-9_-]', '_', rid)[:30]}.png"  # bagian unik di depan
            try:
                make(info["prompt"], S.dir / "uploads" / name, f"Membuat gambar referensi '{rid}' ({n}/{len(mine)})")
            except FlowRejected as e:
                if e.kind not in ("unusual", "busy"):  # prompt referensi ditolak kebijakan → jangan dicoba terus
                    with S.lock:
                        info.update(status="failed", owner=None, error=e.reason)
                        S.save_meta()
                    raise FlowRejected(e.kind, f"Gambar referensi '{rid}': {e.reason}", e.text) from None
                raise
            with S.lock:
                info.update(status="done", file=name, owner=None, error=None)
                if info.get("library"):
                    library[info["library"]] = name
                S.save_meta()
            S.log(f"Gambar referensi '{rid}' jadi dan dipakai untuk semua scene yang memakainya.", "success", job["id"])
        master = self._v2_master(job)
        if master is not None and master.get("status") == "running" and master.get("owner") == job["id"]:
            name = f"zipmasterimg_{uuid.uuid4().hex[:12]}.png"
            try:
                make(master["prompt"], S.dir / "uploads" / name, "Membuat gambar master")
            except FlowRejected as e:
                if e.kind not in ("unusual", "busy"):
                    with S.lock:
                        master.update(status="failed", owner=None, error=e.reason)
                        S.save_meta()
                    raise FlowRejected(e.kind, f"Gambar master: {e.reason}", e.text) from None
                raise
            with S.lock:
                master.update(status="done", file=name, owner=None, error=None)
                S.save_meta()
            S.log("Gambar master selesai dan dipakai untuk semua scene.", "success", job["id"])

    def _ref_files(self, job):
        refs = self._project_refs(job)
        return [refs[rid]["file"] for rid in job.get("ref_ids") or [] if self._ref_ok(refs.get(rid))]

    def _v2_video_images(self, job):
        """Lampiran video schema 2.0: referensi scene (urutan manifest) + gambar scene (kalau ada) + master (opsional)."""
        if job.get("mode") == "frames":
            return [job["storyboard_image"]] if job.get("storyboard_image") else []
        if job.get("mode") != "ingredients":
            return []
        images = self._ref_files(job)
        if job.get("scene_image") != "none" and job.get("storyboard_image"):
            images.append(job["storyboard_image"])
        if job.get("attach_master"):
            # master proyek terbaru (bisa baru dibuat ulang) lebih dulu; nama master lama di daftar gambar kartu hanya
            # cadangan — keduanya wajib masih ada di disk
            uploads = self.store.dir / "uploads"
            current = ((self.store.meta.get("image_masters") or {}).get(job.get("project_id")) or {}).get("file")
            old = self._zip_master(job)
            master = next((n for n in (current, old) if n and (uploads / n).is_file()), None)
            if old and old != master and old in images:
                images.remove(old)
            if master and master not in images:
                images.append(master)
        return images

    def _pick_image_profile(self, job, exclude, skip_rejected=None):
        """Akun untuk gambar: login, aktif, masih punya jatah gambar hari ini. Satu akun mengerjakan maks.
        'Gambar per akun' scene di proyek yang sama (bawaan 4), baru pindah ke akun berikutnya."""
        per_account = max(1, int(self.get_cfg().get("images_per_account") or IMAGES_PER_ACCOUNT))
        project = job.get("project_id")
        usage = {}
        for j in self.store.jobs:
            if project and j.get("project_id") == project and j.get("image_profile_id") and j["id"] != job["id"]:
                usage[j["image_profile_id"]] = usage.get(j["image_profile_id"], 0) + 1
        if skip_rejected is None:
            skip_rejected = self.skip_rejected()
        best = None
        for order, p in enumerate(self.store.profiles):
            if not p["enabled"] or p.get("logged_in") is False or p["id"] in exclude:
                continue
            if skip_rejected and int(p.get("flow_rejects") or 0) > 0:
                continue
            used, limit = self.image_quota(p)
            if used >= limit:
                continue
            n = usage.get(p["id"], 0)
            key = (n >= per_account, n if n >= per_account else -n, order)
            if best is None or key < best[0]:
                best = (key, p)
        return best[1] if best else None

    def _claim_image(self, job, slot, logins):
        jid = job["id"]
        master = (self.store.meta.get("image_masters") or {}).get(job.get("project_id")) if job.get("image_master") else None
        if master and master.get("status") == "running":
            if job.get("step") != "Menunggu gambar master":
                self.store.update_job(jid, step="Menunggu gambar master")
            return None
        if master and master.get("status") == "failed":
            self.store.update_job(jid, status="failed", step="Gambar master gagal", finished=time.time(),
                                  error=f"Gambar master gagal dibuat: {master.get('error') or 'coba lagi'}. "
                                        "Klik 'Buat ulang gambar' untuk mencoba lagi.")
            return None
        if master and not master.get("prompt") and not self._master_file_ok(master):
            # master dari file ZIP hilang: jangan membuat gambar scene tanpa master
            self.store.update_job(jid, status="failed", step="Gambar master tidak ada", finished=time.time(),
                                  error="File gambar master dari ZIP tidak ditemukan. "
                                        "Impor ulang ZIP proyek ini supaya gambar scene memakai master.")
            return None
        if master and master.get("prompt") and master.get("status") == "done" and not self._master_file_ok(master):
            master.update(status="pending", file=None)   # file master hilang → buat ulang SEKALI (dikunci "running")
            self.store.save_meta()
        tried = set(job.get("image_tried") or [])
        free = self._pick_image_profile(job, tried | set(self.busy_profiles) | logins)
        if free:
            if master and master.get("status") == "pending":
                master.update(status="running", owner=jid)   # owner: dilepas _release_refs kalau job berhenti
                self.store.save_meta()
            self.busy_profiles[free["id"]] = slot
            self.running[slot] = jid
            self.store.update_job(jid, status="opening", step=f"Membuat gambar ({free['name']})")
            return ("image", free["id"], job)
        if (not self._pick_image_profile(job, tried) and self.skip_rejected()
                and self._pick_image_profile(job, tried, skip_rejected=False)):
            if job.get("step") != WAIT_REJECTED:
                self.store.update_job(jid, step=WAIT_REJECTED)
            return None
        if not self._pick_image_profile(job, tried) and not self._waiting_for_login(logins, tried):
            if job.get("image_rejects"):
                msg = ("Flow menolak pembuatan gambar di semua akun yang dicoba (aktivitas tidak biasa atau server "
                       "sibuk). Kurangi 'Generate bersamaan' di Pengaturan, tunggu beberapa menit, lalu klik "
                       "'Buat ulang gambar'.")
                self.store.update_job(jid, status="failed", step="Gambar ditolak Flow", finished=time.time(), error=msg)
                self.store.log(msg, "error", jid)
                return None
            self.store.update_job(jid, status="failed", step="Batas gambar habis", finished=time.time(),
                                  error="Semua akun Flow sudah mencapai batas gambar harian atau belum login. "
                                        "Tunggu reset harian atau tambah akun, lalu klik 'Buat ulang gambar'.")
            self.store.log("Tidak ada akun dengan jatah gambar tersisa.", "error", jid)
        return None

    def _process_image(self, job, pid, slot):
        """Buat gambar scene (dan gambar master kalau belum ada) di akun yang sudah dikunci."""
        jid = job["id"]
        S = self.store
        cfg = self.get_cfg()
        prof = S.get_profile(pid)
        project = job.get("project_id")
        with S.lock:
            masters = S.meta.setdefault("image_masters", {})
        master = masters.get(project) if job.get("image_master") else None
        tried = set(job.get("image_tried") or []) | {pid}
        sess = None
        runner = None
        making_master = False   # True hanya selama gambar master dibuat (lihat _image_failed)
        try:
            # di dalam try: kalau akun sudah dihapus / error lain, master yang dikunci "running" ikut dilepas
            if not prof:
                raise RuntimeError("Akun Flow untuk gambar ini sudah dihapus.")
            S.update_job(jid, image_profile_id=pid, image_profile_name=prof["name"], image_tried=list(tried),
                         started=time.time(), error=None, slot=slot + 1, status="preparing")
            if self._is_cancelled(jid):
                raise Cancelled()
            uploads = S.dir / "uploads"
            uploads.mkdir(parents=True, exist_ok=True)
            runner = None
            if not cfg.get("demo_mode"):
                if pid in self.login_profiles():
                    raise LoginOpen()
                S.log(f"Membuka Chrome profil '{prof['name']}' untuk gambar", job_id=jid, profile=prof["name"])
                sess = chrome.ChromeSession(cfg, S.profile_dir(prof), S.log, self.port_for(slot))
                runner = FlowRunner(sess.page, cfg, lambda m, lvl="info": S.log(m, lvl, jid, prof["name"]),
                                    lambda: self._is_cancelled(jid))
                runner.open_flow()

            def make(prompt, refs, dest, label):
                S.update_job(jid, step=f"{label} ({prof['name']})", status="generating")
                S.log(f"{label}: {len(refs)} gambar dilampirkan"
                      + (f" ({', '.join(_ref_label(p.name) for p in refs)})" if refs else ""), job_id=jid)
                if runner is None:  # mode demo: gambar contoh, tanpa Chrome
                    time.sleep(1.5)
                    import shutil
                    from .paths import STATIC_DIR
                    shutil.copyfile(STATIC_DIR / "icon.png", dest)
                else:
                    runner.generate_image(prompt, refs, job["orientation"], dest,
                                          int(cfg.get("image_timeout_sec", 300)))
                self._count_image(pid)

            self._ensure_refs(job, lambda prompt, dest, label: make(prompt, [], dest, label))
            master_file = None
            if master is not None:
                if master.get("status") == "done" and self._master_file_ok(master):
                    master_file = master["file"]
                elif not master.get("prompt"):
                    raise RuntimeError("File gambar master dari ZIP tidak ditemukan. Impor ulang ZIP proyek ini.")
                else:
                    name = f"zipmasterimg_{uuid.uuid4().hex[:12]}.png"
                    # foto wajah & produk asli dari ZIP (skill Affiliator TikTok) → wajah/produk sesuai foto
                    photos = [uploads / n for n in (master.get("refs") or []) if (uploads / n).is_file()]
                    making_master = True
                    # semua foto wajah & produk (dulu dipotong 3 → product_02 dst. tidak ikut), maks. max_video_inputs
                    make(master["prompt"], photos[:import_max_inputs(cfg)], uploads / name, "Membuat gambar master")
                    making_master = False
                    with S.lock:
                        master.update(status="done", file=name, error=None)
                        S.save_meta()
                    S.log("Gambar master selesai dan dipakai untuk semua scene.", "success", jid, prof["name"])
                    master_file = name
            name = f"zipimg_{jid}_{uuid.uuid4().hex[:6]}.png"
            if job.get("schema") == "2.0":
                # gambar scene dibuat dari referensi scene itu (urutan manifest), master hanya kalau attach_master
                refs = [uploads / n for n in self._ref_files(job)] + ([uploads / master_file] if master_file else [])
            else:
                refs = [uploads / master_file] if master_file else []
                # + foto asli (wajah dulu, lalu produk) kalau ada
                refs += [uploads / n for n in (job.get("ref_photos") or []) if (uploads / n).is_file()]
            make(job["image_prompt"], refs[:import_max_inputs(cfg)], uploads / name, "Membuat gambar scene")
            with S.lock:
                cur = S.get_job(jid) or {}
                if cur.get("status") == "cancelled" or self._is_cancelled(jid):
                    raise Cancelled()
                history = [h for h in (cur.get("image_history") or []) if h != name]
                if cur.get("image_file"):
                    history = [cur["image_file"], *history][:5]
                if cur.get("schema") == "2.0":
                    images = self._v2_video_images({**cur, "storyboard_image": name})
                elif job["mode"] == "ingredients":
                    images = [n for n in (master_file or self._zip_master(cur), name) if n]
                    images = (images + list(cur.get("ref_photos") or [])[:1])[:3]   # + foto wajah model
                elif job["mode"] == "frames":
                    images = [name]
                else:
                    images = []
                review = bool(cfg.get("review_images"))
                S.update_job(jid, image_file=name, image_history=history, images=images, storyboard_image=name,
                             custom_images=False,  # gambar scene baru → lampiran disusun otomatis lagi
                             image_status="review" if review else "done", status="queued", tried_profiles=[],
                             step="Menunggu persetujuan gambar" if review else "Gambar jadi · menunggu video",
                             image_tried=[], image_rejects={}, error=None, closed_tries=None)
            S.log(f"Gambar scene jadi ({prof['name']}).", "success", jid, prof["name"])
            self._note_flow(pid, ok=True)
        except ImageLimit as e:
            S.update_profile(pid, images_day=self.last_reset_boundary().timestamp(), image_limited=True)
            S.log(f"'{prof['name']}': {e} → pindah akun.", "warn", jid, prof["name"])
            self._image_retry(job, master, tried, "Batas gambar akun habis · pindah akun")
        except NotLoggedIn:
            S.update_profile(pid, logged_in=False, last_checked=time.time())
            S.log(f"Akun '{prof['name']}' belum login → gambar dipindah ke akun lain.", "warn", jid, prof["name"])
            self._image_retry(job, master, tried, "Akun belum login · pindah akun")
        except LoginOpen:
            self._image_retry(job, master, tried - {pid}, "Akun sedang login ulang · menunggu akun bebas")
        except Cancelled:
            self._reset_master(master)
            self._finish_cancelled(jid)
        except FlowRejected as e:
            self._save_shot(jid, runner, sess)  # diambil sebelum project dihapus (runner.last_shot)
            self._log_flow_text(jid, prof, e)
            if e.kind in ("unusual", "busy"):
                self._image_rejected(job, master, tried, prof, e)
            else:
                self._image_failed(job, master, e.reason, master_failed=making_master)
        except Exception as e:
            n = int((S.get_job(jid) or {}).get("closed_tries") or 0) + 1
            if _browser_closed(e) and not self._is_cancelled(jid) and n <= MAX_CLOSED_RETRIES:
                S.update_job(jid, closed_tries=n)
                S.log(f"Jendela Chrome '{prof['name']}' tertutup saat membuat gambar → diulang otomatis "
                      f"({n}/{MAX_CLOSED_RETRIES}).", "warn", jid, prof["name"])
                self._image_retry(job, master, tried - {pid}, "Chrome tertutup · diulang")
                return
            if sess:
                try:
                    shot = f"error_{jid}.png"
                    sess.page.screenshot(path=str(S.dir / "screenshots" / shot))
                    S.update_job(jid, screenshot=shot)
                except Exception:
                    pass
            if _browser_closed(e):
                e = RuntimeError("Jendela Chrome akun ini tertutup saat membuat gambar. Jangan tutup jendela Chrome "
                                 "yang dibuka aplikasi, atau nyalakan 'Chrome tersembunyi' di Pengaturan.")
            self._image_failed(job, master, str(e), master_failed=making_master)
        finally:
            self._release_refs(job)
            if sess:
                sess.close() if cfg.get("close_chrome_after", True) else sess.detach()

    def _zip_master(self, job):
        """Master dari file ZIP (mode ingredients) yang sudah ada di daftar gambar lama."""
        for name in job.get("images") or []:
            if str(name).startswith("zipmaster"):
                return name
        return None

    def _master_file_ok(self, master):
        return bool(master.get("file")) and (self.store.dir / "uploads" / master["file"]).is_file()

    def _reset_master(self, master):
        with self.store.lock:
            if master is not None and master.get("status") == "running":
                master.update(status="pending", owner=None)
                self.store.save_meta()

    def _note_flow(self, pid, ok):
        """Hitungan per akun untuk rangkuman di halaman Akun: berapa kali Flow menolak (aktivitas tidak biasa /
        server sibuk) dan berapa kali berhasil sejak hitungan terakhir direset (direset otomatis saat login ulang)."""
        S = self.store
        with S.lock:
            p = S.get_profile(pid)
            if not p:
                return
            if ok:
                S.update_profile(pid, flow_ok=int(p.get("flow_ok") or 0) + 1)
            else:
                n = int(p.get("flow_rejects") or 0) + 1
                S.update_profile(pid, flow_rejects=n, flow_reject_last=time.time())
                if n == 1 and self.skip_rejected():
                    S.log(f"'{p['name']}' ditolak Flow → tidak dipakai lagi sampai hitungannya dinolkan "
                          f"(halaman Akun → Nolkan, atau Login ulang).", "warn", profile=p["name"])

    def _image_rejected(self, job, master, tried, prof, e, sess=None):
        """Flow menolak membuat gambar (aktivitas tidak biasa / server sibuk). Dulu job diulang langsung di akun
        yang sama tanpa batas dan tanpa log, sehingga scene yang sama berputar terus. Sekarang dicatat di log dan
        langsung pindah ke akun berikutnya; kalau semua akun sudah menolak, scene gagal dengan pesan jelas."""
        jid, pid, S = job["id"], prof["id"], self.store
        self._note_flow(pid, ok=False)
        rejects = dict((S.get_job(jid) or job).get("image_rejects") or {})
        rejects[pid] = rejects.get(pid, 0) + 1
        reason = e.reason.split(" Video diulang")[0]  # pesan Flow untuk video → kalimat pertamanya saja
        S.log(f"Gambar ditolak Flow di '{prof['name']}': {reason} → pindah ke akun berikutnya.", "warn", jid, prof["name"])
        if sess:
            try:
                shot = f"error_{jid}.png"
                sess.page.screenshot(path=str(S.dir / "screenshots" / shot))
                S.update_job(jid, screenshot=shot)
            except Exception:
                pass
        self._reset_master(master)
        self._finish_job(jid, status="queued", step="Ditolak Flow · pindah akun", image_status="pending",
                         image_tried=list(set(tried) | {pid}), image_rejects=rejects, error=reason)

    def _save_shot(self, jid, runner=None, sess=None):
        """Screenshot penolakan Flow untuk job ini. Utamakan yang diambil runner SEBELUM project dihapus;
        kalau tidak ada, ambil halaman sekarang. Selalu menimpa screenshot lama supaya cocok dengan pesannya."""
        shot = f"error_{jid}.png"
        path = self.store.dir / "screenshots" / shot
        try:
            png = getattr(runner, "last_shot", None)
            if png:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(png)
            elif sess:
                sess.page.screenshot(path=str(path))
            else:
                return None
            self.store.update_job(jid, screenshot=shot)
            return shot
        except Exception:
            return None

    def _log_flow_text(self, jid, prof, e):
        text = getattr(e, "text", "")
        if text:
            self.store.log(f"Pesan asli dari Flow: \"{text[:300]}\"", "warn", jid, prof["name"])

    def _image_retry(self, job, master, tried, step):
        self._reset_master(master)
        self._finish_job(job["id"], status="queued", step=step, image_status="pending", image_tried=list(tried))

    def _image_failed(self, job, master, reason, master_failed=True):
        """master_failed=False: yang gagal bukan pembuatan master (mis. Chrome tidak terbuka, gambar referensi
        ditolak) → master dikembalikan ke antrean, scene lain tidak ikut gagal."""
        with self.store.lock:
            if master is not None and master.get("status") == "running":
                if master_failed:
                    master.update(status="failed", error=reason, owner=None)
                    self.store.save_meta()
                else:
                    self._reset_master(master)
        if self._finish_job(job["id"], status="failed", step="Gambar gagal", error=reason, finished=time.time(),
                            image_status="pending"):
            self.store.log(f"Gambar gagal: {reason}", "error", job["id"])

    def _release_slot(self, slot):
        with self.claim_lock, self.store.lock:
            jid = self.running.pop(slot, None)
            self.cancel_ids.discard(jid)
            for k, v in list(self.busy_profiles.items()):
                if v == slot:
                    self.busy_profiles.pop(k, None)

    def _slot_loop(self, slot):
        while True:
            if slot >= self.max_parallel():
                time.sleep(2)
                continue
            claimed = None
            try:
                claimed = self._claim(slot)
                if not claimed:
                    time.sleep(1 + slot * 0.2)
                    continue
                kind, pid, job = claimed
                if kind == "image":
                    self._process_image(job, pid, slot)
                elif kind == "thumbnail":
                    self._make_thumbnail(job, pid, slot)
                elif kind == "task" and job[0] == "redownload":
                    self._redownload(job[2], pid, slot)
                elif kind == "task" and job[0] == "delete_projects":
                    try:
                        self._delete_projects(pid, slot)
                    finally:
                        with self.store.lock:
                            self.cleaning.pop(pid, None)
                            self.cleaning_stop.discard(pid)
                elif kind == "task":
                    try:
                        self._check_profile(pid, slot)
                    finally:
                        with self.store.lock:
                            self.pending_checks.discard(pid)
                            p = self.store.get_profile(pid)
                            if p and p.get("status") == "checking":
                                self.store.update_profile(pid, status="idle")
                else:
                    self._process(job, pid, slot)
            except Exception as e:  # jangan biarkan slot mati
                with self.store.lock:
                    jid = self.running.get(slot)
                    if jid and not jid.startswith("task:"):
                        job = self.store.get_job(jid)
                        if job and job["status"] in RUNNING_STATES:
                            self._finish_job(jid, status="failed", step="Gagal", error=str(e), finished=time.time())
                self.store.log(f"Kesalahan worker: {e}", "error")
                traceback.print_exc()
            finally:
                self._release_slot(slot)

    def _watch_login_windows(self):
        with self.store.lock:
            watching = tuple(self.watch_logins.items())
        for pid, proc in watching:
            with self.store.lock:
                if ((pid in self.starting_logins or pid in self.finishing_logins)
                        or self.watch_logins.get(pid) is not proc):
                    continue
                if proc.poll() is not None or chrome.login_process(pid) is not proc:
                    self.watch_logins.pop(pid, None)
                    self.auto_last.pop(pid, None)
                    self.finish_relogin(pid)   # jendela login ulang ditutup sendiri = login ulang selesai
                    prof = self.store.get_profile(pid)
                    if prof:
                        self.store.log(f"Jendela login '{prof['name']}' ditutup. Mengecek akun & kredit…",
                                       profile=prof["name"])
                        self.queue_credit_check(pid)
                    continue
            self._maybe_auto_login(pid, proc)

    def finish_relogin(self, pid):
        """Login ulang selesai (Selesai login, terdeteksi otomatis, atau jendelanya ditutup): akun dipakai lagi.
        Panggil di dalam store.lock."""
        if self.relogins.pop(pid, None) is None:
            return
        prof = self.store.get_profile(pid)
        if prof and (prof.get("flow_rejects") or prof.get("flow_ok")):
            self.store.update_profile(pid, flow_rejects=0, flow_ok=0, flow_reject_last=None, flow_relogin=time.time())
            self.store.log(f"Login ulang '{prof['name']}' selesai → hitungan 'Ditolak Flow' dinolkan.", "success",
                           profile=prof["name"])

    def _maybe_auto_login(self, pid, proc):
        """Kalau tab login sudah berada di Flow, cek (di thread terpisah) apakah sudah masuk."""
        cfg = self.get_cfg()
        if (not cfg.get("auto_detect_login", True) or self.pause_dispatch.is_set() or pid in self.auto_checking):
            return
        with self.store.lock:
            if time.time() - self.auto_last.get(pid, 0) < 4:
                return
            self.auto_last[pid] = time.time()
        urls = chrome.login_page_urls(pid, expected=proc)   # HTTP ke Chrome: di luar kunci
        with self.store.lock:
            if self.watch_logins.get(pid) is not proc:
                return   # jendela itu sudah ditutup / diganti sesi login baru → hasil lama jangan dipakai
            waiting = pid in self.relogins and not self.relogins[pid]
            if waiting and any(is_google_login_url(url) for url in urls):
                self.relogins[pid] = True   # sudah di halaman login Google → login berikutnya boleh dideteksi
        if waiting:
            return
        if (any(is_google_login_url(url) for url in urls)
                or not any(is_flow_login_url(url, cfg.get("flow_url") or "") for url in urls)):
            return
        with self.store.lock:
            if self.pause_dispatch.is_set() or self.watch_logins.get(pid) is not proc or pid in self.auto_checking:
                return
            self.auto_checking.add(pid)
            threading.Thread(target=self._auto_login_check, args=(pid, proc), daemon=True).start()

    @staticmethod
    def _login_flow_page(browser, cfg):
        pages = [page for context in browser.contexts for page in context.pages]
        if any(is_google_login_url(page.url) for page in pages):
            return None
        return next((page for page in reversed(pages)
                     if is_flow_login_url(page.url, cfg.get("flow_url") or "")), None)

    def _auto_login_check(self, pid, proc=None):
        pw = None
        closing = False
        try:
            with self.store.lock:
                prof = self.store.get_profile(pid)
                proc = proc if proc is not None else self.watch_logins.get(pid)
            cfg = self.get_cfg()
            if not prof or proc is None or not cfg.get("auto_detect_login", True):
                return
            pw, browser = chrome.attach_login(pid, expected=proc)
            if not browser:
                return
            page = self._login_flow_page(browser, cfg)
            if not page:
                return
            runner = FlowRunner(page, cfg, lambda m, lvl="info": self.store.log(m, lvl, profile=prof["name"]), lambda: False)
            if not runner.is_logged_in():
                return
            credits, reset = runner.read_account()
            if (credits is None and not runner.account.get("email")):
                return
            if self._login_flow_page(browser, cfg) is not page or not runner.is_logged_in():
                return
            cost = self.min_cost()
            fields = {"logged_in": True, "last_checked": time.time(), "status": "idle", **runner.account}
            if credits is not None:
                fields.update(credits=credits, depleted=credits < cost)
            if reset:
                fields["reset_at"] = reset
            with self.store.lock:
                if (self.pause_dispatch.is_set() or self.watch_logins.get(pid) is not proc
                        or chrome.login_process(pid) is not proc or proc.poll() is not None
                        or pid in self.starting_logins or pid in self.finishing_logins
                        or not self.get_cfg().get("auto_detect_login", True)):
                    return
                self.store.update_profile(pid, **fields)
                self.finish_relogin(pid)
                self.finishing_logins.add(pid)
                self.watch_logins.pop(pid, None)
                self.auto_last.pop(pid, None)
                closing = True
            if chrome.close_login_via_cdp(pid, browser, expected=proc):
                self.store.log(
                    f"'{prof['name']}' siap dipakai · {credits if credits is not None else '?'} kredit. Chrome ditutup otomatis.",
                    "success", profile=prof["name"],
                )
            else:
                self.store.log(f"Login '{prof['name']}' terverifikasi. Klik Selesai login untuk menutup Chrome.",
                               "warn", profile=prof["name"])
        except Exception as e:
            self.store.log(f"Deteksi login otomatis gagal: {e}", "warn")
        finally:
            if pw:
                try:
                    pw.stop()
                except Exception:
                    pass
            with self.store.lock:
                self.auto_checking.discard(pid)
                if closing:
                    self.finishing_logins.discard(pid)

    # ------------------------------------------------------------ cek kredit
    def _check_profile(self, pid, slot=0):
        prof = self.store.get_profile(pid)
        if not prof:
            return
        cfg = self.get_cfg()
        if pid in self.login_profiles():
            self.store.log(f"Tutup dulu jendela login '{prof['name']}' sebelum cek kredit.", "warn")
            return
        self.store.update_profile(pid, status="checking")
        if cfg.get("demo_mode"):
            time.sleep(2)
            credits = prof["credits"] if prof["credits"] is not None else random.choice([1000, 600, 180])
            self.store.update_profile(pid, credits=credits, logged_in=True, depleted=credits < self.min_cost(),
                                      last_checked=time.time(), status="idle")
            self.store.log(f"[Demo] Kredit '{prof['name']}': {credits}", profile=prof["name"])
            return
        sess = None
        try:
            sess = chrome.ChromeSession(cfg, self.store.profile_dir(prof), self.store.log, self.port_for(slot))
            runner = FlowRunner(sess.page, cfg, lambda m, lvl="info": self.store.log(m, lvl, profile=prof["name"]), lambda: False)
            self._read_into_profile(runner, prof, cfg)
        except Exception as e:
            self.store.update_profile(pid, status="idle")
            self.store.log(f"Gagal cek profil '{prof['name']}': {e}", "error", profile=prof["name"])
        finally:
            if sess:
                sess.close()

    def _delete_projects(self, pid, slot=0):
        """Hapus SEMUA project di Flow akun ini (beranda Flow), satu per satu."""
        prof = self.store.get_profile(pid)
        if not prof:
            return
        name = prof["name"]
        log = lambda m, lvl="info": self.store.log(m, lvl, profile=name)
        with self.store.lock:
            self.cleaning[pid] = 0

        def progress(n):
            with self.store.lock:
                self.cleaning[pid] = n
            if n % 10 == 0:
                log(f"'{name}': {n} project Flow sudah dihapus…")

        stopped = lambda: pid in self.cleaning_stop
        log(f"Menghapus semua project Flow di '{name}'…")
        if self.get_cfg().get("demo_mode"):
            for i in range(5):
                if stopped():
                    log(f"[Demo] Hapus project '{name}' dihentikan setelah {i} project.", "warn")
                    return
                time.sleep(0.6)
                progress(i + 1)
            log(f"[Demo] {5} project Flow di '{name}' dihapus.", "success")
            return
        sess = None
        deleted = 0
        try:
            sess = chrome.ChromeSession(self.get_cfg(), self.store.profile_dir(prof), self.store.log, self.port_for(slot))
            runner = FlowRunner(sess.page, self.get_cfg(), log, stopped)
            runner.open_flow()

            def count(n):
                nonlocal deleted
                deleted = n
                progress(n)

            deleted, failed = runner.delete_all_projects(progress=count)
            with self.store.lock:  # project-nya sudah tidak ada → 'Unduh ulang' dari Flow tidak mungkin lagi
                for j in self.store.jobs:
                    if (j.get("profile_id") == pid and (j.get("project_url") or j.get("flow_video_ready"))
                            and not self.job_active(j["id"])):
                        self.store.update_job(j["id"], project_url=None, flow_video_ready=False)
            extra = f", {failed} project tidak bisa dihapus" if failed else ""
            if deleted or failed:
                log(f"Selesai: {deleted} project Flow di '{name}' dihapus{extra}.", "warn" if failed else "success")
            else:
                log(f"Tidak ada project di Flow '{name}'. Sudah bersih.", "success")
        except Cancelled:
            log(f"Hapus project '{name}' dihentikan. {deleted} project sudah terhapus.", "warn")
        except Exception as e:
            log(f"Gagal menghapus project Flow '{name}' ({deleted} sudah terhapus): {e}", "error")
        finally:
            if sess:
                sess.close()

    def _read_into_profile(self, runner, prof, cfg):
        """Buka Flow di sesi yang sudah ada, baca login + kredit + jadwal reset, simpan ke profil."""
        pid = prof["id"]
        try:
            runner.open_flow()
            logged_in = True
        except FlowError as e:
            logged_in = False
            self.store.log(f"'{prof['name']}': {e}", "warn", profile=prof["name"])
        credits, reset = runner.read_account() if logged_in else (None, None)
        cost = self.min_cost()
        fields = {"logged_in": logged_in, "last_checked": time.time(), "status": "idle", **runner.account}
        if credits is not None:
            fields["credits"] = credits
            fields["depleted"] = credits < cost
        if reset:
            fields["reset_at"] = reset
        self.store.update_profile(pid, **fields)   # ganti akun Google: lihat Store.update_profile
        if credits is not None:
            self.store.log(f"'{prof['name']}' login OK · {credits} kredit", "success", profile=prof["name"])
        elif logged_in:
            self.store.log(f"'{prof['name']}' login OK, tapi kredit tidak terbaca.", "warn", profile=prof["name"])
        return logged_in, credits

    # ------------------------------------------------------------ job
    def _process(self, job, pid, slot):
        """Jalankan job di akun yang sudah dikunci. Kalau kreditnya habis, pindah ke akun lain yang bebas."""
        try:
            self._process_loop(job, pid, slot)
        finally:
            # SEMUA jalur keluar (dibatalkan, menunggu login, akun dihapus, kembali antre) melepas kunci referensi/master
            # yang belum selesai; kalau tidak, scene lain di proyek itu menunggu selamanya
            self._release_refs(job)

    def _process_loop(self, job, pid, slot):
        jid = job["id"]
        cfg = self.get_cfg()
        cost = self.cost_for(job["model"], job.get("duration"), job.get("quality"))
        tried = set(job.get("tried_profiles") or [])
        current = pid
        rejects_here = {}
        limited_here = set()   # akun yang jatah gambar hariannya habis saat job ini berjalan (bukan "gagal")
        while True:
            if self._is_cancelled(jid):
                self._finish_cancelled(jid)
                return
            if job.get("schema") == "2.0":
                # kunci referensi/master dilepas setiap selesai satu akun → ambil lagi sebelum akun berikutnya,
                # kalau tidak video dibuat TANPA gambar referensi
                with self.claim_lock, self.store.lock:
                    cur = self.store.get_job(jid) or job
                    blocked = self._refs_blocked(cur)
                    if not blocked:
                        self._claim_refs(cur)
                if blocked:
                    if (self.store.get_job(jid) or {}).get("status") != "failed":
                        self._finish_job(jid, status="queued", step="Menunggu gambar referensi",
                                         tried_profiles=list(tried))
                    return
            prof = self.store.get_profile(current)
            if not prof:
                self._finish_job(jid, status="failed", step="Tidak ada akun",
                                 error="Akun Flow untuk job ini sudah dihapus.", finished=time.time())
                return
            tried.add(current)
            self.store.update_job(jid, profile_id=prof["id"], profile_name=prof["name"], tried_profiles=list(tried),
                                  started=time.time(), error=None, steps_done=[], slot=slot + 1,
                                  project_url=None, flow_video_ready=False)
            result = self._run_on_profile(job, prof, cfg, cost, slot)
            if result == "wait_login":
                tried.discard(current)
                self._finish_job(jid, status="queued", step="Menunggu login akun Flow", tried_profiles=list(tried))
                return
            if result == "requeue":
                tried.discard(current)
                self._finish_job(jid, status="queued", step="Chrome tertutup · diulang", tried_profiles=list(tried))
                return
            if result == "retry":
                rejects = rejects_here.get(current, 0) + 1
                rejects_here[current] = rejects
                if rejects <= MAX_REJECTS:
                    self.store.log(f"Ditolak Flow → mengulang otomatis di '{prof['name']}' ({rejects}/{MAX_REJECTS}).",
                                   "warn", jid, prof["name"])
                    self.store.update_job(jid, step=f"Mengulang otomatis ({rejects}/{MAX_REJECTS})")
                    tried.discard(current)  # tetap di akun ini, belum dianggap gagal
                    continue
                self.store.log(f"'{prof['name']}' ditolak Flow setelah 2x percobaan → lanjut ke akun berikutnya.",
                               "warn", jid, prof["name"])
                result = "switch"
            if result == "image_limit":
                # Akun ini tidak gagal: hanya jatah gambar hariannya habis (_image_limited_for sudah melewatinya
                # sampai reset). Jangan dihitung "sudah dicoba", supaya kalau tidak ada akun lain job kembali antre
                # ("Menunggu jatah gambar harian") dan bukan langsung gagal "Tidak ada akun".
                tried.discard(current)
                limited_here.add(current)
                result = "switch"
            if result != "switch":
                return
            self.store.log(f"Pindah dari '{prof['name']}' ke akun berikutnya.", "warn", jid, prof["name"])
            # biaya bisa baru dipelajari dari Flow di akun tadi (learn_cost) → pakai biaya terbaru, supaya akun yang
            # kreditnya kurang untuk biaya asli tidak dibuka satu per satu
            cost = self.cost_for(job["model"], job.get("duration"), job.get("quality"))
            # lepas akun lama, ambil akun bebas berikutnya
            with self.claim_lock, self.store.lock:
                self.busy_profiles.pop(current, None)
                logins = self.login_profiles()
                skip = self.skip_rejected()
                nxt = self.store.pick_profile(cost, exclude=tried | set(self.busy_profiles) | logins | limited_here
                                              | self._image_limited_for(job), skip_rejected=skip)
                if nxt:
                    self.busy_profiles[nxt["id"]] = slot
                can_wait = (bool(self.store.pick_profile(cost, exclude=tried, skip_rejected=skip))
                            or self._waiting_for_login(logins, tried))
                only_rejected = not can_wait and self._only_rejected_left(cost, tried)
            if not nxt:
                if can_wait or only_rejected:
                    # akun lain ada tapi sedang dipakai / sedang diistirahatkan: kembali ke antrean
                    self._finish_job(jid, status="queued", step=WAIT_REJECTED if only_rejected else "Menunggu akun lain yang bebas",
                                     tried_profiles=list(tried))
                else:
                    last = (self.store.get_job(jid) or {}).get("error")
                    msg = (f"{last} Tidak ada akun lain yang bisa dipakai." if last
                           else "Tidak ada akun Flow aktif dengan kredit cukup untuk video ini.")
                    if self._finish_job(jid, status="failed", finished=time.time(), step="Tidak ada akun", error=msg):
                        lic.report(cfg, self.store, jid, status="gagal", account=prof["name"])
                        self.store.log(msg, "error", jid)
                return
            current = nxt["id"]

    def _run_on_profile(self, job, prof, cfg, cost, slot):
        jid = job["id"]
        S = self.store
        if cfg.get("demo_mode"):
            return self._demo(job, prof, cost)
        if prof["id"] in self.login_profiles():
            return "wait_login"
        sess = None
        output = None
        published = False
        before = None
        keep_open = False
        r = None
        try:
            S.mark_step(jid, "open", f"Membuka Chrome ({prof['name']})", "opening")
            S.log(f"Membuka Chrome profil '{prof['name']}'", job_id=jid, profile=prof["name"])
            sess = chrome.ChromeSession(cfg, S.profile_dir(prof), S.log, self.port_for(slot))
            r = FlowRunner(sess.page, cfg, lambda m, lvl="info": S.log(m, lvl, jid, prof["name"]),
                           lambda: self._is_cancelled(jid))
            r.open_flow()

            S.mark_step(jid, "credits_before", "Cek kredit awal", "preparing")
            before, reset = r.read_account()
            pf = {"last_checked": time.time(), "logged_in": True, **r.account}
            if reset:
                pf["reset_at"] = reset
            if before is not None:
                pf["credits"] = before
            S.update_profile(prof["id"], **pf)
            if before is not None and before < cost:
                # kurang untuk video ini; akun hanya dianggap habis kalau video termurah pun tak cukup
                S.update_profile(prof["id"], depleted=before < self.min_cost())
                return "switch"

            if job.get("schema") == "2.0":
                def make_ref(prompt, dest, label):
                    S.mark_step(jid, "project", label)
                    r.generate_image(prompt, [], job["orientation"], dest, int(cfg.get("image_timeout_sec", 300)))
                    self._count_image(prof["id"])
                self._ensure_refs(job, make_ref)
                cur = S.get_job(jid) or job
                if not cur.get("custom_images"):   # gambar yang diedit pengguna dipakai apa adanya
                    S.update_job(jid, images=self._v2_video_images(cur))
            S.mark_step(jid, "project", "Membuat project baru")
            r.new_project()
            S.update_job(jid, project_url=r.p.url)  # untuk 'Unduh ulang' tanpa generate lagi
            S.mark_step(jid, "mode", "Mengatur mode, model & durasi")
            want = int(job["duration"])
            r.apply_settings(job["mode"], job["orientation"], job["model"], self.gen_duration(want), job.get("quality", "720p"))
            if r.cost and r.duration_used == self.gen_duration(want):
                self.learn_cost(r.model_used or job["model"], want, r.cost, job.get("quality"))
            if r.model_used and r.model_used != job["model"]:
                S.update_job(jid, model_used=r.model_used)
            # durasi yang benar-benar dipilih di Flow (bisa > permintaan) → dipakai juga saat "Unduh ulang"
            S.update_job(jid, duration_used=r.duration_used or None)
            job_images = (S.get_job(jid) or job).get("images") or []
            if job_images:
                S.mark_step(jid, "upload", f"Mengunggah {len(job_images)} gambar "
                                           f"({', '.join(_ref_label(i) for i in job_images)})")
                r.attach_images(job["mode"], [S.dir / "uploads" / i for i in job_images])
            S.mark_step(jid, "prompt", "Mengisi prompt")
            r.enter_prompt(job["prompt"])

            # "generate" ditandai TEPAT sebelum klik (bukan sebelum cek kredit & jeda 5 dtk): terputus sebelum klik
            # = belum ada kredit terpakai → lanjut otomatis; jeda aman dihitung setelah klik berhasil
            r.submit(known_credits=before,
                     before_click=lambda: S.mark_step(jid, "generate", "Flow sedang membuat video…", "generating"))
            self._count_batch()
            r.wait_for_video(cfg.get("generation_timeout_sec", 900))
            S.update_job(jid, flow_video_ready=True)

            S.mark_step(jid, "download", f"Mengunduh video ({'360p' if job.get('quality') == '360p' else job['resolution']})", "downloading")
            output = _video_path(S.dir, job)
            got = r.download(output, job["resolution"], job.get("quality", "720p"))
            r.check()
            if job["resolution"].lower() == "360p" and got != "360p":
                # user pilih unduhan 360p untuk video 720p → kecilkan agar file ringan
                try:
                    downscale_video(output, 360, cfg)
                    got = "360p"
                    S.log("Video dikecilkan ke 360p sesuai pilihan unduhan.", job_id=jid)
                except Exception as e:
                    S.log(f"Gagal mengecilkan ke 360p: {e}", "warn", jid)
            if r.duration_used and want < r.duration_used:
                # Flow membuat video lebih panjang (min. 3 dtk / pilihan model) → potong sesuai permintaan
                try:
                    trim_video(output, want, cfg)
                    S.log(f"Video dipotong jadi {want} dtk (Flow membuat {r.duration_used} dtk).", job_id=jid)
                except Exception as e:
                    S.log(f"Video tidak bisa dipotong ke {want} dtk: {e}", "warn", jid)

            r.check()
            S.mark_step(jid, "credits_after", "Cek sisa kredit", "checking")
            after, reset = r.read_account()
            real_cost = r.cost or cost
            pf = {"videos_made": prof.get("videos_made", 0) + 1, "last_checked": time.time()}
            if reset:
                pf["reset_at"] = reset
            if after is not None:
                pf["credits"] = after
            elif before is not None:
                pf["credits"] = max(0, before - real_cost)
            if pf.get("credits") is not None:
                pf["depleted"] = pf["credits"] < self.min_cost()
            S.update_profile(prof["id"], **pf)
            published = self._finish_job(jid, status="done", step="Selesai", video_file=output.name, finished=time.time(),
                                         credits_after=pf.get("credits"), resolution_got=got, cost=real_cost,
                                         steps_done=[*job["steps_done"], "done"], closed_tries=None)
            if not published:
                return "cancelled"
            try:  # video sudah di PC → project Flow dihapus supaya akun tidak penuh (setelah job tampil Selesai)
                if r.cleanup_project():
                    S.update_job(jid, project_url=None)
            except Cancelled:
                pass
            lic.report(cfg, S, jid, status="selesai", account=prof["name"])
            S.log(f"Video selesai ({got}). Sisa kredit '{prof['name']}': {pf.get('credits')}", "success", jid, prof["name"])
            self._note_flow(prof["id"], ok=True)
            if pf.get("depleted"):
                S.log(f"Kredit '{prof['name']}' habis → akun ini dilewati sampai reset.", "warn", jid, prof["name"])
            return "ok"
        except OutOfCredits:
            # Flow bisa menolak job mahal walau saldo masih cukup untuk job lain. Kalau saldo tidak terbaca (None) atau
            # terbaca lebih tinggi dari kenyataan, catat batas atasnya (biaya yang ditolak − 1): tanpa ini SEMUA scene
            # berikutnya membuka akun yang sama lagi, membuat project, mengunggah gambar, lalu ditolak lagi.
            need = int((r.cost if r is not None and r.cost else cost) or self.min_cost())
            cap = before if (before is not None and before < need) else max(0, need - 1)
            S.update_profile(prof["id"], credits=cap, depleted=cap < self.min_cost(), last_checked=time.time())
            if r is not None and not (S.get_job(jid) or {}).get("flow_video_ready"):
                try:  # project kosong (kredit kurang) → hapus supaya tidak menumpuk di akun ini
                    if r.cleanup_project():
                        S.update_job(jid, project_url=None)
                except Exception:
                    pass
            return "switch"
        except NotLoggedIn:
            S.update_profile(prof["id"], logged_in=False, last_checked=time.time())
            S.log(f"Akun '{prof['name']}' belum login → dilewati.", "warn", jid, prof["name"])
            return "switch"
        except ImageLimit as e:
            # batas gambar harian habis saat membuat gambar referensi/master schema 2.0 → akun lain
            S.update_job(jid, error=f"Batas gambar harian akun '{prof['name']}' habis saat membuat gambar referensi.")
            S.update_profile(prof["id"], images_day=self.last_reset_boundary().timestamp(), image_limited=True)
            S.log(f"'{prof['name']}': {e} → pindah akun untuk membuat gambar referensi.", "warn", jid, prof["name"])
            return "image_limit"
        except FlowRejected as e:
            self._save_shot(jid, r, sess)  # sebelum project dihapus, supaya screenshot cocok dengan pesannya
            self._log_flow_text(jid, prof, e)
            if r is not None and not (S.get_job(jid) or {}).get("flow_video_ready"):
                try:  # project yang ditolak tidak berisi video → hapus supaya tidak menumpuk
                    if r.cleanup_project():
                        S.update_job(jid, project_url=None)
                except Cancelled:
                    pass
            if e.kind in ("unusual", "busy"):
                # bukan salah prompt: dicoba ulang otomatis di akun ini; kalau sudah MAX_REJECTS kali, pindah akun
                S.update_job(jid, error=e.reason)
                S.log(e.reason, "warn", jid, prof["name"])
                self._note_flow(prof["id"], ok=False)
                return "retry"
            # kartu Flow-nya gagal (tidak ada video) → jangan tawarkan "Unduh ulang" (project_url + generate)
            gone = {} if (S.get_job(jid) or {}).get("flow_video_ready") else dict(project_url=None,
                                                                                  flow_video_ready=False)
            if self._finish_job(jid, status="failed", step="Ditolak Flow" if e.kind == "policy" else "Gagal",
                                error=e.reason, finished=time.time(), **gone):
                lic.report(cfg, S, jid, status="gagal", account=prof["name"])
                S.log(f"Gagal: {e.reason}", "error", jid, prof["name"])
                return "failed"
            return "cancelled"
        except Cancelled:
            self._finish_cancelled(jid)
            S.log("Job dibatalkan.", "warn", jid)
            return "cancelled"
        except Exception as e:
            cur = S.get_job(jid) or {}
            n = int(cur.get("closed_tries") or 0) + 1
            # Sudah klik Generate (kredit terpakai) → JANGAN diulang dari awal (kredit terpakai dua kali & project_url
            # untuk "Unduh ulang" hilang). Ditandai gagal dengan petunjuk Unduh ulang, sama seperti saat aplikasi
            # ditutup di tengah generate (Store.__init__).
            spent = ("generate" in (cur.get("steps_done") or []) or cur.get("flow_video_ready")
                     or cur.get("status") in ("generating", "downloading", "checking"))
            if _browser_closed(e) and spent and not self._is_cancelled(jid):
                e = RuntimeError("Jendela Chrome tertutup setelah Flow mulai membuat video. Klik 'Unduh ulang' kalau "
                                 "videonya sudah jadi di Flow (tanpa kredit), atau 'Ulangi'.")
            elif _browser_closed(e) and not self._is_cancelled(jid) and n <= MAX_CLOSED_RETRIES:
                S.update_job(jid, closed_tries=n, error=None)
                S.log(f"Jendela Chrome '{prof['name']}' tertutup saat bekerja → job diulang otomatis "
                      f"({n}/{MAX_CLOSED_RETRIES}).", "warn", jid, prof["name"])
                return "requeue"
            if _browser_closed(e):
                e = RuntimeError("Jendela Chrome akun ini tertutup saat bekerja. Jangan tutup jendela Chrome yang "
                                 "dibuka aplikasi, atau nyalakan 'Chrome tersembunyi' di Pengaturan.")
            shot = None
            if sess:
                shot = f"error_{jid}.png"
                try:
                    sess.page.screenshot(path=str(S.dir / "screenshots" / shot))
                except Exception:
                    shot = None
            if not self._finish_job(jid, status="failed", step="Gagal", error=str(e), finished=time.time(), screenshot=shot):
                return "cancelled"
            lic.report(cfg, S, jid, status="gagal", account=prof["name"])
            S.log(f"Gagal: {e}", "error", jid, prof["name"])
            keep_open = bool(cfg.get("keep_open_on_error")) and not cfg.get("headless", True)
            return "failed"
        finally:
            self._release_refs(job)
            if not published:
                _remove_unpublished_video(output)
            if sess:
                if keep_open:
                    sess.detach()
                elif cfg.get("close_chrome_after", True):
                    sess.close()
                else:
                    sess.detach()

    def _redownload(self, jid, pid, slot):
        """Buka project job di Flow lalu unduh video-nya lagi. Tidak generate → tidak memakai kredit."""
        S = self.store
        job, prof, cfg = S.get_job(jid), S.get_profile(pid), self.get_cfg()
        if not job:
            return
        if not prof:
            self._finish_job(jid, status="failed", step="Gagal", error="Akun yang membuat video ini sudah dihapus.",
                             finished=time.time())
            return
        if self._is_cancelled(jid):
            self._finish_cancelled(jid)
            return
        if pid in self.login_profiles():
            self.queue_redownload(jid, pid)
            return
        sess = None
        output = None
        published = False
        try:
            S.update_job(jid, status="downloading", step=f"Unduh ulang dari Flow ({prof['name']})")
            S.log(f"Unduh ulang dari Flow '{prof['name']}' (tanpa generate).", job_id=jid, profile=prof["name"])
            sess = chrome.ChromeSession(cfg, S.profile_dir(prof), S.log, self.port_for(slot))
            r = FlowRunner(sess.page, cfg, lambda m, lvl="info": S.log(m, lvl, jid, prof["name"]),
                           lambda: self._is_cancelled(jid))
            r.open_flow()
            url = job.get("project_url")
            if not url or "/project/" not in url:
                # job lama: cari project dari waktu mulai; lewati project milik job lain di akun ini
                with S.lock:
                    used = {urlparse(j["project_url"]).path for j in S.jobs
                            if j.get("project_url") and j.get("profile_id") == pid and j["id"] != jid}
                url = r.find_project(job.get("started") or job["created"], exclude=used)
                if not url:
                    raise FlowError("Project video ini tidak ditemukan di daftar project Flow akun ini.")
                S.update_job(jid, project_url=url)
            r.open_project(url)
            if not job.get("flow_video_ready"):
                # terputus saat Flow masih membuat video: tunggu videonya jadi dulu (tetap tanpa generate ulang)
                S.update_job(jid, step=f"Menunggu video selesai di Flow ({prof['name']})")
                r.wait_video_done(int(cfg.get("generation_timeout_sec", 900)))
                S.update_job(jid, flow_video_ready=True, step=f"Unduh ulang dari Flow ({prof['name']})")
            output = _video_path(S.dir, job)
            got = r.download(output, job["resolution"], job.get("quality", "720p"))
            r.check()
            if job["resolution"].lower() == "360p" and got != "360p":
                # user pilih unduhan 360p untuk video 720p → kecilkan agar file ringan
                try:
                    downscale_video(output, 360, cfg)
                    got = "360p"
                    S.log("Video dikecilkan ke 360p sesuai pilihan unduhan.", job_id=jid)
                except Exception as e:
                    S.log(f"Gagal mengecilkan ke 360p: {e}", "warn", jid)
            want = int(job["duration"])
            used = int(job.get("duration_used") or 3)   # durasi di Flow saat generate (job lama: minimal Flow 3 dtk)
            if want < used:
                try:
                    trim_video(output, want, cfg)
                    S.log(f"Video dipotong jadi {want} dtk (Flow membuat {used} dtk).", job_id=jid)
                except Exception as e:
                    S.log(f"Video tidak bisa dipotong ke {want} dtk: {e}", "warn", jid)
            published = self._finish_job(jid, status="done", step="Selesai", video_file=output.name, finished=time.time(),
                                         error=None, downloaded_path=None, screenshot=None, resolution_got=got,
                                         steps_done=list(dict.fromkeys([*job["steps_done"], "download", "done"])),
                                         cost=job.get("cost") or self.cost_for(job["model"], want, job.get("quality")))
            if published:
                S.log(f"Unduh ulang berhasil ({got}).", "success", jid, prof["name"])
                r.project_url = url
                try:
                    if r.cleanup_project():
                        S.update_job(jid, project_url=None, flow_video_ready=False)
                except Cancelled:
                    pass
        except Cancelled:
            self._finish_cancelled(jid)
        except Exception as e:
            if self._finish_job(jid, status="failed", step="Gagal", error=f"Unduh ulang gagal: {e}", finished=time.time()):
                S.log(f"Unduh ulang gagal: {e}", "error", jid, prof["name"])
        finally:
            if not published:
                _remove_unpublished_video(output)
            if sess:
                sess.close()

    def _demo(self, job, prof, cost):
        """Simulasi tanpa Chrome, untuk mencoba tampilan & alur antrean."""
        jid = job["id"]
        S = self.store
        steps = [
            ("open", f"Membuka Chrome ({prof['name']})", "opening", 1.2),
            ("credits_before", "Cek kredit awal", "preparing", 0.8),
            ("project", "Membuat project baru", None, 0.8),
            ("mode", "Memilih mode & pengaturan", None, 0.8),
            ("upload", "Mengunggah gambar", None, 0.8),
            ("prompt", "Mengisi prompt", None, 0.6),
            ("generate", "Flow sedang membuat video…", "generating", 5),
            ("download", "Mengunduh video", "downloading", 1),
            ("credits_after", "Cek sisa kredit", "checking", 0.8),
        ]
        credits = prof["credits"] if prof["credits"] is not None else 1000
        if credits < cost:
            S.update_profile(prof["id"], depleted=credits < self.min_cost(), credits=credits)
            return "switch"
        if job.get("schema") == "2.0":
            def demo_ref(prompt, dest, label):
                import shutil
                from .paths import STATIC_DIR
                S.mark_step(jid, "project", f"[Demo] {label}")
                time.sleep(0.6)
                shutil.copyfile(STATIC_DIR / "icon.png", dest)
            try:
                self._ensure_refs(job, demo_ref)
            finally:
                self._release_refs(job)
            cur = S.get_job(jid) or job
            if not cur.get("custom_images"):
                S.update_job(jid, images=self._v2_video_images(cur))
            job = S.get_job(jid) or job
        for key, label, status, dur in steps:
            if key == "upload" and not job.get("images"):
                continue
            if self._is_cancelled(jid):
                self._finish_cancelled(jid)
                return "cancelled"
            S.mark_step(jid, key, label, status)
            if key == "generate":
                self._count_batch()
            time.sleep(dur)
        credits -= cost
        with S.lock:
            if not self._finish_job(jid, status="done", step="Selesai (demo)", finished=time.time(), demo=True,
                                    credits_after=credits, steps_done=[*job["steps_done"], "done"]):
                return "cancelled"
            S.update_profile(prof["id"], credits=credits, depleted=credits < self.min_cost(), last_checked=time.time(),
                             videos_made=prof.get("videos_made", 0) + 1, logged_in=True)
        S.log(f"[Demo] Video selesai. Sisa kredit '{prof['name']}': {credits}", "success", jid, prof["name"])
        return "ok"
