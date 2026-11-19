<?php
// Kolak Durian license & update server — penyimpanan JSON sederhana (tanpa database).
// Semua data di folder data/ yang dilindungi .htaccess. Hanya dipakai untuk ninzcreative.my.id.
declare(strict_types=1);
header('X-Content-Type-Options: nosniff');

const DATA_DIR = __DIR__ . '/data';

function store_path(string $name): string { return DATA_DIR . '/' . $name . '.json'; }

function load_json(string $name, array $default = []): array {
    $p = store_path($name);
    if (!is_file($p)) return $default;
    $raw = file_get_contents($p);
    $v = json_decode($raw ?: 'null', true);
    return is_array($v) ? $v : $default;
}

function save_json(string $name, array $data): void {
    $p = store_path($name);
    $fp = fopen($p, 'c+');
    if (!$fp) throw new RuntimeException('Tidak bisa menulis data.');
    flock($fp, LOCK_EX);
    ftruncate($fp, 0); rewind($fp);
    fwrite($fp, json_encode($data, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES));
    fflush($fp); flock($fp, LOCK_UN); fclose($fp);
}

function settings(): array {
    return load_json('settings', [
        'license_required' => false,
        'latest_version'   => '0.0.0',
        'min_version'      => '0.0.0',
        'changelog'        => '',
        'installer_file'   => '',     // nama file exe di folder dl/<secret>/
        'dl_token'         => '',     // nama folder acak untuk installer
        'report_retention_days' => 30, // hapus laporan prompt lebih tua dari ini
    ]);
}

function save_settings(array $s): void { save_json('settings', $s); }

function installer_dir(array $s): string { return __DIR__ . '/dl/' . ($s['dl_token'] ?: 'x'); }

// Deteksi installer .exe TERBARU di folder dl/ — baik yang diunggah lewat dashboard
// maupun yang ditaruh langsung lewat cPanel File Manager (untuk file besar).
function installer_info(array $s): ?array {
    $files = glob(installer_dir($s) . '/*.exe') ?: [];
    if (!$files) return null;
    usort($files, fn($a, $b) => filemtime($b) <=> filemtime($a)); // terbaru dulu
    $f = $files[0];
    $name = basename($f);
    $ver = preg_match('/(\d+\.\d+\.\d+)/', $name, $m) ? $m[1] : ($s['latest_version'] ?: '0.0.0');
    return ['file' => $name, 'version' => $ver, 'size' => filesize($f), 'mtime' => filemtime($f), 'path' => $f];
}

// Simpan hanya .exe terbaru (hemat disk, tidak menumpuk). Dipanggil dari dashboard.
function installer_prune(array $s): void {
    $files = glob(installer_dir($s) . '/*.exe') ?: [];
    if (count($files) <= 1) return;
    usort($files, fn($a, $b) => filemtime($b) <=> filemtime($a));
    foreach (array_slice($files, 1) as $old) @unlink($old);
}

function json_out($data, int $code = 200): void {
    http_response_code($code);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($data, JSON_UNESCAPED_SLASHES);
    exit;
}

function client_ip(): string {
    return $_SERVER['HTTP_CF_CONNECTING_IP'] ?? $_SERVER['REMOTE_ADDR'] ?? '';
}

function rand_token(int $n = 16): string {
    return bin2hex(random_bytes($n));
}
