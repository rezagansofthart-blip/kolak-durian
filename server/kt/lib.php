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

// ------------------------------------------------------------ skill (ZIP untuk ChatGPT/Claude/Gemini/Muse.ai)
// Tiap jenis skill disimpan di dl/<token>/<folder>/ (folder acak yang sama dengan installer, dikunci dari
// daftar isi). Versi dibaca dari nama file, mis. "skill-untuk-Kolak_Durian-v3.5.zip" → "3.5".
const SKILL_MAX_BYTES = 20 * 1048576;
const SKILLS = [
    'story'     => ['dir' => 'skill',           'label' => 'Skill Story Creator',     'example' => 'skill-untuk-Kolak_Durian-v4.3.zip'],
    'affiliate' => ['dir' => 'skill-affiliate', 'label' => 'Skill Affiliator TikTok', 'example' => 'skill-affiliator-tiktok-v1.1.zip'],
];

function skill_kind(string $kind): string { return isset(SKILLS[$kind]) ? $kind : 'story'; }

function skill_dir(array $s, string $kind = 'story'): string { return installer_dir($s) . '/' . SKILLS[skill_kind($kind)]['dir']; }

function skill_version(string $name): ?string {
    return preg_match('/(?<![\d.])v?(\d+(?:\.\d+){1,2})(?!\d|\.\d)/i', pathinfo($name, PATHINFO_FILENAME), $m) ? $m[1] : null;
}

function skill_info(array $s, string $kind = 'story'): ?array {
    if (empty($s['dl_token'])) return null;
    $root = realpath(__DIR__ . '/dl');
    $base = realpath(skill_dir($s, $kind));
    if ($root === false || $base === false || dirname($base, 2) !== $root) return null;
    $found = [];
    foreach (glob($base . '/*.[zZ][iI][pP]') ?: [] as $path) {
        if (!is_file($path)) continue;
        $name = basename($path);
        $found[] = ['file' => $name, 'version' => skill_version($name) ?? '', 'size' => filesize($path),
                    'mtime' => filemtime($path), 'path' => $path];
    }
    usort($found, fn($a, $b) => $b['mtime'] <=> $a['mtime']);
    return $found[0] ?? null;
}

function replace_skill(array $s, array $upload, string $kind = 'story'): array {
    $kind = skill_kind($kind);
    $name = preg_replace('/[^A-Za-z0-9._-]/', '_', basename((string)($upload['name'] ?? '')));
    if (strtolower(pathinfo($name, PATHINFO_EXTENSION)) !== 'zip') throw new RuntimeException('Pilih file skill berekstensi .zip.');
    if (skill_version($name) === null) throw new RuntimeException('Nama file skill harus memuat nomor versi, mis. ' . SKILLS[$kind]['example'] . '.');
    if (empty($s['dl_token'])) throw new RuntimeException('Folder unduhan belum dikonfigurasi.');
    $size = (int)($upload['size'] ?? 0);
    if ($size <= 0 || $size > SKILL_MAX_BYTES) throw new RuntimeException('Ukuran file skill harus di antara 1 byte dan 20 MB.');
    $head = @file_get_contents((string)($upload['tmp_name'] ?? ''), false, null, 0, 4);
    if ($head !== "PK\x03\x04") throw new RuntimeException('File ini bukan arsip ZIP yang valid.');
    $dir = skill_dir($s, $kind);
    if (!is_dir($dir) && !mkdir($dir, 0755, true)) throw new RuntimeException('Gagal menyiapkan folder skill.');
    $previous = skill_info($s, $kind);
    $stage = tempnam($dir, '.skill-');
    if ($stage === false) throw new RuntimeException('Gagal menyiapkan file sementara.');
    try {
        if (!@move_uploaded_file($upload['tmp_name'], $stage) || filesize($stage) !== $size
            || !touch($stage, max(time(), (int)($previous['mtime'] ?? 0) + 1))
            || !@rename($stage, $dir . '/' . $name)) {
            throw new RuntimeException('Gagal menyimpan skill baru. Skill sebelumnya masih tersedia.');
        }
    } finally {
        if (is_file($stage)) unlink($stage);
    }
    // Versi lama dihapus setelah yang baru siap, supaya aplikasi selalu mengunduh skill terbaru.
    foreach (glob($dir . '/*.[zZ][iI][pP]') ?: [] as $old) {
        if (basename($old) !== $name) @unlink($old);
    }
    return ['file' => $name, 'version' => skill_version($name), 'size' => $size];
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

// Rentang IP Cloudflare (https://www.cloudflare.com/ips/, terakhir berubah 28 Sep 2023).
const CF_RANGES = [
    '173.245.48.0/20', '103.21.244.0/22', '103.22.200.0/22', '103.31.4.0/22', '141.101.64.0/18', '108.162.192.0/18',
    '190.93.240.0/20', '188.114.96.0/20', '197.234.240.0/22', '198.41.128.0/17', '162.158.0.0/15', '104.16.0.0/13',
    '104.24.0.0/14', '172.64.0.0/13', '131.0.72.0/22',
    '2400:cb00::/32', '2606:4700::/32', '2803:f800::/32', '2405:b500::/32', '2405:8100::/32', '2a06:98c0::/29',
    '2c0f:f248::/32',
];

function ip_in_cidr(string $ip, string $cidr): bool {
    [$net, $bits] = explode('/', $cidr) + [1 => ''];
    $a = @inet_pton($ip); $b = @inet_pton($net);
    if ($a === false || $b === false || strlen($a) !== strlen($b)) return false;
    $bits = (int)$bits; $bytes = intdiv($bits, 8); $rest = $bits % 8;
    if (strncmp($a, $b, $bytes) !== 0) return false;
    if ($rest === 0) return true;
    $mask = (0xff << (8 - $rest)) & 0xff;
    return (ord($a[$bytes]) & $mask) === (ord($b[$bytes]) & $mask);
}

function client_ip(): string {
    // Header CF-Connecting-IP hanya dipercaya kalau permintaan BENAR-BENAR datang dari Cloudflare. Dulu header ini
    // dipakai mentah-mentah: siapa pun bisa mengisinya dengan IP acak dan lolos batas 5x salah password admin.
    $remote = (string)($_SERVER['REMOTE_ADDR'] ?? '');
    $cf = trim((string)($_SERVER['HTTP_CF_CONNECTING_IP'] ?? ''));
    if ($cf !== '' && filter_var($cf, FILTER_VALIDATE_IP)) {
        foreach (CF_RANGES as $range) {
            if (ip_in_cidr($remote, $range)) return $cf;
        }
    }
    return $remote;
}

function rand_token(int $n = 16): string {
    return bin2hex(random_bytes($n));
}

// ---- Log error dari aplikasi (dikirim otomatis saat gagal, atau lewat tombol di Pengaturan) ----
const LOG_DIR = DATA_DIR . '/logs';
const LOG_KEEP_PER_DEVICE = 10;      // simpan 10 kiriman terakhir per PC
const LOG_KEEP_DAYS = 14;            // hapus kiriman lebih tua dari 14 hari
const LOG_TOTAL_MAX = 50 * 1048576;  // batas total semua log di hosting (50 MB)
const LOG_MAX_UPLOAD = 3 * 1048576;  // satu kiriman maksimal 3 MB

function log_dir(string $device): string {
    return LOG_DIR . '/' . preg_replace('/[^a-f0-9]/i', '', $device);
}

/** Daftar kiriman log satu PC, terbaru dulu: [['file','ts','size','reason','version'], ...]. */
function device_logs(string $device): array {
    $out = [];
    foreach (glob(log_dir($device) . '/*.json.gz') ?: [] as $f) {
        $base = basename($f);
        if (!preg_match('/^(\d{10})_([a-f0-9]{6})\.json\.gz$/', $base, $m)) continue;
        $meta = [];
        $mf = substr($f, 0, -8) . '.meta';
        if (is_file($mf)) $meta = json_decode((string)file_get_contents($mf), true) ?: [];
        $out[] = ['file' => $base, 'ts' => (int)$m[1], 'size' => filesize($f),
                  'reason' => (string)($meta['reason'] ?? ''), 'version' => (string)($meta['version'] ?? ''),
                  'has_shot' => is_file(substr($f, 0, -8) . '.png')];
    }
    usort($out, fn($a, $b) => $b['ts'] <=> $a['ts']);
    return $out;
}

function delete_log_file(string $device, string $file): void {
    if (!preg_match('/^(\d{10}_[a-f0-9]{6})\.json\.gz$/', $file, $m)) return;
    foreach (['.json.gz', '.meta', '.png'] as $ext) @unlink(log_dir($device) . '/' . $m[1] . $ext);
    @rmdir(log_dir($device));  // hanya terhapus kalau sudah kosong
}

/** Simpan satu kiriman log lalu rapikan (per PC, umur, dan total ukuran). */
function save_device_log(string $device, string $gz, string $png, array $meta, int $now): string {
    $dir = log_dir($device);
    if (!is_dir($dir)) mkdir($dir, 0700, true);
    $base = $now . '_' . bin2hex(random_bytes(3));
    file_put_contents("$dir/$base.json.gz", $gz);
    file_put_contents("$dir/$base.meta", json_encode($meta, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE));
    if ($png !== '') file_put_contents("$dir/$base.png", $png);
    prune_logs($now);
    return "$base.json.gz";
}

function prune_logs(int $now): void {
    $all = [];
    foreach (glob(LOG_DIR . '/*', GLOB_ONLYDIR) ?: [] as $d) {
        $device = basename($d);
        foreach (device_logs($device) as $i => $row) {
            if ($i >= LOG_KEEP_PER_DEVICE || $row['ts'] < $now - LOG_KEEP_DAYS * 86400) {
                delete_log_file($device, $row['file']);
                continue;
            }
            $png = log_dir($device) . '/' . substr($row['file'], 0, -8) . '.png';
            $all[] = [$row['ts'], $device, $row['file'], $row['size'] + (is_file($png) ? filesize($png) : 0)];
        }
    }
    usort($all, fn($a, $b) => $b[0] <=> $a[0]);
    $total = 0;
    foreach ($all as [$ts, $device, $file, $size]) {
        $total += $size;
        if ($total > LOG_TOTAL_MAX) delete_log_file($device, $file);
    }
}

// ---------- Perkiraan lokasi dari alamat IP (hanya ditampilkan di dashboard pemilik) ----------
// Tingkat kota/provinsi + provider internet. Tidak menyentuh aplikasi; dicari saat dashboard dibuka, disimpan di
// data/geo.json per IP (berhasil 30 hari, gagal 6 jam) supaya layanan luar tidak dipanggil berulang kali.
const GEO_OK_TTL = 30 * 86400;
const GEO_FAIL_TTL = 6 * 3600;
const GEO_MAX_ENTRIES = 2000;
const GEO_PER_PAGE = 8;        // paling banyak IP baru yang dicari per buka dashboard
const GEO_TIME_BUDGET = 6.0;   // detik

function geo_http_json(string $url): ?array {
    if (function_exists('curl_init')) {
        $ch = curl_init($url);
        curl_setopt_array($ch, [CURLOPT_RETURNTRANSFER => true, CURLOPT_CONNECTTIMEOUT => 2, CURLOPT_TIMEOUT => 3,
            CURLOPT_FOLLOWLOCATION => false, CURLOPT_USERAGENT => 'KolakDurian-Dashboard']);
        $raw = curl_exec($ch);
        $code = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
        curl_close($ch);
        if (!is_string($raw) || $code !== 200) return null;
    } else {
        $ctx = stream_context_create(['http' => ['timeout' => 3, 'user_agent' => 'KolakDurian-Dashboard']]);
        $raw = @file_get_contents($url, false, $ctx);
        if (!is_string($raw)) return null;
    }
    $j = json_decode($raw, true);
    return is_array($j) ? $j : null;
}

function geo_clean($v): string {
    return mb_substr(trim(preg_replace('/\s+/', ' ', (string)$v)), 0, 80);
}

function geo_parse_ipwho(?array $j): ?array {
    if (!$j || empty($j['success'])) return null;
    $c = is_array($j['connection'] ?? null) ? $j['connection'] : [];
    return ['city' => geo_clean($j['city'] ?? ''), 'region' => geo_clean($j['region'] ?? ''),
            'country' => geo_clean($j['country'] ?? ''), 'cc' => strtoupper(geo_clean($j['country_code'] ?? '')),
            'isp' => geo_clean(($c['isp'] ?? '') ?: ($c['org'] ?? ''))];
}

function geo_parse_freeipapi(?array $j): ?array {
    if (!$j || (($j['countryName'] ?? '') === '' && ($j['cityName'] ?? '') === '')) return null;
    return ['city' => geo_clean($j['cityName'] ?? ''), 'region' => geo_clean($j['regionName'] ?? ''),
            'country' => geo_clean($j['countryName'] ?? ''), 'cc' => strtoupper(geo_clean($j['countryCode'] ?? '')),
            'isp' => geo_clean($j['asnOrganization'] ?? '')];
}

function geo_lookup(string $ip): ?array {
    $q = rawurlencode($ip);
    return geo_parse_ipwho(geo_http_json("https://ipwho.is/$q?fields=success,city,region,country,country_code,connection.isp,connection.org"))
        ?? geo_parse_freeipapi(geo_http_json("https://free.freeipapi.com/api/v1/json/$q"));   // cadangan
}

function geo_public_ip(string $ip): bool {
    return (bool)filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_NO_PRIV_RANGE | FILTER_FLAG_NO_RES_RANGE);
}

// Dipanggil SETELAH kunci data dilepas (pencarian ke luar tidak boleh menahan api.php).
function geo_for_devices(array $devices): array {
    try { $geo = load_json('geo', []); } catch (Throwable $e) { $geo = []; }
    $now = time();
    $need = [];
    foreach ($devices as $d) {
        $ip = (string)($d['ip'] ?? '');
        if ($ip === '' || isset($need[$ip]) || !geo_public_ip($ip)) continue;
        $g = $geo[$ip] ?? null;
        $ttl = !empty($g['fail']) ? GEO_FAIL_TTL : GEO_OK_TTL;
        if (!is_array($g) || $now - (int)($g['t'] ?? 0) > $ttl) $need[$ip] = true;
    }
    if (!$need) return $geo;
    $found = [];
    $start = microtime(true);
    foreach (array_slice(array_keys($need), 0, GEO_PER_PAGE) as $ip) {
        if (microtime(true) - $start > GEO_TIME_BUDGET) break;
        $r = geo_lookup((string)$ip);
        $found[$ip] = $r ? $r + ['t' => $now] : ['fail' => true, 't' => $now];
    }
    if (!$found) return $geo;
    try {
        $lock = lock_store();
        try {
            try { $geo = load_json('geo', []); } catch (Throwable $e) { $geo = []; }
            $geo = $found + $geo;
            if (count($geo) > GEO_MAX_ENTRIES) {
                uasort($geo, fn($a, $b) => ($b['t'] ?? 0) <=> ($a['t'] ?? 0));
                $geo = array_slice($geo, 0, GEO_MAX_ENTRIES, true);
            }
            save_json('geo', $geo);
        } finally {
            unlock_store($lock);
        }
    } catch (Throwable $e) {
        error_log('Kolak Durian: data lokasi tidak bisa disimpan.');
        $geo = $found + $geo;
    }
    return $geo;
}

// Teks singkat untuk tabel Perangkat: "Makassar, Sulawesi Selatan" (+ negara kalau bukan Indonesia).
function geo_label(?array $g): string {
    if (!$g || !empty($g['fail'])) return '';
    $parts = [];
    foreach (['city', 'region'] as $k) {
        $v = (string)($g[$k] ?? '');
        if ($v !== '' && !in_array($v, $parts, true)) $parts[] = $v;
    }
    if (($g['cc'] ?? '') !== 'ID' && ($g['country'] ?? '') !== '') $parts[] = (string)$g['country'];
    return implode(', ', $parts);
}
