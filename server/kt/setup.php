<?php
// Dijalankan SEKALI untuk menyiapkan admin & kunci rahasia. Setelah itu nonaktif sendiri.
require __DIR__ . '/lib.php';
if (!is_dir(DATA_DIR) && !mkdir(DATA_DIR, 0755, true) && !is_dir(DATA_DIR)) {
    throw new RuntimeException('Tidak bisa menyiapkan folder data.');
}
$lock = lock_store();
$cfg = load_json('config', []);
$configured = !empty($cfg['admin_hash']);
if (!$configured) {
    $admin_pass = bin2hex(random_bytes(5));
    $publish_token = rand_token(20);
    $dl_token = rand_token(10);
    // Lindungi folder data sebelum menulis kredensial.
    if (!@mkdir(__DIR__ . '/dl/' . $dl_token, 0755, true)
        || @file_put_contents(DATA_DIR . '/.htaccess', "Require all denied\nDeny from all\n") === false
        || @file_put_contents(__DIR__ . '/dl/.htaccess', "Options -Indexes\n") === false) {
        throw new RuntimeException('Tidak bisa menyiapkan perlindungan penyimpanan.');
    }
    $s = settings();
    $s['dl_token'] = $dl_token;
    save_settings($s);
    save_json('config', ['admin_hash' => password_hash($admin_pass, PASSWORD_DEFAULT), 'publish_token' => $publish_token, 'created' => time()]);
}
unlock_store($lock);
?><!doctype html><meta charset="utf-8"><title>Penyiapan Kolak Durian</title>
<style>body{background:#0a0d14;color:#eef1f8;font-family:system-ui;max-width:620px;margin:40px auto;padding:0 20px;line-height:1.6}
code{background:#111624;padding:3px 8px;border-radius:6px;font-size:15px}.box{background:#111624;border:1px solid #1f2740;border-radius:12px;padding:18px;margin:16px 0}
a.btn{display:inline-block;background:linear-gradient(135deg,#ff7a9c,#9d86ff);color:#fff;text-decoration:none;padding:10px 18px;border-radius:8px}b.red{color:#ff9db0}</style>
<?php
if ($configured) {
    echo '<h2>Sudah disiapkan ✓</h2><p>Server sudah dikonfigurasi. Demi keamanan, halaman ini tidak menampilkan kunci lagi.</p>';
    echo '<p><a class="btn" href="admin.php">Buka Admin</a></p>';
    echo '<p style="margin-top:20px;color:#8a93ad">Kalau belum menghapus file ini, hapus <code>setup.php</code> lewat File Manager.</p>';
    exit;
}
?>
<h2>Setup berhasil 🎉</h2>
<p><b class="red">Catat sekarang</b> — tidak akan ditampilkan lagi:</p>
<div class="box">
  <p>Password admin: <code><?=htmlspecialchars($admin_pass)?></code></p>
  <p>Publish token (untuk GitHub): <code><?=htmlspecialchars($publish_token)?></code></p>
  <p>Folder installer: <code>dl/<?=htmlspecialchars($dl_token)?>/</code></p>
</div>
<p><b class="red">Penting:</b> hapus file <code>setup.php</code> lewat File Manager setelah ini.</p>
<p><a class="btn" href="admin.php">Buka Admin & login</a></p>
