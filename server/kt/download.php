<?php
// Mengirim installer hanya ke perangkat yang diizinkan. Folder installer bernama acak & tidak terdaftar di mana pun.
require __DIR__ . '/lib.php';
$device_id = preg_replace('/[^a-f0-9]/i', '', (string)($_GET['id'] ?? ''));
$s = settings();
$devices  = load_json('devices', []);
$licenses = load_json('licenses', []);
$d = $devices[$device_id] ?? null;

$ok = $d !== null && empty($d['terminated']);
if ($ok && !empty($s['license_required'])) {
    $key = $d['license'] ?? '';
    $ok = $key !== '' && isset($licenses[$key]) && empty($licenses[$key]['disabled'])
          && in_array($device_id, $licenses[$key]['devices'] ?? [], true);
}
if (!$ok) { http_response_code(403); header('Content-Type: text/plain'); echo 'Akses ditolak.'; exit; }

$inst = installer_info($s);
$fileName = $inst['file'] ?? ($s['installer_file'] ?? '');
$file = installer_dir($s) . '/' . $fileName;
$real = realpath($file);
$base = realpath(DATA_DIR . '/../dl');
if (!$real || !$base || strpos($real, $base) !== 0 || !is_file($real)) { http_response_code(404); echo 'Installer belum tersedia.'; exit; }

header('Content-Type: application/octet-stream');
header('Content-Disposition: attachment; filename="' . basename($real) . '"');
header('Content-Length: ' . filesize($real));
header('X-Accel-Buffering: no');
while (ob_get_level()) ob_end_clean();
readfile($real);
exit;
