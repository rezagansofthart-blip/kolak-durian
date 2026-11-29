"""Gabungkan video hasil generate menjadi satu file per project (scene 1..N)."""
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from uuid import uuid4

from . import safejson
from .store import MAX_PROJECT_SCENES, safe_name, scene_order, video_dir
from .version import APP_VERSION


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
        size = out.stat().st_size
        out.replace(out_dir / name)
    return {"file": name, "mode": mode, "duration": round(info["duration"], 2), "size": size}


AUTO_MERGE_LOCK = threading.Lock()
TERMINAL_STATUS = {"done", "failed", "cancelled"}
APP_NAME_FOR_DROP = "Kolak Durian"


def drop_root(cfg):
    """Folder tetap untuk hasil gabungan + penanda selesai."""
    custom = str((cfg or {}).get("merge_drop_dir") or "").strip()
    root = Path(custom).expanduser() if custom else Path.home() / "Downloads" / "kolakdurian-drop"
    if not root.is_absolute():
        root = Path.home() / root
    return root


def finalize_merge(store, cfg, data_dir, merge_id):
    """Salin hasil merge ke folder drop dan tulis <project>.done.json.

    Dipanggil untuk merge otomatis maupun manual, supaya folder hasil selalu
    sama dan pemroses luar tidak perlu membaca jobs.json.
    """
    merge = store.get_merge(merge_id)
    if not merge or merge.get("status") != "done" or not merge.get("file"):
        return None
    project_id = merge.get("project_id") or merge.get("title") or "project"
    source = Path(data_dir) / "videos" / Path(merge["file"]).name
    if not source.is_file():
        return None
    root = drop_root(cfg)
    merges_dir = root / "merges"
    merges_dir.mkdir(parents=True, exist_ok=True)
    title = merge.get("title") or project_id
    dest = merges_dir / f"{safe_name(title)}.mp4"
    tmp = dest.with_name(dest.stem + ".tmp" + dest.suffix)
    shutil.copyfile(source, tmp)
    os.replace(tmp, dest)
    done_path = root / f"{safe_name(project_id)}.done.json"
    done = {
        "app": APP_NAME_FOR_DROP,
        "version": APP_VERSION,
        "project_id": project_id,
        "title": title,
        "merge_id": merge_id,
        "scenes": merge.get("scenes"),
        "duration": merge.get("duration"),
        "size": merge.get("size"),
        "finished": merge.get("finished"),
        "source": source.name,
        "video": str(dest),
    }
    safejson.write_json(done_path, done)
    finished = merge.get("finished") or time.time()
    with store.lock:
        store.meta.setdefault("auto_merge_done", {})[project_id] = finished
        store.meta.setdefault("auto_merge_checked", {})[project_id] = finished
        store.save_meta()
    store.update_merge(merge_id, drop_file=str(dest), done_file=str(done_path))
    store.log(f"Hasil gabungan disalin ke {dest}", "success")
    return dest


def _project_jobs(store):
    groups = {}
    for job in store.jobs:
        project_id = job.get("project_id")
        if project_id:
            groups.setdefault(project_id, []).append(job)
    return groups


def _project_latest(jobs):
    return max((j.get("finished") or j.get("created") or 0) for j in jobs)


def current_project(store, cfg):
    """Project tertua yang belum selesai; None kalau mode paralel atau semua selesai."""
    if not cfg.get("sequential_projects", True):
        return None
    with store.lock:
        groups = _project_jobs(store)
        done = dict(store.meta.get("auto_merge_done") or {})
        checked = dict(store.meta.get("auto_merge_checked") or {})
    open_projects = []
    for project_id, jobs in groups.items():
        latest = _project_latest(jobs)
        seq = min((j.get("project_seq") or 0) for j in jobs)
        created = min((j.get("created") or 0) for j in jobs)
        if any(j.get("status") not in TERMINAL_STATUS for j in jobs):
            open_projects.append((seq, created, project_id))
        elif cfg.get("auto_merge", True) and done.get(project_id, 0) < latest and checked.get(project_id, 0) < latest:
            open_projects.append((seq, created, project_id))
    return min(open_projects)[2] if open_projects else None


def _mark_checked(store, project_id, latest):
    with store.lock:
        store.meta.setdefault("auto_merge_checked", {})[project_id] = latest
        store.save_meta()


def maybe_auto_merge(store, cfg, data_dir):
    """Gabungkan satu project yang semua scenenya sudah selesai (satu per panggilan).

    Mode `sequential_projects` memakai penanda ini untuk menahan project berikutnya
    sampai merge project aktif selesai.
    """
    if not cfg.get("auto_merge", True):
        return False
    if not AUTO_MERGE_LOCK.acquire(blocking=False):
        return False
    try:
        with store.lock:
            if any(m.get("status") == "running" for m in store.merges):
                return False
            groups = _project_jobs(store)
            merges = [dict(m) for m in store.merges]
            checked = dict(store.meta.get("auto_merge_checked") or {})
        if cfg.get("sequential_projects", True):
            active = current_project(store, cfg)
            ordered = [(active, groups[active])] if active in groups else []
        else:
            ordered = sorted(groups.items(), key=lambda item: (min((j.get("project_seq") or 0) for j in item[1]),
                                                              min((j.get("created") or 0) for j in item[1])))
        for project_id, jobs in ordered:
            latest = _project_latest(jobs)
            if any(j.get("status") not in TERMINAL_STATUS for j in jobs):
                continue
            if any(j.get("status") != "done" for j in jobs):
                # jangan tahan antrean karena satu scene gagal; project dianggap selesai
                _mark_checked(store, project_id, latest)
                continue
            if checked.get(project_id, 0) >= latest:
                continue
            done_merge = next((m for m in merges if m.get("project_id") == project_id
                               and m.get("status") == "done"
                               and (m.get("finished") or 0) >= latest), None)
            if done_merge:
                if not done_merge.get("done_file"):
                    try:
                        finalize_merge(store, cfg, data_dir, done_merge["id"])
                    except Exception as e:
                        store.log(f"Penanda hasil gabungan '{project_id}' gagal ditulis: {e}", "warn")
                _mark_checked(store, project_id, latest)
                continue
            try:
                plan = plan_project(store, cfg, data_dir, project_id)
            except (MergeError, OSError) as e:
                _mark_checked(store, project_id, latest)
                store.log(f"Auto-merge '{project_id}' dilewati: {e}", "warn")
                continue
            inputs = [[scene["job_id"], scene["path"].name] for scene in plan["scenes"]]
            merge = store.add_merge(project_id=project_id, title=plan["title"], scenes=len(plan["scenes"]),
                                    inputs=inputs, started=time.time(), auto=True)
            try:
                threading.Thread(target=run_merge,
                                 args=(store, cfg, data_dir, merge["id"], plan), daemon=True).start()
            except RuntimeError as e:
                store.update_merge(merge["id"], status="failed", finished=time.time(),
                                   error=f"Penggabungan otomatis tidak dapat dimulai: {e}")
                _mark_checked(store, project_id, latest)
                continue
            store.log(f"Semua scene '{plan['title']}' selesai; menggabungkan otomatis…")
            return True
    finally:
        AUTO_MERGE_LOCK.release()
    return False


def run_merge(store, cfg, data_dir, merge_id, plan):
    """Worker thread: jalankan merge, salin ke folder drop, lalu simpan status."""
    title = plan["title"]
    try:
        result = merge_videos(cfg, data_dir, plan, merge_id)
        store.update_merge(merge_id, status="done", finished=time.time(), scenes=len(plan["scenes"]), **result)
        store.log(f"Gabungan '{title}' selesai: {len(plan['scenes'])} scene, {result['duration']}s.", "success")
        try:
            finalize_merge(store, cfg, data_dir, merge_id)
        except Exception as e:
            store.log(f"Hasil gabungan '{title}' gagal disalin ke folder drop: {e}", "error")
    except Exception as e:
        merge = store.update_merge(merge_id, status="failed", finished=time.time(), error=str(e))
        store.log(f"Gagal menggabungkan '{title}': {e}", "error")
        if merge and merge.get("auto"):
            jobs = [j for j in store.jobs if j.get("project_id") == plan["project_id"]]
            _mark_checked(store, plan["project_id"],
                          _project_latest(jobs) if jobs else time.time())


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
