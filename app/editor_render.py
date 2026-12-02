"""Proses ekspor Editor Video dengan FFmpeg bawaan aplikasi."""

import math
import re
import subprocess
import tempfile
import time
from pathlib import Path

from .editor_fonts import font_family, stage_fonts
from .editor_state import ordered_scenes
from .merge import MergeError, _NO_WINDOW, _RX_DUR, _RX_FPS, _RX_VIDEO, _run


_SAMPLE_RATE = 48_000
_FRAME_RATES = (24, 25, 30, 50, 60)
_ALIGN = {"left": 4, "center": 5, "right": 6}
_INPUT_FORMATS = {".mp3": "mp3", ".m4a": "mov", ".wav": "wav", ".aac": "aac",
                  ".flac": "flac", ".ogg": "ogg", ".opus": "ogg",
                  ".mp4": "mov", ".mov": "mov", ".webm": "matroska,webm"}
_HEX_COLOR = re.compile(r"#[\da-fA-F]{6}\Z", re.ASCII)
_AUDIO = re.compile(r"^\s*Stream #[^\r\n]*?: Audio: (\w+)", re.MULTILINE)
_ROTATION = re.compile(r"displaymatrix: rotation of ([+-]?[\d.]+) degrees")


def _input(path):
    # Wadah media yang diunggah harus sesuai formatnya supaya playlist tidak dibaca.
    path = Path(path).resolve()
    args = ["-protocol_whitelist", "file"]
    media_format = _INPUT_FORMATS.get(path.suffix.lower())
    if media_format:
        args += ["-format_whitelist", media_format]
    return args + ["-i", str(path)]


def _inspect(args, timeout):
    try:
        return _run(args, timeout)
    except subprocess.TimeoutExpired as exc:
        raise MergeError("Waktu pembacaan media habis.") from exc


def probe_editor_media(ffmpeg, path):
    """Baca info video atau audio, mengabaikan gambar sampul pada file musik."""
    error = _inspect([str(ffmpeg), "-hide_banner", "-nostdin", *_input(path)], 60).stderr
    duration = _RX_DUR.search(error)
    audio = _AUDIO.search(error)
    width = height = 0
    fps = 24.0
    preview_compatible = False
    for line in error.splitlines():
        video = _RX_VIDEO.search(line)
        if video and line.lstrip().startswith("Stream #") and "attached pic" not in line:
            width, height = int(video[2]), int(video[3])
            rate = _RX_FPS.search(line)
            fps = float(rate[1]) if rate else fps
            audio_codec = audio[1] if audio else ""
            codec = video[1]
            if Path(path).suffix.lower() == ".mp4":
                preview_compatible = (codec == "h264" and audio_codec in {"", "aac", "mp3"}
                                      and bool(re.search(r"\byuvj?420p\b", line)))
            elif Path(path).suffix.lower() == ".webm":
                preview_compatible = codec in {"vp8", "vp9", "av1"} and audio_codec in {"", "opus", "vorbis"}
            break
    if width:
        rotation = _ROTATION.search(error)
        if rotation and round(float(rotation[1])) % 180 == 90:
            width, height = height, width
    if not duration or not (width or audio):
        raise MergeError(f"Media tidak dapat dibaca: {Path(path).name}")
    seconds = int(duration[1]) * 3600 + int(duration[2]) * 60 + float(duration[3])
    if seconds <= 0:
        raise MergeError(f"Durasi media tidak valid: {Path(path).name}")
    # hanya stream audio PERTAMA (yang dipakai ekspor, 0:a:0); dulu stream mana pun yang mono membuat stream stereo
    # pertama dianggap mono → kanal kanan dibuang
    first_audio = re.search(r"Stream #[^\n]*Audio:([^\n]*)", error)
    mono = bool(first_audio and re.search(r"\bmono\b", first_audio[1]))
    return {"duration": seconds, "width": width, "height": height, "has_audio": bool(audio), "fps": fps, "mono": mono,
            "preview_compatible": preview_compatible and max(width, height) <= 1920 and fps <= 60}


def encode_scene_preview(ffmpeg, source, output, duration):
    """Siapkan salinan ringan untuk format video yang sulit diputar Chrome."""
    filters = ("scale='min(iw,1280)':'min(ih,1280)':force_original_aspect_ratio=decrease:"
               "force_divisible_by=2,setsar=1,fps=30")
    flags = _NO_WINDOW | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    try:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-threads", "2", *_input(source),
             "-map", "0:V:0", "-map", "0:a:0?", "-vf", filters, "-c:v", "libx264", "-threads", "2",
             "-preset", "veryfast", "-crf", "25", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
             "-movflags", "+faststart", str(output)],
            timeout=max(120, duration * 4), capture_output=True, check=False, creationflags=flags,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise MergeError("Pratinjau video tambahan gagal disiapkan.") from exc
    if result.returncode or not output.is_file():
        raise MergeError("Pratinjau video tambahan gagal disiapkan.")


def music_waveform(ffmpeg, path, duration):
    """Ambil 100 puncak amplitudo musik tanpa menyimpan audio mentah ke memori."""
    rate = 8000
    bins = 100
    samples = max(1, math.ceil(duration * rate / bins))
    stats = (f"aresample={rate},asetnsamples=n={samples}:p=0,"
             "astats=metadata=1:reset=1,ametadata=mode=print:key=lavfi.astats.Overall.Peak_level:file=-")
    result = _inspect([str(ffmpeg), "-nostdin", "-hide_banner", "-loglevel", "error", *_input(path),
                       "-map", "0:a:0", "-af", stats, "-f", "null", "-"], 120)
    if result.returncode:
        raise MergeError(f"Musik tidak dapat dibaca: {Path(path).name}")
    peaks = [min(1.0, 10 ** (float(value) / 20)) for value in re.findall(
        r"^lavfi\.astats\.Overall\.Peak_level=([^\s]+)", result.stdout, re.MULTILINE)]
    return (peaks + [0.0] * bins)[:bins]


def _number(value, default, low, high):
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return default
    return max(low, min(high, value))


def _canvas(scene, resolution):
    width, height = scene["width"], scene["height"]
    if width < 2 or height < 2:
        raise MergeError("Resolusi scene pertama tidak valid.")
    if resolution == "1080p":
        # Video 360p potret sering berukuran 202×360 karena piksel harus genap.
        if math.isclose(max(width, height) / min(width, height), 16 / 9, rel_tol=0.01):
            return (1920, 1080) if width > height else (1080, 1920)
        factor = 1080 / min(width, height)
        width, height = round(width * factor), round(height * factor)
    return max(2, 2 * round(width / 2)), max(2, 2 * round(height / 2))


def _scene_timings(scenes, speeds, fps):
    elapsed = 0.0
    previous_frame = 0
    timings = []
    for scene in scenes:
        order = scene["order"]
        if scene["duration"] <= 0 or not Path(scene["path"]).is_file():
            raise MergeError(f"File video scene {order} tidak dapat dibaca.")
        speed = _number(speeds.get(str(order)), 1.0, 0.25, 4.0)
        elapsed += scene["duration"] / speed
        end_frame = max(previous_frame + 1, round(elapsed * fps))
        timings.append((speed, previous_frame / fps, end_frame - previous_frame))
        previous_frame = end_frame
    return timings, previous_frame / fps


def _tempo(speed):
    """Pecah perubahan tempo besar agar setiap filter menjaga kualitas suara."""
    factor = math.sqrt(speed)
    return f"atempo={factor:.8g},atempo={factor:.8g}" if speed < 0.5 or speed > 2 else f"atempo={speed:.8g}"


def _ass_color(color, default):
    if not isinstance(color, str) or not _HEX_COLOR.fullmatch(color):
        color = default
    return f"&H00{color[5:7]}{color[3:5]}{color[1:3]}".upper()


def _ass_text(text):
    # Sisipkan Word Joiner untuk menonaktifkan escape ASS yang diketik pengguna.
    clean = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    clean = "".join(char for char in clean if char == "\n" or ord(char) >= 32)
    return clean.replace("\\", "\\\u2060").replace("{", r"\{{}").replace("\n", r"\N")


def _ass_time(seconds):
    centiseconds = round(seconds * 100)
    hours, rest = divmod(centiseconds, 360_000)
    minutes, rest = divmod(rest, 6000)
    seconds, rest = divmod(rest, 100)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{rest:02d}"


def _ass_style(name, style):
    font = font_family(style.get("font"), fallback="Arial")
    size = _number(style.get("size"), 64, 12, 150)
    color = _ass_color(style.get("color"), "#FFFFFF")
    outline = _ass_color(style.get("outline"), "#151515")
    outline_width = _number(style.get("outline_width"), 3, 0, 12)
    shadow = _number(style.get("shadow"), 0, 0, 12)
    bg = style.get("bg")
    color_behind = _ass_color(bg, "#000000")
    border = 4 if bg else 1
    if bg:
        shadow = max(4, shadow)
    bold = -int(style.get("bold") is True)
    italic = -int(style.get("italic") is True)
    align = _ALIGN.get(style.get("align"), 5)
    return (f"Style: {name},{font},{size},{color},{color},{outline},{color_behind},{bold},{italic},0,0,"
            f"100,100,0,0,{border},{outline_width},{shadow},{align},24,24,0,1")


def _write_overlays(path, video_size, draft, captions, speed, scene_start, duration):
    width, height = video_size
    script_height = 1080
    script_width = round(width / height * script_height)
    caption_style = draft.get("caption_style") or {}
    overlays = [(cue["start"] / speed, cue["end"] / speed, cue["text"], caption_style, 0, 0.88)
                for cue in captions]
    overlays.extend((item["start"] - scene_start, item["end"] - scene_start, item["text"],
                     item.get("style") or {}, 1, 0.5) for item in draft.get("texts", ()))

    styles, events = [], []
    for start, end, text, style, layer, default_y in overlays:
        start, end = max(0.0, start), min(duration, end)
        if end <= start or not text.strip():
            continue
        start_time = _ass_time(start)
        end_time = _ass_time(max(start + 0.01, end))
        x = round(_number(style.get("x"), 0.5, 0, 1) * script_width)
        y = round(_number(style.get("y"), default_y, 0, 1) * script_height)
        name = f"T{len(styles)}"
        styles.append(_ass_style(name, style))
        events.append(f"Dialogue: {layer},{start_time},{end_time},{name},,0,0,0,,"
                      f"{{\\pos({x},{y})}}{_ass_text(text)}")
    if not events:
        return False

    script = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {script_width}",
              f"PlayResY: {script_height}", "WrapStyle: 0", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
              "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
              "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
              "Alignment, MarginL, MarginR, MarginV, Encoding", *styles, "", "[Events]",
              "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", *events, ""]
    path.write_text("\n".join(script), encoding="utf-8-sig")
    return True


def _render_command(ffmpeg, args, cwd, duration, report=None, timeout=3600):
    command = [ffmpeg, "-y", "-nostdin", "-hide_banner", "-loglevel", "error"]
    progress = cwd / "progress.txt"
    if report:
        progress.unlink(missing_ok=True)
        command += ["-progress", progress.name, "-nostats"]
    with tempfile.TemporaryFile(mode="w+b", dir=cwd) as stderr:
        deadline = time.monotonic() + timeout
        with subprocess.Popen(command + args, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=stderr, creationflags=_NO_WINDOW) as process:
            try:
                if report:
                    while process.poll() is None:
                        remaining = deadline - time.monotonic()
                        process_time = min(0.25, max(0.0, remaining))
                        try:
                            process.wait(timeout=process_time)
                        except subprocess.TimeoutExpired:
                            if remaining <= 0:
                                raise
                            try:
                                with progress.open("rb") as log:
                                    end = log.seek(0, 2)
                                    log.seek(max(0, end - 2048))
                                    times = re.findall(rb"^out_time_us=(\d+)\r?$", log.read(), re.M)
                            except OSError:
                                continue
                            if times:
                                report(min(0.99, int(times[-1]) / 1_000_000 / duration))
                else:
                    process.wait(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                raise MergeError("Waktu pemrosesan FFmpeg habis.") from exc
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
            if process.returncode:
                stderr.seek(0)
                tail = stderr.read().decode("utf-8", errors="replace").strip().splitlines()[-5:]
                raise MergeError("FFmpeg gagal memproses video" + (". " + " | ".join(tail) if tail else "."))


def _scene_command(scene, clip_name, ass_name, video_size, fps, frames, speed, enhance, bundled_fonts):
    width, height = video_size
    video = [f"setpts=(PTS-STARTPTS)/{speed:.8g}", f"fps={fps}:start_time=0:eof_action=pass",
             "tpad=stop_mode=clone:stop=-1", f"trim=end_frame={frames}"]
    if enhance:
        video.append("hqdn3d=1.25:1.0:2.0:1.5")
    video += [f"scale={width}:{height}:flags=lanczos:force_original_aspect_ratio=decrease:force_divisible_by=2",
              f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2", "setsar=1"]
    if enhance:
        video.append("unsharp=5:5:0.42:5:5:0")
    if ass_name:
        font_option = ":fontsdir=fonts" if bundled_fonts else ""
        video.append(f"ass={ass_name}{font_option}")

    command = _input(scene["path"])
    if scene.get("has_audio"):
        audio_input = "0:a:0"
        audio = [f"aresample={_SAMPLE_RATE}:async=1:first_pts=0", _tempo(speed), "apad"]
        if scene.get("mono"):
            # Suara mono disalin penuh ke kiri & kanan. Tanpa ini FFmpeg menurunkannya 3 dB saat diubah
            # ke stereo, sehingga hasil ekspor lebih pelan dari aslinya walau volume di 0 dB.
            audio.insert(0, "pan=stereo|c0=c0|c1=c0")
    else:
        command += ["-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate={_SAMPLE_RATE}"]
        audio_input = "1:a:0"
        audio = []
    audio += [f"atrim=end_sample={round(frames / fps * _SAMPLE_RATE)}", "asetpts=N/SR/TB"]
    return command + ["-map", "0:V:0", "-map", audio_input, "-vf", ",".join(video), "-af", ",".join(audio),
                      "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-bf", "0", "-pix_fmt", "yuv420p",
                      "-c:a", "pcm_s16le", "-ac", "2", "-ar", str(_SAMPLE_RATE), clip_name]


def _prepare_music(ffmpeg, staging, path, music, duration):
    if path is None:
        raise MergeError("File musik tidak ditemukan.")
    info = probe_editor_media(ffmpeg, path)
    if not info["has_audio"]:
        raise MergeError("File musik tidak memiliki audio.")
    source_duration = info["duration"]
    start = _number(music.get("start"), 0, 0, duration)
    trim_start = _number(music.get("trim_start"), 0, 0, source_duration)
    trim_end = _number(music.get("trim_end"), source_duration, 0, source_duration)
    cut = trim_end - trim_start
    active = duration - start
    if not music.get("loop"):
        active = min(active, cut)
    if cut < 0.001 or active < 0.001:
        return [], ""

    _render_command(ffmpeg, ["-ss", f"{trim_start:.6f}", *_input(path), "-map", "0:a:0",
                             "-t", f"{min(cut, active):.6f}", "-ac", "2", "-ar", str(_SAMPLE_RATE),
                             "-c:a", "flac", "music.flac"], staging, min(cut, active))
    args = (["-stream_loop", "-1"] if music.get("loop") and cut < active else []) + _input(staging / "music.flac")
    volume = _number(music.get("volume"), 1, 0, 10)  # maks. +20 dB
    fade_in = _number(music.get("fade_in"), 0, 0, active)
    fade_out = _number(music.get("fade_out"), 0, 0, active)
    filters = [f"atrim=duration={active:.6f}", "asetpts=N/SR/TB", f"volume={volume}"]
    if fade_in:
        filters.append(f"afade=t=in:d={fade_in:.6f}")
    if fade_out:
        filters.append(f"afade=t=out:st={active - fade_out:.6f}:d={fade_out:.6f}")
    filters.append(f"adelay={round(start * _SAMPLE_RATE)}S:all=1")
    return args, "[1:a:0]" + ",".join(filters) + "[music]"


def render_editor(ffmpeg, scenes, draft, music_path, output_path, report=None):
    """Ekspor MP4 secara atomik, dengan FFmpeg membaca paling banyak dua file sekaligus."""
    if not ffmpeg:
        raise MergeError("FFmpeg tidak ditemukan.")
    if not scenes:
        raise MergeError("Tidak ada scene yang dapat diekspor.")
    ffmpeg = str(Path(ffmpeg).resolve()) if Path(ffmpeg).is_file() else str(ffmpeg)
    output = Path(output_path).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    first = scenes[0]
    fps = min(_FRAME_RATES, key=lambda rate: abs(rate - first.get("fps", 24)))
    video_size = _canvas(first, draft.get("resolution"))
    scenes = ordered_scenes(scenes, draft.get("scene_order"))
    timings, duration = _scene_timings(scenes, draft.get("speeds") or {}, fps)
    captions = {}
    if draft.get("captions_enabled", True):
        for cue in draft.get("captions", ()):
            captions.setdefault(cue["scene_order"], []).append(cue)

    with tempfile.TemporaryDirectory(prefix=".editor-", dir=output.parent) as temporary:
        staging = Path(temporary)
        styles = [item.get("style") or {} for item in draft.get("texts", ())]
        if captions:
            styles.append(draft.get("caption_style") or {})
        bundled_fonts = stage_fonts(staging / "fonts", (font_family(style.get("font")) for style in styles))
        listing = ["ffconcat version 1.0"]
        for i, (scene, (speed, start, frames)) in enumerate(zip(scenes, timings)):
            clip_duration = frames / fps
            clip_name = f"scene-{i:05d}.nut"
            ass_name = f"scene-{i:05d}.ass"
            if not _write_overlays(staging / ass_name, video_size, draft, captions.get(scene["order"], ()),
                                   speed, start, clip_duration):
                ass_name = None
            args = _scene_command(scene, clip_name, ass_name, video_size, fps, frames, speed, draft.get("enhance"),
                                  bundled_fonts)
            _render_command(ffmpeg, args, staging, clip_duration,
                            (lambda fraction: report(0.82 * (start + clip_duration * fraction) / duration))
                            if report else None)
            listing += [f"file {clip_name}", f"duration {clip_duration:.9f}"]
            if report:
                report(0.82 * (start + clip_duration) / duration)

        (staging / "scenes.ffconcat").write_text("\n".join(listing) + "\n", encoding="ascii")
        music = draft.get("music")
        music_args, music_filter = _prepare_music(ffmpeg, staging, music_path, music, duration) if music else ([], "")
        dialogue = _number(draft.get("dialogue_volume"), 1, 0, 10)  # maks. +20 dB
        audio = f"[0:a:0]asetpts=N/SR/TB,volume={dialogue}"
        if music_filter:
            audio += f"[dialogue];{music_filter};[dialogue][music]amix=inputs=2:duration=first:normalize=0"
        if music_filter or dialogue > 1:
            audio += ",alimiter=limit=0.98:level=0:latency=1"
        audio += "[audio]"
        _render_command(ffmpeg, ["-f", "concat", *_input(staging / "scenes.ffconcat"), *music_args, "-filter_complex", audio,
                                 "-map", "0:v:0", "-map", "[audio]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                                 "-movflags", "+faststart", "result.mp4"], staging, duration,
                        (lambda fraction: report(0.82 + 0.17 * fraction)) if report else None,
                        timeout=max(3600, int(duration * 3)))   # video 50–120+ menit: batas waktu ikut durasi
        result = staging / "result.mp4"
        info = probe_editor_media(ffmpeg, result)
        if (info["width"], info["height"]) != video_size:
            raise MergeError("Resolusi video hasil ekspor tidak sesuai.")
        info["size"] = result.stat().st_size
        result.replace(output)
    if report:
        report(1.0)
    return info
