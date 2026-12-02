"""Gabungkan video hasil generate menjadi satu file per project (scene 1..N)."""
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from .store import MAX_PROJECT_SCENES, safe_name, scene_order, video_dir


class MergeError(ValueError):
    pass


def _video_path(name, cfg, data_dir):
    clean = Path(name).name
    internal = Path(data_dir) / "videos" / clean
    if internal.is_file():
        return internal
    path = video_dir(cfg) / clean
    return path if path.is_file() else None


def _completed_jobs(jobs):
    """Urutkan output selesai dari nomor pertama ke berikutnya."""
    done = [j for j in jobs if j.get("status") == "done" and j.get("video_file")]
    return sorted(done, key=lambda j: (not j.get("manual_scene"), j.get("output_index") or 1,
                                      j.get("finished") or 0))


def _group_scenes(jobs):
    grouped = {}
    expected = 0
    for job in jobs:
        order = scene_order(job)
        if order is not None:
            if not 1 <= order <= MAX_PROJECT_SCENES:
                raise MergeError("Urutan scene tidak valid.")
            grouped.setdefault(order, []).append(job)
        count = job.get("project_scene_count")
        if isinstance(count, int) and 1 <= count <= MAX_PROJECT_SCENES:
            expected = max(expected, count)
    return grouped, max(expected, max(grouped, default=0))


def _project_title(jobs, project_id):
    return next((j["project_title"] for j in jobs if j.get("project_title")), project_id)


def merge_projects(jobs, merges):
    """Daftar pilihan di dashboard, tanpa membaca file media di setiap polling."""
    projects = {}
    running = {m.get("project_id") for m in merges if m.get("status") == "running"}
    for j in jobs:
        if j.get("project_id"):
            projects.setdefault(j["project_id"], []).append(j)
    options = []
    for project_id, project_jobs in projects.items():
        try:
            grouped, count = _group_scenes(project_jobs)
        except MergeError:
            grouped, count = {}, 0
        missing = [n for n in range(1, count + 1) if not _completed_jobs(grouped.get(n, ()))]
        complete = count - len(missing)
        options.append({"project_id": project_id, "title": _project_title(project_jobs, project_id),
                        "ready": bool(count and complete == count and project_id not in running),
                        "scene_count": count, "completed_scenes": complete, "missing_scenes": missing,
                        "merging": project_id in running})
    return options


def plan_project(store, cfg, data_dir, project_id):
    """Validasi project dan kembalikan urutan scene + file yang akan digabung."""
    with store.lock:
        jobs = [dict(j) for j in store.jobs if j.get("project_id") == project_id]
    if not jobs:
        raise MergeError("Project tidak ditemukan.")
    grouped, count = _group_scenes(jobs)
    if not count:
        raise MergeError("Job project ini tidak punya urutan scene.")
    orders = range(1, count + 1)
    missing = [str(n) for n in orders if n not in grouped]
    if missing:
        raise MergeError("Scene belum lengkap: " + ", ".join(missing))

    scenes = []
    for order in orders:
        done = _completed_jobs(grouped[order])
        if not done:
            states = sorted({str(j.get("status")) for j in grouped[order]})
            raise MergeError(f"Scene {order} belum selesai ({', '.join(states)}).")
        for job in done:
            path = _video_path(job["video_file"], cfg, data_dir)
            if path:
                scenes.append({"order": order, "scene_id": job.get("scene_id"),
                               "path": path, "job_id": job["id"]})
                break
        else:
            raise MergeError(f"File scene {order} tidak ditemukan: {done[0]['video_file']}")

    return {"project_id": project_id, "title": _project_title(jobs, project_id), "scenes": scenes}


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
    if duration <= 0:
        # "Duration: N/A" (mis. hasil rekam tanpa indeks): hitung dari stream video (salin tanpa encode = cepat).
        # Tanpa ini klip tanpa audio dinormalisasi jadi 0,1 detik.
        out = _run([ffmpeg, "-hide_banner", "-nostats", "-stats_period", "3600", "-i", str(path), "-map", "0:v:0",
                    "-c", "copy", "-f", "null", "-"], 600).stderr or ""
        times = re.findall(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)", out)
        if times:
            h, m, s = times[-1]
            # waktu = awal frame terakhir → + durasi satu frame
            duration = int(h) * 3600 + int(m) * 60 + float(s) + 1 / (float(fps[1]) if fps else 24.0)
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


def _normalize_args(ffmpeg, video, probe, width, height, fps, out):
    """Satu klip → ukuran/fps/audio/timescale seragam, supaya semua klip bisa di-concat copy. Dipakai untuk gabung
    ratusan klip: tiap klip di-encode SENDIRI-SENDIRI (dulu semua klip dibuka sekaligus dalam satu filter_complex
    → berat/gagal untuk proyek 1.000+ scene)."""
    args = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(video)]
    if probe["has_audio"]:
        audio = "[0:a:0]"
    else:
        args += ["-f", "lavfi", "-t", f"{max(probe['duration'], 0.1):.3f}", "-i",
                 "anullsrc=channel_layout=stereo:sample_rate=48000"]
        audio = "[1:a:0]"
    graph = (f"[0:v:0]fps={fps:.6g},scale={width}:{height}:force_original_aspect_ratio=decrease,"
             f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,setpts=PTS-STARTPTS[v];"
             # apad sampai durasi klip: audio yang lebih pendek dari videonya diisi hening (tanpa ini -shortest
             # memotong klip video 4 dtk dengan audio 1 dtk jadi 1 dtk). whole_dur WAJIB: apad tanpa batas membuat
             # -shortest di filter_complex tidak pernah berhenti (file membesar sampai disk penuh).
             f"{audio}aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS,"
             f"apad=whole_dur={max(probe['duration'], 0.1):.3f}[a]")
    return args + [
        "-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-shortest",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-video_track_timescale", "90000", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(out),
    ]


def _normalize_and_concat(ffmpeg, videos, probes, staging, out):
    width = probes[0]["width"] or 720
    height = probes[0]["height"] or 1280
    fps = probes[0]["fps"] or 24.0
    parts = []
    for i, (video, probe) in enumerate(zip(videos, probes), 1):
        part = staging / f"part_{i:05d}.mp4"
        _run_ffmpeg(_normalize_args(ffmpeg, video, probe, width, height, fps, part))
        parts.append(part)
    listing = staging / "parts.txt"
    _concat_file(listing, parts)
    _run_ffmpeg([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                 "-c", "copy", "-movflags", "+faststart", str(out)], timeout=3 * 3600)


def merge_videos(cfg, data_dir, plan, merge_id=None):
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
    stamp = time.strftime("%Y%m%d_%H%M%S")
    suffix = merge_id or uuid4().hex[:10]
    name = f"KolakDurian_Gabungan_{safe_name(plan['title'])}_{stamp}_{suffix}.mp4"

    with tempfile.TemporaryDirectory(prefix=".merge-", dir=out_dir) as tmp:
        staging = Path(tmp)
        listing = staging / "concat.txt"
        out = staging / name
        _concat_file(listing, videos)
        if uniform:
            args = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "concat", "-safe", "0", "-i", str(listing),
                    "-c", "copy", "-movflags", "+faststart", str(out)]
            mode = "copy"
            try:
                _run_ffmpeg(args, timeout=3 * 3600)   # 50–120+ menit: streaming, tidak dimuat ke RAM
            except MergeError:
                mode = "reencode"
                out.unlink(missing_ok=True)
                _normalize_and_concat(ffmpeg, videos, probes, staging, out)
        else:
            mode = "reencode"
            _normalize_and_concat(ffmpeg, videos, probes, staging, out)
        if not out.is_file() or out.stat().st_size == 0:
            raise MergeError("ffmpeg tidak menghasilkan file gabungan.")
        info = _probe(ffmpeg, out)
        size = out.stat().st_size
        out.replace(out_dir / name)
    return {"file": name, "mode": mode, "duration": round(info["duration"], 2), "size": size}


def run_merge(store, cfg, data_dir, merge_id, plan):
    """Worker thread: jalankan merge lalu simpan status ke store."""
    title = plan["title"]
    try:
        result = merge_videos(cfg, data_dir, plan, merge_id)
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
    try:   # ffmpeg gagal/timeout → file sementara tidak tertinggal di folder video
        _run_ffmpeg([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(path), "-t", f"{float(seconds):.3f}",
                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                     "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(tmp)], timeout=300)
        if not tmp.is_file() or tmp.stat().st_size == 0:
            raise MergeError("ffmpeg tidak menghasilkan file.")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def downscale_video(path, height, cfg=None):
    """Perkecil video ke tinggi `height` px (mis. 360) agar file lebih ringan. Lebar dihitung otomatis (genap)."""
    ffmpeg = ffmpeg_bin(cfg)
    if not ffmpeg:
        raise MergeError("ffmpeg tidak ditemukan.")
    path = Path(path)
    tmp = path.with_name(path.stem + ".small" + path.suffix)
    try:
        _run_ffmpeg([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(path),
                     "-vf", f"scale=-2:{int(height)}", "-c:v", "libx264", "-preset", "veryfast",
                     "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
                     "-movflags", "+faststart", str(tmp)], timeout=300)
        if not tmp.is_file() or tmp.stat().st_size == 0:
            raise MergeError("ffmpeg tidak menghasilkan file.")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
