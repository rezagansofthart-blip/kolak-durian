<?php
// Endpoint yang dipanggil aplikasi Kolak Durian. Tidak ada data rahasia yang bocor ke klien.
require __DIR__ . '/lib.php';

$action = $_GET['action'] ?? $_POST['action'] ?? 'check';
$in = $_POST;
if (empty($in)) { $raw = file_get_contents('php://input'); $j = json_decode($raw ?: 'null', true); if (is_array($j)) $in = $j; }

$device_id = trim((string)($in['device_id'] ?? ''));
$name      = trim((string)($in['name'] ?? ''));
$version   = trim((string)($in['version'] ?? ''));
$license   = trim((string)($in['license'] ?? ''));
if ($device_id === '' || !preg_match('/^[a-f0-9]{8,64}$/i', $device_id)) {
    json_out(['ok' => false, 'error' => 'device_id tidak valid'], 400);
}

$now = time();
$s = settings();
$devices  = load_json('devices', []);
$licenses = load_json('licenses', []);

// catat / perbarui perangkat
$d = $devices[$device_id] ?? ['first_seen' => $now, 'terminated' => false, 'license' => ''];
$d['name'] = $name !== '' ? $name : ($d['name'] ?? '');
$d['version'] = $version;
$d['ip'] = client_ip();
$d['last_seen'] = $now;

// aktivasi lisensi (dipanggil saat user memasukkan kode)
if ($action === 'license') {
    $key = strtoupper(preg_replace('/\s+/', '', $license));
    if ($key === '' || !isset($licenses[$key])) json_out(['ok' => false, 'error' => 'Kode lisensi tidak ditemukan.'], 200);
    $lic = $licenses[$key];
    if (!empty($lic['disabled'])) json_out(['ok' => false, 'error' => 'Kode lisensi dinonaktifkan.'], 200);
    $bound = $lic['devices'] ?? [];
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
    json_out(['ok' => true, 'message' => 'Lisensi aktif.']);
}

// --- action: report (aplikasi mengirim prompt/aktivitas; hanya pemilik yang lihat di dashboard) ---
if ($action === 'report') {
    $reports = load_json('reports', []);
    $list = $reports[$device_id] ?? [];
    $ref = (string)($in['ref'] ?? '');
    $entry = [
        'ref' => $ref,
        'prompt' => mb_substr((string)($in['prompt'] ?? ''), 0, 6000),  // prompt lengkap (cukup untuk prompt scene panjang)
        'mode' => (string)($in['mode'] ?? ''),
        'status' => (string)($in['status'] ?? ''),
        'account' => (string)($in['account'] ?? ''),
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
    $keep_days = (int)($s['report_retention_days'] ?? 30);
    $cutoff = $now - $keep_days * 86400;
    $list = array_values(array_filter($list, fn($r) => ($r['ts'] ?? 0) >= $cutoff));  // auto-hapus yang lama
    $reports[$device_id] = array_slice($list, 0, 50);  // simpan 50 terakhir per PC
    // perbarui last_seen juga
    $d['last_seen'] = $now; $devices[$device_id] = $d; save_json('devices', $devices);
    save_json('reports', $reports);
    json_out(['ok' => true]);
}

// --- action: check (dipanggil saat buka app, berkala, & sebelum Generate) ---
$mode = $s['license_mode'] ?? (!empty($s['license_required']) ? 'all' : 'off');
$need_license = ($mode === 'all') || ($mode === 'per_device' && !empty($d['require_license']));
$allowed = true; $reason = '';
if (!empty($d['terminated'])) {
    $allowed = false; $reason = 'terminated';
} elseif ($need_license) {
    $key = $d['license'] ?? '';
    $valid = $key !== '' && isset($licenses[$key]) && empty($licenses[$key]['disabled'])
             && in_array($device_id, $licenses[$key]['devices'] ?? [], true);
    if (!$valid) { $allowed = false; $reason = 'license_required'; }
}

$devices[$device_id] = $d;
save_json('devices', $devices);

// info update (hanya kirim tautan unduh kalau perangkat diizinkan)
// Versi terbaru dibaca dari file installer yang benar-benar ADA di folder dl/ (dashboard / File Manager).
$inst = installer_info($s);
$latest = $inst['version'] ?? ($s['latest_version'] ?: '0.0.0');
$update = null;
if (version_compare($version ?: '0.0.0', $latest, '<')) {
    $url = null;
    if ($allowed && $inst && !empty($s['dl_token'])) {
        $base = (isset($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off' ? 'https' : 'http') . '://' . ($_SERVER['HTTP_HOST'] ?? '');
        $dir  = rtrim(str_replace('/api.php', '', $_SERVER['SCRIPT_NAME'] ?? '/kt/api.php'), '/');
        $url  = $base . $dir . '/download.php?v=' . rawurlencode($latest) . '&id=' . rawurlencode($device_id);
    }
    $update = ['version' => $latest, 'changelog' => $s['changelog'] ?? '', 'url' => $url,
               'mandatory' => version_compare($version ?: '0.0.0', $s['min_version'] ?? '0.0.0', '<')];
}

json_out([
    'ok' => true,
    'allowed' => $allowed,
    'reason' => $reason,                 // '', 'terminated', 'license_required'
    'license_required' => $need_license,
    'lease_seconds' => 86400,            // izin berlaku 1 hari (cache di klien)
    'server_time' => $now,
    'update' => $update,
]);
