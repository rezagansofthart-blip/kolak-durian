<?php
// Halaman admin & login dashboard (hanya Anda). Desain gelap, bersih, sederhana.
require __DIR__ . '/lib.php';
session_start();
$cfg = load_json('config', []);
if (empty($cfg['admin_hash'])) { header('Location: setup.php'); exit; }

$msg = ''; $msgType = 'ok';
if (($_POST['do'] ?? '') === 'login') {
    if (password_verify((string)($_POST['password'] ?? ''), $cfg['admin_hash'])) { $_SESSION['kt_admin'] = true; header('Location: admin.php'); exit; }
    else { $msg = 'Password salah.'; $msgType = 'err'; }
}
if (($_GET['logout'] ?? '') === '1') { session_destroy(); header('Location: admin.php'); exit; }

// ---- Lupa password: kirim OTP ke email ----
if (($_POST['do'] ?? '') === 'forgot') {
    $email = trim((string)($cfg['admin_email'] ?? ''));
    if ($email === '') { $msg = 'Email pemulihan belum diatur di dashboard.'; $msgType='err'; }
    else {
        $otp = str_pad((string)random_int(0, 999999), 6, '0', STR_PAD_LEFT);
        $cfg['otp'] = ['hash' => password_hash($otp, PASSWORD_DEFAULT), 'expires' => time() + 600, 'tries' => 0];
        save_json('config', $cfg);
        $body = "Kode OTP untuk reset password dashboard Kolak Durian:\n\n$otp\n\nBerlaku 10 menit. Abaikan email ini jika bukan Anda yang meminta.";
        $headers = "From: Kolak Durian <noreply@" . ($_SERVER['HTTP_HOST'] ?? 'localhost') . ">\r\nContent-Type: text/plain; charset=utf-8";
        @mail($email, "Kode OTP dashboard Kolak Durian", $body, $headers);
        $masked = preg_replace('/(^.).*(@.*$)/', '$1***$2', $email);
        $msg = "OTP dikirim ke $masked. Cek inbox/spam."; $forgotStage = 'otp';
    }
}
if (($_POST['do'] ?? '') === 'reset_password') {
    $otp = trim((string)($_POST['otp'] ?? '')); $np = (string)($_POST['new_password'] ?? '');
    $o = $cfg['otp'] ?? null;
    if (!$o || time() > ($o['expires'] ?? 0)) { $msg = 'OTP tidak ada atau kedaluwarsa. Minta ulang.'; $msgType='err'; $forgotStage='request'; }
    elseif (($o['tries'] ?? 0) >= 5) { $msg = 'Terlalu banyak percobaan. Minta OTP baru.'; $msgType='err'; $forgotStage='request'; }
    elseif (strlen($np) < 6) { $msg = 'Password baru minimal 6 karakter.'; $msgType='err'; $forgotStage='otp'; }
    elseif (!password_verify($otp, $o['hash'])) {
        $cfg['otp']['tries'] = ($o['tries'] ?? 0) + 1; save_json('config', $cfg);
        $msg = 'OTP salah.'; $msgType='err'; $forgotStage='otp';
    } else {
        $cfg['admin_hash'] = password_hash($np, PASSWORD_DEFAULT); unset($cfg['otp']); save_json('config', $cfg);
        $msg = 'Password berhasil diganti. Silakan login.'; $msgType='ok';
    }
}
$auth = !empty($_SESSION['kt_admin']);

if ($auth && $_SERVER['REQUEST_METHOD'] === 'POST') {
    $do = $_POST['do'] ?? '';
    $s = settings(); $devices = load_json('devices', []); $licenses = load_json('licenses', []);
    // POST terlalu besar: saat melebihi post_max_size, PHP mengosongkan $_POST & $_FILES → tak ada handler jalan (gagal diam-diam)
    if ($do === '' && empty($_FILES) && (int)($_SERVER['CONTENT_LENGTH'] ?? 0) > 1000) {
        $msg = 'File terlalu besar diunggah lewat dashboard (batas server '.ini_get('post_max_size').'). Untuk installer besar, pakai cara File Manager di bawah.';
        $msgType = 'err';
    }
    if ($do === 'set_email') { $cfg['admin_email'] = trim((string)($_POST['admin_email'] ?? '')); save_json('config', $cfg); $msg = 'Email pemulihan disimpan.'; }
    if ($do === 'change_password') {
        if (!password_verify((string)($_POST['current'] ?? ''), $cfg['admin_hash'])) { $msg='Password lama salah.'; $msgType='err'; }
        elseif (strlen((string)($_POST['new_password'] ?? '')) < 6) { $msg='Password baru minimal 6 karakter.'; $msgType='err'; }
        else { $cfg['admin_hash'] = password_hash((string)$_POST['new_password'], PASSWORD_DEFAULT); save_json('config', $cfg); $msg='Password berhasil diganti.'; }
    }
    if ($do === 'clear_reports') {
        $reports = load_json('reports', []);
        $id = $_POST['id'] ?? '';
        if ($id === 'all') { $reports = []; } elseif (isset($reports[$id])) { unset($reports[$id]); }
        save_json('reports', $reports); $msg = 'Riwayat prompt dihapus.';
    }
    if ($do === 'set_retention') { $s['report_retention_days'] = max(1, (int)($_POST['report_retention_days'] ?? 30)); save_settings($s); $msg = 'Retensi riwayat disimpan.'; }
    if ($do === 'set_mode') { $m=$_POST['mode']??'off'; if(in_array($m,['off','all','per_device'],true)){ $s['license_mode']=$m; $s['license_required']=($m==='all'); save_settings($s); $msg='Mode lisensi diubah.'; } }
    if ($do === 'upload_installer' && !empty($_FILES['installer']['tmp_name'])) {
        $f = $_FILES['installer'];
        if ($f['error'] !== UPLOAD_ERR_OK) { $msg='Upload gagal (mungkin file terlalu besar untuk server). Error '.$f['error']; $msgType='err'; }
        elseif (strtolower(pathinfo($f['name'], PATHINFO_EXTENSION)) !== 'exe') { $msg='File harus .exe'; $msgType='err'; }
        else {
            $dir = __DIR__ . '/dl/' . ($s['dl_token'] ?: 'x');
            @mkdir($dir, 0755, true);
            foreach (glob($dir.'/*.exe') as $old) @unlink($old); // simpan installer terbaru saja (hemat disk)
            $name = preg_replace('/[^A-Za-z0-9._-]/','_', basename($f['name']));
            if (move_uploaded_file($f['tmp_name'], $dir.'/'.$name)) {
                $s['installer_file'] = $name;
                if (preg_match('/(\d+\.\d+\.\d+)/', $name, $mm)) $s['latest_version'] = $mm[1];
                if (!empty($_POST['changelog'])) $s['changelog'] = substr((string)$_POST['changelog'],0,2000);
                save_settings($s); $sz = round((filesize($dir.'/'.$name) ?: 0)/1048576, 1);
                $msg = '✅ Installer berhasil diunggah: '.$name.' ('.$sz.' MB, versi '.$s['latest_version'].'). Sudah jadi update untuk semua PC.';
            } else { $msg='Gagal menyimpan file.'; $msgType='err'; }
        }
    }
    if ($do === 'set_update') { $s['latest_version'] = preg_replace('/[^0-9.]/','',$_POST['latest_version']??''); $s['min_version'] = preg_replace('/[^0-9.]/','',$_POST['min_version']??''); $s['changelog'] = substr((string)($_POST['changelog']??''),0,2000); save_settings($s); $msg='Info update disimpan.'; }
    if ($do === 'device') { $id=$_POST['id']??''; $act=$_POST['act']??''; if(isset($devices[$id])){ if($act==='terminate')$devices[$id]['terminated']=true; if($act==='activate')$devices[$id]['terminated']=false; if($act==='delete')unset($devices[$id]); if($act==='req_on')$devices[$id]['require_license']=true; if($act==='req_off')$devices[$id]['require_license']=false; save_json('devices',$devices); $msg=($act==='delete')?'Perangkat dihapus.':'Perangkat diperbarui.'; } }
    if ($do === 'new_license') { $max=max(1,(int)($_POST['max_devices']??1)); $note=substr((string)($_POST['note']??''),0,80); $key='KT-'.strtoupper(bin2hex(random_bytes(2))).'-'.strtoupper(bin2hex(random_bytes(2))); $licenses[$key]=['created'=>time(),'disabled'=>false,'max_devices'=>$max,'devices'=>[],'note'=>$note]; save_json('licenses',$licenses); $msg='Kode dibuat: '.$key; }
    if ($do === 'license') { $key=$_POST['key']??''; $act=$_POST['act']??''; if(isset($licenses[$key])){ if($act==='disable')$licenses[$key]['disabled']=true; if($act==='enable')$licenses[$key]['disabled']=false; if($act==='delete')unset($licenses[$key]); save_json('licenses',$licenses); $msg='Kode diperbarui.'; } }
}
function h($v){ return htmlspecialchars((string)$v, ENT_QUOTES); }
function dt($t){ return $t?date('d/m/Y H:i',$t):'-'; }
function ago($t){ if(!$t)return '-'; $d=time()-$t; if($d<60)return 'baru saja'; if($d<3600)return floor($d/60).' mnt lalu'; if($d<86400)return floor($d/3600).' jam lalu'; return floor($d/86400).' hari lalu'; }
$forgotStage = $forgotStage ?? ((($_GET['forgot'] ?? '') === '1') ? 'request' : null);
?><!doctype html><html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Kolak Durian · Admin</title>
<link rel="icon" type="image/png" href="favicon.png?v=2"><link rel="shortcut icon" href="favicon.png?v=2"><link rel="apple-touch-icon" href="apple-touch-icon.png?v=2"><meta name="theme-color" content="#16181d">
<style>
/* Kolak Durian Admin: gula aren, santan, durian, pandan. Huruf dibawa sendiri (fonts/OFL.txt). */
@font-face{font-family:"Plus Jakarta Sans";src:url("fonts/PlusJakartaSans.woff2") format("woff2");font-weight:200 800;font-display:swap}
:root{--bg:#16181d;--bg2:#1a1d22;--card:#1f2228;--card2:#262a31;--line:#2f343c;--line2:#3c424c;--text:#e8eaee;--mut:#9aa1ad;--dim:#6b7280;
  --gold:#3b82f6;--grad:#3b82f6;--ink:#ffffff;--pandan:#34d399;--red:#f87171;
  --sans:"Plus Jakarta Sans","Segoe UI",system-ui,sans-serif;--serif:"Plus Jakarta Sans","Segoe UI",system-ui,sans-serif}
*{box-sizing:border-box}html,body{margin:0}
body{background:radial-gradient(1000px 560px at 85% -12%,rgba(59,130,246,.07),transparent 62%),var(--bg);color:var(--text);font-family:var(--sans);font-size:14px;min-height:100vh;font-variant-numeric:tabular-nums;-webkit-font-smoothing:antialiased}
a{color:inherit}.mut{color:var(--mut)}.mono{font-family:var(--sans);letter-spacing:.01em}
:focus-visible{outline:2px solid var(--gold);outline-offset:2px}
.brand{display:flex;align-items:center;gap:11px}
.logo{width:40px;height:40px;border-radius:12px;background:#3b82f6;display:grid;place-items:center;box-shadow:inset 0 0 0 1px rgba(59,130,246,.22)}
.logo svg{width:30px;height:30px}
.logo .lg-body{fill:#ffffff;stroke:#3b82f6;stroke-width:.7;stroke-linejoin:round}
.logo .lg-seam{fill:none;stroke:#3b82f6;stroke-width:1.25;stroke-linecap:round}
.logo .lg-stem{fill:none;stroke:#dbeafe;stroke-width:2.3;stroke-linecap:round}
.logo .lg-leaf{fill:#ffffff}
.brand b{font-family:var(--sans);font-size:16px;font-weight:700}.brand span{display:block;font-size:11.5px;color:var(--mut);margin-top:1px}
/* login */
.login-wrap{min-height:100vh;display:grid;place-items:center;padding:24px}
.login{width:100%;max-width:380px;background:var(--card);border:1px solid var(--line);border-radius:22px;padding:32px 28px;box-shadow:0 30px 80px rgba(0,0,0,.45)}
.login .brand{justify-content:center;margin-bottom:8px}
.login h1{font-family:var(--sans);font-weight:700;text-align:center;font-size:24px;margin:16px 0 6px}
.login p.sub{text-align:center;color:var(--mut);margin:0 0 22px;font-size:13px;line-height:1.5}
.field{position:relative;margin-bottom:14px}
.field input{width:100%;background:var(--bg2);border:1px solid var(--line2);color:var(--text);border-radius:12px;padding:13px 14px;font-size:14px;font-family:inherit;outline:none;transition:.15s}
.field input:focus{border-color:var(--gold);box-shadow:0 0 0 3px rgba(59,130,246,.15)}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;border:1px solid transparent;border-radius:11px;padding:12px 16px;color:var(--text);cursor:pointer;font-weight:600;font-size:14px;font-family:inherit;transition:.15s;text-decoration:none}
.btn.p{width:100%;background:var(--grad);color:var(--ink);font-weight:700}.btn.p:hover{filter:brightness(1.05)}
.btn.sm{padding:7px 12px;font-size:12.5px;font-weight:600;border-radius:9px;background:var(--card2);border-color:var(--line2)}
.btn.sm:hover{border-color:#4b5563}
.btn.d{background:rgba(248,113,113,.12);border-color:rgba(248,113,113,.35);color:#fca5a5}
.btn.g{background:rgba(52,211,153,.12);border-color:rgba(52,211,153,.35);color:#a7f3d0}
.btn.ghost{background:var(--bg2);border-color:var(--line2)}
.alert{border-radius:12px;padding:11px 13px;font-size:13px;margin-bottom:16px;border:1px solid;line-height:1.5}
.alert.ok{background:rgba(52,211,153,.09);border-color:rgba(52,211,153,.3);color:#a7f3d0}
.alert.err{background:rgba(248,113,113,.09);border-color:rgba(248,113,113,.32);color:#fca5a5}
.alert.info{background:rgba(59,130,246,.07);border-color:rgba(59,130,246,.3);color:var(--text)}
/* dashboard */
.top{position:sticky;top:0;z-index:5;backdrop-filter:blur(12px);background:rgba(22,24,29,.8);border-bottom:1px solid var(--line);padding:14px 24px;display:flex;align-items:center;justify-content:space-between}
.wrap{max-width:1040px;margin:0 auto;padding:24px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}@media(max-width:720px){.grid{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:20px 22px}
.card h2{font-family:var(--sans);font-weight:700;font-size:16px;margin:0 0 4px;display:flex;align-items:baseline;gap:8px}
.card .hint{color:var(--mut);font-size:12.5px;margin:0 0 14px;line-height:1.55}
.span2{grid-column:1/-1}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:10px 8px;border-bottom:1px solid var(--line);font-size:13px;vertical-align:middle}
tr:last-child td{border-bottom:0}
th{color:var(--mut);font-weight:600;font-size:12px}
.pill{display:inline-block;padding:3px 10px;border-radius:20px;font-size:11.5px;font-weight:600}
.pill.on{background:rgba(52,211,153,.14);color:var(--pandan)}.pill.off{background:rgba(248,113,113,.14);color:#fca5a5}
.toggle{display:inline-flex;align-items:center;gap:12px}
.sw{width:48px;height:27px;border-radius:20px;background:var(--line2);position:relative;transition:.2s;border:0;cursor:pointer;flex-shrink:0}
.sw.act{background:var(--grad)}.sw i{position:absolute;top:3px;left:3px;width:21px;height:21px;border-radius:50%;background:var(--text);transition:.2s}.sw.act i{left:24px;background:#ffffff}
.sw.sw-sm{width:40px;height:23px}.sw.sw-sm i{width:17px;height:17px}.sw.sw-sm.act i{left:20px}
.segmode{display:flex;gap:8px}.segbtn{width:100%;border:1px solid var(--line2);background:var(--bg2);color:var(--mut);border-radius:11px;padding:10px;cursor:pointer;font-family:inherit;font-weight:600;font-size:13px}
.segbtn.on{background:var(--grad);color:var(--ink);border-color:transparent;font-weight:700}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end}.col{display:flex;flex-direction:column;gap:5px}
label.lab{font-size:12px;color:var(--mut);font-weight:600}
input.inp,textarea.inp{background:var(--bg2);border:1px solid var(--line2);color:var(--text);border-radius:10px;padding:9px 11px;font-size:13px;font-family:inherit;outline:none;color-scheme:dark}
input.inp:focus,textarea.inp:focus{border-color:var(--gold)}
input[type=file].inp::file-selector-button{background:var(--card2);color:var(--text);border:1px solid var(--line2);border-radius:8px;padding:5px 10px;margin-right:10px;font-family:inherit;cursor:pointer}
.kbd{background:var(--bg2);border:1px solid var(--line2);padding:2px 7px;border-radius:6px;font-size:12px}
.foot{text-align:center;color:var(--dim);font-size:12px;padding:24px}
.foot .heart{color:#f87171}
.rep-tools{display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between;margin:0 0 14px;padding:10px 12px;background:var(--bg2);border:1px solid var(--line);border-radius:12px}
.rep-ret{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--mut)}
.rep-ret label{color:var(--text);font-weight:600}
.rep-ret input.inp{width:72px;padding:7px 10px;text-align:center}
.rep-list{max-height:760px;overflow:auto}
.rep{border-top:1px solid var(--line);padding:12px 14px;display:flex;flex-direction:column;gap:8px}
.rep-meta{display:flex;flex-wrap:wrap;gap:10px;align-items:center;font-size:12px}
.rep-len{margin-left:auto}
.rep-det{display:flex;flex-wrap:wrap;gap:6px}
.rep-det span{font-size:12px;color:var(--mut);background:var(--bg2);border:1px solid var(--line);border-radius:8px;padding:3px 8px}
.rep-det b{color:var(--text);font-weight:600}
.rep-text{margin:0;white-space:pre-wrap;word-break:break-word;font-family:var(--sans);font-size:13px;line-height:1.65;color:var(--text);background:var(--bg2);border:1px solid var(--line);border-radius:10px;padding:12px 14px;max-height:340px;overflow:auto}
.rep-foot{display:flex;justify-content:space-between;align-items:center;gap:10px;font-size:12px}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
</style></head><body>
<?php if (!$auth): ?>
  <div class="login-wrap"><div class="login">
    <div class="brand"><div class="logo" aria-hidden="true"><svg viewBox="0 0 32 32"><path class="lg-body" d="M25.32 12.74 L24.63 14.45 L26.38 15.33 L25.19 16.80 L26.60 18.09 L25.00 19.19 L25.95 20.79 L24.09 21.44 L24.50 23.22 L22.52 23.36 L22.37 25.18 L20.42 24.80 L19.71 26.50 L17.96 25.64 L16.76 27.09 L15.34 25.81 L13.74 26.90 L12.78 25.30 L10.91 25.93 L10.48 24.15 L8.49 24.27 L8.63 22.45 L6.68 22.06 L7.37 20.35 L5.62 19.47 L6.81 18.00 L5.40 16.71 L7.00 15.61 L6.05 14.01 L7.91 13.36 L7.50 11.58 L9.48 11.44 L9.63 9.62 L11.58 10.00 L12.29 8.30 L14.04 9.16 L15.24 7.71 L16.66 8.99 L18.26 7.90 L19.22 9.50 L21.09 8.87 L21.52 10.65 L23.51 10.53 L23.37 12.35 Z"/><path class="lg-seam" d="M13.2 10.5c-2.4 4.6-2.4 9.8 0 14.4M18.8 10.5c2.4 4.6 2.4 9.8 0 14.4"/><path class="lg-stem" d="M16 9.6V5.4"/><path class="lg-leaf" d="M16.6 6.6l5.4-2.2-1.8 4.3z"/></svg></div><div><b>Kolak Durian</b><span>Dashboard admin</span></div></div>
    <?php if($forgotStage==='request'): ?>
      <h1>Lupa password</h1><p class="sub">Kami kirim kode OTP ke email pemulihan Anda.</p>
      <?php if($msg):?><div class="alert <?=$msgType?>"><?=h($msg)?></div><?php endif;?>
      <form method="post"><input type="hidden" name="do" value="forgot">
        <button class="btn p" type="submit">Kirim OTP ke email</button>
      </form>
      <p style="text-align:center;margin-top:14px"><a href="admin.php" style="color:var(--mut);font-size:13px">← Kembali ke login</a></p>
    <?php elseif($forgotStage==='otp'): ?>
      <h1>Masukkan OTP</h1><p class="sub">Cek inbox/spam email Anda, lalu buat password baru.</p>
      <?php if($msg):?><div class="alert <?=$msgType?>"><?=h($msg)?></div><?php endif;?>
      <form method="post"><input type="hidden" name="do" value="reset_password">
        <div class="field"><input name="otp" placeholder="Kode OTP (6 angka)" inputmode="numeric" autofocus></div>
        <div class="field"><input type="password" name="new_password" placeholder="Password baru (min. 6)"></div>
        <button class="btn p" type="submit">Simpan password baru</button>
      </form>
      <p style="text-align:center;margin-top:14px"><a href="?forgot=1" style="color:var(--mut);font-size:13px">Minta OTP lagi</a> · <a href="admin.php" style="color:var(--mut);font-size:13px">Login</a></p>
    <?php else: ?>
      <h1>Masuk ke dashboard</h1><p class="sub">Masuk untuk mengelola lisensi, perangkat & update.</p>
      <?php if($msg):?><div class="alert <?=$msgType?>"><?=h($msg)?></div><?php endif;?>
      <form method="post"><input type="hidden" name="do" value="login">
        <div class="field"><input type="password" name="password" placeholder="Password admin" autofocus></div>
        <button class="btn p" type="submit">Masuk</button>
      </form>
      <p style="text-align:center;margin-top:14px"><a href="?forgot=1" style="color:var(--mut);font-size:13px">Lupa password?</a></p>
    <?php endif; ?>
  </div></div>
<?php else:
  $s=settings(); $devices=load_json('devices',[]); $licenses=load_json('licenses',[]); uasort($devices,fn($a,$b)=>($b['last_seen']??0)<=>($a['last_seen']??0));
  $active=count(array_filter($devices,fn($d)=>empty($d['terminated'])));
  installer_prune($s); $inst=installer_info($s); $latestVer=$inst['version'] ?? ($s['latest_version'] ?: '0.0.0');
?>
  <div class="top">
    <div class="brand"><div class="logo" aria-hidden="true"><svg viewBox="0 0 32 32"><path class="lg-body" d="M25.32 12.74 L24.63 14.45 L26.38 15.33 L25.19 16.80 L26.60 18.09 L25.00 19.19 L25.95 20.79 L24.09 21.44 L24.50 23.22 L22.52 23.36 L22.37 25.18 L20.42 24.80 L19.71 26.50 L17.96 25.64 L16.76 27.09 L15.34 25.81 L13.74 26.90 L12.78 25.30 L10.91 25.93 L10.48 24.15 L8.49 24.27 L8.63 22.45 L6.68 22.06 L7.37 20.35 L5.62 19.47 L6.81 18.00 L5.40 16.71 L7.00 15.61 L6.05 14.01 L7.91 13.36 L7.50 11.58 L9.48 11.44 L9.63 9.62 L11.58 10.00 L12.29 8.30 L14.04 9.16 L15.24 7.71 L16.66 8.99 L18.26 7.90 L19.22 9.50 L21.09 8.87 L21.52 10.65 L23.51 10.53 L23.37 12.35 Z"/><path class="lg-seam" d="M13.2 10.5c-2.4 4.6-2.4 9.8 0 14.4M18.8 10.5c2.4 4.6 2.4 9.8 0 14.4"/><path class="lg-stem" d="M16 9.6V5.4"/><path class="lg-leaf" d="M16.6 6.6l5.4-2.2-1.8 4.3z"/></svg></div><div><b>Kolak Durian</b><span>Dashboard admin · ninzcreative.my.id</span></div></div>
    <a class="btn sm" href="?logout=1">Keluar</a>
  </div>
  <div class="wrap">
    <?php if($msg):?><div class="alert <?=$msgType?>"><?=h($msg)?></div><?php endif;?>
    <div class="grid">
      <?php $mode=$s['license_mode'] ?? (!empty($s['license_required'])?'all':'off'); ?>
      <div class="card"><h2>Mode lisensi</h2><p class="hint"><b>Mati</b>: tak ada yang butuh kode. <b>Semua</b>: semua PC butuh kode. <b>Per-perangkat</b>: hanya PC yang Anda tandai di tabel bawah.</p>
        <div class="segmode">
          <?php foreach(['off'=>'Mati','all'=>'Semua','per_device'=>'Per-perangkat'] as $mk=>$ml):?>
            <form method="post" style="flex:1"><input type="hidden" name="do" value="set_mode"><input type="hidden" name="mode" value="<?=$mk?>">
              <button class="segbtn <?=$mode===$mk?'on':''?>" type="submit"><?=$ml?></button></form>
          <?php endforeach;?>
        </div>
      </div>
      <div class="card"><h2>Ringkasan</h2><p class="hint">Status sistem saat ini.</p>
        <div style="display:flex;gap:26px"><div><div style="font-size:24px;font-weight:800"><?=$active?></div><div class="mut" style="font-size:12px">perangkat aktif</div></div>
        <div><div style="font-size:24px;font-weight:800"><?=count($licenses)?></div><div class="mut" style="font-size:12px">kode lisensi</div></div>
        <div><div style="font-size:24px;font-weight:800">v<?=h($latestVer)?></div><div class="mut" style="font-size:12px">versi terbaru</div></div></div>
      </div>
      <div class="card span2"><h2>Update & installer</h2>
        <?php if($inst): ?>
          <div class="alert ok" style="margin:0 0 12px">✅ Installer aktif: <b><?=h($inst['file'])?></b> · <b>v<?=h($inst['version'])?></b> · <?=round($inst['size']/1048576,1)?> MB · diunggah <?=dt($inst['mtime'])?>. Jadi link download & auto-update untuk semua PC.</div>
        <?php else: ?>
          <div class="alert err" style="margin:0 0 12px">⚠️ Belum ada installer di server. Teman-teman belum bisa auto-update sampai file .exe terpasang (lihat cara di bawah).</div>
        <?php endif; ?>
        <div class="alert info" style="margin:0 0 14px">
          <b>📁 Unggah lewat form gagal? Pakai File Manager (tanpa batas ukuran):</b><br>
          1. cPanel → File Manager → buka folder <span class="kbd">public_html/kt/dl/<?=h($s['dl_token'] ?: 'x')?></span><br>
          2. <b>Upload</b> file <span class="kbd">KolakDurian-Setup-x.x.x.exe</span> ke situ (nama harus ada nomor versi)<br>
          3. Selesai — server otomatis mendeteksi file terbaru, jadikan versi terbaru, dan buang file lama. Refresh halaman ini untuk lihat statusnya.
        </div>
        <form method="post" enctype="multipart/form-data" style="margin-bottom:14px">
          <input type="hidden" name="do" value="upload_installer">
          <div class="row">
            <div class="col" style="flex:1;min-width:240px"><label class="lab">Pilih installer (.exe) — versi dibaca dari nama file</label><input class="inp" type="file" name="installer" accept=".exe" required></div>
            <div class="col" style="flex:1;min-width:200px"><label class="lab">Catatan perubahan (opsional)</label><input class="inp" name="changelog" placeholder="mis. perbaikan unduh 360p"></div>
            <button class="btn p" style="width:auto" type="submit">⬆ Unggah installer</button>
          </div>
          <p class="hint" style="margin:8px 0 0">Batas unggah server: <b><?=h(ini_get('upload_max_filesize'))?></b> (post <?=h(ini_get('post_max_size'))?>).</p>
        </form>
        <form method="post"><input type="hidden" name="do" value="set_update">
          <div class="row">
            <div class="col"><label class="lab">Versi terbaru</label><input class="inp" name="latest_version" value="<?=h($s['latest_version'])?>" size="10"></div>
            <div class="col"><label class="lab">Versi minimum (wajib update)</label><input class="inp" name="min_version" value="<?=h($s['min_version'])?>" size="10"></div>
            <div class="col" style="flex:1;min-width:180px"><label class="lab">Catatan perubahan</label><input class="inp" name="changelog" value="<?=h($s['changelog'])?>"></div>
            <button class="btn ghost" style="width:auto" type="submit">Simpan manual</button>
          </div>
        </form>
      </div>
      <div class="card span2"><h2>Perangkat (<?=count($devices)?>)</h2><p class="hint">Komputer yang memakai Kolak Durian. Klik <b>Terminate</b> untuk menghentikan satu perangkat.</p>
        <div style="overflow-x:auto"><table><tr><th>Perangkat</th><th>Versi</th><th>IP</th><th>Terakhir aktif</th><th>Lisensi</th><?php if($mode==='per_device'):?><th>Wajib lisensi</th><?php endif;?><th>Status</th><th></th></tr>
        <?php foreach($devices as $id=>$d):?><tr>
          <td><b><?=h($d['name']?:'(tanpa nama)')?></b><br><span class="mut mono" style="font-size:11px" title="<?=h($id)?>"><?=h(substr($id,0,14))?>…</span></td>
          <td><span class="kbd">v<?=h($d['version']?:'?')?></span></td>
          <td class="mono" style="font-size:12px"><?=h($d['ip']??'-')?></td>
          <td><?=ago($d['last_seen']??0)?><br><span class="mut" style="font-size:11px">sejak <?=dt($d['first_seen']??0)?></span></td>
          <td class="mono" style="font-size:11px"><?=h($d['license']?:'—')?></td>
          <?php if($mode==='per_device'):?><td><form method="post" style="display:inline"><input type="hidden" name="do" value="device"><input type="hidden" name="id" value="<?=h($id)?>"><button class="sw sw-sm <?=!empty($d['require_license'])?'act':''?>" name="act" value="<?=!empty($d['require_license'])?'req_off':'req_on'?>"><i></i></button></form></td><?php endif;?>
          <td><?=empty($d['terminated'])?'<span class="pill on">aktif</span>':'<span class="pill off">dihentikan</span>'?></td>
          <td style="white-space:nowrap"><form method="post" style="display:inline;gap:6px"><input type="hidden" name="do" value="device"><input type="hidden" name="id" value="<?=h($id)?>">
            <?=empty($d['terminated'])?'<button class="btn sm d" name="act" value="terminate">Terminate</button>':'<button class="btn sm g" name="act" value="activate">Aktifkan</button>'?>
            <button class="btn sm ghost" name="act" value="delete" onclick="return confirm('Hapus perangkat ini?')">Hapus</button></form></td>
        </tr><?php endforeach; if(!$devices):?><tr><td colspan="8" class="mut">Belum ada perangkat.</td></tr><?php endif;?>
        </table></div>
      </div>
      <div class="card span2"><h2>Lisensi</h2><p class="hint">Buat kode, lalu kirim ke teman. Satu kode bisa dibatasi untuk sejumlah perangkat.</p>
        <form method="post" class="row" style="margin-bottom:16px"><input type="hidden" name="do" value="new_license">
          <div class="col"><label class="lab">Maks perangkat</label><input class="inp" name="max_devices" type="number" value="1" min="1" style="width:90px"></div>
          <div class="col" style="flex:1;min-width:160px"><label class="lab">Catatan (nama teman)</label><input class="inp" name="note" placeholder="mis. Budi"></div>
          <button class="btn p" style="width:auto" type="submit">+ Buat kode</button>
        </form>
        <div style="overflow-x:auto"><table><tr><th>Kode</th><th>Catatan</th><th>Dibuat</th><th>Perangkat memakai</th><th>Dipakai</th><th>Status</th><th></th></tr>
        <?php foreach($licenses as $key=>$l):?><tr><td class="mono"><b><?=h($key)?></b></td><td><?=h($l['note']??'')?></td>
          <td class="mut" style="font-size:12px"><?=dt($l['created']??0)?></td>
          <td style="font-size:12px"><?php $names=array_filter(array_map(fn($id)=>$devices[$id]['name']??'',$l['devices']??[])); echo $names?h(implode(', ',$names)):'<span class="mut">—</span>'; ?></td>
          <td><?=count($l['devices']??[])?> / <?=h($l['max_devices']??1)?></td>
          <td><?=empty($l['disabled'])?'<span class="pill on">aktif</span>':'<span class="pill off">nonaktif</span>'?></td>
          <td style="white-space:nowrap"><form method="post" style="display:inline"><input type="hidden" name="do" value="license"><input type="hidden" name="key" value="<?=h($key)?>">
            <?=empty($l['disabled'])?'<button class="btn sm d" name="act" value="disable">Nonaktifkan</button>':'<button class="btn sm g" name="act" value="enable">Aktifkan</button>'?>
            <button class="btn sm ghost" name="act" value="delete" onclick="return confirm('Hapus kode ini?')">Hapus</button></form></td>
        </tr><?php endforeach; if(!$licenses):?><tr><td colspan="7" class="mut">Belum ada kode.</td></tr><?php endif;?>
        </table></div>
      </div>
      <?php $reports = load_json('reports', []); $total_rep = array_sum(array_map('count', $reports)); ?>
      <div class="card span2"><h2>Aktivitas prompt <span class="mut" style="font-weight:400;font-size:12px">(<?=$total_rep?> catatan)</span></h2>
        <p class="hint">Prompt lengkap yang digenerate tiap PC, beserta detailnya. Disimpan 50 terakhir per PC.</p>
        <div class="rep-tools">
          <form method="post" class="rep-ret"><input type="hidden" name="do" value="set_retention">
            <label for="retDays">Hapus otomatis setelah</label>
            <input class="inp" id="retDays" type="number" name="report_retention_days" value="<?=h($s['report_retention_days'] ?? 30)?>" min="1">
            <span>hari</span>
            <button class="btn sm" type="submit">Simpan</button>
          </form>
          <form method="post"><input type="hidden" name="do" value="clear_reports"><input type="hidden" name="id" value="all"><button class="btn sm d" onclick="return confirm('Hapus SEMUA riwayat prompt?')">Hapus semua riwayat</button></form>
        </div>
        <?php foreach ($reports as $did => $rows): if(!$rows) continue; $dn = $devices[$did]['name'] ?? substr($did,0,10); ?>
          <div style="margin-bottom:14px;border:1px solid var(--line);border-radius:12px;overflow:hidden">
            <div style="display:flex;justify-content:space-between;align-items:center;padding:9px 12px;background:var(--bg2)">
              <b style="font-size:13px"><?=h($dn)?> <span class="mut" style="font-weight:400">· <?=count($rows)?> prompt</span></b>
              <form method="post"><input type="hidden" name="do" value="clear_reports"><input type="hidden" name="id" value="<?=h($did)?>"><button class="btn sm ghost">Hapus riwayat PC ini</button></form>
            </div>
            <div class="rep-list">
            <?php foreach ($rows as $i => $r): $pr=(string)($r['prompt']??''); $st=$r['status']??''; $cls=$st==='selesai'?'on':($st==='gagal'?'off':'');
              $len=mb_strlen($pr,'UTF-8'); $cut=($len===500 && empty($r['model']));
              $det=array_filter(['Model'=>$r['model']??'','Rasio'=>$r['ratio']??'','Durasi'=>($r['duration']??'')!==''?$r['duration'].' dtk':'','Kualitas'=>$r['quality']??'','Unduhan'=>$r['resolution']??'','Gambar'=>($r['images']??'')!==''&&($r['images']??'')!=='0'?$r['images']:'','Project'=>$r['project']??'','Scene'=>$r['scene']??''], fn($v)=>$v!==''); ?>
              <div class="rep">
                <div class="rep-meta"><span class="mut"><?=dt($r['ts']??0)?></span><span class="kbd"><?=h($r['mode']??'-')?></span><span class="mut">akun: <?=h($r['account']?:'-')?></span><span class="pill <?=$cls?>"><?=h($st?:'-')?></span><span class="mut rep-len"><?=$len?> karakter</span></div>
                <?php if($det):?><div class="rep-det"><?php foreach($det as $k=>$v):?><span><b><?=h($k)?></b> <?=h($v)?></span><?php endforeach;?></div><?php endif;?>
                <pre class="rep-text"><?=h($pr)?></pre>
                <div class="rep-foot"><?php if($cut):?><span class="mut">Tercatat sebelum pembaruan server, jadi hanya 500 karakter pertama yang tersimpan.</span><?php else:?><span></span><?php endif;?>
                  <button type="button" class="btn sm" onclick="navigator.clipboard.writeText(this.closest('.rep').querySelector('.rep-text').textContent).then(()=>{this.textContent='Tersalin';setTimeout(()=>this.textContent='Salin prompt',1500)})">Salin prompt</button></div>
              </div>
            <?php endforeach; ?>
            </div>
          </div>
        <?php endforeach; if(!$total_rep):?><p class="mut">Belum ada aktivitas.</p><?php endif;?>
      </div>
      <div class="card span2"><h2>Keamanan</h2><p class="hint">Email pemulihan dipakai untuk mengirim OTP saat "Lupa password".</p>
        <form method="post" class="row" style="margin-bottom:14px"><input type="hidden" name="do" value="set_email">
          <div class="col" style="flex:1;min-width:220px"><label class="lab">Email pemulihan (penerima OTP)</label><input class="inp" type="email" name="admin_email" value="<?=h($cfg['admin_email'] ?? '')?>" placeholder="email@anda.com"></div>
          <button class="btn p" style="width:auto" type="submit">Simpan email</button>
        </form>
        <form method="post" class="row"><input type="hidden" name="do" value="change_password">
          <div class="col"><label class="lab">Password lama</label><input class="inp" type="password" name="current"></div>
          <div class="col"><label class="lab">Password baru (min. 6)</label><input class="inp" type="password" name="new_password"></div>
          <button class="btn ghost" style="width:auto" type="submit">Ganti password</button>
        </form>
      </div>
    </div>
    <div class="foot">Kolak Durian · Dibuat dengan <span class="heart">❤</span> by Kacamata Kuda</div>
  </div>
<?php endif; ?>
</body></html>
