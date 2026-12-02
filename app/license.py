"""Klien lisensi & update: bicara ke server (ninzcreative.my.id). Izin di-cache 1 hari.
Server yang menentukan boleh/tidak; kalau server tak terjangkau, pakai hasil terakhir yang tersimpan."""
import json
import os
import socket
import time
import urllib.parse
import urllib.error
import urllib.request
import uuid

from .version import APP_VERSION

LEASE = 86400          # cadangan offline: izin terakhir masih berlaku s/d 1 hari kalau server mati
ONLINE_RECHECK = 120   # saat online, cek ulang ke server tiap 2 menit (supaya terminate cepat terbaca)
TIMEOUT = 12

DEFAULT_SERVER = "https://ninzcreative.my.id/kt"


def server_url(cfg):
    return (cfg.get("license_server") or DEFAULT_SERVER).rstrip("/")


def device_id(store):
    """ID unik per komputer, dibuat sekali lalu disimpan."""
    with store.lock:   # thread lisensi & request API bisa membuat ID bersamaan → harus satu ID
        did = store.meta.get("device_id")
        if not did:
            did = uuid.uuid4().hex  # 32 heksadesimal
            store.meta["device_id"] = did
            store.save_meta()
    return did


def device_name(store, cfg):
    return store.meta.get("device_name") or cfg.get("device_name") or socket.gethostname() or "PC"


def _offline_build_test():
    """True saat uji otomatis di mesin build GitHub: jangan daftar ke server lisensi."""
    return os.environ.get("KD_BUILD_TEST") == "1"


def _post(cfg, action, fields):
    if _offline_build_test():
        raise RuntimeError("uji build: server lisensi tidak dihubungi")
    data = urllib.parse.urlencode({"action": action, **fields}).encode()
    req = urllib.request.Request(server_url(cfg) + "/api.php", data=data,
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _cache(store):
    return store.meta.get("license") or {}


def check(cfg, store, force=False):
    """Status izin. Saat online dicek ulang ke server tiap 2 menit supaya terminate cepat terbaca;
    kalau server tak terjangkau, hasil terakhir masih dipakai s/d 1 hari (cadangan offline)."""
    cached = _cache(store)
    now = time.time()
    ca = cached.get("checked_at") or 0
    age = now - ca
    # pakai cache tanpa menyentuh server HANYA kalau baru saja dicek online (< 2 menit). Umur negatif = jam
    # komputer dimundurkan → jangan dipercaya, cek ke server.
    if not force and ca and 0 <= age < ONLINE_RECHECK and not cached.get("offline"):
        return cached
    try:
        resp = _post(cfg, "check", {
            "device_id": device_id(store), "name": device_name(store, cfg), "version": APP_VERSION,
            "license": store.meta.get("license_key", ""),
        })
        if resp.get("ok"):
            state = {
                "checked_at": now,
                "allowed": bool(resp.get("allowed", True)),
                "reason": resp.get("reason", ""),
                "license_required": bool(resp.get("license_required")),
                "update": resp.get("update"),
                "skill": resp.get("skill") if isinstance(resp.get("skill"), dict) else None,
                "skills": _skills(resp),
                "offline": False,
            }
            with store.lock:
                store.meta["license"] = state
                store.save_meta()
            return state
    except Exception as e:
        # server tak terjangkau → pakai hasil terakhir, berlaku s/d 1 hari sejak sukses terakhir
        if cached and ca and 0 <= age < LEASE:
            c = dict(cached); c["offline"] = True
            return c
        # Perangkat yang terakhir DITOLAK server (diputus / wajib lisensi) tetap ditolak walau server tak
        # terjangkau lebih dari 1 hari. Dulu otomatis diizinkan lagi → pemutusan bisa dilewati dengan memblokir server.
        if cached and cached.get("allowed") is False and cached.get("reason") in ("terminated", "license_required"):
            c = dict(cached); c["offline"] = True
            return c
        # belum pernah sukses cek ATAU sudah > 1 hari tanpa server → jangan kunci pengguna baru
        return {"checked_at": 0, "allowed": True, "reason": "", "license_required": False, "update": None, "offline": True, "error": str(e)}
    return cached or {"allowed": True, "reason": "", "license_required": False, "update": None}


def activate(cfg, store, key):
    """Kirim kode lisensi ke server; simpan kalau sah."""
    key = (key or "").strip().upper()
    if not key:
        return {"ok": False, "error": "Masukkan kode lisensi."}
    try:
        resp = _post(cfg, "license", {"device_id": device_id(store), "name": device_name(store, cfg),
                                      "version": APP_VERSION, "license": key})
    except Exception as e:
        return {"ok": False, "error": f"Tidak bisa menghubungi server: {e}"}
    if resp.get("ok"):
        with store.lock:
            store.meta["license_key"] = key
            store.save_meta()
        check(cfg, store, force=True)   # segarkan status
    return resp


SKILL_MAX_BYTES = 20 * 1024 * 1024


SKILL_KINDS = ("story", "affiliate")   # Story Creator, Affiliator TikTok


def _skills(resp):
    """{jenis: info} dari jawaban server. Server lama hanya mengirim `skill` (= Story Creator)."""
    raw = resp.get("skills") if isinstance(resp.get("skills"), dict) else {}
    skills = {kind: raw[kind] for kind in SKILL_KINDS if isinstance(raw.get(kind), dict)}
    if "story" not in skills and isinstance(resp.get("skill"), dict):
        skills["story"] = resp["skill"]
    return skills


def skills_of(state):
    st = state or {}
    skills = st.get("skills") if isinstance(st.get("skills"), dict) else {}
    if not skills and isinstance(st.get("skill"), dict):
        skills = {"story": st["skill"]}
    return skills


def download_skill(cfg, store, dest_dir, kind="story"):
    """Unduh skill (ZIP untuk ChatGPT/Claude/Gemini/Muse.ai) terbaru dari server ke dest_dir.
    Hanya dari server lisensi sendiri; file yang sama persis tidak diunduh dua kali."""
    import re
    from pathlib import Path

    if kind not in SKILL_KINDS:
        raise RuntimeError("Jenis skill tidak dikenal.")
    st = check(cfg, store, force=True)
    skill = skills_of(st).get(kind)
    if st.get("offline"):
        raise RuntimeError("Server tidak bisa dihubungi. Periksa internet lalu coba lagi.")
    if not st.get("allowed", True):
        raise RuntimeError("Perangkat ini belum diizinkan mengunduh skill.")
    if not skill or not skill.get("url"):
        raise RuntimeError("Skill belum tersedia. Hubungi admin.")
    url = str(skill["url"])
    if not url.startswith(server_url(cfg) + "/download.php?"):
        raise RuntimeError("Alamat unduhan skill tidak dikenali.")
    with urllib.request.urlopen(urllib.request.Request(url), timeout=60) as r:
        data = r.read(SKILL_MAX_BYTES + 1)
    if len(data) > SKILL_MAX_BYTES or not data.startswith(b"PK\x03\x04"):
        raise RuntimeError("File skill dari server tidak valid. Hubungi admin.")
    name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(str(skill.get("file") or "skill.zip")).name) or "skill.zip"
    if not name.lower().endswith(".zip"):
        name += ".zip"
    dest = Path(dest_dir) / name
    n = 1
    while dest.exists():
        if dest.read_bytes() == data:
            return dest, skill     # sudah pernah diunduh, isinya sama
        dest = Path(dest_dir) / f"{Path(name).stem} ({n}).zip"
        n += 1
    dest.write_bytes(data)
    return dest, skill


def allowed(cfg, store):
    """True kalau komputer ini boleh generate sekarang."""
    return bool(check(cfg, store).get("allowed", True))


def report(cfg, store, ref, **fields):
    """Kirim laporan aktivitas (prompt/status) ke server, diam-diam. Gagal diabaikan (jangan ganggu generate)."""
    try:
        _post(cfg, "report", {"device_id": device_id(store), "name": device_name(store, cfg),
                             "version": APP_VERSION, "ref": str(ref),
                             **{k: str(v) for k, v in fields.items() if v is not None}})
    except Exception:
        pass


# ------------------------------------------------------------------ log error ke dashboard
LOG_AUTO_GAP = 600       # kirim otomatis paling sering 10 menit sekali
LOG_AUTO_DELAY = 20      # tunggu sebentar setelah error pertama supaya log & screenshot lengkap
LOG_TAIL_BYTES = 200 * 1024
_LOG = {"last": 0.0, "pending": False}
_SKIP_AUTO = ("melanggar kebijakan", "Dibatalkan", "dibatalkan")
_CFG_KEYS = ("demo_mode", "headless", "max_parallel", "default_model", "default_quality", "default_duration_sec",
             "close_chrome_after", "keep_open_on_error", "auto_detect_login", "generation_timeout_sec", "flow_url",
             "send_error_logs", "delete_flow_project", "skip_rejected_accounts",
             "delay_after_upload_sec", "delay_before_generate_sec", "upload_together", "hide_window")
_JOB_KEYS = ("id", "status", "step", "error", "profile_name", "tried_profiles", "mode", "model", "model_used",
             "orientation", "quality", "resolution", "duration", "images", "project_title", "scene_id", "source",
             "demo", "created", "started", "finished", "video_file", "screenshot", "slot", "busy_tries")


def _mask_email(v):
    if not isinstance(v, str) or "@" not in v:
        return v
    user, _, dom = v.partition("@")
    return (user[:2] + "***@" + dom) if user else v


def build_log(cfg, store, reason=""):
    """Kumpulkan bahan diagnosa: info aplikasi, akun (email disamarkan), job terakhir, log terakhir, ekor app.log."""
    import platform

    info = {"version": APP_VERSION, "reason": reason, "time": time.strftime("%Y-%m-%d %H:%M:%S %z"),
            "device": device_name(store, cfg), "os": platform.platform(), "python": platform.python_version(),
            "config": {k: cfg.get(k) for k in _CFG_KEYS if k in cfg},
            "custom_flow_ui": sorted((cfg.get("flow_ui") or {}).keys())}
    with store.lock:
        profiles = [{k: (_mask_email(p.get(k)) if k == "email" else p.get(k))
                     for k in ("name", "enabled", "logged_in", "credits", "depleted", "email", "reset_at",
                               "last_checked", "videos_made", "status")} for p in store.profiles]
        jobs = sorted(store.jobs, key=lambda j: j.get("created") or 0, reverse=True)[:40]
        jobs = [{**{k: j.get(k) for k in _JOB_KEYS if k in j},
                 **({"prompt_awal": (j.get("prompt") or "")[:300]} if j.get("status") == "failed" else {})}
                for j in jobs]
        logs = list(store.logs[-300:])
    tail = ""
    try:
        f = store.dir / "app.log"
        with open(f, "rb") as fh:
            size = fh.seek(0, 2)
            fh.seek(max(0, size - LOG_TAIL_BYTES))
            tail = fh.read().decode("utf-8", "replace")
    except OSError:
        pass
    return {"info": info, "akun": profiles, "job_terakhir": jobs, "log_terakhir": logs, "app_log": tail}


def _latest_shot(store, within=1800):
    try:
        shots = [p for p in (store.dir / "screenshots").glob("*.png")
                 if time.time() - p.stat().st_mtime < within and p.stat().st_size < 1_500_000]
        return max(shots, key=lambda p: p.stat().st_mtime) if shots else None
    except OSError:
        return None


def send_log(cfg, store, reason=""):
    """Kirim log ke dashboard admin. Mengembalikan {ok, error?}."""
    import base64
    import gzip

    if _offline_build_test():
        return {"ok": False, "error": "Server tidak dihubungi di mode uji."}
    try:
        check(cfg, store)  # pastikan PC ini sudah terdaftar di server
    except Exception:
        pass
    body = json.dumps(build_log(cfg, store, reason), ensure_ascii=False, default=str).encode("utf-8")
    fields = {"device_id": device_id(store), "name": device_name(store, cfg), "version": APP_VERSION,
              "reason": reason[:300], "data": base64.b64encode(gzip.compress(body, 6)).decode()}
    shot = _latest_shot(store)
    if shot:
        fields["shot"] = base64.b64encode(shot.read_bytes()).decode()
    try:
        data = urllib.parse.urlencode({"action": "log", **fields}).encode()
        req = urllib.request.Request(server_url(cfg) + "/api.php", data=data,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                res = json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            res = json.loads(e.read().decode("utf-8", "replace") or "{}")
    except Exception as e:
        return {"ok": False, "error": f"Server tidak bisa dihubungi ({e})."}
    if res.get("ok"):
        _LOG["last"] = time.time()
    return {"ok": bool(res.get("ok")), "error": res.get("error") or ""}


def schedule_error_log(get_cfg, store, reason):
    """Dipanggil saat ada log level error: kirim otomatis (sekali per 10 menit) kalau diizinkan."""
    import threading

    cfg = get_cfg()
    if not cfg.get("send_error_logs", True) or cfg.get("demo_mode") or _offline_build_test():
        return
    if any(s in reason for s in _SKIP_AUTO) or _LOG["pending"] or time.time() - _LOG["last"] < LOG_AUTO_GAP:
        return
    _LOG["pending"] = True

    def run():
        try:
            time.sleep(LOG_AUTO_DELAY)
            send_log(get_cfg(), store, reason)
            _LOG["last"] = max(_LOG["last"], time.time())  # walau gagal, jangan coba terus-terusan
        finally:
            _LOG["pending"] = False

    threading.Thread(target=run, daemon=True).start()
