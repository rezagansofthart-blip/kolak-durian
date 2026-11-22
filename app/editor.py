"""API lokal Editor Video dan penyimpanan draft per proyek."""

import hashlib
import json
import logging
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .editor_captions import caption_setup_status, transcribe_scenes
from .editor_fonts import font_groups
from .editor_render import encode_scene_preview, music_waveform, probe_editor_media, render_editor
from .editor_state import normalize_draft, ordered_scenes
from .merge import MergeError, _completed_jobs, _video_path, ffmpeg_bin, merge_projects, plan_project
from .store import MAX_PROJECT_SCENES, safe_name, scene_order

_LOG = logging.getLogger(__name__)
_MUSIC_EXTENSIONS = {".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg", ".opus"}
_MAX_MUSIC_BYTES = 150 * 1024 * 1024
_SCENE_TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"}
_MAX_SCENE_BYTES = 512 * 1024 * 1024
_PREVIEW_CACHE = {"Cache-Control": "private, max-age=120"}
_PROBE_POOL = ThreadPoolExecutor(max_workers=3, thread_name_prefix="video-editor-probe")
_IDLE = {"status": "idle", "progress": 0}
_KEY = re.compile(r"[0-9a-f]{64}")
_GENERATION = re.compile(r"[0-9a-f]{32}")
_ANY_GENERATION = object()
EditorGeneration = Annotated[str | None, Header(alias="X-Kolak-Editor-Generation")]


@lru_cache(maxsize=512)
def _probe(ffmpeg, path, mtime_ns, size):
    # The stat fields are part of the cache key so regenerated clips get read again.
    return probe_editor_media(ffmpeg, path)


def _media_info(ffmpeg, path):
    stat = path.stat()
    return _probe(ffmpeg, path, stat.st_mtime_ns, stat.st_size)


def _probe_scene(ffmpeg, scene):
    try:
        info = _media_info(ffmpeg, scene["path"])
        if not (info["duration"] > 0 and info["width"] and info["height"]):
            raise ValueError("File tidak berisi gambar video.")
        return {**scene, **info}
    except (RuntimeError, ValueError, OSError):
        raise HTTPException(422, f"Video scene {scene['order']} tidak dapat dibaca oleh FFmpeg.") from None


def _asset_path(folder, asset, preview=False):
    asset_id = asset.get("id")
    suffix = asset.get("suffix")
    if (not isinstance(asset_id, str) or len(asset_id) != 32
            or any(ch not in "0123456789abcdef" for ch in asset_id)
            or not isinstance(suffix, str) or suffix not in _SCENE_TYPES):
        return None
    return folder / (f"scene-{asset_id}-preview.mp4" if preview else f"scene-{asset_id}{suffix}")


def _asset_rows(state):
    rows = state.get("scene_assets")
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _uploaded_scenes(folder, state):
    for asset in _asset_rows(state):
        order = asset.get("order")
        source = _asset_path(folder, asset)
        if type(order) is not int or order <= MAX_PROJECT_SCENES or source is None or not source.is_file():
            continue
        preview = _asset_path(folder, asset, preview=True) if asset.get("proxy") else source
        if not preview.is_file():
            continue
        yield {
            **{name: asset[name] for name in ("order", "name", "duration", "width", "height", "has_audio", "fps")},
            "scene_id": None, "job_id": f"editor-{asset['id']}", "added": True,
            "path": source, "preview_path": preview,
        }


def _media_version(job_id, stat):
    token = f"{job_id}:{stat.st_mtime_ns}:{stat.st_size}".encode()
    return hashlib.blake2s(token, digest_size=8).hexdigest()


def _file_name(file):
    return Path((file.filename or "").replace("\\", "/")).name


def _write_upload(file, target, limit, message):
    if file.size is not None and file.size > limit:
        raise HTTPException(413, message)
    total = 0
    with target.open("xb") as output:
        while chunk := file.file.read(1024 * 1024):
            total += len(chunk)
            if total > limit:
                raise HTTPException(413, message)
            output.write(chunk)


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


@lru_cache(maxsize=512)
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
        self.uploading = False
        self.router = APIRouter(prefix="/api/video-editor", dependencies=[Depends(require_local)])
        for path, handler, method in (
            ("/projects", self.projects, "GET"),
            ("/{project_key}", self.get_project, "GET"),
            ("/{project_key}", self.save_draft, "PUT"),
            ("/{project_key}", self.remove_project, "DELETE"),
            ("/{project_key}/reset", self.reset_project, "POST"),
            ("/{project_key}/restore", self.restore_project, "POST"),
            ("/{project_key}/scene/{order}", self.scene_media, "GET"),
            ("/{project_key}/scenes", self.add_scene, "POST"),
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
            return self.uploading or any(task["status"] == "running" for task in self.tasks.values())

    def uses_job(self, job_id):
        with self.lock:
            return any(task["status"] == "running" and job_id in task["job_ids"]
                       for task in self.tasks.values())

    def _metadata_path(self, project_key):
        if not _KEY.fullmatch(project_key):
            raise HTTPException(404, "Proyek editor tidak ditemukan.")
        return self.root / "project_state" / f"{project_key}.json"

    def _project_metadata(self, project_key):
        metadata = _read_json(self._metadata_path(project_key))
        generation = metadata.get("generation")
        if generation is not None and (not isinstance(generation, str) or not _GENERATION.fullmatch(generation)):
            raise HTTPException(409, "Status proyek editor tidak valid.")
        return metadata

    def _generation_folder(self, project_key, generation):
        name = project_key if generation is None else f"{project_key}-{generation}"
        return self.root / "projects" / name

    def _folder(self, project_key, generation=_ANY_GENERATION):
        metadata = self._project_metadata(project_key)
        if metadata.get("removed"):
            raise HTTPException(404, "Proyek sudah dihapus dari Editor Video.")
        saved = metadata.get("generation")
        self._check_generation(saved, generation)
        return self._generation_folder(project_key, saved)

    @staticmethod
    def _check_generation(saved, requested):
        if requested is not _ANY_GENERATION and saved != requested:
            raise HTTPException(409, "Proyek berubah. Buka ulang proyek sebelum melanjutkan.")

    def _cleanup_retired(self, project_key):
        with self.lock:
            metadata = self._project_metadata(project_key)
            retired = metadata.get("retired")
            if not isinstance(retired, list) or not retired:
                return
            project_root = self.root.resolve() / "projects"
            keep = []
            for generation in retired:
                if generation == metadata.get("generation"):
                    continue
                if generation is not None and (not isinstance(generation, str) or not _GENERATION.fullmatch(generation)):
                    continue
                folder = self._generation_folder(project_key, generation)
                try:
                    target = folder.resolve()
                    if target != project_root / folder.name or target.parent != project_root:
                        continue
                    if target.is_dir():
                        shutil.rmtree(target)
                except (OSError, RuntimeError):
                    # Chrome dapat masih membaca aset lama. Coba lagi setelah jendela dilepas.
                    keep.append(generation)
            if keep != retired:
                try:
                    _write_json(self._metadata_path(project_key), {**metadata, "retired": keep})
                except OSError:
                    _LOG.debug("Daftar pembersihan proyek belum dapat disimpan.", exc_info=True)

    def _change_project(self, project_key, generation, action):
        with self.export_lock, self.store.lock, self.lock:
            self._find_project_id(project_key)
            if self.busy() or self.paused():
                raise HTTPException(409, "Tunggu proses Editor Video atau pembaruan selesai.")
            metadata = self._project_metadata(project_key)
            previous = metadata.get("generation")
            self._check_generation(previous, generation)
            removed = bool(metadata.get("removed"))
            if action == "restore":
                if not removed:
                    raise HTTPException(409, "Proyek sudah tersedia di Editor Video.")
                self._plan(project_key, self.get_cfg())
            elif removed:
                raise HTTPException(404, "Proyek sudah dihapus dari Editor Video.")
            next_generation = uuid4().hex
            retired = metadata.get("retired")
            retired = list(retired) if isinstance(retired, list) else []
            retired.append(previous)
            _write_json(self._metadata_path(project_key), {
                "generation": next_generation,
                "removed": action == "remove",
                "retired": retired,
            })
            for kind in ("export", "captions"):
                self.tasks.pop((project_key, kind), None)
        self._cleanup_retired(project_key)
        return {"ok": True, "generation": next_generation}

    def reset_project(self, project_key: str, generation: EditorGeneration = None):
        return self._change_project(project_key, generation, "reset")

    def remove_project(self, project_key: str, generation: EditorGeneration = None):
        return self._change_project(project_key, generation, "remove")

    def restore_project(self, project_key: str, generation: EditorGeneration = None):
        return self._change_project(project_key, generation, "restore")

    def _plan(self, project_key, cfg):
        try:
            with self.store.lock:
                project_id = self._find_project_id(project_key)
                return plan_project(self.store, cfg, self.data, project_id)
        except MergeError as exc:
            raise HTTPException(409, str(exc)) from None
        except OSError:
            raise HTTPException(409, "Folder video proyek tidak bisa dibaca.") from None

    def _find_project_id(self, project_key):
        self._metadata_path(project_key)
        for job in self.store.jobs:
            project_id = job.get("project_id")
            if project_id and _project_key(project_id) == project_key:
                return project_id
        raise HTTPException(404, "Proyek editor tidak ditemukan.")

    def _prepared(self, project_key, cfg):
        plan = self._plan(project_key, cfg)
        ffmpeg = ffmpeg_bin(cfg)
        if not ffmpeg:
            raise HTTPException(503, "FFmpeg tidak ditemukan. Jalankan ulang pemasang Kolak Durian.")
        if len(plan["scenes"]) > 1:
            plan["scenes"] = list(_PROBE_POOL.map(lambda scene: _probe_scene(ffmpeg, scene), plan["scenes"]))
        else:
            plan["scenes"] = [_probe_scene(ffmpeg, scene) for scene in plan["scenes"]]
        return plan, ffmpeg

    def _all_scenes(self, plan, folder, state):
        return [*plan["scenes"], *_uploaded_scenes(folder, state)]

    def _public_scene(self, project_key, scene):
        preview = scene.get("preview_path", scene["path"])
        url = _url(project_key, f"scene/{scene['order']}")
        try:
            url += f"?v={_media_version(scene['job_id'], preview.stat())}"
        except OSError:
            pass
        return {
            **{name: scene[name] for name in ("order", "scene_id", "job_id", "duration", "width", "height", "has_audio", "fps")},
            "added": bool(scene.get("added")),
            "name": scene.get("name"),
            "video_url": url,
        }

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
        available, removed = [], []
        with self.lock:
            for item in projects:
                project_key = _project_key(item["project_id"])
                metadata = self._project_metadata(project_key)
                rows = removed if metadata.get("removed") else available
                rows.append({**item, "editor_key": project_key, "generation": metadata.get("generation")})
                if metadata.get("retired"):
                    self._cleanup_retired(project_key)
        return {"projects": available, "removed": removed}

    def get_project(self, project_key: str):
        self._folder(project_key)
        plan, _ = self._prepared(project_key, self.get_cfg())
        with self.lock:
            folder = self._folder(project_key)
            state = self._state(folder)
            scenes = [self._public_scene(project_key, scene) for scene in self._all_scenes(plan, folder, state)]
            music = self._music(state, folder, project_key)
            return {
                "project_id": plan["project_id"], "editor_key": project_key, "title": plan["title"], "scenes": scenes,
                "draft": normalize_draft(state.get("draft"), scenes, music), "music": music,
                "export": self._task(project_key, "export"), "caption_task": self._task(project_key, "captions"),
                "caption_setup": caption_setup_status(self.caption_cache),
                "font_groups": font_groups(),
                "generation": self._project_metadata(project_key).get("generation"),
            }

    def save_draft(self, project_key: str, payload: dict, generation: EditorGeneration = None):
        plan, _ = self._prepared(project_key, self.get_cfg())
        with self.lock:
            folder = self._folder(project_key, generation)
            state = self._state(folder)
            music = self._music(state, folder, project_key)
            draft = normalize_draft(_keep_captions(payload, state), self._all_scenes(plan, folder, state), music)
            _write_json(folder / "draft.json", {**state, "draft": draft})
        return {"draft": draft}

    def scene_media(self, project_key: str, order: int, v: str = ""):
        with self.lock:
            folder = self._folder(project_key)
            if order > MAX_PROJECT_SCENES:
                scene = next((scene for scene in _uploaded_scenes(folder, self._state(folder))
                              if scene["order"] == order), None)
        if order > MAX_PROJECT_SCENES:
            if not scene:
                raise HTTPException(404, "Scene tidak ditemukan.")
            path, job_id = scene["preview_path"], scene["job_id"]
        else:
            cfg = self.get_cfg()
            with self.store.lock:
                project_id = self._find_project_id(project_key)
                jobs = _completed_jobs(job for job in self.store.jobs
                                       if job.get("project_id") == project_id and scene_order(job) == order)
            for job in jobs:
                path = _video_path(job["video_file"], cfg, self.data)
                if path:
                    job_id = job["id"]
                    break
            else:
                raise HTTPException(404, "Scene tidak ditemukan.")
        try:
            stat = path.stat()
        except OSError:
            raise HTTPException(404, "Video scene tidak ditemukan.") from None
        if v and v != _media_version(job_id, stat):
            raise HTTPException(404, "Video scene berubah. Muat ulang proyek.")
        return FileResponse(path, media_type=_SCENE_TYPES.get(path.suffix.lower(), "video/mp4"),
                            stat_result=stat, headers=_PREVIEW_CACHE if v else None)

    def _reserve_upload(self, project_key, generation):
        with self.store.lock, self.lock:
            folder = self._folder(project_key, generation)
            if self.busy() or self.paused():
                raise HTTPException(409, "Tunggu proses Editor Video atau pembaruan selesai sebelum menambah media.")
            folder.mkdir(parents=True, exist_ok=True)
            self.uploading = True
            return folder

    def add_scene(self, project_key: str, file: UploadFile = File(...), generation: EditorGeneration = None):
        cfg = self.get_cfg()
        self.check_access(cfg)
        name = _file_name(file)
        suffix = Path(name).suffix.lower()
        if suffix not in _SCENE_TYPES:
            raise HTTPException(415, "Pilih video MP4, MOV, atau WebM.")
        plan, ffmpeg = self._prepared(project_key, cfg)
        folder = self._reserve_upload(project_key, generation)
        item = {"id": uuid4().hex, "suffix": suffix, "name": name[:180]}
        source = _asset_path(folder, item)
        preview = _asset_path(folder, item, preview=True)
        saved = False
        try:
            _write_upload(file, source, _MAX_SCENE_BYTES, "Ukuran video maksimal 512 MB per scene.")
            try:
                info = _media_info(ffmpeg, source)
                if not (info["width"] and info["height"]):
                    raise ValueError("File tidak berisi gambar video.")
                if not info["preview_compatible"]:
                    encode_scene_preview(ffmpeg, source, preview, info["duration"])
            except (OSError, RuntimeError, ValueError):
                raise HTTPException(422, "Video tidak dapat dibaca atau pratinjaunya gagal disiapkan.") from None
            with self.store.lock, self.lock:
                self._check_scenes(plan["scenes"], self._plan(project_key, cfg)["scenes"])
                state = self._state(folder)
                rows = _asset_rows(state)
                numbered = [row["order"] for row in rows if type(row.get("order")) is int]
                order = max([MAX_PROJECT_SCENES, *numbered]) + 1
                item.update(info, order=order, proxy=not info["preview_compatible"])
                new_state = {**state, "scene_assets": [*rows, item]}
                scenes = self._all_scenes(plan, folder, new_state)
                draft = normalize_draft(state.get("draft"), scenes, self._music(state, folder, project_key))
                _write_json(folder / "draft.json", {**new_state, "draft": draft})
                saved = True
                public = [self._public_scene(project_key, scene) for scene in scenes]
                return {"scenes": public, "draft": draft, "scene": public[-1]}
        finally:
            if not saved:
                _remove_old(source)
                _remove_old(preview)
            with self.lock:
                self.uploading = False

    def add_music(self, project_key: str, file: UploadFile = File(...), generation: EditorGeneration = None):
        cfg = self.get_cfg()
        self.check_access(cfg)
        plan, ffmpeg = self._prepared(project_key, cfg)
        name = _file_name(file)
        ext = Path(name).suffix.lower()
        if ext not in _MUSIC_EXTENSIONS:
            raise HTTPException(415, "Pilih musik MP3, M4A, WAV, AAC, FLAC, OGG, atau OPUS.")
        folder = self._reserve_upload(project_key, generation)
        asset_id = uuid4().hex
        new_file = folder / f"music-{asset_id}{ext}"
        saved = False
        try:
            _write_upload(file, new_file, _MAX_MUSIC_BYTES, "Ukuran musik maksimal 150 MB.")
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
            with self.store.lock, self.lock:
                self._check_scenes(plan["scenes"], self._plan(project_key, cfg)["scenes"])
                state = self._state(folder)
                previous = state.get("music")
                public_asset = self._music({"music": asset}, folder, project_key)
                raw = {**(state.get("draft") or {}), "music": {"id": asset_id}}
                draft = normalize_draft(raw, self._all_scenes(plan, folder, state), public_asset)
                _write_json(folder / "draft.json", {**state, "draft": draft, "music": asset})
                saved = True
                if previous:
                    _remove_old(folder / previous["file"])
            return {"music": public_asset, "draft": draft}
        finally:
            if not saved:
                _remove_old(new_file)
            with self.lock:
                self.uploading = False

    def music_media(self, project_key: str, asset_id: str):
        with self.lock:
            folder = self._folder(project_key)
            asset = self._state(folder).get("music")
            if asset and asset["id"] == asset_id:
                path = folder / asset["file"]
                if path.is_file():
                    return FileResponse(path, headers=_PREVIEW_CACHE)
        raise HTTPException(404, "Musik tidak ditemukan.")

    @staticmethod
    def _check_scenes(scenes, current):
        if ([(row["job_id"], row["path"]) for row in current]
                != [(row["job_id"], row["path"]) for row in scenes]):
            raise HTTPException(409, "Isi proyek berubah. Buka ulang editor untuk memuat scene terbaru.")

    def _begin(self, project_key, kind, cfg, scenes, operation):
        key = project_key, kind

        def progress(fraction=None, message=None):
            with self.lock:
                if fraction is not None:
                    task["progress"] = max(task["progress"], min(0.99, fraction))
                if message is not None:
                    task["message"] = message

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
            folder = self._folder(project_key)
            current = self._all_scenes(self._plan(project_key, cfg), folder, self._state(folder))
            self._check_scenes(scenes, current)
            task = {"status": "running", "progress": 0, "job_ids": {row["job_id"] for row in scenes}}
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

    def start_captions(self, project_key: str, payload: dict, generation: EditorGeneration = None):
        language = payload.get("language", "auto")
        if language not in ("auto", "id", "en"):
            raise HTTPException(422, "Pilih bahasa Auto Caption yang tersedia.")
        cfg = self.get_cfg()
        self.check_access(cfg)
        plan, ffmpeg = self._prepared(project_key, cfg)

        def operation(report):
            cues = transcribe_scenes(ffmpeg, caption_scenes, language, self.caption_cache, report=report,
                                     status=lambda message: report(message=message))
            with self.lock:
                state = self._state(folder)
                raw = {**(state.get("draft") or {}), "captions": cues}
                draft = normalize_draft(raw, scenes, self._music(state, folder, project_key))
                _write_json(folder / "draft.json", {**state, "draft": draft})
            return {"captions": draft["captions"]}

        with self.store.lock, self.lock:
            folder = self._folder(project_key, generation)
            state = self._state(folder)
            scenes = self._all_scenes(plan, folder, state)
            if not any(scene["has_audio"] for scene in scenes):
                raise HTTPException(422, "Tidak ada audio dialog dalam proyek ini.")
            caption_scenes = ordered_scenes(scenes, (state.get("draft") or {}).get("scene_order"))
            return self._begin(project_key, "captions", cfg, scenes, operation)

    def get_captions(self, project_key: str):
        with self.lock:
            self._folder(project_key)
            return self._task(project_key, "captions")

    def start_export(self, project_key: str, payload: dict, generation: EditorGeneration = None):
        cfg = self.get_cfg()
        self.check_access(cfg)
        plan, ffmpeg = self._prepared(project_key, cfg)
        ticket = uuid4().hex

        def operation(report):
            try:
                render_editor(ffmpeg, scenes, draft, music_path, output_path, report=report)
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
            folder = self._folder(project_key, generation)
            output_path = folder / f"export-{ticket}.mp4"
            if self.busy():
                raise HTTPException(409, "Tunggu proses Editor Video yang sedang berjalan.")
            state = self._state(folder)
            asset = self._music(state, folder, project_key)
            scenes = self._all_scenes(plan, folder, state)
            draft = normalize_draft(_keep_captions(payload, state), scenes, asset)
            music_path = folder / state["music"]["file"] if draft["music"] else None
            _write_json(folder / "draft.json", {**state, "draft": draft})
            return self._begin(project_key, "export", cfg, scenes, operation)

    def get_export(self, project_key: str):
        with self.lock:
            self._folder(project_key)
            return self._task(project_key, "export")

    def _export_file(self, folder, ticket):
        if len(ticket) == 32 and all(ch in "0123456789abcdef" for ch in ticket):
            result = _read_json(folder / "export.json")
            path = folder / f"export-{ticket}.mp4"
            if result.get("ticket") == ticket and path.is_file():
                return path, result
        raise HTTPException(404, "Hasil ekspor tidak ditemukan. Jalankan ekspor kembali.")

    def download(self, project_key: str, ticket: str):
        with self.lock:
            path, result = self._export_file(self._folder(project_key), ticket)
        return FileResponse(path, filename=result["filename"], media_type="video/mp4")

    def save_export_copy(self, project_key, ticket, save_video):
        with self.export_lock:
            folder = self._folder(project_key)
            src, result = self._export_file(folder, ticket)
            dest = save_video(src, result, filename=result["filename"])
            _write_json(folder / "export.json", {**result, "downloaded_path": str(dest), "downloaded_source": src.name})
        return dest
