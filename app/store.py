"""Penyimpanan sederhana berbasis file JSON untuk job, profil, dan log."""
import re
import threading
import time
import uuid
from pathlib import Path

from . import safejson

RUNNING_STATES = {"opening", "preparing", "generating", "downloading", "checking"}
# Perubahan kolom ini langsung disalin ke cadangan jobs.json.bak. Kalau laptop mati, scene yang sedang
# berjalan tetap tercatat "berjalan" (lalu ditandai terputus), tidak kembali "antre" dan diulang
# otomatis sehingga kredit terpakai dua kali.
BACKUP_FIELDS = ("status", "image_status", "video_file", "image_file", "profile_id", "image_profile_id")
# Disimpan LANGSUNG (bukan ditunda ±1 dtk lewat save_soon): suntingan pengguna & penanda video sudah jadi di Flow
# (dipakai "Unduh ulang" tanpa kredit) tidak boleh hilang kalau aplikasi mati tepat setelahnya.
SAVE_NOW_FIELDS = BACKUP_FIELDS + ("prompt", "prompt_draft", "images", "custom_images", "project_url",
                                   "flow_video_ready", "storyboard_image")
# Scene per proyek (dulu 100; proyek panjang sejak 1.19.0). Klip yang diunggah sendiri di Editor Video diberi
# nomor DI ATAS batas ini (10001, …); klip unggahan lama bernomor 101, … tetap dikenali dari draft Editor.
MAX_PROJECT_SCENES = 10000


def now():
    return time.time()


def video_dir(cfg) -> Path:
    """Folder tempat video hasil disimpan. Default: folder Downloads milik user."""
    raw = (cfg.get("video_dir") or "~/Downloads").strip()
    d = Path(raw).expanduser()
    d.mkdir(parents=True, exist_ok=True)
    return d


def safe_name(text, limit=40):
    first = (text or "").strip().splitlines()[0] if (text or "").strip() else "video"
    first = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", first)
    first = re.sub(r"[^\w .,()-]+", "", first)
    first = re.sub(r"\s+", " ", first).strip(" .")
    return (first[:limit].rstrip(" .") or "video")


def scene_order(job):
    value = job.get("scene_order")
    if value is None:
        match = re.search(r"\d+", str(job.get("scene_id") or ""))
        value = match.group() if match else None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class Store:
    def __init__(self, data_dir: Path):
        self.dir = data_dir
        self.on_error = None  # dipanggil saat ada log error (kirim log ke dashboard)
        self._save_timer = None   # simpan tertunda (perubahan kecil digabung, lihat update_job)
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "videos").mkdir(exist_ok=True)
        (self.dir / "uploads").mkdir(exist_ok=True)
        (self.dir / "profiles").mkdir(exist_ok=True)
        (self.dir / "screenshots").mkdir(exist_ok=True)
        self.lock = threading.RLock()
        self.logs = []
        self.jobs = self._load("jobs.json", [])
        self.profiles = self._load("profiles.json", [])
        self.merges = self._load("merges.json", [])
        self.meta = self._load("meta.json", {})
        # Catat kalau ada file yang rusak (mis. laptop mati saat menyimpan) dan sudah dipulihkan.
        while safejson.recovered:
            self.log(safejson.recovered.pop(0), "warn")
        # Job yang terputus saat aplikasi ditutup:
        # - belum sampai klik Generate di Flow (belum ada kredit terpakai) atau masih tahap gambar (gratis)
        #   → LANJUT OTOMATIS (kembali antre);
        # - sudah klik Generate → ditandai gagal (tidak diulang otomatis supaya kredit tidak terpakai dua kali);
        #   kalau videonya sudah jadi di Flow, "Unduh ulang" mengambilnya tanpa kredit.
        self.resumed = 0
        for j in self.jobs:
            if j.get("status") in RUNNING_STATES:
                spent = ("generate" in (j.get("steps_done") or []) or j.get("flow_video_ready")
                         or j.get("status") in ("generating", "downloading", "checking"))
                if j.get("image_status") == "pending" or not spent:
                    # akun yang sedang dipakai saat terputus jangan dihitung "sudah dicoba": kalau hanya ada satu
                    # akun, job ini langsung gagal "Tidak ada akun" setelah dilanjutkan
                    tried = [p for p in (j.get("tried_profiles") or []) if p != j.get("profile_id")]
                    img_tried = [p for p in (j.get("image_tried") or []) if p != j.get("image_profile_id")]
                    j.update(status="queued", step="Dilanjutkan otomatis (aplikasi ditutup saat berjalan)",
                             steps_done=[], started=None, slot=None, error=None, tried_profiles=tried,
                             image_tried=img_tried)
                    self.resumed += 1
                else:
                    j["status"] = "failed"
                    j["error"] = ("Terputus karena aplikasi ditutup saat Flow membuat video. Klik 'Unduh ulang' "
                                  "kalau videonya sudah jadi (tanpa kredit), atau 'Ulangi'.")
        # Gambar referensi (schema 2.0) & master yang sedang dibuat saat aplikasi ditutup: kembalikan ke antrean.
        # Kalau tetap "running", semua scene lain menunggu selamanya ("Menunggu gambar referensi/master").
        meta_changed = False
        refs = self.meta.get("image_refs") if isinstance(self.meta.get("image_refs"), dict) else {}
        masters = self.meta.get("image_masters") if isinstance(self.meta.get("image_masters"), dict) else {}
        items = [info for proj in refs.values() if isinstance(proj, dict) for info in proj.values()]
        for info in [*items, *masters.values()]:
            if isinstance(info, dict) and info.get("status") == "running":
                info.update(status="pending", owner=None)
                meta_changed = True
        # Thumbnail tab Publikasi yang sedang dibuat saat aplikasi ditutup: antre lagi (kalau tetap "running",
        # tombol "Buat ulang" ditolak "sedang dibuat" selamanya). Gambar = tanpa kredit video.
        table = self.meta.get("publish") if isinstance(self.meta.get("publish"), dict) else {}
        for rec in table.values():
            thumb = rec.get("thumbnail") if isinstance(rec, dict) else None
            if isinstance(thumb, dict) and thumb.get("status") == "running":
                thumb.update(status="pending", run=None, wait=None)
                meta_changed = True
        if meta_changed:
            self.save_meta()
        # Cek kredit yang terputus saat aplikasi ditutup: profil jangan tertahan "Mengecek…" selamanya
        # (disimpan oleh self.save() di bawah)
        for p in self.profiles:
            if isinstance(p, dict) and p.get("status") == "checking":
                p["status"] = "idle"
        self._backfill_scene_counts()
        interrupted = False
        for merge in self.merges:
            if merge.get("status") == "running":
                merge.update(status="failed", finished=now(),
                             error="Penggabungan terputus karena aplikasi ditutup.")
                interrupted = True
        if interrupted:
            self.save_merges()
        if self.resumed:
            self.log(f"{self.resumed} scene yang terputus saat aplikasi ditutup dilanjutkan otomatis "
                     "(belum ada kredit terpakai).", "success")
        self.save()

    def _backfill_scene_counts(self):
        """Simpan jumlah scene dari riwayat lama sebelum kartunya bisa dihapus."""
        imported, observed, merged = {}, {}, {}
        for job in self.jobs:
            project = job.get("project_id")
            order = scene_order(job) if project else None
            if order and 1 <= order <= MAX_PROJECT_SCENES:
                observed[project] = max(observed.get(project, 0), order)
            count = job.get("project_scene_count")
            if project and isinstance(count, int) and 1 <= count <= MAX_PROJECT_SCENES:
                imported[project] = max(imported.get(project, 0), count)
        for merge in self.merges:
            project, count = merge.get("project_id"), merge.get("scenes")
            if project and isinstance(count, int) and 1 <= count <= MAX_PROJECT_SCENES:
                merged[project] = max(merged.get(project, 0), count)
        for job in self.jobs:
            project = job.get("project_id")
            if project and not job.get("project_scene_count"):
                count = imported.get(project) or max(observed.get(project, 0), merged.get(project, 0))
                if count:
                    job["project_scene_count"] = count

    # ---------- file ----------
    def _load(self, name, default):
        # File rusak tidak lagi dianggap kosong lalu ditimpa: dipulihkan dari cadangan .bak.
        return safejson.read_json(self.dir / name, default)

    def _write(self, name, data, force_backup=False):
        # Ditulis ke file sementara, dipaksa masuk disk, baru mengganti file asli.
        if getattr(self, "frozen", False):
            return   # data di disk sudah diganti (impor versi lama) → isi memori lama jangan ditulis lagi
        safejson.write_json(self.dir / name, data, force_backup=force_backup)

    def freeze(self):
        """Berhenti menulis file data sampai aplikasi dimulai ulang (dipanggil sebelum file data diganti dari luar).
        Panggil di dalam lock."""
        if self._save_timer is not None:
            self._save_timer.cancel()
            self._save_timer = None
        self.frozen = True

    SAVE_DELAY = 1.0   # detik; perubahan kecil (teks langkah, progres) digabung paling lama selama ini

    def save(self, force_backup=False):
        with self.lock:
            if self._save_timer is not None:
                self._save_timer.cancel()
                self._save_timer = None
            self._write("jobs.json", self.jobs, force_backup)
            self._write("profiles.json", self.profiles, force_backup)

    def save_soon(self):
        """Simpan sebentar lagi (sekali untuk banyak perubahan kecil). Proyek 1.000+ scene: jobs.json bisa
        beberapa MB, jadi tidak ditulis ulang untuk setiap perubahan teks langkah."""
        with self.lock:
            if self._save_timer is None:
                self._save_timer = threading.Timer(self.SAVE_DELAY, self._flush_soon)
                self._save_timer.daemon = True
                self._save_timer.start()

    def _flush_soon(self):
        with self.lock:
            if self._save_timer is None:
                return   # sudah tersimpan oleh save() lain
            self._save_timer = None
            self._write("jobs.json", self.jobs, False)
            self._write("profiles.json", self.profiles, False)

    def flush(self):
        """Tulis perubahan yang masih tertunda (dipanggil saat aplikasi ditutup)."""
        with self.lock:
            if self._save_timer is not None:
                self.save()

    def save_meta(self, force_backup=True):
        # meta.json kecil; cadangan selalu diperbarui (status gambar master ikut aman).
        with self.lock:
            self._write("meta.json", self.meta, force_backup)

    def save_merges(self):
        with self.lock:
            self._write("merges.json", self.merges)

    # ---------- merges ----------
    def add_merge(self, **fields):
        merge = {
            "id": uuid.uuid4().hex[:10],
            "created": now(),
            "started": None,
            "finished": None,
            "status": "running",
            "file": None,
            "error": None,
            "scenes": 0,
            "duration": None,
            "size": None,
            "mode": None,
            **fields,
        }
        with self.lock:
            self.merges.append(merge)
            self.save_merges()
        return merge

    def get_merge(self, mid):
        with self.lock:
            return next((m for m in self.merges if m["id"] == mid), None)

    def update_merge(self, mid, **fields):
        with self.lock:
            m = self.get_merge(mid)
            if m:
                m.update(fields)
                self.save_merges()
            return m

    def running_merge_uses(self, jid):
        with self.lock:
            return any(m.get("status") == "running" and
                       any(row[0] == jid for row in (m.get("inputs") or [])) for m in self.merges)

    # ---------- log ----------
    def log(self, msg, level="info", job_id=None, profile=None):
        with self.lock:
            self.logs.append({"t": now(), "level": level, "msg": msg, "job": job_id, "profile": profile})
            self.logs = self.logs[-500:]
        print(f"[{level.upper()}] {msg}", flush=True)
        if level == "error" and self.on_error:
            try:
                self.on_error(msg)
            except Exception:
                pass

    # ---------- jobs ----------
    def add_job(self, save=True, **fields):
        """save=False: dipakai impor ZIP (ribuan kartu) — panggil save() sekali di akhir."""
        job = {
            "id": uuid.uuid4().hex[:10],
            "created": now(),
            "status": "queued",
            "step": "Menunggu antrean",
            "steps_done": [],
            "profile_id": None,
            "profile_name": None,
            "tried_profiles": [],
            "video_file": None,
            "error": None,
            "started": None,
            "finished": None,
            "credits_after": None,
            "demo": False,
            **fields,
        }
        with self.lock:
            self.jobs.append(job)
            if save:
                self.save()
        return job

    def get_job(self, jid):
        with self.lock:
            return next((j for j in self.jobs if j["id"] == jid), None)

    def update_job(self, jid, **fields):
        with self.lock:
            j = self.get_job(jid)
            if j:
                important = any(k in BACKUP_FIELDS and j.get(k) != v for k, v in fields.items())
                now_ = important or any(k in SAVE_NOW_FIELDS and j.get(k) != v for k, v in fields.items())
                j.update(fields)
                if now_:
                    self.save(force_backup=important)   # status/file/akun (+cadangan) & suntingan: langsung disimpan
                else:
                    self.save_soon()
            return j

    def cancel_jobs(self, running_states):
        """Batalkan semua job antre sekaligus (satu kali simpan, bukan per job).
        Mengembalikan id job yang sedang berjalan supaya worker bisa menghentikannya."""
        now_t = time.time()
        running = []
        with self.lock:
            for j in self.jobs:
                if j.get("status") == "queued":
                    j.update(status="cancelled", step="Dibatalkan", finished=now_t)
                elif j.get("status") in running_states:
                    j["step"] = "Membatalkan…"
                    running.append(j["id"])
            self.save(force_backup=True)
        return running

    def mark_step(self, jid, key, label, status=None):
        with self.lock:
            j = self.get_job(jid)
            if not j:
                return
            if key not in j["steps_done"]:
                j["steps_done"].append(key)
            j["step"] = label
            changed = bool(status) and j.get("status") != status
            if status:
                j["status"] = status
            self.save(force_backup=changed)

    def next_queued(self):
        with self.lock:
            q = [j for j in self.jobs if j["status"] == "queued"]
            q.sort(key=lambda j: j["created"])
            return q[0] if q else None

    def delete_job(self, jid):
        with self.lock:
            j = self.get_job(jid)
            if not j:
                return False
            # Hapus salinan internal saja; video yang sudah diunduh ke Downloads tetap aman.
            if j.get("video_file"):
                f = self.dir / "videos" / Path(j["video_file"]).name
                # Data versi lama bisa punya dua kartu yang menunjuk file yang sama.
                shared = any(other["id"] != jid and other.get("video_file") and
                             (self.dir / "videos" / Path(other["video_file"]).name) == f
                             for other in self.jobs)
                if f.is_file() and not shared:
                    try:
                        f.unlink()
                    except Exception:
                        pass
            self.jobs = [x for x in self.jobs if x["id"] != jid]
            self.save()
            if j.get("project_id"):
                self.prune_publish(j["project_id"])
            return True

    def prune_publish(self, project=None):
        """Data publikasi (judul, deskripsi, hashtag, thumbnail) milik proyek yang SEMUA kartunya sudah dihapus ikut
        dihapus, beserta file thumbnail-nya → tab Publikasi bersih untuk proyek baru. project=None: semua proyek."""
        with self.lock:
            table = self.meta.get("publish")
            if not isinstance(table, dict):
                return 0
            live = {x.get("project_id") for x in self.jobs if x.get("project_id")}
            gone = [k for k in table if k not in live and (project is None or k == project)]
            for key in gone:
                rec = table.pop(key)
                thumb = rec.get("thumbnail") if isinstance(rec, dict) else None
                names = [thumb.get("file"), *(thumb.get("history") or [])] if isinstance(thumb, dict) else []
                for name in names:
                    if isinstance(name, str) and name:
                        try:
                            (self.dir / "uploads" / Path(name).name).unlink(missing_ok=True)
                        except OSError:
                            pass
            if gone:
                self.save_meta()
            return len(gone)

    # ---------- profiles ----------
    def add_profile(self, name):
        pid = uuid.uuid4().hex[:8]
        prof = {
            "id": pid,
            "name": name,
            "dir": f"profile_{pid}",
            "enabled": True,
            "credits": None,
            "depleted": False,
            "last_checked": None,
            "videos_made": 0,
            "note": "",
        }
        with self.lock:
            self.profiles.append(prof)
            self.save()
        (self.dir / "profiles" / prof["dir"]).mkdir(parents=True, exist_ok=True)
        return prof

    def restore_profile(self, folder_name, email=None):
        """Kembalikan akun dari folder login yang masih ada tapi tidak tercatat (mis. daftar akun
        hilang karena laptop mati). Login Google di folder itu tetap terpakai. Kalau folder itu ternyata sudah dimiliki
        akun (mis. akun baru ditambahkan saat Bersihkan berjalan), akun itu yang dikembalikan — tidak dibuat dua."""
        with self.lock:
            owner = next((p for p in self.profiles if p.get("dir") == folder_name), None)
            if owner is not None:
                return owner
            used = {p["id"] for p in self.profiles}
            pid = folder_name[len("profile_"):]
            if not re.fullmatch(r"[0-9a-f]{8}", pid) or pid in used:
                pid = uuid.uuid4().hex[:8]
            number = sum(1 for p in self.profiles if p.get("restored") and not p.get("email")) + 1
            prof = {
                "id": pid,
                "name": email or f"Akun dipulihkan {number}",
                "dir": folder_name,
                "enabled": True,
                "credits": None,
                "depleted": False,
                "last_checked": None,
                "videos_made": 0,
                "note": "Dipulihkan otomatis dari folder login yang masih ada.",
                "restored": True,
            }
            if email:
                prof["email"] = email
            self.profiles.append(prof)
            self.save(force_backup=True)
        return prof

    def get_profile(self, pid):
        with self.lock:
            return next((p for p in self.profiles if p["id"] == pid), None)

    def update_profile(self, pid, **fields):
        with self.lock:
            p = self.get_profile(pid)
            if p:
                old = str(p.get("email") or "").strip().lower()
                new = str(fields.get("email") or "").strip().lower()
                if old and new and old != new:
                    # Profil ini sekarang login dengan akun Google LAIN (ganti akun lewat "Login", terdeteksi dari
                    # jalur mana pun: deteksi otomatis, cek kredit, atau saat job berjalan): jatah gambar, jadwal
                    # reset & hitungan "Ditolak Flow" milik akun lama tidak berlaku lagi.
                    for key, value in (("image_limited", False), ("images_used", 0), ("images_day", None),
                                       ("flow_rejects", 0), ("flow_ok", 0), ("flow_reject_last", None),
                                       ("reset_at", None), ("credits", None), ("depleted", False)):
                        fields.setdefault(key, value)
                    self.log(f"'{p.get('name')}' sekarang login sebagai {fields['email']} (sebelumnya "
                             f"{p.get('email')}) → jatah gambar & hitungan akun lama dinolkan.", "warn",
                             profile=p.get("name"))
                p.update(fields)
                self.save()
            return p

    def profile_dir(self, prof):
        return self.dir / "profiles" / prof["dir"]

    def pick_profile(self, cost, exclude=(), skip_rejected=False):
        """Profil aktif pertama (sesuai urutan) yang kreditnya cukup atau belum diketahui. skip_rejected: lewati
        akun yang pernah ditolak Flow (hitungan 'Ditolak Flow' > 0) sampai hitungannya dinolkan / login ulang."""
        with self.lock:
            for p in self.profiles:
                if not p["enabled"] or p["depleted"] or p.get("logged_in") is False or p["id"] in exclude:
                    continue
                if skip_rejected and int(p.get("flow_rejects") or 0) > 0:
                    continue
                if p["credits"] is None or p["credits"] >= cost:
                    return p
            return None

    def move_profile(self, pid, direction):
        with self.lock:
            idx = next((i for i, p in enumerate(self.profiles) if p["id"] == pid), None)
            if idx is None:
                return
            new = idx + (-1 if direction == "up" else 1)
            if 0 <= new < len(self.profiles):
                self.profiles[idx], self.profiles[new] = self.profiles[new], self.profiles[idx]
                self.save()
