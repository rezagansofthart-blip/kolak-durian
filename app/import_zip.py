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
import zlib
from pathlib import PurePosixPath

from . import publish
from .store import MAX_PROJECT_SCENES

# Proyek panjang (1.000+ scene) didukung sejak 1.19.0. ZIP dibaca dari file di disk dan gambar diekstrak satu per
# satu saat diantrekan, jadi ukuran ZIP tidak lagi menghabiskan RAM.
MAX_ZIP_BYTES = 4 * 1024 * 1024 * 1024        # 4 GB (ZIP berisi ribuan storyboard)
MAX_TOTAL_BYTES = 8 * 1024 * 1024 * 1024      # 8 GB setelah diekstrak (anti zip-bomb)
MAX_FILE_BYTES = 60 * 1024 * 1024             # per gambar
MAX_MANIFEST_BYTES = 32 * 1024 * 1024         # manifest.json ribuan scene
MAX_PROMPT_BYTES = 200 * 1024
MAX_RATIO = 200                               # rasio kompresi maksimal per file besar (anti zip-bomb)
MAX_SCENES = 5000                             # per ZIP; proyek lebih panjang dipecah per bagian
assert MAX_SCENES <= MAX_PROJECT_SCENES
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

# Schema 2.0 (1.18.0): daftar referensi per proyek (tokoh, lokasi, properti, produk) yang dilampirkan per scene,
# gambar scene opsional (storyboard / keyframe / none), sampai MAX_INPUTS gambar per video.
SCHEMAS = ("1.0", "2.0")
REF_KINDS = {"character", "location", "property", "product", "style", "other"}
SCENE_IMAGE = {"storyboard", "keyframe", "none"}
MAX_REFERENCES = 300
REF_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


def max_inputs(cfg):
    try:
        return max(1, min(int((cfg or {}).get("max_video_inputs", 8)), 14))
    except (TypeError, ValueError):
        return 8


class ZipImportError(ValueError):
    """ZIP tidak memenuhi format project Story Creator."""


def _read_limited(zf, name, limit):
    """Baca isi file ZIP paling banyak `limit` byte. JANGAN pakai zf.read(): ia mendekompresi seluruh isi ke RAM
    walau `file_size` di header dipalsukan (zip bomb), baru gagal CRC di akhir. File rusak → ZipImportError."""
    try:
        with zf.open(name) as f:
            data = f.read(limit + 1)
    except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, OSError) as e:
        raise ZipImportError(f"File di ZIP rusak / tidak bisa dibaca: {name} ({e})") from None
    if len(data) > limit:
        raise ZipImportError(f"File terlalu besar: {name}")
    return data


class ZipEntry:
    """Gambar di dalam ZIP yang baru dibaca saat disimpan (bukan disimpan di RAM selama validasi)."""
    __slots__ = ("zf", "name", "limit")

    def __init__(self, zf, name, limit=None):
        self.zf, self.name, self.limit = zf, name, limit

    def read(self):
        return _read_limited(self.zf, self.name, self.limit or MAX_FILE_BYTES)


def close_zip(project):
    """Tutup file ZIP milik hasil parse_zip (setelah diantrekan / pratinjau)."""
    zf = (project or {}).pop("_zip", None)
    if zf is not None:
        try:
            zf.close()
        except Exception:
            pass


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


def _read_entry(zf, name, limit=MAX_FILE_BYTES, check_ratio=True):
    try:
        info = zf.getinfo(name)
    except KeyError:
        raise ZipImportError(f"File wajib tidak ada di ZIP: {name}") from None
    if info.is_dir():
        raise ZipImportError(f"Path harus berupa file: {name}")
    if info.flag_bits & 0x1:
        raise ZipImportError(f"File terenkripsi tidak didukung: {name}")
    _check_method(info)
    if info.file_size > limit:
        raise ZipImportError(f"File terlalu besar: {name} ({info.file_size} byte)")
    if check_ratio:
        _check_ratio(info)
    return _read_limited(zf, name, limit)


def _check_method(info):
    """Hanya Stored & Deflate (yang dibuat Windows/ChatGPT/Claude). LZMA/BZIP2 di zipfile Python tidak membatasi hasil
    dekompresi per baca → membaca 16 byte saja bisa memakan puluhan MB RAM (zip bomb), dan stream rusaknya melempar
    error lain."""
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise ZipImportError(f"Metode kompresi ZIP tidak didukung untuk {info.filename}. Buat ulang ZIP-nya dengan "
                             "kompresi biasa (Deflate).")


def _check_ratio(info):
    if info.file_size > 8 * 1024 * 1024 and info.file_size > MAX_RATIO * max(info.compress_size, 1):
        raise ZipImportError(f"File mencurigakan (rasio kompresi terlalu tinggi): {info.filename}")


def _image_entry(zf, name, limit=MAX_FILE_BYTES):
    """Validasi gambar dari header-nya saja; isinya dibaca nanti lewat ZipEntry. Mengembalikan (entry, suffix)."""
    try:
        info = zf.getinfo(name)
    except KeyError:
        raise ZipImportError(f"File wajib tidak ada di ZIP: {name}") from None
    if info.is_dir():
        raise ZipImportError(f"Path harus berupa file: {name}")
    if info.flag_bits & 0x1:
        raise ZipImportError(f"File terenkripsi tidak didukung: {name}")
    _check_method(info)
    if info.file_size > limit:
        raise ZipImportError(f"File terlalu besar: {name} ({info.file_size} byte)")
    _check_ratio(info)
    try:
        with zf.open(name) as f:
            head = f.read(16)
    except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, OSError) as e:
        raise ZipImportError(f"{name} tidak bisa dibaca: {e}") from None
    return ZipEntry(zf, name, limit), _image_suffix(name, head)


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
    # Manifest sudah dibatasi keras 32 MB; JSON ribuan scene yang mirip-mirip bisa terkompres > 200×,
    # jadi pemeriksaan rasio tidak dipakai di sini (supaya manifest 20 MB+ tetap diterima).
    raw = _read_entry(zf, "manifest.json", MAX_MANIFEST_BYTES, check_ratio=False)
    try:
        manifest = json.loads(raw.decode("utf-8-sig"))
    except Exception as e:
        raise ZipImportError(f"manifest.json tidak valid: {e}") from None
    if not isinstance(manifest, dict):
        raise ZipImportError("manifest.json harus berupa objek JSON.")
    if str(manifest.get("schema_version")) not in SCHEMAS:
        raise ZipImportError("schema_version harus '1.0' atau '2.0'.")
    return manifest


def parse_zip(raw_zip, cfg):
    """Validasi ZIP dan kembalikan project + scene siap diantrekan.
    raw_zip = bytes ATAU file biner yang bisa di-seek (unggahan di disk, untuk ZIP besar). ZIP tetap terbuka di
    project["_zip"] sampai close_zip(project) supaya gambar dibaca saat queue_project."""
    if isinstance(raw_zip, (bytes, bytearray)):
        size, head, source = len(raw_zip), bytes(raw_zip[:2]), io.BytesIO(raw_zip)
    else:
        source = raw_zip
        source.seek(0, 2); size = source.tell(); source.seek(0)
        head = source.read(2); source.seek(0)
    if not size:
        raise ZipImportError("File ZIP kosong.")
    if size > MAX_ZIP_BYTES:
        raise ZipImportError(f"ZIP terlalu besar (maks {MAX_ZIP_BYTES // (1024 ** 3)} GB).")
    if head != b"PK":
        raise ZipImportError("File bukan ZIP.")

    try:
        zf = zipfile.ZipFile(source)
    except zipfile.BadZipFile as e:
        raise ZipImportError(f"ZIP rusak: {e}") from None
    try:
        project = _parse_open_zip(zf, cfg)
    except BaseException:
        zf.close()
        raise
    project["_zip"] = zf
    return project


def _parse_open_zip(zf, cfg):
    if True:   # (isi lama dari blok `with zf:`; ZIP sekarang ditutup oleh close_zip)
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
            master_data, master_suffix = _image_entry(zf, master_name)
            master = {"name": master_name, "data": master_data, "suffix": master_suffix}
        elif manifest.get("master_prompt"):
            master_prompt = read_text(manifest["master_prompt"], "master_prompt")
        # Foto asli pengguna (skill Affiliator TikTok): wajah model dan produk. Dilampirkan di Flow saat
        # membuat gambar master, gambar scene, dan video supaya wajah & produk sama dengan fotonya.
        reference_photos = []
        refs_raw = manifest.get("reference_photos")
        if str(manifest.get("schema_version")) == "2.0" and refs_raw:
            raise ZipImportError("Schema 2.0 tidak memakai reference_photos. Masukkan foto wajah/produk ke references "
                                 "(kind character/product, isi 'image') lalu rujuk id-nya di scene.")
        if refs_raw is not None:
            if not isinstance(refs_raw, dict):
                raise ZipImportError("reference_photos harus berupa objek {model: [...], product: [...]}.")
            for role in ("model", "product"):
                items = refs_raw.get(role) or []
                if not isinstance(items, list):
                    raise ZipImportError(f"reference_photos.{role} harus berupa daftar file.")
                for item in items:
                    path = _safe_path(item, f"reference_photos.{role}")
                    data, suffix = _image_entry(zf, path)
                    reference_photos.append({"role": role, "name": path, "data": data, "suffix": suffix})
            if len(reference_photos) > MAX_REFERENCE_PHOTOS:
                raise ZipImportError(f"Foto referensi maksimal {MAX_REFERENCE_PHOTOS} file.")
        schema = str(manifest.get("schema_version"))
        v2 = schema == "2.0"
        limit = max_inputs(cfg)
        references, ref_ids = [], {}
        if v2:
            refs_raw = manifest.get("references") or []
            if not isinstance(refs_raw, list):
                raise ZipImportError("references harus berupa daftar.")
            if len(refs_raw) > MAX_REFERENCES:
                raise ZipImportError(f"references maksimal {MAX_REFERENCES}.")
            for idx, ref in enumerate(refs_raw):
                if not isinstance(ref, dict):
                    raise ZipImportError(f"references[{idx}] harus berupa objek.")
                rid = str(ref.get("id") or "").strip()
                if not REF_ID.match(rid):
                    raise ZipImportError(f"references[{idx}].id tidak valid: '{rid}' (huruf, angka, _ . -; maks. 64).")
                if rid in ref_ids:
                    raise ZipImportError(f"ID referensi duplikat: {rid}")
                kind = str(ref.get("kind") or "other").strip().lower()
                if kind not in REF_KINDS:
                    raise ZipImportError(f"{rid}: kind harus salah satu dari {', '.join(sorted(REF_KINDS))}.")
                has_img, has_prompt = bool(ref.get("image")), bool(ref.get("prompt"))
                if has_img == has_prompt:
                    raise ZipImportError(f"{rid}: isi salah satu, 'image' (file gambar) ATAU 'prompt' (file .txt).")
                item = {"id": rid, "kind": kind, "prompt": None, "name": None, "data": None, "suffix": None}
                if has_img:
                    path = _safe_path(ref["image"], f"{rid}.image")
                    data, suffix = _image_entry(zf, path)
                    item.update(name=path, data=data, suffix=suffix)
                else:
                    item["prompt"] = read_text(ref["prompt"], f"{rid}.prompt")
                ref_ids[rid] = item
                references.append(item)
        if not v2 and mode == "ingredients" and not master and not master_prompt:
            raise ZipImportError("Mode ingredients wajib menyertakan master_reference, master_prompt, "
                                 "atau pakai schema 2.0 dengan references.")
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
            scene_refs, scene_image, attach_master, scene_mode = [], "storyboard", True, mode
            if v2:
                scene_mode = str(item.get("input_mode") or mode).strip().lower()
                if scene_mode not in MODES:
                    raise ZipImportError(f"{sid}.input_mode harus text/frames/ingredients.")
                scene_image = str(item.get("scene_image") or ("none" if scene_mode == "text" else "storyboard")).strip().lower()
                if scene_image not in SCENE_IMAGE:
                    raise ZipImportError(f"{sid}.scene_image harus storyboard, keyframe, atau none.")
                raw_refs = item.get("references") or []
                if not isinstance(raw_refs, list):
                    raise ZipImportError(f"{sid}.references harus berupa daftar id referensi.")
                for rid in raw_refs:
                    rid = str(rid).strip()
                    if rid not in ref_ids:
                        raise ZipImportError(f"{sid}: referensi '{rid}' tidak ada di daftar references.")
                    if rid in scene_refs:
                        raise ZipImportError(f"{sid}: referensi '{rid}' disebut dua kali.")
                    scene_refs.append(rid)
                attach_master = bool(item.get("attach_master", False))
                if attach_master and not (master or master_prompt):
                    raise ZipImportError(f"{sid}: attach_master true tapi master_reference/master_prompt tidak ada.")
                if scene_mode == "text" and (scene_refs or scene_image != "none" or attach_master):
                    raise ZipImportError(f"{sid}: input_mode text tidak memakai gambar (kosongkan references, "
                                         "scene_image none).")
            if v2 and scene_image == "none":
                if scene_mode == "frames":
                    raise ZipImportError(f"{sid}: mode frames butuh gambar scene (scene_image storyboard/keyframe).")
                storyboard_name, storyboard_data = None, None
                if scene_mode == "ingredients" and not scene_refs and not attach_master:
                    raise ZipImportError(f"{sid}: tidak ada gambar yang dilampirkan (references kosong, scene_image "
                                         "none). Isi references atau pakai input_mode text.")
            elif item.get("storyboard"):
                storyboard_name = _safe_path(item.get("storyboard"), f"{sid}.storyboard")
                storyboard_data, storyboard_suffix = _image_entry(zf, storyboard_name)
            elif item.get("image_prompt"):
                storyboard_name, storyboard_data = None, None
                image_prompt = read_text(item["image_prompt"], f"{sid}.image_prompt")
            elif not v2 and mode == "text":
                # schema 1.0 mode teks: video dibuat dari prompt saja, jadi gambar scene tidak wajib
                storyboard_name, storyboard_data = None, None
            else:
                raise ZipImportError(f"{sid}: isi storyboard (file gambar) atau image_prompt (prompt gambar)"
                                     + (", atau scene_image none." if v2 else "."))
            if v2:
                # video: ingredients = referensi + gambar scene + master; frames = 1 gambar (frame awal).
                # gambar scene dibuat dari referensi (+ master) → juga dibatasi.
                total = (len(scene_refs) + (scene_image != "none") + bool(attach_master)
                         if scene_mode == "ingredients" else len(scene_refs) + bool(attach_master))
                if total > limit:
                    raise ZipImportError(f"{sid}: {total} gambar dilampirkan ke video (referensi {len(scene_refs)}"
                                         f"{' + gambar scene' if scene_image != 'none' else ''}"
                                         f"{' + master' if attach_master else ''}). Maksimal {limit}.")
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
                "storyboard_suffix": storyboard_suffix if storyboard_data else None,
                "image_prompt": image_prompt,
                "dialogue": dialogue,
                "references": scene_refs,
                "scene_image": scene_image,
                "attach_master": attach_master,
                "mode": scene_mode,
            })

        scenes.sort(key=lambda s: s["order"])
        if [scene["order"] for scene in scenes] != list(range(1, len(scenes) + 1)):
            raise ZipImportError("Urutan scene harus berurutan dan dimulai dari 1.")

        # publish.json (opsional): judul/deskripsi/hashtag/tag + prompt thumbnail. Tidak pernah menggagalkan impor.
        publish_data, publish_warnings = None, []
        if "publish.json" in zf.NameToInfo:
            try:
                publish_data, publish_warnings = publish.parse(
                    _read_entry(zf, "publish.json", publish.MAX_PUBLISH_BYTES))
            except ZipImportError as e:
                publish_warnings = [f"publish.json diabaikan: {e}"]
            publish_warnings += publish.check_refs(publish_data, set(ref_ids), bool(master or master_prompt))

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
        "schema": schema,
        "references": references,
        "image_scenes": sum(1 for scene in scenes if scene["image_prompt"]),
        "scenes": scenes,
        "publish": publish_data,
        "publish_warnings": publish_warnings,
    }


def save_upload(data_dir, data, suffix, tag):
    """Simpan gambar ke uploads; nama berbasis hash supaya gambar sama tidak diduplikasi."""
    if isinstance(data, ZipEntry):
        data = data.read()   # baru dibaca di sini: satu gambar di RAM pada satu waktu
    digest = hashlib.sha256(data).hexdigest()[:16]
    name = f"{tag}_{digest}{suffix}"
    path = data_dir / "uploads" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(data)
    return name


def _keep_previous(prev, new, data_dir=None):
    """Impor rentang scene berikutnya dari ZIP yang sama: gambar referensi/master yang sudah dibuat (atau sedang
    dibuat) untuk proyek ini tetap dipakai kalau prompt-nya sama. Yang gagal, atau yang "done" tapi filenya
    sudah hilang dari disk, diganti data baru (dibuat ulang)."""
    if (isinstance(prev, dict) and prev.get("status") == "done" and data_dir is not None
            and not (prev.get("file") and (data_dir / "uploads" / prev["file"]).is_file())):
        return new
    if (isinstance(prev, dict) and prev.get("status") in ("done", "pending", "running")
            and all(prev.get(k) == new.get(k) for k in ("kind", "prompt", "orientation") if k in new)
            and (new.get("prompt") or prev.get("file") == new.get("file"))):
        return prev
    return new


def ref_library_key(kind, rid, prompt, orientation):
    """Kunci pustaka referensi antar-ZIP: id + jenis + isi prompt yang PERSIS sama + orientasi."""
    digest = hashlib.sha256(str(prompt or "").encode("utf-8")).hexdigest()[:20]
    return f"{kind}|{rid}|{orientation}|{digest}"


def _queue_v2(store, project, data_dir, import_id):
    """Schema 2.0: referensi proyek + gambar scene opsional. Referensi dari prompt dibuat sekali (oleh job pertama
    yang membutuhkannya) lalu dipakai ulang; kalau id + prompt sama persis sudah pernah dibuat (ZIP bagian
    sebelumnya), gambar dari pustaka langsung dipakai."""
    # Tahap 1: baca & simpan SEMUA gambar dari ZIP dulu. Kalau ada yang rusak, impor berhenti di sini sebelum
    # satu kartu pun masuk antrean (dulu scene 1..N-1 sudah telanjur diantrekan & dikerjakan worker).
    master_name = None
    if project["master"]:
        master_name = save_upload(data_dir, project["master"]["data"], project["master"]["suffix"], "zipmaster")
    ref_files = {ref["id"]: save_upload(data_dir, ref["data"], ref["suffix"], "zipref2")
                 for ref in project["references"] if ref["data"]}
    story_names = {scene["id"]: save_upload(data_dir, scene["storyboard_data"], scene["storyboard_suffix"], "zipscene")
                   for scene in project["scenes"] if scene["scene_image"] != "none" and not scene.get("image_prompt")}
    # Tahap 2: tulis meta + kartu sekaligus di dalam kunci (worker tidak bisa mengambil kartu setengah jadi).
    with store.lock:
        return _commit_v2(store, project, data_dir, import_id, master_name, ref_files, story_names)


def _commit_v2(store, project, data_dir, import_id, master_name, ref_files, story_names):
    pid = project["project_id"]
    orientation = project["orientation"]
    library = store.meta.setdefault("ref_library", {})
    refs = {}
    reused = 0
    for ref in project["references"]:
        info = {"kind": ref["kind"], "prompt": ref["prompt"], "file": None, "status": "pending", "error": None,
                "orientation": orientation, "source": "prompt"}
        if ref["id"] in ref_files:
            info.update(file=ref_files[ref["id"]], status="done", source="zip")
        else:
            key = ref_library_key(ref["kind"], ref["id"], ref["prompt"], orientation)
            info["library"] = key
            known = library.get(key)
            if known and (data_dir / "uploads" / known).is_file():
                info.update(file=known, status="done", source="library")
        refs[ref["id"]] = _keep_previous(((store.meta.get("image_refs") or {}).get(pid) or {}).get(ref["id"]), info,
                                         data_dir)
        # dihitung SETELAH _keep_previous: rentang berikutnya dari ZIP yang sama memakai data proyek ini, bukan pustaka
        if refs[ref["id"]] is info and info.get("source") == "library":
            reused += 1
    store.meta.setdefault("image_refs", {})[pid] = {**((store.meta.get("image_refs") or {}).get(pid) or {}), **refs}
    needs_master = bool(project.get("master_prompt")) and not master_name
    if needs_master or master_name:
        masters = store.meta.setdefault("image_masters", {})
        masters[pid] = _keep_previous(masters.get(pid),
                                      {"prompt": project["master_prompt"], "status": "pending", "orientation": orientation, "refs": []}
                                      if needs_master else
                                      {"prompt": None, "status": "done", "file": master_name, "source": "zip",
                                       "orientation": orientation, "refs": []}, data_dir)
    store.save_meta()
    created = []
    for scene in project["scenes"]:
        has_scene_image = scene["scene_image"] != "none"
        image_stage, story_name = {}, None
        if has_scene_image and scene.get("image_prompt"):
            image_stage = {"image_prompt": scene["image_prompt"], "image_status": "pending", "image_history": [],
                           "image_master": bool(scene["attach_master"] and (needs_master or master_name)) or None,
                           "step": "Menunggu pembuatan gambar"}
        elif has_scene_image:
            story_name = story_names[scene["id"]]
        known = [refs[r]["file"] for r in scene["references"] if refs[r]["file"]]
        smode = scene.get("mode") or project["mode"]
        if smode == "frames":
            images = [story_name] if story_name else []
        elif smode == "ingredients":
            images = known + ([story_name] if story_name else []) + ([master_name] if scene["attach_master"] and master_name else [])
        else:
            images = []
        for part in range(project["outputs_per_scene"]):
            job = store.add_job(
                save=False,
                prompt=scene["prompt"], expected_dialogue=scene["dialogue"], mode=smode,
                orientation=orientation, resolution="720p", quality=project["quality"],
                duration=scene.get("duration") or project["duration"], model=project["model"],
                images=images, storyboard_image=story_name, ref_photos=[],
                schema="2.0", ref_ids=list(scene["references"]), scene_image=scene["scene_image"],
                attach_master=bool(scene["attach_master"]),
                project_id=pid, project_title=project["title"], import_id=import_id, zip_name=project.get("zip_name"),
                scene_id=scene["id"], scene_order=scene["order"], project_scene_count=project.get("scene_count") or len(project["scenes"]),
                output_index=part + 1, source="zip", **image_stage)
            created.append(job["id"])
    store.save(force_backup=True)   # sekali untuk semua kartu (dulu sekali per kartu)
    if reused:
        store.log(f"{reused} gambar referensi dipakai ulang dari pustaka (id & prompt sama dengan proyek sebelumnya).",
                  "success")
    return import_id, created


def queue_project(store, project, data_dir, import_id=None):
    """Antrekan satu job per scene (dan per output). Mengembalikan (import_id, job_ids)."""
    import_id = import_id or uuid.uuid4().hex[:8]
    if project.get("schema") == "2.0":
        return _queue_v2(store, project, data_dir, import_id)
    # Tahap 1: semua gambar dibaca & disimpan dulu (lihat _queue_v2).
    master_name = None
    if project["master"]:
        master_name = save_upload(data_dir, project["master"]["data"], project["master"]["suffix"], "zipmaster")
    # foto wajah dulu, lalu produk (urutan ini dipakai saat melampirkan maks. 3 gambar di Flow)
    photos = sorted(project.get("reference_photos") or [], key=lambda item: item["role"] != "model")
    ref_names = [save_upload(data_dir, item["data"], item["suffix"], "zipref") for item in photos]
    story_names = {scene["id"]: save_upload(data_dir, scene["storyboard_data"], scene["storyboard_suffix"], "zipscene")
                   for scene in project["scenes"] if not scene.get("image_prompt") and scene.get("storyboard_data")}
    # Tahap 2: meta + kartu sekaligus di dalam kunci.
    with store.lock:
        return _commit_v1(store, project, data_dir, import_id, master_name, ref_names, story_names)


def _commit_v1(store, project, data_dir, import_id, master_name, ref_names, story_names):
    needs_master = bool(project.get("master_prompt")) and not master_name
    # Gambar scene yang dibuat di Flow selalu melampirkan master, baik master dari prompt maupun dari
    # file master_reference di ZIP. Dulu master dari file ZIP tidak ikut terlampir ke gambar scene,
    # dan video dari gambar itu juga dibuat tanpa master, sehingga wajah/pakaian/lokasi berubah.
    # Master dari PROMPT hanya dibuat di tahap gambar scene (schema 1.0). Kalau semua scene memakai storyboard dari
    # ZIP, tidak ada yang membuatnya → jangan dicatat (dulu tertinggal "pending" selamanya); storyboard-nya sudah
    # membawa tampilan karakter. Master dari FILE tetap dilampirkan ke video mode ingredients (lihat bawah).
    has_image_stage = any(s.get("image_prompt") for s in project["scenes"])
    needs_master = needs_master and has_image_stage
    uses_master = (needs_master or bool(master_name)) and has_image_stage
    # Master dari FILE ZIP selalu dicatat (status done), juga kalau semua scene memakai storyboard: thumbnail
    # (publish.json attach_master), Editor & pembersih penyimpanan membaca master proyek dari image_masters.
    if needs_master or master_name:
        masters = store.meta.setdefault("image_masters", {})
        if needs_master:
            # dibuat sekali oleh worker sebelum gambar scene pertama (lihat Worker._process_image)
            new = {"prompt": project["master_prompt"], "status": "pending",
                   "orientation": project["orientation"], "refs": ref_names}
        else:
            # master dari file ZIP: langsung siap dipakai, tidak pernah dibuat ulang
            new = {"prompt": None, "status": "done", "file": master_name,
                   "source": "zip", "orientation": project["orientation"], "refs": ref_names}
        masters[project["project_id"]] = _keep_previous(masters.get(project["project_id"]), new, data_dir)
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
            story_name = story_names.get(scene["id"])   # None: schema 1.0 mode teks tanpa gambar
            if project["mode"] == "ingredients":
                images = [name for name in (master_name, story_name) if name]
                images = (images + ref_names[:1])[:3]   # + foto wajah model kalau masih muat
            elif project["mode"] == "frames":
                images = [story_name]
            else:
                images = []
        for part in range(project["outputs_per_scene"]):
            job = store.add_job(
                save=False,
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
                zip_name=project.get("zip_name"),
                import_id=import_id,
                scene_id=scene["id"],
                scene_order=scene["order"],
                project_scene_count=project.get("scene_count") or len(project["scenes"]),
                output_index=part + 1,
                source="zip",
                **image_stage,
            )
            created.append(job["id"])
    store.save(force_backup=True)   # sekali untuk semua kartu (dulu sekali per kartu)
    return import_id, created
