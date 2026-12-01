"""Buat teks dari suara scene dengan Whisper lokal di Windows."""

import hashlib
import hmac
import json
import math
import os
import platform
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
import zipfile
import difflib
from collections import OrderedDict
from http.client import HTTPException
from pathlib import Path
from uuid import uuid4

from .editor_render import _input
from .merge import _NO_WINDOW


class CaptionError(ValueError):
    pass


_RUNTIME_DIR = "whisper-b5130-x64"
_WHISPER_RELEASE = (
    "https://github.com/ggml-org/whisper.cpp/releases/download/b5130/whisper-bin-x64.zip",
    8573270, "f9ec6c52a2e949b62ab51fa21d0d497958f9e41c3010c157c4e42932d5316f3c",
)
_SPEECH_MODEL = "ggml-small-q5_1.bin"
_DTW_PRESET = "small"   # kepala atensi untuk perataan waktu kata, harus sesuai model di atas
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
_BACKGROUND_PROCESS = _NO_WINDOW | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
_BATCH_SCENES = 24
_BATCH_SECONDS = 300
_SHORT_SECONDS = 15
_AUDIO_FRACTION = 0.1
_CLIP_LOG = re.compile(rb"^main: processing '(scene-\d+\.wav)'")
_PROGRESS_LOG = re.compile(rb"^whisper_print_progress_callback: progress =\s*(\d+)%")
_CACHE_LOCK = threading.Lock()
_TRANSCRIPTS = OrderedDict()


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


# ---------------------------------------------------------------- waktu per kata (gaya CapCut)
# whisper-cli dijalankan dengan -ojf (data per token) dan --dtw (waktu token dari perataan atensi,
# jauh lebih tepat daripada waktu per kalimat). Waktu token di JSON masih memakai linimasa audio
# yang heningnya sudah dipotong VAD, jadi dipetakan balik dengan tabel segmen VAD dari log
# (rumus sama dengan whisper_map_token_time_segment_aware di whisper.cpp).
_VAD_LOG = re.compile(rb"vad_segment_info: orig_start: ([\d.]+), orig_end: ([\d.]+), "
                      rb"vad_start: ([\d.]+), vad_end: ([\d.]+)")
_SENTENCE_END = re.compile(r"[.!?…]+[\"')\]]*\Z")
_CLAUSE_END = re.compile(r"[,;:–—]+[\"')\]]*\Z")
_WORD_KEY = re.compile(r"[^\w]+", re.UNICODE)
_CAPTION_PAD = 0.1       # caption tetap tampil sedikit setelah kata terakhir selesai
_JOIN_GAP = 0.3          # jeda lebih pendek dari ini: caption berikutnya langsung menyambung
_PAUSE_BREAK = 0.5       # jeda bicara selama ini memulai caption baru
_MAX_CAPTION_SECONDS = 3.2
_MIN_CAPTION_SECONDS = 0.4


def _map_time(cs, segments, end=False):
    """Waktu (centidetik) di audio hasil potongan VAD → waktu asli.

    whisper.cpp menyisipkan jeda hening pendek di antara potongan suara. Waktu MULAI yang jatuh di jeda
    itu dipetakan ke awal suara berikutnya, waktu SELESAI ke akhir suara sebelumnya (end=True). Dulu
    keduanya bisa melompat ke suara berikutnya, sehingga caption tetap tampil saat orang sudah diam."""
    if not segments:
        return cs
    if cs <= segments[0][2]:
        return segments[0][0]
    if cs >= segments[-1][3]:
        return segments[-1][1]
    for index, (orig_start, orig_end, vad_start, vad_end) in enumerate(segments):
        if vad_start <= cs <= vad_end:
            span = vad_end - vad_start
            return orig_start if span <= 0 else orig_start + (cs - vad_start) * (orig_end - orig_start) / span
        if index + 1 < len(segments) and vad_end < cs < segments[index + 1][2]:
            return orig_end if end else segments[index + 1][0]
    return cs


def _speech_end(seconds, segments):
    """Akhir potongan suara (VAD, waktu asli) tempat kata ini diucapkan; None kalau tidak diketahui."""
    for orig_start, orig_end, _, _ in segments:
        if orig_start / 100 - 0.1 <= seconds <= orig_end / 100:
            return orig_end / 100
    return None


def _special(text):
    return not text.strip() or text.startswith("[_") or text.startswith("<|")


def _segment_words(segment, vad):
    """Kata-kata satu segmen Whisper beserta waktunya (detik, linimasa asli)."""
    seg_start = segment["offsets"]["from"] / 1000
    seg_end = segment["offsets"]["to"] / 1000
    words = []
    tokens = segment.get("tokens")
    if not tokens:   # hasil mode cadangan (tanpa data token): pakai teks segmen
        tokens = [{"text": " " + piece} for piece in str(segment.get("text", "")).split()]
    for token in tokens:
        text = token.get("text")
        if not isinstance(text, str) or _special(text):
            continue
        offsets = token.get("offsets") or {}
        t0, t1 = offsets.get("from"), offsets.get("to")
        dtw = token.get("t_dtw")
        start = dtw if isinstance(dtw, (int, float)) and dtw >= 0 else (t0 / 10 if isinstance(t0, int) and t0 >= 0 else None)
        stop = t1 / 10 if isinstance(t1, int) and t1 >= 0 else None
        start = None if start is None else _map_time(start, vad) / 100
        stop = None if stop is None else _map_time(stop, vad, end=True) / 100
        # Token Whisper tanpa spasi di depan = lanjutan kata sebelumnya ("jalan" "-" "jalan", "Rp" "50" "." "000",
        # "10" ":" "30", "(" "lihat" ")"). Kecuali kalimat baru yang menempel: "Halo." + "Dunia".
        prev = words[-1]["text"] if words else ""
        new_sentence = prev[-1:] in (".", "!", "?") and text[:1].isupper()
        if words and not text[:1].isspace() and not new_sentence:
            words[-1]["text"] += text.strip()
            if stop is not None:
                words[-1]["stop"] = stop
            continue
        words.append({"text": text.strip(), "start": start, "stop": stop})
    words = [word for word in words if word["text"]]
    if not words:
        return []
    # Kata tanpa waktu yang masuk akal: bagi rata durasi segmen menurut panjang hurufnya.
    usable = all(word["start"] is not None and seg_start - 0.5 <= word["start"] <= seg_end + 0.5 for word in words)
    if not usable:
        total = sum(len(word["text"]) for word in words) or 1
        cursor = seg_start
        for word in words:
            share = (seg_end - seg_start) * len(word["text"]) / total
            word["start"], word["stop"] = cursor, cursor + share
            cursor += share
    result = []
    for index, word in enumerate(words):
        begin = min(max(word["start"], seg_start), seg_end)
        if result:
            begin = max(begin, result[-1]["start"] + 0.02)
        following = words[index + 1]["start"] if index + 1 < len(words) else seg_end
        following = min(max(following, begin), seg_end)
        stop = word["stop"] if word["stop"] is not None else following
        # Kata selesai saat kata berikutnya mulai, kecuali ada jeda (stop lebih awal).
        stop = min(max(stop, begin + 0.06), following if index + 1 < len(words) else seg_end)
        # Tidak melewati akhir suara yang dideteksi VAD: caption hilang saat orang berhenti bicara.
        limit = _speech_end(begin, vad)
        if limit is not None:
            stop = min(stop, max(limit, begin + 0.06))
        result.append({"text": word["text"], "start": begin, "end": max(stop, begin + 0.06)})
    return result


def _read_words(result, order, vad=()):
    try:
        segments = json.loads(result.read_text(encoding="utf-8"))["transcription"]
        if not isinstance(segments, list):
            raise TypeError
        words = []
        for segment in segments:
            offsets = segment["offsets"]
            if type(offsets["from"]) is not int or type(offsets["to"]) is not int:
                raise TypeError
            if offsets["to"] <= offsets["from"] or not " ".join(str(segment.get("text", "")).split()):
                continue
            seg_words = _segment_words(segment, list(vad))
            if seg_words:
                seg_words[-1]["break"] = True   # batas kalimat dari Whisper
            words.extend(seg_words)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise CaptionError(f"Hasil Auto Caption scene {order} tidak terbaca.") from exc
    # Segmen Whisper bisa tumpang-tindih/padat: jaga waktu tetap maju lintas segmen, kalau tidak caption yang
    # mulai sebelum caption sebelumnya dibuang diam-diam oleh _group_words (end <= start).
    for index in range(1, len(words)):
        if words[index]["start"] < words[index - 1]["start"] + 0.02:
            words[index]["start"] = words[index - 1]["start"] + 0.02
        words[index]["end"] = max(words[index]["end"], words[index]["start"] + 0.06)
    return words


def _key(text):
    return _WORD_KEY.sub("", text.casefold())


def _apply_script(words, lines):
    """Samakan teks caption dengan naskah dialog dari ZIP (ejaan & tanda baca persis), waktunya
    tetap dari suara. Kalau suara jauh berbeda dari naskah, hasil Whisper dipakai apa adanya."""
    script = []
    for line in lines:
        tokens = str(line).split()
        for index, token in enumerate(tokens):
            script.append({"text": token, "break": index == len(tokens) - 1})
    if not words or not script:
        return words
    heard = [_key(word["text"]) for word in words]
    wanted = [_key(item["text"]) for item in script]
    matcher = difflib.SequenceMatcher(None, heard, wanted, autojunk=False)
    if matcher.ratio() < 0.5:
        return words
    output = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                source = words[i1 + offset]
                output.append({**source, "text": script[j1 + offset]["text"],
                               "break": script[j1 + offset]["break"] or source.get("break", False)})
        elif tag in ("replace", "insert"):
            if tag == "replace":
                begin, finish = words[i1]["start"], words[i2 - 1]["end"]
            elif not output and i1 < len(words) and words[i1]["start"] >= 0.15:
                # kata pembuka naskah yang tidak terdengar: tampil SEBELUM kata pertama yang terdengar,
                # bukan bersamaan dengannya
                finish = words[i1]["start"]
                begin = max(0.0, finish - max(0.15, 0.25 * (j2 - j1)))
            else:
                begin = output[-1]["end"] if output else (words[i1]["start"] if i1 < len(words) else 0.0)
                finish = words[i1]["start"] if i1 < len(words) else begin + 0.3 * (j2 - j1)
                if finish - begin < 0.15 * (j2 - j1):
                    finish = begin + 0.15 * (j2 - j1)
            chunk = script[j1:j2]
            total = sum(len(item["text"]) for item in chunk) or 1
            cursor = begin
            for item in chunk:
                share = (finish - begin) * len(item["text"]) / total
                output.append({"text": item["text"], "start": cursor, "end": cursor + share, "break": item["break"]})
                cursor += share
        # "delete": kata yang terdengar tapi tidak ada di naskah dibuang
    for index in range(1, len(output)):   # jaga urutan waktu tetap maju
        if output[index]["start"] < output[index - 1]["start"] + 0.02:
            output[index]["start"] = output[index - 1]["start"] + 0.02
        output[index]["end"] = max(output[index]["end"], output[index]["start"] + 0.06)
    return output


def _phrases(words):
    """Pecah kata menjadi frasa: akhir kalimat, batas baris naskah/segmen, atau jeda bicara."""
    phrases, current = [], []
    for word in words:
        if current:
            previous = current[-1]
            if (_SENTENCE_END.search(previous["text"]) or previous.get("break")
                    or word["start"] - previous["end"] >= _PAUSE_BREAK):
                phrases.append(current)
                current = []
        current.append(word)
    if current:
        phrases.append(current)
    return phrases


def _text(chunk):
    return " ".join(word["text"] for word in chunk)


def _split_phrase(phrase, max_chars):
    """Bagi frasa panjang menjadi potongan yang seimbang (tanpa sisa satu kata sendirian),
    memilih titik potong di koma bila ada."""
    length = len(_text(phrase))
    seconds = phrase[-1]["end"] - phrase[0]["start"]
    pieces = max(math.ceil(length / max_chars), math.ceil(seconds / _MAX_CAPTION_SECONDS), 1)
    pieces = min(pieces, len(phrase))
    if pieces == 1:
        return [phrase]
    target = length / pieces
    chunks, current = [], []
    for index, word in enumerate(phrase):
        if current:
            size = len(_text(current))
            remaining = len(phrase) - index
            wanted = pieces - len(chunks) - 1          # potongan yang masih harus dibuat
            over = size + 1 + len(word["text"]) > max_chars
            full = size >= target * 0.92
            comma = bool(_CLAUSE_END.search(current[-1]["text"])) and size >= target * 0.55
            if wanted and remaining >= wanted and (over or full or comma):
                chunks.append(current)
                current = []
        current.append(word)
    chunks.append(current)
    # Sisa satu kata pendek di akhir: gabungkan ke potongan sebelumnya kalau masih muat.
    if len(chunks) > 1 and len(chunks[-1]) == 1 and len(_text(chunks[-2] + chunks[-1])) <= max_chars + 4:
        chunks[-2:] = [chunks[-2] + chunks[-1]]
    return chunks


def _group_words(words, max_chars):
    """Kata → caption pendek seperti CapCut: beberapa kata per tampilan, muncul tepat saat kata
    pertama diucapkan dan berganti tepat di kata berikutnya."""
    groups = [chunk for phrase in _phrases(words) for chunk in _split_phrase(phrase, max_chars)]
    captions = []
    for index, group in enumerate(groups):
        start = group[0]["start"]
        end = group[-1]["end"] + _CAPTION_PAD
        if index + 1 < len(groups):
            following = groups[index + 1][0]["start"]
            if following - end < _JOIN_GAP:
                end = following        # menyambung tanpa kedip
            end = min(end, following)
        if end - start < _MIN_CAPTION_SECONDS:
            limit = groups[index + 1][0]["start"] if index + 1 < len(groups) else start + _MIN_CAPTION_SECONDS
            end = max(end, min(start + _MIN_CAPTION_SECONDS, limit))
        if end > start:
            captions.append((start, end, _text(group)))
    return captions


def _caption_width(width, height):
    """Batas huruf per caption: video tegak (9:16) lebih sempit daripada video mendatar."""
    try:
        portrait = float(height) > float(width)
    except (TypeError, ValueError):
        portrait = False
    return 24 if portrait else 38


def _scene_captions(segments, order, duration):
    captions = []
    for start, end, label in segments:
        start = min(duration, max(0.0, start))
        end = min(duration, end)
        if end > start:
            captions.append({"id": uuid4().hex, "scene_order": order,
                             "start": round(start, 3), "end": round(end, 3), "text": label})
    return captions


def _require_runtime_libraries():
    windows = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    system_libraries = windows / "System32"
    runtime_libraries = ("vcomp140.dll", "msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")
    if not all((system_libraries / name).is_file() for name in runtime_libraries):
        raise CaptionError("Auto Caption memerlukan Microsoft Visual C++ Redistributable x64. "
                           "Pasang dari situs Microsoft, lalu coba lagi.")


def _prepare_audio(ffmpeg, order, source, duration, output):
    try:
        # Pertahankan jeda di awal jika trek suara dimulai setelah gambar.
        audio = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *_input(source),
             "-map", "0:a:0", "-map_metadata", "-1", "-t", str(duration),
             "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", "16000",
             "-c:a", "pcm_s16le", str(output)],
            capture_output=True, timeout=max(120, duration + 30), creationflags=_BACKGROUND_PROCESS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CaptionError(f"Suara scene {order} tidak dapat disiapkan.") from exc
    if audio.returncode:
        raise CaptionError(f"Suara scene {order} tidak dapat dibaca.")


def _batches(scenes):
    batch = []
    seconds = 0.0
    for scene in scenes:
        duration = scene[2]
        if batch and (len(batch) >= _BATCH_SCENES or seconds + duration > _BATCH_SECONDS
                      or (duration <= _SHORT_SECONDS) != (batch[0][2] <= _SHORT_SECONDS)):
            yield batch
            batch = []
            seconds = 0.0
        batch.append(scene)
        seconds += duration
    if batch:
        yield batch


def _audio_context(duration):
    # Jendela konteks penuh 30 detik. Sisakan setidaknya 3 detik untuk klip pendek.
    if duration <= 12:
        return 750
    if duration <= _SHORT_SECONDS:
        return 900
    return 0


def _audio_key(path, language, context):
    checksum = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(_CHUNK), b""):
            checksum.update(block)
    return language, context, checksum.digest()


def _cached_segments(key):
    with _CACHE_LOCK:
        if key in _TRANSCRIPTS:
            _TRANSCRIPTS.move_to_end(key)
        return _TRANSCRIPTS.get(key)


def _remember_segments(key, segments):
    if len(segments) > 2000 or sum(len(word["text"]) for word in segments) > 16000:
        return
    with _CACHE_LOCK:
        _TRANSCRIPTS[key] = segments
        _TRANSCRIPTS.move_to_end(key)
        if len(_TRANSCRIPTS) > 160:
            _TRANSCRIPTS.popitem(last=False)


def _threads():
    """Pakai lebih banyak inti CPU (dulu bawaan whisper-cli hanya 2), sisakan satu untuk aplikasi."""
    return max(2, min(8, (os.cpu_count() or 4) - 1))


def _run_whisper(exe, work, inputs, language, context, timeout, update, legacy=False):
    """Jalankan whisper-cli. Mengembalikan tabel segmen VAD per berkas (indeks → [(orig0, orig1, vad0, vad1)]
    dalam centidetik) untuk memetakan waktu kata kembali ke waktu asli."""
    # Argumen ASCII relatif menghindari masalah path akun Windows dengan nama Unicode.
    # -ojf + --dtw: waktu per token (per kata). DTW tidak jalan bersama flash attention (-nfa).
    args = [str(exe), "--model", f"../{_SPEECH_MODEL}", "--language", language,
            "--vad", "--vad-model", f"../{_VAD_MODEL}", "--no-gpu", "--suppress-nst",
            "--threads", str(_threads()), "--print-progress"]
    if legacy:   # cara lama (waktu per kalimat), dipakai kalau cara baru gagal
        args += ["--max-len", "48", "--split-on-word", "--output-json"]
    else:
        args += ["--dtw", _DTW_PRESET, "--no-flash-attn", "--output-json-full"]
    if context:
        args += ["--audio-ctx", str(context)]
    for path in inputs:
        args += ["--file", path.name]
    lookup = {path.name.encode("ascii"): index for index, path in enumerate(inputs)}
    trace_path = work / "whisper.log"
    env = os.environ.copy()
    env.pop("GGML_BACKEND_PATH", None)
    index = 0
    vad_tables = {}
    try:
        with trace_path.open("wb") as stderr, trace_path.open("rb") as trace, subprocess.Popen(
            args, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=stderr, creationflags=_BACKGROUND_PROCESS,
        ) as process:
            deadline = time.monotonic() + timeout
            unfinished = b""
            try:
                while True:
                    remaining = deadline - time.monotonic()
                    try:
                        process.wait(timeout=min(0.25, max(0, remaining)))
                    except subprocess.TimeoutExpired:
                        if remaining <= 0:
                            raise
                    *lines, unfinished = (unfinished + trace.read()).split(b"\n")
                    for line in lines:
                        clip = _CLIP_LOG.match(line)
                        if clip and clip[1] in lookup:
                            index = lookup[clip[1]]
                            update(index, 0)
                        progress = _PROGRESS_LOG.match(line)
                        if progress:
                            update(index, min(1, int(progress[1]) / 100))
                        vad = _VAD_LOG.search(line)
                        if vad:
                            vad_tables.setdefault(index, []).append(
                                tuple(round(float(value) * 100) for value in vad.groups()))
                    if process.returncode is not None:
                        break
            finally:
                if process.poll() is None:
                    process.kill()
            if process.returncode:
                raise CaptionError("Auto Caption gagal membaca salah satu scene.")
    except subprocess.TimeoutExpired as exc:
        raise CaptionError("Pembacaan suara melebihi batas waktu. Coba lagi.") from exc
    except OSError as exc:
        raise CaptionError("Mesin Auto Caption tidak dapat dijalankan.") from exc
    return vad_tables


def _transcribe_batch(ffmpeg, exe, work, batch, language, offset, total, report, status):
    context = _audio_context(max(item[2] for item in batch))
    prepared = []
    segments = {}
    pending = {}
    extras = {item[0]: item[3] for item in batch}
    for index, (order, source, duration, _) in enumerate(batch):
        number = offset + index + 1
        status(f"Menyiapkan audio scene {number} dari {total}")
        wave = work / f"scene-{number}.wav"
        _prepare_audio(ffmpeg, order, source, duration, wave)
        key = _audio_key(wave, language, context)
        prepared.append((key, order, duration))
        if key not in segments and key not in pending:
            cached = _cached_segments(key)
            if cached is None:
                pending[key] = wave, order, duration, number
            else:
                segments[key] = cached
        report((offset + (index + 1) * _AUDIO_FRACTION) / total)

    inputs = list(pending.values())
    if inputs:
        def update(index, fraction):
            status(f"Membuat caption scene {inputs[index][3]} dari {total}")
            part = _AUDIO_FRACTION + (1 - _AUDIO_FRACTION) * (index + fraction) / len(inputs)
            report((offset + len(batch) * part) / total)

        update(0, 0)
        timeout = max(120, 30 * len(inputs) + 6 * sum(item[2] for item in inputs))
        waves = [item[0] for item in inputs]
        try:
            vad_tables = _run_whisper(exe, work, waves, language, context, timeout, update)
        except CaptionError:
            status("Mengulang Auto Caption dengan mode cadangan")
            for wave in waves:
                wave.with_suffix(".wav.json").unlink(missing_ok=True)
            _run_whisper(exe, work, waves, language, context, timeout, update, legacy=True)
            vad_tables = {}   # mode lama: waktu segmen sudah waktu asli, tanpa waktu token
        for position, (key, (wave, order, _, _)) in enumerate(pending.items()):
            result = _read_words(wave.with_suffix(".wav.json"), order, vad_tables.get(position, ()))
            segments[key] = result
            _remember_segments(key, result)
    else:
        status("Memakai caption dari audio yang sama")
    report((offset + len(batch)) / total)
    captions = []
    for key, order, duration in prepared:
        script, width = extras[order]
        words = _apply_script(segments[key], script) if script else segments[key]
        captions.extend(_scene_captions(_group_words(words, width), order, duration))
    return captions


def transcribe_scenes(ffmpeg, scenes, language, cache_dir, report=None, status=None):
    """Kembalikan caption per scene dalam detik asli, dengan kemajuan 0–1."""
    if language not in {"auto", "id", "en"}:
        raise CaptionError("Pilih bahasa Otomatis, Indonesia, atau Inggris.")
    if report is None:
        def report(fraction):
            pass
    if status is None:
        def status(message):
            pass

    audible = []
    for scene in scenes:
        if not scene["has_audio"]:
            continue
        duration = float(scene["duration"])
        if not math.isfinite(duration) or duration <= 0:
            raise CaptionError(f"Durasi scene {scene['order']} tidak valid.")
        script = [line for line in scene.get("script") or [] if isinstance(line, str) and line.strip()]
        width = _caption_width(scene.get("width"), scene.get("height"))
        audible.append((scene["order"], scene["path"], duration, (script, width)))
    if not audible:
        report(1.0)
        return []
    if not ffmpeg:
        raise CaptionError("FFmpeg diperlukan untuk membaca suara scene.")
    if _supported_windows():
        _require_runtime_libraries()
    report(0.0)
    status("Menyiapkan mesin Auto Caption")
    cache = Path(cache_dir).resolve()
    exe, setup_progress = _ensure_runtime(cache, report)
    report(setup_progress)
    captions = []
    offset = 0

    def progress(fraction):
        report(setup_progress + (1 - setup_progress) * fraction)

    for batch in _batches(audible):
        with tempfile.TemporaryDirectory(prefix="transkripsi-", dir=cache) as temporary:
            captions.extend(_transcribe_batch(ffmpeg, exe, Path(temporary), batch, language,
                                              offset, len(audible), progress, status))
        offset += len(batch)
    return captions
