"""Penyerahan pemasangan Windows ke proses yang tetap hidup saat aplikasi ditutup."""
import base64
import json
import os
import re
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path


MIN_INSTALLER_BYTES = 1_000_000


def read_update_error(path):
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
        if result.get("state") == "error" and isinstance(result.get("error"), str):
            return {"state": "error", "version": result.get("version"), "error": result["error"]}
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def download_installer(offer, folder, app_version, progress):
    version = str(offer.get("version") or "")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version):
        raise ValueError("Nomor versi installer tidak valid.")
    destination = folder / f"KolakDurian-Setup-{version}.exe"
    partial = destination.with_suffix(".part")
    request = urllib.request.Request(offer["url"], headers={"User-Agent": f"KolakDurian/{app_version}"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response, partial.open("wb") as file:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            progress(done, total)
            while chunk := response.read(262144):
                file.write(chunk)
                done += len(chunk)
                progress(done, total)
        if total and done != total:
            raise ValueError(f"Unduhan tidak lengkap ({done} dari {total} byte).")
        with partial.open("rb") as file:
            if done < MIN_INSTALLER_BYTES or file.read(2) != b"MZ":
                raise ValueError("Berkas yang diunduh bukan installer Windows.")
        partial.replace(destination)
        return destination
    finally:
        partial.unlink(missing_ok=True)


# Skrip tetap, path dikirim sebagai variabel lingkungan, bukan disisipkan sebagai perintah.
# WaitForExit hanya menunggu installer. Proses aplikasi baru dari [Run] boleh terus berjalan.
_MONITOR = r"""
$ErrorActionPreference = 'Stop'
$exitCode = 1
try {
    $setup = Start-Process -FilePath $env:KD_UP_INSTALLER -PassThru -ArgumentList @(
        '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CLOSEAPPLICATIONS')
    [IO.File]::WriteAllText($env:KD_UP_STARTED, '')
    $setup.WaitForExit()
    if ($setup.ExitCode -ne 0) { throw "Installer berhenti dengan kode $($setup.ExitCode)." }
    $exitCode = 0
} catch {
    $result = @{state='error'; version=$env:KD_UP_VERSION; error="Pemasangan update gagal. $($_.Exception.Message)"}
    $temporary = $env:KD_UP_RESULT + '.tmp'
    [IO.File]::WriteAllText($temporary, ($result | ConvertTo-Json -Compress))
    Move-Item -LiteralPath $temporary -Destination $env:KD_UP_RESULT -Force
    if (Test-Path -LiteralPath $env:KD_UP_HANDOFF) {
        $oldApp = Get-Process -Id ([int]$env:KD_UP_APP_PID) -ErrorAction SilentlyContinue
        if ($null -eq $oldApp -or $oldApp.WaitForExit(25000)) {
            if (Test-Path -LiteralPath $env:KD_UP_HANDOFF) {
                $options = @{FilePath=$env:KD_UP_APP_EXE; WorkingDirectory=$env:KD_UP_APP_CWD}
                if ($env:KD_UP_APP_ARGS) { $options.ArgumentList = $env:KD_UP_APP_ARGS }
                Start-Process @options
            }
        }
    }
} finally {
    Remove-Item -LiteralPath $env:KD_UP_INSTALLER -ErrorAction SilentlyContinue
}
exit $exitCode
"""


def launch_installer(installer, version, result_path, command, cwd):
    """Tunggu installer benar-benar mulai sebelum melepaskan proses aplikasi lama."""
    if os.name != "nt":
        raise RuntimeError("Pemasangan otomatis hanya tersedia di Windows.")
    folder = Path(installer).parent
    started = folder / "started"
    handoff = folder / "handoff"
    env = {**os.environ, "KD_UP_INSTALLER": str(installer), "KD_UP_STARTED": str(started),
           "KD_UP_HANDOFF": str(handoff), "KD_UP_VERSION": version, "KD_UP_RESULT": str(result_path),
           "KD_UP_APP_PID": str(os.getpid()), "KD_UP_APP_EXE": command[0],
           "KD_UP_APP_ARGS": subprocess.list2cmdline(command[1:]), "KD_UP_APP_CWD": str(cwd)}
    powershell = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = base64.b64encode(_MONITOR.encode("utf-16-le")).decode("ascii")
    monitor = subprocess.Popen([str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", script],
                               env=env, close_fds=True, creationflags=subprocess.CREATE_NO_WINDOW)
    # 45 dtk: antivirus bisa memindai installer >100 MB cukup lama sebelum Start-Process selesai
    deadline = time.monotonic() + 45
    try:
        while not started.exists():
            _check_start(monitor, result_path, deadline)
            time.sleep(0.1)
        # Beri kesempatan installer melaporkan kegagalan langsung tanpa menutup aplikasi.
        try:
            monitor.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            pass
        _check_start(monitor, result_path, float("inf"))
        handoff.touch()
        try:
            _check_start(monitor, result_path, float("inf"))
        except RuntimeError:
            handoff.unlink(missing_ok=True)
            raise
    except BaseException:
        # Gagal SEBELUM serah-terima: monitor (dan installer yang mungkin baru dimulai) dihentikan. Kalau tidak,
        # installer bisa menyusul berjalan dan menutup aplikasi setelah antrean aktif lagi.
        _kill_tree(monitor)
        raise


def _kill_tree(proc):
    if proc.poll() is not None:
        return
    try:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


def clean_old_setups(root, keep=None, older_than=3600):
    """Folder setup-* dari pembaruan sebelumnya (berisi penanda started/handoff) tidak dihapus monitor."""
    now = time.time()
    for folder in Path(root).glob("setup-*"):
        try:
            if folder != keep and folder.is_dir() and now - folder.stat().st_mtime > older_than:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass


def _check_start(monitor, result_path, deadline):
    error = read_update_error(result_path).get("error")
    if error:
        raise RuntimeError(error)
    code = monitor.poll()
    if code is not None and code != 0:
        raise RuntimeError(f"Installer gagal dimulai (kode {code}).")
    if time.monotonic() >= deadline:
        raise RuntimeError("Installer tidak memberi respons saat dimulai.")
