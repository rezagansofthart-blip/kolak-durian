"""Susun konteks teks dan gambar untuk revisi prompt scene."""
import base64
import json
import subprocess


class AIError(ValueError):
    pass


INSTRUCTIONS = (
    "Revisi satu prompt pembuatan video sesuai instruksi pengguna. Pertahankan format, bahasa, "
    "karakter, lokasi, urutan dan dialog persis. Perbaiki konflik yang terlihat di prompt. "
    "Jika alasan menyinggung kebijakan, sesuaikan isi adegan agar patuh. "
    "Berikan prompt lengkap yang siap ditinjau dalam satu blok teks."
)


def revision_request(job, prompt, instruction):
    settings = {key: job[key] for key in ("scene_id", "model", "mode", "orientation", "duration") if job.get(key)}
    if job.get("expected_dialogue"):
        settings["dialog_persis"] = json.dumps(job["expected_dialogue"], ensure_ascii=False)[:8000]
    flow_error = str(job.get("error") or "Tidak tersedia").splitlines()[0][:1000]
    return (
        f"{INSTRUCTIONS}\n\n"
        f"Konteks scene\n{json.dumps(settings, ensure_ascii=False)}\n\n"
        f"Pesan Flow\n{flow_error}\n\n"
        f"Instruksi pengguna\n{instruction or 'Rapikan prompt dan pertahankan isi adegan.'}\n\n"
        f"Prompt scene\n{prompt}"
    )


def scene_reference_names(job):
    attached = job.get("images")
    names = [name for name in attached if isinstance(name, str) and name] if isinstance(attached, list) else []
    storyboard = job.get("storyboard_image")
    if isinstance(storyboard, str) and storyboard:
        names.append(storyboard)
    return list(dict.fromkeys(names))


def prepare_reference_images(job, uploads, ffmpeg):
    names = scene_reference_names(job)
    if not names:
        raise AIError("Scene ini belum memiliki gambar referensi.")
    if not ffmpeg:
        raise AIError("Gambar referensi tidak dapat diproses karena FFmpeg tidak tersedia.")
    if len(names) > 4:
        raise AIError("Scene ini memiliki lebih dari empat gambar referensi.")
    root = uploads.resolve()
    images = []
    for index, name in enumerate(names, 1):
        file = (root / name).resolve()
        if file.parent != root or file.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"} or not file.is_file():
            raise AIError(f"Gambar referensi {index} tidak tersedia di folder proyek.")
        try:
            image = subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-protocol_whitelist", "file,pipe", "-i", str(file),
                 "-frames:v", "1", "-vf", "scale=w='min(1536,iw)':h='min(1536,ih)':force_original_aspect_ratio=decrease",
                 "-map_metadata", "-1", "-c:v", "mjpeg", "-q:v", "4", "-threads", "1", "-f", "image2pipe", "pipe:1"],
                capture_output=True, check=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).stdout
        except (subprocess.SubprocessError, OSError):
            raise AIError(f"Gambar referensi {index} tidak dapat dibaca.") from None
        if not image.startswith(b"\xff\xd8") or len(image) > 2_500_000:
            raise AIError(f"Gambar referensi {index} tidak dapat disiapkan untuk AI.")
        label = "Storyboard scene" if name == job.get("storyboard_image") else f"Gambar referensi {index}"
        if not job.get("storyboard_image") and job.get("source") == "zip":
            label = "Storyboard scene" if index == len(names) else "Referensi utama proyek"
        images.append((label, base64.b64encode(image).decode("ascii")))
    return images
