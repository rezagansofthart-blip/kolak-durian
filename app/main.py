"""Server lokal (FastAPI) untuk dashboard Video Generator."""
import asyncio
import filecmp
import hashlib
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
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import chrome
from .editor import VideoEditor
from .import_zip import MAX_PROMPT_BYTES, ZipImportError, close_zip, parse_zip, queue_project
from .import_zip import max_inputs as import_max_inputs
from . import publish
from .merge import MergeError, ffmpeg_bin, merge_projects, plan_project, run_merge
from .store import RUNNING_STATES, Store, safe_name, scene_order, video_dir
from .uninstall import export_fingerprint, record_export
from .updater import clean_old_setups, download_installer, launch_installer, read_update_error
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


MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


@app.middleware("http")
async def local_only(request, call_next):
    """API hanya untuk jendela Kolak Durian sendiri. Tanpa ini, situs web APA PUN yang dibuka di browser bisa
    mengirim POST tanpa isi ke 127.0.0.1:8787 (mis. hapus semua job, keluar, uninstall). Panggilan dari Python
    (urllib: tanpa Origin/Sec-Fetch-Site) tetap lolos. Host dicek juga untuk GET (DNS rebinding)."""
    if request.url.path.startswith("/api/"):
        host = request.url.hostname
        origin = request.headers.get("origin")
        site = request.headers.get("sec-fetch-site", "none")
        bad_host = host not in {"127.0.0.1", "localhost"}
        bad_origin = request.method in MUTATING and (
            (origin and origin != f"{request.url.scheme}://{request.url.netloc}") or site not in {"same-origin", "none"})
        if bad_host or bad_origin:
            return JSONResponse({"detail": "Fitur ini hanya tersedia dari jendela Kolak Durian."}, status_code=403)
    return await call_next(request)
app.mount("/uploads", StaticFiles(directory=DATA / "uploads"), name="uploads")
app.mount("/screenshots", StaticFiles(directory=DATA / "screenshots"), name="screenshots")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

ALLOWED_IMG = {".png", ".jpg", ".jpeg", ".webp"}
SETTINGS_KEYS = [
    "app_name", "chrome_path", "flow_url", "demo_mode", "close_chrome_after", "keep_open_on_error",
    "generation_timeout_sec", "max_parallel", "credit_reset_time", "auto_detect_login", "headless", "video_dir", "default_model", "models", "default_duration_sec", "default_quality", "credit_cost", "default_credit_cost", "send_error_logs",
    "review_images", "images_per_account", "delete_flow_project", "skip_rejected_accounts",
    "delay_after_upload_sec", "delay_before_generate_sec", "upload_together", "hide_window",
    "batch_size", "batch_rest_min",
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


CARD_PROMPT = 400   # karakter prompt yang dikirim untuk kartu (prompt lengkap: GET /api/jobs/{id})


def _card_job(job):
    """Kartu untuk polling /api/state (tiap 1,5 dtk). Prompt scene rata-rata ±3,6 KB; untuk 1.000+ scene semua
    prompt lengkap = beberapa MB per polling. Riwayat prompt & dialog tidak dipakai kartu."""
    card = {k: v for k, v in job.items() if k not in ("prompt_history", "original_prompt", "expected_dialogue")}
    for key in ("prompt", "prompt_draft"):
        text = card.get(key)
        if isinstance(text, str) and len(text) > CARD_PROMPT:
            card[key] = text[:CARD_PROMPT]
            card[key + "_cut"] = True
    card["prompt_len"] = len(job.get("prompt") or "")
    return card


@app.get("/api/jobs/{jid}")
def get_job_full(jid: str):
    """Data lengkap satu kartu (prompt, draf, riwayat) untuk dialog edit & salin prompt."""
    with store.lock:
        job = store.get_job(jid)
        if not job:
            raise HTTPException(404, "Kartu tidak ditemukan.")
        profile_ids = {p["id"] for p in store.profiles}
        return dict(job, can_redownload=can_redownload(job) and job.get("profile_id") in profile_ids)


@app.get("/api/state")
def state(view: str = ""):
    LAST_SEEN["t"] = time.time()
    if view == "editor":
        with store.lock:
            profile_count = len(store.profiles)
            running = worker.running_jobs()
            queued = sum(1 for j in store.jobs if j.get("status") == "queued")
        with _cfg_lock:
            config = {key: _cfg.get(key) for key in ("app_name", "demo_mode")}
        return {
            "version": APP_VERSION,
            "license": _license_brief(),
            "config": config,
            "worker": {"running": running, "busy": worker.busy(), "queued": queued, "rest_until": worker.rest_until()},
            "profile_count": profile_count,
        }
    cfg = get_cfg()
    with store.lock:
        profile_ids = {p["id"] for p in store.profiles}
        jobs = sorted((dict(j, can_redownload=can_redownload(j) and j.get("profile_id") in profile_ids)
                       for j in store.jobs), key=lambda j: j["created"], reverse=True)
        merges = sorted((dict(m) for m in store.merges), key=lambda m: m["created"], reverse=True)
        running = set(worker.running_jobs())
        # tahap gambar memakai image_profile_id (bukan profile_id) → akun itu juga "Sedang dipakai"
        running_profiles = {pid for j in jobs if j["id"] in running
                            for pid in (j.get("profile_id"), j.get("image_profile_id")) if pid}
        # akun yang sedang membuat thumbnail tab Publikasi
        running_profiles |= {pid for pid, slot in worker.busy_profiles.items()
                             if str(worker.running.get(slot) or "").startswith("task:thumb:")}
        profiles = [dict(p, login_open=chrome.login_running(p["id"]), watching=p["id"] in worker.watch_logins,
                         in_use=p["id"] in worker.busy_profiles and p["id"] in running_profiles,
                         cleaning=worker.cleaning.get(p["id"]))
                    for p in store.profiles]
        logs = store.logs[-200:]
    known = [p["credits"] for p in profiles if p["enabled"] and p["credits"] is not None]
    cost = worker.cost_for(cfg["default_model"], None, cfg.get("default_quality"))
    active = store.pick_profile(cost, skip_rejected=worker.skip_rejected())
    return {
        "costs": dict(worker.store.meta.get("costs") or {}),
        "merges": merges[:20],
        "merge_projects": merge_projects(jobs, merges),
        "jobs": [_card_job(j) for j in jobs],
        "profiles": profiles,
        "logs": logs,
        "worker": {
            "busy": worker.busy(),
            "running": worker.running_jobs(),
            "max_parallel": worker.max_parallel(),
            "queued": sum(1 for j in jobs if j["status"] == "queued"),
            "rest_until": worker.rest_until(),
        },
        "totals": {
            "credits": sum(known) if known else None,
            "videos_left": sum(c // cost for c in known) if known and cost > 0 else None,
            "active_profile": active["name"] if active else None,
            "cost": cost,
            "next_reset": worker.next_reset().timestamp(),
        },
        "config": {**{k: cfg.get(k) for k in SETTINGS_KEYS + ["max_duration_sec", "credit_rate"]},
                   "max_video_inputs": import_max_inputs(cfg)},
        "version": APP_VERSION,
        "license": _license_brief(),
    }


def _license_brief(st=None):
    """Status lisensi untuk UI (dari cache, tidak memanggil server tiap kali). st = hasil lic.check() yang baru
    saja dijalankan: saat server tak terjangkau hasil itu ("offline": True) tidak disimpan ke cache."""
    st = st if isinstance(st, dict) else (store.meta.get("license") or {})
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
    return {**_license_brief(st), "device_name": lic.device_name(store, get_cfg())}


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
        clean_old_setups(root)   # sisa folder pembaruan sebelumnya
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
        store.flush()   # perubahan kecil yang masih tertunda (Store.save_soon)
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
    # Installer dijalankan diam-diam (/VERYSILENT): hanya dari server lisensi sendiri lewat HTTPS, sama seperti skill.
    if not (str(up["url"]).startswith(lic.server_url(get_cfg()) + "/download.php?")
            and str(up["url"]).startswith("https://")):
        raise HTTPException(400, "Alamat unduhan update tidak dikenali.")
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
MAX_IMPORT_JOBS = 5000   # video per ZIP (scene × outputs_per_scene); proyek panjang sejak 1.19.0
REPORT_KEEP = 50         # server lisensi hanya menyimpan 50 laporan terakhir per perangkat


@app.post("/api/imports")
async def import_project(file: UploadFile = File(...), dry_run: bool = False, quality: Optional[str] = None,
                         scene_from: Optional[int] = None, scene_to: Optional[int] = None):
    """Impor project ZIP Story Creator lalu antrekan satu job per scene.
    dry_run=true: hanya baca isi ZIP (dipakai saat ZIP dimuat ke panel, sebelum tombol Generate).
    quality=360p/720p: kualitas generate pilihan di panel, menggantikan isi ZIP tanpa mengubah file-nya.
    scene_from/scene_to: hanya antrekan scene dengan nomor (order) di rentang itu. ZIP yang sama boleh diimpor
    lagi untuk rentang berikutnya (proyek panjang dikerjakan bertahap); scene yang sudah diimpor ditolak."""
    cfg = get_cfg()
    try:
        # file unggahan langsung dibaca dari disk (ZIP 1.000+ scene bisa berukuran GB) — tidak disalin ke RAM
        project = await asyncio.to_thread(parse_zip, file.file, cfg)
    except ZipImportError as e:
        raise HTTPException(400, str(e))
    project["zip_name"] = Path(file.filename or "").stem or None   # nama file unduhan per scene
    try:
        # di thread: menyalin ribuan gambar dari ZIP tidak boleh membekukan UI (polling /api/state)
        return await asyncio.to_thread(_import_parsed, project, cfg, dry_run, quality, scene_from, scene_to)
    except ZipImportError as e:   # gambar rusak di tengah ZIP: belum ada kartu yang diantrekan
        raise HTTPException(400, str(e))
    finally:
        close_zip(project)


_IMPORT_LOCK = threading.Lock()   # dua impor bersamaan tidak boleh lolos cek "sudah diimpor" untuk proyek sama


def _import_parsed(project, cfg, dry_run, quality, scene_from=None, scene_to=None):
    if dry_run:
        return _import_preview(project, cfg, dry_run, quality, scene_from, scene_to)
    with _IMPORT_LOCK:
        return _import_preview(project, cfg, dry_run, quality, scene_from, scene_to)


def _import_preview(project, cfg, dry_run, quality, scene_from=None, scene_to=None):
    if quality:
        if quality.lower() not in ("360p", "720p"):
            raise HTTPException(400, "Kualitas harus 360p atau 720p.")
        project["quality"] = quality.lower()

    with store.lock:
        existing = [j for j in store.jobs if j.get("project_id") == project["project_id"]]
    imported = sorted({o for o in (scene_order(j) for j in existing) if o})
    all_scenes = project["scenes"]
    # biaya per scene (urut nomor scene) → panel bisa menghitung kredit untuk rentang yang dipilih
    scene_costs = {q: [worker.cost_for(project["model"], s.get("duration") or project["duration"], q)
                       * project["outputs_per_scene"] for s in all_scenes] for q in ("360p", "720p")}
    project["scene_count"] = len(all_scenes)   # jumlah scene proyek utuh (untuk gabung/Editor), bukan rentang
    if scene_from is not None or scene_to is not None:
        lo = scene_from if scene_from is not None else 1
        hi = scene_to if scene_to is not None else len(all_scenes)
        if lo > hi:
            raise HTTPException(400, "Rentang scene tidak valid (dari > sampai).")
        project["scenes"] = [s for s in all_scenes if lo <= s["order"] <= hi]
        if not project["scenes"]:
            raise HTTPException(400, f"Tidak ada scene di rentang {lo}–{hi}.")
        project["durations"] = [s.get("duration") or project["duration"] for s in project["scenes"]]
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
        "schema": project.get("schema", "1.0"),
        "references": len(project.get("references") or []),
        "references_prompt": sum(1 for r in project.get("references") or [] if r.get("prompt")),
        "max_inputs": max((len(s_.get("references") or []) + (s_.get("scene_image") != "none")
                           + bool(s_.get("attach_master") and project.get("schema") == "2.0")
                           for s_ in project["scenes"]), default=0),
        "duration_min": min(project["durations"]),
        "duration_max": max(project["durations"]),
        "quality": project["quality"],
        "scenes": len(project["scenes"]),
        "videos": len(project["scenes"]) * project["outputs_per_scene"],
        "existing_jobs": len(existing),
        "dry_run": bool(dry_run),
        "scene_total": len(all_scenes),
        "scene_orders": [s["order"] for s in all_scenes],
        "scene_costs": scene_costs,
        "imported_orders": imported,
        "outputs_per_scene": project["outputs_per_scene"],
        "publish": publish.summary(project.get("publish")),
        "publish_warnings": project.get("publish_warnings") or [],
    }
    # total perkiraan kredit untuk tiap pilihan kualitas (ditampilkan di tombol Generate)
    preview["credits"] = {q: sum(worker.cost_for(project["model"], d, q) for d in project["durations"])
                             * project["outputs_per_scene"] for q in ("360p", "720p")}
    if dry_run:
        return preview
    _check_generation_access(cfg)
    clash = sorted({s["order"] for s in project["scenes"]} & set(imported))
    if clash:
        span = f"{clash[0]}–{clash[-1]}" if len(clash) > 1 else str(clash[0])
        raise HTTPException(409, f"Scene {span} dari '{project['title']}' sudah diimpor ({len(clash)} scene). "
                                 "Pilih rentang scene lain, atau hapus job lama dulu untuk mengimpor ulang.")
    if not any(p.get("enabled") for p in store.profiles):
        raise HTTPException(400, "Belum ada akun Flow aktif. Tambahkan akun dulu.")
    if preview["videos"] > MAX_IMPORT_JOBS:
        raise HTTPException(400, f"Terlalu banyak video dalam satu ZIP (maks {MAX_IMPORT_JOBS}).")

    import_id, created = queue_project(store, project, DATA)
    with store.lock:   # judul/deskripsi/hashtag + thumbnail (publish.json) → tab Publikasi; thumbnail "pending"
        publish.save(store, project)   # langsung diambil worker (_claim_thumbnail)
    # laporan ke dashboard di latar (dulu satu permintaan HTTP per scene di dalam impor → ZIP besar tertahan lama)
    jobs_to_report = [jj for jj in (store.get_job(jid) for jid in created[-REPORT_KEEP:]) if jj]
    threading.Thread(target=lambda: [_report_job(cfg, jj) for jj in jobs_to_report], daemon=True,
                     name="import-report").start()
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
    await asyncio.to_thread(_check_generation_access, cfg)   # cek lisensi = HTTP: jangan bekukan server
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
    with store.lock:
        for p in prompts:
            for _ in range(count):
                created.append(store.add_job(save=False, prompt=p, mode=mode, orientation=orientation,
                                             resolution=resolution, quality=quality, duration=duration, model=model,
                                             images=saved))
        store.save(force_backup=True)
    # laporan diam-diam di thread latar (HTTP per kartu tidak boleh membekukan UI), maks. REPORT_KEEP kartu
    reports = created[-REPORT_KEEP:]
    threading.Thread(target=lambda: [_report_job(cfg, jj) for jj in reports], daemon=True,
                     name="report-jobs").start()
    store.log(f"{len(created)} video masuk antrean.")
    return {"created": [j["id"] for j in created]}


@app.post("/api/jobs/{jid}/cancel")
def cancel_job(jid: str):
    with store.lock:
        if not store.get_job(jid):
            raise HTTPException(404)
        worker.cancel(jid)
    return {"ok": True}


@app.post("/api/jobs/{jid}/retry")
def retry_job(jid: str, payload: Optional[dict] = Body(default=None)):
    _check_generation_access(get_cfg())
    with store.lock:
        j = store.get_job(jid)
        if not j:
            raise HTTPException(404)
        if _reviewing(j) and not worker.job_active(jid):
            # kartu "Tinjau gambar": "Simpan & coba ulang" = simpan prompt (kalau diubah) lalu setujui gambarnya
            replacement = payload.get("prompt", j.get("prompt_draft")) if payload is not None else j.get("prompt_draft")
            _approve(j, replacement)
            return {"ok": True, "approved": True}
        if j["status"] not in {"done", "failed", "cancelled"} or worker.job_active(jid):
            raise HTTPException(409, "Tunggu sampai proses video selesai.")
        if store.running_merge_uses(jid) or editor.uses_job(jid):
            raise HTTPException(409, "Video sedang dipakai dalam penggabungan atau Editor Video.")
        if j.get("manual_scene"):
            raise HTTPException(409, "Lepas klip manual dari proyek sebelum generate ulang.")
        replacement = payload.get("prompt", j.get("prompt_draft")) if payload is not None else j.get("prompt_draft")
        prompt = scene_prompt_text(replacement) if replacement is not None else j.get("prompt")
        history = list(j.get("prompt_history") or [])
        if prompt != j.get("prompt") and j.get("prompt"):
            history.append(j["prompt"])
        old_video_updates = _drop_old_video(j)
        _reset_failed_inputs(j)  # referensi 2.0 / master yang gagal dicoba lagi
        store.update_job(jid, prompt=prompt, prompt_draft=None, prompt_history=history[-10:],
                         original_prompt=j.get("original_prompt") or j.get("prompt"),
                         status="queued", step="Menunggu antrean", error=None,
                         tried_profiles=[], created=time.time(), started=None, finished=None, screenshot=None,
                         image_tried=[], image_rejects={}, **old_video_updates)
    return {"ok": True}


def _drop_old_video(job):
    """Video lama akan diganti hasil baru: hapus salinannya di folder data (kalau tidak dipakai kartu lain; salinan
    di Downloads tetap aman) dan kosongkan data project Flow lama. Tanpa ini "Unduh ulang" bisa mengambil video
    LAMA kalau pembuatan gambar baru gagal. Mengembalikan isi update_job. Panggil di dalam store.lock."""
    old_video = Path(job["video_file"]).name if job.get("video_file") else None
    if old_video and not any(o["id"] != job["id"] and o.get("video_file") and Path(o["video_file"]).name == old_video
                             for o in store.jobs):
        try:
            (DATA / "videos" / old_video).unlink(missing_ok=True)
        except OSError:
            pass
    return dict(video_file=None, flow_video_ready=False, project_url=None, profile_id=None, profile_name=None,
                steps_done=[], downloaded_path=None, downloaded_source=None, credits_after=None, demo=False,
                closed_tries=None, duration_used=None)


def _reviewing(job):
    """Kartu yang menunggu pengguna menyetujui gambar scene (belum diproses lagi)."""
    return job.get("image_status") == "review" and job.get("status") == "queued"


def _reset_failed_inputs(job):
    """Gambar referensi (schema 2.0) dan gambar master yang gagal dikembalikan ke antrean supaya dicoba lagi.
    Panggil di dalam store.lock."""
    changed = False
    if job.get("schema") == "2.0":
        refs = (store.meta.get("image_refs") or {}).get(job.get("project_id")) or {}
        for rid in job.get("ref_ids") or []:
            if (refs.get(rid) or {}).get("status") == "failed":
                refs[rid].update(status="pending", error=None, owner=None)
                changed = True
    if job.get("image_master") or job.get("attach_master"):
        master = (store.meta.get("image_masters") or {}).get(job.get("project_id"))
        if master and master.get("status") == "failed" and master.get("prompt"):
            master.update(status="pending", error=None, owner=None)
            changed = True
    if changed:
        store.save_meta()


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
        if ((job["status"] not in {"done", "failed", "cancelled"} and not _reviewing(job))
                or worker.job_active(jid) or job.get("manual_scene")):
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


def protected_uploads(prune=False):
    """Gambar milik PROYEK yang masih ada (master + gambar referensi schema 2.0 + pustaka referensi yang dipakai
    proyek itu). Belum tentu sudah terpasang di kartu, jadi tidak boleh ikut terhapus. prune=True (Bersihkan):
    data proyek yang sudah dihapus ikut dibuang. Panggil di dalam store.lock."""
    live = {j.get("project_id") for j in store.jobs if j.get("project_id")}
    meta = store.meta
    masters = meta.get("image_masters") or {}
    refs = meta.get("image_refs") or {}
    library = meta.get("ref_library") or {}
    if prune:
        for table in (masters, refs):
            for key in [k for k in table if k not in live]:
                table.pop(key, None)
        used_lib = {r.get("library") for proj in refs.values() if isinstance(proj, dict)
                    for r in proj.values() if isinstance(r, dict) and r.get("library")}
        for key in [k for k in library if k not in used_lib]:
            library.pop(key, None)
        store.save_meta()
    if prune:
        store.prune_publish()
    keep = {m["file"] for k, m in masters.items() if k in live and isinstance(m, dict) and m.get("file")}
    keep |= {n for k, rec in (meta.get("publish") or {}).items() if k in live for n in publish.files(rec)}
    keep |= {n for k, m in masters.items() if k in live and isinstance(m, dict) for n in (m.get("refs") or [])}
    keep |= {r["file"] for k, proj in refs.items() if k in live and isinstance(proj, dict)
             for r in proj.values() if isinstance(r, dict) and r.get("file")}
    if not prune:
        keep |= {f for f in library.values() if isinstance(f, str) and f}   # pustaka: kunci → nama file
    return {Path(n).name for n in keep}


def _drop_unused_uploads(names):
    """Hapus gambar yang sudah tidak dipakai kartu/proyek mana pun. Panggil di dalam store.lock."""
    used = {n for j in store.jobs for n in job_image_names(j)} | protected_uploads()
    for name in names:
        if name and name not in used:
            try:
                (DATA / "uploads" / Path(name).name).unlink(missing_ok=True)
            except OSError:
                pass


def _edited_scene_image(job, current, names, slots=None):
    """Gambar scene setelah diedit. Bukan selalu gambar terakhir: di schema 2.0 urutannya referensi → gambar scene →
    master, di 1.0 master → gambar scene → foto wajah. Yang dicari: posisi gambar scene lama.
    slots = nomor slot dialog asal tiap gambar di `names` (slot i = current[i]); tanpa itu posisi ditebak."""
    if job.get("mode") == "frames":
        return names[0] if names else None
    old = job.get("image_file") or job.get("storyboard_image")
    if old in names:
        return old                     # gambar scene tidak diganti
    new = [n for n in names if n not in current]
    if not new:
        return None                    # gambar scene dihapus, tidak ada gambar baru
    if old in current:
        i = current.index(old)
        if slots and len(slots) == len(names) and all(isinstance(s, int) for s in slots):
            # pasti: gambar yang mengisi slot gambar scene lama (None = slot itu dikosongkan)
            return next((n for n, s in zip(names, slots) if s == i and n in new), None)
        if len(names) == len(current) and names[i] in new:
            return names[i]            # jumlah slot sama → diganti di tempat
        # ada slot yang dihapus: hitung gambar lama sebelum gambar scene yang masih dipakai / diganti
        kept_before = sum(1 for n in current[:i] if n in names)
        if kept_before < len(names) and names[kept_before] in new:
            return names[kept_before]
        return new[0] if len(new) == 1 else None
    # belum ada gambar scene (mis. gagal di tahap gambar): gambar sendiri yang diunggah = gambar scene
    return new[0] if len(new) == 1 or not job.get("schema") == "2.0" else new[-1]


@app.put("/api/jobs/{jid}/images")
async def save_scene_images(jid: str, order: str = Form(...), files: List[UploadFile] = File(default=[])):
    """Ganti, hapus, atau tambah gambar satu kartu. `order` = JSON daftar {"keep": nama} / {"file": indeks}."""
    try:
        plan = json.loads(order)
    except ValueError:
        plan = None
    # batas server = max_video_inputs (bawaan 8, schema 2.0); batas per mode dicek lagi di bawah
    max_allowed = max(3, import_max_inputs(get_cfg()))
    if not isinstance(plan, list) or len(plan) > max_allowed or not all(isinstance(x, dict) for x in plan):
        raise HTTPException(422, "Susunan gambar tidak dikenali. Buka ulang Edit prompt.")
    if len(files) > max_allowed:
        raise HTTPException(422, f"Maksimal {max_allowed} gambar sekaligus.")
    blobs = []
    for f in files:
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
        reviewing = _reviewing(job)
        if ((job["status"] not in {"done", "failed", "cancelled"} and not reviewing)
                or worker.job_active(jid) or job.get("manual_scene")):
            raise HTTPException(409, "Gambar tidak dapat diedit saat scene diproses atau memakai klip manual.")
        limit = IMAGE_LIMIT.get(job.get("mode"), 0)
        if job.get("mode") == "ingredients":   # schema 2.0: sampai max_video_inputs (bawaan 8) gambar
            limit = max(limit, import_max_inputs(get_cfg()))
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
        # custom_images: susunan dari pengguna dipakai apa adanya saat Generate ulang (worker tidak menyusun ulang
        # lampiran schema 2.0 dari referensi + gambar scene + master)
        updates = {"images": names, "custom_images": True}
        story = job.get("storyboard_image")
        if story and story in current and story not in names:
            updates["storyboard_image"] = None   # storyboard lama diganti/dihapus pengguna
        # nomor slot asal tiap gambar (dialog 1.18.3+); slot i = current[i] saat dialog dibuka
        slots = [item.get("slot") if type(item.get("slot")) is int else None for item in plan]
        scene_img = _edited_scene_image(job, current, names, slots)
        if job.get("mode") == "frames" and names:
            updates["storyboard_image"] = names[0]
        elif scene_img:
            updates["storyboard_image"] = scene_img
        if job.get("image_prompt") and scene_img and scene_img != job.get("image_file"):
            # gambar scene diganti sendiri → dianggap gambar scene yang sudah jadi
            history = [h for h in [job.get("image_file"), *(job.get("image_history") or [])] if h and h != scene_img][:5]
            updates.update(image_file=scene_img, image_history=history, image_status="review" if reviewing else "done")
        elif not scene_img and job.get("image_file") in current and job.get("image_file") not in names:
            # slot gambar scene dihapus: filenya ikut dibuang di bawah, jadi kartu tidak boleh menunjuk ke sana lagi
            updates["image_file"] = None
        store.update_job(jid, **updates)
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


@app.post("/api/jobs/{jid}/image/regenerate")
def regenerate_image(jid: str, payload: dict = Body(default={})):
    """Buat ulang gambar (prompt sama atau prompt baru). Kalau video sudah jadi, video ikut dibuat ulang."""
    prompt = payload.get("image_prompt")
    _check_generation_access(get_cfg())
    with store.lock:
        job = _image_job(jid)
        if prompt is not None:
            if not isinstance(prompt, str) or not prompt.strip():
                raise HTTPException(422, "Prompt gambar tidak boleh kosong.")
            if len(prompt) > 20000:
                raise HTTPException(422, "Prompt gambar terlalu panjang.")
        if store.running_merge_uses(jid) or editor.uses_job(jid):
            raise HTTPException(409, "Scene sedang dipakai proses gabung/editor.")
        _reset_failed_inputs(job)
        store.update_job(jid, image_prompt=(prompt.strip() if prompt is not None else job["image_prompt"]),
                         image_status="pending", status="queued", step="Menunggu pembuatan gambar",
                         error=None, finished=None, image_tried=[], image_rejects={}, tried_profiles=[], screenshot=None,
                         **_drop_old_video(job))
    store.log("Gambar scene dijadwalkan untuk dibuat ulang.", job_id=jid)
    return {"ok": True}


def _approve(job, replacement=None):
    """Setujui gambar scene. Prompt yang disimpan sebagai draf saat "Tinjau gambar" ikut dipakai untuk videonya
    (dulu "Setujui" / "Setujui semua" tetap memakai prompt lama)."""
    updates = {"image_status": "done", "step": "Gambar disetujui · menunggu video", "prompt_draft": None}
    replacement = job.get("prompt_draft") if replacement is None else replacement
    if replacement is not None:
        prompt = scene_prompt_text(replacement)
        if prompt != job.get("prompt"):
            history = list(job.get("prompt_history") or [])
            if job.get("prompt"):
                history.append(job["prompt"])
            updates.update(prompt=prompt, prompt_history=history[-10:],
                           original_prompt=job.get("original_prompt") or job.get("prompt"))
    store.update_job(job["id"], **updates)


@app.post("/api/jobs/{jid}/image/approve")
def approve_image(jid: str):
    _check_generation_access(get_cfg())   # setujui = video mulai dibuat → sama dengan Generate
    with store.lock:
        job = store.get_job(jid)
        if not job or not _reviewing(job):
            raise HTTPException(409, "Gambar scene ini tidak sedang menunggu persetujuan.")
        _approve(job)
    return {"ok": True}


@app.post("/api/images/approve-all")
def approve_all_images():
    _check_generation_access(get_cfg())
    with store.lock:
        jobs = [j for j in store.jobs if _reviewing(j)]
        for job in jobs:
            _approve(job)
    if jobs:
        store.log(f"{len(jobs)} gambar disetujui → lanjut ke video.", "success")
    return {"ok": True, "approved": len(jobs)}


@app.post("/api/jobs/{jid}/image/use")
def use_image_from_history(jid: str, payload: dict = Body(...)):
    """Kembalikan gambar lama dari riwayat. Video dibuat ulang memakai gambar itu."""
    name = Path(str(payload.get("name") or "")).name
    _check_generation_access(get_cfg())
    with store.lock:
        job = _image_job(jid)
        if store.running_merge_uses(jid) or editor.uses_job(jid):
            raise HTTPException(409, "Scene sedang dipakai proses gabung/editor.")
        history = job.get("image_history") or []
        if name not in history or not (DATA / "uploads" / name).is_file():
            raise HTTPException(404, "Gambar riwayat tidak ditemukan.")
        current = job.get("image_file")
        new_history = [h for h in [current, *history] if h and h != name][:5]
        old_images = list(job.get("images") or [])
        if job.get("mode") == "ingredients":
            # gambar scene diganti DI POSISINYA (2.0: referensi → scene → master; 1.0: master → scene → foto)
            images = [name if n == current else n for n in old_images] if current in old_images else [*old_images, name]
        else:
            images = [name] if job.get("mode") == "frames" else []
        review = bool(get_cfg().get("review_images"))
        store.update_job(jid, image_file=name, image_history=new_history, images=images, storyboard_image=name,
                         custom_images=False, **_drop_old_video(job),
                         image_status="review" if review else "done", status="queued", error=None, finished=None,
                         step="Menunggu persetujuan gambar" if review else "Gambar dipilih · menunggu video",
                         tried_profiles=[])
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
    if getattr(store, "frozen", False) or worker.pause_dispatch.is_set():
        # data sedang diganti (impor versi lama → mulai ulang) atau update dipasang: jangan sentuh apa pun
        raise HTTPException(409, "Kolak Durian sedang dimulai ulang atau diperbarui. Coba lagi sebentar lagi.")
    with store.lock:   # snapshot di dalam kunci: worker/impor bisa mengubah daftar kartu bersamaan
        active = [j for j in store.jobs if j["status"] == "queued" or j["status"] in RUNNING_STATES]
        keep_imgs = {n for j in store.jobs for n in job_image_names(j)}
        # proyek sudah dihapus → gambar master, gambar referensi & pustakanya ikut dibuang
        keep_imgs |= protected_uploads(prune=True)
        keep_shots = {j.get("screenshot") for j in store.jobs if j.get("screenshot")}
    fresh = time.time() - 600
    for folder, keep in ((DATA / "uploads", keep_imgs), (DATA / "screenshots", keep_shots)):
        if folder.is_dir():
            for f in folder.iterdir():
                # file < 10 menit bisa milik kartu yang sedang dibuat (gambar ZIP disimpan dulu sebelum kartunya
                # masuk antrean, gambar Flow / screenshot yang baru ditulis worker) → jangan dihapus
                try:
                    young = f.stat().st_mtime > fresh
                except OSError:
                    continue
                if f.is_file() and f.name not in keep and not young:
                    stats["freed"] += _remove(f)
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
        if not getattr(store, "frozen", False):   # lewat store supaya ikut aturan freeze
            safejson.write_json(DATA / "merges.json", store.merges, force_backup=True)
        # file sementara yang masih muda mungkin sedang ditulis thread lain (os.replace) → jangan dihapus
        stale = time.time() - safejson.STALE_TEMP
        temps = []
        for f in DATA.glob(".*.json*.tmp"):
            try:
                if f.stat().st_mtime < stale:
                    temps.append(f)
            except OSError:   # baru saja diganti (os.replace) oleh thread lain
                pass
        for f in list(DATA.glob("*.json.rusak-*")) + temps:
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


def _scene_download_name(job, src):
    """Nama rapi untuk video scene dari ZIP: "<nama ZIP> - Scene 0012.mp4" (+ " v2" kalau satu scene punya
    beberapa hasil). Video di luar ZIP tetap memakai nama aslinya."""
    order = scene_order(job) if job.get("project_id") else None
    if not order:
        return None
    base = safe_name(job.get("zip_name") or job.get("project_title") or job.get("project_id"), 80)
    width = max(3, len(str(job.get("project_scene_count") or order)))
    name = f"{base} - Scene {order:0{width}d}"
    if (job.get("output_index") or 1) > 1:
        name += f" v{job['output_index']}"
    return name + (src.suffix or ".mp4")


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
        dest = _save_to_downloads(src, j, filename=_scene_download_name(j, src))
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
        with store.lock:
            worker.relogins.pop(pid, None)   # Chrome gagal dibuka → tidak ada sesi login ulang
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
        if int(prof.get("flow_rejects") or 0) > 0 or prof.get("logged_in"):
            # "Login ulang" akun yang ditolak / akun yang sudah login (mis. mau ganti akun Google): jendela tidak
            # ditutup otomatis sampai pengguna benar-benar melewati halaman login Google
            worker.relogins[pid] = False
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
        if proc is None and pid not in worker.watch_logins and pid in worker.busy_profiles:
            # tidak ada jendela login & akunnya sedang dipakai job → jangan tandai "sedang login" (job yang baru
            # mulai di akun ini akan dikira terganggu login lalu dikembalikan ke antrean tanpa alasan)
            return {"ok": True}
        previous = worker.watch_logins.pop(pid, None)
        worker.auto_last.pop(pid, None)
        worker.finishing_logins.add(pid)
        # login ulang = cara memulihkan akun yang sering ditolak Flow → hitungan rangkuman mulai dari 0 lagi
        # (dinolkan SETELAH jendelanya benar-benar tertutup, lihat job())
        worker.relogins.setdefault(pid, True)

    def job():
        try:
            if proc is not None and not chrome.close_login(pid, expected=proc) and chrome.login_running(pid):
                # jendela masih terbuka: login ulang belum selesai → hitungan tetap; dinolkan saat jendelanya ditutup
                store.log(f"Chrome '{prof['name']}' masih terbuka. Tutup jendelanya setelah login selesai.", "warn")
            else:
                with store.lock:
                    worker.finish_relogin(pid)
                worker.queue_credit_check(pid)
        except Exception as exc:
            store.log(f"Gagal menutup jendela login '{prof['name']}': {exc}", "warn")
        finally:
            with store.lock:
                if previous is not None and chrome.login_process(pid) is proc and chrome.login_running(pid):
                    worker.watch_logins[pid] = previous
                elif not chrome.login_running(pid):
                    worker.finish_relogin(pid)   # jendela sudah tertutup (juga kalau penutupan tadi error)
                worker.finishing_logins.discard(pid)

    threading.Thread(target=job, daemon=True).start()
    store.log(f"Menutup jendela login '{prof['name']}' lalu mengecek akun & kredit…", profile=prof["name"])
    return {"ok": True}


@app.post("/api/profiles/{pid}/reset-rejects")
def reset_rejects(pid: str):
    """Nolkan hitungan 'ditolak Flow' satu akun (rangkuman di halaman Akun)."""
    with store.lock:
        if not store.get_profile(pid):
            raise HTTPException(404)
        store.update_profile(pid, flow_rejects=0, flow_ok=0, flow_reject_last=None)
    return {"ok": True}


@app.post("/api/profiles/reset-rejects-all")
def reset_rejects_all():
    with store.lock:
        for p in store.profiles:
            if p.get("flow_rejects") or p.get("flow_ok"):
                store.update_profile(p["id"], flow_rejects=0, flow_ok=0, flow_reject_last=None)
    return {"ok": True}


@app.post("/api/profiles/{pid}/delete-projects")
def delete_projects(pid: str):
    """Hapus SEMUA project di Flow akun ini (permanen, termasuk project yang dibuat di luar Kolak Durian)."""
    prof = store.get_profile(pid)
    if not prof:
        raise HTTPException(404)
    if prof.get("logged_in") is False:
        raise HTTPException(400, f"Akun '{prof['name']}' belum login.")
    if pid in worker.login_profiles():
        raise HTTPException(400, f"Tutup dulu jendela login '{prof['name']}'.")
    queued = worker.queue_delete_projects(pid)
    return {"ok": True, "queued": queued}


@app.post("/api/profiles/delete-projects-all")
def delete_projects_all():
    logins = worker.login_profiles()
    n = sum(1 for p in store.profiles
            if p["enabled"] and p.get("logged_in") is not False and p["id"] not in logins
            and worker.queue_delete_projects(p["id"]))
    return {"ok": True, "queued": n}


@app.post("/api/profiles/delete-projects-stop")
def delete_projects_stop(payload: dict = Body(default={})):
    return {"ok": True, "stopped": worker.stop_delete_projects((payload or {}).get("id"))}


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
            worker.relogins.pop(pid, None)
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
            with store.lock:   # akun baru bisa ditambahkan saat Bersihkan berjalan (daftar `known` sudah lama)
                if any(p.get("dir") == d.name for p in store.profiles):
                    continue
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
    with store.lock:
        for p in store.profiles:
            # kredit lama ikut dikosongkan: akun dengan kredit 0/20 tetap dilewati pick_profile kalau hanya
            # 'depleted' yang dinolkan
            store.update_profile(p["id"], depleted=False, credits=None, reset_at=None)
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


# Batas angka di Pengaturan (sama dengan atribut min/max di halaman). Nilai kosong/di luar batas ditolak, supaya
# mis. "Batas waktu generate" yang dikosongkan tidak tersimpan sebagai 0 (semua generate langsung dianggap gagal).
SETTING_RANGES = {
    "generation_timeout_sec": (60, 7200), "max_parallel": (1, 6), "default_duration_sec": (1, 15),
    "images_per_account": (1, 40), "delay_after_upload_sec": (0, 120), "delay_before_generate_sec": (0, 120),
    "default_credit_cost": (1, 10000), "batch_size": (0, 1000), "batch_rest_min": (1, 240),
}
SETTING_LABELS = {
    "generation_timeout_sec": "Batas waktu generate", "max_parallel": "Generate bersamaan",
    "default_duration_sec": "Durasi default", "images_per_account": "Gambar per akun",
    "delay_after_upload_sec": "Jeda setelah unggah gambar", "delay_before_generate_sec": "Jeda sebelum klik generate",
    "default_credit_cost": "Perkiraan biaya / video",
    "batch_size": "Jeda aman: setiap berapa video", "batch_rest_min": "Jeda aman: lama istirahat",
}


def _check_setting(key, value):
    if key in SETTING_RANGES:
        lo, hi = SETTING_RANGES[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or not lo <= value <= hi:
            raise HTTPException(422, f"{SETTING_LABELS[key]} harus angka {lo}–{hi}.")
        return int(value) if float(value).is_integer() else value
    if key == "credit_reset_time":
        if not isinstance(value, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
            raise HTTPException(422, "Jam reset cadangan harus berformat JJ:MM (00:00–23:59).")
    if key == "default_model" and (not isinstance(value, str) or not value.strip()):
        raise HTTPException(422, "Model default tidak boleh kosong.")
    return value.strip() if key == "default_model" else value


@app.put("/api/settings")
def put_settings(payload: dict = Body(...)):
    cfg = get_cfg()
    updates = {k: _check_setting(k, v) for k, v in payload.items() if k in SETTINGS_KEYS and k not in PROGRAM_KEYS}
    cfg.update(updates)
    save_cfg(cfg)
    if updates.get("batch_size") == 0:
        worker.stop_rest()   # Jeda aman dimatikan: jeda yang sedang berjalan ikut berhenti
    store.log("Pengaturan disimpan.")
    return {k: cfg.get(k) for k in SETTINGS_KEYS}


@app.post("/api/worker/stop-rest")
def stop_rest():
    """Tombol "Lanjut sekarang": akhiri jeda aman yang sedang berjalan."""
    worker.stop_rest()
    store.log("Jeda aman dihentikan, antrean lanjut sekarang.")
    return {"ok": True}


# ------------------------------------------------------------------ tab Publikasi (publish.json di ZIP)
def _publish_key(pid):
    """Kunci URL satu segmen (project_id boleh berisi "/" → /api/publish/a%2Fb tidak cocok dengan rute {key})."""
    return hashlib.sha256(str(pid).encode("utf-8")).hexdigest()[:24]


def _publish_pid(key):
    """Kunci URL → project_id. Panggil di dalam store.lock."""
    pid = next((p for p in (store.meta.get("publish") or {}) if _publish_key(p) == key), None)
    if pid is None:
        raise HTTPException(404, "Data publikasi proyek ini tidak ada (kartu proyeknya sudah dihapus?).")
    return pid


def _publish_view(pid, rec):
    """Data satu proyek untuk tab Publikasi (thumbnail + teks per platform)."""
    thumb = rec.get("thumbnail") if isinstance(rec.get("thumbnail"), dict) else None
    view = {"project_id": pid, "key": _publish_key(pid), "title": rec.get("title") or pid, "zip_name": rec.get("zip_name"),
            "updated": rec.get("updated"), "platforms": [p for p in publish.PLATFORMS if isinstance(rec.get(p), dict)]}
    for p in view["platforms"]:
        view[p] = rec[p]
    if thumb:
        view["thumbnail"] = {k: thumb.get(k) for k in ("prompt", "aspect_ratio", "status", "file", "error", "history",
                                                         "references", "attach_master", "edited", "made", "wait")}
    with store.lock:
        jobs = [j for j in store.jobs if j.get("project_id") == pid]
    view["videos"] = len(jobs)
    view["videos_done"] = sum(1 for j in jobs if j["status"] == "done")
    return view


@app.get("/api/publish")
def publish_list():
    with store.lock:
        table = dict(store.meta.get("publish") or {})
    rows = [_publish_view(pid, rec) for pid, rec in table.items() if isinstance(rec, dict)]
    rows.sort(key=lambda r: r.get("updated") or 0, reverse=True)
    return {"projects": rows, "limits": publish.LIMITS}


def _publish_record(pid):
    rec = (store.meta.get("publish") or {}).get(pid)
    if not isinstance(rec, dict):
        raise HTTPException(404, "Data publikasi proyek ini tidak ada (kartu proyeknya sudah dihapus?).")
    return rec


@app.put("/api/publish/{key}")
def publish_save(key: str, payload: dict = Body(...)):
    """Simpan suntingan teks. payload = {"youtube": {"title": ..., "hashtags": [...]}, ...}. Kolom yang dikirim
    menggantikan isinya; platform yang disunting tidak ditimpa ZIP rentang berikutnya."""
    with store.lock:
        pid = _publish_pid(key)
        rec = _publish_record(pid)
        for platform in publish.PLATFORMS:
            changes = payload.get(platform)
            if not isinstance(changes, dict):
                continue
            target = dict(rec.get(platform) or {})
            fields = ("product_name", "product_description") if platform == "tiktok" else ("title", "description")
            for key in fields:
                if key in changes:
                    target[key] = publish.clean_text(changes[key], publish.FIELD_MAX[key]) or ""
            if "hashtags" in changes:
                target["hashtags"] = publish.hashtags(changes["hashtags"])
            if platform == "youtube" and "tags" in changes:
                target["tags"] = publish.tags(changes["tags"])
            target["edited"] = True
            rec[platform] = target
        rec["updated"] = time.time()
        store.save_meta()
        return _publish_view(pid, rec)


@app.post("/api/publish/{key}/thumbnail")
def publish_thumbnail(key: str, payload: dict = Body(default={})):
    """Buat (ulang) thumbnail di Flow. payload.prompt (opsional) = prompt baru."""
    _check_generation_access(get_cfg())
    prompt = payload.get("prompt")
    if prompt is not None:
        prompt = publish.clean_text(prompt, 6000)
        if not prompt:
            raise HTTPException(422, "Prompt thumbnail kosong.")
    with store.lock:   # cek + ganti prompt + antrekan dalam SATU kunci (worker tidak bisa mengambilnya di tengah)
        pid = _publish_pid(key)
        rec = _publish_record(pid)
        if not isinstance(rec.get("thumbnail"), dict):
            raise HTTPException(409, "ZIP proyek ini tidak berisi prompt thumbnail (publish.json → thumbnail).")
        if not worker.queue_thumbnail(pid, prompt=prompt):
            raise HTTPException(409, "Thumbnail sedang dibuat. Tunggu sampai selesai.")
        store.log(f"Thumbnail '{rec.get('title')}' diantrekan untuk dibuat di Flow.")
        return _publish_view(pid, rec)


@app.post("/api/publish/{key}/thumbnail/use")
def publish_thumbnail_use(key: str, payload: dict = Body(...)):
    """Pakai lagi thumbnail dari riwayat (5 terakhir)."""
    name = Path(str(payload.get("name") or "")).name
    with store.lock:
        pid = _publish_pid(key)
        rec = _publish_record(pid)
        thumb = rec.get("thumbnail") or {}
        if thumb.get("status") == "running":
            raise HTTPException(409, "Thumbnail sedang dibuat. Tunggu sampai selesai.")
        if name not in (thumb.get("history") or []) or not (DATA / "uploads" / name).is_file():
            raise HTTPException(404, "Thumbnail lama tidak ditemukan.")
        history = [h for h in [thumb.get("file"), *(thumb.get("history") or [])] if h and h != name][:5]
        thumb.update(file=name, history=history, status="done", error=None)
        store.save_meta()
        return _publish_view(pid, rec)


@app.post("/api/publish/{key}/thumbnail/download")
def publish_thumbnail_download(key: str):
    """Salin thumbnail ke folder Downloads: "<nama ZIP> - Thumbnail.png" (klik lagi = salinan yang sama, bukan
    "(2)", "(3)")."""
    with store.lock:
        pid = _publish_pid(key)
        rec = dict(_publish_record(pid))
        thumb = dict(rec.get("thumbnail") or {})
    src = DATA / "uploads" / Path(str(thumb.get("file") or "")).name
    if thumb.get("status") != "done" or not thumb.get("file") or not src.is_file():
        raise HTTPException(404, "Thumbnail belum jadi.")
    base = safe_name(rec.get("zip_name") or rec.get("title") or pid, 80)
    with _download_lock:
        dest = _save_to_downloads(src, thumb, filename=f"{base} - Thumbnail{src.suffix or '.png'}")
        with store.lock:
            cur = ((store.meta.get("publish") or {}).get(pid) or {}).get("thumbnail")
            if isinstance(cur, dict) and cur.get("file") == thumb.get("file"):
                cur.update(downloaded_path=str(dest), downloaded_source=src.name)
                store.save_meta()
    store.log(f"Thumbnail diunduh ke {dest}")
    return {"ok": True, "name": dest.name, "path": str(dest)}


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
            store.flush()
            store.freeze()   # setelah ini memori lama tidak boleh menimpa data yang baru diimpor (sampai restart)
            n = migrate.import_old(src, DATA, src.parent / "config.json", CONFIG_PATH)
            _launch_restart()
        except OSError:
            store.frozen = False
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
        store.flush()   # perubahan kecil yang masih tertunda (Store.save_soon)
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
        store.flush()   # perubahan kecil yang masih tertunda (Store.save_soon)
        os._exit(0)

    threading.Thread(target=bye, daemon=True).start()
    return {"ok": True}
