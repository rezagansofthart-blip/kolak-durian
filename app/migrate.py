"""Impor otomatis data dari Kolak Durian versi portabel ke versi installer.

Yang dibawa: daftar akun + profil Chrome-nya (sesi login), riwayat video, video internal, pengaturan.
Cache Chrome yang besar dan tidak penting dilewati supaya cepat.
Sesi login hanya bisa dipakai di komputer & user Windows yang sama (aturan keamanan Windows/Chrome).
"""
import json
import shutil
import time
from pathlib import Path

from . import safejson

# Folder cache Chrome yang aman dilewati (akan dibuat ulang otomatis oleh Chrome)
SKIP = {
    "Cache", "Code Cache", "GPUCache", "DawnGraphiteCache", "DawnWebGPUCache", "GrShaderCache",
    "ShaderCache", "GraphiteDawnCache", "component_crx_cache", "extensions_crx_cache",
    "optimization_guide_model_store", "OptGuidePredictionModels", "Crashpad", "BrowserMetrics",
    "Safe Browsing", "CertificateRevocation", "OnDeviceHeadSuggestModel", "WasmTtsEngine",
    "app_window", "__pycache__",
}


def _ignore(_dir, names):
    return [n for n in names if n in SKIP or n.startswith("BrowserMetrics") or n.endswith(".pma")]


def _accounts(data_dir: Path):
    try:
        profiles = json.loads((data_dir / "profiles.json").read_text(encoding="utf-8"))
        return profiles if isinstance(profiles, list) else []
    except Exception:
        return []


def find_old_data_dirs(exclude: Path):
    """Cari data versi portabel di lokasi umum dengan kedalaman terbatas."""
    home = Path.home()
    roots = [home / "Downloads", home / "Desktop", home / "Documents", home]
    found = []
    seen = set()
    for root in roots:
        if not root.is_dir():
            continue
        patterns = ["*/data/profiles.json", "*/*/data/profiles.json", "*/*/*/data/profiles.json"]
        for pat in patterns:
            try:
                for pj in root.glob(pat):
                    d = pj.parent
                    key = str(d.resolve()).lower()
                    if key in seen or d.resolve() == exclude.resolve():
                        continue
                    seen.add(key)
                    app_dir = d.parent
                    folder_name = "".join(c for c in app_dir.name.lower() if c.isalnum())
                    is_portable = ((app_dir / "app" / "flow.py").is_file()
                                   or "kontools" in str(app_dir).lower()
                                   or (folder_name.startswith("kolakdurian") and (app_dir / "config.json").is_file()))
                    if is_portable and _accounts(d):
                        found.append(d)
            except Exception:
                continue
    # yang paling baru dipakai duluan
    found.sort(key=lambda d: (d / "profiles.json").stat().st_mtime, reverse=True)
    return found


# Milik INSTALASI INI, bukan data lama: ID perangkat & kode lisensi yang sudah aktif di dashboard tidak boleh
# tertimpa meta.json versi portabel (perangkat bisa dianggap baru / lisensi hilang).
KEEP_META = ("device_id", "device_name", "license_key", "license")


def import_old(src: Path, dest: Path, old_config: Path = None, dest_config: Path = None):
    """Salin data lama ke folder data baru. Mengembalikan jumlah akun yang dibawa."""
    dest.mkdir(parents=True, exist_ok=True)
    try:
        current = json.loads((dest / "meta.json").read_text(encoding="utf-8"))
    except Exception:
        current = {}
    keep = {k: current[k] for k in KEEP_META if isinstance(current, dict) and current.get(k)}
    for name in ("profiles.json", "jobs.json", "meta.json", "merges.json"):
        f = src / name
        if not f.exists():
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue   # file lama rusak: data instalasi ini dibiarkan
        # ditulis atomik + .bak ikut diperbarui; dulu disalin biasa dan .bak instalasi baru (bisa kosong) tertinggal,
        # sehingga kalau file ini rusak, pemulihan dari .bak menghapus semua akun hasil impor
        safejson.write_json(dest / name, data, force_backup=True)
    for sub in ("profiles", "videos", "uploads"):
        s = src / sub
        if s.is_dir():
            shutil.copytree(s, dest / sub, ignore=_ignore, dirs_exist_ok=True)
    # pengaturan lama (kecuali lokasi khusus komputer lain)
    if old_config and dest_config and old_config.exists():
        try:
            old = json.loads(old_config.read_text(encoding="utf-8"))
            cur = json.loads(dest_config.read_text(encoding="utf-8")) if dest_config.exists() else {}
            for k in ("max_parallel", "default_model", "default_duration_sec", "headless", "close_chrome_after",
                      "keep_open_on_error", "auto_detect_login", "credit_reset_time", "video_dir"):
                if k in old:
                    cur[k] = old[k]
            safejson.write_json(dest_config, cur, force_backup=True)
        except Exception:
            pass
    meta_f = dest / "meta.json"
    try:
        meta = json.loads(meta_f.read_text(encoding="utf-8")) if meta_f.exists() else {}
    except Exception:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    meta.update(keep)
    meta["imported_from"] = str(src)
    meta["imported_at"] = time.time()
    safejson.write_json(meta_f, meta, force_backup=True)
    return len(_accounts(dest))


def auto_import_if_fresh(dest: Path, dest_config: Path):
    """Bawa akun dari versi portabel ketika instalasi belum memiliki akun."""
    if _accounts(dest):
        return None
    try:
        meta = json.loads((dest / "meta.json").read_text(encoding="utf-8"))
        if meta.get("auto_import_done"):
            return None
    except Exception:
        pass
    cands = find_old_data_dirs(exclude=dest)
    result = None
    if cands:
        src = cands[0]
        n = import_old(src, dest, src.parent / "config.json", dest_config)
        result = (src, n)
    meta_f = dest / "meta.json"
    try:
        meta = json.loads(meta_f.read_text(encoding="utf-8")) if meta_f.exists() else {}
    except Exception:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    meta["auto_import_done"] = True
    dest.mkdir(parents=True, exist_ok=True)
    meta_f.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return result
