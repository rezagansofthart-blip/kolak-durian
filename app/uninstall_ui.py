"""Jendela pilihan data saat uninstall, dengan tampilan Kolak Durian (bukan dialog Windows polos).

Dipanggil oleh uninstaller (installer/kolakdurian.iss) lewat `KolakDurian.exe --uninstall-dialog`.
Server kecil (hanya 127.0.0.1, port acak) menyajikan satu halaman di jendela Chrome mode aplikasi,
lalu pilihan pengguna dikembalikan sebagai kode keluar:

    10 = simpan data, 11 = hapus data lokal, 12 = hapus data lokal + salinan video,
    2  = batalkan uninstall, 3 = jendela tidak bisa dibuka (uninstaller memakai dialog Windows biasa).

Profil Chrome jendela ini dibuat di folder sementara dan dihapus lagi, jadi tidak ada sisa cache.
"""
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CODES = {"keep": 10, "remove": 11, "remove_videos": 12, "cancel": 2}
UNAVAILABLE = 3
TIMEOUT_SEC = 15 * 60

PAGE = """<!doctype html>
<html lang="id"><head><meta charset="utf-8"><title>Uninstall Kolak Durian</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{--canvas:#f2f4ee;--paper:#fdfdf9;--line:#dbe2d6;--ink:#172b22;--muted:#506257;--forest:#174831;
--forest-hover:#103c27;--lime:#d9edaf;--red:#a32f35;--tint:#e6eddf;--font:"Segoe UI Variable","Segoe UI",system-ui,sans-serif}
*{box-sizing:border-box}html,body{margin:0;height:100%}
body{font:14px/1.45 var(--font);color:var(--ink);background:var(--canvas);display:flex;flex-direction:column}
header{display:flex;gap:12px;align-items:center;padding:18px 22px;background:#172c23;color:#fff}
header img{width:38px;height:38px;border-radius:10px}header h1{font-size:17px;margin:0}
header p{margin:2px 0 0;color:#b6c9bc;font-size:12.5px}
main{flex:1;padding:18px 22px 8px;display:flex;flex-direction:column;gap:10px;overflow:auto}
.lead{margin:0 0 4px;color:var(--muted)}
.choice{display:flex;gap:12px;align-items:flex-start;padding:13px 14px;border:1.5px solid var(--line);
border-radius:14px;background:var(--paper);cursor:pointer;transition:border-color .15s,background .15s}
.choice:hover{border-color:#bfcdbd}.choice input{margin:3px 0 0;accent-color:var(--forest);width:17px;height:17px}
.choice b{display:block;font-size:14.5px}.choice span{color:var(--muted);font-size:13px}
.choice.on{border-color:var(--forest);background:var(--tint)}
.choice.danger.on{border-color:var(--red);background:#f7e9e8}.choice.danger input{accent-color:var(--red)}
.badge{display:inline-block;margin-left:6px;padding:1px 8px;border-radius:99px;background:var(--lime);
color:var(--forest);font-size:11px;font-style:normal;font-weight:600;vertical-align:1px}
.extra{display:none;margin:2px 0 0 30px;flex-direction:column;gap:8px}.extra.show{display:flex}
.check{display:flex;gap:9px;align-items:flex-start;font-size:13px;cursor:pointer}
.check input{margin:2px 0 0;accent-color:var(--red);width:16px;height:16px}
.note{margin:4px 0 0;font-size:12.5px;color:var(--muted)}
footer{display:flex;gap:10px;justify-content:flex-end;padding:14px 22px 18px}
button{font:600 14px var(--font);border-radius:11px;padding:10px 18px;cursor:pointer;border:1.5px solid var(--line)}
.ghost{background:var(--paper);color:var(--ink)}.ghost:hover{background:var(--tint)}
.primary{background:var(--forest);border-color:var(--forest);color:#fff}.primary:hover{background:var(--forest-hover)}
.primary.danger{background:var(--red);border-color:var(--red)}
button:disabled{opacity:.45;cursor:not-allowed}
.done{flex:1;display:none;align-items:center;justify-content:center;text-align:center;padding:30px;color:var(--muted)}
</style></head><body>
<header><img src="/icon.png" alt=""><div><h1>Uninstall Kolak Durian</h1>
<p>Pilih apa yang dilakukan dengan data di komputer ini.</p></div></header>
<main id="form">
<p class="lead">Aplikasinya akan dihapus. Bagaimana dengan data Kolak Durian?</p>
<label class="choice on" data-c="keep"><input type="radio" name="c" value="keep" checked>
<div><b>Simpan data <i class="badge">Disarankan</i></b>
<span>Akun Flow tetap login, riwayat project, pengaturan, dan lisensi tetap ada.
Kalau Kolak Durian dipasang lagi, semuanya langsung bisa dipakai.</span></div></label>
<label class="choice danger" data-c="remove"><input type="radio" name="c" value="remove">
<div><b>Hapus semua data</b>
<span>Menghapus akun Flow beserta login-nya, riwayat project, pengaturan, lisensi lokal,
dan video internal dari komputer ini.</span></div></label>
<div class="extra" id="extra">
<label class="check"><input type="checkbox" id="videos"><span>Hapus juga video yang sudah diunduh
(hanya video buatan Kolak Durian di Downloads atau folder unduhan pilihan Anda)</span></label>
<label class="check"><input type="checkbox" id="sure"><span><b>Saya mengerti</b> semua akun Flow harus
ditambahkan dan login ulang kalau Kolak Durian dipasang lagi.</span></label>
</div>
<p class="note">Akun Google dan kredit Flow Anda tidak terpengaruh.</p>
</main>
<div class="done" id="done"><div><b style="color:var(--ink);font-size:15px">Menghapus Kolak Durian…</b><br>
Jendela ini akan tertutup sendiri.</div></div>
<footer id="foot"><button class="ghost" id="cancel" type="button">Batal</button>
<button class="primary" id="go" type="button">Uninstall</button></footer>
<script>
const $=s=>document.querySelector(s), token=__TOKEN__;
function pick(){const c=document.querySelector('input[name=c]:checked').value, rm=c==='remove';
 document.querySelectorAll('.choice').forEach(el=>el.classList.toggle('on',el.dataset.c===c));
 $('#extra').classList.toggle('show',rm);$('#go').classList.toggle('danger',rm);
 $('#go').textContent=rm?'Hapus data & uninstall':'Uninstall';$('#go').disabled=rm&&!$('#sure').checked;}
document.querySelectorAll('input').forEach(i=>i.addEventListener('change',pick));
async function send(choice){$('#form').style.display='none';$('#foot').style.display='none';
 $('#done').style.display='flex';if(choice==='cancel')$('#done').innerHTML='<div>Uninstall dibatalkan.</div>';
 try{await fetch('/choice',{method:'POST',headers:{'Content-Type':'application/json'},
 body:JSON.stringify({token,choice})})}catch(e){}}
$('#cancel').onclick=()=>send('cancel');
$('#go').onclick=()=>{const c=document.querySelector('input[name=c]:checked').value;
 send(c==='keep'?'keep':($('#videos').checked?'remove_videos':'remove'));};
pick();
</script></body></html>"""


def _icon():
    try:
        from app.paths import STATIC_DIR

        return (STATIC_DIR / "icon.png").read_bytes()
    except Exception:
        return b""


def _chrome():
    """chrome.exe yang dipakai Kolak Durian (pengaturan pengguna dulu, lalu lokasi standar)."""
    try:
        from app.chrome import find_chrome

        cfg = {}
        base = os.environ.get("LOCALAPPDATA")
        if base:
            try:
                cfg = json.loads((Path(base) / "KolakDurian" / "config.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                cfg = {}
        return find_chrome(cfg if isinstance(cfg, dict) else {})
    except Exception:
        return None


def serve(open_window, timeout=TIMEOUT_SEC):
    """Jalankan server halaman pilihan. `open_window(url)` membuka jendela dan mengembalikan prosesnya
    (atau None). Mengembalikan kode keluar sesuai CODES / UNAVAILABLE."""
    token = secrets.token_urlsafe(16)
    result = {}
    done = threading.Event()
    shown = threading.Event()   # halaman pilihan benar-benar dibuka jendela
    page = PAGE.replace("__TOKEN__", json.dumps(token)).encode("utf-8")
    icon = _icon()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, body=b"", kind="text/plain"):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/":
                shown.set()
                self._send(200, page, "text/html; charset=utf-8")
            elif self.path == "/icon.png" and icon:
                self._send(200, icon, "image/png")
            else:
                self._send(404)

        def do_POST(self):
            if self.path != "/choice":
                return self._send(404)
            try:
                size = min(int(self.headers.get("Content-Length") or 0), 4096)
                data = json.loads(self.rfile.read(size) or b"{}")
            except (ValueError, OSError):
                return self._send(400)
            if data.get("token") != token or data.get("choice") not in CODES:
                return self._send(403)
            result.setdefault("choice", data["choice"])
            self._send(200, b"ok")
            done.set()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    proc = None
    try:
        proc = open_window(url)
        if proc is None:
            return UNAVAILABLE
        end = time.time() + timeout
        while not done.wait(0.3):
            if proc.poll() is not None:
                # Chrome berhenti sebelum halaman sempat dibuka (gagal start) → dialog Windows biasa sebagai
                # cadangan. Dulu dianggap "Batalkan" sehingga uninstall batal tanpa pilihan.
                if not shown.is_set():
                    return UNAVAILABLE
                return CODES["cancel"]            # jendela ditutup lewat tombol X → batal
            if time.time() > end:
                return CODES["cancel"]
        time.sleep(0.8)                            # beri waktu halaman menampilkan pesan terakhir
        return CODES[result["choice"]]
    finally:
        server.shutdown()
        server.server_close()
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except Exception:
                proc.kill()


def run():
    chrome = _chrome()
    if not chrome:
        return UNAVAILABLE
    profile = Path(tempfile.mkdtemp(prefix="kd-uninstall-"))

    def open_window(url):
        try:
            return subprocess.Popen([
                chrome, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
                "--no-default-browser-check", "--window-size=560,600", "--window-position=380,140",
                "--disable-extensions", "--disable-sync",
            ])
        except OSError:
            return None

    try:
        return serve(open_window)
    finally:
        for _ in range(10):                        # Chrome butuh sebentar untuk melepas filenya
            shutil.rmtree(profile, ignore_errors=True)
            if not profile.exists():
                break
            time.sleep(0.5)
