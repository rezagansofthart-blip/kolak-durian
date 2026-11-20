"""Worker antrean: memproses job satu per satu dan memutar profil Chrome saat kredit habis."""
import queue
import random
import shutil
import threading
import time
import traceback
from urllib.parse import urlparse
from datetime import datetime, timedelta
from pathlib import Path

from . import chrome
from .merge import downscale_video, trim_video
from .store import safe_name
from . import license as lic
from .flow import Cancelled, FlowError, FlowRejected, FlowRunner, NotLoggedIn, OutOfCredits


MAX_SLOTS = 6


MAX_REJECTS = 4  # berapa kali satu video boleh ditolak Flow (aktivitas tidak biasa / server penuh) sebelum gagal
REJECT_SKIP_SEC = 120  # akun yang menolak dilompati selama ini, lalu dipakai lagi


class Worker:
    """Kumpulan beberapa 'slot'. Tiap slot = 1 Chrome = 1 akun Flow yang berjalan bersamaan."""

    def __init__(self, store, get_cfg):
        self.store = store
        self.get_cfg = get_cfg
        self.tasks = queue.Queue()  # tugas profil: cek kredit
        self.cancel_ids = set()
        self.claim_lock = threading.Lock()
        self.busy_profiles = {}  # id profil -> nomor slot
        self.running = {}  # nomor slot -> id job / tugas
        self.watch_logins = {}  # profil yang sedang login -> dicek otomatis saat jendela ditutup
        self.auto_checking = set()
        self.pending_checks = set()
        self.auto_last = {}
        self.threads = []

    def start(self):
        threading.Thread(target=self._watch_loop, daemon=True).start()
        for i in range(MAX_SLOTS):
            t = threading.Thread(target=self._slot_loop, args=(i,), daemon=True)
            t.start()
            self.threads.append(t)

    @property
    def current_job(self):
        return next((v for v in self.running.values() if v and not v.startswith("task:")), None)

    def running_jobs(self):
        return [v for v in self.running.values() if v and not v.startswith("task:")]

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
            self.store.meta.setdefault("costs", {})[key] = int(cost)
            self.store.save_meta()

    def cancel(self, jid):
        self.cancel_ids.add(jid)

    def queue_credit_check(self, pid):
        if pid in self.pending_checks:
            return  # sudah ada di antrean / sedang dicek
        self.pending_checks.add(pid)
        self.tasks.put(("check", pid))

    def queue_redownload(self, jid, pid):
        """Antrekan 'Unduh ulang': ambil video yang sudah jadi di Flow tanpa generate (tanpa kredit)."""
        self.store.update_job(jid, status="downloading", step="Menunggu akun untuk unduh ulang", error=None)
        self.tasks.put(("redownload", pid, jid))

    def busy(self):
        return any(self.running.values())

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
        hh, mm = (self.get_cfg().get("credit_reset_time") or "01:00").split(":")
        now = datetime.now() if now is None else now
        b = now.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
        if now < b:
            b -= timedelta(days=1)
        return b

    def next_reset(self):
        return self.last_reset_boundary() + timedelta(days=1)

    def _reset_due(self):
        """Akun 'habis' yang jadwal reset dari Flow-nya (mis. 'Direset pada 25 Nov pukul 22.44') sudah lewat."""
        out = []
        now = time.time()
        for p in self.store.profiles:
            if p.get("depleted") and p.get("reset_at") and now >= p["reset_at"]:
                self.store.update_profile(p["id"], depleted=False, credits=None, reset_at=None)
                out.append(p["name"])
        return out

    def _daily_reset(self):
        boundary = self.last_reset_boundary().timestamp()
        meta = self.store.meta
        if meta.get("last_credit_reset", 0) >= boundary:
            due = self._reset_due()
            if due:
                self.store.log(f"Reset kredit: {', '.join(due)} aktif lagi.", "success")
            return
        changed = self._reset_due()
        for p in self.store.profiles:
            # Akun 'habis' tanpa jadwal reset dari Flow: pakai jam reset harian (default 01:00)
            if p.get("depleted") and not p.get("reset_at") and (p.get("last_checked") or 0) < boundary:
                self.store.update_profile(p["id"], depleted=False, credits=None)
                changed.append(p["name"])
        meta["last_credit_reset"] = time.time()
        self.store.save_meta()
        if changed:
            self.store.log(f"Reset kredit: {', '.join(changed)} aktif lagi.", "success")

    def _claim(self, slot):
        """Ambil 1 tugas/job + kunci akunnya secara atomik supaya 2 slot tidak memakai akun yang sama."""
        with self.claim_lock:
            # 1) cek kredit
            try:
                item = self.tasks.get_nowait()  # ("check", pid) atau ("redownload", pid, jid)
                pid = item[1]
                if pid in self.busy_profiles:
                    self.tasks.put(item)  # akun sedang dipakai, coba lagi nanti
                else:
                    self.busy_profiles[pid] = slot
                    return ("task", pid, item)
            except queue.Empty:
                pass
            # 2) job video
            with self.store.lock:
                queued = sorted((j for j in self.store.jobs if j["status"] == "queued"), key=lambda j: j["created"])
                for job in queued:
                    if job["id"] in self.cancel_ids:
                        continue
                    cost = self.cost_for(job["model"], job.get("duration"), job.get("quality"))
                    tried = set(job.get("tried_profiles") or [])
                    free = self.store.pick_profile(cost, exclude=tried | set(self.busy_profiles))
                    if free:
                        self.busy_profiles[free["id"]] = slot
                        job["status"] = "opening"
                        job["step"] = f"Menyiapkan ({free['name']})"
                        self.store.save()
                        return ("job", free["id"], job)
                    if not self.store.pick_profile(cost, exclude=tried, ignore_cooldown=True):
                        # Tidak ada akun sama sekali (bukan sekadar sedang sibuk)
                        job["status"] = "failed"
                        job["step"] = "Tidak ada akun"
                        job["finished"] = time.time()
                        job["error"] = "Tidak ada akun Flow aktif yang kreditnya cukup. Tambah akun atau isi ulang kredit."
                        self.store.save()
                        self.store.log("Semua akun Flow habis kredit / nonaktif.", "error", job["id"])
                    # kalau akun hanya sedang sibuk: biarkan job menunggu
                    break
        return None

    def _release_slot(self, slot):
        with self.claim_lock:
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
                if kind == "task" and job[0] == "redownload":
                    self.running[slot] = job[2]
                    self._redownload(job[2], pid, slot)
                elif kind == "task":
                    self.running[slot] = f"task:{pid}"
                    try:
                        self._check_profile(pid, slot)
                    finally:
                        self.pending_checks.discard(pid)
                        p = self.store.get_profile(pid)
                        if p and p.get("status") == "checking":
                            self.store.update_profile(pid, status="idle")
                else:
                    self.running[slot] = job["id"]
                    self._process(job, pid, slot)
            except Exception as e:  # jangan biarkan slot mati
                self.store.log(f"Kesalahan worker: {e}", "error")
                traceback.print_exc()
            finally:
                self.running[slot] = None
                self._release_slot(slot)

    def _watch_login_windows(self):
        for pid in list(self.watch_logins):
            if chrome.login_running(pid):
                self._maybe_auto_login(pid)
                continue
            if not chrome.login_running(pid):
                self.watch_logins.pop(pid, None)
                prof = self.store.get_profile(pid)
                if prof:
                    self.store.log(f"Jendela login '{prof['name']}' ditutup. Mengecek akun & kredit…", profile=prof["name"])
                    self.queue_credit_check(pid)

    def _maybe_auto_login(self, pid):
        """Kalau tab login sudah berada di Flow, cek (di thread terpisah) apakah sudah masuk."""
        if pid in self.auto_checking:
            return
        last = self.auto_last.get(pid, 0)
        if time.time() - last < 4:
            return
        self.auto_last[pid] = time.time()
        flow_hosts = ("flow.google.com", "labs.google/fx")
        urls = chrome.login_page_urls(pid)
        if not any(any(h in u for h in flow_hosts) for u in urls):
            return
        self.auto_checking.add(pid)
        threading.Thread(target=self._auto_login_check, args=(pid,), daemon=True).start()

    def _auto_login_check(self, pid):
        pw = None
        try:
            prof = self.store.get_profile(pid)
            if not prof:
                return
            pw, browser = chrome.attach_login(pid)
            if not browser:
                return
            page = None
            for ctx in browser.contexts:
                for pg in ctx.pages:
                    if "flow.google.com" in pg.url or "labs.google" in pg.url:
                        page = pg
            if not page:
                return
            cfg = self.get_cfg()
            runner = FlowRunner(page, cfg, lambda m, lvl="info": self.store.log(m, lvl, profile=prof["name"]), lambda: False)
            if not runner.is_logged_in():
                return  # belum login; cek lagi nanti
            time.sleep(3)  # beri waktu Flow selesai memuat
            if not runner.is_logged_in():
                return
            self.store.log(f"Login '{prof['name']}' terdeteksi. Membaca kredit lalu menutup Chrome…", profile=prof["name"])
            credits, reset = runner.read_account()
            cost = self.min_cost()
            fields = {"logged_in": True, "last_checked": time.time(), "status": "idle", **runner.account}
            if credits is not None:
                fields.update(credits=credits, depleted=credits < cost)
            if reset:
                fields["reset_at"] = reset
            self.store.update_profile(pid, **fields)
            self.watch_logins.pop(pid, None)
            chrome.close_login_via_cdp(pid, browser)
            self.store.log(
                f"'{prof['name']}' siap dipakai · {credits if credits is not None else '?'} kredit. Chrome ditutup otomatis.",
                "success", profile=prof["name"],
            )
        except Exception as e:
            self.store.log(f"Deteksi login otomatis gagal: {e}", "warn")
        finally:
            if pw:
                try:
                    pw.stop()
                except Exception:
                    pass
            self.auto_checking.discard(pid)

    # ------------------------------------------------------------ cek kredit
    def _check_profile(self, pid, slot=0):
        prof = self.store.get_profile(pid)
        if not prof:
            return
        cfg = self.get_cfg()
        if chrome.login_running(pid):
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
        self.store.update_profile(pid, **fields)
        if credits is not None:
            self.store.log(f"'{prof['name']}' login OK · {credits} kredit", "success", profile=prof["name"])
        elif logged_in:
            self.store.log(f"'{prof['name']}' login OK, tapi kredit tidak terbaca.", "warn", profile=prof["name"])
        return logged_in, credits

    # ------------------------------------------------------------ job
    def _process(self, job, pid, slot):
        """Jalankan job di akun yang sudah dikunci. Kalau kreditnya habis, pindah ke akun lain yang bebas."""
        jid = job["id"]
        cfg = self.get_cfg()
        cost = self.cost_for(job["model"], job.get("duration"), job.get("quality"))
        tried = set(job.get("tried_profiles") or [])
        current = pid
        while True:
            if jid in self.cancel_ids:
                self.store.update_job(jid, status="cancelled", step="Dibatalkan", finished=time.time())
                self.cancel_ids.discard(jid)
                return
            prof = self.store.get_profile(current)
            tried.add(current)
            self.store.update_job(jid, profile_id=prof["id"], profile_name=prof["name"], tried_profiles=list(tried),
                                  started=time.time(), error=None, steps_done=[], slot=slot + 1)
            result = self._run_on_profile(job, prof, cfg, cost, slot)
            if result != "switch":
                return
            self.store.log(f"Pindah dari '{prof['name']}' ke akun berikutnya.", "warn", jid, prof["name"])
            # lepas akun lama, ambil akun bebas berikutnya
            with self.claim_lock:
                self.busy_profiles.pop(current, None)
                nxt = self.store.pick_profile(cost, exclude=tried | set(self.busy_profiles))
                if nxt:
                    self.busy_profiles[nxt["id"]] = slot
            if not nxt and (self.store.get_job(jid) or {}).get("busy_tries", 0) > 0 and \
                    self.store.pick_profile(cost, ignore_cooldown=True):
                # semua akun sudah dicoba tapi ditolak Flow: ulangi dari awal, termasuk akun yang gagal tadi
                tried = set()
                self.store.log("Mengulang di akun yang tadi ditolak Flow.", "info", jid)
                self.store.update_job(jid, status="queued", step="Menunggu giliran ulang di akun tadi", tried_profiles=[])
                return
            if not nxt:
                if self.store.pick_profile(cost, exclude=tried, ignore_cooldown=True):
                    # akun lain ada tapi sedang dipakai: kembali ke antrean
                    self.store.update_job(jid, status="queued", step="Menunggu akun lain yang bebas", tried_profiles=list(tried))
                else:
                    last = (self.store.get_job(jid) or {}).get("error")
                    msg = f"{last} Tidak ada akun lain yang bisa dipakai." if last else "Semua akun Flow habis kredit / nonaktif."
                    self.store.update_job(jid, status="failed", finished=time.time(), step="Tidak ada akun", error=msg)
                    lic.report(cfg, self.store, jid, status="gagal", account=prof["name"])
                    self.store.log(msg, "error", jid)
                return
            current = nxt["id"]

    def _run_on_profile(self, job, prof, cfg, cost, slot):
        jid = job["id"]
        S = self.store
        cancelled = lambda: jid in self.cancel_ids
        if cfg.get("demo_mode"):
            return self._demo(job, prof, cost)
        if chrome.login_running(prof["id"]):
            chrome.close_login(prof["id"])
            time.sleep(1)
        sess = None
        keep_open = False
        try:
            S.mark_step(jid, "open", f"Membuka Chrome ({prof['name']})", "opening")
            S.log(f"Membuka Chrome profil '{prof['name']}'", job_id=jid, profile=prof["name"])
            sess = chrome.ChromeSession(cfg, S.profile_dir(prof), S.log, self.port_for(slot))
            r = FlowRunner(sess.page, cfg, lambda m, lvl="info": S.log(m, lvl, jid, prof["name"]), cancelled)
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
            if job.get("images"):
                S.mark_step(jid, "upload", f"Mengunggah {len(job['images'])} gambar")
                r.attach_images(job["mode"], [S.dir / "uploads" / i for i in job["images"]])
            S.mark_step(jid, "prompt", "Mengisi prompt")
            r.enter_prompt(job["prompt"])

            S.mark_step(jid, "generate", "Flow sedang membuat video…", "generating")
            r.submit(known_credits=before)
            r.wait_for_video(cfg.get("generation_timeout_sec", 900))

            S.mark_step(jid, "download", f"Mengunduh video ({'360p' if job.get('quality') == '360p' else job['resolution']})", "downloading")
            fname = f"KolakDurian_{time.strftime('%Y%m%d_%H%M%S')}_{safe_name(job['prompt'])}.mp4"
            got = r.download(S.dir / "videos" / fname, job["resolution"], job.get("quality", "720p"))
            if job["resolution"].lower() == "360p" and got != "360p":
                # user pilih unduhan 360p untuk video 720p → kecilkan agar file ringan
                try:
                    downscale_video(S.dir / "videos" / fname, 360, cfg)
                    got = "360p"
                    S.log("Video dikecilkan ke 360p sesuai pilihan unduhan.", job_id=jid)
                except Exception as e:
                    S.log(f"Gagal mengecilkan ke 360p: {e}", "warn", jid)
            if r.duration_used and want < r.duration_used:
                # Flow membuat video lebih panjang (min. 3 dtk / pilihan model) → potong sesuai permintaan
                try:
                    trim_video(S.dir / "videos" / fname, want, cfg)
                    S.log(f"Video dipotong jadi {want} dtk (Flow membuat {r.duration_used} dtk).", job_id=jid)
                except Exception as e:
                    S.log(f"Video tidak bisa dipotong ke {want} dtk: {e}", "warn", jid)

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
            S.update_job(jid, status="done", step="Selesai", video_file=fname, finished=time.time(),
                         credits_after=pf.get("credits"), resolution_got=got, cost=real_cost)
            S.mark_step(jid, "done", "Selesai")
            lic.report(cfg, S, jid, status="selesai", account=prof["name"])
            S.log(f"Video selesai ({got}). Sisa kredit '{prof['name']}': {pf.get('credits')}", "success", jid, prof["name"])
            if pf.get("depleted"):
                S.log(f"Kredit '{prof['name']}' habis → akun ini dilewati sampai reset.", "warn", jid, prof["name"])
            return "ok"
        except OutOfCredits:
            S.update_profile(prof["id"], depleted=True, credits=0, last_checked=time.time())
            return "switch"
        except NotLoggedIn:
            S.update_profile(prof["id"], logged_in=False, last_checked=time.time())
            S.log(f"Akun '{prof['name']}' belum login → dilewati.", "warn", jid, prof["name"])
            return "switch"
        except FlowRejected as e:
            tries = (S.get_job(jid) or {}).get("busy_tries", 0) + (e.kind in ("busy", "unusual"))
            if e.kind in ("unusual", "busy") and tries <= MAX_REJECTS:
                # bukan salah prompt: lompati akun ini sebentar, pakai akun lain, nanti diulang di akun ini
                S.update_profile(prof["id"], cooldown_until=time.time() + REJECT_SKIP_SEC)
                S.log(f"{e.reason} (percobaan {tries}/{MAX_REJECTS})", "warn", jid, prof["name"])
                S.update_job(jid, error=e.reason, busy_tries=tries)
                return "switch"
            S.update_job(jid, status="failed", step="Ditolak Flow" if e.kind == "policy" else "Gagal",
                         error=e.reason, finished=time.time())
            lic.report(cfg, S, jid, status="gagal", account=prof["name"])
            S.log(f"Gagal: {e.reason}", "error", jid, prof["name"])
            return "failed"
        except Cancelled:
            S.update_job(jid, status="cancelled", step="Dibatalkan", finished=time.time())
            self.cancel_ids.discard(jid)
            S.log("Job dibatalkan.", "warn", jid)
            return "cancelled"
        except Exception as e:
            shot = None
            if sess:
                shot = f"error_{jid}.png"
                try:
                    sess.page.screenshot(path=str(S.dir / "screenshots" / shot))
                except Exception:
                    shot = None
            S.update_job(jid, status="failed", step="Gagal", error=str(e), finished=time.time(), screenshot=shot)
            lic.report(cfg, S, jid, status="gagal", account=prof["name"])
            S.log(f"Gagal: {e}", "error", jid, prof["name"])
            keep_open = bool(cfg.get("keep_open_on_error")) and not cfg.get("headless", True)
            return "failed"
        finally:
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
        if not job or not prof:
            return
        if chrome.login_running(pid):
            chrome.close_login(pid)
            time.sleep(1)
        sess = None
        try:
            S.update_job(jid, status="downloading", step=f"Unduh ulang dari Flow ({prof['name']})")
            S.log(f"Unduh ulang dari Flow '{prof['name']}' (tanpa generate).", job_id=jid, profile=prof["name"])
            sess = chrome.ChromeSession(cfg, S.profile_dir(prof), S.log, self.port_for(slot))
            r = FlowRunner(sess.page, cfg, lambda m, lvl="info": S.log(m, lvl, jid, prof["name"]), lambda: False)
            r.open_flow()
            url = job.get("project_url")
            if not url or "/project/" not in url:
                # job lama: cari project dari waktu mulai; lewati project milik job lain di akun ini
                used = {urlparse(j["project_url"]).path for j in S.jobs
                        if j.get("project_url") and j.get("profile_id") == pid and j["id"] != jid}
                url = r.find_project(job.get("started") or job["created"], exclude=used)
                if not url:
                    raise FlowError("Project video ini tidak ditemukan di daftar project Flow akun ini.")
                S.update_job(jid, project_url=url)
            r.open_project(url)
            fname = f"KolakDurian_{time.strftime('%Y%m%d_%H%M%S')}_{safe_name(job['prompt'])}.mp4"
            got = r.download(S.dir / "videos" / fname, job["resolution"], job.get("quality", "720p"))
            if job["resolution"].lower() == "360p" and got != "360p":
                # user pilih unduhan 360p untuk video 720p → kecilkan agar file ringan
                try:
                    downscale_video(S.dir / "videos" / fname, 360, cfg)
                    got = "360p"
                    S.log("Video dikecilkan ke 360p sesuai pilihan unduhan.", job_id=jid)
                except Exception as e:
                    S.log(f"Gagal mengecilkan ke 360p: {e}", "warn", jid)
            want = int(job["duration"])
            if want < 3:
                try:
                    trim_video(S.dir / "videos" / fname, want, cfg)
                except Exception as e:
                    S.log(f"Video tidak bisa dipotong ke {want} dtk: {e}", "warn", jid)
            S.update_job(jid, status="done", step="Selesai", video_file=fname, finished=time.time(), error=None,
                         screenshot=None, resolution_got=got,
                         cost=job.get("cost") or self.cost_for(job["model"], want, job.get("quality")))
            S.mark_step(jid, "download", "Mengunduh video")
            S.mark_step(jid, "done", "Selesai")
            S.log(f"Unduh ulang berhasil ({got}).", "success", jid, prof["name"])
        except Exception as e:
            S.update_job(jid, status="failed", step="Gagal", error=f"Unduh ulang gagal: {e}", finished=time.time())
            S.log(f"Unduh ulang gagal: {e}", "error", jid, prof["name"])
        finally:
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
            S.update_profile(prof["id"], depleted=True, credits=credits)
            return "switch"
        for key, label, status, dur in steps:
            if key == "upload" and not job.get("images"):
                continue
            if jid in self.cancel_ids:
                S.update_job(jid, status="cancelled", step="Dibatalkan", finished=time.time())
                self.cancel_ids.discard(jid)
                return "cancelled"
            S.mark_step(jid, key, label, status)
            time.sleep(dur)
        credits -= cost
        S.update_profile(prof["id"], credits=credits, depleted=credits < cost, last_checked=time.time(),
                         videos_made=prof.get("videos_made", 0) + 1, logged_in=True)
        S.update_job(jid, status="done", step="Selesai (demo)", finished=time.time(), demo=True, credits_after=credits)
        S.mark_step(jid, "done", "Selesai (demo)")
        S.log(f"[Demo] Video selesai. Sisa kredit '{prof['name']}': {credits}", "success", jid, prof["name"])
        return "ok"
