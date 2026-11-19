<?php
// Dipanggil GitHub Actions (lewat FTP token) untuk menandai versi baru setelah installer diunggah.
require __DIR__ . '/lib.php';
$cfg = load_json('config', []);
$token = $_GET['token'] ?? $_POST['token'] ?? '';
if (empty($cfg['publish_token']) || !hash_equals($cfg['publish_token'], (string)$token)) { http_response_code(403); exit('no'); }
$s = settings();
$ver = preg_replace('/[^0-9.]/', '', (string)($_POST['version'] ?? $_GET['version'] ?? ''));
$file = basename((string)($_POST['file'] ?? $_GET['file'] ?? ''));
if ($ver === '' || $file === '') exit('param');
$s['latest_version'] = $ver;
$s['installer_file'] = $file;
if (isset($_POST['changelog'])) $s['changelog'] = substr((string)$_POST['changelog'], 0, 2000);
if (isset($_POST['min_version'])) $s['min_version'] = preg_replace('/[^0-9.]/', '', (string)$_POST['min_version']);
save_settings($s);
echo 'ok ' . $ver;
