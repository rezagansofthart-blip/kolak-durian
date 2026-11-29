"""Server lokal (FastAPI) untuk dashboard Video Generator."""
import filecmp
import json
import os
import shutil
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from . import chrome
from .editor import VideoEditor
from .import_zip import MAX_PROMPT_BYTES, ZipImportError, parse_zip, queue_project
from .merge import MergeError, ffmpeg_bin, finalize_merge, merge_projects, plan_project, run_merge
from .project_images import stable_image
from .store import RUNNING_STATES, Store, safe_name, scene_order, video_dir
from .uninstall import export_fingerprint, record_export
from .updater import download_installer, launch_installer, read_update_error
from .worker import Worker, can_redownload

from .version import APP_VERSION
from .paths import CONFIG_PATH, DATA_DIR, FROZEN, HOME_DIR, PROGRAM_KEYS, STATIC_DIR, load_config, relaunch_cmd
from . import migrate
from . import license as lic
from . import safejson

DATA = DATA_DIR

_cfg_lock = threading.Lock()
_cfg = load_config()


def get_cfg():
    with _cfg_lock:
        return json.loads(json.dumps(_cfg))


def save_cfg(new):
    global _cfg
    with _cfg_lock:
        _cfg = new
        safejson.write_json(CONFIG_PATH, new, force_backup=True)


# Versi installer membawa akun dan riwayat dari versi portabel jika belum ada akun.
_import_note = None
if FROZEN and os.environ.get("KD_BUILD_TEST") != "1":
    try:
        _import_note = migrate.auto_import_if_fresh(DATA, CONFIG_PATH)
        if _import_note:
            _cfg = load_config()
    except Exception as e:  # jangan sampai gagal start
        _import_note = ("error", str(e))

store = Store(DATA)
store.on_error = lambda msg: lic.schedule_error_log(get_cfg, store, msg)
if _import_note and _import_note[0] == "error":
    store.log("Impor otomatis dari Kolak Durian versi lama gagal. Coba menu impor di Pengaturan.", "warn")
elif _import_note:
    store.log(f"{_import_note[1]} akun dibawa otomatis dari Kolak Durian versi lama.", "success")

worker = Worker(store, get_cfg)
worker.start()


def remove_ai_chrome_profiles():
    """Hapus profil Chrome sisa fitur revisi AI (ChatGPT/Muse/Gemini), yang sudah dihapus sejak 1.11.0.
    Chrome yang masih memakai profil itu ditutup dulu supaya filenya tidak terkunci."""
    folder = DATA / "ai_chrome"
    if not folder.exists():
        return 0
    chrome.kill_profile_chromes(folder)
    freed = _remove(folder)
    if not folder.exists():
        store.log("Profil Chrome sisa fitur revisi AI dihapus.", "success")
    return freed


def _startup_cleanup():
    time.sleep(8)
    try:
        cleanup_orphan_profiles()
    except Exception as e:
        store.log(f"Pembersihan folder profil sisa gagal: {e}", "warn")
    try:
        remove_ai_chrome_profiles()
    except Exception as e:
        store.log(f"Penghapusan profil Chrome AI lama gagal: {e}", "warn")


threading.Thread(target=_startup_cleanup, daemon=True).start()


def _license_loop():
    while True:
        try:
            lic.check(get_cfg(), store, force=True)   # cek rutin supaya terminate/update terbaca walau PC menganggur
        except Exception:
            pass
        time.sleep(300)   # tiap 5 menit (request kecil, tidak membebani server)


threading.Thread(target=_license_loop, daemon=True).start()

app = FastAPI(title="Kolak Durian")


@app.middleware("http")
async def no_cache(request, call_next):
    """Tampilan (HTML/JS/CSS) jangan disimpan di cache supaya pembaruan langsung terlihat."""
    resp = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith("/static/") or path.startswith("/api/"):
        if "Cache-Control" not in resp.headers:
            resp.headers["Cache-Control"] = "no-store, must-revalidate"
    return resp
app.mount("/uploads", StaticFiles(directory=DATA / "uploads"), name="uploads")
app.mount("/screenshots", StaticFiles(directory=DATA / "screenshots"), name="screenshots")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

ALLOWED_IMG = {".png", ".jpg", ".jpeg", ".webp"}
SETTINGS_KEYS = [
    "app_name", "chrome_path", "flow_url", "demo_mode", "close_chrome_after", "keep_open_on_error",
    "generation_timeout_sec", "max_parallel", "credit_reset_time", "auto_detect_login", "headless", "video_dir", "default_model", "models", "default_duration_sec", "default_quality", "credit_cost", "default_credit_cost", "send_error_logs",
    "review_images", "images_per_account", "auto_merge", "sequential_projects", "merge_drop_dir",
]


def find_video(name: str):
    """Cari file video: folder internal data/videos dulu, lalu folder Downloads."""
    name = Path(name).name
    internal = DATA / "videos" / name
    if internal.is_file():
        return internal
    downloaded = video_dir(get_cfg()) / name
    return downloaded if downloaded.is_file() else None


@app.get("/videos/{name}")
def serve_video(name: str):
    f = find_video(name)
    if not f:
        raise HTTPException(404, "Video tidak ditemukan (mungkin sudah dipindah atau dihapus dari Downloads).")
    return FileResponse(f, media_type="video/mp4")


@app.get("/api/version")
def version():
    return {"version": APP_VERSION, "ffmpeg": bool(ffmpeg_bin(get_cfg()))}


@app.get("/")
def index():
    # ?v=… pada CSS/JS/ikon selalu = versi aplikasi, supaya jendela aplikasi tidak memakai file lama dari cache
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    html = re.sub(r"(\.(?:css|js|png|ico)\?v=)[0-9][0-9.]*", lambda m: m.group(1) + APP_VERSION, html)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


# ------------------------------------------------------------------ state
LAST_SEEN = {"t": time.time()}


@app.get("/api/state")
def state(view: str = ""):
    LAST_SEEN["t"] = time.time()
    if view == "editor":
        with store.lock:
            profile_count = len(store.profiles)
            running = worker.running_jobs()
        with _cfg_lock:
            config = {key: _cfg.get(key) for key in ("app_name", "demo_mode")}
        return {
            "version": APP_VERSION,
            "license": _license_brief(),
            "config": config,
            "worker": {"running": running},
            "profile_count": profile_count,
        }
    cfg = get_cfg()
    with store.lock:
        profile_ids = {p["id"] for p in store.profiles}
        jobs = sorted((dict(j, can_redownload=can_redownload(j) and j.get("profile_id") in profile_ids)
                       for j in store.jobs), key=lambda j: j["created"], reverse=True)
        merges = sorted((dict(m) for m in store.merges), key=lambda m: m["created"], reverse=True)
        running = set(worker.running_jobs())
        running_profiles = {j.get("profile_id") for j in jobs if j["id"] in running}
        profiles = [dict(p, login_open=chrome.login_running(p["id"]), watching=p["id"] in worker.watch_logins,
                         in_use=p["id"] in worker.busy_profiles and p["id"] in running_profiles)
                    for p in store.profiles]
        logs = store.logs[-200:]
    known = [p["credits"] for p in profiles if p["enabled"] and p["credits"] is not None]
    cost = worker.cost_for(cfg["default_model"], None, cfg.get("default_quality"))
    active = store.pick_profile(cost)
    return {
        "costs": dict(worker.store.meta.get("costs") or {}),
        "merges": merges[:20],
        "merge_projects": merge_projects(jobs, merges),
        "jobs": jobs,
        "profiles": profiles,
        "logs": logs,
        "worker": {
            "busy": worker.busy(),
            "running": worker.running_jobs(),
            "max_parallel": worker.max_parallel(),
            "queued": sum(1 for j in jobs if j["status"] == "queued"),
        },
        "totals": {
            "credits": sum(known) if known else None,
            "videos_left": sum(c // cost for c in known) if known and cost > 0 else None,
            "active_profile": active["name"] if active else None,
            "cost": cost,
            "next_reset": worker.next_reset().timestamp(),
        },
        "config": {k: cfg.get(k) for k in SETTINGS_KEYS + ["max_duration_sec", "credit_rate"]},
        "version": APP_VERSION,
        "license": _license_brief(),
    }


def _license_brief():
    """Status lisensi untuk UI (dari cache, tidak memanggil server tiap kali)."""
    st = store.meta.get("license") or {}
    return {
        "allowed": st.get("allowed", True),
        "reason": st.get("reason", ""),
        "license_required": st.get("license_required", False),
        "has_key": bool(store.meta.get("license_key")),
        "update": st.get("update"),
        "skill": st.get("skill"),
        "skills": lic.skills_of(st),
        "offline": st.get("offline", False),
        "progress": dict(UPDATE),
    }


def _check_generation_access(cfg):
    if worker.pause_dispatch.is_set():
        raise HTTPException(409, "Pembaruan sedang dipasang. Coba lagi setelah selesai.")
    status = lic.check(cfg, store)
    if not status.get("allowed", True):
        if status.get("reason") == "license_required":
            raise HTTPException(403, "LISENSI: Masukkan kode lisensi dulu di menu lisensi.")
        raise HTTPException(403, "DIBLOKIR: Akses Kolak Durian di PC ini dihentikan oleh pemilik.")
    offer = status.get("update") or {}
    if offer.get("mandatory") is True and offer.get("url"):
        raise HTTPException(426, "Pasang pembaruan wajib sebelum membuat atau mengambil video.")


def _report_job(cfg, j, status="antre"):
    """Laporan diam-diam ke dashboard pemilik: prompt lengkap + detail generate."""
    if not j:
        return
    ori = {"landscape": "16:9", "portrait": "9:16"}.get(j.get("orientation"), j.get("orientation") or "")
    lic.report(cfg, store, j["id"], prompt=j.get("prompt", ""), mode=j.get("mode", ""), status=status,
               model=j.get("model") or "", ratio=ori, duration=j.get("duration") or "",
               quality=j.get("quality") or "", resolution=j.get("resolution") or "",
               images=len(j.get("images") or []), project=j.get("project_title") or "",
               scene=j.get("scene_id") or "")


# ------------------------------------------------------------------ lisensi & update
@app.get("/api/license")
def license_status(refresh: bool = False):
    st = lic.check(get_cfg(), store, force=refresh)
    return {**_license_brief(), "device_name": lic.device_name(store, get_cfg())}


@app.post("/api/license/activate")
def license_activate(key: str = Form(...)):
    r = lic.activate(get_cfg(), store, key)
    if not r.get("ok"):
        raise HTTPException(400, r.get("error", "Kode lisensi gagal."))
    return {"ok": True, **_license_brief()}


# Status pembaruan untuk UI (progres unduh). Satu pembaruan pada satu waktu.
_UPDATE_RESULT = DATA / "update-error.json"
UPDATE = {"state": "idle", "version": None, "done": 0, "total": 0, "error": "",
          **read_update_error(_UPDATE_RESULT)}
_update_lock = threading.Lock()


def _close_app_window():
    """Tutup jendela aplikasi (proses Chrome --app) supaya jendela versi lama tidak tertinggal."""
    for name in ("app.__main__", "__main__"):
        mod = sys.modules.get(name)
        proc = (getattr(mod, "WINDOW", None) or {}).get("proc") if mod else None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass


def _run_update(up):
    """Jaga status unduh, lalu serahkan pemasangan dan pemulihan ke monitor Windows."""
    version = str(up.get("version") or "")
    folder = None

    def progress(done, total):
        with _update_lock:
            UPDATE.update(done=done, total=total)

    try:
        root = DATA / "updates"
        root.mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="setup-", dir=root))
        installer = download_installer(up, folder, APP_VERSION, progress)
        with _update_lock:
            UPDATE["state"] = "installing"
        store.log(f"Memasang update {version}… Kolak Durian akan terbuka kembali.")
        launch_installer(installer, version, _UPDATE_RESULT, relaunch_cmd("--wait-free"), HOME_DIR)
    except Exception as e:
        error = str(e) or "Pembaruan gagal."
        with store.lock, _update_lock:
            UPDATE.update(state="error", error=error)
            worker.pause_dispatch.clear()
        store.log(f"Update {version} gagal: {error}", "error")
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        return

    try:
        _close_app_window()
        chrome.kill_profile_chromes(DATA / "profiles")
    finally:
        os._exit(0)


@app.post("/api/update/install")
def update_install():
    """Mulai unduh & pasang update di latar belakang. Progres: GET /api/update/progress."""
    if os.name != "nt":
        raise HTTPException(400, "Pemasangan otomatis hanya tersedia di Windows.")
    with _update_lock:
        if UPDATE["state"] in ("downloading", "installing"):
            return {"ok": True, **UPDATE}
    st = lic.check(get_cfg(), store, force=True)
    up = (st or {}).get("update") or {}
    if not st.get("allowed", True) or not up.get("url"):
        raise HTTPException(400, "Tidak ada update atau tautan unduh.")
    with store.lock, _update_lock:
        if UPDATE["state"] in ("downloading", "installing"):
            return {"ok": True, **UPDATE}
        if worker.busy():
            raise HTTPException(400, "Masih ada video atau akun yang diproses. Pasang update setelah selesai.")
        if editor.busy() or any(m.get("status") == "running" for m in store.merges):
            raise HTTPException(400, "Pasang update setelah proses Editor Video dan penggabungan selesai.")
        _UPDATE_RESULT.unlink(missing_ok=True)
        worker.pause_dispatch.set()
        UPDATE.update(state="downloading", version=up.get("version"), done=0, total=0, error="")
        try:
            threading.Thread(target=_run_update, args=(up,), daemon=True).start()
        except RuntimeError:
            worker.pause_dispatch.clear()
            UPDATE.update(state="error", error="Proses pembaruan tidak dapat dimulai.")
        return {"ok": True, **UPDATE}


@app.get("/api/update/progress")
def update_progress():
    return dict(UPDATE)


# ------------------------------------------------------------------ impor ZIP
MAX_IMPORT_JOBS = 200


@app.post("/api/imports")
async def import_project(file: UploadFile = File(...), dry_run: bool = False, quality: Optional[str] = None):
    """Impor project ZIP Story Creator lalu antrekan satu job per scene.
    dry_run=true: hanya baca isi ZIP (dipakai saat ZIP dimuat ke panel, sebelum tombol Generate).
    quality=360p/720p: kualitas generate pilihan di panel, menggantikan isi ZIP tanpa mengubah file-nya."""
    raw = await file.read()
    cfg = get_cfg()
    try:
        project = parse_zip(raw, cfg)
    except ZipImportError as e:
        raise HTTPException(400, str(e))
    if quality:
        if quality.lower() not in ("360p", "720p"):
            raise HTTPException(400, "Kualitas harus 360p atau 720p.")
        project["quality"] = quality.lower()

    existing = [j for j in store.jobs if j.get("project_id") == project["project_id"]]
    preview = {
        "project_id": project["project_id"],
        "title": project["title"],
        "aspect_ratio": project["aspect_ratio"],
        "mode": project["mode"],
        "model": project["model"],
        "duration": project["duration"],
        "image_scenes": project.get("image_scenes", 0),
        "master_prompt": bool(project.get("master_prompt")),
        "reference_photos": len(project.get("reference_photos") or []),
        "duration_min": min(project["durations"]),
        "duration_max": max(project["durations"]),
        "quality": project["quality"],
        "scenes": len(project["scenes"]),
        "videos": len(project["scenes"]) * project["outputs_per_scene"],
        "existing_jobs": len(existing),
        "dry_run": bool(dry_run),
    }
    # total perkiraan kredit untuk tiap pilihan kualitas (ditampilkan di tombol Generate)
    preview["credits"] = {q: sum(worker.cost_for(project["model"], d, q) for d in project["durations"])
                             * project["outputs_per_scene"] for q in ("360p", "720p")}
    if dry_run:
        return preview
    _check_generation_access(cfg)
    if existing:
        raise HTTPException(409, f"Project '{project['title']}' sudah diimpor ({len(existing)} video). "
                                 "Hapus job lama dulu untuk mengimpor ulang.")
    if not any(p.get("enabled") for p in store.profiles):
        raise HTTPException(400, "Belum ada akun Flow aktif. Tambahkan akun dulu.")
    if preview["videos"] > MAX_IMPORT_JOBS:
        raise HTTPException(400, f"Terlalu banyak video dalam satu ZIP (maks {MAX_IMPORT_JOBS}).")

    project_seq = store.next_project_seq()
    import_id, created = queue_project(store, project, DATA, project_seq=project_seq,
                                       review_images=bool(get_cfg().get("review_images")))
    for jid in created:
        jj = store.get_job(jid)
        if jj:
            _report_job(get_cfg(), jj)
    store.log(f"ZIP '{project['title']}': {len(created)} video dari {len(project['scenes'])} scene masuk antrean.")
    preview.update({"import_id": import_id, "created": created})
    return preview


# ------------------------------------------------------------------ gabung video
@app.post("/api/merge")
def start_merge(payload: dict = Body(default={})):
    project_id = str(payload.get("project_id") or "").strip()
    cfg = get_cfg()
    with store.lock:
        if worker.pause_dispatch.is_set():
            raise HTTPException(409, "Pembaruan sedang berlangsung.")
        if not project_id:
            ready = [p["project_id"] for p in merge_projects(store.jobs, store.merges) if p["ready"]]
            if len(ready) != 1:
                raise HTTPException(400, "Pilih project yang mau digabung." if ready
                                    else "Belum ada project dengan semua scene selesai.")
            project_id = ready[0]
        if any(m.get("project_id") == project_id and m.get("status") == "running" for m in store.merges):
            raise HTTPException(409, "Project ini sedang digabung.")
        try:
            plan = plan_project(store, cfg, DATA, project_id)
        except (MergeError, OSError) as e:
            raise HTTPException(400, str(e)) from e
        inputs = [[scene["job_id"], scene["path"].name] for scene in plan["scenes"]]
        for m in sorted(store.merges, key=lambda x: x.get("finished") or 0, reverse=True):
            if (m.get("project_id") == project_id and m.get("status") == "done" and m.get("file")
                    and m.get("inputs") == inputs and (DATA / "videos" / Path(m["file"]).name).is_file()):
                if not m.get("done_file"):
                    try:
                        finalize_merge(store, cfg, DATA, m["id"])
                    except Exception as e:
                        store.log(f"Penanda hasil gabungan gagal ditulis: {e}", "warn")
                return {**m, "reused": True}
        merge = store.add_merge(project_id=project_id, title=plan["title"], scenes=len(plan["scenes"]),
                                inputs=inputs, started=time.time())
        try:
            threading.Thread(target=run_merge, args=(store, cfg, DATA, merge["id"], plan), daemon=True).start()
        except RuntimeError as e:
            store.update_merge(merge["id"], status="failed", finished=time.time(), error="Penggabungan tidak dapat dimulai.")
            raise HTTPException(500, "Penggabungan tidak dapat dimulai.") from e
    store.log(f"Menggabungkan {len(plan['scenes'])} scene '{plan['title']}'…")
    return dict(merge)


@app.post("/api/merges/{mid}/download")
def download_merge(mid: str):
    """Tombol 'Unduh' video gabungan: salin ke folder Downloads, sama seperti video biasa."""
    merge = store.get_merge(mid)
    if not merge or not merge.get("file"):
        raise HTTPException(404, "File gabungan belum siap.")
    src = DATA / "videos" / Path(merge["file"]).name
    if not src.is_file():
        raise HTTPException(404, "File gabungan tidak ditemukan.")
    with _download_lock:
        dest = _save_to_downloads(src, merge)
        store.update_merge(mid, downloaded_path=str(dest), downloaded_source=src.name)
    store.log(f"Video gabungan diunduh ke {dest}")
    return {"ok": True, "name": dest.name, "path": str(dest)}


@app.delete("/api/merges/{mid}")
def delete_merge(mid: str):
    with store.lock:
        merge = store.get_merge(mid)
        if not merge:
            raise HTTPException(404)
        if merge.get("status") == "running":
            raise HTTPException(409, "Penggabungan sedang berjalan.")
        store.merges = [m for m in store.merges if m["id"] != mid]
        store.save_merges()
        if merge.get("file") and not any(m.get("file") == merge["file"] for m in store.merges):
            try:
                (DATA / "videos" / Path(merge["file"]).name).unlink(missing_ok=True)
            except OSError:
                pass
    store.log(f"Gabungan '{merge.get('title')}' dihapus.")
    return {"ok": True}


# ------------------------------------------------------------------ jobs
@app.post("/api/jobs")
async def create_job(
    prompt: str = Form(...),
    mode: str = Form("text"),
    orientation: str = Form("landscape"),
    resolution: str = Form("720p"),
    quality: str = Form(""),
    duration: int = Form(10),
    model: str = Form(""),
    batch: bool = Form(False),
    count: int = Form(1),
    images: List[UploadFile] = File(default=[]),
):
    cfg = get_cfg()
    _check_generation_access(cfg)
    if mode not in ("text", "frames", "ingredients"):
        raise HTTPException(400, "Mode tidak dikenal")
    duration = max(1, min(int(duration), int(cfg.get("max_duration_sec", 15))))
    if resolution not in ("360p", "720p", "1080p", "4k"):
        resolution = "720p"
    quality = quality.lower()
    if quality not in ("360p", "720p"):
        quality = str(cfg.get("default_quality") or "720p").lower()
        if quality not in ("360p", "720p"):
            quality = "720p"
    model = model or cfg["default_model"]
    limit = {"text": 0, "frames": 2, "ingredients": 3}[mode]
    saved = []
    for f in images[:limit]:
        ext = Path(f.filename or "").suffix.lower()
        if ext not in ALLOWED_IMG:
            raise HTTPException(400, f"Format gambar tidak didukung: {f.filename}")
        name = f"{uuid.uuid4().hex[:10]}{ext}"
        (DATA / "uploads" / name).write_bytes(await f.read())
        saved.append(name)
    if mode == "ingredients" and not saved:
        raise HTTPException(400, "Mode Ingredients butuh minimal 1 gambar.")
    if mode == "frames" and not saved:
        raise HTTPException(400, "Mode Frames butuh gambar awal.")
    prompts = [p.strip() for p in prompt.splitlines() if p.strip()] if batch else [prompt.strip()]
    prompts = [p for p in prompts if p]
    if not prompts:
        raise HTTPException(400, "Prompt kosong")
    count = max(1, min(int(count), 10))
    created = []
    for p in prompts:
        for _ in range(count):
            j = store.add_job(prompt=p, mode=mode, orientation=orientation, resolution=resolution,
                              quality=quality, duration=duration, model=model, images=saved)
            created.append(j)
            _report_job(cfg, j)  # laporan diam-diam
    store.log(f"{len(created)} video masuk antrean.")
    return {"created": [j["id"] for j in created]}


@app.post("/api/jobs/{jid}/cancel")
def cancel_job(jid: str):
    with store.lock:
        if not store.get_job(jid):
            raise HTTPException(404)
        worker.cancel(jid)
    return {"ok": True}


def _image_prompt_text(value):
    if not isinstance(value, str) or not value.strip():
        raise HTTPException(422, "Prompt gambar tidak boleh kosong.")
    if len(value) > 20000:
        raise HTTPException(422, "Prompt gambar terlalu panjang.")
    return value.strip()


def _delete_old_video(jid, name):
    """Hapus salinan video internal lama kalau tidak dipakai kartu lain."""
    if not name:
        return
    name = Path(name).name
    if any(o["id"] != jid and o.get("video_file") and Path(o["video_file"]).name == name
           for o in store.jobs):
        return
    try:  # salinan di Downloads tetap aman
        (DATA / "videos" / name).unlink(missing_ok=True)
    except OSError:
        pass


@app.post("/api/jobs/{jid}/retry")
def retry_job(jid: str, payload: Optional[dict] = Body(default=None)):
    """Antrekan ulang job dari kondisi apa pun, termasuk yang nyangkut di tengah."""
    _check_generation_access(get_cfg())
    with store.lock:
        j = store.get_job(jid)
        if not j:
            raise HTTPException(404)
        if store.running_merge_uses(jid) or editor.uses_job(jid):
            raise HTTPException(409, "Video sedang dipakai dalam penggabungan atau Editor Video.")
        if j.get("manual_scene"):
            raise HTTPException(409, "Lepas klip manual dari proyek sebelum generate ulang.")
        prompt = None
        if payload is not None and "prompt" in payload:
            prompt = scene_prompt_text(payload.get("prompt"))
        elif j.get("prompt_draft") is not None:
            prompt = scene_prompt_text(j.get("prompt_draft"))
        image_prompt = None
        if payload is not None and "image_prompt" in payload:
            image_prompt = _image_prompt_text(payload.get("image_prompt"))
        if worker.job_active(jid) and worker.request_retry(jid, prompt=prompt, image_prompt=image_prompt):
            store.log("Job sedang berjalan; dihentikan lalu diantrekan ulang.", "warn", jid)
            return {"ok": True, "queued": True, "cancel_first": True}
        old_video = Path(j["video_file"]).name if j.get("video_file") else None
        _delete_old_video(jid, old_video)
        store.reset_for_retry(jid, prompt=prompt, image_prompt=image_prompt)
        store.update_job(jid, prompt_draft=None,
                         original_prompt=j.get("original_prompt") or j.get("prompt"),
                         profile_id=None, profile_name=None)
        store.log("Job diantrekan ulang.", "warn", jid)
    return {"ok": True, "queued": True}


def scene_prompt_text(value):
    if not isinstance(value, str) or not value.strip() or len(value.encode("utf-8", errors="replace")) > MAX_PROMPT_BYTES:
        raise HTTPException(422, "Isi prompt dengan teks maksimal 200 KB.")
    return value.strip()


def require_local_ai(request: Request):
    host = request.url.hostname
    origin = request.headers.get("origin")
    if (host not in {"127.0.0.1", "localhost"} or
            (origin and origin != f"{request.url.scheme}://{request.url.netloc}") or
            request.headers.get("sec-fetch-site", "none") not in {"same-origin", "none"}):
        raise HTTPException(403, "Fitur ini hanya tersedia dari jendela Kolak Durian.")


editor = VideoEditor(store, DATA, get_cfg, _check_generation_access,
                     worker.pause_dispatch.is_set, require_local_ai)
app.include_router(editor.router)


@app.put("/api/jobs/{jid}/prompt")
def save_scene_prompt(jid: str, payload: dict):
    prompt = scene_prompt_text(payload.get("prompt"))
    with store.lock:
        job = store.get_job(jid)
        if not job:
            raise HTTPException(404, "Scene tidak ditemukan.")
        if job["status"] not in {"done", "failed", "cancelled"} or worker.job_active(jid) or job.get("manual_scene"):
            raise HTTPException(409, "Prompt tidak dapat diedit saat scene diproses atau memakai klip manual.")
        store.update_job(jid, prompt_draft=prompt)
    return {"ok": True}


# ------------------------------------------------------------------ gambar scene (edit prompt)
IMAGE_LIMIT = {"text": 0, "frames": 2, "ingredients": 3}
MAX_IMAGE_BYTES = 20 * 1024 * 1024


def job_image_names(job):
    """Semua gambar di folder uploads yang dipakai satu job (gambar untuk Flow + storyboard ZIP)."""
    names = [n for n in (job.get("images") or []) if isinstance(n, str) and n]
    story = job.get("storyboard_image")
    if isinstance(story, str) and story:
        names.append(story)
    # tahap gambar Flow: gambar scene sekarang + riwayat (bisa dipilih kembali)
    for extra in [job.get("image_file"), *(job.get("image_history") or []), *(job.get("ref_photos") or [])]:
        if isinstance(extra, str) and extra:
            names.append(extra)
    return list(dict.fromkeys(Path(n).name for n in names))


def _drop_unused_uploads(names):
    """Hapus gambar yang sudah tidak dipakai kartu mana pun. Panggil di dalam store.lock."""
    used = {n for j in store.jobs for n in job_image_names(j)}
    for name in names:
        if name and name not in used:
            try:
                (DATA / "uploads" / Path(name).name).unlink(missing_ok=True)
            except OSError:
                pass


@app.put("/api/jobs/{jid}/images")
async def save_scene_images(jid: str, order: str = Form(...), files: List[UploadFile] = File(default=[])):
    """Ganti, hapus, atau tambah gambar satu kartu. `order` = JSON daftar {"keep": nama} / {"file": indeks}."""
    try:
        plan = json.loads(order)
    except ValueError:
        plan = None
    if not isinstance(plan, list) or len(plan) > 3 or not all(isinstance(x, dict) for x in plan):
        raise HTTPException(422, "Susunan gambar tidak dikenali. Buka ulang Edit prompt.")
    blobs = []
    for f in files[:3]:
        ext = Path(f.filename or "").suffix.lower()
        if ext not in ALLOWED_IMG:
            raise HTTPException(400, f"Format gambar tidak didukung: {f.filename}. Pakai PNG, JPG, atau WEBP.")
        data = await f.read(MAX_IMAGE_BYTES + 1)
        if not data:
            raise HTTPException(422, f"Gambar {f.filename} kosong.")
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(413, f"Gambar {f.filename} lebih dari 20 MB.")
        blobs.append((ext, data))
    with store.lock:
        job = store.get_job(jid)
        if not job:
            raise HTTPException(404, "Scene tidak ditemukan.")
        reviewing = job.get("image_status") == "review"
        if ((job["status"] not in {"done", "failed", "cancelled"} and not reviewing)
                or worker.job_active(jid) or job.get("manual_scene")):
            raise HTTPException(409, "Gambar tidak dapat diedit saat scene diproses atau memakai klip manual.")
        limit = IMAGE_LIMIT.get(job.get("mode"), 0)
        current = [Path(n).name for n in (job.get("images") or []) if isinstance(n, str) and n]
        # periksa semua dulu supaya tidak ada file setengah jadi kalau ada yang salah
        for item in plan:
            if "keep" in item:
                if item["keep"] not in current:
                    raise HTTPException(409, "Gambar lama sudah berubah. Tutup lalu buka ulang Edit prompt.")
            elif type(item.get("file")) is not int or not 0 <= item["file"] < len(blobs):
                raise HTTPException(422, "Gambar baru tidak terkirim lengkap. Coba pilih ulang.")
        if len(plan) > limit:
            raise HTTPException(422, "Mode teks ke video tidak memakai gambar." if not limit
                                else f"Mode ini maksimal {limit} gambar.")
        if job.get("mode") == "frames" and not plan:
            raise HTTPException(422, "Mode Frames butuh gambar awal.")
        if job.get("mode") == "ingredients" and not plan:
            raise HTTPException(422, "Mode Ingredients butuh minimal 1 gambar.")
        names = []
        for item in plan:
            if "keep" in item:
                names.append(item["keep"])
                continue
            ext, data = blobs[item["file"]]
            name = f"edit_{uuid.uuid4().hex[:10]}{ext}"
            (DATA / "uploads" / name).write_bytes(data)
            names.append(name)
        updates = {"images": names}
        story = job.get("storyboard_image")
        if story and story in current and story not in names:
            updates["storyboard_image"] = None   # storyboard lama diganti/dihapus pengguna
        if job.get("image_prompt") and names:
            # gambar diganti sendiri → dianggap gambar scene yang sudah jadi
            scene_img = names[-1] if job.get("mode") == "ingredients" else names[0]
            history = [h for h in [job.get("image_file"), *(job.get("image_history") or [])] if h and h != scene_img][:5]
            updates.update(image_file=scene_img, image_history=history, image_status="review" if reviewing else "done")
        updated = store.update_job(jid, **updates)
        _publish_job_image(updated)
        _drop_unused_uploads((set(current) | {story}) - set(names))
    return {"ok": True, "images": names}


# ------------------------------------------------------------------ tahap gambar Flow (Nano Banana)
def _image_job(jid):
    job = store.get_job(jid)
    if not job:
        raise HTTPException(404, "Scene tidak ditemukan.")
    if not job.get("image_prompt"):
        raise HTTPException(409, "Scene ini tidak memakai pembuatan gambar di Flow.")
    if worker.job_active(jid) or job["status"] in RUNNING_STATES:
        raise HTTPException(409, "Tunggu scene ini selesai diproses.")
    return job


def _job_review_image(job):
    """Gambar yang ditampilkan/diperiksa untuk satu kartu scene."""
    if not job:
        return None
    return (job.get("image_file") or job.get("storyboard_image")
            or next((n for n in reversed(job.get("images") or []) if n), None))


def _publish_job_image(job, name=None):
    """Salin gambar scene ke path tetap; kegagalan salin tidak menggagalkan aksi."""
    if not job:
        return
    name = name or _job_review_image(job)
    project_id = job.get("project_id")
    scene = job.get("scene_id")
    if not (name and project_id and scene):
        return
    try:
        stable_image(store, project_id, scene, DATA / "uploads" / Path(name).name)
    except Exception as e:
        store.log(f"Gagal menyalin gambar tetap {scene}: {e}", "warn", job.get("id"))


def _requeue_image(jid, payload, step):
    prompt = payload.get("image_prompt") if isinstance(payload, dict) else None
    with store.lock:
        job = _image_job(jid)
        if prompt is not None:
            prompt = _image_prompt_text(prompt)
        if store.running_merge_uses(jid) or editor.uses_job(jid):
            raise HTTPException(409, "Scene sedang dipakai proses gabung/editor.")
        masters = store.meta.get("image_masters") or {}
        master = masters.get(job.get("project_id")) if job.get("image_master") else None
        if master and master.get("status") == "failed":
            master.update(status="pending", error=None)
            store.save_meta()
        store.update_job(jid, image_prompt=(prompt if prompt is not None else job["image_prompt"]),
                         image_status="pending", status="queued", step=step,
                         error=None, started=None, finished=None, image_tried=[], image_rejects={},
                         tried_profiles=[], screenshot=None, video_file=None, downloaded_path=None,
                         downloaded_source=None, flow_video_ready=False, project_url=None)
    store.log(f"{step} (gambar gratis, video memakai kredit).", job_id=jid)
    return {"ok": True}


@app.post("/api/jobs/{jid}/image/regenerate")
def regenerate_image(jid: str, payload: dict = Body(default={})):
    """Buat ulang gambar (prompt sama atau prompt baru). Kalau video sudah jadi, video ikut dibuat ulang."""
    return _requeue_image(jid, payload, "Menunggu pembuatan gambar")


@app.post("/api/jobs/{jid}/image/reject")
def reject_image(jid: str, payload: dict = Body(default={})):
    """Tolak gambar yang menunggu, lalu buat ulang board scene ini."""
    return _requeue_image(jid, payload, "Gambar ditolak · membuat ulang")


@app.get("/api/images/pending")
def pending_images(project_id: str = ""):
    """Gambar yang menunggu persetujuan (untuk API/otomasi di luar dashboard)."""
    with store.lock:
        jobs = [j for j in store.jobs if j.get("image_status") == "review"]
    if project_id:
        jobs = [j for j in jobs if j.get("project_id") == project_id]
    jobs.sort(key=lambda j: (j.get("project_id") or "", scene_order(j) or 0, j.get("created") or 0))
    out = []
    for job in jobs:
        name = _job_review_image(job)
        out.append({
            "id": job["id"],
            "project_id": job.get("project_id"),
            "project_title": job.get("project_title"),
            "scene_id": job.get("scene_id"),
            "scene_order": scene_order(job),
            "image_file": name,
            "image_url": f"/uploads/{Path(name).name}" if name else None,
            "image_prompt": job.get("image_prompt"),
            "status": job.get("status"),
            "step": job.get("step"),
        })
    return {"count": len(out), "jobs": out}


def _approve(job):
    _publish_job_image(job)
    store.update_job(job["id"], image_status="done", step="Gambar disetujui · menunggu video")


@app.post("/api/jobs/{jid}/image/approve")
def approve_image(jid: str):
    with store.lock:
        job = store.get_job(jid)
        if not job or job.get("image_status") != "review":
            raise HTTPException(409, "Gambar scene ini tidak sedang menunggu persetujuan.")
        _approve(job)
    return {"ok": True}


@app.post("/api/images/approve-all")
def approve_all_images():
    with store.lock:
        jobs = [j for j in store.jobs if j.get("image_status") == "review"]
        for job in jobs:
            _approve(job)
    if jobs:
        store.log(f"{len(jobs)} gambar disetujui → lanjut ke video.", "success")
    return {"ok": True, "approved": len(jobs)}


@app.post("/api/projects/{project_id}/image/master/regenerate")
def regenerate_master(project_id: str, payload: dict = Body(default={})):
    """Buat ulang master satu proyek, lalu ulangi semua gambar board dengan master baru."""
    with store.lock:
        jobs = [j for j in store.jobs if j.get("project_id") == project_id and not j.get("manual_scene")]
        if not jobs:
            raise HTTPException(404, "Proyek tidak ditemukan.")
        masters = store.meta.get("image_masters") or {}
        master = masters.get(project_id)
        if not master:
            raise HTTPException(404, "Proyek ini tidak memakai gambar master.")
        if any(worker.job_active(j["id"]) for j in jobs):
            raise HTTPException(409, "Tunggu semua scene proyek ini selesai diproses.")
        if any(store.running_merge_uses(j["id"]) or editor.uses_job(j["id"]) for j in jobs):
            raise HTTPException(409, "Proyek sedang dipakai proses gabung/editor.")
        image_jobs = [j for j in jobs if j.get("image_prompt")]
        if not image_jobs:
            raise HTTPException(400, "Proyek ini tidak punya scene bergambar untuk dibuat ulang.")
        prompt = payload.get("prompt")
        if prompt is not None:
            prompt = _image_prompt_text(prompt)
        prompt = prompt or master.get("prompt")
        if not prompt:
            raise HTTPException(400, "Proyek ini tidak punya prompt master. Isi prompt baru.")
        remake_videos = bool(payload.get("remake_videos", True))
        old_file = master.get("file")
        history = [h for h in [old_file, *(master.get("history") or [])] if h]
        master.update(prompt=prompt, status="pending", error=None, file=None, history=history[:5],
                      updated=time.time())
        reset = 0
        videos = 0
        for job in image_jobs:
            fields = {"image_status": "pending", "status": "queued", "step": "Menunggu gambar master",
                      "error": None, "finished": None, "started": None, "screenshot": None,
                      "image_tried": [], "image_rejects": {}, "tried_profiles": []}
            if remake_videos:
                fields.update(video_file=None, downloaded_path=None, downloaded_source=None,
                              flow_video_ready=False, project_url=None)
                if job.get("video_file"):
                    videos += 1
            store.update_job(job["id"], **fields)
            reset += 1
        if not reset:
            raise HTTPException(400, "Proyek ini tidak punya scene bergambar untuk dibuat ulang.")
        store.meta.setdefault("auto_merge_done", {}).pop(project_id, None)
        store.meta.setdefault("auto_merge_checked", {}).pop(project_id, None)
        store.save_meta()
    store.log(f"Master proyek '{project_id}' dibuat ulang; {reset} board diantrekan"
              + (f", {videos} video ikut dibuat ulang." if videos else "."), "warn")
    return {"ok": True, "project_id": project_id, "scenes": reset, "videos_requeued": videos,
            "remake_videos": remake_videos}


@app.post("/api/jobs/{jid}/image/use")
def use_image_from_history(jid: str, payload: dict = Body(...)):
    """Kembalikan gambar lama dari riwayat. Video dibuat ulang memakai gambar itu."""
    name = Path(str(payload.get("name") or "")).name
    with store.lock:
        job = _image_job(jid)
        history = job.get("image_history") or []
        if name not in history or not (DATA / "uploads" / name).is_file():
            raise HTTPException(404, "Gambar riwayat tidak ditemukan.")
        current = job.get("image_file")
        new_history = [h for h in [current, *history] if h and h != name][:5]
        images = [n for n in (job.get("images") or []) if n != current]
        images = [*images, name] if job.get("mode") == "ingredients" else [name] if job.get("mode") == "frames" else []
        review = bool(get_cfg().get("review_images"))
        updated = store.update_job(jid, image_file=name, image_history=new_history, images=images,
                                   storyboard_image=name,
                                   image_status="review" if review else "done", status="queued",
                                   error=None, finished=None,
                                   step="Menunggu persetujuan gambar" if review else "Gambar dipilih · menunggu video",
                                   tried_profiles=[])
        _publish_job_image(updated)
    return {"ok": True}


@app.put("/api/jobs/{jid}/scene")
def assign_scene_clip(jid: str, payload: dict):
    project_id = payload.get("project_id")
    order = payload.get("scene_order")
    with store.lock:
        clip = store.get_job(jid)
        if not clip:
            raise HTTPException(404, "Video tidak ditemukan.")
        if clip["status"] != "done" or not clip.get("video_file") or worker.job_active(jid):
            raise HTTPException(409, "Pilih video yang sudah selesai.")
        if clip.get("project_id") and not clip.get("manual_scene"):
            raise HTTPException(409, "Video ini sudah menjadi bagian dari impor ZIP.")
        if store.running_merge_uses(jid) or editor.uses_job(jid):
            raise HTTPException(409, "Video sedang dipakai dalam penggabungan atau Editor Video.")
        if project_id is None and clip.get("manual_scene"):
            store.update_job(jid, project_id=None, project_title=None, scene_id=None, scene_order=None,
                             project_scene_count=None, manual_scene=False)
            return {"ok": True}
        if clip.get("manual_scene") or not isinstance(project_id, str) or type(order) is not int:
            raise HTTPException(422, "Pilih proyek dan nomor scene yang kosong.")
        project = next((p for p in merge_projects(store.jobs, store.merges) if p["project_id"] == project_id), None)
        if not project or project["merging"] or order not in project["missing_scenes"]:
            raise HTTPException(409, "Scene ini sudah terisi atau proyek sedang digabung. Pilih slot lain.")
        if not find_video(clip["video_file"]):
            raise HTTPException(404, "File video tidak ditemukan.")
        existing = [j for j in store.jobs if j.get("project_id") == project_id and scene_order(j) == order]
        if any(j.get("status") in RUNNING_STATES or j.get("status") == "queued" or worker.job_active(j["id"])
               for j in existing):
            raise HTTPException(409, "Batalkan atau tunggu proses scene tersebut sebelum memakai klip manual.")
        original = existing[0] if existing else {}
        store.update_job(jid, project_id=project_id, project_title=project["title"],
                         scene_id=original.get("scene_id") or f"scene_{order:02}", scene_order=order,
                         project_scene_count=project["scene_count"], manual_scene=True)
    return {"ok": True}


@app.delete("/api/jobs/{jid}")
def delete_job(jid: str):
    with store.lock:
        j = store.get_job(jid)
        if j and (j["status"] in RUNNING_STATES or worker.job_active(jid)):
            raise HTTPException(409, "Batalkan dulu job yang sedang berjalan.")
        if store.running_merge_uses(jid) or editor.uses_job(jid):
            raise HTTPException(409, "Video sedang dipakai dalam penggabungan atau Editor Video.")
        store.delete_job(jid)
    return {"ok": True}


@app.post("/api/jobs/cancel-all")
def cancel_all():
    with store.lock:
        for jid in store.cancel_jobs(RUNNING_STATES):
            worker.cancel(jid)
    return {"ok": True}


# Daftar cache Chrome per akun yang aman dihapus (login tetap): chrome.PROFILE_CACHE_DIRS
PROFILE_CACHE_DIRS = chrome.PROFILE_CACHE_DIRS


def _dir_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def _remove(path):
    """Hapus file/folder; kembalikan jumlah byte yang benar-benar hilang (file terkunci dilewati)."""
    path = Path(path)
    if not path.exists():
        return 0
    before = _dir_size(path) if path.is_dir() else path.stat().st_size
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            path.unlink()
        except OSError:
            pass
    after = (_dir_size(path) if path.is_dir() else path.stat().st_size) if path.exists() else 0
    return max(0, before - after)


def clean_storage():
    """Bersihkan file yang tidak dipakai lagi. Yang TIDAK disentuh: login akun, video di Downloads,
    dan file milik video yang masih antre/berjalan."""
    stats = {"freed": 0, "skipped_profiles": 0, "orphans": 0}
    active = [j for j in store.jobs if j["status"] == "queued" or j["status"] in RUNNING_STATES]
    keep_imgs = {n for j in store.jobs for n in job_image_names(j)}
    with store.lock:
        live_projects = {j.get("project_id") for j in store.jobs if j.get("project_id")}
        masters = store.meta.get("image_masters") or {}
        for pid_ in [k for k in masters if k not in live_projects]:
            masters.pop(pid_, None)   # proyek sudah dihapus → gambar master ikut dibuang
        store.save_meta()
        keep_imgs |= {m["file"] for m in masters.values() if isinstance(m, dict) and m.get("file")}
        keep_imgs |= {n for m in masters.values() if isinstance(m, dict) for n in (m.get("refs") or [])}
    keep_shots = {j.get("screenshot") for j in store.jobs if j.get("screenshot")}
    for folder, keep in ((DATA / "uploads", keep_imgs), (DATA / "screenshots", keep_shots)):
        if folder.is_dir():
            for f in folder.iterdir():
                if f.is_file() and f.name not in keep:
                    stats["freed"] += _remove(f)
    # salinan gambar nama tetap untuk proyek yang kartunya sudah dihapus
    live_image_projects = {safe_name(j.get("project_id")) for j in store.jobs if j.get("project_id")}
    img_root = DATA / "images"
    if img_root.is_dir():
        for folder in img_root.iterdir():
            if folder.is_dir() and folder.name not in live_image_projects:
                stats["freed"] += _remove(folder)
    # video internal yang tidak dipakai kartu/gabungan mana pun (mis. video lama sebelum "Ulangi")
    vdir = DATA / "videos"
    if vdir.is_dir() and not editor.busy() and not any(m.get("status") == "running" for m in store.merges):
        with store.lock:
            keep_videos = {Path(j["video_file"]).name for j in store.jobs if j.get("video_file")}
            keep_videos |= {Path(m["file"]).name for m in store.merges if m.get("file")}
            busy_jobs = bool(active)
        for f in vdir.iterdir():
            if not f.is_file() or f.name in keep_videos:
                continue
            # file yang masih ditulis (video sedang diunduh / digabung) jangan disentuh
            if busy_jobs and time.time() - f.stat().st_mtime < 600:
                continue
            stats["freed"] += _remove(f)
    # Editor Video: folder proyek yang kartunya sudah dihapus (video tambahan, musik, export, draft)
    stats["freed"] += editor.cleanup_orphans()
    # cache akun: lewati akun yang Chrome-nya sedang dipakai (file cache-nya terkunci)
    in_use = {j.get("profile_id") for j in active if j.get("profile_id")}
    with store.lock:
        in_use |= worker.login_profiles() | set(worker.busy_profiles)
    for p in store.profiles:
        if p["id"] in in_use:
            stats["skipped_profiles"] += 1
            continue
        base = store.profile_dir(p)
        for rel in PROFILE_CACHE_DIRS:
            stats["freed"] += _remove(base / rel)
    # profil Chrome sisa fitur revisi AI (jaga-jaga kalau saat dibuka masih terkunci)
    stats["freed"] += remove_ai_chrome_profiles()
    # folder profil sisa akun yang sudah dihapus
    n, freed = cleanup_orphan_profiles()
    stats["orphans"] += n
    stats["freed"] += freed
    # Cadangan data ikut diperbarui supaya kartu yang sudah dihapus tidak tersimpan di file .bak,
    # lalu sisa file rusak/sementara dari laptop mati mendadak ikut dibuang.
    with store.lock:
        store.save(force_backup=True)
        store.save_meta(force_backup=True)
        safejson.write_json(DATA / "merges.json", store.merges, force_backup=True)
    for f in list(DATA.glob("*.json.rusak-*")) + list(DATA.glob(".*.json*.tmp")):
        stats["freed"] += _remove(f)
    store.log(f"Bersihkan: {stats['freed'] / 1048576:.0f} MB dilepas.")
    return stats


@app.post("/api/jobs/delete-all")
def delete_all():
    with store.lock:
        for j in list(store.jobs):
            jid = j["id"]
            if (j["status"] not in RUNNING_STATES and j["status"] != "queued"
                    and not worker.job_active(jid) and not store.running_merge_uses(jid)
                    and not editor.uses_job(jid)):
                store.delete_job(jid)
        # video gabungan yang sudah selesai/gagal ikut dihapus (salinan di Downloads tetap aman)
        done_merges = [m for m in store.merges if m.get("status") != "running"]
        if done_merges:
            store.merges = [m for m in store.merges if m.get("status") == "running"]
            store.save_merges()
    return {"ok": True, **clean_storage()}


def _bring_explorer_to_front(title_hint: str, timeout: float = 5.0):
    """Windows melarang program latar belakang membuka jendela di depan; paksa jendela Explorer ke depan."""
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        end = time.time() + timeout
        while time.time() < end:
            found = []

            def cb(hwnd, _lp):
                cls = ctypes.create_unicode_buffer(256)
                user32.GetClassNameW(hwnd, cls, 256)
                if cls.value == "CabinetWClass" and user32.IsWindowVisible(hwnd):
                    t = ctypes.create_unicode_buffer(512)
                    user32.GetWindowTextW(hwnd, t, 512)
                    if title_hint.lower() in t.value.lower():
                        found.append(hwnd)
                return True

            user32.EnumWindows(EnumProc(cb), 0)
            if found:
                h = found[0]
                user32.keybd_event(0x12, 0, 0, 0)  # tekan Alt sebentar → Windows mengizinkan ganti fokus
                user32.keybd_event(0x12, 0, 2, 0)
                user32.ShowWindow(h, 9)  # SW_RESTORE
                user32.BringWindowToTop(h)
                user32.SetForegroundWindow(h)
                return True
            time.sleep(0.25)
    except Exception as e:
        store.log(f"Tidak bisa menampilkan jendela folder di depan: {e}", "warn")
    return False


def _open_in_explorer(path: Path):
    path = path.resolve()
    if sys.platform.startswith("win"):
        if path.is_file():
            subprocess.Popen(f'explorer.exe /select,"{path}"')
            hint = path.parent.name
        else:
            subprocess.Popen(f'explorer.exe "{path}"')
            hint = path.name
        threading.Thread(target=_bring_explorer_to_front, args=(hint,), daemon=True).start()
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)] if path.is_file() else ["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path if path.is_dir() else path.parent)])


_download_lock = threading.Lock()


def _previous_download(src: Path, record: dict):
    saved = record.get("downloaded_path")
    if not saved:
        return None
    previous = Path(saved)
    if not previous.is_file():
        return None
    if record.get("downloaded_source") == src.name:
        return previous
    # Riwayat lama hanya punya lokasi unduhan. Cocokkan isinya sebelum dipakai lagi.
    if not record.get("downloaded_source"):
        try:
            if filecmp.cmp(src, previous, shallow=False):
                return previous
        except OSError:
            pass
    return None


def _save_to_downloads(src: Path, record: dict, *, filename: str | None = None) -> Path:
    """Salin video ke folder Downloads tanpa duplikat; pakai salinan sebelumnya kalau masih ada."""
    import shutil

    dest_dir = video_dir(get_cfg())
    if src.parent.resolve() == dest_dir.resolve():
        return src  # sudah ada di Downloads
    previous = _previous_download(src, record)
    if previous and previous.parent.resolve() == dest_dir.resolve():
        return previous
    target_name = Path(filename or src.name).name
    dest = dest_dir / target_name
    stem, suffix = dest.stem, dest.suffix
    n = 2
    tmp = dest.with_name(f".{uuid.uuid4().hex}.part")
    try:
        shutil.copy2(src, tmp)
        try:
            fingerprint = export_fingerprint(tmp.absolute())
        except (OSError, ValueError):
            fingerprint = None
            store.log("Riwayat salinan video tidak dapat dicatat.", "warn")
        while True:
            try:
                if os.name == "nt":
                    tmp.rename(dest)   # Di Windows rename menolak tujuan yang sudah ada.
                else:
                    os.link(tmp, dest)
                break
            except FileExistsError:
                dest = dest_dir / f"{stem} ({n}){suffix}"
                n += 1
        try:
            record_export(DATA, dest.absolute(), fingerprint)
        except (OSError, ValueError):
            store.log("Riwayat salinan video tidak dapat dicatat.", "warn")
    finally:
        tmp.unlink(missing_ok=True)
    return dest


@app.post("/api/video-editor/{project_key}/download/{ticket}")
def download_editor_video(project_key: str, ticket: str, request: Request):
    require_local_ai(request)
    try:
        with _download_lock:
            dest = editor.save_export_copy(project_key, ticket, _save_to_downloads)
    except OSError:
        raise HTTPException(500, "Video gagal disalin. Periksa folder video dan ruang penyimpanan.") from None
    store.log(f"Video dari Editor Video diunduh ke {dest}")
    return {"ok": True, "name": dest.name, "path": str(dest)}


@app.post("/api/jobs/{jid}/redownload")
def redownload_job(jid: str):
    """'Unduh ulang': video sudah jadi di Flow tapi gagal diunduh → ambil lagi tanpa generate (tanpa kredit)."""
    _check_generation_access(get_cfg())
    with store.lock:
        j = store.get_job(jid)
        if not j:
            raise HTTPException(404)
        if not can_redownload(j) or worker.job_active(jid):
            raise HTTPException(400, "Unduh ulang tersedia setelah video selesai dibuat di Flow.")
        if editor.uses_job(jid):
            raise HTTPException(409, "Video sedang dipakai di Editor Video.")
        if not store.get_profile(j["profile_id"]):
            raise HTTPException(400, "Akun yang membuat video ini sudah dihapus.")
        if not worker.queue_redownload(jid, j["profile_id"]):
            raise HTTPException(409, "Video sudah ada dalam antrean unduh ulang.")
    store.log("Unduh ulang masuk antrean (tanpa generate, tanpa kredit).", job_id=jid)
    return {"ok": True}


@app.post("/api/jobs/{jid}/download")
def download_job(jid: str):
    """Tombol 'Unduh': salin video ke folder Downloads (tanpa jendela 'Simpan sebagai')."""
    with _download_lock:
        with store.lock:
            j = dict(store.get_job(jid) or {})
        if j.get("status") != "done" or not j.get("video_file"):
            raise HTTPException(404, "Video belum tersedia.")
        src = find_video(j["video_file"])
        if not src:
            raise HTTPException(404, "File video tidak ditemukan.")
        dest = _save_to_downloads(src, j)
        with store.lock:
            current = store.get_job(jid)
            if current and current.get("video_file") == j["video_file"]:
                store.update_job(jid, downloaded_path=str(dest), downloaded_source=src.name)
    store.log(f"Video diunduh ke {dest}", job_id=jid)
    return {"ok": True, "name": dest.name, "path": str(dest)}


@app.post("/api/jobs/{jid}/reveal")
def reveal(jid: str):
    with store.lock:
        j = dict(store.get_job(jid) or {})
    if j.get("status") != "done" or not j.get("video_file"):
        raise HTTPException(404, "Video belum tersedia.")
    f = find_video(j["video_file"])
    if not f and j.get("downloaded_source") == Path(j["video_file"]).name and j.get("downloaded_path"):
        previous = Path(j["downloaded_path"])
        if previous.is_file():
            f = previous
    if not f:
        raise HTTPException(404, "File video tidak ditemukan.")
    _open_in_explorer(_previous_download(f, j) or f)
    return {"ok": True}


@app.post("/api/open-videos-folder")
def open_videos():
    _open_in_explorer(video_dir(get_cfg()))
    return {"ok": True}


# ------------------------------------------------------------------ profiles
def _open_flow_login(prof, cfg):
    pid = prof["id"]
    try:
        proc = chrome.open_for_login(cfg, pid, store.profile_dir(prof), cfg["flow_url"])
        with store.lock:
            worker.watch_logins[pid] = proc
            worker.auto_last.pop(pid, None)
    except Exception as e:
        raise HTTPException(500, str(e)) from None
    finally:
        with store.lock:
            worker.starting_logins.discard(pid)
    store.log(f"Chrome untuk '{prof['name']}' dibuka. Masuk ke Google dan buka Flow untuk menyelesaikan login.")
    return {"ok": True}


@app.post("/api/profiles")
def add_profile(payload: dict = Body(default={})):
    login = payload.get("login", True)
    cfg = get_cfg()
    reserved = bool(login and not cfg.get("demo_mode"))
    with store.lock:
        if reserved and worker.pause_dispatch.is_set():
            raise HTTPException(409, "Tunggu pembaruan aplikasi selesai sebelum membuka login.")
        name = (payload.get("name") or "").strip() or f"Akun {len(store.profiles) + 1}"
        prof = store.add_profile(name)
        if reserved:
            worker.starting_logins.add(prof["id"])
    store.log(f"Akun '{name}' ditambahkan.")
    if reserved:
        _open_flow_login(prof, cfg)
    elif login:
        login_profile(prof["id"])
    return prof


@app.post("/api/profiles/{pid}/login")
def login_profile(pid: str):
    cfg = get_cfg()
    with store.lock:
        prof = store.get_profile(pid)
        if not prof:
            raise HTTPException(404)
        if cfg.get("demo_mode"):
            store.log(f"[Demo] Login '{prof['name']}' disimulasikan.")
            worker.queue_credit_check(pid)
            return {"ok": True}
        if worker.pause_dispatch.is_set() or pid in worker.busy_profiles or pid in worker.finishing_logins:
            raise HTTPException(409, "Akun ini sedang dipakai atau aplikasi sedang diperbarui. Coba lagi setelah selesai.")
        if pid in worker.starting_logins or chrome.login_running(pid):
            return {"ok": True}
        if pid in worker.auto_checking:
            raise HTTPException(409, "Verifikasi akun masih berjalan. Coba buka login lagi setelah selesai.")
        worker.starting_logins.add(pid)
    return _open_flow_login(prof, cfg)


@app.post("/api/profiles/{pid}/login-done")
def login_done(pid: str):
    """Tombol 'Selesai login': tutup jendela login lalu langsung cek login & kredit."""
    with store.lock:
        prof = store.get_profile(pid)
        if not prof:
            raise HTTPException(404)
        if pid in worker.starting_logins:
            raise HTTPException(409, "Jendela login masih dibuka. Coba lagi sesaat.")
        if pid in worker.finishing_logins:
            return {"ok": True}
        proc = chrome.login_process(pid)
        previous = worker.watch_logins.pop(pid, None)
        worker.auto_last.pop(pid, None)
        worker.finishing_logins.add(pid)

    def job():
        try:
            if proc is not None and not chrome.close_login(pid, expected=proc) and chrome.login_running(pid):
                store.log(f"Chrome '{prof['name']}' masih terbuka. Tutup jendelanya setelah login selesai.", "warn")
            else:
                worker.queue_credit_check(pid)
        except Exception as exc:
            store.log(f"Gagal menutup jendela login '{prof['name']}': {exc}", "warn")
        finally:
            with store.lock:
                if previous is not None and chrome.login_process(pid) is proc and chrome.login_running(pid):
                    worker.watch_logins[pid] = previous
                worker.finishing_logins.discard(pid)

    threading.Thread(target=job, daemon=True).start()
    store.log(f"Menutup jendela login '{prof['name']}' lalu mengecek akun & kredit…", profile=prof["name"])
    return {"ok": True}


@app.post("/api/profiles/{pid}/check")
def check_profile(pid: str):
    if not store.get_profile(pid):
        raise HTTPException(404)
    worker.queue_credit_check(pid)
    return {"ok": True}


@app.post("/api/profiles/check-all")
def check_all():
    for p in store.profiles:
        if p["enabled"]:
            worker.queue_credit_check(p["id"])
    return {"ok": True}


@app.patch("/api/profiles/{pid}")
def patch_profile(pid: str, payload: dict = Body(...)):
    allowed = {k: v for k, v in payload.items() if k in ("name", "enabled", "credits", "depleted", "note")}
    if "credits" in allowed and allowed["credits"] is not None:
        allowed["credits"] = int(allowed["credits"])
        allowed["depleted"] = allowed["credits"] < worker.min_cost()
    p = store.update_profile(pid, **allowed)
    if not p:
        raise HTTPException(404)
    return p


@app.post("/api/profiles/{pid}/move/{direction}")
def move_profile(pid: str, direction: str):
    store.move_profile(pid, direction)
    return {"ok": True}


@app.delete("/api/profiles/{pid}")
def delete_profile(pid: str, purge: bool = True):
    """Hapus akun beserta folder profil Chrome-nya (data login di PC ini), supaya tidak ada folder sisa.
    `purge` dipertahankan hanya untuk kompatibilitas; folder selalu dihapus."""
    with store.lock:
        prof = store.get_profile(pid)
        if not prof:
            raise HTTPException(404)
        if (pid in worker.busy_profiles or pid in worker.starting_logins
                or pid in worker.finishing_logins or pid in worker.auto_checking):
            raise HTTPException(409, "Akun sedang dipakai. Tunggu sampai selesai.")
        worker.finishing_logins.add(pid)
        proc = chrome.login_process(pid)
    try:
        if proc is not None and not chrome.close_login(pid, expected=proc) and chrome.login_running(pid):
            raise HTTPException(409, "Tutup jendela login akun sebelum menghapusnya.")
        folder = store.profile_dir(prof)
        with store.lock:
            worker.watch_logins.pop(pid, None)
            worker.auto_last.pop(pid, None)
            # Dicatat dulu sebagai "boleh dihapus" sebelum akun dikeluarkan dari daftar. Hanya folder
            # yang tercatat begini yang boleh dihapus otomatis (lihat cleanup_orphan_profiles).
            _queue_profile_folder(folder)
            store.profiles = [p for p in store.profiles if p["id"] != pid]
            store.save(force_backup=True)
    finally:
        with store.lock:
            worker.finishing_logins.discard(pid)
    if not _delete_profile_folder(folder):
        # tetap tercatat di pending_profile_delete: dicoba lagi saat "Bersihkan" & saat aplikasi dibuka
        store.log(f"Akun '{prof['name']}' dihapus; folder profilnya dihapus nanti (masih dipakai Chrome).", "warn")
        return {"ok": True, "message": f"Akun '{prof['name']}' dihapus. Data login-nya akan dihapus otomatis sebentar lagi."}
    _unqueue_profile_folder(folder)
    store.log(f"Akun '{prof['name']}' dan data login-nya dihapus.")
    return {"ok": True, "message": f"Akun '{prof['name']}' dan data login-nya dihapus."}


def _profile_folder_ok(folder):
    """Pengaman: hanya folder langsung di bawah data/profiles yang boleh dihapus."""
    try:
        return Path(folder).resolve().parent == (DATA / "profiles").resolve() and Path(folder).name.startswith("profile_")
    except Exception:
        return False


def _delete_profile_folder(folder, tries=8):
    """Tutup Chrome yang memakai profil ini, lalu hapus foldernya. True kalau folder sudah tidak ada."""
    folder = Path(folder)
    if not folder.exists():
        return True
    if not _profile_folder_ok(folder):
        return False
    from .chrome import kill_profile_chromes

    kill_profile_chromes(folder)
    for _ in range(tries):  # Chrome butuh beberapa detik untuk melepas file-nya
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return True
        time.sleep(1)
    return False


def _queue_profile_folder(folder):
    pending = set(store.meta.get("pending_profile_delete") or [])
    pending.add(Path(folder).name)
    store.meta["pending_profile_delete"] = sorted(pending)
    store.save_meta()


def _unqueue_profile_folder(folder):
    with store.lock:
        pending = set(store.meta.get("pending_profile_delete") or [])
        if Path(folder).name in pending:
            pending.discard(Path(folder).name)
            store.meta["pending_profile_delete"] = sorted(pending)
            store.save_meta()


def _profile_email(folder):
    """Email akun Google yang login di folder profil Chrome ini (kalau tercatat), untuk nama akun pulih."""
    try:
        prefs = json.loads((Path(folder) / "Default" / "Preferences").read_text(encoding="utf-8"))
        for info in prefs.get("account_info") or []:
            email = (info or {}).get("email") or ""
            if "@" in email:
                return email.strip()
    except Exception:
        pass
    return None


def cleanup_orphan_profiles():
    """Rapikan folder profil yang tidak punya akun di daftar.

    - Folder milik akun yang SENGAJA dihapus user (tercatat di pending_profile_delete) → dihapus.
    - Folder lain yang tidak tercatat TIDAK PERNAH dihapus: akunnya dikembalikan ke daftar.
      Dulu folder ini dianggap sisa lalu dihapus; kalau daftar akun hilang (laptop mati saat
      menyimpan) semua login akun ikut terhapus permanen.
    Mengembalikan (jumlah folder dihapus, byte dilepas)."""
    root = DATA / "profiles"
    if not root.is_dir():
        return 0, 0
    with store.lock:
        known = {p.get("dir") for p in store.profiles}
        pending = set(store.meta.get("pending_profile_delete") or [])
    n = freed = 0
    left, restored = [], []
    for d in sorted(root.iterdir(), key=lambda f: f.stat().st_mtime):
        if not d.is_dir() or not d.name.startswith("profile_") or d.name in known:
            continue
        if d.name not in pending:
            restored.append(store.restore_profile(d.name, _profile_email(d))["name"])
            continue
        size = _dir_size(d)
        if _delete_profile_folder(d, tries=3):
            n += 1
            freed += size
        else:
            left.append(d.name)
    with store.lock:
        current = set(store.meta.get("pending_profile_delete") or [])
        # yang sudah terhapus dikeluarkan dari daftar; yang masih terkunci dicoba lagi nanti
        keep = sorted((current - pending) | set(left))
        if keep != sorted(current):
            store.meta["pending_profile_delete"] = keep
            store.save_meta()
    if n:
        store.log(f"{n} folder login akun yang sudah dihapus dibersihkan.")
    if restored:
        store.log(f"{len(restored)} akun dikembalikan dari folder login yang masih ada: "
                  f"{', '.join(restored[:10])}{' …' if len(restored) > 10 else ''}. Cek akun untuk memastikan login.", "warn")
    return n, freed


@app.post("/api/profiles/reset-depleted")
def reset_depleted():
    for p in store.profiles:
        store.update_profile(p["id"], depleted=False)
    return {"ok": True}


# ------------------------------------------------------------------ skill Story Creator
SKILL_LABELS = {"story": "Skill Story Creator", "affiliate": "Skill Affiliator TikTok"}


@app.post("/api/skill/download")
def skill_download(kind: str = "story"):
    """Tombol 'Unduh skill': simpan ZIP skill terbaru ke folder Downloads lalu tampilkan di Explorer.
    kind=story (Story Creator) atau kind=affiliate (Affiliator TikTok)."""
    if kind not in SKILL_LABELS:
        raise HTTPException(404, "Jenis skill tidak dikenal.")
    if get_cfg().get("demo_mode"):
        raise HTTPException(409, "Mode demo: skill tidak diunduh dari server.")
    try:
        path, skill = lic.download_skill(get_cfg(), store, video_dir(get_cfg()), kind)
    except Exception as e:
        raise HTTPException(502, str(e) or "Skill gagal diunduh.")
    store.log(f"{SKILL_LABELS[kind]} v{skill.get('version') or '?'} disimpan di {path}.", "success")
    _open_in_explorer(path)
    return {"ok": True, "name": path.name, "folder": str(path.parent), "version": skill.get("version") or ""}


# ------------------------------------------------------------------ kirim log ke admin
@app.post("/api/send-log")
def send_log_now():
    res = lic.send_log(get_cfg(), store, "Dikirim manual dari Pengaturan")
    if res.get("ok"):
        store.log("Log dikirim ke admin.", "success")
    return res


# ------------------------------------------------------------------ settings
@app.get("/api/settings")
def get_settings():
    cfg = get_cfg()
    return {k: cfg.get(k) for k in SETTINGS_KEYS}


@app.put("/api/settings")
def put_settings(payload: dict = Body(...)):
    cfg = get_cfg()
    for k, v in payload.items():
        if k in SETTINGS_KEYS and k not in PROGRAM_KEYS:
            cfg[k] = v
    save_cfg(cfg)
    store.log("Pengaturan disimpan.")
    return {k: cfg.get(k) for k in SETTINGS_KEYS}


# ------------------------------------------------------------------ impor data versi portabel
@app.get("/api/import-old")
def import_candidates():
    c = migrate.find_old_data_dirs(exclude=DATA)
    return {"candidates": [{"path": str(d), "accounts": len(migrate._accounts(d))} for d in c]}


@app.post("/api/import-old")
def import_old_now(payload: dict = Body(default={})):
    cands = migrate.find_old_data_dirs(exclude=DATA)
    requested = payload.get("path")
    src = next((candidate for candidate in cands if not requested or str(candidate) == requested), None)
    if src is None:
        raise HTTPException(404, "Kolak Durian versi lama tidak ditemukan di Downloads, Desktop, atau Documents.")
    with store.lock:
        if worker.busy() or _merge_or_update_active():
            raise HTTPException(409, "Masih ada proses berjalan. Coba lagi setelah selesai.")
        worker.pause_dispatch.set()
        try:
            n = migrate.import_old(src, DATA, src.parent / "config.json", CONFIG_PATH)
            _launch_restart()
        except OSError:
            worker.pause_dispatch.clear()
            raise HTTPException(500, "Impor data atau mulai ulang Kolak Durian gagal.") from None
    store.log(f"{n} akun diimpor dari Kolak Durian versi lama. Aplikasi dimulai ulang…", "success")
    return {"ok": True, "accounts": n, "from": str(src)}


# ------------------------------------------------------------------ uninstall dari aplikasi
def _uninstaller():
    """unins000.exe buatan Inno Setup di folder program (hanya ada di versi yang dipasang dengan installer)."""
    if not FROZEN:
        return None
    found = sorted(Path(sys.executable).parent.glob("unins*.exe"), key=lambda f: f.stat().st_mtime)
    return found[-1] if found else None


@app.get("/api/uninstall")
def uninstall_info():
    with store.lock:
        active = sum(1 for j in store.jobs if j["status"] == "queued" or j["status"] in RUNNING_STATES)
    return {"available": _uninstaller() is not None, "active_jobs": active}


@app.post("/api/uninstall")
def start_uninstall(payload: dict = Body(default={})):
    """Jalankan uninstaller dengan pilihan dari jendela di aplikasi (tanpa dialog Windows lagi).
    Uninstaller menutup Kolak Durian dan Chrome-nya sendiri, lalu menghapus data sesuai pilihan."""
    exe = _uninstaller()
    if exe is None:
        raise HTTPException(400, "Uninstall dari aplikasi hanya untuk Kolak Durian yang dipasang dengan installer.")
    mode = "keep"
    if payload.get("remove_data"):
        mode = "remove_videos" if payload.get("remove_videos") else "remove"
    flags = 0x00000008 | 0x00000200 if sys.platform.startswith("win") else 0  # DETACHED | NEW_PROCESS_GROUP
    try:
        subprocess.Popen([str(exe), "/SILENT", "/NORESTART", f"/KDDATA={mode}"], cwd=str(exe.parent),
                         creationflags=flags, close_fds=True)
    except OSError:
        raise HTTPException(500, "Uninstaller tidak bisa dijalankan.") from None
    store.log(f"Uninstall dimulai dari aplikasi (data: {'disimpan' if mode == 'keep' else 'dihapus'}).", "warn")
    return {"ok": True, "mode": mode}


# ------------------------------------------------------------------ mulai ulang (memuat kode terbaru)
def _merge_or_update_active():
    with store.lock:
        return (worker.pause_dispatch.is_set() or editor.busy()
                or any(m.get("status") == "running" for m in store.merges))


def _launch_restart():
    flags = 0x00000008 | 0x00000200 if sys.platform.startswith("win") else 0  # DETACHED | NEW_PROCESS_GROUP
    cwd = HOME_DIR if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
    subprocess.Popen(relaunch_cmd("--wait-free", "--no-window"), cwd=str(cwd), creationflags=flags)

    def bye():
        time.sleep(0.8)
        os._exit(0)

    threading.Thread(target=bye, daemon=True).start()


@app.post("/api/restart")
def restart_app():
    with store.lock:
        if worker.busy() or _merge_or_update_active():
            raise HTTPException(409, "Masih ada video atau pembaruan yang diproses. Coba lagi setelah selesai.")
        worker.pause_dispatch.set()
        try:
            _launch_restart()
        except OSError:
            worker.pause_dispatch.clear()
            raise HTTPException(500, "Kolak Durian tidak dapat dimulai ulang.") from None
    return {"ok": True}


# ------------------------------------------------------------------ keluar
@app.post("/api/quit")
def quit_app():
    with store.lock:
        if editor.busy():
            raise HTTPException(409, "Tunggu proses Editor Video selesai sebelum menutup Kolak Durian.")
        worker.pause_dispatch.set()

    def bye():
        time.sleep(0.5)
        from .chrome import kill_profile_chromes

        kill_profile_chromes(DATA / "profiles")  # Chrome akun ikut ditutup, supaya saat dibuka lagi tidak bentrok
        os._exit(0)

    threading.Thread(target=bye, daemon=True).start()
    return {"ok": True}
