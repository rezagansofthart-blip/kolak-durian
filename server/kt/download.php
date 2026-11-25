<?php
// Mengirim installer hanya ke perangkat yang diizinkan. Folder installer bernama acak & tidak terdaftar di mana pun.
require __DIR__ . '/lib.php';
$device_id = preg_replace('/[^a-f0-9]/i', '', (string)($_GET['id'] ?? ''));
$lock = lock_store(LOCK_SH);
$s = settings();
$devices  = load_json('devices', []);
$licenses = load_json('licenses', []);
$d = $devices[$device_id] ?? null;

[$reason] = $d === null ? ['unknown'] : device_access($s, $d, $licenses, $device_id);
$ok = $reason === '';
if (!$ok) { http_response_code(403); header('Content-Type: text/plain'); echo 'Akses ditolak.'; exit; }

if (($_GET['f'] ?? '') === 'skill') {
    // Skill (ZIP) untuk ChatGPT/Claude/Gemini/Muse.ai: k=story (Story Creator) atau k=affiliate
    $kind = (string)($_GET['k'] ?? 'story');
    if (!isset(SKILLS[$kind])) { http_response_code(404); header('Content-Type: text/plain; charset=utf-8'); echo 'Skill tidak dikenal.'; exit; }
    $inst = skill_info($s, $kind);
    if ($inst === null) { http_response_code(404); header('Content-Type: text/plain; charset=utf-8'); echo 'Skill belum tersedia.'; exit; }
    $inst['content_type'] = 'application/zip';
} else {
    $inst = installer_info($s);
}
if ($inst === null) { http_response_code(404); echo 'Installer belum tersedia.'; exit; }
$requested = (string)($_GET['v'] ?? '');
if (($_GET['f'] ?? '') !== 'skill' && $requested !== '' && update_version($requested) !== $inst['version']) {
    http_response_code(409);
    header('Content-Type: text/plain; charset=utf-8');
    exit('Versi installer berubah. Periksa kembali pembaruan yang tersedia.');
}
// Buka berkas sebelum melepas kunci. Unduhan yang berjalan memakai berkas yang sama sampai selesai.
$stream = @fopen($inst['path'], 'rb');
if ($stream === false) { http_response_code(404); echo 'Installer belum tersedia.'; exit; }
$stat = fstat($stream);
unlock_store($lock);

header('Content-Type: ' . ($inst['content_type'] ?? 'application/octet-stream'));
header('Content-Disposition: attachment; filename="' . str_replace(['"', "\r", "\n"], '_', $inst['file']) . '"');
if ($stat !== false) header('Content-Length: ' . $stat['size']);
header('X-Accel-Buffering: no');
while (ob_get_level()) ob_end_clean();
fpassthru($stream);
fclose($stream);
exit;
