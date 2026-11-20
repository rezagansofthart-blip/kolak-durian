"""Server lokal (FastAPI) untuk dashboard Video Generator."""
import json
import os
import shutil
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from . import chrome
from .import_zip import ZipImportError, parse_zip, queue_project
from .merge import MergeError, ffmpeg_bin, plan_project, run_merge
from .store import RUNNING_STATES, Store, video_dir
from .worker import Worker

from .version import APP_VERSION
from .paths import CONFIG_PATH, DATA_DIR, FROZEN, HOME_DIR, STATIC_DIR, load_config, relaunch_cmd
from . import migrate
from . import license as lic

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
        CONFIG_PATH.write_text(json.dumps(new, indent=2, ensure_ascii=False), encoding="utf-8")


# Versi installer: kalau belum ada akun, bawa otomatis akun & riwayat dari Kontools lama (versi folder/.bat)
_import_note = None
if FROZEN:
    try:
        _import_note = migrate.auto_import_if_fresh(DATA, CONFIG_PATH)
        if _import_note:
            _cfg = load_config()
    except Exception as e:  # jangan sampai gagal start
        _import_note = ("error", str(e))

store = Store(DATA)
if _import_note and _import_note[0] == "error":
    store.log(f"Impor otomatis dari Kontools lama gagal: {_import_note[1]}", "warn")
elif _import_note:
    store.log(f"{_import_note[1]} akun dibawa otomatis dari Kontools lama ({_import_note[0]}). Tidak perlu login ulang.", "success")

worker = Worker(store, get_cfg)
worker.start()


def _startup_cleanup():
    time.sleep(8)
    try:
        cleanup_orphan_profiles()
    except Exception as e:
        store.log(f"Pembersihan folder profil sisa gagal: {e}", "warn")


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
        resp.headers["Cache-Control"] = "no-store, must-revalidate"
    return resp
app.mount("/uploads", StaticFiles(directory=DATA / "uploads"), name="uploads")
app.mount("/screenshots", StaticFiles(directory=DATA / "screenshots"), name="screenshots")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

ALLOWED_IMG = {".png", ".jpg", ".jpeg", ".webp"}
SETTINGS_KEYS = [
    "app_name", "chrome_path", "flow_url", "demo_mode", "close_chrome_after", "keep_open_on_error",
    "generation_timeout_sec", "max_parallel", "credit_reset_time", "auto_detect_login", "headless", "video_dir", "default_model", "models", "default_duration_sec", "default_quality", "credit_cost", "default_credit_cost",
]


def find_video(name: str):
    """Cari file video: folder internal data/videos dulu, lalu folder Downloads."""
    name = Path(name).name
    for d in (DATA / "videos", video_dir(get_cfg())):
        f = d / name
        if f.is_file():
            return f
    return None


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
def state():
    LAST_SEEN["t"] = time.time()
    cfg = get_cfg()
    with store.lock:
        jobs = sorted(store.jobs, key=lambda j: j["created"], reverse=True)
        profiles = [dict(p, login_open=chrome.login_running(p["id"]), watching=p["id"] in worker.watch_logins,
                         in_use=p["id"] in worker.busy_profiles and p["id"] in [store.get_job(j).get("profile_id") for j in worker.running_jobs() if store.get_job(j)]) for p in store.profiles]
        logs = store.logs[-200:]
    known = [p["credits"] for p in profiles if p["enabled"] and p["credits"] is not None]
    cost = worker.cost_for(cfg["default_model"], None, cfg.get("default_quality"))
    active = store.pick_profile(cost)
    return {
        "costs": dict(worker.store.meta.get("costs") or {}),
        "merges": sorted(store.merges, key=lambda m: m["created"], reverse=True)[:20],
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
            "videos_left": sum(c // cost for c in known) if known else None,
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
        "offline": st.get("offline", False),
        "progress": dict(UPDATE),
    }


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
UPDATE = {"state": "idle", "version": None, "done": 0, "total": 0, "error": ""}
_update_lock = threading.Lock()
MIN_INSTALLER_BYTES = 1_000_000  # installer asli jauh lebih besar; file kecil = halaman error, bukan installer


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
    """Unduh installer (dengan progres), jalankan diam-diam, lalu tutup versi ini.
    Installer membuka versi baru sendiri setelah selesai (lihat [Run] di installer/kontools.iss)."""
    import tempfile
    import urllib.request

    version = str(up.get("version") or "baru")
    dst = Path(tempfile.gettempdir()) / f"KolakDurian-Setup-{version}.exe"
    part = dst.with_name(dst.name + ".part")
    try:
        req = urllib.request.Request(up["url"], headers={"User-Agent": f"KolakDurian/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
            UPDATE["total"] = int(r.headers.get("Content-Length") or 0)
            while True:
                chunk = r.read(262144)
                if not chunk:
                    break
                f.write(chunk)
                UPDATE["done"] += len(chunk)
        size = part.stat().st_size
        if UPDATE["total"] and size != UPDATE["total"]:
            raise ValueError(f"unduhan tidak lengkap ({size} dari {UPDATE['total']} byte)")
        if size < MIN_INSTALLER_BYTES:
            raise ValueError("file yang diunduh bukan installer (terlalu kecil); cek tautan update di server")
        os.replace(part, dst)
        UPDATE["state"] = "installing"
        store.log(f"Memasang update {version}… Kolak Durian akan terbuka ulang otomatis.")
        flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0  # DETACHED | NEW_PROCESS_GROUP
        subprocess.Popen([str(dst), "/SILENT", "/NORESTART", "/CLOSEAPPLICATIONS"] if os.name == "nt" else [str(dst)],
                         close_fds=True, creationflags=flags)
    except Exception as e:
        UPDATE.update(state="error", error=str(e))
        store.log(f"Update {version} gagal: {e}", "error")
        try:
            part.unlink()
        except OSError:
            pass
        return

    def bye():
        time.sleep(2.5)          # beri waktu UI menampilkan "memasang…"
        _close_app_window()      # jendela lama ikut tertutup
        from .chrome import kill_profile_chromes

        kill_profile_chromes(DATA / "profiles")  # Chrome akun juga, supaya versi baru tidak bentrok
        os._exit(0)              # lepaskan file program supaya installer bisa menimpanya

    threading.Thread(target=bye, daemon=True).start()


@app.post("/api/update/install")
def update_install():
    """Mulai unduh & pasang update di latar belakang. Progres: GET /api/update/progress."""
    if worker.busy():
        raise HTTPException(400, "Masih ada video yang diproses. Pasang update setelah selesai.")
    if any(m.get("status") == "running" for m in store.merges):
        raise HTTPException(400, "Video sedang digabung. Pasang update setelah penggabungan selesai.")
    st = lic.check(get_cfg(), store)
    up = (st or {}).get("update") or {}
    if not up.get("url"):
        raise HTTPException(400, "Tidak ada update atau tautan unduh.")
    with _update_lock:
        if UPDATE["state"] in ("downloading", "installing"):
            return {"ok": True, **UPDATE}
        UPDATE.update(state="downloading", version=up.get("version"), done=0, total=0, error="")
    threading.Thread(target=_run_update, args=(up,), daemon=True).start()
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
        "quality": project["quality"],
        "scenes": len(project["scenes"]),
        "videos": len(project["scenes"]) * project["outputs_per_scene"],
        "existing_jobs": len(existing),
        "dry_run": bool(dry_run),
    }
    # total perkiraan kredit untuk tiap pilihan kualitas (ditampilkan di tombol Generate)
    preview["credits"] = {q: worker.cost_for(project["model"], project["duration"], q) * preview["videos"]
                          for q in ("360p", "720p")}
    if dry_run:
        return preview
    st = lic.check(get_cfg(), store)
    if not st.get("allowed", True):
        if st.get("reason") == "license_required":
            raise HTTPException(403, "LISENSI: Masukkan kode lisensi dulu di menu lisensi.")
        raise HTTPException(403, "DIBLOKIR: Akses Kolak Durian di PC ini dihentikan oleh pemilik.")
    if existing:
        raise HTTPException(409, f"Project '{project['title']}' sudah diimpor ({len(existing)} video). "
                                 "Hapus job lama dulu untuk mengimpor ulang.")
    if not any(p.get("enabled") for p in store.profiles):
        raise HTTPException(400, "Belum ada akun Flow aktif. Tambahkan akun dulu.")
    if preview["videos"] > MAX_IMPORT_JOBS:
        raise HTTPException(400, f"Terlalu banyak video dalam satu ZIP (maks {MAX_IMPORT_JOBS}).")

    import_id, created = queue_project(store, project, DATA)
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
    if not project_id:
        done = [j for j in store.jobs if j.get("status") == "done" and j.get("project_id")]
        projects = {j["project_id"] for j in done}
        if len(projects) != 1:
            raise HTTPException(400, "Pilih project yang mau digabung." if projects else "Belum ada video selesai.")
        project_id = projects.pop()
    if any(m.get("project_id") == project_id and m.get("status") == "running" for m in store.merges):
        raise HTTPException(409, "Project ini sedang digabung.")
    try:
        plan = plan_project(store, get_cfg(), DATA, project_id)
    except MergeError as e:
        raise HTTPException(400, str(e))
    latest_scene = max((j.get("finished") or j.get("created") or 0) for j in store.jobs
                       if j.get("project_id") == project_id and j.get("scene_order") is not None)
    for m in sorted(store.merges, key=lambda x: x.get("finished") or 0, reverse=True):
        if (m.get("project_id") == project_id and m.get("status") == "done" and m.get("file")
                and (m.get("finished") or 0) >= latest_scene
                and (DATA / "videos" / Path(m["file"]).name).is_file()):
            return {**m, "reused": True}
    merge = store.add_merge(project_id=project_id, title=plan["title"], scenes=len(plan["scenes"]),
                            started=time.time())
    threading.Thread(target=run_merge, args=(store, get_cfg(), DATA, merge["id"], plan), daemon=True).start()
    store.log(f"Menggabungkan {len(plan['scenes'])} scene '{plan['title']}'…")
    return merge


@app.post("/api/merges/{mid}/download")
def download_merge(mid: str):
    """Tombol 'Unduh' video gabungan: salin ke folder Downloads, sama seperti video biasa."""
    merge = store.get_merge(mid)
    if not merge or not merge.get("file"):
        raise HTTPException(404, "File gabungan belum siap.")
    src = DATA / "videos" / Path(merge["file"]).name
    if not src.is_file():
        raise HTTPException(404, "File gabungan tidak ditemukan.")
    dest = _save_to_downloads(src, merge.get("downloaded_path"))
    store.update_merge(mid, downloaded_path=str(dest))
    store.log(f"Video gabungan diunduh ke {dest}")
    return {"ok": True, "name": dest.name, "path": str(dest)}


@app.delete("/api/merges/{mid}")
def delete_merge(mid: str):
    merge = store.get_merge(mid)
    if not merge:
        raise HTTPException(404)
    if merge.get("status") == "running":
        raise HTTPException(409, "Merge sedang berjalan.")
    with store.lock:
        store.merges = [m for m in store.merges if m["id"] != mid]
        store.save_merges()
    if merge.get("file"):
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
    # gerbang: server lisensi harus mengizinkan PC ini
    st = lic.check(cfg, store)
    if not st.get("allowed", True):
        reason = st.get("reason")
        if reason == "license_required":
            raise HTTPException(403, "LISENSI: Masukkan kode lisensi dulu di menu lisensi.")
        raise HTTPException(403, "DIBLOKIR: Akses Kolak Durian di PC ini dihentikan oleh pemilik.")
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
    j = store.get_job(jid)
    if not j:
        raise HTTPException(404)
    if j["status"] == "queued":
        store.update_job(jid, status="cancelled", step="Dibatalkan", finished=time.time())
    elif j["status"] in RUNNING_STATES:
        worker.cancel(jid)
    return {"ok": True}


@app.post("/api/jobs/{jid}/retry")
def retry_job(jid: str):
    j = store.get_job(jid)
    if not j:
        raise HTTPException(404)
    store.update_job(jid, status="queued", step="Menunggu antrean", error=None, steps_done=[], tried_profiles=[], busy_tries=0,
                     created=time.time(), finished=None, screenshot=None)
    return {"ok": True}


@app.delete("/api/jobs/{jid}")
def delete_job(jid: str):
    j = store.get_job(jid)
    if j and j["status"] in RUNNING_STATES:
        raise HTTPException(400, "Batalkan dulu job yang sedang berjalan.")
    store.delete_job(jid)
    return {"ok": True}


@app.post("/api/jobs/cancel-all")
def cancel_all():
    for jid in store.cancel_jobs(RUNNING_STATES):  # antrean dibatalkan sekaligus, satu kali simpan
        worker.cancel(jid)                          # yang sedang berjalan dihentikan worker secepatnya
    return {"ok": True}


# Cache Chrome per akun yang aman dihapus. Login/cookie (Network, Login Data, Local Storage, IndexedDB)
# TIDAK ada di sini, jadi akun tetap login. Chrome membuat ulang folder ini sendiri saat dibutuhkan.
PROFILE_CACHE_DIRS = ("Default/Cache", "Default/Code Cache", "Default/GPUCache", "Default/DawnGraphiteCache",
                      "Default/DawnWebGPUCache", "Default/Shared Dictionary/cache", "Default/Service Worker/CacheStorage",
                      "GrShaderCache", "GraphiteDawnCache", "ShaderCache", "GPUPersistentCache")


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
    from .chrome import login_running

    stats = {"freed": 0, "skipped_profiles": 0, "orphans": 0}
    active = [j for j in store.jobs if j["status"] == "queued" or j["status"] in RUNNING_STATES]
    keep_imgs = {Path(n).name for j in store.jobs for n in (j.get("images") or [])}
    keep_shots = {j.get("screenshot") for j in store.jobs if j.get("screenshot")}
    for folder, keep in ((DATA / "uploads", keep_imgs), (DATA / "screenshots", keep_shots)):
        if folder.is_dir():
            for f in folder.iterdir():
                if f.is_file() and f.name not in keep:
                    stats["freed"] += _remove(f)
    # cache akun: lewati akun yang Chrome-nya sedang dipakai (file cache-nya terkunci)
    in_use = {j.get("profile_id") for j in active if j.get("profile_id")}
    in_use |= {p["id"] for p in store.profiles if login_running(p["id"])}
    for p in store.profiles:
        if p["id"] in in_use:
            stats["skipped_profiles"] += 1
            continue
        base = store.profile_dir(p)
        for rel in PROFILE_CACHE_DIRS:
            stats["freed"] += _remove(base / rel)
    # folder profil sisa akun yang sudah dihapus
    n, freed = cleanup_orphan_profiles()
    stats["orphans"] += n
    stats["freed"] += freed
    store.log(f"Bersihkan: {stats['freed'] / 1048576:.0f} MB dilepas.")
    return stats


@app.post("/api/jobs/delete-all")
def delete_all():
    for j in list(store.jobs):
        if j["status"] not in RUNNING_STATES and j["status"] != "queued":
            store.delete_job(j["id"])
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


def _save_to_downloads(src: Path, prev: Optional[str] = None) -> Path:
    """Salin video ke folder Downloads tanpa duplikat; pakai salinan sebelumnya kalau masih ada."""
    import shutil

    dest_dir = video_dir(get_cfg())
    if src.parent.resolve() == dest_dir.resolve():
        return src  # sudah ada di Downloads
    if prev and Path(prev).is_file():
        return Path(prev)
    dest = dest_dir / src.name
    n = 2
    while dest.exists():
        dest = dest_dir / f"{src.stem} ({n}){src.suffix}"
        n += 1
    shutil.copy2(src, dest)
    return dest


@app.post("/api/jobs/{jid}/redownload")
def redownload_job(jid: str):
    """'Unduh ulang': video sudah jadi di Flow tapi gagal diunduh → ambil lagi tanpa generate (tanpa kredit)."""
    j = store.get_job(jid)
    if not j:
        raise HTTPException(404)
    if j["status"] != "failed" or "generate" not in (j.get("steps_done") or []) or not j.get("profile_id"):
        raise HTTPException(400, "Unduh ulang hanya untuk video yang sudah dibuat di Flow tapi gagal diunduh.")
    if not store.get_profile(j["profile_id"]):
        raise HTTPException(400, "Akun yang membuat video ini sudah dihapus.")
    worker.queue_redownload(jid, j["profile_id"])
    store.log("Unduh ulang masuk antrean (tanpa generate, tanpa kredit).", job_id=jid)
    return {"ok": True}


@app.post("/api/jobs/{jid}/download")
def download_job(jid: str):
    """Tombol 'Unduh': salin video ke folder Downloads (tanpa jendela 'Simpan sebagai')."""
    j = store.get_job(jid)
    if not j or not j.get("video_file"):
        raise HTTPException(404)
    src = find_video(j["video_file"])
    if not src:
        raise HTTPException(404, "File video tidak ditemukan.")
    dest = _save_to_downloads(src, j.get("downloaded_path"))
    if str(dest) != j.get("downloaded_path"):
        store.update_job(jid, downloaded_path=str(dest))
    store.log(f"Video diunduh ke {dest}", job_id=jid)
    return {"ok": True, "name": dest.name, "path": str(dest)}


@app.post("/api/jobs/{jid}/reveal")
def reveal(jid: str):
    j = store.get_job(jid)
    if not j or not j.get("video_file"):
        raise HTTPException(404)
    prev = j.get("downloaded_path")
    f = Path(prev) if prev and Path(prev).is_file() else find_video(j["video_file"])
    if not f:
        raise HTTPException(404, "File video tidak ditemukan.")
    _open_in_explorer(f)
    return {"ok": True}


@app.post("/api/open-videos-folder")
def open_videos():
    _open_in_explorer(video_dir(get_cfg()))
    return {"ok": True}


# ------------------------------------------------------------------ profiles
@app.post("/api/profiles")
def add_profile(payload: dict = Body(default={})):
    name = (payload.get("name") or "").strip() or f"Akun {len(store.profiles) + 1}"
    prof = store.add_profile(name)
    store.log(f"Akun '{name}' ditambahkan.")
    if payload.get("login", True):
        login_profile(prof["id"])
    return prof


@app.post("/api/profiles/{pid}/login")
def login_profile(pid: str):
    prof = store.get_profile(pid)
    if not prof:
        raise HTTPException(404)
    cfg = get_cfg()
    if cfg.get("demo_mode"):
        store.log(f"[Demo] Login '{prof['name']}' disimulasikan.")
        worker.queue_credit_check(pid)
        return {"ok": True}
    if pid in worker.busy_profiles:
        raise HTTPException(400, "Akun ini sedang dicek atau dipakai generate. Tunggu beberapa detik lalu coba lagi.")
    try:
        chrome.open_for_login(cfg, pid, store.profile_dir(prof), cfg["flow_url"])
    except Exception as e:
        raise HTTPException(500, str(e))
    worker.watch_logins[pid] = True
    store.log(f"Chrome untuk '{prof['name']}' dibuka. Silakan login; aplikasi akan mendeteksi otomatis lalu menutup Chrome.")
    return {"ok": True}


@app.post("/api/profiles/{pid}/login-done")
def login_done(pid: str):
    """Tombol 'Selesai login': tutup jendela login lalu langsung cek login & kredit."""
    prof = store.get_profile(pid)
    if not prof:
        raise HTTPException(404)
    worker.watch_logins.pop(pid, None)

    def job():
        chrome.close_login(pid)
        time.sleep(1.5)
        worker.queue_credit_check(pid)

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
    prof = store.get_profile(pid)
    if not prof:
        raise HTTPException(404)
    if pid in worker.busy_profiles:
        raise HTTPException(400, "Akun sedang dipakai. Tunggu sampai selesai.")
    chrome.close_login(pid)
    folder = store.profile_dir(prof)
    with store.lock:
        store.profiles = [p for p in store.profiles if p["id"] != pid]
        store.save()
    if not _delete_profile_folder(folder):
        _queue_profile_folder(folder)   # dicoba lagi saat "Bersihkan" & saat aplikasi dibuka
        store.log(f"Akun '{prof['name']}' dihapus; folder profilnya dihapus nanti (masih dipakai Chrome).", "warn")
        return {"ok": True, "message": f"Akun '{prof['name']}' dihapus. Data login-nya akan dihapus otomatis sebentar lagi."}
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


def cleanup_orphan_profiles():
    """Hapus folder profil yang tidak punya akun lagi: yang tertunda dihapus, dan sisa akun lama.
    Folder yang baru dibuat (<10 menit) dilewati supaya tidak bentrok dengan akun yang sedang ditambahkan.
    Mengembalikan (jumlah folder, byte dilepas)."""
    root = DATA / "profiles"
    if not root.is_dir():
        return 0, 0
    known = {p.get("dir") for p in store.profiles}
    pending = set(store.meta.get("pending_profile_delete") or [])
    n = freed = 0
    left = []
    for d in root.iterdir():
        if not d.is_dir() or not d.name.startswith("profile_") or d.name in known:
            continue
        if d.name not in pending and time.time() - d.stat().st_mtime < 600:
            continue
        size = _dir_size(d)
        if _delete_profile_folder(d, tries=3):
            n += 1
            freed += size
        else:
            left.append(d.name)
    if pending or left:
        store.meta["pending_profile_delete"] = sorted(set(left))
        store.save_meta()
    if n:
        store.log(f"{n} folder profil sisa akun yang sudah dihapus dibersihkan.")
    return n, freed


@app.post("/api/profiles/reset-depleted")
def reset_depleted():
    for p in store.profiles:
        store.update_profile(p["id"], depleted=False, cooldown_until=0)
    return {"ok": True}


# ------------------------------------------------------------------ settings
@app.get("/api/settings")
def get_settings():
    cfg = get_cfg()
    return {k: cfg.get(k) for k in SETTINGS_KEYS}


@app.put("/api/settings")
def put_settings(payload: dict = Body(...)):
    cfg = get_cfg()
    for k, v in payload.items():
        if k in SETTINGS_KEYS:
            cfg[k] = v
    save_cfg(cfg)
    store.log("Pengaturan disimpan.")
    return {k: cfg.get(k) for k in SETTINGS_KEYS}


# ------------------------------------------------------------------ impor dari Kontools lama
@app.get("/api/import-old")
def import_candidates():
    c = migrate.find_old_data_dirs(exclude=DATA)
    return {"candidates": [{"path": str(d), "accounts": len(migrate._accounts(d))} for d in c]}


@app.post("/api/import-old")
def import_old_now(payload: dict = Body(default={})):
    if worker.busy():
        raise HTTPException(400, "Masih ada proses berjalan. Coba lagi setelah selesai.")
    cands = migrate.find_old_data_dirs(exclude=DATA)
    src = Path(payload["path"]) if payload.get("path") else (cands[0] if cands else None)
    if not src or not (src / "profiles.json").exists():
        raise HTTPException(404, "Kontools lama tidak ditemukan di Downloads, Desktop, atau Documents.")
    n = migrate.import_old(src, DATA, src.parent / "config.json", CONFIG_PATH)
    store.log(f"{n} akun diimpor dari {src}. Kolak Durian dimulai ulang…", "success")
    restart_app()
    return {"ok": True, "accounts": n, "from": str(src)}


# ------------------------------------------------------------------ mulai ulang (memuat kode terbaru)
@app.post("/api/restart")
def restart_app():
    if worker.busy():
        raise HTTPException(400, "Masih ada video yang diproses. Coba lagi setelah selesai.")
    flags = 0x00000008 | 0x00000200 if sys.platform.startswith("win") else 0  # DETACHED | NEW_PROCESS_GROUP
    cwd = HOME_DIR if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
    subprocess.Popen(relaunch_cmd("--wait-free", "--no-window"), cwd=str(cwd), creationflags=flags)

    def bye():
        time.sleep(0.8)
        os._exit(0)

    threading.Thread(target=bye, daemon=True).start()
    return {"ok": True}


# ------------------------------------------------------------------ keluar
@app.post("/api/quit")
def quit_app():
    def bye():
        time.sleep(0.5)
        from .chrome import kill_profile_chromes

        kill_profile_chromes(DATA / "profiles")  # Chrome akun ikut ditutup, supaya saat dibuka lagi tidak bentrok
        os._exit(0)

    threading.Thread(target=bye, daemon=True).start()
    return {"ok": True}
