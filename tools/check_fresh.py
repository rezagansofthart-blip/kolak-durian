"""Pengaman build: gagal kalau ada data pribadi/bekas yang ikut masuk ke paket.

Dicek: folder dist/KolakDurian (hasil PyInstaller) dan isi repo.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BAD_NAMES = {"jobs.json", "profiles.json", "meta.json", "merges.json", "app.log", "Cookies", "Login Data", "Local State",
             "ai-connections.bin", "ai-connections.tmp"}
BAD_DIRS = {"profiles", "app_window", "ai_chrome", "videos", "uploads", "screenshots", ".venv"}
BAD_EXT = {".mp4", ".log"}
# cadangan / file rusak / sisa simpan dari app/safejson.py (bisa berisi data pengguna)
BAD_PATTERN = re.compile(r"\.json\.(bak|rusak-\d+)$|^\..+\.json(\.bak)?\.[0-9a-f]+\.tmp$")

problems = []


def _tutorial(rel):
    """Video tutorial animasi bawaan aplikasi (static/tutorial/NN-*.mp4) memang ikut di paket."""
    parts = rel.parts
    return len(parts) >= 3 and parts[-3:-1] == ("static", "tutorial") and re.match(r"^\d\d-[a-z0-9-]+\.mp4$", parts[-1]) is not None


for base in (ROOT / "dist" / "KolakDurian", ROOT / "data"):
    if not base.exists():
        continue
    for p in base.rglob("*"):
        rel = p.relative_to(ROOT)
        if base.name == "data" and p.name == ".keep":
            continue
        if base.name == "data":
            problems.append(f"file data ikut di repo: {rel}")
        elif p.name in BAD_NAMES or (p.is_dir() and p.name in BAD_DIRS and "playwright" not in str(rel)) \
                or (p.suffix in BAD_EXT and "playwright" not in str(rel) and not _tutorial(rel)) or BAD_PATTERN.search(p.name):
            problems.append(f"file bekas ikut di paket: {rel}")

for p in ROOT.iterdir():
    if BAD_PATTERN.search(p.name):
        problems.append(f"cadangan pengaturan ikut di repo: {p.name}")

cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
if cfg.get("demo_mode"):
    problems.append("config.json: demo_mode masih aktif")
if cfg.get("chrome_path"):
    problems.append("config.json: chrome_path berisi lokasi komputer tertentu")

if problems:
    print("GAGAL – paket tidak fresh:")
    print("\n".join(" - " + x for x in problems))
    sys.exit(1)
print("OK – paket bersih (tanpa akun, video, log, cache, atau pengaturan bekas).")
