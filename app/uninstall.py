"""Pembersihan data saat pengguna memilihnya di uninstaller Windows."""
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path


LEDGER = "exported-videos.json"
_VIDEO_NAME = re.compile(
    r"(?:KolakDurian|Kontools)_(?:\d{8}_\d{6}_[\w .,()-]{1,40}(?:_[0-9a-f]{32})?"
    r"|Gabungan_[\w .,()-]{1,40}_\d{8}_\d{6}(?:_[0-9a-f]{10})?)\.mp4",
    re.IGNORECASE,
)


def _cloud_tag(tag):
    return (tag or 0) & 0xFFFF0FFF == 0x9000001A   # IO_REPARSE_TAG_CLOUD, CLOUD_1 … CLOUD_F


def _cloud_placeholder(info):
    """File/folder OneDrive "sesuai permintaan" juga bertanda reparse point (IO_REPARSE_TAG_CLOUD*), padahal bukan
    tautan. Tanpa pengecualian ini video ekspor di folder OneDrive tidak pernah bisa dihapus saat uninstall."""
    return _cloud_tag(getattr(info, "st_reparse_tag", 0))


def _reparse(info):
    if stat.S_ISLNK(info.st_mode):
        return True
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT) and not _cloud_placeholder(info)


def _normal_path(path):
    if not path.is_absolute() or ".." in path.parts or any(":" in p for p in path.parts[1:]):
        return False
    if os.name == "nt" and not re.fullmatch(r"[a-zA-Z]:", path.drive):
        return False
    for parent in reversed(path.parents):
        info = parent.lstat()
        if _reparse(info) or not stat.S_ISDIR(info.st_mode):
            return False
    return True


def _regular(path):
    if not _normal_path(path):
        return None
    info = path.lstat()
    return info if stat.S_ISREG(info.st_mode) and not _reparse(info) and info.st_ino else None


def _identity(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def _hash(file):
    sha = hashlib.sha256()
    while chunk := file.read(1024 * 1024):
        sha.update(chunk)
    return sha.hexdigest()


def export_fingerprint(path):
    """Ambil identitas salinan sementara sebelum publikasi nama akhirnya."""
    info = _regular(path)
    if info is None:
        return None
    identity = _identity(info)
    with path.open("rb") as file:
        if _identity(os.fstat(file.fileno())) != identity:
            return None
        digest = _hash(file)
        if _identity(os.fstat(file.fileno())) == identity:
            return {"identity": identity, "sha256": digest}
    return None


def _read_json(path, default):
    try:
        info = _regular(path)
    except FileNotFoundError:
        return default
    if info is None:
        raise ValueError("Riwayat unduhan tidak dapat dibaca dengan aman.")
    return json.loads(path.read_text(encoding="utf-8"))


def record_export(data, path, fingerprint):
    """Catat hanya file yang baru dibuat oleh operasi Unduh."""
    if not fingerprint:
        return
    info = _regular(path)
    if info is None or _identity(info) != fingerprint["identity"] or path.is_relative_to(data.parent):
        return
    ledger = data / LEDGER
    entries = _read_json(ledger, {})
    if not isinstance(entries, dict):
        raise ValueError("Format riwayat unduhan tidak dikenal.")
    entries[str(path)] = fingerprint
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=data, delete=False) as file:
            temporary = Path(file.name)
            json.dump(entries, file, ensure_ascii=False)
        temporary.replace(ledger)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _legacy_exports(data):
    """Turunkan bukti dari kartu lama yang masih punya sumber video lokal."""
    for filename, source_key in (("jobs.json", "video_file"), ("merges.json", "file")):
        entries = _read_json(data / filename, [])
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name, saved = entry.get(source_key), entry.get("downloaded_path")
            if not isinstance(name, str) or not isinstance(saved, str) or not _VIDEO_NAME.fullmatch(name):
                continue
            if entry.get("downloaded_source") not in (None, name):
                continue
            path = Path(saved)
            if path.name != name and not re.fullmatch(
                re.escape(Path(name).stem) + r" \(([2-9]|[1-9]\d+)\)\.mp4", path.name
            ):
                continue
            yield path, data / "videos" / name


def _delete_matching_export(path, fingerprint, identity):
    """Verifikasi dan hapus lewat handle yang sama agar file pengganti tetap aman."""
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.GetFinalPathNameByHandleW.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    kernel.SetFileInformationByHandle.argtypes = (
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
    )
    kernel.SetFileInformationByHandle.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.GetFileInformationByHandleEx.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    kernel.GetFileInformationByHandleEx.restype = wintypes.BOOL

    class AttributeTagInfo(ctypes.Structure):   # FILE_ATTRIBUTE_TAG_INFO
        _fields_ = (("FileAttributes", wintypes.DWORD), ("ReparseTag", wintypes.DWORD))
    # GENERIC_READ | DELETE, FILE_SHARE_READ, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT
    handle = kernel.CreateFileW(str(path), 0x80010000, 1, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    fd = None
    try:
        count = kernel.GetFinalPathNameByHandleW(handle, None, 0, 0)
        if not count:
            raise ctypes.WinError(ctypes.get_last_error())
        final_path = ctypes.create_unicode_buffer(count)
        length = kernel.GetFinalPathNameByHandleW(handle, final_path, count, 0)
        if not length or length >= count or Path(final_path.value.removeprefix("\\\\?\\")) != path:
            return
        # os.fstat() di Windows tidak mengisi st_reparse_tag (selalu 0) → baca atribut + tag dari handle ini sendiri
        tag_info = AttributeTagInfo()
        if not kernel.GetFileInformationByHandleEx(handle, 9, ctypes.byref(tag_info), ctypes.sizeof(tag_info)):
            return   # FileAttributeTagInfo = 9; tidak terbaca → jangan hapus
        handle_reparse = bool(tag_info.FileAttributes & stat.FILE_ATTRIBUTE_REPARSE_POINT) and not _cloud_tag(
            tag_info.ReparseTag)
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    finally:
        if fd is None:
            kernel.CloseHandle(handle)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(fd)
        if (handle_reparse or stat.S_ISLNK(info.st_mode) or _identity(info) != identity
                or _hash(file) != fingerprint["sha256"]):
            return
        # FileDispositionInfo menandai file untuk dihapus saat handle ditutup.
        disposition = wintypes.BOOL(True)
        if not kernel.SetFileInformationByHandle(handle, 4, ctypes.byref(disposition), ctypes.sizeof(disposition)):
            raise ctypes.WinError(ctypes.get_last_error())


def _remove_export(path, root, fingerprint, source=None):
    if path.is_relative_to(root):
        return
    info = _regular(path)
    if info is None:
        return
    identity = _identity(info)
    if source is not None:
        fingerprint = export_fingerprint(source)
        if not fingerprint or identity[2:] != fingerprint["identity"][2:]:
            return
    elif not isinstance(fingerprint, dict) or fingerprint.get("identity") != identity:
        return
    if not isinstance(fingerprint.get("sha256"), str):
        return
    _delete_matching_export(path, fingerprint, identity)


def _purge_exports(root):
    data = root / "data"
    if not data.exists():
        return True
    try:
        ledger = _read_json(data / LEDGER, {})
        if not isinstance(ledger, dict):
            return False
    except (OSError, ValueError):
        return False
    tracked = {Path(path): fingerprint for path, fingerprint in ledger.items()}
    success = True
    try:
        candidates = [(path, fingerprint, None) for path, fingerprint in tracked.items()]
        candidates.extend((path, None, source) for path, source in _legacy_exports(data) if path not in tracked)
    except (OSError, ValueError):
        success = False
    for path, fingerprint, source in candidates:
        try:
            _remove_export(path, root, fingerprint, source)
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            success = False
    return success


def _purge_tree(path, *, root=False):
    """Hapus data aplikasi tanpa mengikuti tautan ataupun menyentuh file terkunci."""
    try:
        info = path.lstat()
        if _reparse(info):
            tag = getattr(info, "st_reparse_tag", None)
            if root or tag not in (stat.IO_REPARSE_TAG_MOUNT_POINT, stat.IO_REPARSE_TAG_SYMLINK):
                return False
            if info.st_file_attributes & stat.FILE_ATTRIBUTE_DIRECTORY:
                path.rmdir()
            else:
                path.unlink()
            return True
        if stat.S_ISDIR(info.st_mode):
            success = True
            for child in path.iterdir():
                if not _purge_tree(child):
                    success = False
            if not success:
                return False
            path.rmdir()
        elif stat.S_ISREG(info.st_mode):
            try:
                path.unlink()
            except PermissionError:
                current = path.lstat()
                if (_reparse(current) or current.st_nlink != 1 or _identity(current) != _identity(info)
                        or not getattr(current, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_READONLY):
                    return False
                path.chmod(stat.S_IWRITE)
                path.unlink()
        else:
            return False
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def run_uninstall(*, local_data, exported_videos):
    if os.name != "nt" or not os.environ.get("LOCALAPPDATA"):
        return 1
    code = 0
    # folder data sekarang (KolakDurian) dan nama lama (Kontools) kalau masih tersisa
    for name in ("KolakDurian", "Kontools"):
        if _uninstall_root(Path(os.environ["LOCALAPPDATA"]) / name, local_data, exported_videos):
            code = 1
    return code


def _uninstall_root(root, local_data, exported_videos):
    """1 kalau gagal, 0 kalau beres (atau folder memang tidak ada)."""
    try:
        if not _normal_path(root):
            return 1
        info = root.lstat()
    except FileNotFoundError:
        return 0
    except OSError:
        return 1
    if _reparse(info) or not stat.S_ISDIR(info.st_mode):
        return 1
    exports_removed = not exported_videos or _purge_exports(root)
    data_removed = not local_data or _purge_tree(root, root=True)
    return 0 if exports_removed and data_removed else 1
