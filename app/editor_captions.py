"""Buat teks dari suara scene dengan Whisper lokal di Windows."""

import hashlib
import hmac
import json
import math
import os
import platform
import shutil
import subprocess
import tempfile
import threading
import urllib.request
import zipfile
from http.client import HTTPException
from pathlib import Path
from uuid import uuid4

from .merge import _NO_WINDOW


class CaptionError(ValueError):
    pass


_RUNTIME_DIR = "whisper-b5130-x64"
_WHISPER_RELEASE = (
    "https://github.com/ggml-org/whisper.cpp/releases/download/b5130/whisper-bin-x64.zip",
    8573270, "f9ec6c52a2e949b62ab51fa21d0d497958f9e41c3010c157c4e42932d5316f3c",
)
_SPEECH_MODEL = "ggml-small-q5_1.bin"
_VAD_MODEL = "ggml-silero-v6.2.0.bin"
_MODELS = {
    _SPEECH_MODEL: (
        "https://huggingface.co/ggerganov/whisper.cpp/resolve/"
        "5359861c739e955e79d9a303bcbc70fb988958b1/ggml-small-q5_1.bin",
        190085487, "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb",
    ),
    _VAD_MODEL: (
        "https://huggingface.co/ggml-org/whisper-vad/resolve/"
        "9ffd54a1e1ee413ddf265af9913beaf518d1639b/ggml-silero-v6.2.0.bin",
        885098, "2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987",
    ),
}
# Hanya CLI dan pustaka CPU yang dipakai, diambil dari ZIP resmi yang diverifikasi.
_RUNTIME_FILES = {
    "whisper-cli.exe": (479232, "19b976e037c02c0de712fa26096842d4ebafca03c976b12e8e6123215e7aab58"),
    "whisper.dll": (1368576, "b7bb4ba92bd36b8afe0c00059ca6a0f69c6767193bfb5f0761e9ed27b1087803"),
    "ggml.dll": (62464, "c6e88687d6aa0238f2e834a87958f38d2dc96075a6a7bf6fb8b9cd728a0faed2"),
    "ggml-base.dll": (689664, "a5241b52206f61c9dfd6f0f53a8ef19076f9528ead2db1e039a66d7e03817bfc"),
    "ggml-cpu-alderlake.dll": (864256, "5a5b11dcd38e321b13f85c95414940db9eab1132be3da6342f03dfb1d8e51bd5"),
    "ggml-cpu-cannonlake.dll": (908288, "2c858781450b52eda95c381232cc65c9e19cbf621cc7b254d8c44fdbab77791e"),
    "ggml-cpu-cascadelake.dll": (904704, "ddf49bb749b34800afcb3d6224544966a05c5d00f1d0b6565bee9f3b010dd53c"),
    "ggml-cpu-haswell.dll": (866304, "6b772e094b8976e22b4c043be86a1a8deda4b50511dc803a693b652c51b24944"),
    "ggml-cpu-icelake.dll": (904704, "bbd87ea5920edc401054848071ad2ef8c96bbf8007c4e4cd0ea82ba9b9e3bd10"),
    "ggml-cpu-sandybridge.dll": (860672, "de2ad5f84c7dfa557d515b3678d6452ce0216590268b2ca79cc537fe87cf239d"),
    "ggml-cpu-skylakex.dll": (908288, "9fa3f9d984ca42d568181dd345072299db2978b328800343218c2c7f000b7152"),
    "ggml-cpu-sse42.dll": (846848, "740fc769ef433985dfdb24a609a42d5acf188abda52287a4d89b89b567507c19"),
    "ggml-cpu-x64.dll": (850432, "43ccf32b9b70aa4c47d0a12ac2ed3c241e0045571acdad565ecd9d1f99ffc08b"),
}
_SETUP_FRACTION = 0.45
_CHUNK = 1024 * 1024
_INSTALL_LOCK = threading.Lock()


def _supported_windows():
    return os.name == "nt" and platform.machine().lower() in {"amd64", "x86_64", "arm64"}


def _valid_file(path, size, digest=None):
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size != size:
            return False
        if digest is None:
            return True
        checksum = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(_CHUNK), b""):
                checksum.update(block)
        return hmac.compare_digest(checksum.hexdigest(), digest)
    except OSError:
        return False


def _runtime_ready(cache, verify=False):
    return all(_valid_file(cache / _RUNTIME_DIR / name, size, digest if verify else None)
               for name, (size, digest) in _RUNTIME_FILES.items())


def caption_setup_status(cache_dir):
    """Laporkan persiapan awal tanpa membuka koneksi internet."""
    cache = Path(cache_dir)
    remaining = sum(size for name, (_, size, _) in _MODELS.items()
                    if not _valid_file(cache / name, size))
    if not _runtime_ready(cache):
        remaining += _WHISPER_RELEASE[1]
    available = _supported_windows()
    return {"available": available, "ready": available and not remaining,
            "download_bytes": remaining if available else 0}


def _download(asset, target, report_bytes):
    url, expected_size, expected_hash = asset
    request = urllib.request.Request(url, headers={"User-Agent": "KolakDurian-AutoCaption/1"})
    checksum = hashlib.sha256()
    size = 0
    try:
        with urllib.request.urlopen(request, timeout=30) as response, target.open("xb") as output:
            for block in iter(lambda: response.read(_CHUNK), b""):
                size += len(block)
                if size > expected_size:
                    break
                checksum.update(block)
                output.write(block)
                report_bytes(size)
    except (OSError, HTTPException) as exc:
        raise CaptionError("Unduhan Auto Caption gagal. Periksa internet dan ruang penyimpanan, lalu coba lagi.") from exc
    if size != expected_size or not hmac.compare_digest(checksum.hexdigest(), expected_hash):
        raise CaptionError("Unduhan Auto Caption tidak lolos pemeriksaan integritas. Coba lagi.")


def _install_runtime(archive, staging, target):
    with zipfile.ZipFile(archive) as bundle:
        for name, (size, digest) in _RUNTIME_FILES.items():
            entry = bundle.getinfo(f"Release/{name}")
            if entry.file_size != size:
                raise CaptionError("Isi paket Auto Caption tidak valid.")
            with bundle.open(entry) as stream, (staging / name).open("xb") as output:
                shutil.copyfileobj(stream, output)
            if not _valid_file(staging / name, size, digest):
                raise CaptionError("Pemeriksaan berkas Auto Caption gagal.")
    target.mkdir(exist_ok=True)
    for name in _RUNTIME_FILES:
        (staging / name).replace(target / name)


def _ensure_runtime(cache, report):
    if not _supported_windows():
        raise CaptionError("Auto Caption memerlukan Windows dengan dukungan aplikasi x64.")
    target = cache / _RUNTIME_DIR
    if target.resolve() != target:
        raise CaptionError("Lokasi penyimpanan mesin Auto Caption tidak valid.")
    with _INSTALL_LOCK:
        needs_runtime = not _runtime_ready(cache, verify=True)
        models = [(name, asset) for name, asset in _MODELS.items()
                  if not _valid_file(cache / name, asset[1], asset[2])]
        total = sum(asset[1] for _, asset in models) + (_WHISPER_RELEASE[1] if needs_runtime else 0)
        done = 0

        def report_bytes(count):
            report(_SETUP_FRACTION * (done + count) / total)

        if total:
            try:
                cache.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(prefix="persiapan-", dir=cache) as work:
                    staging = Path(work)
                    if needs_runtime:
                        archive = staging / "whisper.zip"
                        _download(_WHISPER_RELEASE, archive, report_bytes)
                        _install_runtime(archive, staging, target)
                        done += _WHISPER_RELEASE[1]
                    for name, asset in models:
                        _download(asset, staging / name, report_bytes)
                        (staging / name).replace(cache / name)
                        done += asset[1]
            except (OSError, KeyError, zipfile.BadZipFile) as exc:
                raise CaptionError("Paket Auto Caption gagal disiapkan. Periksa akses dan ruang penyimpanan.") from exc
    return target / "whisper-cli.exe", _SETUP_FRACTION if total else 0.0


def _scene_captions(result, order, duration):
    try:
        segments = json.loads(result.read_text(encoding="utf-8"))["transcription"]
        if not isinstance(segments, list):
            raise TypeError
        captions = []
        for segment in segments:
            offsets = segment["offsets"]
            start_ms, end_ms = offsets["from"], offsets["to"]
            if type(start_ms) is not int or type(end_ms) is not int:
                raise TypeError
            start = min(duration, max(0.0, start_ms / 1000))
            end = min(duration, end_ms / 1000)
            label = " ".join(segment["text"].split())
            if end > start and label:
                captions.append({"id": uuid4().hex, "scene_order": order,
                                 "start": start, "end": end, "text": label})
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise CaptionError(f"Hasil Auto Caption scene {order} tidak terbaca.") from exc
    return captions


def _require_runtime_libraries():
    windows = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    system_libraries = windows / "System32"
    runtime_libraries = ("vcomp140.dll", "msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")
    if not all((system_libraries / name).is_file() for name in runtime_libraries):
        raise CaptionError("Auto Caption memerlukan Microsoft Visual C++ Redistributable x64. "
                           "Pasang dari situs Microsoft, lalu coba lagi.")


def _transcribe_scene(ffmpeg, exe, work, scene, language):
    order, source, duration = scene["order"], Path(scene["path"]).resolve(), float(scene["duration"])
    if not math.isfinite(duration) or duration <= 0:
        raise CaptionError(f"Durasi scene {order} tidak valid.")
    try:
        # Pertahankan jeda di awal jika trek suara dimulai setelah gambar.
        audio = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-protocol_whitelist", "file",
             "-i", str(source), "-map", "0:a:0", "-t", str(duration), "-af", "aresample=async=1:first_pts=0",
             "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(work / "scene.wav")],
            capture_output=True, timeout=max(120, duration + 30), creationflags=_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CaptionError(f"Suara scene {order} tidak dapat disiapkan.") from exc
    if audio.returncode:
        raise CaptionError(f"Suara scene {order} tidak dapat dibaca.")

    output = work / "caption.json"
    output.unlink(missing_ok=True)
    env = os.environ.copy()
    env.pop("GGML_BACKEND_PATH", None)
    try:
        # Argumen ASCII relatif menghindari masalah path akun Windows dengan nama Unicode.
        whisper = subprocess.run(
            [str(exe), "--model", f"../{_SPEECH_MODEL}", "--file", "scene.wav", "--language", language,
             "--vad", "--vad-model", f"../{_VAD_MODEL}", "--no-gpu", "--suppress-nst",
             "--max-len", "48", "--split-on-word", "--output-json", "--output-file", "caption"],
            cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            timeout=max(120, 60 + duration * 4), creationflags=_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as exc:
        raise CaptionError(f"Pembacaan suara scene {order} melebihi batas waktu. Coba lagi.") from exc
    except OSError as exc:
        raise CaptionError(f"Mesin Auto Caption tidak dapat dijalankan untuk scene {order}.") from exc
    if whisper.returncode:
        raise CaptionError(f"Auto Caption gagal membaca suara scene {order}.")
    return _scene_captions(output, order, duration)


def transcribe_scenes(ffmpeg, scenes, language, cache_dir, report=None):
    """Kembalikan caption per scene dalam detik asli, dengan kemajuan 0–1."""
    if language not in {"auto", "id", "en"}:
        raise CaptionError("Pilih bahasa Otomatis, Indonesia, atau Inggris.")
    if report is None:
        def report(fraction):
            pass

    audible = [scene for scene in scenes if scene["has_audio"]]
    if not audible:
        report(1.0)
        return []
    if not ffmpeg:
        raise CaptionError("FFmpeg diperlukan untuk membaca suara scene.")
    if _supported_windows():
        _require_runtime_libraries()
    report(0.0)
    cache = Path(cache_dir).resolve()
    exe, setup_progress = _ensure_runtime(cache, report)
    captions = []
    with tempfile.TemporaryDirectory(prefix="transkripsi-", dir=cache) as temporary:
        work = Path(temporary)
        for index, scene in enumerate(audible, start=1):
            captions.extend(_transcribe_scene(ffmpeg, exe, work, scene, language))
            report(setup_progress + (1 - setup_progress) * index / len(audible))
    return captions
