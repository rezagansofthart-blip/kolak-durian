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
MAX_PROJECT_SCENES = 100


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
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "videos").mkdir(exist_ok=True)
        (self.dir / "uploads").mkdir(exist_ok=True)
        (self.dir / "images").mkdir(exist_ok=True)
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
        # Job yang terputus saat aplikasi ditutup ditandai gagal (tidak diulang otomatis
        # supaya kredit tidak terpakai dua kali).
        for j in self.jobs:
            if j.get("status") in RUNNING_STATES:
                j["status"] = "failed"
                j["error"] = "Terputus karena aplikasi ditutup saat proses berjalan."
        self._backfill_scene_counts()
        interrupted = False
        for merge in self.merges:
            if merge.get("status") == "running":
                merge.update(status="failed", finished=now(),
                             error="Penggabungan terputus karena aplikasi ditutup.")
                interrupted = True
        if interrupted:
            self.save_merges()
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
        safejson.write_json(self.dir / name, data, force_backup=force_backup)

    def save(self, force_backup=False):
        with self.lock:
            self._write("jobs.json", self.jobs, force_backup)
            self._write("profiles.json", self.profiles, force_backup)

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
    def add_job(self, **fields):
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
                j.update(fields)
                self.save(force_backup=important)
            return j

    def reset_for_retry(self, jid, prompt=None, image_prompt=None):
        """Kembalikan job ke antrean dari kondisi apa pun (termasuk yang nyangkut).

        Tahap gambar diulang kalau job masih menunggu gambar; kalau gambar sudah
        disetujui, hanya video yang diulang supaya tidak membuang gambar bagus.
        """
        with self.lock:
            job = self.get_job(jid)
            if not job:
                return None
            fields = dict(status="queued", step="Menunggu antrean", error=None, steps_done=[],
                          tried_profiles=[], created=time.time(), started=None, finished=None,
                          screenshot=None, retry_requested=False, retry_prompt=None,
                          retry_image_prompt=None, demo=False, prompt_draft=None,
                          profile_id=None, profile_name=None, image_profile_id=None,
                          image_profile_name=None, credits_after=None, cost=None,
                          resolution_got=None, slot=None)
            if prompt is not None and prompt != job.get("prompt"):
                history = list(job.get("prompt_history") or [])
                if job.get("prompt"):
                    history.append(job["prompt"])
                fields.update(prompt=prompt, prompt_history=history[-10:])
            if image_prompt is not None:
                fields["image_prompt"] = image_prompt
            if job.get("kind") == "image":
                fields.update(image_file=None, image_size=None, image_seconds=None)
            elif job.get("image_prompt") and job.get("image_status") in {"pending", "review"}:
                # gambar belum disetujui → ulang gambarnya, video belum pernah dibuat
                fields.update(image_status="pending", image_tried=[], image_rejects={},
                              video_file=None, downloaded_path=None, downloaded_source=None,
                              flow_video_ready=False, project_url=None)
            elif job.get("image_status") == "review":
                # board dari ZIP menunggu persetujuan; tetap ditahan sampai disetujui
                fields["step"] = "Menunggu persetujuan gambar"
            else:
                # gambar sudah final; ulang video saja
                fields.update(video_file=None, downloaded_path=None, downloaded_source=None,
                              flow_video_ready=False, project_url=None)
            self.update_job(jid, **fields)
            return self.get_job(jid)

    def next_project_seq(self):
        """Nomor urut impor untuk mode satu proyek dalam satu waktu."""
        with self.lock:
            seq = int(self.meta.get("project_seq_counter") or 0) + 1
            self.meta["project_seq_counter"] = seq
            self.save_meta()
            return seq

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
            return True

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
        hilang karena laptop mati). Login Google di folder itu tetap terpakai."""
        with self.lock:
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
                p.update(fields)
                self.save()
            return p

    def profile_dir(self, prof):
        return self.dir / "profiles" / prof["dir"]

    def pick_profile(self, cost, exclude=()):
        """Profil aktif pertama (sesuai urutan) yang kreditnya cukup atau belum diketahui."""
        with self.lock:
            for p in self.profiles:
                if not p["enabled"] or p["depleted"] or p.get("logged_in") is False or p["id"] in exclude:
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
