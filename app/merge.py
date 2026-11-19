"""Gabungkan video hasil generate menjadi satu file per project (scene 1..N)."""
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .store import safe_name, video_dir


class MergeError(ValueError):
    pass


def _video_path(name, cfg, data_dir):
    clean = Path(name).name
    for folder in (Path(data_dir) / "videos", video_dir(cfg)):
        path = Path(folder) / clean
        if path.is_file():
            return path
    return None


def _pick_scene_job(jobs):
    """Pilih output pertama yang selesai untuk satu scene."""
    done = [j for j in jobs if j.get("status") == "done" and j.get("video_file")]
    done.sort(key=lambda j: (j.get("output_index") or 1, j.get("finished") or 0))
    first = [j for j in done if (j.get("output_index") or 1) == 1]
    return (first or done or [None])[0]


def plan_project(store, cfg, data_dir, project_id):
    """Validasi project dan kembalikan urutan scene + file yang akan digabung."""
    with store.lock:
        jobs = [j for j in store.jobs if j.get("project_id") == project_id]
    if not jobs:
        raise MergeError("Project tidak ditemukan.")
    grouped = {}
    for job in jobs:
        order = job.get("scene_order")
        if order is None:
            m = re.search(r"\d+", str(job.get("scene_id") or ""))  # cadangan: ambil nomor dari scene_id
            order = int(m.group()) if m else None
        if order is None:
            continue
        grouped.setdefault(int(order), []).append(job)
    if not grouped:
        raise MergeError("Job project ini tidak punya urutan scene.")

    orders = sorted(grouped)
    missing = [str(n) for n in range(1, max(orders) + 1) if n not in grouped]
    if missing:
        raise MergeError("Scene belum lengkap: " + ", ".join(missing))
    if orders != list(range(1, len(orders) + 1)):
        raise MergeError("Urutan scene tidak dimulai dari 1.")

    scenes = []
    for order in orders:
        job = _pick_scene_job(grouped[order])
        if not job:
            states = sorted({str(j.get("status")) for j in grouped[order]})
            raise MergeError(f"Scene {order} belum selesai ({', '.join(states)}).")
        path = _video_path(job["video_file"], cfg, data_dir)
        if not path:
            raise MergeError(f"File scene {order} tidak ditemukan: {job['video_file']}")
        scenes.append({"order": order, "scene_id": job.get("scene_id"), "path": path, "job_id": job["id"]})

    title = next((j.get("project_title") for j in jobs if j.get("project_title")), project_id)
    return {"project_id": project_id, "title": title, "scenes": scenes}


_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows: jangan munculkan jendela konsol


def ffmpeg_bin(cfg=None):
    """Lokasi ffmpeg: config `ffmpeg_path` → PATH → ffmpeg bawaan installer (imageio-ffmpeg)."""
    custom = (cfg or {}).get("ffmpeg_path")
    if custom and Path(custom).is_file():
        return str(custom)
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _run(args, timeout):
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=_NO_WINDOW)


_RX_DUR = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_RX_VIDEO = re.compile(r"Stream #\S+.*?: Video: (\w+).*?, (\d{2,5})x(\d{2,5})")
_RX_FPS = re.compile(r"([\d.]+) fps")
_RX_TBN = re.compile(r"([\d.]+k?) tbn")
_RX_AUDIO = re.compile(r"Stream #\S+.*?: Audio: (\w+).*?, (\d+) Hz, ([\w.()]+)")


def _probe(ffmpeg, path):
    """Baca info stream dari keluaran `ffmpeg -i` (tidak butuh ffprobe)."""
    err = _run([ffmpeg, "-hide_banner", "-i", str(path)], 60).stderr or ""
    v = _RX_VIDEO.search(err)
    if not v:
        raise MergeError(f"File bukan video: {Path(path).name}")
    vline = err[v.start():err.find("\n", v.start())]
    fps = _RX_FPS.search(vline)
    tbn = _RX_TBN.search(vline)
    a = _RX_AUDIO.search(err)
    d = _RX_DUR.search(err)
    duration = int(d[1]) * 3600 + int(d[2]) * 60 + float(d[3]) if d else 0.0
    # tbn ikut dibandingkan: klip Flow lama (90k) dan baru (12288) tidak boleh di-concat copy,
    # karena PTS bisa melompat dan video tampak freeze.
    sig = (v[1], v[2], v[3], fps and fps[1], tbn and tbn[1], a and a[1], a and a[2], a and a[3])
    return {"signature": sig, "duration": duration, "has_audio": bool(a),
            "width": int(v[2]), "height": int(v[3]), "fps": float(fps[1]) if fps else 24.0}


def _concat_file(path, videos):
    lines = []
    for video in videos:
        escaped = str(video.resolve()).replace("'", "'\\''")
        lines.append(f"file '{escaped}'\n")
    path.write_text("".join(lines), encoding="utf-8")


def _run_ffmpeg(args, timeout=1800):
    proc = _run(args, timeout)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-6:]
        raise MergeError("ffmpeg gagal: " + " | ".join(tail))


def _reencode_args(ffmpeg, videos, probes, out):
    """Concat filter + re-encode: PTS di-reset, fps/resolusi/audio disamakan."""
    args = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    for video in videos:
        args += ["-i", str(video)]
    next_input = len(videos)
    audio_index = {}
    for i, probe in enumerate(probes):
        if probe["has_audio"]:
            audio_index[i] = i
        else:
            args += ["-f", "lavfi", "-t", f"{probe['duration']:.3f}", "-i",
                     "anullsrc=channel_layout=stereo:sample_rate=48000"]
            audio_index[i] = next_input
            next_input += 1

    width = probes[0]["width"] or 720
    height = probes[0]["height"] or 1280
    fps = probes[0]["fps"] or 24.0
    parts = []
    for i in range(len(videos)):
        parts.append(
            f"[{i}:v:0]fps={fps:.6g},scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,setpts=PTS-STARTPTS[v{i}]"
        )
        idx = audio_index[i]
        parts.append(
            f"[{idx}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"asetpts=PTS-STARTPTS[a{i}]"
        )
    parts.append("".join(f"[v{i}][a{i}]" for i in range(len(videos)))
                 + f"concat=n={len(videos)}:v=1:a=1[v][a]")
    args += [
        "-filter_complex", ";".join(parts),
        "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out),
    ]
    return args


def merge_videos(cfg, data_dir, plan):
    """Gabung file scene sesuai urutan; copy stream bila seragam, kalau tidak re-encode."""
    videos = [s["path"] for s in plan["scenes"]]
    if not videos:
        raise MergeError("Tidak ada video untuk digabung.")
    ffmpeg = ffmpeg_bin(cfg)
    if not ffmpeg:
        raise MergeError("ffmpeg tidak ditemukan. Pasang ffmpeg atau isi 'ffmpeg_path' di config.json.")

    probes = [_probe(ffmpeg, v) for v in videos]
    uniform = len({p["signature"] for p in probes}) == 1
    out_dir = Path(data_dir) / "videos"
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"KolakDurian_Gabungan_{safe_name(plan['title'])}_{time.strftime('%Y%m%d_%H%M%S')}.mp4"
    out = out_dir / name

    with tempfile.TemporaryDirectory(prefix="kontools-merge-") as tmp:
        listing = Path(tmp) / "concat.txt"
        _concat_file(listing, videos)
        if uniform:
            args = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "concat", "-safe", "0", "-i", str(listing),
                    "-c", "copy", "-movflags", "+faststart", str(out)]
            mode = "copy"
            try:
                _run_ffmpeg(args)
            except MergeError:
                mode = "reencode"
                _run_ffmpeg(_reencode_args(ffmpeg, videos, probes, out))
        else:
            mode = "reencode"
            _run_ffmpeg(_reencode_args(ffmpeg, videos, probes, out))
    if not out.is_file() or out.stat().st_size == 0:
        raise MergeError("ffmpeg tidak menghasilkan file gabungan.")
    info = _probe(ffmpeg, out)
    return {"file": name, "mode": mode, "duration": round(info["duration"], 2), "size": out.stat().st_size}


def run_merge(store, cfg, data_dir, merge_id, plan):
    """Worker thread: jalankan merge lalu simpan status ke store."""
    title = plan["title"]
    try:
        result = merge_videos(cfg, data_dir, plan)
        store.update_merge(merge_id, status="done", finished=time.time(), scenes=len(plan["scenes"]), **result)
        store.log(f"Gabungan '{title}' selesai: {len(plan['scenes'])} scene, {result['duration']}s.", "success")
    except Exception as e:
        store.update_merge(merge_id, status="failed", finished=time.time(), error=str(e))
        store.log(f"Gagal menggabungkan '{title}': {e}", "error")

def trim_video(path, seconds, cfg=None):
    """Potong video jadi `seconds` detik pertama (dipakai untuk durasi 1–2 dtk atau durasi model yang lebih panjang)."""
    ffmpeg = ffmpeg_bin(cfg)
    if not ffmpeg:
        raise MergeError("ffmpeg tidak ditemukan.")
    path = Path(path)
    tmp = path.with_name(path.stem + ".trim" + path.suffix)
    _run_ffmpeg([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(path), "-t", f"{float(seconds):.3f}",
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(tmp)], timeout=300)
    if not tmp.is_file() or tmp.stat().st_size == 0:
        raise MergeError("ffmpeg tidak menghasilkan file.")
    tmp.replace(path)


def downscale_video(path, height, cfg=None):
    """Perkecil video ke tinggi `height` px (mis. 360) agar file lebih ringan. Lebar dihitung otomatis (genap)."""
    ffmpeg = ffmpeg_bin(cfg)
    if not ffmpeg:
        raise MergeError("ffmpeg tidak ditemukan.")
    path = Path(path)
    tmp = path.with_name(path.stem + ".small" + path.suffix)
    _run_ffmpeg([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(path),
                 "-vf", f"scale=-2:{int(height)}", "-c:v", "libx264", "-preset", "veryfast",
                 "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
                 "-movflags", "+faststart", str(tmp)], timeout=300)
    if not tmp.is_file() or tmp.stat().st_size == 0:
        raise MergeError("ffmpeg tidak menghasilkan file.")
    tmp.replace(path)
