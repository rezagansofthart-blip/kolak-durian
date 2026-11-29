"""Impor project ZIP dari Story Creator (localhost package, manifest schema 1.0).

Isi ZIP: manifest.json, master_reference.png, storyboards/scene_XX.png,
prompts/scene_XX.txt, dan dialogue/scene_XX.json (opsional).

Sejak 1.14.0 gambar bisa dibuat di Flow (Nano Banana 2.1) sebelum video:
- scene tanpa `storyboard` tapi punya `image_prompt` (file .txt) → gambar scene dibuat dulu di Flow;
  scene dengan `storyboard` tetap memakai file itu (boleh dicampur dalam satu ZIP).
- `master_prompt` (file .txt) di manifest dipakai kalau tidak ada `master_reference`: gambar master dibuat
  sekali di awal lalu jadi referensi semua gambar scene (dan bahan video di mode ingredients).

Modul ini hanya mem-parse dan memvalidasi isi ZIP. Penulisan gambar ke folder
uploads dan pembuatan job dilakukan server supaya bisa dites tanpa memanggil Flow.
"""
import hashlib
import io
import json
import re
import uuid
import zipfile
from pathlib import PurePosixPath

from .store import MAX_PROJECT_SCENES
from .project_images import stable_image

MAX_ZIP_BYTES = 200 * 1024 * 1024
MAX_TOTAL_BYTES = 600 * 1024 * 1024
MAX_FILE_BYTES = 60 * 1024 * 1024
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_PROMPT_BYTES = 200 * 1024
MAX_SCENES = MAX_PROJECT_SCENES
MAX_OUTPUTS = 4
MIN_SCENE_DURATION = 3   # durasi per scene (scenes[].duration_seconds) minimal 3 detik

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
MAX_REFERENCE_PHOTOS = 8   # foto wajah model + foto produk (skill Affiliator TikTok)
IMAGE_MAGIC = {
    b"\x89PNG\r\n\x1a\n": ".png",
    b"\xff\xd8\xff": ".jpg",
}

MODEL_ALIASES = {
    "omniflash12": "Omni 1.2 Flash",
    "omni12flash": "Omni 1.2 Flash",
    "omni11flash": "Omni 1.1 Flash",
    "veo31lite": "Veo 3.1 - Lite",
    "veo31fast": "Veo 3.1 - Fast",
    "veo31quality": "Veo 3.1 - Quality",
}

MODES = {"text", "frames", "ingredients"}


class ZipImportError(ValueError):
    """ZIP tidak memenuhi format project Story Creator."""


def _norm(text):
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def _safe_path(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ZipImportError(f"{field} kosong.")
    raw = value.strip()
    if "\\" in raw:
        raise ZipImportError(f"{field} memakai backslash: {raw}")
    path = PurePosixPath(raw)
    if path.is_absolute() or any(part in ("", "..", ".") for part in path.parts):
        raise ZipImportError(f"{field} tidak aman: {raw}")
    return str(path)


def _read_entry(zf, name, limit=MAX_FILE_BYTES):
    try:
        info = zf.getinfo(name)
    except KeyError:
        raise ZipImportError(f"File wajib tidak ada di ZIP: {name}") from None
    if info.is_dir():
        raise ZipImportError(f"Path harus berupa file: {name}")
    if info.flag_bits & 0x1:
        raise ZipImportError(f"File terenkripsi tidak didukung: {name}")
    if info.file_size > limit:
        raise ZipImportError(f"File terlalu besar: {name} ({info.file_size} byte)")
    data = zf.read(name)
    if len(data) > limit:
        raise ZipImportError(f"File terlalu besar: {name}")
    return data


def _image_suffix(name, data):
    suffix = PurePosixPath(name).suffix.lower()
    if suffix not in IMAGE_EXT:
        raise ZipImportError(f"Gambar harus PNG/JPG/WebP: {name}")
    if suffix == ".webp":
        if not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
            raise ZipImportError(f"File bukan WebP valid: {name}")
    else:
        magic = IMAGE_MAGIC.get(data[:8]) or IMAGE_MAGIC.get(data[:3])
        if not magic:
            raise ZipImportError(f"File bukan gambar valid: {name}")
        if suffix in (".jpeg",):
            suffix = ".jpg"
        if magic != suffix:
            raise ZipImportError(f"Ekstensi {suffix} tidak cocok dengan isi gambar: {name}")
    return suffix


def _pick_model(raw, cfg):
    models = [m for m in (cfg.get("models") or []) if isinstance(m, str)]
    target = MODEL_ALIASES.get(_norm(raw), str(raw or "").strip())
    for model in models:
        if _norm(model) == _norm(target):
            return model
    default = cfg.get("default_model")
    if default:
        return default
    return models[0] if models else "Omni 1.2 Flash"


def _read_manifest(zf):
    raw = _read_entry(zf, "manifest.json", MAX_MANIFEST_BYTES)
    try:
        manifest = json.loads(raw.decode("utf-8-sig"))
    except Exception as e:
        raise ZipImportError(f"manifest.json tidak valid: {e}") from None
    if not isinstance(manifest, dict):
        raise ZipImportError("manifest.json harus berupa objek JSON.")
    if str(manifest.get("schema_version")) != "1.0":
        raise ZipImportError("schema_version harus '1.0'.")
    return manifest


def parse_zip(raw_zip, cfg):
    """Validasi ZIP dan kembalikan project + scene siap diantrekan."""
    if not raw_zip:
        raise ZipImportError("File ZIP kosong.")
    if len(raw_zip) > MAX_ZIP_BYTES:
        raise ZipImportError(f"ZIP terlalu besar (maks {MAX_ZIP_BYTES // (1024 * 1024)} MB).")
    if not raw_zip.startswith(b"PK"):
        raise ZipImportError("File bukan ZIP.")

    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_zip))
    except zipfile.BadZipFile as e:
        raise ZipImportError(f"ZIP rusak: {e}") from None

    with zf:
        total = sum(i.file_size for i in zf.infolist() if not i.is_dir())
        if total > MAX_TOTAL_BYTES:
            raise ZipImportError("Isi ZIP terlalu besar setelah diekstrak.")

        manifest = _read_manifest(zf)
        project_id = str(manifest.get("project_id") or "").strip()
        title = str(manifest.get("title") or "").strip()
        if not project_id:
            raise ZipImportError("project_id wajib diisi.")
        if not title:
            title = project_id

        ratio = str(manifest.get("aspect_ratio") or "").strip()
        if ratio not in ("9:16", "16:9"):
            raise ZipImportError("aspect_ratio harus '9:16' atau '16:9'.")
        orientation = "portrait" if ratio == "9:16" else "landscape"

        generation = manifest.get("generation")
        if not isinstance(generation, dict):
            raise ZipImportError("generation wajib berupa objek.")
        max_duration = int(cfg.get("max_duration_sec", 15))
        scenes_raw = manifest.get("scenes")
        # durasi bawaan boleh kosong kalau SEMUA scene punya duration_seconds sendiri
        all_own = isinstance(scenes_raw, list) and bool(scenes_raw) and all(
            isinstance(x, dict) and x.get("duration_seconds") not in (None, "") for x in scenes_raw)
        if generation.get("duration_seconds") in (None, "") and all_own:
            duration = None
        else:
            try:
                duration = int(generation.get("duration_seconds"))
            except (TypeError, ValueError):
                raise ZipImportError("generation.duration_seconds harus angka "
                                     "(atau isi duration_seconds di setiap scene).") from None
            # durasi di luar batas aplikasi dipotong, bukan ditolak
            duration = max(1, min(duration, max_duration))

        quality = str(generation.get("resolution") or cfg.get("default_quality") or "720p").lower()
        if quality not in ("360p", "720p"):
            raise ZipImportError("generation.resolution harus '360p' atau '720p'.")
        model = _pick_model(generation.get("model"), cfg)

        mode = str(generation.get("input_mode") or "ingredients").lower()
        if mode not in MODES:
            raise ZipImportError("generation.input_mode harus text/frames/ingredients.")
        try:
            outputs = int(generation.get("outputs_per_scene", 1) or 1)
        except (TypeError, ValueError):
            outputs = 1
        if outputs < 1 or outputs > MAX_OUTPUTS:
            raise ZipImportError(f"outputs_per_scene harus 1–{MAX_OUTPUTS}.")

        def read_text(name, field):
            name = _safe_path(name, field)
            try:
                text = _read_entry(zf, name, MAX_PROMPT_BYTES).decode("utf-8-sig").strip()
            except UnicodeDecodeError:
                raise ZipImportError(f"Prompt bukan UTF-8: {name}") from None
            if not text:
                raise ZipImportError(f"Prompt kosong: {name}")
            return text

        master = None
        master_prompt = None
        master_name = manifest.get("master_reference")
        if master_name:
            master_name = _safe_path(master_name, "master_reference")
            master_data = _read_entry(zf, master_name)
            master = {"name": master_name, "data": master_data,
                      "suffix": _image_suffix(master_name, master_data)}
        elif manifest.get("master_prompt"):
            master_prompt = read_text(manifest["master_prompt"], "master_prompt")
        # Foto asli pengguna (skill Affiliator TikTok): wajah model dan produk. Dilampirkan di Flow saat
        # membuat gambar master, gambar scene, dan video supaya wajah & produk sama dengan fotonya.
        reference_photos = []
        refs_raw = manifest.get("reference_photos")
        if refs_raw is not None:
            if not isinstance(refs_raw, dict):
                raise ZipImportError("reference_photos harus berupa objek {model: [...], product: [...]}.")
            for role in ("model", "product"):
                items = refs_raw.get(role) or []
                if not isinstance(items, list):
                    raise ZipImportError(f"reference_photos.{role} harus berupa daftar file.")
                for item in items:
                    path = _safe_path(item, f"reference_photos.{role}")
                    data = _read_entry(zf, path)
                    reference_photos.append({"role": role, "name": path, "data": data,
                                             "suffix": _image_suffix(path, data)})
            if len(reference_photos) > MAX_REFERENCE_PHOTOS:
                raise ZipImportError(f"Foto referensi maksimal {MAX_REFERENCE_PHOTOS} file.")
        if mode == "ingredients" and not master and not master_prompt:
            raise ZipImportError("Mode ingredients wajib menyertakan master_reference atau master_prompt.")
        if mode == "frames" and not manifest.get("scenes"):
            raise ZipImportError("Mode frames butuh storyboard.")

        scenes_raw = manifest.get("scenes")
        if not isinstance(scenes_raw, list) or not scenes_raw:
            raise ZipImportError("scenes wajib berisi minimal 1 scene.")
        if len(scenes_raw) > MAX_SCENES:
            raise ZipImportError(f"Jumlah scene melebihi batas {MAX_SCENES}.")

        scenes = []
        seen_ids, seen_orders = set(), set()
        for idx, item in enumerate(scenes_raw):
            if not isinstance(item, dict):
                raise ZipImportError(f"scenes[{idx}] harus berupa objek.")
            sid = str(item.get("id") or "").strip()
            if not sid:
                raise ZipImportError(f"scenes[{idx}].id kosong.")
            if sid in seen_ids:
                raise ZipImportError(f"ID scene duplikat: {sid}")
            seen_ids.add(sid)
            try:
                order = int(item.get("order", idx + 1))
            except (TypeError, ValueError):
                raise ZipImportError(f"scenes[{idx}].order harus angka.") from None
            if order in seen_orders:
                raise ZipImportError(f"order scene duplikat: {order}")
            seen_orders.add(order)

            image_prompt = None
            if item.get("storyboard"):
                storyboard_name = _safe_path(item.get("storyboard"), f"{sid}.storyboard")
                storyboard_data = _read_entry(zf, storyboard_name)
            elif item.get("image_prompt"):
                storyboard_name, storyboard_data = None, None
                image_prompt = read_text(item["image_prompt"], f"{sid}.image_prompt")
            else:
                raise ZipImportError(f"{sid}: isi storyboard (file gambar) atau image_prompt (prompt gambar).")
            prompt_name = _safe_path(item.get("prompt"), f"{sid}.prompt")
            prompt_data = _read_entry(zf, prompt_name, MAX_PROMPT_BYTES)
            try:
                prompt = prompt_data.decode("utf-8-sig").strip()
            except UnicodeDecodeError:
                raise ZipImportError(f"Prompt bukan UTF-8: {prompt_name}") from None
            if not prompt:
                raise ZipImportError(f"Prompt kosong: {prompt_name}")

            dialogue_name = item.get("expected_dialogue")
            dialogue = None
            if dialogue_name:
                dialogue_name = _safe_path(dialogue_name, f"{sid}.expected_dialogue")
                try:
                    dialogue = json.loads(_read_entry(zf, dialogue_name, MAX_PROMPT_BYTES).decode("utf-8-sig"))
                except Exception:
                    dialogue = None

            own = item.get("duration_seconds")
            if own in (None, ""):
                scene_duration = duration
            else:
                try:
                    scene_duration = int(own)
                except (TypeError, ValueError):
                    raise ZipImportError(f"{sid}.duration_seconds harus angka (detik).") from None
                if scene_duration < MIN_SCENE_DURATION:
                    raise ZipImportError(f"Durasi {sid} {scene_duration} detik. Minimal {MIN_SCENE_DURATION} detik per scene.")
                scene_duration = min(scene_duration, max_duration)

            scenes.append({
                "id": sid,
                "order": order,
                "duration": scene_duration,
                "prompt": prompt,
                "storyboard_name": storyboard_name,
                "storyboard_data": storyboard_data,
                "storyboard_suffix": _image_suffix(storyboard_name, storyboard_data) if storyboard_data else None,
                "image_prompt": image_prompt,
                "dialogue": dialogue,
            })

        scenes.sort(key=lambda s: s["order"])
        if [scene["order"] for scene in scenes] != list(range(1, len(scenes) + 1)):
            raise ZipImportError("Urutan scene harus berurutan dan dimulai dari 1.")

    return {
        "project_id": project_id,
        "title": title,
        "aspect_ratio": ratio,
        "orientation": orientation,
        "language": manifest.get("language"),
        "mode": mode,
        "model": model,
        "duration": duration if duration is not None else scenes[0]["duration"],
        "durations": [scene["duration"] for scene in scenes],
        "quality": quality,
        "outputs_per_scene": outputs,
        "master": master,
        "master_prompt": master_prompt,
        "reference_photos": reference_photos,
        "image_scenes": sum(1 for scene in scenes if scene["image_prompt"]),
        "scenes": scenes,
    }


def save_upload(data_dir, data, suffix, tag):
    """Simpan gambar ke uploads; nama berbasis hash supaya gambar sama tidak diduplikasi."""
    digest = hashlib.sha256(data).hexdigest()[:16]
    name = f"{tag}_{digest}{suffix}"
    path = data_dir / "uploads" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(data)
    return name


def queue_project(store, project, data_dir, import_id=None, project_seq=None, review_images=False):
    """Antrekan satu job per scene (dan per output). Mengembalikan (import_id, job_ids)."""
    import_id = import_id or uuid.uuid4().hex[:8]
    master_name = None
    if project["master"]:
        master_name = save_upload(data_dir, project["master"]["data"], project["master"]["suffix"], "zipmaster")
        try:
            stable_image(store, project["project_id"], "master", data_dir / "uploads" / master_name)
        except Exception:
            pass
    # foto wajah dulu, lalu produk (urutan ini dipakai saat melampirkan maks. 3 gambar di Flow)
    photos = sorted(project.get("reference_photos") or [], key=lambda item: item["role"] != "model")
    ref_names = [save_upload(data_dir, item["data"], item["suffix"], "zipref") for item in photos]
    needs_master = bool(project.get("master_prompt")) and not master_name
    # Gambar scene yang dibuat di Flow selalu melampirkan master, baik master dari prompt maupun dari
    # file master_reference di ZIP. Dulu master dari file ZIP tidak ikut terlampir ke gambar scene,
    # dan video dari gambar itu juga dibuat tanpa master, sehingga wajah/pakaian/lokasi berubah.
    uses_master = needs_master or (bool(master_name) and any(s.get("image_prompt") for s in project["scenes"]))
    if uses_master:
        masters = store.meta.setdefault("image_masters", {})
        if needs_master:
            # dibuat sekali oleh worker sebelum gambar scene pertama (lihat Worker._process_image)
            masters[project["project_id"]] = {"prompt": project["master_prompt"], "status": "pending",
                                              "orientation": project["orientation"], "refs": ref_names}
        else:
            # master dari file ZIP: langsung siap dipakai, tidak pernah dibuat ulang
            masters[project["project_id"]] = {"prompt": None, "status": "done", "file": master_name,
                                              "source": "zip", "orientation": project["orientation"],
                                              "refs": ref_names}
        store.save_meta()
    created = []
    for scene in project["scenes"]:
        image_stage = {}
        if scene.get("image_prompt"):
            # gambar scene dibuat dulu di Flow; images diisi worker setelah gambar jadi
            story_name = None
            images = []
            image_stage = {"image_prompt": scene["image_prompt"], "image_status": "pending",
                           "image_history": [], "image_master": uses_master or None,
                           "step": "Menunggu pembuatan gambar"}
        else:
            story_name = save_upload(data_dir, scene["storyboard_data"], scene["storyboard_suffix"], "zipscene")
            try:
                stable_image(store, project["project_id"], scene["id"], data_dir / "uploads" / story_name)
            except Exception:
                pass
            if project["mode"] == "ingredients":
                images = [name for name in (master_name, story_name) if name]
                images = (images + ref_names[:1])[:3]   # + foto wajah model kalau masih muat
            elif project["mode"] == "frames":
                images = [story_name]
            else:
                images = []
            if review_images and story_name and project["mode"] in ("frames", "ingredients"):
                image_stage = {"image_file": story_name, "image_status": "review",
                               "step": "Menunggu persetujuan gambar"}
        for part in range(project["outputs_per_scene"]):
            job = store.add_job(
                prompt=scene["prompt"],
                expected_dialogue=scene["dialogue"],
                mode=project["mode"],
                orientation=project["orientation"],
                resolution="720p",
                quality=project["quality"],
                duration=scene.get("duration") or project["duration"],
                model=project["model"],
                images=images,
                storyboard_image=story_name,
                ref_photos=ref_names,
                project_id=project["project_id"],
                project_title=project["title"],
                project_seq=project_seq,
                import_id=import_id,
                scene_id=scene["id"],
                scene_order=scene["order"],
                project_scene_count=len(project["scenes"]),
                output_index=part + 1,
                source="zip",
                **image_stage,
            )
            created.append(job["id"])
    return import_id, created
