"""Lokasi file Kolak Durian.

- Saat dijalankan dari source (folder biasa): semua ada di folder project.
- Saat dijalankan sebagai .exe (PyInstaller): file program ada di folder instalasi (read-only),
  sedangkan data pengguna (akun, video, log, pengaturan) disimpan di %LOCALAPPDATA%\\Kontools (nama lama, sengaja tidak diganti).
  Jadi instalasi baru selalu mulai bersih (fresh).
"""
import json
import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
RES_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))

if FROZEN:
    HOME_DIR = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".local" / "share")) / "Kontools"  # nama folder data TETAP "Kontools" supaya akun & video pengguna lama tidak hilang
else:
    HOME_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = HOME_DIR / "data"
CONFIG_PATH = HOME_DIR / "config.json"
DEFAULT_CONFIG_PATH = RES_DIR / "config.json"
STATIC_DIR = RES_DIR / "static"


# Nilai milik program (batas & tarif yang divalidasi di Flow): selalu dari versi terpasang,
# tidak boleh tertimpa config lama milik user.
PROGRAM_KEYS = ("max_duration_sec", "credit_rate")


def load_config():
    """Pengaturan default dari program + pengaturan milik user (punya user yang menang, kecuali PROGRAM_KEYS)."""
    HOME_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    defaults = json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    if CONFIG_PATH == DEFAULT_CONFIG_PATH:
        return defaults
    user = {}
    if CONFIG_PATH.exists():
        try:
            user = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            user = {}
    if user.get("app_name") in (None, "", "Kontools"):   # nama lama → ikut nama baru (Kolak Durian)
        user.pop("app_name", None)
    merged = {**defaults, **user, **{k: defaults[k] for k in PROGRAM_KEYS if k in defaults}}
    if not CONFIG_PATH.exists() or merged != user:
        CONFIG_PATH.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
    return merged


def relaunch_cmd(*args):
    """Perintah untuk menjalankan Kolak Durian lagi (dipakai fitur mulai ulang)."""
    if FROZEN:
        return [sys.executable, *args]
    exe = sys.executable
    if sys.platform.startswith("win") and exe.lower().endswith("python.exe"):
        pw = exe[:-10] + "pythonw.exe"
        exe = pw if Path(pw).exists() else exe
    return [exe, "-m", "app", *args]
