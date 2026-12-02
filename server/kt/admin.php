<?php
// Halaman admin dan login Kolak Durian.
require __DIR__ . '/lib.php';
$isPost = $_SERVER['REQUEST_METHOD'] === 'POST';
$ajaxUpload = $isPost && ($_SERVER['HTTP_X_KD_UPLOAD'] ?? '') === '1';
function admin_upload_reply(int $status, string $message): void {
    header('Cache-Control: no-store');
    json_out(['ok' => $status === 200, 'message' => $message], $status);
}
if (!is_dir(DATA_DIR)) {
    if ($ajaxUpload) admin_upload_reply(503, 'Dashboard belum disiapkan.');
    header('Location: setup.php'); exit;
}
// Cookie sesi tidak bisa dibaca JavaScript dan tidak ikut terkirim dari situs lain (bagian dari perlindungan CSRF).
$httpsReq = (!empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off')
    || strtolower((string)($_SERVER['HTTP_X_FORWARDED_PROTO'] ?? '')) === 'https';
session_set_cookie_params(['httponly' => true, 'samesite' => 'Lax', 'secure' => $httpsReq]);
session_start();
if ($ajaxUpload && empty($_SESSION['kt_admin'])) {
    admin_upload_reply(401, 'Sesi admin telah berakhir. Masuk kembali sebelum mengunggah.');
}
$uploadTooLarge = $isPost && empty($_POST) && empty($_FILES) && (int)($_SERVER['CONTENT_LENGTH'] ?? 0) > 1000;
if ($ajaxUpload && !$uploadTooLarge && ($_POST['do'] ?? '') !== 'upload_installer') {
    admin_upload_reply(400, 'Kiriman unggahan tidak valid.');
}
$lock = lock_store();
$cfg = load_json('config', []);
if (empty($cfg['admin_hash'])) {
    if ($ajaxUpload) admin_upload_reply(503, 'Dashboard belum disiapkan.');
    header('Location: setup.php'); exit;
}

$msg = ''; $msgType = 'ok'; $mail_request = null;
if (($_POST['do'] ?? '') === 'login') {
    // Batas tebak password: 5 kali salah per IP → tunggu 10 menit.
    $ip = client_ip();
    $fails = is_array($cfg['login_fails'] ?? null) ? $cfg['login_fails'] : [];
    foreach ($fails as $k => $row) if (($row['t'] ?? 0) < time() - 86400) unset($fails[$k]);
    if (count($fails) > 500) {   // jangan biarkan config.json membengkak oleh ribuan IP
        uasort($fails, fn($a, $b) => ($b['t'] ?? 0) <=> ($a['t'] ?? 0));
        $fails = array_slice($fails, 0, 500, true);
    }
    $row = $fails[$ip] ?? ['n' => 0, 'until' => 0, 't' => 0];
    if (($row['until'] ?? 0) > time()) {
        $msg = 'Terlalu banyak percobaan login. Coba lagi dalam ' . (int)ceil(($row['until'] - time()) / 60) . ' menit.'; $msgType = 'err';
    } elseif (password_verify((string)($_POST['password'] ?? ''), $cfg['admin_hash'])) {
        unset($fails[$ip]); $cfg['login_fails'] = $fails; save_json('config', $cfg);
        session_regenerate_id(true);   // ID sesi baru setelah login (cegah session fixation)
        $_SESSION['kt_admin'] = true; header('Location: admin.php'); exit;
    } else {
        $row['n'] = ($row['n'] ?? 0) + 1; $row['t'] = time();
        if ($row['n'] >= 5) { $row['until'] = time() + 600; $row['n'] = 0; }
        $fails[$ip] = $row; $cfg['login_fails'] = $fails; save_json('config', $cfg);
        $msg = 'Password salah.'; $msgType = 'err';
    }
}
if (($_GET['logout'] ?? '') === '1') { session_destroy(); header('Location: admin.php'); exit; }

// ---- Lupa password: kirim OTP ke email ----
if (($_POST['do'] ?? '') === 'forgot') {
    $email = trim((string)($cfg['admin_email'] ?? ''));
    // OTP baru paling cepat 2 menit sekali & maks. 5 per jam. Dulu tiap permintaan menyetel ulang hitungan salah
    // ke 0 → OTP 6 digit bisa ditebak tanpa batas dengan terus meminta OTP baru.
    $sent = array_values(array_filter((array)($cfg['otp_sent'] ?? []), fn($t) => is_int($t) && $t > time() - 3600));
    $lastSent = $sent ? max($sent) : 0;
    if ($email === '') { $msg = 'Email pemulihan belum diatur di dashboard.'; $msgType='err'; }
    elseif ($lastSent > time() - 120) { $msg = 'OTP baru saja dikirim. Cek inbox/spam, atau tunggu 2 menit untuk meminta lagi.'; $msgType='err'; $forgotStage = 'otp'; }
    elseif (count($sent) >= 5) { $msg = 'Terlalu banyak permintaan OTP. Coba lagi dalam 1 jam.'; $msgType='err'; }
    else {
        $otp = str_pad((string)random_int(0, 999999), 6, '0', STR_PAD_LEFT);
        $cfg['otp'] = ['hash' => password_hash($otp, PASSWORD_DEFAULT), 'expires' => time() + 600, 'tries' => 0];
        $sent[] = time(); $cfg['otp_sent'] = $sent;
        save_json('config', $cfg);
        $body = "Kode OTP untuk reset password dashboard Kolak Durian:\n\n$otp\n\nBerlaku 10 menit. Abaikan email ini jika bukan Anda yang meminta.";
        $mailHost = preg_replace('/[^a-z0-9.\-]/i', '', (string)($_SERVER['HTTP_HOST'] ?? '')) ?: 'localhost';
        $headers = "From: Kolak Durian <noreply@" . $mailHost . ">\r\nContent-Type: text/plain; charset=utf-8";
        $mail_request = [$email, 'Kode OTP dashboard Kolak Durian', $body, $headers];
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
// Satu token CSRF per sesi untuk SEMUA aksi POST admin. Token disisipkan otomatis ke setiap <form method="post">.
$csrf = $auth ? ($_SESSION['kt_csrf'] ??= bin2hex(random_bytes(32))) : '';
if ($csrf !== '') {
    ob_start(function ($buf) use ($csrf) {
        foreach (headers_list() as $hd) {
            if (stripos($hd, 'Content-Type:') === 0 && stripos($hd, 'text/html') === false) return $buf;
        }
        $field = '<input type="hidden" name="csrf" value="' . $csrf . '">';
        return preg_replace('/<form\b(?=[^>]*\bmethod="post")[^>]*>/i', '$0' . $field, $buf);
    });
}

// ---- Log error perangkat: lihat / unduh / hapus (hanya admin) ----
if ($auth && isset($_GET['log'])) {
    $dev = preg_replace('/[^a-f0-9]/i', '', (string)$_GET['log']);
    $file = (string)($_GET['f'] ?? '');
    $logCsrf = $csrf;
    $logs = device_logs($dev);
    $names = array_column($logs, 'file');
    if ($isPost && hash_equals($logCsrf, (string)($_POST['csrf'] ?? ''))) {
        foreach ($logs as $row) if (($_POST['f'] ?? '') === 'all' || ($_POST['f'] ?? '') === $row['file']) delete_log_file($dev, $row['file']);
        header('Location: admin.php?log=' . $dev); exit;
    }
    $devName = (string)(load_json('devices', [])[$dev]['name'] ?? $dev);
    unlock_store($lock);   // jangan menahan kunci data selama file log/screenshot dikirim (api.php menunggu kunci ini)
    if ($file !== '' && in_array($file, $names, true)) {
        $path = log_dir($dev) . '/' . $file;
        header('Cache-Control: no-store');
        if (isset($_GET['shot'])) {
            $png = substr($path, 0, -8) . '.png';
            if (!is_file($png)) { http_response_code(404); exit; }
            header('Content-Type: image/png'); readfile($png); exit;
        }
        $data = json_decode((string)@gzdecode((string)file_get_contents($path), 32 * 1048576), true) ?: [];
        header('Content-Type: text/plain; charset=utf-8');
        if (isset($_GET['dl'])) header('Content-Disposition: attachment; filename="log_' . $dev . '_' . substr($file, 0, 10) . '.txt"');
        foreach ($data as $section => $value) {
            echo "===== $section =====\n";
            echo is_string($value) ? $value : json_encode($value, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
            echo "\n\n";
        }
        exit;
    }
    header('Cache-Control: no-store');
    ?><!doctype html><html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Log <?=htmlspecialchars($devName)?> · Kolak Durian</title><link rel="icon" href="favicon.png">
<style>body{font:14px system-ui,sans-serif;background:#16181d;color:#e6e8ec;margin:0;padding:24px}a{color:#7aa7ff}
table{border-collapse:collapse;width:100%;max-width:1000px}td,th{padding:8px 10px;border-bottom:1px solid #2a2e36;text-align:left;vertical-align:top}
.mut{color:#9aa0aa}button{background:#2a2e36;color:#e6e8ec;border:1px solid #3a3f4a;border-radius:6px;padding:4px 10px;cursor:pointer}
.danger{border-color:#7a3a3a}</style></head><body>
<p><a href="admin.php#perangkat">&larr; Kembali ke dashboard</a></p>
<h2>Log error: <?=htmlspecialchars($devName)?></h2>
<p class="mut mono"><?=htmlspecialchars($dev)?> · disimpan maks. <?=LOG_KEEP_PER_DEVICE?> kiriman / <?=LOG_KEEP_DAYS?> hari</p>
<?php if (!$logs): ?><p>Belum ada log dari perangkat ini.</p><?php else: ?>
<table><tr><th>Waktu (WITA)</th><th>Versi</th><th>Alasan</th><th>Ukuran</th><th></th></tr>
<?php date_default_timezone_set('Asia/Makassar'); foreach ($logs as $row): $q = 'admin.php?log=' . $dev . '&f=' . rawurlencode($row['file']); ?>
<tr><td><?=date('d/m/Y H:i:s', $row['ts'])?></td><td>v<?=htmlspecialchars($row['version'])?></td>
<td><?=htmlspecialchars($row['reason'] ?: '—')?></td><td><?=round($row['size'] / 1024)?> KB</td>
<td><a href="<?=$q?>" target="_blank">Lihat</a> · <a href="<?=$q?>&dl=1">Unduh</a><?php if ($row['has_shot']): ?> · <a href="<?=$q?>&shot=1" target="_blank">Screenshot</a><?php endif; ?>
<form method="post" style="display:inline"><input type="hidden" name="csrf" value="<?=$logCsrf?>"><input type="hidden" name="f" value="<?=htmlspecialchars($row['file'])?>"> · <button class="danger">Hapus</button></form></td></tr>
<?php endforeach; ?></table>
<form method="post" style="margin-top:16px"><input type="hidden" name="csrf" value="<?=$logCsrf?>"><input type="hidden" name="f" value="all"><button class="danger">Hapus semua log perangkat ini</button></form>
<?php endif; ?></body></html><?php
    exit;
}
$uploadCsrf = '';
if ($auth) {
    $uploadCsrf = $csrf;
    if (!$isPost && isset($_SESSION['kt_admin_upload_notice'])) {
        $msg = (string)$_SESSION['kt_admin_upload_notice'];
        unset($_SESSION['kt_admin_upload_notice']);
    }
}
$uploadStatus = 400;

if ($auth && $isPost) {
    $do = $_POST['do'] ?? '';
    $s = settings(); $devices = load_json('devices', []); $licenses = load_json('licenses', []);
    // POST terlalu besar: saat melebihi post_max_size, PHP mengosongkan $_POST & $_FILES → tak ada handler jalan (gagal diam-diam)
    if ($uploadTooLarge) {
        $msg = 'File terlalu besar diunggah lewat dashboard (batas server '.ini_get('post_max_size').'). Untuk installer besar, pakai cara File Manager di bawah.';
        $msgType = 'err';
        $uploadStatus = 413;
    } elseif (!hash_equals($csrf, (string)($_POST['csrf'] ?? ''))) {
        // kiriman tanpa token yang benar (mis. dari situs lain) → tidak ada aksi yang dijalankan
        $msg = 'Sesi formulir tidak valid. Muat ulang halaman lalu coba lagi.'; $msgType = 'err';
        $uploadStatus = 403; $do = '';
    }
    if ($do === 'set_email') {
        $newEmail = trim((string)($_POST['admin_email'] ?? ''));
        if ($newEmail !== '' && !filter_var($newEmail, FILTER_VALIDATE_EMAIL)) { $msg = 'Format email tidak valid.'; $msgType = 'err'; }
        else { $cfg['admin_email'] = $newEmail; save_json('config', $cfg); $msg = 'Email pemulihan disimpan.'; }
    }
    if ($do === 'change_password') {
        if (!password_verify((string)($_POST['current'] ?? ''), $cfg['admin_hash'])) { $msg='Password lama salah.'; $msgType='err'; }
        elseif (strlen((string)($_POST['new_password'] ?? '')) < 6) { $msg='Password baru minimal 6 karakter.'; $msgType='err'; }
        else { $cfg['admin_hash'] = password_hash((string)$_POST['new_password'], PASSWORD_DEFAULT); save_json('config', $cfg); $msg='Password berhasil diganti.'; }
    }
    if ($do === 'clear_reports') {
        $id = $_POST['id'] ?? '';
        $reports = $id === 'all' ? [] : load_json('reports', []);
        if (isset($reports[$id])) unset($reports[$id]);
        save_json('reports', $reports); $msg = 'Riwayat prompt dihapus.';
    }
    if ($do === 'set_retention') { $s['report_retention_days'] = max(1, (int)($_POST['report_retention_days'] ?? 30)); save_settings($s); $msg = 'Retensi riwayat disimpan.'; }
    if ($do === 'set_mode') { $m=$_POST['mode']??'off'; if(in_array($m,['off','all','per_device'],true)){ $s['license_mode']=$m; $s['license_required']=($m==='all'); save_settings($s); $msg='Mode lisensi diubah.'; } }
    if ($do === 'upload_installer') {
        $token = $_POST['csrf'] ?? '';
        $file = $_FILES['installer'] ?? [];
        $fileError = $file['error'] ?? UPLOAD_ERR_NO_FILE;
        $fileName = $file['name'] ?? '';
        if (!is_string($token) || !hash_equals($uploadCsrf, $token)) {
            $msg = 'Sesi formulir tidak valid. Muat ulang halaman sebelum mengunggah.';
            $uploadStatus = 403;
        } elseif ($fileError === UPLOAD_ERR_INI_SIZE || $fileError === UPLOAD_ERR_FORM_SIZE) {
            $msg = 'File melampaui batas unggah ' . ini_get('upload_max_filesize') . '. Gunakan cPanel File Manager untuk installer besar.';
            $uploadStatus = 413;
        } elseif ($fileError !== UPLOAD_ERR_OK) {
            $msg = $fileError === UPLOAD_ERR_PARTIAL ? 'Server hanya menerima sebagian file.' : 'File installer gagal diterima.';
            $uploadStatus = 422;
        } elseif (!is_string($fileName) || strtolower(pathinfo($fileName, PATHINFO_EXTENSION)) !== 'exe') {
            $msg = 'Pilih file installer berekstensi .exe.';
            $uploadStatus = 422;
        } else {
            try {
                $installed = replace_installer($s, $file, (string)($_POST['changelog'] ?? ''));
                $sz = round($installed['size'] / 1048576, 1);
                $msg = 'Installer berhasil diunggah: '.$installed['file'].' ('.$sz.' MB, versi '.$installed['version'].').';
                $uploadStatus = 200;
            } catch (RuntimeException $e) {
                $msg = $e->getMessage();
                $uploadStatus = 422;
            }
        }
        $msgType = $uploadStatus === 200 ? 'ok' : 'err';
    }
    if ($do === 'upload_skill') {
        $token = $_POST['csrf'] ?? '';
        $kind = skill_kind((string)($_POST['kind'] ?? 'story'));
        $file = $_FILES['skill'] ?? [];
        $fileError = (int)($file['error'] ?? UPLOAD_ERR_NO_FILE);
        $msgType = 'err';
        if (!is_string($token) || !hash_equals($uploadCsrf, $token)) {
            $msg = 'Sesi unggah tidak valid. Muat ulang halaman lalu coba lagi.';
        } elseif ($fileError === UPLOAD_ERR_INI_SIZE || $fileError === UPLOAD_ERR_FORM_SIZE) {
            $msg = 'File skill melampaui batas unggah ' . ini_get('upload_max_filesize') . '.';
        } elseif ($fileError !== UPLOAD_ERR_OK || !is_uploaded_file((string)($file['tmp_name'] ?? ''))) {
            $msg = 'File skill gagal diterima. Pilih file .zip lalu coba lagi.';
        } else {
            try {
                $saved = replace_skill($s, $file, $kind);
                $msg = SKILLS[$kind]['label'] . ' v' . $saved['version'] . ' diterbitkan. Aplikasi menampilkan versi ini di tombol Unduh skill.';
                $msgType = 'ok';
            } catch (RuntimeException $e) {
                $msg = $e->getMessage();
            }
        }
    }
    if ($do === 'set_update') {
        $latest = update_version((string)($_POST['latest_version'] ?? ''));
        $next = $s;
        $next['latest_version'] = $latest ?? '0.0.0';
        $minimum = minimum_update_version((string)($_POST['min_version'] ?? ''), installer_info($next)['version'] ?? null);
        if ($latest === null || $minimum === null) {
            $msg = 'Nomor versi harus berformat x.y.z. Versi minimum tidak boleh melebihi versi installer aktif.';
            $msgType = 'err';
        } else {
            $next['min_version'] = $minimum;
            $next['changelog'] = mb_strcut((string)($_POST['changelog'] ?? ''), 0, 2000, 'UTF-8');
            save_settings($next);
            $msg = 'Info update disimpan.';
        }
    }
    if ($do === 'device') {
        $id = $_POST['id'] ?? '';
        $act = $_POST['act'] ?? '';
        if (isset($devices[$id])) {
            if ($act === 'terminate') $devices[$id]['terminated'] = true;
            if ($act === 'activate') $devices[$id]['terminated'] = false;
            if ($act === 'delete') unset($devices[$id]);
            if ($act === 'req_on') $devices[$id]['require_license'] = true;
            if ($act === 'req_off') $devices[$id]['require_license'] = false;
            save_json('devices', $devices);
            $msg = $act === 'delete' ? 'Perangkat dihapus.' : 'Perangkat diperbarui.';
        }
    }
    if ($do === 'new_license') { $max=max(1,(int)($_POST['max_devices']??1)); $note=substr((string)($_POST['note']??''),0,80); $key='KT-'.strtoupper(bin2hex(random_bytes(2))).'-'.strtoupper(bin2hex(random_bytes(2))); $licenses[$key]=['created'=>time(),'disabled'=>false,'max_devices'=>$max,'devices'=>[],'note'=>$note]; save_json('licenses',$licenses); $msg='Kode dibuat: '.$key; }
    if ($do === 'license') { $key=$_POST['key']??''; $act=$_POST['act']??''; if(isset($licenses[$key])){ if($act==='disable')$licenses[$key]['disabled']=true; if($act==='enable')$licenses[$key]['disabled']=false; if($act==='delete')unset($licenses[$key]); save_json('licenses',$licenses); $msg='Kode diperbarui.'; } }
}
if ($ajaxUpload) {
    if ($uploadStatus === 200) $_SESSION['kt_admin_upload_notice'] = $msg;
    unlock_store($lock);
    admin_upload_reply($uploadStatus, $msg ?: 'Unggahan tidak dapat diproses.');
}
if ($auth) {
    $s = settings();
    $devices = load_json('devices');
    $licenses = prune_license_devices(load_json('licenses'), $devices);
    $report_error = false;
    try {
        $reports = clean_reports($s, time());
    } catch (JsonException | RuntimeException $e) {
        $reports = [];
        $report_error = true;
        error_log('Kolak Durian: riwayat prompt tidak bisa dibaca.');
    }
    uasort($devices, fn($a, $b) => ($b['last_seen'] ?? 0) <=> ($a['last_seen'] ?? 0));
    $active = 0;
    $accessReasons = [];
    foreach ($devices as $id => $device) {
        [$accessReasons[$id]] = device_access($s, $device, $licenses, (string)$id);
        if ($accessReasons[$id] === '') $active++;
    }
    $inst = installer_info($s);
    $skillsNow = [];
    foreach (array_keys(SKILLS) as $kind) $skillsNow[$kind] = skill_info($s, $kind);
}
unlock_store($lock);
if ($mail_request !== null) @mail(...$mail_request);
$geo = $auth ? geo_for_devices($devices) : [];   // perkiraan kota dari IP (setelah kunci dilepas)

function h($v){ return htmlspecialchars((string)$v, ENT_QUOTES); }
function dt($t){ global $zoneLabel; return is_numeric($t) && (int)$t > 0 ? date('d/m/Y H:i', (int)$t) . ' ' . $zoneLabel : '—'; }
function ago($t){ if(!$t)return '-'; $d=time()-$t; if($d<60)return 'baru saja'; if($d<3600)return floor($d/60).' mnt lalu'; if($d<86400)return floor($d/3600).' jam lalu'; return floor($d/86400).' hari lalu'; }
$forgotStage = $forgotStage ?? ((($_GET['forgot'] ?? '') === '1') ? 'request' : null);

// Zona waktu untuk tampilan admin. Cap waktu pada penyimpanan tetap epoch.
$adminZones = ['Asia/Jakarta' => 'WIB', 'Asia/Makassar' => 'WITA', 'Asia/Jayapura' => 'WIT'];
$requestedZone = $_GET['tz'] ?? ($_SESSION['kt_admin_timezone'] ?? 'Asia/Makassar');
$adminZone = is_string($requestedZone) && isset($adminZones[$requestedZone]) ? $requestedZone : 'Asia/Makassar';
$zoneLabel = $adminZones[$adminZone];
if ($auth) $_SESSION['kt_admin_timezone'] = $adminZone;
date_default_timezone_set($adminZone);

function admin_day($timestamp): ?DateTimeImmutable {
    if (!is_numeric($timestamp) || (int)$timestamp <= 0) return null;
    return (new DateTimeImmutable())->setTimestamp((int)$timestamp)->setTime(0, 0);
}
function admin_count_days($timestamp, DateTimeImmutable $today): ?int {
    $start = admin_day($timestamp);
    return $start !== null && $start <= $today ? (int)$start->diff($today)->days : null;
}
function admin_active_since($value): string {
    if (is_string($value) && preg_match('/^(\d{4})-(\d{2})-(\d{2})$/D', $value, $date)
        && checkdate((int)$date[2], (int)$date[3], (int)$date[1])) {
        return "$date[3]/$date[2]/$date[1]";
    }
    if (!is_numeric($value) || (int)$value <= 0) return '—';
    return (new DateTimeImmutable('@' . (int)$value))
        ->setTimezone(new DateTimeZone('Asia/Makassar'))->format('d/m/Y');
}

if ($auth) {
    $mode = $s['license_mode'] ?? (!empty($s['license_required']) ? 'all' : 'off');
    $minimum = minimum_update_version((string)$s['min_version'], $inst['version'] ?? null);
    $today = new DateTimeImmutable('today');
    $totalReports = array_sum(array_map('count', $reports));
    $versionCounts = ['current' => 0, 'behind' => 0, 'ahead' => 0, 'known' => 0, 'unknown' => 0];
    $versionCategories = [];
    foreach ($devices as $id => $device) {
        $version = update_version((string)($device['version'] ?? ''));
        if ($version === null || version_compare($version, '0.0.0', '==')) $category = 'unknown';
        elseif ($inst === null) $category = 'known';
        else {
            $comparison = version_compare($version, $inst['version']);
            $category = $comparison === 0 ? 'current' : ($comparison < 0 ? 'behind' : 'ahead');
        }
        $versionCategories[$id] = $category;
        if ($accessReasons[$id] === '') $versionCounts[$category]++;
    }
    $versionLabels = [
        'current' => 'Versi aktif',
        'behind' => 'Versi lebih lama',
        'ahead' => 'Versi lebih baru',
        'known' => 'Versi tercatat',
        'unknown' => 'Belum diketahui',
    ];
    $shownCategories = $inst ? ['current', 'behind', 'ahead', 'unknown'] : ['known', 'unknown'];
    $onRelease = $versionCounts['current'] + $versionCounts['ahead'];
    $known = $active - $versionCounts['unknown'];
    $symbols = [
        'overview' => '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
        'release' => '<path d="M12 16V4m-5 5 5-5 5 5M5 20h14"/>',
        'devices' => '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/>',
        'license' => '<circle cx="8" cy="13" r="4"/><path d="m11 10 8-7 2 2-2 2 1 1-2 2-1-1-3 3"/>',
        'reports' => '<path d="M4 6h16M4 12h10M4 18h13"/>',
        'security' => '<path d="m12 3 7 3v5c0 4-3 7-7 10-4-3-7-6-7-10V6zM9 12l2 2 4-4"/>',
        'exit' => '<path d="M10 4H4v16h6m4-4 4-4-4-4m4 4H9"/>',
        'check' => '<circle cx="12" cy="12" r="8.5"/><path d="m8.7 12 2.2 2.2 4.4-4.4"/>',
    ];
}
function admin_icon(string $path): string {
    return '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">' . $path . '</svg>';
}
?><!doctype html>
<html lang="id">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#172c23">
<title>Kolak Durian · Admin</title>
<link rel="icon" type="image/png" href="favicon.png?v=2">
<link rel="apple-touch-icon" href="apple-touch-icon.png?v=2">
<style>
@font-face { font-family: "Plus Jakarta Sans"; src: url("fonts/PlusJakartaSans.woff2") format("woff2"); font-weight: 200 800; font-display: swap; }
:root {
  color-scheme: light;
  --canvas: #f2f4ee; --paper: #fdfdf9; --quiet: #f6f8f2; --tint: #e6eddf;
  --line: #dce3d8; --border: #becdbd; --ink: #172b22; --muted: #4e6256;
  --forest: #174831; --focus: #256b4c; --rail: #172c23; --rail-muted: #bdcdc0;
  --lime: #d9edaf; --red: #9d3438; --amber: #78521c; --blue: #315d70;
  --radius: 17px; --shadow: 0 2px 4px #20372708, 0 9px 26px #2037270b;
  --font: "Plus Jakarta Sans", "Segoe UI", system-ui, sans-serif; --mono: Consolas, monospace;
}
*, *::before, *::after { box-sizing: border-box; }
body, h1, h2, h3, p, dl, dd { margin: 0; }
body { min-height: 100vh; background: var(--canvas); color: var(--ink); font: 14px/1.55 var(--font); }
a { color: var(--forest); text-decoration-thickness: .075em; text-underline-offset: .18em; }
input, select, textarea, button { font: inherit; color: inherit; }
button { cursor: pointer; }
[hidden] { display: none !important; }
:focus-visible { outline: 2px solid var(--focus); outline-offset: 3px; }
section[id], #main { scroll-margin-top: 17px; }
small, .small { font-size: 11.5px; }
.mut { color: var(--muted); }
.mono { font-family: var(--mono); font-variant-numeric: tabular-nums; }
.skip { position: fixed; z-index: 8; top: 10px; left: 10px; transform: translateY(-150%); padding: 8px 12px; border-radius: 8px; background: var(--paper); }
.skip:focus { transform: none; }
.logo { display: grid; flex: 0 0 auto; place-items: center; width: 42px; height: 42px; border-radius: 12px; background: var(--lime); }
.logo svg { width: 28px; height: 28px; }
.logo .lg-body, .logo .lg-leaf { fill: #234636; }
.logo .lg-seam { fill: none; stroke: var(--lime); stroke-width: 1.2; stroke-linecap: round; }
.logo .lg-stem { fill: none; stroke: #234636; stroke-width: 2.2; stroke-linecap: round; }
.brand { display: flex; gap: 10px; align-items: center; text-decoration: none; color: inherit; }
.brand span { display: block; font-size: 11px; color: var(--muted); line-height: 1.25; }
.brand b { display: block; font-size: 15px; font-weight: 780; letter-spacing: -.04em; line-height: 1.34; white-space: nowrap; }
.login-wrap { display: grid; place-items: center; min-height: 100vh; padding: 22px; background: radial-gradient(ellipse at 50% 3%, #e6ecd7, transparent 56%), var(--canvas); }
.login { width: min(100%, 420px); background: var(--paper); border: 1px solid var(--line); border-radius: 21px; box-shadow: var(--shadow); padding: clamp(20px, 5vw, 32px); }
.login .brand { padding-bottom: 19px; margin-bottom: 20px; border-bottom: 1px solid var(--line); }
.login h1 { font-size: clamp(24px, 6vw, 31px); font-weight: 790; letter-spacing: -.06em; line-height: 1.18; }
.login .hint { margin-top: 6px; margin-bottom: 17px; }
.login .field + .field { margin-top: 11px; }
.login form > .primary { width: 100%; margin-top: 13px; }
.login-links { display: flex; flex-wrap: wrap; gap: 9px 15px; margin-top: 13px; font-size: 13px; font-weight: 650; }
.dashboard { display: grid; grid-template-columns: 220px minmax(0, 1fr); min-height: 100vh; align-items: start; }
.rail { display: flex; flex-direction: column; gap: 27px; height: 100vh; height: 100dvh; position: sticky; top: 0; padding: 26px 14px 15px; background: var(--rail); color: #f8faf3; }
.rail .brand { padding-inline: 6px; }
.rail .brand span { color: var(--rail-muted); }
.rail nav { display: grid; gap: 4px; }
.rail nav a, .rail-exit { display: flex; align-items: center; gap: 9px; min-height: 38px; padding: 6px 9px; border: 1px solid transparent; border-radius: 9px; color: var(--rail-muted); text-decoration: none; font-size: 12.5px; font-weight: 680; }
.rail nav a:hover, .rail-exit:hover { color: #fff; background: #263d31; }
.rail nav a[aria-current] { color: #f7fcf2; background: #314a3b; border-color: #3f5a47; }
.rail nav a[aria-current] svg { color: var(--lime); }
.rail a:focus-visible { outline-color: var(--lime); }
.icon { width: 17px; height: 17px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; flex: none; }
.rail-bottom { margin-top: auto; border-top: 1px solid #3e5447; padding-top: 7px; }
.rail-exit { width: 100%; }
.workspace { min-width: 0; width: 100%; max-width: 1500px; margin-inline: auto; padding: 29px clamp(17px, 3vw, 48px) 21px; }
.cover { display: flex; justify-content: space-between; align-items: flex-end; flex-wrap: wrap; gap: 11px; margin: 0 0 19px; }
.cover h1 { font-size: clamp(33px, 3.8vw, 53px); font-weight: 795; letter-spacing: -.066em; line-height: 1.08; }
.cover p:last-child { color: var(--muted); font-size: 13px; margin-top: 6px; }
.stack { display: grid; gap: 17px; }
.card { min-width: 0; border: 1px solid var(--line); border-radius: var(--radius); background: var(--paper); padding: clamp(14px, 1.7vw, 24px); box-shadow: var(--shadow); }
.card h2 { font-size: clamp(19px, 2vw, 25px); font-weight: 785; letter-spacing: -.049em; line-height: 1.22; }
.card h3 { font-size: 14px; letter-spacing: -.02em; }
.card-head { display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 8px; margin-bottom: 13px; }
.card-head .hint { margin-top: 3px; }
.hint { color: var(--muted); font-size: 12px; }
.summary { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 9px; }
.summary > div { min-width: 0; background: var(--paper); border: 1px solid var(--line); border-radius: 12px; padding: 10px 13px; box-shadow: var(--shadow); }
.summary > div.emphasis { background: #e8efd9; border-color: #d8e2cb; }
.summary dt { display: flex; align-items: center; gap: 6px; color: var(--muted); font-size: 11.5px; font-weight: 730; }
.summary dt .icon { width: 14px; height: 14px; color: var(--forest); }
.summary dd { font-size: clamp(20px, 2.2vw, 28px); font-weight: 800; letter-spacing: -.055em; overflow-wrap: anywhere; line-height: 1.4; }
.summary small { color: var(--muted); display: block; line-height: 1.3; }
.release-layout { display: grid; grid-template-columns: minmax(0, 1.07fr) minmax(0, 1fr); gap: 12px; }
.release-pane, .adoption, .form-panel { min-width: 0; border: 1px solid var(--line); border-radius: 12px; padding: 12px; background: var(--quiet); }
.release-pane { background: #e8efdf; }
.release-pane h3 { margin: 5px 0 1px; font-size: 25px; font-weight: 800; letter-spacing: -.05em; overflow-wrap: anywhere; }
.release-pane p { font-size: 12px; overflow-wrap: anywhere; }
.release-pane .mono { color: var(--forest); font-size: 11.5px; }
.release-meta { display: flex; gap: 4px 11px; flex-wrap: wrap; margin-top: 6px; color: var(--muted); font-size: 11.5px; }
.adoption .hint { margin: 2px 0 7px; }
#adoption-bar { display: flex; min-height: 7px; overflow: hidden; border-radius: 6px; background: var(--tint); margin-bottom: 7px; }
#adoption-bar span { flex-basis: 0; min-width: 0; }
.stats-legend { display: flex; flex-wrap: wrap; gap: 5px 10px; padding: 0; margin: 0; list-style: none; font-size: 11px; color: var(--muted); }
.stats-legend li { display: inline-flex; align-items: center; gap: 4px; }
.stats-legend b { color: var(--ink); }
.stats-legend i { width: 7px; height: 7px; border-radius: 50%; background: var(--mark); }
.current, .known { --mark: #397657; } .behind { --mark: #bc9358; } .ahead { --mark: #627c8c; } .unknown { --mark: #a9afaa; }
#adoption-bar span { background: var(--mark); }
.form-panels { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-top: 12px; }
.form-panel { display: grid; align-content: start; gap: 9px; background: #fafbf7; }
.form-panel > .btn { justify-self: start; }
.field { display: grid; gap: 4px; min-width: 0; }
.field label, .lab { color: var(--ink); font-size: 12px; font-weight: 720; }
.inp { width: 100%; min-width: 0; min-height: 36px; padding: 6px 8px; border: 1px solid var(--border); border-radius: 8px; background: var(--paper); color: var(--ink); font-size: 12.5px; }
.inp::placeholder { color: var(--muted); opacity: 1; }
textarea.inp { resize: vertical; min-height: 68px; line-height: 1.5; }
input[type=file].inp { font-size: 11.5px; }
input[type=file].inp::file-selector-button { border: none; border-radius: 4px; background: var(--tint); color: var(--forest); font: inherit; font-weight: 720; padding: 4px 5px; cursor: pointer; }
.file-control.ready { display: flex; position: relative; align-items: center; gap: 7px; min-height: 36px; padding: 4px; border: 1px solid var(--border); border-radius: 8px; background: var(--paper); }
.file-control.ready:focus-within { outline: 2px solid var(--focus); outline-offset: 3px; }
.file-control.ready input { position: absolute; width: 1px; min-width: 0; height: 1px; min-height: 0; padding: 0; opacity: 0; }
.file-control .file-pick { flex: none; min-height: 27px; cursor: pointer; }
.file-name { min-width: 0; color: var(--muted); font-size: 11.5px; overflow-wrap: anywhere; }
.upload-transfer { display: grid; gap: 4px; padding: 7px 9px; border: 1px solid var(--line); border-radius: 8px; background: var(--paper); }
.upload-transfer p { font-size: 11.5px; }
.upload-transfer .transfer-message { font-weight: 690; color: var(--forest); }
.upload-transfer.error .transfer-message { color: var(--red); }
.upload-transfer progress { width: 100%; height: 14px; accent-color: var(--forest); }
.upload-transfer .transfer-meta { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 3px 8px; color: var(--muted); }
#upload-numbers { font-weight: 690; font-variant-numeric: tabular-nums; }
#upload-refresh { justify-self: start; }
#upload-submit:disabled { opacity: .65; cursor: default; }
.field-meta { display: flex; justify-content: space-between; align-items: start; gap: 6px; color: var(--muted); font-size: 10.5px; }
.counter { white-space: nowrap; }
.counter.over { color: var(--red); font-weight: 700; }
.version-fields, .security-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.details { margin-top: 9px; padding: 8px 10px; border: 1px solid var(--line); border-radius: 9px; background: var(--quiet); }
.details summary, .preview summary { color: var(--forest); font-size: 12px; font-weight: 750; cursor: pointer; }
.details ol { margin: 6px 0 2px; padding-left: 18px; color: var(--muted); font-size: 12px; }
.details li + li { margin-top: 4px; }
.kbd { display: inline; padding: 1px 4px; border-radius: 4px; background: var(--tint); color: var(--forest); font: 11.5px/1.6 var(--mono); overflow-wrap: anywhere; }
.preview { color: var(--muted); }
.preview p { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 96px; overflow: auto; padding: 6px 7px; margin-top: 4px; border-left: 2px solid var(--border); font-size: 11.5px; }
.btn { display: inline-flex; justify-content: center; align-items: center; gap: 5px; min-height: 35px; padding: 5px 10px; border: 1px solid var(--border); border-radius: 8px; background: var(--paper); color: var(--forest); text-decoration: none; font-size: 12px; font-weight: 720; white-space: normal; text-align: center; line-height: 1.3; }
.btn:hover { background: var(--tint); }
.btn .icon { width: 14px; height: 14px; }
.btn.primary { background: var(--forest); border-color: var(--forest); color: #fff; }
.btn.primary:hover { background: #103c27; }
.btn.sm { min-height: 29px; padding: 4px 7px; font-size: 11px; }
.btn.danger { background: #fbf0ed; border-color: #e4c2bb; color: var(--red); }
.btn.danger:hover { background: #f3e1de; }
.btn.success { background: #e7f0e4; border-color: #c1d3bc; }
.actions, .row { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }
.row { gap: 8px; }
.row.form-row { align-items: end; }
.stack .alert { margin: 0; }
.alert { border: 1px solid #c8daca; background: #e9f2e8; border-radius: 8px; padding: 8px 10px; color: var(--forest); font-size: 12.5px; overflow-wrap: anywhere; }
.alert.err { color: var(--red); background: #fbefec; border-color: #e4c2bb; }
.login .alert { margin-bottom: 11px; }
.workspace > .alert { margin-bottom: 13px; }
.pill { display: inline-flex; align-items: center; gap: 4px; border-radius: 5px; background: var(--tint); color: var(--forest); padding: 2px 6px; font-size: 10.5px; font-weight: 730; line-height: 1.5; }
.pill::before { content: ""; width: 5px; height: 5px; border-radius: 50%; background: currentColor; flex: none; }
.pill.off { background: #f7e8e5; color: var(--red); }
.pill.warn { background: #f4ebd9; color: var(--amber); }
.pill.dim { color: var(--muted); background: var(--quiet); }
.pill.blue { color: var(--blue); background: #e6edf1; }
.filter-tools { display: grid; grid-template-columns: minmax(180px, 2fr) minmax(117px, .8fr) minmax(117px, .8fr) auto; gap: 6px; align-items: end; margin-bottom: 5px; }
.filter-count { margin: 3px 0 8px; color: var(--muted); min-height: 17px; font-size: 11.5px; }
.table-wrap { min-width: 0; overflow: auto; border: 1px solid var(--line); border-radius: 10px; background: var(--paper); }
.table-wrap:focus-visible { outline-offset: 1px; }
table { width: 100%; min-width: 710px; border-collapse: collapse; font-size: 12px; }
th, td { text-align: left; vertical-align: middle; padding: 8px; border-bottom: 1px solid var(--line); }
th { color: var(--muted); font-size: 10.5px; font-weight: 780; background: var(--quiet); }
tr:last-child td { border-bottom: 0; }
tr:hover td { background: #f8faf4; }
td:first-child { overflow-wrap: anywhere; }
.table-hint { display: none; margin: 2px 0 5px; font-size: 11px; color: var(--muted); }
.empty { padding: 14px 8px; text-align: center; color: var(--muted); }
.device-identity { display: grid; gap: 0; }
.device-identity small { max-width: 110px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.switch { display: flex; align-items: center; position: relative; border: 0; border-radius: 12px; width: 37px; height: 22px; background: #62766b; }
.switch::after { position: absolute; content: ""; inset: 3px auto 3px 3px; width: 16px; background: var(--paper); border-radius: 50%; }
.switch[aria-checked=true] { background: var(--forest); }
.switch[aria-checked=true]::after { inset-inline: auto 3px; }
.license-controls { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 9px; margin-bottom: 10px; }
.license-controls .form-panel { gap: 6px; }
.license-mode { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 4px; }
.license-mode .btn { width: 100%; }
.mode-field { width: min(100%, 86px); }
.field.grow { flex: 1 1 110px; }
.report-tools { display: flex; justify-content: space-between; align-items: end; gap: 8px; flex-wrap: wrap; margin-bottom: 7px; }
.report-tools input { max-width: 62px; }
.report-device { margin-top: 8px; border: 1px solid var(--line); border-radius: 9px; overflow: hidden; }
.report-header { display: flex; justify-content: space-between; gap: 5px; flex-wrap: wrap; align-items: center; padding: 5px 8px; background: var(--quiet); }
.report-header > b { overflow-wrap: anywhere; }
.report-list { max-height: 570px; overflow-y: auto; }
.rep { display: grid; gap: 5px; padding: 8px; border-top: 1px solid var(--line); }
.rep-meta, .rep-det, .rep-foot { display: flex; flex-wrap: wrap; gap: 4px 7px; align-items: center; font-size: 11px; color: var(--muted); }
.rep-meta .rep-len, .rep-foot .btn { margin-left: auto; }
.rep-det span { background: var(--quiet); border: 1px solid var(--line); border-radius: 4px; padding: 2px 4px; overflow-wrap: anywhere; }
.rep-det b { color: var(--ink); }
.rep-text { max-height: 246px; overflow: auto; margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; color: var(--ink); background: var(--quiet); border: 1px solid var(--line); border-radius: 7px; padding: 7px 9px; font: 12px/1.6 var(--font); }
.foot { padding: 12px 0 0; margin-top: 19px; border-top: 1px solid var(--line); color: var(--muted); text-align: center; font-size: 11px; }
@media (max-width: 1120px) { .dashboard { grid-template-columns: 179px minmax(0, 1fr); } .table-hint { display: block; } }
@media (max-width: 860px) {
  .dashboard { display: block; }
  .rail { position: static; height: auto; display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 6px; padding: 10px 12px; }
  .rail nav { grid-row: 2; grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: 2px; }
  .rail nav a { min-height: 31px; padding: 3px 6px; font-size: 11px; gap: 4px; }
  .rail nav .icon, .rail-exit .icon { width: 14px; height: 14px; }
  .rail-bottom { border-top: 0; padding-top: 0; margin-top: 0; align-self: center; }
  .rail-exit { padding: 3px 5px; min-height: 33px; }
  .workspace { padding-top: 13px; }
}
@media (max-width: 640px) {
  .workspace { padding-inline: 10px; }
  .cover { margin-bottom: 12px; gap: 7px; }
  .stack { gap: 10px; }
  .summary { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 5px; }
  .summary > div { padding: 6px 8px; }
  .release-layout, .form-panels, .license-controls, .security-grid { grid-template-columns: minmax(0, 1fr); gap: 6px; }
  .filter-tools { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .filter-tools > .field:first-child { grid-column: 1 / -1; }
  .filter-tools > .btn { justify-self: start; }
}
@media (max-width: 345px) { .version-fields { grid-template-columns: minmax(0, 1fr); } }

</style>
</head>
<body>
<?php if (!$auth): ?>
<main class="login-wrap">
  <div class="login">
    <div class="brand"><div class="logo" aria-hidden="true"><svg viewBox="0 0 32 32"><path class="lg-body" d="M25.32 12.74 L24.63 14.45 L26.38 15.33 L25.19 16.80 L26.60 18.09 L25.00 19.19 L25.95 20.79 L24.09 21.44 L24.50 23.22 L22.52 23.36 L22.37 25.18 L20.42 24.80 L19.71 26.50 L17.96 25.64 L16.76 27.09 L15.34 25.81 L13.74 26.90 L12.78 25.30 L10.91 25.93 L10.48 24.15 L8.49 24.27 L8.63 22.45 L6.68 22.06 L7.37 20.35 L5.62 19.47 L6.81 18.00 L5.40 16.71 L7.00 15.61 L6.05 14.01 L7.91 13.36 L7.50 11.58 L9.48 11.44 L9.63 9.62 L11.58 10.00 L12.29 8.30 L14.04 9.16 L15.24 7.71 L16.66 8.99 L18.26 7.90 L19.22 9.50 L21.09 8.87 L21.52 10.65 L23.51 10.53 L23.37 12.35 Z"/><path class="lg-seam" d="M13.2 10.5c-2.4 4.6-2.4 9.8 0 14.4M18.8 10.5c2.4 4.6 2.4 9.8 0 14.4"/><path class="lg-stem" d="M16 9.6V5.4"/><path class="lg-leaf" d="M16.6 6.6l5.4-2.2-1.8 4.3z"/></svg></div><div><b>Kolak Durian</b><span>Dashboard admin</span></div></div>
    <?php if ($forgotStage === 'request'): ?>
      <h1>Lupa password</h1>
      <p class="hint">Kirim kode OTP ke email pemulihan Anda.</p>
      <?php if ($msg): ?><p class="alert <?=h($msgType)?>" role="status"><?=h($msg)?></p><?php endif; ?>
      <form method="post">
        <input type="hidden" name="do" value="forgot">
        <button class="btn primary" type="submit">Kirim OTP ke email</button>
      </form>
      <div class="login-links"><a href="admin.php">Kembali ke login</a></div>
    <?php elseif ($forgotStage === 'otp'): ?>
      <h1>Masukkan kode OTP</h1>
      <p class="hint">Cek kotak masuk atau spam untuk membuat password baru.</p>
      <?php if ($msg): ?><p class="alert <?=h($msgType)?>" role="status"><?=h($msg)?></p><?php endif; ?>
      <form method="post">
        <input type="hidden" name="do" value="reset_password">
        <div class="field"><label for="otp">Kode OTP</label><input class="inp" id="otp" name="otp" inputmode="numeric" autocomplete="one-time-code" maxlength="6" required autofocus></div>
        <div class="field"><label for="reset-password">Password baru</label><input class="inp" id="reset-password" type="password" name="new_password" minlength="6" autocomplete="new-password" required></div>
        <button class="btn primary" type="submit">Simpan password baru</button>
      </form>
      <div class="login-links"><a href="?forgot=1">Minta OTP lagi</a><a href="admin.php">Kembali ke login</a></div>
    <?php else: ?>
      <h1>Masuk ke dashboard</h1>
      <p class="hint">Kelola perangkat, lisensi, dan pembaruan Kolak Durian.</p>
      <?php if ($msg): ?><p class="alert <?=h($msgType)?>" role="status"><?=h($msg)?></p><?php endif; ?>
      <form method="post">
        <input type="hidden" name="do" value="login">
        <div class="field"><label for="admin-password">Password admin</label><input class="inp" id="admin-password" type="password" name="password" autocomplete="current-password" required autofocus></div>
        <button class="btn primary" type="submit">Masuk</button>
      </form>
      <div class="login-links"><a href="?forgot=1">Lupa password?</a></div>
    <?php endif; ?>
  </div>
</main>
<?php else: ?>
<a class="skip" href="#main">Lewati ke isi</a>
<div class="dashboard">
  <aside class="rail">
    <div class="brand"><div class="logo" aria-hidden="true"><svg viewBox="0 0 32 32"><path class="lg-body" d="M25.32 12.74 L24.63 14.45 L26.38 15.33 L25.19 16.80 L26.60 18.09 L25.00 19.19 L25.95 20.79 L24.09 21.44 L24.50 23.22 L22.52 23.36 L22.37 25.18 L20.42 24.80 L19.71 26.50 L17.96 25.64 L16.76 27.09 L15.34 25.81 L13.74 26.90 L12.78 25.30 L10.91 25.93 L10.48 24.15 L8.49 24.27 L8.63 22.45 L6.68 22.06 L7.37 20.35 L5.62 19.47 L6.81 18.00 L5.40 16.71 L7.00 15.61 L6.05 14.01 L7.91 13.36 L7.50 11.58 L9.48 11.44 L9.63 9.62 L11.58 10.00 L12.29 8.30 L14.04 9.16 L15.24 7.71 L16.66 8.99 L18.26 7.90 L19.22 9.50 L21.09 8.87 L21.52 10.65 L23.51 10.53 L23.37 12.35 Z"/><path class="lg-seam" d="M13.2 10.5c-2.4 4.6-2.4 9.8 0 14.4M18.8 10.5c2.4 4.6 2.4 9.8 0 14.4"/><path class="lg-stem" d="M16 9.6V5.4"/><path class="lg-leaf" d="M16.6 6.6l5.4-2.2-1.8 4.3z"/></svg></div><div><b>Kolak Durian</b><span>Dashboard admin</span></div></div>
    <nav aria-label="Navigasi admin" id="admin-nav">
      <a href="#ringkasan" aria-current="location"><?=admin_icon($symbols['overview'])?>Ringkasan</a>
      <a href="#pembaruan"><?=admin_icon($symbols['release'])?>Pembaruan</a>
      <a href="#perangkat"><?=admin_icon($symbols['devices'])?>Perangkat</a>
      <a href="#lisensi"><?=admin_icon($symbols['license'])?>Lisensi</a>
      <a href="#aktivitas"><?=admin_icon($symbols['reports'])?>Aktivitas</a>
      <a href="#keamanan"><?=admin_icon($symbols['security'])?>Keamanan</a>
    </nav>
    <div class="rail-bottom"><a class="rail-exit" href="?logout=1"><?=admin_icon($symbols['exit'])?>Keluar</a></div>
  </aside>

  <main class="workspace" id="main" tabindex="-1">
    <header class="cover" id="ringkasan">
      <div>
        <h1>Dashboard admin</h1>
        <p>Kelola rilis, penggunaan perangkat, dan lisensi.</p>
      </div>
      <form method="get" action="admin.php" class="row form-row zone-form">
        <div class="field"><label for="admin-zone">Zona waktu</label><select class="inp" id="admin-zone" name="tz">
          <?php foreach ($adminZones as $zone => $label): ?>
            <option value="<?=h($zone)?>"<?=$adminZone === $zone ? ' selected' : ''?>><?=h($label)?></option>
          <?php endforeach; ?>
        </select></div>
        <button class="btn" type="submit">Terapkan</button>
      </form>
    </header>
    <?php if ($msg): ?><p class="alert <?=h($msgType)?>" role="status"><?=h($msg)?></p><?php endif; ?>
    <div class="stack">
      <dl class="summary" aria-label="Ringkasan admin">
        <div class="emphasis"><dt><?=admin_icon($symbols['release'])?>Installer aktif</dt><dd><?=$inst ? 'v' . h($inst['version']) : '—'?></dd><small><?=$inst ? 'Tersedia di server' : 'Belum tersedia'?></small></div>
        <div><dt><?=admin_icon($symbols['devices'])?>Perangkat diizinkan</dt><dd><?=$active?></dd><small><?=count($devices)?> perangkat terdaftar</small></div>
        <div><dt><?=admin_icon($symbols['license'])?>Kode lisensi</dt><dd><?=count($licenses)?></dd><small><?=$mode === 'all' ? 'Wajib untuk semua' : ($mode === 'per_device' ? 'Diatur per perangkat' : 'Lisensi tidak wajib')?></small></div>
        <div><dt><?=admin_icon($symbols['reports'])?>Aktivitas prompt</dt><dd><?=$report_error ? '—' : $totalReports?></dd><small><?=$report_error ? 'Riwayat tidak dapat dibaca' : 'Retensi ' . (int)$s['report_retention_days'] . ' hari'?></small></div>
      </dl>

      <section class="card" id="pembaruan" aria-labelledby="update-title">
        <div class="card-head">
          <div><h2 id="update-title">Pembaruan &amp; installer</h2><p class="hint">Terbitkan installer dan pantau versi aplikasi yang digunakan.</p></div>
          <?php if ($minimum === null && $s['min_version'] !== '0.0.0'): ?>
            <span class="pill warn">Periksa versi minimum</span>
          <?php elseif ($minimum !== null && $minimum !== '0.0.0'): ?>
            <span class="pill">Wajib untuk versi di bawah v<?=h($minimum)?></span>
          <?php else: ?>
            <span class="pill dim">Pembaruan opsional</span>
          <?php endif; ?>
        </div>
        <div class="release-layout">
          <div class="release-pane">
            <?php if ($inst): ?>
              <span class="pill">Installer aktif</span>
              <h3>v<?=h($inst['version'])?></h3>
              <p class="mono"><?=h($inst['file'])?></p>
              <p class="release-meta"><span><?=h(number_format($inst['size'] / 1048576, 1, ',', '.'))?> MB</span><span><?=h(dt($inst['mtime']))?></span></p>
            <?php else: ?>
              <span class="pill warn">Installer belum tersedia</span>
              <h3>—</h3>
              <p>Unggah file <code>.exe</code> agar perangkat dapat mengambil pembaruan.</p>
            <?php endif; ?>
          </div>
          <div class="adoption">
            <h3>Adopsi versi</h3>
            <p class="hint"><?=$inst && $known > 0 ? h("$onRelease dari $known perangkat diizinkan dengan versi tercatat sudah di versi aktif atau lebih baru.") : ($inst ? 'Belum ada versi tercatat dari perangkat yang diizinkan.' : 'Perbandingan versi menunggu installer aktif.')?></p>
            <?php if ($inst && $active > 0): ?>
              <div id="adoption-bar" aria-hidden="true"><?php foreach ($shownCategories as $category): ?>
                <span class="<?=h($category)?>" style="flex-grow: <?=$versionCounts[$category]?>"></span>
              <?php endforeach; ?></div>
            <?php endif; ?>
            <ul class="stats-legend" aria-label="Distribusi versi perangkat yang diizinkan">
              <?php foreach ($shownCategories as $category): ?>
                <li class="<?=h($category)?>"><i aria-hidden="true"></i><?=h($versionLabels[$category])?> <b><?=$versionCounts[$category]?></b></li>
              <?php endforeach; ?>
            </ul>
          </div>
        </div>
        <div class="form-panels">
          <form method="post" action="admin.php" enctype="multipart/form-data" class="form-panel" id="installer-form">
            <input type="hidden" name="do" value="upload_installer">
            <input type="hidden" name="csrf" value="<?=h($uploadCsrf)?>">
            <h3>Unggah installer</h3>
            <div class="field">
              <label for="installer" id="installer-label">File installer (.exe)</label>
              <div class="file-control">
                <input class="inp" id="installer" type="file" name="installer" accept=".exe" required aria-labelledby="installer-label" aria-describedby="installer-limit">
                <label for="installer" class="btn sm file-pick" hidden>Pilih file</label>
                <span class="file-name" aria-live="polite" hidden>Belum ada file</span>
              </div>
            </div>
            <p class="hint" id="installer-limit">Nama file memuat versi x.y.z. Batas unggah <?=h(ini_get('upload_max_filesize'))?>, batas kiriman <?=h(ini_get('post_max_size'))?>.</p>
            <div class="field">
              <label for="upload-changelog">Catatan perubahan (opsional)</label>
              <textarea class="inp" id="upload-changelog" name="changelog" data-changelog aria-describedby="upload-counter" placeholder="Tulis perubahan yang akan dilihat pengguna."></textarea>
              <div class="field-meta"><span>Kosongkan untuk memakai catatan saat ini.</span><span class="counter" id="upload-counter" data-counter>0 / 2000 byte</span></div>
            </div>
            <details class="preview"><summary>Pratinjau catatan unggahan</summary><p data-preview><?=h($s['changelog'] !== '' ? $s['changelog'] : 'Belum ada catatan.')?></p></details>
            <button class="btn primary" type="submit" id="upload-submit"><?=admin_icon($symbols['release'])?>Unggah installer</button>
            <div class="upload-transfer" id="upload-transfer" hidden>
              <p class="transfer-message" id="upload-message" role="status"></p>
              <progress max="100" id="upload-meter" aria-label="Progres pengiriman installer"></progress>
              <div class="transfer-meta"><p id="upload-numbers"></p><p id="upload-eta"></p></div>
              <a class="btn sm" id="upload-refresh" href="admin.php#pembaruan" hidden>Lihat rilis aktif</a>
            </div>
          </form>
          <form method="post" class="form-panel">
            <input type="hidden" name="do" value="set_update">
            <h3>Informasi pembaruan</h3>
            <div class="version-fields">
              <div class="field"><label for="latest-version">Versi terbaru (metadata)</label><input class="inp mono" id="latest-version" name="latest_version" value="<?=h($s['latest_version'])?>" placeholder="1.6.9" required></div>
              <div class="field"><label for="minimum-version">Versi minimum wajib</label><input class="inp mono" id="minimum-version" name="min_version" value="<?=h($s['min_version'])?>" placeholder="0.0.0"></div>
            </div>
            <p class="hint">Versi minimum hanya berlaku jika tidak melebihi installer aktif. Isi <code>0.0.0</code> untuk pembaruan opsional.</p>
            <div class="field">
              <label for="update-changelog">Catatan perubahan</label>
              <textarea class="inp" id="update-changelog" name="changelog" data-changelog aria-describedby="update-counter"><?=h($s['changelog'])?></textarea>
              <div class="field-meta"><span>Ditampilkan di aplikasi saat ada pembaruan.</span><span class="counter" id="update-counter" data-counter><?=strlen((string)$s['changelog'])?> / 2000 byte</span></div>
            </div>
            <details class="preview"><summary>Pratinjau catatan pembaruan</summary><p data-preview><?=h($s['changelog'] !== '' ? $s['changelog'] : 'Belum ada catatan.')?></p></details>
            <button class="btn" type="submit">Simpan informasi</button>
          </form>
        </div>
        <div class="form-panels">
          <?php foreach (SKILLS as $kind => $meta): $skillNow = $skillsNow[$kind] ?? null; $fid = 'skill-file-' . $kind; ?>
          <form method="post" action="admin.php#pembaruan" enctype="multipart/form-data" class="form-panel" id="skill-form-<?=h($kind)?>">
            <input type="hidden" name="do" value="upload_skill">
            <input type="hidden" name="kind" value="<?=h($kind)?>">
            <input type="hidden" name="csrf" value="<?=h($uploadCsrf)?>">
            <h3><?=h($meta['label'])?></h3>
            <?php if ($skillNow): ?>
              <p><span class="pill">Skill aktif</span> <b>v<?=h($skillNow['version'])?></b> · <span class="mono"><?=h($skillNow['file'])?></span></p>
              <p class="release-meta"><span><?=h(number_format($skillNow['size'] / 1024, 0, ',', '.'))?> KB</span><span><?=h(dt($skillNow['mtime']))?></span></p>
            <?php else: ?>
              <p><span class="pill warn">Skill belum tersedia</span></p>
            <?php endif; ?>
            <div class="field">
              <label for="<?=h($fid)?>">File skill (.zip)</label>
              <input class="inp" id="<?=h($fid)?>" type="file" name="skill" accept=".zip,application/zip" required aria-describedby="<?=h($fid)?>-hint">
            </div>
            <p class="hint" id="<?=h($fid)?>-hint">Nama file memuat versi, mis. <code><?=h($meta['example'])?></code>. Maks. 20 MB. Skill lama diganti, dan aplikasi pengguna langsung menampilkan versi baru di kartu <?=h($meta['label'])?>.</p>
            <button class="btn primary" type="submit"><?=admin_icon($symbols['release'])?>Terbitkan skill</button>
          </form>
          <?php endforeach; ?>
        </div>
        <details class="details">
          <summary>Unggah lewat cPanel File Manager</summary>
          <ol>
            <li>Buka folder <code class="kbd">public_html/kt/dl/<?=h($s['dl_token'] ?: 'x')?></code>.</li>
            <li>Unggah installer sebagai <code class="kbd">KolakDurian-Setup-x.x.x.upload</code>. Progresnya tampil di File Manager.</li>
            <li>Setelah unggahan selesai, ganti ekstensi menjadi <code class="kbd">.exe</code>. Muat ulang halaman ini untuk memeriksa installer aktif sebelum menghapus file lama.</li>
          </ol>
        </details>
      </section>


      <section class="card" id="perangkat" aria-labelledby="devices-title">
        <div class="card-head">
          <div><h2 id="devices-title">Perangkat</h2><p class="hint">Satu hari aktif tercatat setiap tanggal WITA saat aplikasi terhubung ke server dan mendapat izin akses.</p></div>
          <span class="pill dim"><?=count($devices)?> terdaftar</span>
        </div>
        <div class="filter-tools" id="device-filters" hidden>
          <div class="field"><label for="device-search">Cari perangkat</label><input class="inp" id="device-search" type="search" placeholder="Nama, ID, atau versi"></div>
          <div class="field"><label for="device-status">Status</label><select class="inp" id="device-status"><option value="">Semua status</option><option value="allowed">Diizinkan</option><option value="license_required">Perlu lisensi</option><option value="terminated">Dihentikan</option></select></div>
          <div class="field"><label for="device-version">Versi</label><select class="inp" id="device-version"><option value="">Semua versi</option>
            <?php foreach ($shownCategories as $category): ?><option value="<?=h($category)?>"><?=h($versionLabels[$category])?></option><?php endforeach; ?>
          </select></div>
          <button type="button" class="btn" id="reset-filters">Reset filter</button>
        </div>
        <p class="filter-count" id="device-count" aria-live="polite" hidden></p>
        <p class="table-hint">Geser tabel untuk melihat semua kolom.</p>
        <div class="table-wrap" tabindex="0" role="region" aria-label="Tabel perangkat">
          <table aria-label="Perangkat terdaftar">
            <thead><tr><th scope="col">Perangkat</th><th scope="col">Versi</th><th scope="col">Hari aktif</th><th scope="col">IP &amp; lokasi</th><th scope="col">Lisensi</th><?php if ($mode === 'per_device'): ?><th scope="col">Wajib lisensi</th><?php endif; ?><th scope="col">Status</th><th scope="col">Tindakan</th></tr></thead>
            <tbody>
            <?php foreach ($devices as $id => $d):
                $name = (string)($d['name'] ?? '');
                $version = (string)($d['version'] ?? '');
                $versionCategory = $versionCategories[$id];
                $reason = $accessReasons[$id];
                $stopped = $reason === 'terminated';
                $status = $stopped ? 'Dihentikan' : ($reason === 'license_required' ? 'Perlu lisensi' : 'Diizinkan');
                $recordedDays = is_numeric($d['active_days'] ?? null) && (int)$d['active_days'] > 0 ? (int)$d['active_days'] : null;
                $recordedSince = admin_active_since($d['active_since'] ?? null);
                $lastActiveAt = (int)($d['last_active_at'] ?? 0);
                $lastContactAt = (int)($d['last_seen'] ?? 0);
                $age = admin_count_days($d['first_seen'] ?? null, $today);
                $requireLicense = !empty($d['require_license']);
                $ipNow = (string)($d['ip'] ?? '');
                $geoRow = $geo[$ipNow] ?? null;
                $place = geo_label(is_array($geoRow) ? $geoRow : null);
                $isp = is_array($geoRow) && empty($geoRow['fail']) ? (string)($geoRow['isp'] ?? '') : '';
            ?>
              <tr data-device-row data-search="<?=h("$name $id $version $place $isp")?>" data-status="<?=h($reason ?: 'allowed')?>" data-version="<?=h($versionCategory)?>">
                <td><div class="device-identity"><b><?=h($name ?: '(tanpa nama)')?></b><small class="mono mut" title="<?=h($id)?>"><?=h($id)?></small></div></td>
                <td><?php if ($versionCategory === 'unknown'): ?><span class="pill dim" title="<?=h($version)?>">Belum diketahui</span>
                    <?php else: ?><span class="kbd">v<?=h($version)?></span><?php endif; ?></td>
                <td>
                  <?php if ($recordedDays !== null): ?>
                    <b><?=$recordedDays?> hari</b>
                    <?php if ($recordedSince !== '—'): ?><br><small class="mut">Dicatat mulai <?=h($recordedSince)?> WITA</small><?php endif; ?>
                  <?php else: ?><span class="mut">Belum tercatat</span><?php endif; ?>
                  <?php if ($lastActiveAt > 0): ?><br><small class="mut" title="<?=h(ago($lastActiveAt))?>">Terakhir aktif <?=h(dt($lastActiveAt))?></small>
                  <?php elseif ($lastContactAt > 0): ?><br><small class="mut">Kontak terakhir <?=h(dt($lastContactAt))?></small><?php endif; ?>
                  <?php if ($age !== null): ?><br><small class="mut" title="<?=h(dt($d['first_seen']))?>">Terdaftar <?=$age?> hari</small><?php endif; ?>
                </td>
                <td class="small"><span class="mono"><?=h($ipNow ?: '—')?></span>
                  <?php if ($place !== ''): ?><br><span title="Perkiraan dari alamat IP (tingkat kota, bisa meleset)"><?=h($place)?></span><?php endif; ?>
                  <?php if ($isp !== ''): ?><br><small class="mut"><?=h($isp)?></small><?php endif; ?>
                </td>
                <td class="mono small"><?=h(($d['license'] ?? '') ?: '—')?></td>
                <?php if ($mode === 'per_device'): ?>
                  <td><form method="post">
                    <input type="hidden" name="do" value="device"><input type="hidden" name="id" value="<?=h($id)?>">
                    <button type="submit" class="switch" role="switch" aria-checked="<?=$requireLicense ? 'true' : 'false'?>" aria-label="Wajib lisensi untuk <?=h($name ?: $id)?>" name="act" value="<?=$requireLicense ? 'req_off' : 'req_on'?>"></button>
                  </form></td>
                <?php endif; ?>
                <td><span class="pill <?=$stopped ? 'off' : ($reason === 'license_required' ? 'warn' : '')?>"><?=h($status)?></span></td>
                <td><form method="post" class="actions">
                  <input type="hidden" name="do" value="device"><input type="hidden" name="id" value="<?=h($id)?>">
                  <?php if (!$stopped): ?><button type="submit" class="btn sm danger" name="act" value="terminate">Hentikan</button>
                  <?php else: ?><button type="submit" class="btn sm success" name="act" value="activate">Aktifkan</button><?php endif; ?>
                  <button type="submit" class="btn sm" name="act" value="delete" data-confirm="Hapus perangkat ini?">Hapus</button>
                  <?php $logCount = count(device_logs($id)); ?>
                  <a class="btn sm" href="admin.php?log=<?=h($id)?>"><?=$logCount ? "Log ($logCount)" : 'Log'?></a>
                </form></td>
              </tr>
            <?php endforeach; ?>
            <tr id="device-empty"<?=$devices ? ' hidden' : ''?>><td colspan="<?=$mode === 'per_device' ? 8 : 7?>" class="empty"><?=$devices ? 'Tidak ada perangkat yang cocok dengan filter.' : 'Belum ada perangkat terdaftar.'?></td></tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="card" id="lisensi" aria-labelledby="licenses-title">
        <div class="card-head"><div><h2 id="licenses-title">Lisensi</h2><p class="hint">Atur kewajiban lisensi dan kelola kode akses perangkat.</p></div></div>
        <div class="license-controls">
          <div class="form-panel">
            <h3>Mode lisensi</h3>
            <div class="license-mode" aria-label="Mode lisensi" role="group">
              <?php foreach (['off' => 'Mati', 'all' => 'Semua', 'per_device' => 'Per perangkat'] as $keyMode => $modeLabel): ?>
                <form method="post"><input type="hidden" name="do" value="set_mode"><input type="hidden" name="mode" value="<?=h($keyMode)?>">
                  <button type="submit" class="btn<?=$mode === $keyMode ? ' primary' : ''?>" aria-pressed="<?=$mode === $keyMode ? 'true' : 'false'?>"><?=h($modeLabel)?></button>
                </form>
              <?php endforeach; ?>
            </div>
            <p class="hint"><?=
                $mode === 'all' ? 'Semua perangkat wajib mengaktifkan kode lisensi.' :
                ($mode === 'per_device' ? 'Gunakan sakelar di tabel perangkat untuk menentukan perangkat yang wajib memakai lisensi.' : 'Perangkat dapat menggunakan aplikasi tanpa kode lisensi.')
            ?></p>
          </div>
          <form method="post" class="form-panel">
            <input type="hidden" name="do" value="new_license">
            <h3>Buat kode lisensi</h3>
            <div class="row form-row">
              <div class="field mode-field"><label for="max-devices">Maks. perangkat</label><input class="inp" id="max-devices" name="max_devices" type="number" min="1" value="1" required></div>
              <div class="field grow"><label for="license-note">Catatan (opsional)</label><input class="inp" id="license-note" name="note" maxlength="80" placeholder="Nama penerima"></div>
              <button type="submit" class="btn primary">Buat kode</button>
            </div>
          </form>
        </div>
        <p class="table-hint">Geser tabel untuk melihat semua kolom.</p>
        <div class="table-wrap" tabindex="0" role="region" aria-label="Tabel lisensi">
          <table aria-label="Kode lisensi">
            <thead><tr><th scope="col">Kode</th><th scope="col">Catatan</th><th scope="col">Dibuat</th><th scope="col">Perangkat pengguna</th><th scope="col">Dipakai</th><th scope="col">Status</th><th scope="col">Tindakan</th></tr></thead>
            <tbody>
            <?php foreach ($licenses as $key => $license):
                $names = array_filter(array_map(fn($id) => $devices[$id]['name'] ?? '', $license['devices'] ?? []));
                $enabled = empty($license['disabled']);
            ?>
              <tr>
                <td class="mono"><b><?=h($key)?></b></td><td><?=h(($license['note'] ?? '') ?: '—')?></td>
                <td class="small mut"><?=h(dt($license['created'] ?? 0))?></td><td class="small"><?=h($names ? implode(', ', $names) : '—')?></td>
                <td><?=count($license['devices'] ?? [])?> / <?=h($license['max_devices'] ?? 1)?></td>
                <td><span class="pill <?=$enabled ? '' : 'off'?>"><?=$enabled ? 'Aktif' : 'Nonaktif'?></span></td>
                <td><form method="post" class="actions">
                  <input type="hidden" name="do" value="license"><input type="hidden" name="key" value="<?=h($key)?>">
                  <?php if ($enabled): ?><button type="submit" class="btn sm danger" name="act" value="disable">Nonaktifkan</button>
                  <?php else: ?><button type="submit" class="btn sm success" name="act" value="enable">Aktifkan</button><?php endif; ?>
                  <button type="submit" class="btn sm" name="act" value="delete" data-confirm="Hapus kode ini?">Hapus</button>
                </form></td>
              </tr>
            <?php endforeach; if (!$licenses): ?><tr><td colspan="7" class="empty">Belum ada kode lisensi.</td></tr><?php endif; ?>
            </tbody>
          </table>
        </div>
      </section>

      <section class="card" id="aktivitas" aria-labelledby="activity-title">
        <div class="card-head">
          <div><h2 id="activity-title">Aktivitas prompt</h2><p class="hint">Riwayat prompt dan setelan video. Maksimal 50 catatan per perangkat.</p></div>
          <?php if (!$report_error): ?><span class="pill dim"><?=$totalReports?> catatan</span><?php endif; ?>
        </div>
        <?php if ($report_error): ?><p class="alert err">Riwayat prompt tidak dapat dibaca. Periksa file laporan di server atau gunakan Hapus semua riwayat.</p><?php endif; ?>
        <div class="report-tools">
          <form method="post" class="row form-row">
            <input type="hidden" name="do" value="set_retention">
            <div class="field"><label for="retDays">Retensi riwayat (hari)</label><input class="inp" id="retDays" type="number" name="report_retention_days" value="<?=h($s['report_retention_days'] ?? 30)?>" min="1"></div>
            <button class="btn" type="submit">Simpan retensi</button>
          </form>
          <form method="post"><input type="hidden" name="do" value="clear_reports"><input type="hidden" name="id" value="all"><button class="btn danger" type="submit" data-confirm="Hapus SEMUA riwayat prompt?">Hapus semua riwayat</button></form>
        </div>
        <?php foreach ($reports as $did => $rows): if (!$rows) continue; $deviceName = $devices[$did]['name'] ?? substr($did, 0, 10); ?>
          <div class="report-device">
            <div class="report-header">
              <b><?=h($deviceName)?> <span class="small mut">· <?=count($rows)?> prompt</span></b>
              <form method="post"><input type="hidden" name="do" value="clear_reports"><input type="hidden" name="id" value="<?=h($did)?>"><button type="submit" class="btn sm">Hapus riwayat PC ini</button></form>
            </div>
            <div class="report-list" tabindex="0" aria-label="Riwayat <?=h($deviceName)?>">
            <?php foreach ($rows as $r):
                $prompt = (string)($r['prompt'] ?? '');
                $status = (string)($r['status'] ?? '');
                $statusClass = $status === 'selesai' ? '' : ($status === 'gagal' ? 'off' : 'dim');
                $length = mb_strlen($prompt, 'UTF-8');
                $legacyCut = $length === 500 && empty($r['model']);
                $details = array_filter([
                    'Model' => $r['model'] ?? '', 'Rasio' => $r['ratio'] ?? '',
                    'Durasi' => ($r['duration'] ?? '') !== '' ? $r['duration'] . ' dtk' : '',
                    'Kualitas' => $r['quality'] ?? '', 'Unduhan' => $r['resolution'] ?? '',
                    'Gambar' => !empty($r['images']) ? $r['images'] : '',
                    'Proyek' => $r['project'] ?? '', 'Scene' => $r['scene'] ?? '',
                ], fn($value) => $value !== '');
            ?>
              <article class="rep">
                <div class="rep-meta"><span><?=h(dt($r['ts'] ?? 0))?></span><span class="kbd"><?=h(($r['mode'] ?? '') ?: '—')?></span><span>Akun <?=h(($r['account'] ?? '') ?: '—')?></span><span class="pill <?=$statusClass?>"><?=h($status ?: '—')?></span><span class="rep-len"><?=$length?> karakter</span></div>
                <?php if ($details): ?><div class="rep-det"><?php foreach ($details as $key => $value): ?><span><b><?=h($key)?></b> <?=h($value)?></span><?php endforeach; ?></div><?php endif; ?>
                <pre class="rep-text"><?=h($prompt)?></pre>
                <div class="rep-foot">
                  <?php if ($legacyCut): ?><span>Catatan lama berisi 500 karakter pertama.</span><?php endif; ?>
                  <button type="button" class="btn sm" data-copy-prompt>Salin prompt</button>
                </div>
              </article>
            <?php endforeach; ?>
            </div>
          </div>
        <?php endforeach; if (!$totalReports && !$report_error): ?><p class="empty">Belum ada aktivitas prompt.</p><?php endif; ?>
      </section>

      <section class="card" id="keamanan" aria-labelledby="security-title">
        <div class="card-head"><div><h2 id="security-title">Keamanan</h2><p class="hint">Kelola password admin dan alamat email untuk menerima OTP.</p></div></div>
        <div class="security-grid">
          <form method="post" class="form-panel">
            <input type="hidden" name="do" value="set_email">
            <div class="field"><label for="admin-email">Email pemulihan</label><input class="inp" id="admin-email" type="email" name="admin_email" value="<?=h($cfg['admin_email'] ?? '')?>" placeholder="email@anda.com" autocomplete="email"></div>
            <button class="btn primary" type="submit">Simpan email</button>
          </form>
          <form method="post" class="form-panel">
            <input type="hidden" name="do" value="change_password">
            <div class="version-fields">
              <div class="field"><label for="current-password">Password lama</label><input class="inp" id="current-password" type="password" name="current" autocomplete="current-password" required></div>
              <div class="field"><label for="new-password">Password baru</label><input class="inp" id="new-password" type="password" name="new_password" minlength="6" autocomplete="new-password" required></div>
            </div>
            <button class="btn" type="submit">Ganti password</button>
          </form>
        </div>
      </section>
    </div>

    <footer class="foot">Dibuat dengan <span role="img" aria-label="hati">❤️</span> by <strong>Kacamata Kuda</strong></footer>
  </main>
</div>
<script>
(() => {
  const navLinks = Array.from(document.querySelectorAll('#admin-nav a'));
  const setCurrent = () => {
    const current = navLinks.find(link => link.hash === location.hash) || navLinks[0];
    for (const link of navLinks) {
      if (link === current) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    }
  };
  addEventListener('hashchange', setCurrent);
  setCurrent();

  const filters = document.querySelector('#device-filters');
  const search = document.querySelector('#device-search');
  const state = document.querySelector('#device-status');
  const version = document.querySelector('#device-version');
  const filterCount = document.querySelector('#device-count');
  const rows = Array.from(document.querySelectorAll('[data-device-row]'));
  const empty = document.querySelector('#device-empty');
  const filterRows = () => {
    const query = search.value.trim().toLocaleLowerCase('id-ID');
    let shown = 0;
    for (const row of rows) {
      const visible = (!state.value || state.value === row.dataset.status)
        && (!version.value || version.value === row.dataset.version)
        && row.dataset.search.toLocaleLowerCase('id-ID').includes(query);
      row.hidden = !visible;
      if (visible) shown++;
    }
    empty.hidden = shown > 0;
    filterCount.textContent = shown + ' dari ' + rows.length + ' perangkat';
  };
  if (rows.length) {
    filters.hidden = false;
    filterCount.hidden = false;
    search.addEventListener('input', filterRows);
    state.addEventListener('change', filterRows);
    version.addEventListener('change', filterRows);
    document.querySelector('#reset-filters').addEventListener('click', () => {
      search.value = state.value = version.value = '';
      filterRows();
      search.focus();
    });
    filterRows();
  }

  const installer = document.querySelector('#installer');
  const fileControl = installer.closest('.file-control');
  const fileName = fileControl.querySelector('.file-name');
  fileControl.classList.add('ready');
  fileControl.querySelector('.file-pick').hidden = false;
  fileName.hidden = false;
  installer.addEventListener('change', () => {
    fileName.textContent = installer.files[0]?.name || 'Belum ada file';
  });

  const uploadForm = document.querySelector('#installer-form');
  const uploadButton = document.querySelector('#upload-submit');
  const transfer = document.querySelector('#upload-transfer');
  const meter = document.querySelector('#upload-meter');
  const uploadMessage = document.querySelector('#upload-message');
  const uploadNumbers = document.querySelector('#upload-numbers');
  const uploadEta = document.querySelector('#upload-eta');
  const uploadRefresh = document.querySelector('#upload-refresh');
  const formatDecimal = new Intl.NumberFormat('id-ID', { maximumFractionDigits: 1 });
  const formatBytes = bytes => bytes >= 1000000 ? formatDecimal.format(bytes / 1000000) + ' MB'
    : bytes >= 1000 ? formatDecimal.format(bytes / 1000) + ' kB' : bytes + ' byte';
  const formatTime = seconds => {
    const t = Math.max(0, Math.ceil(seconds));
    return (t >= 60 ? Math.floor(t / 60) + ' mnt ' : '') + t % 60 + ' dtk';
  };
  let uploading = false;

  uploadForm.addEventListener('submit', event => {
    if (!window.XMLHttpRequest || !window.FormData) return;
    const request = new XMLHttpRequest();
    if (!request.upload) return;
    event.preventDefault();
    if (uploading) return;

    const fields = new FormData(uploadForm);
    const note = document.querySelector('#upload-changelog');
    const start = performance.now();
    let loaded = 0;
    let total = 0;
    let progressSamples = 0;
    let phase = 'sending';
    uploading = true;
    uploadButton.disabled = installer.disabled = note.disabled = true;
    transfer.hidden = false;
    transfer.classList.remove('error');
    meter.hidden = false;
    meter.removeAttribute('value');
    uploadMessage.textContent = 'Mengirim installer…';
    uploadNumbers.textContent = '';
    uploadEta.textContent = '';

    function renderTransfer() {
      const elapsed = (performance.now() - start) / 1000;
      const time = formatTime(Math.floor(elapsed)) + ' berjalan';
      if (phase === 'checking') {
        uploadNumbers.textContent = '100% · ' + (total > 0 ? formatBytes(total) + ' terkirim · ' : '') + time;
        uploadEta.textContent = '';
        return;
      }
      if (total > 0) {
        const percent = Math.min(99, Math.floor(loaded / total * 100));
        meter.value = percent;
        uploadNumbers.textContent = percent + '% · ' + formatBytes(loaded) + ' dari ' + formatBytes(total) + ' · ' + time;
      } else {
        uploadNumbers.textContent = (loaded > 0 ? formatBytes(loaded) + ' terkirim · ' : '') + time;
      }
      const rate = elapsed > 0 ? loaded / elapsed : 0;
      uploadEta.textContent = total > loaded && progressSamples > 1 && elapsed >= 1 && rate > 0
        ? 'Perkiraan sisa kirim ' + formatTime((total - loaded) / rate) : '';
    }

    function markSent() {
      if (phase !== 'sending') return;
      phase = 'checking';
      meter.value = 100;
      uploadMessage.textContent = 'File terkirim. Server sedang memeriksa dan mengaktifkan installer…';
      renderTransfer();
    }

    const ticker = setInterval(renderTransfer, 500);
    const stop = () => {
      clearInterval(ticker);
      uploadEta.textContent = '';
    };
    const fail = message => {
      stop();
      phase = 'failed';
      uploadMessage.textContent = message;
      transfer.classList.add('error');
      meter.hidden = true;
      uploading = false;
      uploadButton.disabled = installer.disabled = note.disabled = false;
    };
    const incomplete = () => fail(phase === 'checking'
      ? 'Respons server terputus setelah file dikirim. Muat ulang untuk memeriksa installer aktif sebelum mencoba lagi.'
      : 'Pengiriman terputus. Periksa koneksi lalu coba lagi.');

    request.upload.addEventListener('progress', progress => {
      if (progress.loaded > loaded) progressSamples++;
      loaded = progress.loaded;
      if (progress.lengthComputable) total = progress.total;
      if (total && loaded >= total) markSent();
      else renderTransfer();
    });
    request.upload.addEventListener('load', markSent);
    request.addEventListener('error', incomplete);
    request.addEventListener('timeout', incomplete);
    request.addEventListener('abort', incomplete);
    request.addEventListener('load', () => {
      const reply = request.response;
      if (request.status === 200 && reply?.ok === true) {
        stop();
        meter.value = 100;
        uploadMessage.textContent = reply.message;
        uploadNumbers.textContent = 'Selesai dalam ' + formatTime((performance.now() - start) / 1000) + '.';
        const refresh = new URL('admin.php', location.href);
        refresh.searchParams.set('unggah', 'selesai');
        refresh.hash = 'pembaruan';
        uploadRefresh.href = refresh;
        uploadRefresh.hidden = false;
        return;
      }
      if (reply?.ok === false && typeof reply.message === 'string') fail(reply.message);
      else if (request.status === 413) fail('File terlalu besar untuk dashboard. Gunakan cPanel File Manager.');
      else if (request.status === 401 || request.status === 403) fail('Sesi admin tidak dapat dikonfirmasi. Masuk kembali sebelum mengunggah.');
      else fail('Server tidak mengonfirmasi hasil unggahan. Muat ulang dan periksa installer aktif sebelum mengunggah lagi.');
    });

    try {
      request.open('POST', uploadForm.action);
      request.responseType = 'json';
      request.setRequestHeader('X-KD-Upload', '1');
      request.send(fields);
      renderTransfer();
    } catch {
      fail('Pengiriman tidak dapat dimulai. Periksa koneksi lalu coba lagi.');
    }
  });

  const encoder = new TextEncoder();
  for (const note of document.querySelectorAll('[data-changelog]')) {
    const counter = note.form.querySelector('[data-counter]');
    const preview = note.form.querySelector('[data-preview]');
    const fallback = note.id === 'upload-changelog' ? preview.textContent : 'Belum ada catatan.';
    const refresh = () => {
      const bytes = encoder.encode(note.value.replace(/\r?\n/g, '\r\n')).length;
      const over = bytes > 2000;
      counter.textContent = bytes + ' / 2000 byte';
      counter.classList.toggle('over', over);
      note.setCustomValidity(over ? 'Catatan perubahan maksimal 2000 byte.' : '');
      preview.textContent = note.value.trim() ? note.value : fallback;
    };
    note.addEventListener('input', refresh);
    refresh();
  }

  document.addEventListener('submit', event => {
    const message = event.submitter?.dataset.confirm;
    if (message && !confirm(message)) event.preventDefault();
  });
  document.addEventListener('click', async event => {
    const button = event.target.closest('[data-copy-prompt]');
    if (!button) return;
    const prompt = button.closest('.rep').querySelector('.rep-text').textContent;
    try {
      await navigator.clipboard.writeText(prompt);
      button.textContent = 'Tersalin';
    } catch {
      button.textContent = 'Gagal menyalin';
    }
    setTimeout(() => { button.textContent = 'Salin prompt'; }, 1500);
  });
})();
</script>
<?php endif; ?>
</body>
</html>

