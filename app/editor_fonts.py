"""Katalog font yang dipakai bersama oleh pratinjau dan perender Editor Video."""

import json
import re
import shutil
from functools import lru_cache

from .paths import STATIC_DIR


_FONT_DIR = STATIC_DIR / "editor-fonts"
_FAMILY_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .'_-]{0,63}\Z")
_FONT_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\.(?:ttf|otf)\Z", re.IGNORECASE)
_WINDOWS_FAMILIES = ("Segoe UI", "Bahnschrift", "Trebuchet MS", "Georgia", "Impact", "Verdana", "Arial")


def _bundled_faces(faces):
    if not isinstance(faces, list):
        return []
    result = []
    for face in faces:
        if not isinstance(face, dict):
            continue
        name, weight, style = face.get("file"), face.get("weight"), face.get("style")
        if (isinstance(name, str) and _FONT_FILE.fullmatch(name) and (_FONT_DIR / name).is_file()
                and weight in (400, 700) and style in ("normal", "italic")):
            result.append({"file": name, "weight": weight, "style": style})
    return result


@lru_cache(maxsize=1)
def _catalog():
    groups = [{"label": "Font Windows",
               "families": [{"name": name, "faces": []} for name in _WINDOWS_FAMILIES]}]
    files = dict.fromkeys(_WINDOWS_FAMILIES, ())
    try:
        catalog = json.loads((_FONT_DIR / "catalog.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return groups, files
    raw_groups = catalog.get("groups") if isinstance(catalog, dict) else None
    if not isinstance(raw_groups, list):
        return groups, files
    for group in raw_groups:
        if not isinstance(group, dict):
            continue
        label, families = group.get("label"), group.get("families")
        if not isinstance(label, str) or not isinstance(families, list):
            continue
        valid = []
        for family in families:
            if not isinstance(family, dict):
                continue
            name = family.get("name")
            if not isinstance(name, str) or not _FAMILY_NAME.fullmatch(name) or name in files:
                continue
            faces = _bundled_faces(family.get("faces"))
            if not faces:
                continue
            valid.append({"name": name, "faces": faces})
            files[name] = tuple(face["file"] for face in faces)
        if valid:
            groups.append({"label": label, "families": valid})
    return groups, files


def font_groups():
    return _catalog()[0]


def font_family(name, fallback="Segoe UI"):
    files = _catalog()[1]
    return name if isinstance(name, str) and name in files else fallback


def stage_fonts(directory, families):
    """Salin font pilihan ke direktori kerja FFmpeg agar jalur filter tetap relatif."""
    files = _catalog()[1]
    needed = {filename for name in families for filename in files.get(name, ())}
    if not needed:
        return False
    directory.mkdir()
    for filename in needed:
        shutil.copyfile(_FONT_DIR / filename, directory / filename)
    return True
