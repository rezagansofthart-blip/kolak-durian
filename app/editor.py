"""API lokal Editor Video dan penyimpanan draft per proyek."""

import hashlib
import json
import logging
import threading
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .editor_captions import caption_setup_status, transcribe_scenes
from .editor_render import music_waveform, probe_editor_media, render_editor
from .editor_state import normalize_draft
from .merge import MergeError, ffmpeg_bin, merge_projects, plan_project
from .store import safe_name

_LOG = logging.getLogger(__name__)
_MUSIC_EXTENSIONS = {".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg", ".opus"}
_MAX_MUSIC_BYTES = 150 * 1024 * 1024
_IDLE = {"status": "idle", "progress": 0}


@lru_cache(maxsize=512)
def _probe(ffmpeg, path, mtime_ns, size):
    # The stat fields are part of the cache key so regenerated clips get read again.
    return probe_editor_media(ffmpeg, path)


def _media_info(ffmpeg, path):
    stat = path.stat()
    return _probe(ffmpeg, path, stat.st_mtime_ns, stat.st_size)


def _read_json(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _remove_old(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        _LOG.debug("Editor Video: file lama masih dipakai: %s", path)


def _project_key(project_id):
    return hashlib.sha256(project_id.encode()).hexdigest()


def _url(project_key, endpoint):
    return f"/api/video-editor/{project_key}/{endpoint}"


def _keep_captions(payload, state):
    if "captions" in payload:
        return payload
    return {**payload, "captions": (state.get("draft") or {}).get("captions", [])}


class VideoEditor:
    def __init__(self, store, data, get_cfg, check_access, paused, require_local):
        self.store = store
        self.data = data
        self.root = data / "video_editor"
        self.caption_cache = self.root / "speech"
        self.get_cfg = get_cfg
        self.check_access = check_access
        self.paused = paused
        self.lock = threading.RLock()
        self.export_lock = threading.Lock()
        self.tasks = {}
        self.router = APIRouter(prefix="/api/video-editor", dependencies=[Depends(require_local)])
        for path, handler, method in (
            ("/projects", self.projects, "GET"),
            ("/{project_key}", self.get_project, "GET"),
            ("/{project_key}", self.save_draft, "PUT"),
            ("/{project_key}/scene/{order}", self.scene_media, "GET"),
            ("/{project_key}/music", self.add_music, "POST"),
            ("/{project_key}/music/{asset_id}", self.music_media, "GET"),
            ("/{project_key}/captions", self.start_captions, "POST"),
            ("/{project_key}/captions", self.get_captions, "GET"),
            ("/{project_key}/export", self.start_export, "POST"),
            ("/{project_key}/export", self.get_export, "GET"),
            ("/{project_key}/download/{ticket}", self.download, "GET"),
        ):
            self.router.add_api_route(path, handler, methods=[method])

    def busy(self):
        with self.lock:
            return any(task["status"] == "running" for task in self.tasks.values())

    def uses_job(self, job_id):
        with self.lock:
            return any(task["status"] == "running" and job_id in task["job_ids"]
                       for task in self.tasks.values())

    def _folder(self, project_key):
        if len(project_key) != 64 or any(ch not in "0123456789abcdef" for ch in project_key):
            raise HTTPException(404, "Proyek editor tidak ditemukan.")
        return self.root / "projects" / project_key

    def _plan(self, project_key, cfg):
        self._folder(project_key)
        try:
            with self.store.lock:
                ids = {job["project_id"] for job in self.store.jobs if job.get("project_id")}
                project_id = next((item for item in ids if _project_key(item) == project_key), None)
                if project_id is None:
                    raise HTTPException(404, "Proyek editor tidak ditemukan.")
                return plan_project(self.store, cfg, self.data, project_id)
        except MergeError as exc:
            raise HTTPException(409, str(exc)) from None
        except OSError:
            raise HTTPException(409, "Folder video proyek tidak bisa dibaca.") from None

    def _prepared(self, project_key, cfg):
        plan = self._plan(project_key, cfg)
        ffmpeg = ffmpeg_bin(cfg)
        if not ffmpeg:
            raise HTTPException(503, "FFmpeg tidak ditemukan. Jalankan ulang pemasang Kolak Durian.")
        for scene in plan["scenes"]:
            try:
                info = _media_info(ffmpeg, scene["path"])
                if not (info["duration"] > 0 and info["width"] and info["height"]):
                    raise ValueError("File tidak berisi gambar video.")
                scene.update(info)
            except (RuntimeError, ValueError, OSError):
                raise HTTPException(422, f"Video scene {scene['order']} tidak dapat dibaca oleh FFmpeg.") from None
        return plan, ffmpeg

    def _state(self, folder):
        return _read_json(folder / "draft.json")

    def _music(self, state, folder, project_key):
        music = state.get("music")
        if not isinstance(music, dict) or not (folder / music["file"]).is_file():
            return None
        details = {key: music[key] for key in ("id", "name", "duration", "waveform")}
        return {**details, "url": _url(project_key, f"music/{music['id']}")}

    def _task(self, project_key, kind):
        task = self.tasks.get((project_key, kind))
        if task is not None:
            return {k: v for k, v in task.items() if k != "job_ids"}
        if kind == "export":
            saved = _read_json(self._folder(project_key) / "export.json")
            return {k: v for k, v in saved.items() if k not in {"downloaded_path", "downloaded_source"}} or dict(_IDLE)
        return dict(_IDLE)

    def projects(self):
        with self.store.lock:
            projects = merge_projects(self.store.jobs, self.store.merges)
        return {"projects": [{**item, "editor_key": _project_key(item["project_id"])} for item in projects]}

    def get_project(self, project_key: str):
        plan, _ = self._prepared(project_key, self.get_cfg())
        folder = self._folder(project_key)
        scenes = [{**{key: value for key, value in scene.items() if key != "path"},
                   "video_url": _url(project_key, f"scene/{scene['order']}")} for scene in plan["scenes"]]
        with self.lock:
            state = self._state(folder)
            music = self._music(state, folder, project_key)
            return {
                "project_id": plan["project_id"], "editor_key": project_key, "title": plan["title"], "scenes": scenes,
                "draft": normalize_draft(state.get("draft"), scenes, music), "music": music,
                "export": self._task(project_key, "export"), "caption_task": self._task(project_key, "captions"),
                "caption_setup": caption_setup_status(self.caption_cache),
            }

    def save_draft(self, project_key: str, payload: dict):
        plan, _ = self._prepared(project_key, self.get_cfg())
        folder = self._folder(project_key)
        with self.lock:
            state = self._state(folder)
            music = self._music(state, folder, project_key)
            draft = normalize_draft(_keep_captions(payload, state), plan["scenes"], music)
            _write_json(folder / "draft.json", {**state, "draft": draft})
        return {"draft": draft}

    def scene_media(self, project_key: str, order: int):
        plan = self._plan(project_key, self.get_cfg())
        for scene in plan["scenes"]:
            if scene["order"] == order:
                return FileResponse(scene["path"], media_type="video/mp4")
        raise HTTPException(404, "Scene tidak ditemukan.")

    def add_music(self, project_key: str, file: UploadFile = File(...)):
        cfg = self.get_cfg()
        self.check_access(cfg)
        plan, ffmpeg = self._prepared(project_key, cfg)
        name = Path((file.filename or "").replace("\\", "/")).name
        ext = Path(name).suffix.lower()
        if ext not in _MUSIC_EXTENSIONS:
            raise HTTPException(415, "Pilih musik MP3, M4A, WAV, AAC, FLAC, OGG, atau OPUS.")
        if file.size is not None and file.size > _MAX_MUSIC_BYTES:
            raise HTTPException(413, "Ukuran musik maksimal 150 MB.")
        folder = self._folder(project_key)
        folder.mkdir(parents=True, exist_ok=True)
        asset_id = uuid4().hex
        new_file = folder / f"music-{asset_id}{ext}"
        saved = False
        try:
            total = 0
            with new_file.open("xb") as output:
                while chunk := file.file.read(1024 * 1024):
                    total += len(chunk)
                    if total > _MAX_MUSIC_BYTES:
                        raise HTTPException(413, "Ukuran musik maksimal 150 MB.")
                    output.write(chunk)
            try:
                info = _media_info(ffmpeg, new_file)
                if not info["has_audio"] or not info["duration"] > 0:
                    raise ValueError("Tidak ada audio.")
            except (OSError, RuntimeError, ValueError):
                raise HTTPException(422, "Isi file musik tidak bisa dibaca oleh FFmpeg.") from None
            try:
                waveform = music_waveform(ffmpeg, new_file, info["duration"])
            except (OSError, RuntimeError, ValueError):
                waveform = []
            asset = {"id": asset_id, "file": new_file.name, "name": name[:180],
                     "duration": info["duration"], "waveform": waveform}
            with self.lock:
                state = self._state(folder)
                if self._task(project_key, "export")["status"] == "running":
                    raise HTTPException(409, "Tunggu ekspor selesai sebelum mengganti musik.")
                previous = state.get("music")
                public_asset = self._music({"music": asset}, folder, project_key)
                raw = {**(state.get("draft") or {}), "music": {"id": asset_id}}
                draft = normalize_draft(raw, plan["scenes"], public_asset)
                _write_json(folder / "draft.json", {"draft": draft, "music": asset})
                saved = True
                if previous:
                    _remove_old(folder / previous["file"])
            return {"music": public_asset, "draft": draft}
        finally:
            if not saved:
                _remove_old(new_file)

    def music_media(self, project_key: str, asset_id: str):
        folder = self._folder(project_key)
        with self.lock:
            asset = self._state(folder).get("music")
            if asset and asset["id"] == asset_id:
                path = folder / asset["file"]
                if path.is_file():
                    return FileResponse(path)
        raise HTTPException(404, "Musik tidak ditemukan.")

    def _begin(self, project_key, kind, cfg, plan, operation):
        key = project_key, kind

        def progress(fraction):
            with self.lock:
                task["progress"] = max(task["progress"], min(0.99, fraction))

        def run():
            try:
                result = operation(progress)
            except Exception as exc:
                _LOG.exception("Editor Video: %s gagal", kind)
                with self.lock:
                    task.update(status="failed", error=(str(exc).strip() or "Proses gagal.")[-800:])
            else:
                with self.lock:
                    task.update(result, status="done", progress=1)
            finally:
                with self.lock:
                    task.pop("job_ids", None)

        with self.store.lock, self.lock:
            if self.paused():
                raise HTTPException(409, "Pembaruan sedang berlangsung.")
            if self.busy():
                raise HTTPException(409, "Tunggu proses Editor Video yang sedang berjalan.")
            current = self._plan(project_key, cfg)["scenes"]
            if ([(row["job_id"], row["path"]) for row in current]
                    != [(row["job_id"], row["path"]) for row in plan["scenes"]]):
                raise HTTPException(409, "Isi proyek berubah. Buka ulang editor untuk memuat scene terbaru.")
            task = {"status": "running", "progress": 0, "job_ids": {row["job_id"] for row in current}}
            previous = self.tasks.get(key)
            self.tasks[key] = task
            try:
                threading.Thread(target=run, daemon=True, name=f"video-editor-{kind}").start()
            except RuntimeError:
                if previous is None:
                    self.tasks.pop(key, None)
                else:
                    self.tasks[key] = previous
                raise HTTPException(503, "Proses Editor Video tidak dapat dimulai.") from None
            return self._task(project_key, kind)

    def start_captions(self, project_key: str, payload: dict):
        language = payload.get("language", "auto")
        if language not in ("auto", "id", "en"):
            raise HTTPException(422, "Pilih bahasa Auto Caption yang tersedia.")
        cfg = self.get_cfg()
        self.check_access(cfg)
        plan, ffmpeg = self._prepared(project_key, cfg)
        if not any(scene["has_audio"] for scene in plan["scenes"]):
            raise HTTPException(422, "Tidak ada audio dialog dalam proyek ini.")

        def operation(report):
            cues = transcribe_scenes(ffmpeg, plan["scenes"], language, self.caption_cache, report=report)
            folder = self._folder(project_key)
            with self.lock:
                state = self._state(folder)
                raw = {**(state.get("draft") or {}), "captions": cues}
                draft = normalize_draft(raw, plan["scenes"], self._music(state, folder, project_key))
                _write_json(folder / "draft.json", {**state, "draft": draft})
            return {"captions": draft["captions"]}

        return self._begin(project_key, "captions", cfg, plan, operation)

    def get_captions(self, project_key: str):
        with self.lock:
            return self._task(project_key, "captions")

    def start_export(self, project_key: str, payload: dict):
        cfg = self.get_cfg()
        self.check_access(cfg)
        plan, ffmpeg = self._prepared(project_key, cfg)
        folder = self._folder(project_key)
        ticket = uuid4().hex
        output_path = folder / f"export-{ticket}.mp4"

        def operation(report):
            try:
                render_editor(ffmpeg, plan["scenes"], draft, music_path, output_path, report=report)
                filename = f"{safe_name(plan['title'], limit=64)} - Kolak Durian.mp4"
                result = {"ticket": ticket, "filename": filename, "url": _url(project_key, f"download/{ticket}")}
                with self.export_lock:
                    old = _read_json(folder / "export.json")
                    _write_json(folder / "export.json", {**result, "status": "done", "progress": 1})
                    if old.get("ticket"):
                        _remove_old(folder / f"export-{old['ticket']}.mp4")
            except Exception:
                _remove_old(output_path)
                raise
            return result

        with self.store.lock, self.lock:
            if self.busy():
                raise HTTPException(409, "Tunggu proses Editor Video yang sedang berjalan.")
            state = self._state(folder)
            asset = self._music(state, folder, project_key)
            draft = normalize_draft(_keep_captions(payload, state), plan["scenes"], asset)
            music_path = folder / state["music"]["file"] if draft["music"] else None
            _write_json(folder / "draft.json", {**state, "draft": draft})
            return self._begin(project_key, "export", cfg, plan, operation)

    def get_export(self, project_key: str):
        with self.lock:
            return self._task(project_key, "export")

    def _export_file(self, folder, ticket):
        if len(ticket) == 32 and all(ch in "0123456789abcdef" for ch in ticket):
            result = _read_json(folder / "export.json")
            path = folder / f"export-{ticket}.mp4"
            if result.get("ticket") == ticket and path.is_file():
                return path, result
        raise HTTPException(404, "Hasil ekspor tidak ditemukan. Jalankan ekspor kembali.")

    def download(self, project_key: str, ticket: str):
        path, result = self._export_file(self._folder(project_key), ticket)
        return FileResponse(path, filename=result["filename"], media_type="video/mp4")

    def save_export_copy(self, project_key, ticket, save_video):
        folder = self._folder(project_key)
        with self.export_lock:
            src, result = self._export_file(folder, ticket)
            dest = save_video(src, result, filename=result["filename"])
            _write_json(folder / "export.json", {**result, "downloaded_path": str(dest), "downloaded_source": src.name})
        return dest
