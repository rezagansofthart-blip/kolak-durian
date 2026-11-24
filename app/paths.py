"""Lokasi file Kolak Durian.

- Saat dijalankan dari source (folder biasa): semua ada di folder project.
- Saat dijalankan sebagai .exe (PyInstaller): file program ada di folder instalasi (read-only),
  sedangkan data pengguna (akun, video, log, pengaturan) disimpan di %LOCALAPPDATA%\\KolakDurian.
  Versi lama memakai %LOCALAPPDATA%\\Kontools; folder itu dipindah (rename) otomatis saat pertama kali dibuka.
  Jadi instalasi baru selalu mulai bersih (fresh).
"""
import json
import os
import sys
import time
from pathlib import Path

from . import safejson

FROZEN = bool(getattr(sys, "frozen", False))
APP_NAME = "Kolak Durian"
RES_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))

_test_home = os.environ.get("KD_BUILD_TEST_HOME") if os.environ.get("KD_BUILD_TEST") == "1" else None
if _test_home:
    HOME_DIR = Path(_test_home).resolve()
elif FROZEN:
    HOME_DIR = None  # diisi _pick_home() di bawah
else:
    HOME_DIR = Path(__file__).resolve().parent.parent

LOCAL_DIR = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".local" / "share"))
DATA_FOLDER = "KolakDurian"       # nama folder data sekarang
OLD_DATA_FOLDERS = ("Kontools",)  # nama lama: dipindah otomatis ke DATA_FOLDER


def _has_accounts(home):
    # Cek juga cadangan .bak: profiles.json bisa rusak kalau laptop mati saat menyimpan.
    for name in ("profiles.json", "profiles.json.bak"):
        try:
            if json.loads((home / "data" / name).read_text(encoding="utf-8")):
                return True
        except (OSError, ValueError):
            pass
    return False


def _pick_home():
    """Folder data di %LOCALAPPDATA%. Kalau masih ada folder lama (Kontools), pindahkan (rename) ke
    KolakDurian supaya akun, login, dan video tetap ada. Rename hanya memindah nama folder (cepat, tanpa
    menyalin). Kalau gagal (mis. ada file yang masih terbuka), folder lama tetap dipakai dan dicoba lagi
    saat aplikasi dibuka berikutnya."""
    new = LOCAL_DIR / DATA_FOLDER
    for name in OLD_DATA_FOLDERS:
        old = LOCAL_DIR / name
        if not old.is_dir() or old.is_symlink():
            continue
        if new.exists():
            try:
                new.rmdir()  # hanya berhasil kalau folder baru masih kosong
            except OSError:
                if _has_accounts(new) or not _has_accounts(old):
                    return new
                # folder baru belum punya akun, folder lama punya: sisihkan folder baru, pakai yang lama
                try:
                    os.replace(new, LOCAL_DIR / f"{DATA_FOLDER}-kosong-{int(time.time())}")
                except OSError:
                    return old
        try:
            os.replace(old, new)
        except OSError:
            return old
    return new


if HOME_DIR is None:
    HOME_DIR = _pick_home()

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
    # config.json yang rusak (laptop mati saat menyimpan) dipulihkan dari config.json.bak,
    # supaya kunci lisensi dan pengaturan tidak kembali ke awal.
    user = safejson.read_json(CONFIG_PATH, {})
    merged = {**defaults, **user, **{k: defaults[k] for k in PROGRAM_KEYS if k in defaults}}
    if not CONFIG_PATH.exists() or merged != user:
        safejson.write_json(CONFIG_PATH, merged, force_backup=True)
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
