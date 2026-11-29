"""Salinan gambar proyek dengan nama tetap untuk dipakai pipeline luar.

Gambar hasil Flow tetap disimpan di `data/uploads/` dengan nama unik, tetapi
setiap gambar master/board juga disalin ke:

    data/images/<project_id>/master.png
    data/images/<project_id>/scene_XX.png

Edisi terbaru selalu menimpa file yang sama, jadi path-nya stabil.
"""
import os
import shutil
from pathlib import Path

from .store import safe_name


def project_dir(store, project_id):
    return Path(store.dir) / "images" / safe_name(project_id or "project")


def stable_image(store, project_id, name, source):
    """Salin `source` ke path gambar tetap. Mengembalikan Path atau None."""
    source = Path(source)
    if not source.is_file():
        return None
    name = safe_name(name or "image")
    suffix = source.suffix.lower() or ".png"
    dest = project_dir(store, project_id) / f"{name}{suffix}"
    if source.resolve() == dest.resolve():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    shutil.copyfile(source, tmp)
    os.replace(tmp, dest)
    for old in dest.parent.glob(f"{name}.*"):
        if old != dest and old.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            try:
                old.unlink()
            except OSError:
                pass
    return dest
