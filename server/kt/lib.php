<?php
// Kolak Durian license & update server — penyimpanan JSON sederhana (tanpa database).
// Semua data di folder data/ yang dilindungi .htaccess. Hanya dipakai untuk ninzcreative.my.id.
declare(strict_types=1);
header('X-Content-Type-Options: nosniff');

const DATA_DIR = __DIR__ . '/data';

function store_path(string $name): string { return DATA_DIR . '/' . $name . '.json'; }

// Satu kunci lintas permintaan, termasuk saat satu perubahan menyentuh beberapa file.
function lock_store(int $mode = LOCK_EX) {
    $fp = fopen(DATA_DIR . '/.store.lock', 'c');
    if ($fp === false) throw new RuntimeException('Tidak bisa membuka penyimpanan.');
    if (!flock($fp, $mode)) {
        fclose($fp);
        throw new RuntimeException('Tidak bisa mengunci penyimpanan.');
    }
    return $fp;
}

function unlock_store($fp): void {
    flock($fp, LOCK_UN);
    fclose($fp);
}

function load_json(string $name, array $default = []): array {
    $p = store_path($name);
    if (!is_file($p)) return $default;
    $raw = file_get_contents($p);
    if ($raw === false) throw new RuntimeException('Tidak bisa membaca data.');
    $data = json_decode($raw, true, 512, JSON_THROW_ON_ERROR);
    if (!is_array($data)) throw new RuntimeException('Format data tidak valid.');
    return $data;
}

// Panggil di dalam lock_store(). File lama tetap utuh sampai salinan baru siap.
function save_json(string $name, array $data): void {
    $json = json_encode($data, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_INVALID_UTF8_SUBSTITUTE | JSON_THROW_ON_ERROR);
    $tmp = tempnam(DATA_DIR, '.json-');
    if ($tmp === false) throw new RuntimeException('Tidak bisa menyiapkan file data.');
    try {
        if (dirname($tmp) !== realpath(DATA_DIR) || file_put_contents($tmp, $json) !== strlen($json)
            || !rename($tmp, store_path($name))) {
            throw new RuntimeException('Tidak bisa menyimpan data.');
        }
    } finally {
        if (is_file($tmp)) unlink($tmp);
    }
}

function settings(): array {
    return load_json('settings') + [
        'license_required' => false,
        'latest_version'   => '0.0.0',
        'min_version'      => '0.0.0',
        'changelog'        => '',
        'installer_file'   => '',     // nama file exe di folder dl/<secret>/
        'dl_token'         => '',     // nama folder acak untuk installer
        'report_retention_days' => 30, // hapus laporan prompt lebih tua dari ini
    ];
}

function save_settings(array $s): void { save_json('settings', $s); }

function installer_dir(array $s): string { return __DIR__ . '/dl/' . ($s['dl_token'] ?: 'x'); }

function update_version(string $version): ?string {
    $version = trim($version);
    return preg_match('/\A[0-9]+\.[0-9]+\.[0-9]+\z/', $version) ? $version : null;
}

function installer_version(string $name): ?string {
    return preg_match('/(?<![\d.])(\d+\.\d+\.\d+)(?!\d|\.\d)/', $name, $m) ? $m[1] : null;
}

function minimum_update_version(string $minimum, ?string $available): ?string {
    $minimum = trim($minimum) === '' ? '0.0.0' : update_version($minimum);
    if ($minimum === null || ($minimum !== '0.0.0'
        && ($available === null || version_compare($minimum, $available, '>')))) {
        return null;
    }
    return $minimum;
}

function installer_file_path(array $s, string $name): ?string {
    if ($name !== basename($name) || strtolower(pathinfo($name, PATHINFO_EXTENSION)) !== 'exe') return null;
    $root = realpath(__DIR__ . '/dl');
    $base = realpath(installer_dir($s));
    if ($base === false || $root === false || dirname($base) !== $root) return null;
    $path = realpath($base . DIRECTORY_SEPARATOR . $name);
    if ($path === false || dirname($path) !== $base || !is_file($path)) return null;
    $size = filesize($path);
    return $size !== false && $size > 0 ? $path : null;
}

// Deteksi installer .exe TERBARU di folder dl/ — baik yang diunggah lewat dashboard
// maupun yang ditaruh langsung lewat cPanel File Manager (untuk file besar).
function installer_info(array $s): ?array {
    $installers = [];
    foreach (glob(installer_dir($s) . '/*.[eE][xX][eE]') ?: [] as $file) {
        $name = basename($file);
        $path = installer_file_path($s, $name);
        $version = installer_version($name);
        // Installer tanpa nomor versi memakai metadata manual jika memang file yang dipilih.
        if ($version === null && $name === $s['installer_file']) $version = update_version((string)$s['latest_version']);
        if ($path === null || $version === null) continue;
        $installers[] = ['file' => $name, 'version' => $version, 'size' => filesize($path),
                         'mtime' => filemtime($path), 'path' => $path];
    }
    usort($installers, fn($a, $b) => ($b['mtime'] <=> $a['mtime'])
        ?: (($b['file'] === $s['installer_file']) <=> ($a['file'] === $s['installer_file']))
        ?: version_compare($b['version'], $a['version']));
    return $installers[0] ?? null;
}

// Versi admin lama masih memanggil ini saat lima file server diperbarui bergantian.
// Penghapusan installer sekarang hanya dilakukan setelah penerbitan berhasil.
function installer_prune(array $settings): void {
}

function replace_installer(array $s, array $upload, string $changelog): array {
    $name = preg_replace('/[^A-Za-z0-9._-]/', '_', basename($upload['name']));
    $version = installer_version($name);
    if ($version === null) throw new RuntimeException('Nama installer harus memuat nomor versi x.y.z.');
    $minimum = minimum_update_version((string)$s['min_version'], $version);
    if ($minimum === null) throw new RuntimeException('Sesuaikan versi minimum sebelum menerbitkan installer ini.');
    if (empty($s['dl_token'])) throw new RuntimeException('Folder installer belum dikonfigurasi.');

    $dir = installer_dir($s);
    if (!is_dir($dir) && !mkdir($dir, 0755, true)) throw new RuntimeException('Gagal menyiapkan folder installer.');
    $previous = installer_info($s);
    $destination = $dir . '/' . $name;
    $stage = tempnam($dir, '.installer-');
    if ($stage === false) throw new RuntimeException('Gagal menyiapkan file installer sementara.');
    try {
        $size = (int)($upload['size'] ?? 0);
        if (dirname($stage) !== realpath($dir) || $size <= 0
            || !@move_uploaded_file($upload['tmp_name'], $stage) || filesize($stage) !== $size
            || !touch($stage, max(time(), (int)($previous['mtime'] ?? 0)))
            || !@rename($stage, $destination)) {
            throw new RuntimeException('Gagal menyimpan installer baru. Installer sebelumnya masih tersedia jika sudah ada.');
        }
    } finally {
        if (is_file($stage)) unlink($stage);
    }
    clearstatcache(true, $destination);

    $s['installer_file'] = $name;
    $s['latest_version'] = $version;
    $s['min_version'] = $minimum;
    if ($changelog !== '') $s['changelog'] = mb_strcut($changelog, 0, 2000, 'UTF-8');
    try {
        save_settings($s);
    } catch (RuntimeException $e) {
        throw new RuntimeException('Installer baru tersimpan, tetapi info pembaruan gagal disimpan.', 0, $e);
    }
    // Bersihkan versi sebelumnya hanya setelah installer baru siap dan metadata tersimpan.
    if ($previous !== null && $previous['file'] !== $name
        && (installer_info($s)['file'] ?? null) === $name) {
        @unlink($previous['path']);
    }
    return ['file' => $name, 'version' => $version, 'size' => $size];
}

function device_access(array $s, array $device, array $licenses, string $device_id): array {
    $mode = $s['license_mode'] ?? (!empty($s['license_required']) ? 'all' : 'off');
    $required = $mode === 'all' || ($mode === 'per_device' && !empty($device['require_license']));
    if (!empty($device['terminated'])) return ['terminated', $required];
    $key = $device['license'] ?? '';
    $valid = $key !== '' && isset($licenses[$key]) && empty($licenses[$key]['disabled'])
        && in_array($device_id, $licenses[$key]['devices'] ?? [], true);
    return [$required && !$valid ? 'license_required' : '', $required];
}

function bound_devices(array $license, array $devices, string $key): array {
    return array_values(array_unique(array_filter($license['devices'] ?? [],
        fn($id) => ($devices[$id]['license'] ?? '') === $key)));
}

function prune_license_devices(array $licenses, array $devices): array {
    $original = $licenses;
    foreach ($licenses as $key => $license) {
        $licenses[$key]['devices'] = bound_devices($license, $devices, (string)$key);
    }
    if ($licenses !== $original) save_json('licenses', $licenses);
    return $licenses;
}

function retained_reports(array $reports, array $s, int $now): array {
    $cutoff = $now - max(1, (int)$s['report_retention_days']) * 86400;
    foreach ($reports as $id => $entries) {
        $kept = array_values(array_filter($entries, fn($entry) => ($entry['ts'] ?? 0) >= $cutoff));
        if ($kept) $reports[$id] = $kept;
        else unset($reports[$id]);
    }
    return $reports;
}

function clean_reports(array $s, int $now): array {
    $path = store_path('reports');
    $reports = load_json('reports');
    $retained = retained_reports($reports, $s, $now);
    if ($retained !== $reports) save_json('reports', $retained);
    elseif (is_file($path)) touch($path, $now); // catat sapuan terakhir tanpa menulis ulang isi
    return $retained;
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
