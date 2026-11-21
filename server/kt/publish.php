<?php
// Dipanggil GitHub Actions (lewat FTP token) untuk menandai versi baru setelah installer diunggah.
require __DIR__ . '/lib.php';
$lock = lock_store();
$cfg = load_json('config', []);
$token = $_GET['token'] ?? $_POST['token'] ?? '';
if (empty($cfg['publish_token']) || !hash_equals($cfg['publish_token'], (string)$token)) { http_response_code(403); exit('no'); }
$s = settings();
$ver = update_version((string)($_POST['version'] ?? $_GET['version'] ?? ''));
$file = basename((string)($_POST['file'] ?? $_GET['file'] ?? ''));
$file_version = installer_version($file);
if ($ver === null || installer_file_path($s, $file) === null || ($file_version !== null && $file_version !== $ver)) {
    http_response_code(400);
    exit('Versi atau file installer tidak valid.');
}
$s['latest_version'] = $ver;
$s['installer_file'] = $file;
$minimum = minimum_update_version((string)($_POST['min_version'] ?? $s['min_version']), $ver);
if ($minimum === null || (installer_info($s)['file'] ?? null) !== $file) {
    http_response_code(400);
    exit('Installer bukan yang terbaru atau versi minimum tidak tersedia.');
}
$s['min_version'] = $minimum;
if (isset($_POST['changelog'])) $s['changelog'] = mb_strcut((string)$_POST['changelog'], 0, 2000, 'UTF-8');
save_settings($s);
unlock_store($lock);
echo 'ok ' . $ver;
