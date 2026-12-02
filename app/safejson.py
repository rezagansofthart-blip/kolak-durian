"""Simpan dan baca file data JSON dengan aman, tahan laptop mati mendadak atau mati listrik.

Masalah lama: file ditulis tanpa dipaksa masuk ke disk. Kalau laptop mati tepat saat menyimpan,
Windows bisa meninggalkan file kosong atau berisi byte nol. Saat aplikasi dibuka lagi file itu
gagal dibaca, dianggap kosong, lalu langsung ditimpa daftar kosong, sehingga semua project hilang.

Cara baru:
1. Tulis ke file sementara, paksa masuk ke disk (fsync), baru ganti file asli (atomik).
2. Simpan cadangan `<nama>.bak`: langsung saat jumlah isi berubah, selain itu tiap BACKUP_EVERY detik.
3. Saat membaca file yang rusak: pakai cadangan atau file sementara terbaru yang masih utuh,
   dan simpan file rusak sebagai `<nama>.rusak-<waktu>` (bukan dibuang) supaya bisa dicek.
"""
import json
import os
import threading
import time
import uuid
from pathlib import Path

BACKUP_EVERY = 30      # detik; cadangan tidak perlu ditulis di setiap simpan
KEEP_BROKEN = 3        # jumlah file rusak yang disimpan per nama file

_lock = threading.Lock()
_last_backup = {}
recovered = []         # pesan pemulihan untuk ditampilkan di log aplikasi


def _sync_write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


def _replace(src, dst):
    # Di Windows antivirus/pengindeks bisa mengunci file sesaat; coba beberapa kali.
    for attempt in range(6):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.1 * (attempt + 1))


def _temp_files(path):
    return list(path.parent.glob(f".{path.name}.*.tmp"))


def write_json(path, data, indent=2, allow_nan=True, backup=True, force_backup=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=indent, ensure_ascii=False, allow_nan=allow_nan)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        _sync_write(tmp, text)
        _replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    if not backup:
        return
    key = str(path)
    count = len(data) if isinstance(data, (list, dict)) else None
    with _lock:
        last_time, last_count = _last_backup.get(key, (0, None))
        # Cadangan langsung diperbarui kalau jumlah isi berubah (project/akun ditambah atau dihapus),
        # selain itu paling lama tiap BACKUP_EVERY detik (perubahan status).
        due = force_backup or count != last_count or time.time() - last_time >= BACKUP_EVERY
        if due:
            _last_backup[key] = (time.time(), count)
    if due:
        bak = path.with_name(path.name + ".bak")
        bak_tmp = path.with_name(f".{bak.name}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            _sync_write(bak_tmp, text)
            _replace(bak_tmp, bak)
        except OSError:
            pass  # cadangan gagal tidak boleh menggagalkan simpan utama
        finally:
            try:
                bak_tmp.unlink(missing_ok=True)
            except OSError:
                pass


STALE_TEMP = 60        # detik; file sementara yang lebih muda mungkin sedang ditulis thread lain


def _drop(files):
    """Hapus sisa file sementara dari simpan yang terputus. File yang baru dibuat TIDAK dihapus: bisa jadi thread
    lain sedang menulisnya (tulis → ganti file asli); kalau dihapus, simpan itu gagal (FileNotFoundError)."""
    now = time.time()
    for f in files:
        try:
            if now - f.stat().st_mtime < STALE_TEMP:
                continue
            f.unlink(missing_ok=True)
        except OSError:
            pass


def _parse(path, kind):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if kind is not None and not isinstance(value, kind):
        return None
    return value


def _keep_broken(path):
    """Simpan file rusak dengan nama lain (maks. KEEP_BROKEN), jangan dibuang."""
    try:
        _replace(path, path.with_name(f"{path.name}.rusak-{int(time.time())}"))
        old = sorted(path.parent.glob(f"{path.name}.rusak-*"), key=lambda p: p.stat().st_mtime)
        for extra in old[:-KEEP_BROKEN]:
            extra.unlink(missing_ok=True)
    except OSError:
        pass


def read_json(path, default, kind=None):
    """Baca file JSON. Kalau rusak, pulihkan dari cadangan/file sementara yang masih utuh."""
    path = Path(path)
    if kind is None and default is not None:
        kind = type(default)
    temps = _temp_files(path)
    if not path.exists():
        # File memang belum ada atau sengaja dihapus: jangan hidupkan lagi dari cadangan.
        _drop(temps)
        return default
    value = _parse(path, kind)
    if value is not None:
        _drop(temps)  # sisa file sementara dari simpan yang terputus
        return value
    bak = path.with_name(path.name + ".bak")
    candidates = []
    for c in temps + ([bak] if bak.exists() else []):
        parsed = _parse(c, kind)
        if parsed is not None:
            try:
                candidates.append((c.stat().st_mtime, c, parsed))
            except OSError:
                pass
    _keep_broken(path)
    _drop(temps)
    if candidates:
        candidates.sort(key=lambda row: row[0])
        when = time.strftime("%d-%m-%Y %H:%M", time.localtime(candidates[-1][0]))
        best = candidates[-1][2]
        try:
            # Langsung ditulis balik: file rusak sudah dipindah ke .rusak-*, jadi tanpa ini start berikutnya melihat
            # file "tidak ada" dan data (lisensi, device_id, gambar referensi) hilang kalau belum sempat disimpan.
            write_json(path, best, backup=False)
        except OSError:
            pass
        recovered.append(f"File {path.name} rusak (kemungkinan laptop mati mendadak); "
                         f"data dipulihkan dari cadangan {when}.")
        return best
    recovered.append(f"File {path.name} rusak dan tidak ada cadangan; file lama disimpan sebagai "
                     f"{path.name}.rusak-* di folder data.")
    return default
