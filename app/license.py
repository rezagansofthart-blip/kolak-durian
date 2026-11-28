"""Klien lisensi & update: bicara ke server (ninzcreative.my.id). Izin di-cache 1 hari.
Server yang menentukan boleh/tidak; kalau server tak terjangkau, pakai hasil terakhir yang tersimpan."""
import json
import os
import socket
import time
import urllib.parse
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
    # pakai cache tanpa menyentuh server HANYA kalau baru saja dicek online (< 2 menit)
    if not force and ca and (now - ca) < ONLINE_RECHECK and not cached.get("offline"):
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
            store.meta["license"] = state
            store.save_meta()
            return state
    except Exception as e:
        # server tak terjangkau → pakai hasil terakhir, berlaku s/d 1 hari sejak sukses terakhir
        if cached and ca and (now - ca) < LEASE:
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
