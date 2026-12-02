"""Data publikasi per proyek ZIP: thumbnail (dibuat di Flow), judul, deskripsi, hashtag & tag untuk YouTube dan
Facebook Reels, serta deskripsi produk & hashtag untuk TikTok affiliate.

Sumbernya file OPSIONAL `publish.json` di akar ZIP (manifest.json tidak berubah; ZIP tanpa file ini tetap jalan).
Disimpan di store.meta["publish"][project_id]. Format lengkap: AGENTS.md bagian 42.
"""
import json
import re
import time

MAX_PUBLISH_BYTES = 1024 * 1024
PLATFORMS = ("youtube", "facebook", "tiktok")
# batas tiap kolom (dipotong saat impor supaya tidak membengkak; batas platform ditampilkan di UI)
FIELD_MAX = {"title": 300, "description": 10000, "product_name": 300, "product_description": 10000}
MAX_HASHTAGS = 60
MAX_TAGS = 100
# batas resmi platform (untuk penghitung di UI)
LIMITS = {
    "youtube": {"title": 100, "description": 5000, "tags_chars": 500, "hashtags": 15},
    "facebook": {"title": 255, "description": 2200, "hashtags": 30},
    "tiktok": {"product_name": 255, "product_description": 4000, "hashtags": 30},
}
ASPECTS = {"16:9": "landscape", "9:16": "portrait"}
REF_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(value, limit):
    if not isinstance(value, str):
        return None
    text = _CONTROL.sub("", value.replace("\r\n", "\n").replace("\r", "\n")).strip()
    return text[:limit] if text else None


def _words(value):
    if isinstance(value, str):
        return [w for w in re.split(r"[,\n]|(?<=\S)\s+(?=#)", value) if w.strip()]
    if isinstance(value, list):
        return [w for w in value if isinstance(w, str)]
    return []


def hashtags(value):
    """Daftar hashtag rapi: diawali #, tanpa spasi/tanda baca di dalamnya, tanpa duplikat (huruf besar/kecil)."""
    # daftar: tiap item = satu hashtag ("hujan deras" → #hujanderas); teks: dipisah spasi / koma
    parts = ([w for w in value if isinstance(w, str)] if isinstance(value, list)
             else re.split(r"[\s,]+", value) if isinstance(value, str) else [])
    out, seen = [], set()
    for part in parts:
        tag = re.sub(r"[^\w]", "", part.strip().lstrip("#"), flags=re.UNICODE)
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            out.append("#" + tag[:100])
    return out[:MAX_HASHTAGS]


def tags(value):
    """Tag YouTube: teks biasa (tanpa #), dipisah koma, tanpa duplikat."""
    out, seen = [], set()
    for raw in _words(value):
        tag = re.sub(r"\s+", " ", _CONTROL.sub("", raw)).strip().lstrip("#").strip()
        tag = tag.replace(",", " ").strip()[:100]
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            out.append(tag)
    return out[:MAX_TAGS]


def parse(raw):
    """Isi publish.json → (data, peringatan). Tidak pernah menggagalkan impor ZIP: bagian yang salah diabaikan
    dan dilaporkan sebagai peringatan."""
    warnings = []
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as e:
        return None, [f"publish.json tidak bisa dibaca ({e}); data publikasi diabaikan."]
    if not isinstance(doc, dict):
        return None, ["publish.json harus berupa objek JSON; data publikasi diabaikan."]
    data = {}
    for platform in PLATFORMS:
        section = doc.get(platform)
        if section is None:
            continue
        if not isinstance(section, dict):
            warnings.append(f"publish.json: '{platform}' harus berupa objek; diabaikan.")
            continue
        out = {}
        fields = ("product_name", "product_description") if platform == "tiktok" else ("title", "description")
        for key in fields:
            raw = section.get(key)
            if raw is None:
                continue
            if not isinstance(raw, str):
                warnings.append(f"publish.json: {platform}.{key} harus berupa teks; diabaikan.")
                continue
            value = clean_text(raw, FIELD_MAX[key])
            if value:   # teks kosong: dilewati tanpa peringatan
                out[key] = value
        if "hashtags" in section:
            out["hashtags"] = hashtags(section.get("hashtags"))
        if platform == "youtube" and "tags" in section:
            out["tags"] = tags(section.get("tags"))
        if out:
            data[platform] = out
    thumb = doc.get("thumbnail")
    if thumb is not None:
        if isinstance(thumb, str):
            thumb = {"prompt": thumb}
        if not isinstance(thumb, dict) or not clean_text(thumb.get("prompt"), 6000):
            warnings.append("publish.json: thumbnail.prompt kosong; thumbnail tidak dibuat.")
        else:
            aspect = str(thumb.get("aspect_ratio") or "16:9").strip()
            if aspect not in ASPECTS:
                warnings.append(f"publish.json: thumbnail.aspect_ratio '{aspect}' tidak dikenal; dipakai 16:9.")
                aspect = "16:9"
            refs = [str(r).strip() for r in (thumb.get("references") or []) if isinstance(r, (str, int))]
            bad = [r for r in refs if not REF_ID.match(r)]
            if bad:
                warnings.append(f"publish.json: id referensi thumbnail tidak valid: {', '.join(bad[:5])}.")
            data["thumbnail"] = {"prompt": clean_text(thumb.get("prompt"), 6000), "aspect_ratio": aspect,
                                 "references": list(dict.fromkeys(r for r in refs if REF_ID.match(r)))[:8],
                                 "attach_master": bool(thumb.get("attach_master"))}
    if not data:
        warnings.append("publish.json tidak berisi youtube / facebook / tiktok / thumbnail.")
        return None, warnings
    return data, warnings


def check_refs(data, ref_ids, has_master):
    """Peringatan untuk referensi thumbnail yang tidak ada di manifest (diabaikan saat membuat thumbnail)."""
    thumb = (data or {}).get("thumbnail")
    if not thumb:
        return []
    missing = [r for r in thumb["references"] if r not in ref_ids]
    thumb["references"] = [r for r in thumb["references"] if r in ref_ids]
    out = []
    if missing:
        out.append(f"publish.json: referensi thumbnail tidak ada di manifest: {', '.join(missing[:5])}.")
    if thumb["attach_master"] and not has_master:
        thumb["attach_master"] = False
        out.append("publish.json: thumbnail.attach_master true tapi proyek tidak punya master; diabaikan.")
    return out


def summary(data):
    """Ringkas untuk pratinjau impor."""
    if not data:
        return None
    return {"platforms": [p for p in PLATFORMS if p in data], "thumbnail": bool(data.get("thumbnail"))}


def save(store, project):
    """Simpan data publikasi proyek yang baru diimpor. Panggil di dalam store.lock. Thumbnail yang perlu dibuat
    (baru / prompt berubah / gagal / filenya hilang) diberi status "pending" → diambil worker._claim_thumbnail.
    Mengembalikan True kalau ada thumbnail yang diantrekan."""
    data = project.get("publish")
    if not data:
        return False
    table = store.meta.setdefault("publish", {})
    pid = project["project_id"]
    prev = table.get(pid) if isinstance(table.get(pid), dict) else {}
    record = {"title": project["title"], "zip_name": project.get("zip_name"), "updated": time.time(),
              "orientation": project.get("orientation")}
    for platform in PLATFORMS:
        old = prev.get(platform)
        # suntingan pengguna tidak ditimpa saat rentang scene berikutnya dari ZIP yang sama diimpor
        if isinstance(old, dict) and old.get("edited"):
            record[platform] = old
        elif platform in data:
            record[platform] = dict(data[platform])
    new_thumb = data.get("thumbnail")
    old_thumb = prev.get("thumbnail") if isinstance(prev.get("thumbnail"), dict) else None
    need = False
    if new_thumb:
        same = old_thumb and all(old_thumb.get(k) == new_thumb.get(k)
                                 for k in ("prompt", "aspect_ratio", "references", "attach_master"))
        if old_thumb and (same or old_thumb.get("edited")):
            record["thumbnail"] = old_thumb
            need = old_thumb.get("status") not in ("done", "pending", "running")
            if old_thumb.get("status") == "done" and not (store.dir / "uploads" / str(old_thumb.get("file"))).is_file():
                need = True
            if need:   # gagal / filenya hilang → antre lagi (diambil worker._claim_thumbnail)
                old_thumb.update(status="pending", error=None, tried=[], rejects=0, wait=None, run=None, closed_tries=None)
        else:
            record["thumbnail"] = {**new_thumb, "status": "pending", "file": None, "error": None, "history": []}
            if old_thumb and old_thumb.get("file"):
                record["thumbnail"]["history"] = [old_thumb["file"], *(old_thumb.get("history") or [])][:5]
            need = True
    elif old_thumb:
        record["thumbnail"] = old_thumb
    table[pid] = record
    store.save_meta()
    return need


def files(record):
    """Nama file thumbnail (sekarang + riwayat) milik satu record."""
    thumb = (record or {}).get("thumbnail") or {}
    return [n for n in [thumb.get("file"), *(thumb.get("history") or [])] if isinstance(n, str) and n]
