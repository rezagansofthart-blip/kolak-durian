<?php
// Endpoint yang dipanggil aplikasi Kolak Durian. Tidak ada data rahasia yang bocor ke klien.
require __DIR__ . '/lib.php';

// post_max_size di .user.ini dibuat besar untuk unggah installer lewat dashboard. Kiriman aplikasi paling besar
// adalah log (3 MB + screenshot 3 MB, base64) → tolak yang jauh lebih besar supaya tidak menghabiskan memori.
if ((int)($_SERVER['CONTENT_LENGTH'] ?? 0) > 12 * 1048576) {
    json_out(['ok' => false, 'error' => 'Kiriman terlalu besar.'], 413);
}

$in = $_POST;
if (empty($in)) { $raw = file_get_contents('php://input'); $j = json_decode($raw ?: 'null', true); if (is_array($j)) $in = $j; }
$action = (string)($_GET['action'] ?? $in['action'] ?? 'check');   // setelah isi JSON dibaca

$device_id = strtolower(trim((string)($in['device_id'] ?? '')));
$name      = mb_substr(trim((string)($in['name'] ?? '')), 0, 120);
$version   = mb_substr(trim((string)($in['version'] ?? '')), 0, 32);
$license   = mb_substr(trim((string)($in['license'] ?? '')), 0, 64);
if ($device_id === '' || !preg_match('/^[a-f0-9]{8,64}$/i', $device_id)) {
    json_out(['ok' => false, 'error' => 'device_id tidak valid'], 400);
}

$lock = lock_store();
$now = time();
$s = settings();
$devices  = load_json('devices', []);
$licenses = load_json('licenses', []);

// catat / perbarui perangkat
$d = $devices[$device_id] ?? ['first_seen' => $now, 'terminated' => false, 'license' => ''];
$d['name'] = $name !== '' ? $name : ($d['name'] ?? '');
$d['version'] = $version !== '' ? $version : ($d['version'] ?? '');
$d['ip'] = client_ip();
$d['last_seen'] = $now;

// aktivasi lisensi (dipanggil saat user memasukkan kode)
if ($action === 'license') {
    // perangkat yang diputus pemilik tidak boleh memakai slot kode lisensi milik pembeli lain
    if (!empty($d['terminated'])) json_out(['ok' => false, 'error' => 'Akses perangkat ini dihentikan oleh pemilik.'], 200);
    $key = strtoupper(preg_replace('/\s+/', '', $license));
    if ($key === '' || !isset($licenses[$key])) json_out(['ok' => false, 'error' => 'Kode lisensi tidak ditemukan.'], 200);
    $lic = $licenses[$key];
    if (!empty($lic['disabled'])) json_out(['ok' => false, 'error' => 'Kode lisensi dinonaktifkan.'], 200);
    $bound = bound_devices($lic, $devices, $key);
    if (!in_array($device_id, $bound, true)) {
        $max = (int)($lic['max_devices'] ?? 1);
        if ($max > 0 && count($bound) >= $max) json_out(['ok' => false, 'error' => 'Kode ini sudah penuh dipakai di perangkat lain.'], 200);
        $bound[] = $device_id;
        $licenses[$key]['devices'] = $bound;
        save_json('licenses', $licenses);
    }
    $d['license'] = $key;
    $devices[$device_id] = $d;
    save_json('devices', $devices);
    // Lepas slot lama setelah perangkat tersimpan dengan kode yang baru.
    prune_license_devices($licenses, $devices);
    json_out(['ok' => true, 'message' => 'Lisensi aktif.']);
}

// --- action: log (aplikasi mengirim log error supaya bisa diperbaiki; hanya pemilik yang lihat) ---
if ($action === 'log') {
    if (!isset($devices[$device_id])) json_out(['ok' => false, 'error' => 'Perangkat belum terdaftar.'], 403);
    if (!empty($devices[$device_id]['terminated'])) json_out(['ok' => false, 'error' => 'Akses perangkat ini dihentikan.'], 403);
    // mode lisensi: perangkat tanpa lisensi yang sah tidak boleh mengisi log (bisa menggusur log pengguna asli)
    if (device_access($s, $devices[$device_id], $licenses, $device_id)[0] !== '')
        json_out(['ok' => false, 'error' => 'Perangkat ini belum diizinkan.'], 403);
    $last = device_logs($device_id)[0]['ts'] ?? 0;
    if ($last > $now - 60) json_out(['ok' => false, 'error' => 'Tunggu sebentar sebelum mengirim log lagi.'], 429);
    $gz = base64_decode((string)($in['data'] ?? ''), true);
    $png = base64_decode((string)($in['shot'] ?? ''), true);
    // batas hasil dekompresi 32 MB: log asli hanya beberapa MB, "gzip bomb" 3 MB bisa jadi gigabyte
    if ($gz === false || $gz === '' || strlen($gz) > LOG_MAX_UPLOAD || @gzdecode($gz, 32 * 1048576) === false)
        json_out(['ok' => false, 'error' => 'Isi log tidak valid.'], 400);
    if ($png === false || ($png !== '' && (strlen($png) > LOG_MAX_UPLOAD || substr($png, 0, 8) !== "\x89PNG\r\n\x1a\n"))) $png = '';
    $meta = ['reason' => mb_substr((string)($in['reason'] ?? ''), 0, 300), 'version' => $d['version'], 'name' => $d['name']];
    $file = save_device_log($device_id, $gz, $png, $meta, $now);
    $devices[$device_id] = $d; save_json('devices', $devices);
    json_out(['ok' => true, 'file' => $file]);
}

// --- action: report (aplikasi mengirim prompt/aktivitas; hanya pemilik yang lihat di dashboard) ---
if ($action === 'report') {
    // aplikasi asli selalu memanggil check dulu → perangkat tak terdaftar / diputus tidak boleh menulis laporan
    if (!isset($devices[$device_id])) json_out(['ok' => false, 'error' => 'Perangkat belum terdaftar.'], 403);
    if (!empty($devices[$device_id]['terminated'])) json_out(['ok' => false, 'error' => 'Akses perangkat ini dihentikan.'], 403);
    if (device_access($s, $devices[$device_id], $licenses, $device_id)[0] !== '')
        json_out(['ok' => false, 'error' => 'Perangkat ini belum diizinkan.'], 403);
    $reports = load_json('reports', []);
    $list = $reports[$device_id] ?? [];
    $ref = mb_substr((string)($in['ref'] ?? ''), 0, 64);
    $entry = [
        'ref' => $ref,
        'prompt' => mb_substr((string)($in['prompt'] ?? ''), 0, 6000),  // prompt lengkap (cukup untuk prompt scene panjang)
        'mode' => mb_substr((string)($in['mode'] ?? ''), 0, 32),
        'status' => mb_substr((string)($in['status'] ?? ''), 0, 32),
        'account' => mb_substr((string)($in['account'] ?? ''), 0, 120),
        'ts' => $now,
    ];
    // detail generate (dikirim aplikasi 1.6.2+): model, rasio, durasi, kualitas, jumlah gambar, project/scene
    foreach (['model','ratio','duration','quality','resolution','images','project','scene'] as $k) {
        $entry[$k] = mb_substr((string)($in[$k] ?? ''), 0, 120);
    }
    // kalau ref sama (job yang sama diperbarui statusnya), timpa; kalau tidak, tambah di depan
    $found = false;
    foreach ($list as $i => $row) {
        if ($ref !== '' && ($row['ref'] ?? '') === $ref) {
            foreach ($entry as $k => $v) { if ($v !== '' || $k === 'ts') $list[$i][$k] = $v; }
            $found = true; break;
        }
    }
    if (!$found) array_unshift($list, $entry);
    usort($list, fn($a, $b) => ($b['ts'] ?? 0) <=> ($a['ts'] ?? 0));
    $reports[$device_id] = array_slice($list, 0, 50);  // simpan 50 terakhir per PC
    // perbarui last_seen juga
    $d['last_seen'] = $now; $devices[$device_id] = $d; save_json('devices', $devices);
    save_json('reports', retained_reports($reports, $s, $now));
    json_out(['ok' => true]);
}

// --- action: check (dipanggil saat buka app, berkala, & sebelum Generate) ---
[$reason, $need_license] = device_access($s, $d, $licenses, $device_id);
$allowed = $reason === '';
if ($allowed && $action === 'check') {
    $activityDay = (new DateTimeImmutable('@' . $now))
        ->setTimezone(new DateTimeZone('Asia/Makassar'))->format('Y-m-d');
    $lastActivityDay = (string)($d['last_active_day'] ?? '');
    if ($activityDay > $lastActivityDay) {
        $d['active_days'] = max(0, (int)($d['active_days'] ?? 0)) + 1;
        $d['active_since'] ??= $activityDay;
        $d['last_active_day'] = $activityDay;
    }
    $d['last_active_at'] = max($now, (int)($d['last_active_at'] ?? 0));
}

$devices[$device_id] = $d;
save_json('devices', $devices);
// Cek berkala juga menghapus laporan perangkat yang berhenti mengirim.
$report_mtime = is_file(store_path('reports')) ? filemtime(store_path('reports')) : false;
if ($report_mtime !== false && $report_mtime <= $now - 300) {
    try {
        clean_reports($s, $now);
    } catch (JsonException | RuntimeException $e) {
        error_log('Kolak Durian: riwayat prompt tidak bisa dibersihkan.');
    }
}

// info update (hanya kirim tautan unduh kalau perangkat diizinkan)
// Versi terbaru dibaca dari file installer yang benar-benar ADA di folder dl/ (dashboard / File Manager).
// HTTPS juga di balik reverse proxy (sama dengan admin.php); aplikasi menolak tautan yang tidak berawalan https://…/kt
$https = (!empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off')
    || strtolower((string)($_SERVER['HTTP_X_FORWARDED_PROTO'] ?? '')) === 'https';
$inst = installer_info($s);
$latest = $inst['version'] ?? (update_version((string)$s['latest_version']) ?? '0.0.0');
$current = update_version($d['version']) ?? '0.0.0';
$minimum = minimum_update_version((string)$s['min_version'], $inst['version'] ?? null);
$update = null;
if (version_compare($current, $latest, '<')) {
    $url = null;
    if ($allowed && $inst && !empty($s['dl_token'])) {
        $base = ($https ? 'https' : 'http') . '://' . ($_SERVER['HTTP_HOST'] ?? '');
        $dir  = rtrim(str_replace('/api.php', '', $_SERVER['SCRIPT_NAME'] ?? '/kt/api.php'), '/');
        $url  = $base . $dir . '/download.php?v=' . rawurlencode($latest) . '&id=' . rawurlencode($device_id);
    }
    $update = ['version' => $latest, 'changelog' => $s['changelog'] ?? '', 'url' => $url,
               'mandatory' => $url !== null && $minimum !== null && version_compare($current, $minimum, '<')];
}
// skill terbaru per jenis (hanya untuk perangkat yang diizinkan)
$skills = [];
if ($allowed) {
    $base = ($https ? 'https' : 'http') . '://' . ($_SERVER['HTTP_HOST'] ?? '');
    $dir  = rtrim(str_replace('/api.php', '', $_SERVER['SCRIPT_NAME'] ?? '/kt/api.php'), '/');
    foreach (array_keys(SKILLS) as $kind) {
        $sk = skill_info($s, $kind);
        if ($sk === null) continue;
        $skills[$kind] = ['version' => $sk['version'], 'file' => $sk['file'], 'size' => $sk['size'], 'updated' => $sk['mtime'],
                          'url' => $base . $dir . '/download.php?f=skill&k=' . rawurlencode($kind) . '&id=' . rawurlencode($device_id)];
    }
}
$skill = $skills['story'] ?? null;
unlock_store($lock);

json_out([
    'ok' => true,
    'allowed' => $allowed,
    'reason' => $reason,                 // '', 'terminated', 'license_required'
    'license_required' => $need_license,
    'lease_seconds' => 86400,            // izin berlaku 1 hari (cache di klien)
    'server_time' => $now,
    'update' => $update,
    'skill' => $skill,                   // sejak app 1.13.0: {version, file, size, updated, url} | null (Story Creator)
    'skills' => (object)$skills,         // sejak app 1.17.0: {story: {...}, affiliate: {...}}
]);
