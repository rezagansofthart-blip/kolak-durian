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
APP_NAME = "Kolak Durian"
RES_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))

_test_home = os.environ.get("KD_BUILD_TEST_HOME") if os.environ.get("KD_BUILD_TEST") == "1" else None
if _test_home:
    HOME_DIR = Path(_test_home).resolve()
elif FROZEN:
    HOME_DIR = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".local" / "share")) / "Kontools"  # nama folder data TETAP "Kontools" supaya akun & video pengguna lama tidak hilang
else:
    HOME_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = HOME_DIR / "data"
CONFIG_PATH = HOME_DIR / "config.json"
DEFAULT_CONFIG_PATH = RES_DIR / "config.json"
STATIC_DIR = RES_DIR / "static"


# Nama aplikasi, batas, dan tarif selalu mengikuti versi program terpasang.
PROGRAM_KEYS = ("app_name", "max_duration_sec", "credit_rate")


def load_config():
    """Pengaturan default dari program + pengaturan milik user (punya user yang menang, kecuali PROGRAM_KEYS)."""
    HOME_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    defaults = json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    defaults["app_name"] = APP_NAME
    if CONFIG_PATH == DEFAULT_CONFIG_PATH:
        return defaults
    user = {}
    if CONFIG_PATH.exists():
        try:
            user = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            user = {}
    if not isinstance(user, dict):
        user = {}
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
