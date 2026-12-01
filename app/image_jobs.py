"""Eksekusi job gambar mandiri (API /api/image-jobs) di dalam worker.

Job ini BUKAN tahap gambar milik video: tidak punya project_id, tidak
menghasilkan video, dan tidak memakai kredit video. Dipakai pipeline ZIP
Story Creator untuk membuat gambar master/storyboard lebih dulu, lalu
ZIP-nya diimpor seperti biasa.

Antrean, pemilihan akun, dan rotasi tetap milik `worker.py`; modul ini hanya
menjalankan satu job di satu profil yang sudah dikunci slot.
"""
import time

from . import chrome
from .flow import Cancelled, FlowRejected, FlowRunner, ImageLimit, NotLoggedIn

# PNG 1x1 transparan (67 byte) untuk mode demo tanpa Chrome.
_DEMO_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)

# Magic bytes → ekstensi. Jangan percaya nama file dari Flow.
_SUFFIXES = ((b"\x89PNG\r\n\x1a\n", ".png"), (b"\xff\xd8\xff", ".jpg"))


def _sniff_suffix(data):
    for magic, suffix in _SUFFIXES:
        if data.startswith(magic):
            return suffix
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def _stem(value):
    text = "".join(c if c.isalnum() or c in "_-" else "_" for c in str(value or "")).strip("_")
    return text or "gambar"


def _demo(worker, job, prof):
    """Simulasi tanpa Chrome, cerminan mode demo video."""
    jid = job["id"]
    store = worker.store
    started = time.time()
    steps = [
        ("open", f"Membuka Chrome ({prof['name']})", "opening", 0.8),
        ("project", "Membuat project baru", None, 0.6),
        ("settings", "Mengatur mode Gambar, aspek & model", None, 0.6),
        ("prompt", "Mengisi prompt", None, 0.5),
        ("generate", "Flow sedang membuat gambar…", "generating", 2.5),
        ("download", "Mengunduh gambar", "downloading", 0.5),
    ]
    for key, label, status, delay in steps:
        if worker._is_cancelled(jid):
            worker._finish_cancelled(jid)
            return "cancelled"
        store.mark_step(jid, key, label, status)
        time.sleep(delay)
    name = f"imgjob_{jid}_{_stem(job.get('image_name'))}.png"
    path = store.dir / "uploads" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_DEMO_PNG)
    worker._count_image(prof["id"])
    store.update_job(jid, status="done", step="Selesai (demo)", image_file=name,
                     image_size=path.stat().st_size, image_seconds=round(time.time() - started, 1),
                     finished=time.time(), demo=True)
    store.mark_step(jid, "done", "Selesai (demo)")
    store.log(f"[Demo] Gambar selesai ({name}).", "success", jid, prof["name"])
    return "ok"


def run_image_job(worker, job, prof, cfg, slot):
    """Jalankan satu job gambar di satu profil. Kembalikan "ok" | "switch" | "failed" | "cancelled"."""
    if cfg.get("demo_mode"):
        return _demo(worker, job, prof)

    jid = job["id"]
    store = worker.store
    started = time.time()
    sess = None
    keep_open = False
    tmp = None
    try:
        store.mark_step(jid, "open", f"Membuka Chrome ({prof['name']})", "opening")
        store.log(f"Membuka Chrome profil '{prof['name']}' (gambar)", job_id=jid, profile=prof["name"])
        sess = chrome.ChromeSession(cfg, store.profile_dir(prof), store.log, worker.port_for(slot))
        runner = FlowRunner(sess.page, cfg, lambda m, lvl="info": store.log(m, lvl, jid, prof["name"]),
                            lambda: worker._is_cancelled(jid))
        runner.open_flow()

        store.mark_step(jid, "project", "Membuat project baru")
        store.mark_step(jid, "settings", "Mengatur mode Gambar, aspek & model")
        store.mark_step(jid, "prompt", "Mengisi prompt")
        store.mark_step(jid, "generate", "Flow sedang membuat gambar…", "generating")
        store.mark_step(jid, "download", "Mengunduh gambar", "downloading")

        tmp = store.dir / "uploads" / f"imgjob_{jid}.tmp"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        timeout = int(cfg.get("image_timeout_sec", 300))
        runner.generate_image(job["prompt"], [], job.get("orientation") or "portrait", tmp, timeout,
                              model=job.get("image_model"))

        with tmp.open("rb") as fh:
            head = fh.read(12)
        suffix = _sniff_suffix(head)
        if suffix is None:
            raise ValueError("File gambar dari Flow tidak dikenali (bukan PNG/JPG/WEBP).")
        name = f"imgjob_{jid}_{_stem(job.get('image_name'))}{suffix}"
        path = tmp.with_name(name)
        tmp.replace(path)
        tmp = None

        worker._count_image(prof["id"])
        elapsed = round(time.time() - started, 1)
        store.update_job(jid, status="done", step="Selesai", image_file=name,
                         image_size=path.stat().st_size, image_seconds=elapsed,
                         finished=time.time())
        store.mark_step(jid, "done", "Selesai")
        store.log(f"Gambar selesai ({name}, {path.stat().st_size} B, {elapsed} dtk).",
                  "success", jid, prof["name"])
        return "ok"
    except ImageLimit as e:
        store.update_profile(prof["id"], images_day=worker.last_reset_boundary().timestamp(), image_limited=True)
        store.log(f"Batas gambar '{prof['name']}' tercapai → pindah akun. ({e})", "warn", jid, prof["name"])
        return "switch"
    except NotLoggedIn:
        store.update_profile(prof["id"], logged_in=False, last_checked=time.time())
        store.log(f"Akun '{prof['name']}' belum login → dilewati.", "warn", jid, prof["name"])
        return "switch"
    except Cancelled:
        worker._finish_cancelled(jid)
        store.log("Job gambar dibatalkan.", "warn", jid)
        return "cancelled"
    except FlowRejected as e:
        if e.kind in ("unusual", "busy"):
            store.log(f"Gambar ditolak Flow di '{prof['name']}' → pindah akun. ({e.reason})",
                      "warn", jid, prof["name"])
            return "switch"
        store.update_job(jid, status="failed", step="Ditolak Flow", error=e.reason,
                         finished=time.time())
        store.log(f"Gambar gagal: {e.reason}", "error", jid, prof["name"])
        return "failed"
    except Exception as e:
        shot = None
        if sess:
            shot = f"error_{jid}.png"
            try:
                sess.page.screenshot(path=str(store.dir / "screenshots" / shot))
            except Exception:
                shot = None
        store.update_job(jid, status="failed", step="Gagal", error=str(e), finished=time.time(), screenshot=shot)
        store.log(f"Gambar gagal: {e}", "error", jid, prof["name"])
        keep_open = bool(cfg.get("keep_open_on_error")) and not cfg.get("headless", True)
        return "failed"
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        if sess:
            if keep_open:
                sess.detach()
            elif cfg.get("close_chrome_after", True):
                sess.close()
            else:
                sess.detach()
