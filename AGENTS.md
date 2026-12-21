# Panduan untuk AI dan developer (Codex, Claude, DeepSeek, GLM, Gemini, dan lainnya)

Baca seluruh file ini sebelum mengubah apa pun. Repo ini adalah aplikasi yang **sudah dipakai
orang sungguhan**: setiap push ke `main` langsung membuat installer baru, dan installer itu
dikirim ke PC pengguna lewat auto-update. Satu kesalahan bisa menghapus akun atau login
pengguna, atau membuat aplikasi tidak bisa dibuka di semua PC.

Bahasa: semua teks yang dilihat pengguna (UI, pesan error, installer, dashboard) berbahasa
**Indonesia**. Komentar kode juga berbahasa Indonesia.

---

## 1. Apa aplikasi ini

**Kolak Durian** (dulu bernama **Kontools**) adalah aplikasi Windows yang mengotomatiskan pembuatan
video di **Google Flow** (`flow.google.com`) memakai banyak akun Google milik pengguna. Setiap akun
punya profil Chrome sendiri. Aplikasi membuka Chrome tersembunyi per akun, mengisi prompt,
menunggu video jadi, mengunduhnya, lalu pindah akun saat kredit habis.

Bagiannya:

| Bagian | Isi |
|---|---|
| Aplikasi (`app/`, `static/`) | Server Python FastAPI di `127.0.0.1:8787` + UI HTML/CSS/JS biasa (tanpa framework). Jendela aplikasi = Chrome mode `--app`. |
| Otomasi Flow (`app/flow.py`) | Playwright `connect_over_cdp` ke Chrome sungguhan. |
| Installer (`installer/`, `kolakdurian.spec`) | PyInstaller (folder) + Inno Setup. Dibangun otomatis oleh GitHub Actions. |
| Server lisensi & dashboard (`server/kt/`) | PHP tanpa database (file JSON), dipasang di hosting `ninzcreative.my.id/kt/`. **Tidak** ikut installer. |

---

## 2. Aturan keras: JANGAN diubah

Semua ini sengaja dibuat begitu. Mengubahnya merusak instalasi pengguna yang sudah ada.

1. **`AppId` di `installer/kolakdurian.iss`** (`{6A1F3C2E-9B47-4D85-A2C1-7E5B0D4F8C93}`).
   Kalau berubah, update akan terpasang sebagai aplikasi kedua, bukan menimpa yang lama.
2. **Folder data pengguna: `%LOCALAPPDATA%\KolakDurian\data`** (`app/paths.py`, `HOME_DIR`, sejak 1.10.5).
   Versi lama memakai `%LOCALAPPDATA%\Kontools`; `paths._pick_home()` memindah (rename) folder lama itu
   saat aplikasi dibuka, jadi akun tetap login. Isinya profil Chrome (login Google), video, pengaturan,
   dan riwayat. **Jangan ganti nama lagi** tanpa migrasi seperti itu, dan jangan hapus dukungan nama
   lama `Kontools` di `paths.py`, `uninstall.py`, dan installer (pengguna lama masih bisa update).
3. **Nama exe `KolakDurian.exe`** dan nama folder PyInstaller `KolakDurian`. Installer,
   workflow, dan pembersih proses (`taskkill`) bergantung pada nama ini.
4. **Port `8787`** (`config.json`). Versi lama dan baru saling mendeteksi lewat port ini.
5. **Protokol server lisensi** (bagian 6). Aplikasi lama di PC pengguna masih memakainya.
6. **Jangan memasukkan data pribadi ke repo**: tidak ada akun, video, log, email, password,
   token, atau isi `data/`. `tools/check_fresh.py` dan build akan gagal kalau ada.
7. **Jangan menghapus atau melemahkan** cek lisensi, terminate, laporan prompt, dan EULA.
   Itu fitur keamanan pemilik.

---

## 3. Alur kerja yang benar

0. **Mulai dari `main` yang terbaru, selalu.** `main` adalah satu-satunya sumber kebenaran; semua yang
   sudah dirilis ada di sana. Jangan melanjutkan dari branch lama atau dari salinan di komputer lain.
   ```bash
   git fetch origin main
   git checkout -b perbaiki/<topik-singkat> origin/main
   ```
   Cek dulu versi terakhir di halaman **Releases** dan versi installer yang aktif di dashboard. Versi
   baru harus **lebih tinggi dari keduanya** (kalau tidak, PC pengguna ditawari update yang salah).
1. **Satu pekerjaan = satu branch**, jangan langsung ke `main`. Kalau ada branch/PR lain yang belum
   di-merge, jangan membuat versi baru di sampingnya: minta pemilik merge dulu, atau lanjutkan di
   branch itu. Dua versi yang dibuat berdampingan (contoh lama: 1.9.2 dan 1.10.3) membuat fitur salah
   satunya hilang.
2. Ubah kode. Ikuti gaya yang ada: fungsi kecil, komentar Bahasa Indonesia, tanpa dependensi baru
   kecuali benar-benar perlu (tambahkan ke `requirements.txt`).
3. **Uji** (bagian 5). Minimal: kompilasi, cek JS, mode demo.
4. **Kalau mengubah aplikasi** (`app/`, `static/`, `installer/`, `kolakdurian.spec`, `config.json`,
   `requirements.txt`): naikkan versi di **`app/version.py`** (`APP_VERSION = "x.y.z"`).
   - perbaikan kecil: `1.6.2` → `1.6.3`
   - fitur baru: `1.6.x` → `1.7.0`
   Nomor `?v=` di `static/index.html` (`style.css?v=…`, `app.js?v=…`, `icon.png?v=…`) diisi otomatis
   dengan versi ini saat halaman dikirim (`main.py`, fungsi `index`), jadi cukup naikkan `APP_VERSION`.
5. **Buka Pull Request** ke `main` dan tulis apa yang diubah dan bagaimana diuji.
   **Pemilik repo yang memutuskan merge.** Jangan push ke `main` tanpa izin pemilik.
6. Setelah merge, GitHub Actions membangun `KolakDurian-Setup-x.y.z.exe` dan menerbitkannya di
   halaman **Releases**. Pemilik lalu mengunggah file itu di dashboard (kartu "Update & installer")
   supaya PC pengguna mendapat popup update.
7. **Hapus branch setelah merge** (tombol "Delete branch" di PR). Repo hanya boleh punya `main` plus
   branch yang sedang dikerjakan.

Aturan installer:
- Installer yang diberikan ke pengguna atau diunggah ke dashboard **hanya** dari halaman **Releases**
  (hasil build `main`). Installer dari branch/PR (artefak "Cek branch") atau build lokal hanya untuk uji
  di PC pemilik, **jangan** diunggah ke dashboard.
- Jangan membuat installer sendiri di luar GitHub Actions untuk dirilis.

Pengaman otomatis:
- Build **gagal** kalau versi di `app/version.py` sudah pernah dirilis (supaya installer lama tidak
  tertimpa diam-diam). Naikkan versinya.
- Perubahan yang **hanya** menyentuh `server/**`, file `*.md`, atau `.github/**` **tidak** memicu build installer.
- Installer resmi hanya disimpan di **Releases** (bukan artifact). Installer uji dari PR disimpan sebagai
  artifact **1 hari** saja. Jangan menambah artifact besar lagi: jatah penyimpanan Actions akun ini 0,5 GB.

---

## 4. Peta kode

```
app/
  __main__.py     titik masuk: jalankan server, buka jendela, berhenti sendiri saat tidak dipakai
  main.py         semua endpoint API (/api/...), gerbang lisensi, update otomatis
  worker.py       antrean job, pembagian akun, pindah akun saat kredit habis, mode demo
  flow.py         otomasi Google Flow (selektor UI ada di DEFAULT_UI)
  chrome.py       menjalankan Chrome per akun (tersembunyi), jendela login, pembersih Chrome tertinggal
  store.py        penyimpanan JSON (jobs, profiles, meta, logs) dengan satu kunci (RLock)
  safejson.py     simpan/baca JSON tahan mati listrik: fsync + ganti atomik, cadangan `.bak`,
                  file rusak dipulihkan dari cadangan dan disimpan sebagai `.rusak-*`. Semua file
                  data (jobs, profiles, meta, merges, config, editor) wajib lewat modul ini, jangan
                  `write_text` langsung (dulu laptop mati saat menyimpan = semua project hilang).
                  Folder login akun (`data/profiles/profile_*`) TIDAK BOLEH dihapus otomatis kecuali
                  tercatat di `meta.pending_profile_delete` (akun yang sengaja dihapus user). Folder
                  lain yang tidak ada di daftar akun dikembalikan sebagai akun (`cleanup_orphan_profiles`).
  import_zip.py   impor project ZIP Story Creator (manifest.json, schema_version "1.0" / "2.0")
  publish.py      publish.json opsional di ZIP → tab Publikasi (thumbnail + teks YouTube/Facebook/TikTok)
  merge.py        gabung video per project (ffmpeg bawaan dari imageio-ffmpeg), trim, downscale 360p
  license.py      klien server lisensi: cek izin, aktivasi kode, laporan prompt diam-diam
  paths.py        lokasi folder data + gabungan config bawaan & milik pengguna
  version.py      APP_VERSION (satu-satunya sumber nomor versi)
static/           index.html, app.js, style.css, ikon, huruf (OFL)
installer/        kolakdurian.iss (Inno Setup), eula.txt (Bahasa Indonesia), gambar wizard
server/kt/        server lisensi + dashboard admin (PHP), lihat bagian 6
tools/check_fresh.py   gagal kalau ada data pribadi/bekas di paket
config.json       pengaturan bawaan (pengguna punya salinan sendiri di folder data)
```

Hal penting yang sering salah:

- **Status job**: `queued`, lalu salah satu `opening`/`preparing`/`generating`/`downloading`/`checking`
  (lihat `RUNNING_STATES` di `store.py`), lalu `done` / `failed` / `cancelled`.
- **Selalu ubah job lewat `store.update_job` / `store.cancel_jobs`**, jangan menyunting `store.jobs`
  tanpa `store.lock`. `update_job` menulis `jobs.json` langsung untuk field penting (`BACKUP_FIELDS`), selain itu
  ditunda ±1 dtk (`save_soon`; `store.flush()` sebelum aplikasi keluar). Untuk perubahan massal pakai satu kunci +
  satu `store.save()` (contoh: `Store.cancel_jobs`, `add_job(save=False)` di importir).
- **Config pengguna menang**, kecuali kunci di `PROGRAM_KEYS` (`paths.py`) yang selalu dari program.
  Kalau menambah pengaturan yang harus ikut versi baru, tambahkan ke `PROGRAM_KEYS`.
- **Chrome per akun berjalan tersembunyi** (`--headless=new`) dengan `--user-data-dir` di
  `data/profiles/profile_<id>`. Satu profil hanya boleh dipakai satu Chrome. Kalau ada Chrome
  tertinggal, Chrome baru untuk profil itu langsung berhenti. `chrome.kill_profile_chromes()` membersihkannya
  (saat aplikasi dibuka, ditutup, dan saat Chrome baru gagal). Jangan pernah mematikan semua `chrome.exe`:
  Chrome pribadi pengguna dan jendela aplikasi (profil `app_window`) harus aman.
- **Edit prompt & gambar** (`PUT /api/jobs/{id}/prompt` dan `PUT /api/jobs/{id}/images`): gambar baru disimpan di
  `uploads/` dengan nama `edit_<acak>`, gambar lama yang tidak dipakai kartu lain langsung dihapus, dan sisanya ikut
  terhapus oleh "Bersihkan". Fitur revisi prompt dengan AI (ChatGPT/Muse/Gemini + ekstensi Chrome) **sudah dihapus**
  sejak 1.11.0; sisa profilnya (`data/ai_chrome`) dihapus otomatis saat aplikasi dibuka (`remove_ai_chrome_profiles`), dan sekali lagi oleh "Bersihkan". Jangan dikembalikan tanpa izin pemilik.
- **Tombol "Bersihkan"** (`/api/jobs/delete-all` → `main.clean_storage`) menghapus kartu hasil, gambar `uploads/`
  dan `screenshots/` yang tidak dipakai job tersisa, cache Chrome tiap akun (daftar `PROFILE_CACHE_DIRS`), dan
  folder profil akun yang sudah dihapus. **Jangan pernah** menambahkan `Network`, `Login Data`, `Local Storage`,
  `IndexedDB`, atau `Service Worker/Database` ke daftar itu: di sanalah login Google akun tersimpan.
- **Hapus akun selalu menghapus folder profilnya** (`delete_profile` → `_delete_profile_folder`). Kalau Chrome masih
  mengunci file, nama foldernya dicatat di `meta.json` (`pending_profile_delete`) dan dihapus oleh
  `cleanup_orphan_profiles()`, yang juga berjalan saat aplikasi dibuka dan saat "Bersihkan". Folder profil yang
  tidak punya akun (lebih dari 10 menit) dianggap sisa. Jangan kembalikan opsi "simpan data login": itu yang dulu
  membuat folder sisa menumpuk.
- **Teks Google Flow berbeda per bahasa akun** (Indonesia/Inggris). Semua selektor dan teks tombol ada di
  `DEFAULT_UI` (`flow.py`) dan bisa berupa daftar alternatif. Selalu dukung keduanya. Contoh teks reset
  kredit yang sudah dicek langsung di Flow:
  - `Kredit diperbarui setiap hari pukul 14.04` (ID, akun gratis)
  - `Direset pada 25 Nov pukul 22.44` (ID, akun berbayar)
  - `Resets Nov 25 at 10:44 PM` (EN, akun berbayar: bulan dulu, jam 12 jam)
- **ZIP Story Creator**: jumlah scene 1–5.000 per ZIP (order harus urut mulai 1; sejak 1.19.0, dulu 1–100). Durasi bawaan di `generation.duration_seconds`; sejak 1.12.0 tiap scene boleh punya `duration_seconds` sendiri (minimal 3 detik, maks. `max_duration_sec`). Kalau semua scene punya durasi sendiri, durasi bawaan boleh dikosongkan.
- **Durasi**: slider Omni 1.2 bernilai 0–12 = 3–15 detik (`duration_offset` 3). Akun gratis dibatasi 10 detik
  oleh Flow. Durasi 1–2 detik dibuat 3 detik lalu dipotong (`merge.trim_video`).
- **Kualitas**: 720p = 3 kredit/detik s/d 10 dtk lalu 6/detik; 360p = 1 lalu 2 (`credit_rate`).
  "Kualitas unduhan 360p" pada video 720p = unduh lalu `merge.downscale_video`.
- **Jangan menambah pustaka berat** ke UI. UI sengaja tanpa framework dan tanpa memanggil internet
  (huruf ikut dibawa di `static/fonts`).

---

## 5. Cara menguji

Tanpa Windows dan tanpa akun Google pun sebagian besar bisa diuji.

```bash
pip install -r requirements.txt
python -m py_compile app/*.py kolakdurian.py     # sintaks Python
node --check static/app.js                         # sintaks JavaScript
python tools/check_fresh.py                        # tidak ada data pribadi
```

**Mode demo** (tanpa Chrome, job disimulasikan): salin repo ke folder sementara, ubah `config.json`
di salinan itu menjadi `"demo_mode": true` (dan `"license_server"` ke server tiruan atau kosong), lalu:

```bash
python -m app --no-window --stay      # buka http://127.0.0.1:8787
```

Jangan commit `config.json` dengan `demo_mode: true`.

Mode demo **tidak** membuat file video, jadi fitur gabung video perlu diuji dengan file mp4 sungguhan
(lihat `merge.plan_project` + `merge.merge_videos`). Hal yang hanya bisa diuji di Windows dengan akun
sungguhan: alur Google Flow (`flow.py`), installer, dan update otomatis. Tulis di PR kalau belum diuji.

Saat GitHub Actions menguji exe, variabel `KD_BUILD_TEST=1` membuat aplikasi **tidak** menghubungi
server lisensi (supaya mesin build tidak tercatat sebagai perangkat).

---

## 6. Server lisensi & dashboard (`server/kt/`)

PHP 8, tanpa database. Dipasang di `public_html/kt/` hosting **ninzcreative.my.id**.
Domain lain di hosting yang sama (`rizrezsuf.my.id`, `varatisan`) **jangan disentuh**.

| File | Fungsi |
|---|---|
| `api.php` | Dipanggil aplikasi. `POST action=check` (izin, wajib lisensi, info update), `action=license` (aktivasi kode), `action=report` (laporan prompt), `action=log` (log error). |
| `admin.php` | Dashboard pemilik: login, lupa password (OTP email), mode lisensi, perangkat (terminate/hapus), kode lisensi, unggah installer, aktivitas prompt. |
| `download.php` | Mengirim installer terbaru ke perangkat yang diizinkan; `?f=skill` mengirim ZIP skill Story Creator. |
| `lib.php` | Baca/tulis JSON, pengaturan bawaan, deteksi installer terbaru di `dl/<token>/`. |
| `publish.php` | Penanda versi dari luar (pakai `publish_token`). |
| `setup.php` | Sekali pakai untuk pemasangan baru; **hapus dari server setelah dipakai**. |
| `data/geo.json` | Perkiraan lokasi per IP (kota/provinsi + provider) untuk kolom "IP & lokasi" di tabel Perangkat. Lihat bagian 45. |
| `data/`, `dl/` | Data asli & installer. **Hanya ada di hosting**, dikunci `.htaccess`, tidak boleh masuk repo. |

Protokol yang dipakai aplikasi (jangan diubah tanpa menjaga kompatibilitas versi lama):

- `check` mengirim `device_id`, `name`, `version`, `license` dan menerima JSON
  `{ok, allowed, reason ("terminated" | "license_required" | ""), license_required, update: {version, changelog, url, mandatory} | null}`.
  Sejak 1.13.0 juga `skill: {version, file, size, updated, url} | null` (hanya untuk perangkat yang diizinkan).
- **Skill Story Creator** (sejak 1.13.0): pemilik mengunggah ZIP skill di dashboard (kartu Pembaruan → "Skill Story
  Creator"); nama file wajib memuat versi (mis. `skill-untuk-Kolak_Durian-v3.5.zip`), maks. 20 MB, disimpan di
  `dl/<token>/skill/` dan versi lama dihapus. Aplikasi menampilkan versinya di bawah kotak Proyek Story Creator;
  tombol **Unduh skill** menyimpan ZIP ke folder Downloads (`POST /api/skill/download`).
- `report` mengirim `device_id`, `name`, `ref` (id job), `prompt` (disimpan s/d 6000 karakter), `mode`,
  `status` (`antre`/`selesai`/`gagal`), `account`, dan sejak 1.6.2 `model`, `ratio`, `duration`,
  `quality`, `resolution`, `images`, `project`, `scene`. Maksimal 50 laporan per PC, dihapus otomatis
  sesuai "hari simpan".
- `log` (sejak 1.9.2) mengirim `device_id`, `name`, `version`, `reason`, `data` (JSON yang di-gzip lalu
  base64: info, akun dengan email disamarkan, 40 job terakhir, 300 log terakhir, ekor `app.log` 200 KB) dan
  `shot` (PNG screenshot error terakhir, opsional). Hanya untuk PC yang sudah terdaftar, paling cepat 1x per
  60 detik, maks. 3 MB. Disimpan di `data/logs/<device_id>/`: 10 terakhir per PC, 14 hari, total maks. 50 MB.
  Dilihat di dashboard lewat tombol **Log** di tabel Perangkat. Aplikasi mengirim otomatis saat ada log
  error (maks. 10 menit sekali, bisa dimatikan di Pengaturan) dan lewat tombol **Kirim log** di menu samping (sidebar), di atas status koneksi.
- Aplikasi cek ulang ke server tiap 2 menit saat dipakai, tiap 5 menit di latar belakang, dan tiap
  15 detik selama layar lisensi/blokir tampil. Kalau server mati, izin terakhir berlaku s/d 1 hari.

Mengubah server: ubah file di `server/kt/`, uji lokal dengan `php -S 127.0.0.1:9922 -t server`
(buat `server/kt/data/config.json` uji sendiri; jangan di-commit), lalu pemilik mengunggahnya ke
hosting lewat cPanel File Manager. File di hosting memakai akhir baris CRLF; perhatikan itu kalau
menambal file secara otomatis.

---

## 7. Checklist sebelum membuka PR

- [ ] Tidak mengubah hal di bagian 2.
- [ ] `py_compile`, `node --check`, dan `tools/check_fresh.py` lolos.
- [ ] Diuji di mode demo (dan di Windows kalau menyentuh Chrome/Flow/installer). Tulis yang belum bisa diuji.
- [ ] `app/version.py` dinaikkan kalau aplikasi berubah (nomor `?v=` di `index.html` ikut otomatis).
- [ ] Teks baru berbahasa Indonesia; teks Flow didukung dalam Indonesia dan Inggris.
- [ ] Tidak ada data pribadi, token, email, atau file dari folder `data/`.
- [ ] Deskripsi PR: apa yang diubah, kenapa, bagaimana diuji.

## 17. Tampilan installer (dibuat di 1.17.3)

- `WizardStyle=modern dynamic` (ikut mode terang/gelap Windows), halaman sambutan aktif, banner merek
  `installer/images/wizard-*.png` dan ikon `small-*.png` (beberapa ukuran per skala DPI; dibuat dari `static/icon.png`).
- Bahasa: `installer/Indonesian.isl` (dasar terjemahan tidak resmi dari repo jrsoftware/issrc, kata-katanya
  disederhanakan: Lanjut, Folder, File, Uninstall) + `[Messages]` di `kolakdurian.iss` untuk teks sambutan/selesai.
  Teks tombol lisensi harus tetap "Saya menerima perjanjian ini" karena dirujuk di `eula.txt`.

## 18. Pop-up hadiah poin Flow (1.17.3)

- `FlowRunner.claim_bonus()` (dipanggil di awal setiap putaran `dismiss_popups`) mengklik tombol di
  `ui["claim_buttons"]` ("Klaim poin bonus", "Claim bonus points", ...) pada pop-up yang membicarakan poin, lalu
  menutup konfirmasinya ("... berhasil diklaim" → Oke). Atas permintaan pemilik: poinnya gratis dan pop-up ini
  menutupi halaman sehingga generate gagal. "Lain kali" tidak pernah diklik; panel akun tidak disentuh.

## 50. Project tidak ditemukan & upload yang ditolak (1.20.8)

Dari log pemilik (21 Des 2026, sejak 1.20.7): 26× "Tombol 'Project baru' tidak ditemukan" dan 21× "Upload gambar tidak
selesai dalam 90 detik" (selalu file `*_char_02.png` yang sama). Keduanya dicek di Chrome pemilik.
- **Tab beranda disimpan di localStorage**: `flow-home-selected-tab` = `{"tab":"quick-flows"|"projects",
  "hasQuickFlowsTab":true}`, tur = `flow-home-walkthrough-seen` = `"true"`. Di tab "Alur cepat" ada 0
  `flow-project-card` dan tidak ada tombol "Project baru" → hapus/cari project juga tidak menemukan apa pun.
  Dulu tab "Project" baru diklik 1x setelah 4 dtk; kalau beranda lambat dimuat, klik itu meleset.
- `FlowRunner._go_home()` (semua `goto(flow_url)`) memasang init script `_HOME_PREFS_JS` (sekali per halaman, hanya
  untuk host `flow_url`) yang menulis tab "projects" + tur sudah dilihat SEBELUM halaman dimuat (terbukti di Flow asli:
  muat ulang langsung di tab Project). `_show_projects(wait)` tetap menunggu kartu/tombol, menutup tur, dan mengklik
  tab "Project" kalau perlu. Dipakai di `new_project`, `delete_project`, `_still_listed`, `delete_all_projects`,
  `find_project`. `new_project`: beranda tidak siap → muat ulang 1x; klik "Project baru" maks. 3x.
- **Upload ditolak**: Flow menampilkan `<flow-snackbar class="error">` "Gagal mengupload <nama file>" ±0,5 dtk setelah
  file dipilih dan file itu tidak pernah masuk pemilih aset (diuji dengan file rusak). Item yang sedang diunggah
  bertuliskan "Mengupload <nama>" (+ progress bar), sehat selesai ±7 dtk. `_upload_errors()` membaca snackbar baru
  (yang lama ditandai `data-kd-seen`); `_upload_many_via_picker` mengunggah ulang 1x file yang ditolak lalu melempar
  `FlowRejected("upload", …)` (nama file + teks asli Flow); `_upload_via_picker` langsung melempar. Job gagal dalam
  hitungan detik, bukan 90 dtk. Alasan penolakan `char_02` di akun pemilik belum terlihat langsung (file sudah dibersihkan).
- Jeda 10 dtk setelah unggah + 5 dtk sebelum generate (§28) TIDAK diubah: itu permintaan pemilik, bisa diatur di Pengaturan.

## 49. Tur beranda Flow (1.20.7)

- Sejak 16 Des 2026 beranda Flow menampilkan tur "Welcome to the new Flow homepage" (1/3, tombol "Next"/"Skip")
  = `div.walkthrough-dialog` + `div.walkthrough-click-shield` yang menahan SEMUA klik (tab "Project" dan tombol
  "Project baru" tidak bisa diklik → job gagal). Tab bawaan kini "Alur cepat"/"Quick Flows".
- `FlowRunner.dismiss_walkthrough()`: klik "Skip"/"Lewati" (cadangan "Next" sampai habis, maks. 6 kali), dipanggil di
  `dismiss_popups()` dan di `new_project()` sebelum & sesudah membuka tab "Project". Dicek di Chrome pemilik: setelah
  Skip, tur tidak muncul lagi dan Flow mengingat tab "Project". Panel akun & halaman project tidak berubah.

## 48. Tampilan Flow Des 2026: tombol Project baru & rasio gambar (1.20.6)

Dicek langsung di Chrome pemilik (15 Des 2026), sampai video (Omni 1.2 Flash 360p 3 dtk) dan gambar
(Nano Banana 2.1) benar-benar jadi; project uji dihapus lagi.
- Beranda baru: kotak agen di atas, tab "Alur cepat / Project / Academy", tombol `button.projects-grid-new-project-button`
  ("add Project baru") di grid project. `new_project` memakai selector baru + lama, membuka tab "Project"
  (`home_projects_tab`) kalau tombolnya belum tampil, dan GAGAL kalau alamat tidak pindah ke `/project/` (kotak agen
  beranda juga `div[role=textbox]`, jadi tanpa cek ini prompt bisa terkirim ke agen).
- Mode Gambar: rasio sekarang menu tarik-turun (`button.aspect-ratio-menu-trigger`, aria-label "Rasio aspek: 9:16",
  `menuitemradio` "16:9 Layar lebar" / "9:16 Story"); `_pick_image_ratio` memilih & memverifikasi, chip setelan
  berisi `crop_16_9`/`crop_9_16` dan ikut dicek. Ada "Tingkat penalaran" (Rendah/Sedang/Tinggi) — dibiarkan.
- Tetap sama (dicek): panel setelan video (radio Video/Frame/Bahan/16:9/9:16/360p/720p/x1–x4, slider Durasi),
  tombol kirim, `flow-video-tile`/`flow-image-tile`, menu "Opsi lainnya" → Download ("360p Ukuran asli",
  "720p Resolusi ditingkatkan"; gambar "1K Ukuran asli (1K)"), `flow-project-card` + "Hapus project", pop-up
  log perubahan (iframe changelog, tombol "Mulai").

## 47. Catatan pembaruan rapi (1.20.5)

- `#updateNote` sekarang `<div>` yang diisi `renderUpdateNote()` (hanya `textContent`): baris yang diawali `•`, `- `,
  `* `, `– ` atau `1. ` jadi daftar, baris lain jadi paragraf (baris pertama tebal kalau ada lebih dari satu baris).
  Catatan satu baris "Judul • poin • poin" juga dipecah per `•`. Dulu baris baru dari dashboard melebur jadi satu
  paragraf. Versi aplikasi lama tetap menampilkan satu paragraf.

## 46. Banner cookie Flow (1.20.4)

- Flow menampilkan banner cookie di bawah halaman (`div.glue-cookie-notification-bar`, tombol
  `.glue-cookie-notification-bar__accept` "Setuju" dan `.glue-cookie-notification-bar__reject` "Tidak, terima kasih";
  divalidasi di Chrome pemilik, Des 2026). Banner ini menutupi kotak perintah → job gagal dengan screenshot error.
- `FlowRunner.dismiss_cookie_bar()` dipanggil di awal `dismiss_popups()`: selalu klik tombol MENOLAK (kelas
  `__reject`, cadangan teks `ui["cookie_reject"]`). **"Setuju" tidak pernah diklik** (permintaan pemilik + pilihan
  paling menjaga privasi). Pilihan disimpan Flow di profil Chrome, jadi biasanya sekali per akun.

## 45. Perkiraan lokasi dari IP di dashboard (server saja, tanpa versi aplikasi baru)

- Kolom Perangkat "IP & lokasi": kota/provinsi (+ negara kalau bukan Indonesia) dan provider internet, dari IP
  terakhir yang dicatat `api.php`. **Aplikasi tidak diubah** dan tidak meminta izin lokasi apa pun.
- Dicari di `admin.php` SETELAH kunci data dilepas (`geo_for_devices`): ipwho.is (HTTPS, tanpa kunci), cadangan
  free.freeipapi.com. Maks. 8 IP baru per buka dashboard, batas 6 dtk; disimpan di `data/geo.json` per IP
  (berhasil 30 hari, gagal 6 jam, maks. 2000 entri). IP lokal/privat dilewati.
- Ketelitian tingkat kota, bisa meleset (internet seluler) dan tidak berguna dengan VPN. Data lokasi termasuk data
  pribadi (UU PDP) → hanya untuk pemilik, jangan dikirim ke aplikasi atau ke pihak lain, jangan masuk repo.

## 44. Perbaikan audit pipeline Flow 1.20.2 (1.20.3)

- `FlowRunner.check()`/`visible()`/`click_css()`: halaman/Chrome tertutup → `FlowError(FlowRunner.CLOSED)` (dikenali
  `worker._browser_closed` → diulang otomatis). Dulu loop menunggu menelan errornya lalu melempar `NotLoggedIn`
  (akun sehat ditandai belum login) atau "Tidak menemukan … di Flow". Timeout biasa tetap seperti dulu.
- `OutOfCredits` saat saldo tidak terbaca / terbaca terlalu tinggi: kredit akun dicatat `biaya ditolak − 1` (atau
  saldo yang terbaca kalau lebih kecil) supaya scene berikutnya tidak membuka akun yang sama berulang kali.
- `_click_tile_retry`: kegagalan BARU (juga pesan lain) dicek lebih dulu dan tidak masuk patokan (`snap & now`).
- Lampiran kembar (nama file sama) dibuang di `add_ingredients`, `_make_thumbnail` dan `publish.parse`.
- `ChromeSession._start`: batas waktu nyata 60 dtk + `connect_over_cdp(timeout=5000)` (dulu bisa ±30 menit).
- Thumbnail: Chrome tertutup diulang maks. `MAX_CLOSED_RETRIES` di akun yang sama (`closed_tries`, dinolkan saat jadi /
  Buat ulang), pesan Indonesia kalau habis; pesan asli Flow dicatat; kalimat "Video diulang…" dibuang dari keterangan.
- `LoginOpen`: jendela login dibuka setelah akun dikunci (gambar scene & thumbnail) → kembali antre tanpa
  `logged_in=False` dan tanpa mencatat akun "sudah dicoba". `login_done` tanpa jendela login untuk akun yang sedang
  dipakai job → tidak ditandai `finishing_logins`.
- `_commit_v1`: master dari FILE ZIP selalu dicatat di `image_masters` (done, source zip), juga tanpa tahap gambar;
  master dari PROMPT tetap hanya kalau ada tahap gambar.
- `_drop_old_video` menolkan `closed_tries` & `duration_used`; video ditolak Flow (`policy`/`other`) → `project_url`
  dikosongkan (tidak ada "Unduh ulang" palsu); `duration_used` disimpan saat generate dan dipakai `_redownload` untuk
  memotong; `_thumb_refs` juga menunggu referensi/master "done" dari prompt yang filenya hilang (dibuat ulang scene-nya).
- `Store.__init__`: profil `checking` → `idle`; thumbnail `running` saat aplikasi ditutup → `pending` (dulu "Buat ulang"
  ditolak "sedang dibuat" selamanya — temuan tinjauan sendiri).

## 43. Perbaikan audit 1.20.1 (1.20.2)

- Thumbnail ditolak karena KEBIJAKAN prompt (`policy`) tidak menaikkan `flow_rejects` akun (hanya `unusual`/`busy`).
- `_claim_thumbnail`: menunggu login hanya untuk akun aktif yang belum dicoba (`_waiting_for_login`); pesan gagal
  sesuai penyebab (ditolak Flow di semua akun / belum ada akun login / jatah gambar habis).
- `static/publish.js`: draf PER PROYEK (`pub.pending[project_id][platform][kolom]`); simpan berurutan lewat
  `pub.savePromise` (`flushPublishDraft` menunggu PUT yang sedang berjalan + draf yang masuk selama itu); gagal
  sementara → digabung kembali per platform ke draf proyek yang sama, 404 (proyek dihapus) → dibuang.

## 42. Tab Publikasi: thumbnail + teks YouTube/Facebook/TikTok dari ZIP (1.20.0)

- Sumber: file OPSIONAL `publish.json` di akar ZIP (manifest.json schema 1.0/2.0 TIDAK berubah; ZIP tanpa file ini
  tetap jalan). Dibaca `publish.parse()` — tidak pernah menggagalkan impor: bagian yang salah diabaikan dan muncul
  sebagai `publish_warnings` di pratinjau (toast di kotak ZIP). Maks. 1 MB.
- Format (semua bagian opsional):
  ```json
  {"thumbnail": {"prompt": "...", "aspect_ratio": "16:9", "references": ["char_01"], "attach_master": false},
   "youtube":  {"title": "...", "description": "...", "hashtags": ["#a", "b"], "tags": ["tag satu", "tag dua"]},
   "facebook": {"title": "...", "description": "...", "hashtags": ["#a"]},
   "tiktok":   {"product_name": "...", "product_description": "...", "hashtags": ["#a"]}}
  ```
  `aspect_ratio`: "16:9" (bawaan) atau "9:16". `hashtags`: daftar (satu item = satu hashtag, spasi dibuang) atau
  teks dipisah spasi; `#` ditambahkan otomatis. `tags`: daftar atau teks dipisah koma. `references` = id di
  `references` manifest 2.0 (yang tidak ada diabaikan + peringatan).
- Disimpan di `store.meta["publish"][project_id]` (`publish.save` saat impor non-dry-run). Impor rentang berikutnya
  tidak menimpa platform/thumbnail yang sudah disunting (`edited`). **Semua kartu proyek dihapus →
  `Store.prune_publish` menghapus data + file thumbnail** (dipanggil dari `Store.delete_job`, juga saat Bersihkan).
- Thumbnail (1.20.1): TIDAK lewat `self.tasks`. Status "pending" di meta = antre; `_claim` memanggil
  `_claim_thumbnail` SETELAH cek jeda aman. Akun dipilih seperti tahap gambar (`_pick_image_profile`); menunggu
  (keterangan `wait`, tidak membuat `busy()` True) kalau gambar referensi/master yang dipakai thumbnail masih akan
  dibuat oleh scene aktif yang MEMAKAINYA, kalau akun sibuk/login, atau kalau semua akun diistirahatkan (ditolak
  Flow). Gagal hanya kalau tidak ada akun dengan jatah gambar. Setiap klaim memberi token `run`; `_make_thumbnail`
  hanya menyimpan hasil kalau token masih sama (impor ulang / Buat ulang / proyek dihapus di tengah = hasil dibuang).
  Lampiran maks. `max_video_inputs`. Akun yang membuat thumbnail tampil "Sedang dipakai".
- API (kunci URL = `_publish_key(project_id)` = sha256[:24], karena project_id boleh berisi "/"):
  `GET /api/publish`, `PUT /api/publish/{key}` (suntingan teks), `POST /api/publish/{key}/thumbnail` (buat ulang,
  `prompt` opsional; 409 kalau sedang dibuat), `.../thumbnail/use` (riwayat), `.../thumbnail/download` → Downloads
  "<nama ZIP> - Thumbnail.png" (klik lagi = salinan yang sama).
- UI: `static/publish.js` (tab "Publikasi"): kartu thumbnail + tab platform, penghitung batas platform
  (`publish.LIMITS`; hitungan hashtag sama dengan `publish.hashtags`), simpan otomatis 0,7 dtk (polling tidak
  menimpa suntingan yang belum/sedang disimpan; draf prompt thumbnail disimpan per proyek), `window.flushPublishDraft`
  dipanggil sebelum Keluar / update / impor versi lama.
- **BUKAN bug**: menghapus semua kartu proyek saat thumbnail sedang dibuat ikut menghapus data publikasinya dan
  membatalkan pembuatannya — permintaan pemilik ("hapus proyek = judul, deskripsi, thumbnail ikut terhapus").

## 41. Perbaikan audit 1.19.2 (1.19.3)

- `can_redownload`: `flow_video_ready` eksplisit False + `project_url` None (project dihapus lewat "Hapus semua
  project Flow") = tidak bisa unduh ulang. Job lama tanpa kunci `flow_video_ready` tetap memakai "download" di
  `steps_done`.
- **Ganti akun Google** ditangani di `Store.update_profile`: kalau `email` berubah (huruf besar/kecil diabaikan),
  `image_limited`, `images_used`, `images_day`, hitungan Ditolak Flow, `reset_at`, `credits`, `depleted` dinolkan —
  kecuali field itu ikut dikirim di pembaruan yang sama (nilai baru dari Flow). Berlaku untuk semua jalur (deteksi
  login otomatis, cek kredit, saat job berjalan).
- `login_done`: hitungan Ditolak Flow dinolkan SETELAH jendela login benar-benar tertutup (kalau masih terbuka,
  dinolkan saat jendela ditutup).
- Editor: kolom Fade masuk/keluar ikut diperbarui oleh `clampMusicFades`.
- **BUKAN bug**: "MAX_TOTAL_BYTES hanya dari header `file_size`" — zipfile Python berhenti di `file_size` yang
  tercatat lalu gagal CRC (diuji: entri 30 MB ber-header 100 byte ditolak, RAM puncak 0,06 MB), jadi jumlah header
  memang batas byte yang bisa ditulis.

## 40. Perbaikan audit 1.19.1 (1.19.2)

- **↻ di kartu gagal Flow**: `_click_tile_retry` mengembalikan PATOKAN (Counter) atau None. Kartu lama berubah jadi
  proses → hitungan sesudahnya; kartu lama tetap ada / kegagalan baru muncul dalam 15 dtk → hitungan SEBELUM klik.
  Dulu (1.19.1) patokan diambil sesudah 15 dtk sehingga kegagalan cepat "tertelan" → menunggu sampai timeout.
- **Unduh ulang setelah terputus saat generating**: `can_redownload` juga benar kalau `project_url` ada dan
  `generate` sudah diklik; `_redownload` menunggu videonya jadi (`FlowRunner.wait_video_done`: gagal hanya kalau
  SEMUA kartu di project gagal).
- **Langkah "generate"** ditandai lewat `submit(before_click=...)` TEPAT sebelum klik (setelah cek kredit & jeda),
  jeda aman dihitung sesudah klik. `_process_loop` memakai biaya terbaru (`cost_for`) saat pindah akun.
- **Jatah gambar habis saat runtime** (`ImageLimit` di tahap video) → `"image_limit"`: akun tidak dihitung "sudah
  dicoba" (`limited_here` mencegah akun yang sama dipilih lagi) → job kembali antre, bukan "Tidak ada akun".
- `rest_until()` tidak pernah mengembalikan waktu lampau. `_v2_video_images` memakai master proyek terbaru yang ada
  di disk. Importir menolak kompresi selain Stored/Deflate dan menangkap `zlib.error`/`EOFError`.
- Bersihkan ditolak (409) saat data dibekukan / update dipasang. `migrate.import_old` menulis lewat
  `safejson.write_json` (atomik + `.bak` baru). Fade musik dirapikan di semua perubahan musik (`clampMusicFades`).
  Gabung: klip "Duration: N/A" dihitung dari stream video. Profil yang login ke akun Google LAIN (email berubah):
  jatah gambar, jadwal reset & hitungan Ditolak Flow dinolkan.
- Tinjauan ulang mandiri semua perubahan 1.19.0–1.19.2 (baris per baris): menemukan & memperbaiki perulangan tanpa
  akhir pada `image_limit` dan `wait_video_done` yang menganggap kartu gagal lama sebagai gagal.

## 39. Perbaikan audit 1.19.0 (1.19.1)

- **Impor ZIP atomik**: semua gambar dibaca & disimpan dulu (`save_upload`), baru meta + kartu ditulis di dalam
  `store.lock` (`_commit_v1` / `_commit_v2`). Gambar rusak → `ZipImportError` (HTTP 400), 0 kartu masuk antrean.
  JANGAN pakai `zf.read()`: `_read_limited()` membaca maks. `limit` byte (zip bomb dengan `file_size` palsu).
  `_keep_previous(..., data_dir)` membuat ulang referensi/master "done" yang filenya hilang. Schema 1.0 mode `text`
  boleh tanpa storyboard. Master dari prompt (1.0) hanya dicatat kalau ada scene tahap gambar.
- **Jeda aman**: dihitung saat Generate video diklik / gambar selesai dibuat (bukan saat klaim). `rest_until()`
  mengikuti Pengaturan saat itu (0 = langsung berhenti, menit diperkecil = ikut). `POST /api/worker/stop-rest` +
  tombol "Lanjut sekarang" di kartu Antrean.
- **Lanjut otomatis**: `image_tried` juga dibersihkan dari akun yang terputus. Chrome tertutup SETELAH klik Generate
  → gagal + "Unduh ulang" (tidak diulang dari awal = kredit dua kali).
- **Gabung**: `_normalize_args` memakai `apad=whole_dur=<durasi klip>` (audio lebih pendek tidak memotong video).
  `apad` tanpa batas + `-shortest` di filter_complex TIDAK berhenti (file membesar sampai disk penuh).
- **Akun**: `_reset_due` / reset harian juga untuk akun dengan sisa kredit sebagian (kredit → None = dicek ulang);
  reset-depleted mengosongkan `credits`/`reset_at`. `parse_reset` tidak pernah mengembalikan waktu lampau (+15 menit).
  Job schema 2.0 yang butuh gambar referensi saat semua akun habis jatah gambar: tetap antre dengan langkah
  "Menunggu jatah gambar harian". Klik "Login" pada akun yang sudah login tidak ditutup otomatis (bisa ganti akun).
- **Flow**: setelah ↻ berhasil, kartu gagal dihitung ulang (`before` / `fails_before`); ulang klik unggah setelah
  dialog persetujuan; `_picker_open()` = `_picker_upload_button() is not None`; aset diklik ulang kalau pemilih tetap
  terbuka 5 dtk.
- **Data**: `safejson.read_json` menulis balik hasil pemulihan dari `.bak`. `SAVE_NOW_FIELDS` (prompt, draf, gambar,
  project_url, flow_video_ready) disimpan langsung. Impor versi lama mempertahankan `device_id`/`license_key`
  (`migrate.KEEP_META`) dan `store.freeze()` mencegah memori lama menimpa data impor. Bersihkan: snapshot di dalam
  kunci, file uploads/screenshots < 10 menit & `.tmp` < 60 dtk tidak dihapus; `restore_profile` tidak membuat akun
  kedua untuk folder yang sama.
- **Editor**: klip unggahan lama (101, …) yang bentrok dengan scene Studio dipindah otomatis ke > 10.000 beserta
  rujukannya di draft (`_separate_uploads`). Geser/potong kanan musik yang lebih panjang dari video; teks & fade ikut
  dirapikan saat kecepatan diubah; volume draf dipasang sebelum Play pertama; mono = stream audio pertama saja.
- **Lain-lain**: setujui gambar memakai draf prompt + cek lisensi; hapus slot gambar scene mengosongkan `image_file`;
  akun tahap gambar "Sedang dipakai"; `worker.busy()` ikut tugas antre (cek kredit, unduh ulang, hapus project);
  POST /api/jobs: cek lisensi & laporan di thread; URL installer update wajib `https://<server lisensi>/download.php?`;
  installer menghentikan `ffmpeg*.exe` bawaan; uninstall memakai dialog Windows kalau Chrome gagal start; urutan kartu
  konsisten (waktu kelompok proyek); kolom pengaturan kosong tidak diubah jadi 1/10.
- **Server** (`server/kt`): `client_ip()` hanya memercayai `CF-Connecting-IP` dari IP Cloudflare (`CF_RANGES`);
  `login_fails` maks. 500 IP; `log`/`report` hanya untuk perangkat yang lolos `device_access`; `action` dibaca
  setelah isi JSON.
- **BUKAN bug (jangan dilaporkan lagi)**:
  - `start_export` menyimpan draf sebelum `_begin` → yang disimpan memang draf terbaru pengguna (sama dengan simpan
    otomatis).
  - `slideText` tepi kiri tidak bisa menghilangkan teks (dibatasi `end - 0,05`).
  - Pindah proyek / unggah saat ekspor berjalan → server menolak (409, `editor.busy()`), ekspor tetap jalan.
  - Musik yang dihapus tetap di folder proyek sampai diganti / proyek dihapus: sengaja (hapus saat simpan otomatis
    bisa membuang musik yang baru diunggah).
  - Menutup jendela "Login ulang" tanpa logout tetap menolkan hitungan "Ditolak Flow" (keputusan 1.18.3).
  - Video schema 1.0 mode ingredients tetap maks. 3 lampiran (format 1.0); schema 2.0 sampai 8.

## 38. Proyek besar 1.000+ scene (1.19.0)

Format `manifest.json` (schema 1.0 & 2.0) TIDAK berubah. Yang berubah hanya batas dan cara aplikasi memprosesnya.

- **Batas importir** (`import_zip.py`): `MAX_SCENES` 5.000 per ZIP (`store.MAX_PROJECT_SCENES` 10.000 per proyek),
  manifest 32 MB (tanpa cek rasio kompresi; batas keras tetap), ZIP 4 GB / isi 8 GB, file 60 MB, `references` 300,
  lampiran tetap maks. 8 per scene. Path traversal, file terenkripsi, dan rasio > 200 (file > 8 MB) tetap ditolak.
  ZIP dibaca dari file sementara (bukan ke RAM); gambar divalidasi dari 16 byte pertama lalu dibaca saat disimpan
  (`ZipEntry`). Panggil `close_zip(project)` setelah selesai. Scene diurutkan numerik berdasarkan `order`.
- **Impor per rentang**: `POST /api/imports?scene_from=&scene_to=` (UI: kolom "Scene dari–sampai" di kotak ZIP).
  Preview mengirim `scene_total`, `scene_orders`, `scene_costs`, `imported_orders`. Bentrok hanya dicek untuk scene
  yang tumpang tindih (409). Job menyimpan `project_scene_count` dan `zip_name`. Impor rentang berikutnya
  mempertahankan gambar referensi/master yang sudah dibuat (`_keep_previous`).
- **Kecepatan**: `add_job(save=False)` + satu `save()` per impor; `update_job` field ringan → `save_soon`.
  `/api/state` mengirim kartu ringkas (`_card_job`: prompt dipotong 400 karakter + `prompt_cut`/`prompt_len`, tanpa
  riwayat prompt); data lengkap lewat `GET /api/jobs/{id}` (dipakai Edit & Salin). Laporan impor ke server lisensi
  di thread latar, maks. 50 kartu terakhir. UI: 50 kartu per halaman (`JOBS_PER_PAGE`, pemilih halaman di
  `#jobPager`), gambar `loading="lazy"`. Uji 1.200 scene: parse 0,2 dtk, impor < 0,3 dtk, state 1,5 MB.
- **Lanjut otomatis setelah restart** (`Store.__init__`): job yang terputus SEBELUM klik Generate (atau masih tahap
  gambar) kembali antre ("Dilanjutkan otomatis…"), akun yang sedang dipakai dikeluarkan dari `tried_profiles`
  (kalau tidak, akun tunggal langsung "Tidak ada akun"). Yang sudah klik Generate tetap gagal + "Unduh ulang".
- **Jeda aman** (Pengaturan `batch_size` 0–1000, 0 = mati; `batch_rest_min` 1–240): setelah N generate dimulai,
  `_claim` berhenti mengambil job sampai `meta.batch.rest_until`; chip antrean menampilkan "jeda s/d HH:MM"
  (cara hitung diperbaiki di 1.19.1, lihat bagian 39).
- **Gabung panjang** (`merge.py`): klip seragam → concat copy (timeout 3 jam); tidak seragam → setiap klip
  dinormalisasi SENDIRI (`part_NNNNN.mp4`, 48 kHz stereo, timescale 90000) lalu concat copy. Tidak ada lagi satu
  filter_complex dengan ribuan input. Editor: render per scene (`scene-00001.nut`) lalu concat; timeout akhir
  `max(3600, durasi×3)`. Klip unggahan Editor maks. 8 GB (dulu 512 MB); ekspor tanpa batas ukuran.
- **Nomor klip unggahan Editor**: klip baru diberi nomor > `MAX_PROJECT_SCENES` (10001, …) supaya tidak bentrok
  dengan scene yang diimpor belakangan; klip lama (101, …) tetap dikenali dari `scene_assets` di draft.
- **Nama unduhan per scene**: `_scene_download_name` → `"<nama ZIP> - Scene 0012[ v2].mp4"` (lebar angka ikut
  jumlah scene, min. 3 digit; tanpa nama ZIP → judul proyek). Video teks biasa tetap memakai nama lama.

## 37. Perbaikan audit ketiga (1.18.3)

- **Login ulang akun yang ditolak Flow**: `worker.relogins[pid]` (diisi `login_profile` kalau `flow_rejects > 0`).
  Selama halaman login Google belum terlihat (= pengguna belum logout), deteksi login otomatis TIDAK menutup
  Chrome. `finish_relogin()` menolkan `flow_rejects/flow_ok/flow_reject_last` saat sesi selesai lewat jalur apa pun
  (Selesai login, terdeteksi otomatis, jendela ditutup).
- **Edit gambar kartu**: dialog mengirim `slot` (nomor slot asal; slot i = `images[i]` saat dialog dibuka) di setiap
  item `order`. `_edited_scene_image(..., slots)` memakai slot itu; tanpa slot (klien lama) jumlah sama = diganti di
  tempat, selain itu `kept_before`.
- **Akun dengan jatah gambar habis** dilewati `pick_profile` HANYA untuk job schema 2.0 yang masih harus membuat
  gambar referensi/master dari prompt (`_image_limited_for`).
- **Pemilih aset**: `_choose_asset` memakai selektor `button.asset-item, [role=option].asset-item` dan awalan nama
  terpotong >= 6 huruf (sama dengan `_ASSET_STATE_JS`).
- **Tombol unggah**: `_upload_media_rx()` dari `flow_ui.upload_media`, tanpa label "Upload" saja (bisa cocok dengan
  menu Upload di kiri). Bawaan `upload_media` = ["Upload media"]. Dulu kunci ini tidak dipakai sama sekali.
- **Pengujian Flow**: pemilik minta uji LANGSUNG di Chrome miliknya (Flow asli), bukan tiruan. Diuji Des 2026 di
  Flow asli: pembaca teks terlihat (442 vs 547 karakter salinan DOM; tanpa kata batas palsu), tombol "Upload media"
  hanya terdeteksi saat pemilih terbuka (1 tombol di dalam pemilih), selektor aset = 3 aset sama dengan selektor lama.

## 36. Perbaikan audit kedua (1.18.2)

Audit 1.18.1 (16 temuan) dicek ulang ke kode + diuji (uji gagal di 1.18.1, lulus di 1.18.2):

- **Regresi 1.18.1 yang diperbaiki**: "+ Proyek dari video" tidak membuka proyek (`setBusy(false)` harus SEBELUM
  `loadProjects`, karena `loadProject` menolak saat sibuk); `_PAGE_TEXT_NO_INPUT_JS` kini TreeWalker di DOM asli
  (teks terlihat saja; salinan DOM terlepas ikut membaca `display:none`/`[hidden]`); state ringkas Editor menyimpan
  `worker` (tombol Keluar); `_edited_scene_image` menghitung slot yang dihapus sebelum gambar scene
  (`kept_before`) dan menganggap gambar baru = gambar scene kalau kartu belum punya gambar scene.
- **Worker**: `_process` = `try: _process_loop … finally: _release_refs` (semua jalur keluar melepas kunci
  referensi/master); `ImageLimit` di tahap video menulis `error` ke job; `_claim_image` mengembalikan master
  "done" yang filenya hilang ke "pending" sebelum dikunci.
- **Backend**: `_drop_old_video()` dipakai retry, buat ulang gambar, pilih gambar riwayat (video lama dihapus +
  `video_file/flow_video_ready/project_url/profile_*` dikosongkan → "Unduh ulang" tidak mengambil video lama);
  `_license_brief(st)` memakai hasil `lic.check()` terbaru (tanda offline); mutasi `store.meta` di `license.py`
  di dalam `store.lock`.
- **Updater**: tunggu installer mulai 45 dtk; gagal sebelum serah-terima → `_kill_tree(monitor)` (taskkill /T /F);
  `clean_old_setups()` membuang folder `updates/setup-*` lama.
- **Uninstall OneDrive**: `os.fstat()` di Windows tidak mengisi `st_reparse_tag` → atribut + tag dibaca dari handle
  (`GetFileInformationByHandleEx`, FileAttributeTagInfo = 9). Belum diuji di Windows.
- **Flow frames**: pemilih dibuka ulang kalau tertutup sendiri setelah unggah 2 gambar (jalur cadangan).
- **Server `server/kt/api.php`** (unggah lewat cPanel): kiriman > 12 MB ditolak (413); `device_id` huruf kecil;
  `name` 120 / `version` 32 / `license` 64 / `ref` 64 / `mode`,`status` 32 / `account` 120 karakter; `license`
  menolak perangkat diputus; `report` hanya perangkat terdaftar & tidak diputus; `log` menolak perangkat diputus;
  URL unduhan memakai deteksi HTTPS yang sama dengan admin.php (X-Forwarded-Proto). `admin.php?log=` melepas kunci
  data sebelum mengirim file.
- **Catatan**: hosting sekarang tidak di balik reverse proxy TLS ("Unduh skill" berjalan); perbaikan HTTPS itu
  pengerasan. Di uji, skenario master dobel (#9) sudah dicegah 1.18.1 lewat `_refs_blocked`; penjagaan di
  `_claim_image` tetap ditambahkan.

## 35. Perbaikan hasil audit (1.18.1)

Audit menyeluruh (laporan Gemini, setiap temuan dicek ulang ke kode + diuji). Yang diperbaiki:

- **Schema 2.0 / worker**: kunci referensi & master diambil ULANG di setiap percobaan `_process` (dulu dilepas
  saat pindah akun → video dibuat tanpa referensi); `ImageLimit` di `_run_on_profile` = pindah akun;
  `Store.__init__` mengembalikan `image_refs`/`image_masters` "running" ke "pending" (dulu scene lain menunggu
  selamanya setelah aplikasi ditutup); `_image_failed(master_failed=)` hanya menggagalkan master kalau yang gagal
  memang pembuatan master; master `attach_master` untuk scene tanpa gambar scene dibuat di tahap video
  (`_v2_master`, kunci `owner` seperti referensi).
- **Edit gambar kartu**: batas `max_video_inputs` (dulu tertulis 3 → 8 slot 1.18.0 ditolak 422); gambar scene
  dicari dari posisinya (`_edited_scene_image`, bukan `names[-1]` yang bisa master/foto wajah); `custom_images`
  = susunan pengguna tidak disusun ulang worker saat Generate ulang (direset saat gambar scene baru / riwayat).
- **Tinjau gambar**: syarat `_reviewing()` = `image_status review` + `status queued` (API & UI); edit prompt saat
  tinjau boleh; "Simpan & setujui" = `retry` saat tinjau (simpan prompt + setujui). `_reset_failed_inputs` dipakai
  retry/buat ulang gambar; buat ulang gambar & pilih dari riwayat mengecek lisensi.
- **Flow**: `_image_limit_hit(prompt)` membaca halaman TANPA kotak isian & tanpa teks prompt (dulu prompt
  "try again tomorrow"/"kuota" = batas gambar palsu); project kosong dihapus sebelum `ImageLimit`.
- **Chrome**: port CDP sesi lewat `_free_port` + `_SESSION_PORTS` (dulu Chrome yang dibiarkan terbuka setelah
  error memegang port → sesi berikutnya tersambung ke akun lain); startup gagal → `close()`.
- **Keamanan lokal**: middleware `local_only` — semua `/api/*` wajib Host 127.0.0.1/localhost; POST/PUT/PATCH/DELETE
  menolak Origin asing atau `Sec-Fetch-Site` selain same-origin/none (dulu situs web mana pun bisa memanggil
  `/api/jobs/delete-all`, `/api/quit`, `/api/uninstall`). Python/PowerShell (tanpa header) tetap lolos.
- **Lisensi**: perangkat yang terakhir DITOLAK tetap ditolak saat server tak terjangkau > 1 hari; umur cache negatif
  (jam dimundurkan) → cek server. Fail-open untuk perangkat baru tetap (rancangan pemilik).
- **Satu instans**: mutex Windows `Local\KolakDurian_App` di `__main__` sebelum `app.main` diimpor (worker mulai
  saat impor); server gagal mulai → keluar dengan pesan.
- **Lainnya**: `safejson._drop` hanya menghapus `.tmp` > 60 dtk (dulu tulis paralel gagal FileNotFoundError);
  caption: token tanpa spasi disambung (jalan-jalan, Rp50.000, 10:30), waktu monoton lintas segmen, kata pembuka
  naskah tampil sebelum kata pertama; klip unggahan membawa `mono`; file `.trim/.small` merge dibersihkan;
  validasi Pengaturan (`SETTING_RANGES`); uninstall mengizinkan placeholder OneDrive; `PASANG` butuh Python 3.10.
- **Server `server/kt/`** (unggah manual lewat cPanel, protokol aplikasi tidak berubah): satu token CSRF per sesi
  untuk semua POST admin (disisipkan otomatis ke `<form method="post">` lewat output buffer), cookie sesi
  HttpOnly + SameSite=Lax (+Secure saat HTTPS), batas login 5x salah/IP → 10 menit, `session_regenerate_id`,
  OTP paling cepat 2 menit sekali & maks. 5/jam, validasi email, `gzdecode` dibatasi 32 MB (gzip bomb).
- **Tidak diubah (perlu uji Windows / keputusan pemilik)**: installer `.iss` (DataParam, CloseOldApp), validasi URL
  & SHA-256 updater (butuh server mengirim sha256), urutan `migrate.import_old`, fallback `uninstall_ui`,
  `taskkill /T` di `ChromeSession.close`, batas path `kill_profile_chromes` (nama profil panjang tetap).

## 34. Schema 2.0: referensi per scene sampai 8 gambar (1.18.0)

- `manifest.schema_version` "1.0" (tetap diterima, tidak berubah) atau "2.0" (`import_zip.SCHEMAS`).
- `references`: daftar `{id, kind, image | prompt}` (maks. 60; `kind` character/location/property/product/style/other;
  id `[A-Za-z0-9_-]`, tidak boleh dobel). `image` = file di ZIP; `prompt` = .txt → gambar dibuat di Flow SEKALI per
  proyek lalu langsung dipakai semua scene yang merujuknya (tanpa tahap persetujuan).
- Per scene: `references` (id), `scene_image` storyboard/keyframe/none (bawaan none untuk text, selain itu storyboard),
  `attach_master` (bawaan false), `input_mode` per scene (bawaan `generation.input_mode`). Aturan: text = tanpa gambar;
  frames = wajib gambar scene, referensi hanya dipakai membuat gambar scene; ingredients = referensi + gambar scene +
  master. Total lampiran per video/gambar ≤ `max_video_inputs` (bawaan 8, rentang 1–14; diuji di Flow: kotak prompt
  Omni 1.2 Flash menerima 8 bahan). Pemeriksaan "ingredients wajib master" proyek hanya untuk 1.0.
- Data: `meta.image_refs[project_id][ref_id] = {kind,prompt,file,status,error,orientation,source,library}`;
  `meta.ref_library[kind|id|orientation|sha(prompt)] = file` → ZIP bagian berikutnya dengan id + prompt PERSIS sama
  memakai ulang gambar (source "library"). Job 2.0: `schema`, `ref_ids`, `scene_image`, `attach_master`, `mode`.
- 2.0 menolak `reference_photos` (pesan: pakai `references` kind character/product). Gambar referensi dari prompt
  dibuat tanpa lampiran, rasio = aspect_ratio proyek; master hanya dibuat kalau ada scene dengan attach_master.
- Worker: `_refs_blocked` (tunggu referensi / gagalkan job kalau referensinya gagal), `_claim_refs`/`_release_refs`
  (satu referensi hanya dibuat satu slot), `_ensure_refs` (nama file `zr<acak10>_<id>.png`: bagian unik DI DEPAN
  supaya nama terpotong tetap unik), `_v2_video_images` (urutan: referensi sesuai urutan scene → gambar scene → master).
  "Ulangi" mengembalikan referensi yang gagal ke pending.
- Flow: `add_ingredients()` unggah semua sekaligus (1 dialog file) lalu `_choose_asset` per nama sesuai urutan.
  Cocokan awalan untuk nama terpotong "…" hanya dipakai kalau cocok TEPAT 1 aset (lebih baik gagal daripada salah gambar).
- Bersihkan/edit kartu: `protected_uploads()` menjaga master + referensi + pustaka milik proyek yang masih ada;
  Bersihkan membuang data referensi & pustaka milik proyek yang sudah dihapus.
- Dialog "Edit prompt" kartu ingredients 2.0: 8 slot (4 per baris, ubin ringkas); server menerima sampai
  `max_video_inputs`. Kartu manual (bukan ZIP) tetap 3 bahan di form Buat video.
- Uji: `/tmp/v2test` (parse 20 kasus, alur demo + pustaka antar-ZIP, Bersihkan, UI 8 slot, 8 gambar di tiruan Flow
  = 1x unggah ±10 dtk urutan benar). Di Flow asli: nama aset di DOM utuh (tanpa "…"); unggah dari sesi AI diblokir
  kecuali chat dalam mode persetujuan otomatis.

## 33. Jendela aplikasi tanpa pop-up Google Translate (1.17.15)

- Laporan pemilik: pop-up "Google Translate (Inggris | Indonesia)" muncul di jendela Kolak Durian walau `index.html`
  sudah `lang="id" translate="no"` + `<meta name="google" content="notranslate">` (Chrome baru tetap menawarkannya).
- `open_window()` di `app/__main__.py` kini menambah `--disable-features=Translate --lang=id`. Bukan akibat 1.17.14
  (perubahan itu hanya untuk sesi generate, bukan jendela aplikasi).

## 32. Chrome tersembunyi: jendela biasa di luar layar (bawaan) atau headless + argumen ringan (1.17.14)

- `headless` (sakelar "Chrome tersembunyi") + `hide_window` (bawaan true, "Sembunyikan dengan jendela Chrome biasa"):
  tersembunyi & hide_window → Chrome BIASA (bukan headless) di `--window-position=-32000,-32000`, 1280×900, tanpa
  `--start-maximized`, + `--disable-backgrounding-occluded-windows --disable-renderer-backgrounding
  --disable-background-timer-throttling` (jendela di luar layar dianggap tertutup → tanpa ini halaman diperlambat
  dan rAF berhenti, padahal klik Playwright butuh rAF). Setelah tersambung, `_move_offscreen()` memastikan posisi
  lewat CDP `Browser.setWindowBounds`; tidak `bring_to_front` (tidak merebut fokus). Windows: `STARTUPINFO`
  `SW_SHOWNOACTIVATE`. Tidak ada pemalsuan apa pun (user-agent asli). hide_window=false → headless seperti dulu.
- `LIGHT_ARGS` untuk semua sesi generate: `--mute-audio --autoplay-policy=user-gesture-required
  --disable-features=Translate,MediaRouter,OptimizationHints --disable-component-update`. Dicek di Flow asli: kartu
  video jadi = `<img>` thumbnail (tanpa `<video>` sampai di-hover) → deteksi & unduh tidak terpengaruh autoplay.
- Uji (Linux + Xvfb, Chromium dibungkus `--no-sandbox` khusus uji): luar layar → posisi (-32000,-32000),
  `visibilityState` visible, 61 rAF/dtk, klik jalan, autoplay mati; headless & terlihat tetap normal.

## 31. Setelan tidak diatur ulang kalau sudah sesuai + unggah gambar sekaligus (1.17.13)

- Diperiksa di Flow asli: chip setelan = "Video · 720p · 10 dtk crop_9_16 x1" (tanpa model & mode Bahan/Frame);
  di panel setiap pilihan punya `aria-checked`, slider durasi `input[type=range]` nilai = dtk − 3.
- `toggle()` dan `_set_model()` memang sudah melewati pilihan yang sudah benar; yang selalu diatur ulang adalah
  slider durasi (Home + panah kanan). Sekarang `_set_duration` keluar kalau durasi di chip sudah sama.
- Input file Flow `multiple: true`, tetapi pemilih aset hanya memilih 1 aset per klik (klik/Ctrl/Shift semua tunggal;
  aset aktif = `button.asset-item.asset-item-active`, nama aset = nama file). `upload_together` (bawaan true):
  `_upload_many_via_picker` unggah semua sekaligus, tunggu nama file muncul & tak ada spinner, lalu `_choose_asset(nama)`
  per gambar sesuai urutan (Bahan: buka ulang 'Tambahkan bahan'; Frame: slot Awal lalu Akhir).
- Diuji di Flow asli dengan 2 file dipilih sekaligus: nama file muncul 0,14 dtk (spinner 3), selesai bersamaan 11,75 dtk.
  **Mode Bahan: klik aset LANGSUNG masuk prompt & pemilih tertutup** (tanpa tombol konfirmasi; aset yang sudah masuk
  tidak tampil lagi saat dibuka ulang). **Mode Frame**: dialog "Pilih gambar bingkai", klik aset hanya menandai,
  tombol "Tambahkan ke perintah" muncul ±0,1 dtk → `_choose_asset` menangani keduanya.
- **Bug lama mode Frame**: slot Awal/Akhir di Flow asli = `div.frame-trigger > button.empty-chip` (teks, tanpa
  aria-label) → selektor lama `button[aria-label='Awal']` tidak pernah cocok. Selektor `frame_start/frame_end` diperbaiki.

## 30. Screenshot penolakan cocok dengan pesannya + teks asli Flow di log (1.17.12)

- Bug: penolakan video (`FlowRejected`, terutama 'policy') tidak mengambil screenshot dan project langsung dihapus,
  jadi kartu job menampilkan screenshot LAMA dari kegagalan lain (contoh nyata: pesan "melanggar kebijakan" dari Akun 8,
  screenshot "aktivitas tidak biasa" + "kredit habis" dari tahap gambar di Akun 2).
- `FlowRunner.snap()` menyimpan PNG di `last_shot` tepat sebelum `FlowRejected` (video & gambar, sebelum
  `cleanup_project`). `worker._save_shot(jid, runner, sess)` selalu menimpa `error_<jid>.png`.
- `FlowRejected.text` = teks kartu asli dari Flow; `worker._log_flow_text` mencatatnya ("Pesan asli dari Flow: …").
- **Bug besar `new_project`**: Flow membuka project lewat pushState (tanpa muat ulang), dan `page.url` Playwright (sync)
  hanya diperbarui saat ada panggilan ke browser. Loop tunggu `/project/` memakai `time.sleep`, jadi URL tidak pernah
  berubah → langkah "Membuat project baru" selalu menunggu batas 30 dtk, dan `project_url` = None sehingga
  **hapus project otomatis tidak pernah jalan** (log pemilik: 0 kali dari ±500 video/gambar). Sekarang
  `page.wait_for_timeout(200)`. Pelajaran: loop yang hanya membaca `page.url` WAJIB memakai `wait_for_timeout`.
- Pemeriksaan menyeluruh (log asli pemilik + kode + UI demo), diperbaiki sekalian:
  - Unduh video memilih kartu video yang SUDAH JADI (punya img/video); dulu kartu pertama, yang setelah ↻ bisa
    kartu gagal tanpa menu Download (log: "Timeout 20000ms … Opsi lainnya").
  - Unduh gambar memilih kartu yang gambarnya baru muncul setelah generate (`_image_srcs` / `_new_image_tile`);
    dulu kartu pertama, bisa kartu gagal atau gambar referensi yang diunggah.
  - Chrome tertutup saat bekerja ("Target page, context or browser has been closed", log pemilik) → job diulang
    otomatis maks. `MAX_CLOSED_RETRIES`=2 (`closed_tries`), lalu gagal dengan pesan yang jelas (video & gambar).
  - Video ditandai Selesai dulu, baru project Flow-nya dihapus (hapus + cek ulang ±5–10 dtk tidak menahan kartu).
  - Unduh ulang yang berhasil ikut menghapus project-nya.

## 29. Unggah gambar lebih cepat + tidak salah pilih gambar lama (1.17.11)

- Diukur di Flow asli (Chrome pemilik, Nov 2026): kolom prompt project baru siap ±0,8 dtk; pemilih aset muncul ±0,3 dtk
  setelah tombol bahan; unggahan diproses Flow **±10 dtk** (spinner), aset baru otomatis `button.asset-item.asset-item-active`,
  pemilih **tidak menutup sendiri** (tetap perlu klik "Tambahkan ke perintah").
- `_upload_via_picker`: cek status tiap 0,4 dtk (dulu 1,5 dtk + jeda tetap); `click_text(timeout=0)` = cek sekali.
- Bug lama: gambar pertama di pemilih langsung diklik (±1,5 dtk) walau unggahan belum selesai → pada unggahan ke-2/3 di
  project yang sama bisa terlampir **aset lama**. Sekarang src gambar sebelum unggah disimpan (`_PICKER_IMGS_JS`) dan hanya
  aset baru yang dipilih; cadangan "gambar pertama setelah 6 dtk" hanya kalau daftar sebelumnya kosong.
- `new_project`: jeda tetap 1,5 → 0,5 dtk.

## 28. Jeda setelah unggah & sebelum generate (1.17.10)

- Permintaan pemilik: jeda 10 dtk setelah unggah gambar selesai (sebelum isi prompt) dan 5 dtk sebelum klik generate.
- `FlowRunner._pause(key, default, why)` (bisa dibatalkan). `attach_images` (video) dan unggah referensi di
  `generate_image` memanggil `pause_after_upload()` (`delay_after_upload_sec`, bawaan 10) hanya kalau ada gambar;
  `submit()` dan `generate_image` memanggil `pause_before_generate()` (`delay_before_generate_sec`, bawaan 5).
- Bisa diubah di Pengaturan (0 = tanpa jeda).

## 27. Akun yang ditolak Flow tidak dipakai lagi sampai dinolkan (1.17.10)

- Permintaan pemilik: akun yang sudah 1x ditolak Flow (hitungan `flow_rejects` dari `_note_flow`, yaitu setelah
  2x percobaan di akun itu) tidak dipakai generate lagi sampai hitungannya dinolkan (↻ / Nolkan semua / Login ulang).
- `store.pick_profile(..., skip_rejected=True)` dan `worker._pick_image_profile(..., skip_rejected=None→cfg)`
  melewati akun `flow_rejects > 0`. Sakelar: Pengaturan → "Jangan pakai akun yang ditolak Flow"
  (`skip_rejected_accounts`, bawaan true).
- Kalau akun yang tersisa hanya akun yang ditolak (`_only_rejected_left`), job **tidak digagalkan**: tetap `queued`
  dengan step `WAIT_REJECTED`. Begitu ada akun yang dinolkan, `_claim` otomatis memakainya.
- Akun yang ditolak tetap bisa dipakai untuk cek kredit dan hapus project.

## 26. Hapus project: tunggu jawaban server Flow (1.17.9)

- Masalah di 1.17.8: kartu project langsung hilang dari layar (optimistis), tapi server Flow baru menjawab
  **1,2–2,8 detik** kemudian (diukur langsung di Flow pemilik). Aplikasi menganggap "kartu hilang = terhapus" lalu
  lanjut / menutup Chrome, jadi di akun pemilik 37 project "terhapus" ternyata masih ada semua.
- Sekarang `_confirm_delete` menunggu respons `batchexecute?rpcids=QI2zvc` (`FlowRunner.DELETE_RPC`, bisa diganti
  lewat `flow_ui.delete_rpc`). Respons `"wrb.fr","…",null,null,null,[kode]` = ditolak → `FlowError` dengan kodenya.
  Tidak ada permintaan sama sekali → `FlowError`.
- Lalu dicek ulang dengan muat ulang beranda (`_still_listed`): `delete_project` setiap kali, `delete_all_projects`
  setelah project pertama dan setiap 10 project. Kalau project pertama masih ada → berhenti dengan pesan jelas.
- Uji nyata: 5 project di akun pemilik dihapus dengan langkah yang sama, semuanya hilang setelah dimuat ulang (39 → 34).

## 25. Hapus SEMUA project Flow per akun / semua akun (1.17.8)

- Halaman Akun: tombol **Hapus project Flow** (semua akun aktif yang sudah login) dan ikon folder-× per kartu akun.
  Konfirmasi wajib centang "Saya paham…" (permanen, termasuk project di luar Kolak Durian).
- `worker.queue_delete_projects(pid)` → tugas `("delete_projects", pid)` lewat antrean `tasks` (sama seperti cek
  kredit: menunggu akunnya bebas, akun terkunci selama proses). `worker.cleaning[pid]` = jumlah terhapus (-1 antre),
  dikirim ke UI sebagai `profile.cleaning`. Hentikan: `POST /api/profiles/delete-projects-stop` (`{id}` opsional) →
  `cleaning_stop` → `Cancelled` di runner.
- `FlowRunner.delete_all_projects()`: ambil daftar kartu (`_LIST_JS`), hapus satu per satu (`_DELETE_JS` +
  `_confirm_delete`). Beranda Flow memuat kartu **bertahap saat digulir** (21 → 39 di akun pemilik), jadi saat kartu
  habis: gulir 2x (`_SCROLL_JS`, window + kontainer scroll) → muat ulang beranda → baru dianggap selesai. Kartu yang
  gagal 2x dilewati. 0 kartu tersisa (`belum-muat`) juga dihitung terhapus.
- Setelah selesai, job akun itu `project_url=None, flow_video_ready=False` (Unduh ulang dari Flow tidak mungkin lagi).

## 24. Project Flow otomatis dihapus (1.17.8)

- `FlowRunner.new_project()` mencatat `project_url`; `cleanup_project()` → `delete_project()`: buka beranda Flow
  (`flow_url`), cari `flow-project-card` yang punya link `/project/<id>`, klik `button[aria-label="Hapus project"]`
  (EN: "Delete project"), lalu di `flow-confirmation-dialog` ("Yakin ingin menghapus project ini?…") klik tombol
  "Hapus project". Struktur ini dicek langsung di Flow asli (Nov 2026) tanpa menghapus apa pun.
- Dipanggil: gambar selesai diunduh / ditolak (di `generate_image`), video selesai diunduh (worker, lalu job
  `project_url=None`), video ditolak sebelum siap (`flow_video_ready` false). Project yang videonya sudah jadi tapi
  gagal diunduh **tidak** dihapus (dipakai "Unduh ulang"). Gagal hapus hanya dicatat warn, tidak menggagalkan job.
  Bisa dimatikan: sakelar **Pengaturan → Hapus project Flow setelah selesai** (`delete_flow_project`, bawaan true).
  Uji nyata di Flow pemilik (Nov 2026): project uji dibuat lalu terhapus dengan JS yang sama, project lama utuh.

## 23. Maks. 2 percobaan per akun (1.17.8)

- Permintaan pemilik: setiap akun dicoba **maks. 2x** lalu lanjut ke akun berikutnya. Percobaan 1 = generate,
  percobaan 2 = 1x klik ↻ di kartu gagal (`flow_retry_clicks` = 1). `MAX_REJECTS` = 0, jadi video tidak lagi
  diulang dengan project baru di akun yang sama; gambar memang sudah langsung pindah akun (bagian 19).

## 22. Rangkuman akun yang ditolak Flow (1.17.7)

- Per akun di `profiles.json`: `flow_rejects` (+1 tiap `FlowRejected` unusual/busy di gambar maupun video),
  `flow_reject_last`, `flow_ok` (+1 tiap gambar scene/video berhasil). Lewat `Worker._note_flow(pid, ok)`.
- Halaman Akun: kotak `#accRejects` (urut paling sering ditolak) dengan tombol Login ulang/Selesai login dan
  nolkan per akun (`POST /api/profiles/{pid}/reset-rejects`) atau semua (`/api/profiles/reset-rejects-all`);
  kartu akun memberi label "Ditolak Flow Nx". **Selesai login** otomatis menolkan hitungan akun itu, karena
  logout lalu login lagi adalah cara pemilik memulihkan akun yang ditolak.

## 21. Cache Chrome dibersihkan setiap selesai (1.17.6)

- `ChromeSession.close()` → `chrome.clear_profile_cache()` setelah proses Chrome benar-benar berhenti: menghapus
  semua folder di `chrome.PROFILE_CACHE_DIRS` (Cache, Code Cache, GPU/Shader cache, Service Worker cache).
  Cookies, Login Data, Local Storage, IndexedDB, Preferences **tidak** disentuh → akun tetap login.
- Berlaku setiap kali Chrome akun ditutup (gambar, video, cek kredit). Chrome yang dibiarkan terbuka (`detach`,
  mis. "Tutup Chrome setelah selesai" mati) dilewati. Bisa dimatikan lewat config `clear_cache_after: false`.
  Daftar yang sama dipakai tombol Bersihkan (`main.PROFILE_CACHE_DIRS = chrome.PROFILE_CACHE_DIRS`).

## 20. Kartu "Gagal" di Flow → klik ↻ coba lagi dulu (1.17.5)

- Saat kartu hasil di Flow berisi pesan gagal jenis `unusual`/`busy` ("Kami mendapati aktivitas yang tidak biasa…"),
  `FlowRunner._click_tile_retry()` mengklik tombol ↻ di kartu itu (project yang sama) sampai `flow_retry_clicks`
  kali (bawaan 1 sejak 1.17.8), untuk gambar (`generate_image`) dan video (`wait_for_video`). Baru setelah itu `FlowRejected`
  dilempar dan worker menanganinya seperti biasa (gambar → akun berikutnya, video → ulang/pindah akun).
- Tombol dikenali dari aria-label/tooltip (coba lagi/retry/…) atau ikon (refresh/replay/…). Cadangan: tombol
  pertama, hanya kalau tombol terakhir di kartu itu tombol hapus (urutan Flow: ↻, ↶ pakai lagi prompt, 🗑).

## 19. Flow menolak gambar: langsung pindah akun (1.17.4)

- Dulu `FlowRejected` ("unusual"/"busy") di tahap gambar mengantrekan ulang job di akun yang sama **tanpa batas
  dan tanpa log**, sehingga scene yang sama berputar puluhan menit. Sekarang `Worker._image_rejected()` mencatatnya
  di log dan **langsung pindah ke akun berikutnya** (permintaan pemilik). Kalau semua akun sudah menolak → gagal
  "Gambar ditolak Flow" dengan saran mengurangi 'Generate bersamaan'. Hitungan per akun ada di job `image_rejects`
  (direset saat sukses, Buat ulang gambar, dan Generate ulang). Tahap video tidak diubah (ulang 4x di akun sama).

## 16. Video tutorial animasi di tab Tutorial (dibuat di 1.17.1, dirapikan di 1.17.2)

- 10 video tanpa suara di `static/tutorial/NN-nama.mp4` (+ sampul `.jpg`), total sekitar 37 MB, ikut di installer. Video 10
  menjelaskan semua baris Pengaturan (Umum, Flow, Data); kalau ada pengaturan baru, tambahkan juga di video & teks langkah 10.
  Setiap video ada di langkahnya sendiri di halaman Tutorial (`section.tut-step#tut-N` → `video.tut-video`,
  `preload="none"` + sampul). Tombol "lompat ke langkah" (`.tut-jump`), hanya satu video yang diputar, dan
  semua berhenti saat pindah halaman (`app.js`, bagian video tutorial). Teks tutorial ditulis sederhana untuk pengguna awam.
- Cara membuat ulang (kalau tampilan berubah): `tools/tutorial-video/README.md`. Gambar layar diambil dari mode
  demo dengan data contoh, jadi tidak ada data pribadi.
- `tools/check_fresh.py` menolak `.mp4` di paket kecuali `static/tutorial/NN-nama.mp4`.

## 15. Dua skill unduhan + foto referensi dari ZIP (dibuat di 1.17.0)

- **Server:** `SKILLS` di `server/kt/lib.php` (`story` → `dl/<token>/skill/`, `affiliate` →
  `dl/<token>/skill-affiliate/`). Dashboard punya satu form unggah per skill (`do=upload_skill&kind=…`).
  `api.php` mengirim `skills: {story, affiliate}` dan tetap mengirim `skill` (= story) untuk aplikasi lama.
  `download.php?f=skill&k=<jenis>`; tanpa `k` = story.
- **Aplikasi:** kartu Skill Story Creator dan Skill Affiliator TikTok di Studio (masing-masing dengan Cara pakai).
  `POST /api/skill/download?kind=story|affiliate`.
- **Foto referensi** (`manifest.reference_photos: {model: [...], product: [...]}`, maks. 8, dari skill
  Affiliator TikTok): disimpan sebagai `uploads/zipref_*`, foto wajah duluan. Dilampirkan di Flow untuk gambar
  master (foto saja), gambar scene (master + foto) dan video mode ingredients (master + gambar scene + foto
  wajah), selalu maks. 3 gambar. Disimpan di job `ref_photos` dan `image_masters[...].refs`, ikut dibersihkan.
- **Master selalu terlampir** (1.17.1): gambar scene dari `image_prompt` melampirkan master, baik master dari
  `master_prompt` maupun dari file `master_reference` di ZIP (yang terakhir dulu tidak terlampir, video juga
  tanpa master). Master dari file ZIP dicatat di `image_masters[...]` dengan `status: done`, `prompt: None`,
  `source: zip` dan tidak pernah dibuat ulang; kalau filenya hilang, scene gagal dengan pesan "Impor ulang ZIP".
  Aktivitas mencatat lampiran tiap langkah (`... gambar dilampirkan (master, storyboard, foto referensi)`).

## 14. Editor Video: caption presisi, volume dB, font, layar penuh (dibuat di 1.16.0)

- **Auto Caption** (`app/editor_captions.py`): whisper-cli dijalankan dengan `--output-json-full --dtw small
  --no-flash-attn --threads N` (dulu hanya 2 inti CPU). Waktu token di JSON masih memakai linimasa audio yang
  heningnya dipotong VAD, jadi dipetakan balik dengan baris `vad_segment_info` dari log (`_map_time`, rumus sama
  dengan whisper.cpp; waktu SELESAI di jeda VAD → akhir suara sebelumnya, bukan awal suara berikutnya, dan
  akhir kata dibatasi akhir potongan suara VAD supaya caption hilang saat orang diam). Kata dikelompokkan seperti CapCut (`_group_words`: maks. 24 huruf untuk 9:16, 38 untuk
  16:9, pindah di akhir kalimat/jeda/koma, tanpa kata yatim). Kalau scene punya naskah (`expected_dialogue` dari
  ZIP), teks disamakan dengan naskah (`_apply_script`), waktunya tetap dari suara. Kalau mesin menolak argumen
  baru, otomatis diulang dengan mode lama (`legacy=True`). Model tetap `ggml-small-q5_1` (preset DTW `small`
  harus cocok dengan model).
- **Volume** musik dan suara video dalam dB: 0 dB = suara asli, −60…+20 dB (gain 0–10, `MAX_GAIN`), tombol
  "0 dB". Musik baru mulai di 0 dB. Video mono disalin penuh ke stereo (`pan`), dulu hasil ekspor 3 dB lebih pelan.
- **Font**: 15 keluarga baru gaya CapCut di `static/editor-fonts` (OFL/Apache, lisensi di folder itu),
  penggeser ukuran 12–150, preset baru. Montserrat dibuat statis dengan fontTools (lihat README font).
- **Layar penuh** pratinjau: tombol di samping waktu, klik dua kali pada video, atau tombol F.

## 13. Uninstall dengan tampilan aplikasi (dibuat di 1.15.0)

- **Dari aplikasi:** Pengaturan → Data → *Uninstall…* membuka jendela pilihan (simpan data / hapus semua
  data, + hapus salinan video). `POST /api/uninstall` menjalankan `unins000.exe /SILENT /KDDATA=keep|remove|remove_videos`.
- **Dari Windows (Aplikasi & fitur):** uninstaller menjalankan `KolakDurian.exe --uninstall-dialog`
  (`app/uninstall_ui.py`): jendela Chrome mode aplikasi dengan pilihan yang sama. Kode keluar 10 simpan,
  11 hapus data, 12 hapus data + video, 2 batal. Kode lain (mis. Chrome tidak ada) → dialog Windows lama
  di `InitializeUninstall` tetap dipakai sebagai cadangan. Jangan hapus cadangan itu.
- `/SILENT` tanpa `/KDDATA` tetap berarti **simpan data** (dipakai update otomatis dan uji GitHub).

## 12. Gambar → video dan input video di Editor (dibuat di 1.14.0)

### Generate gambar di Flow lalu langsung jadi video
- **ZIP**: scene dengan `storyboard` memakai file itu; scene dengan `image_prompt` (file .txt) saja → gambar dibuat
  dulu di Flow. Boleh dicampur. `master_prompt` (.txt) dipakai kalau tidak ada `master_reference`: gambar master dibuat
  **sekali** di awal (status di `meta.json → image_masters[project_id]`, bukan kartu) lalu jadi referensi semua scene.
- **Setelan Flow** (`FlowRunner.apply_image_settings` / `generate_image`, dicek di Flow asli 24 Nov 2026): radio
  Gambar/Image, rasio dari ZIP (9:16/16:9), x1, model "Nano Banana 2.1" (tanpa cadangan model video), 0 kredit.
  Hasil `flow-image-tile` (proses: `flow-pending-tile`), unduh "Download → 1K Ukuran asli".
- **Kolom job**: `image_prompt`, `image_status` (`pending` → `review`/`done`), `image_file`, `image_history` (maks. 5),
  `image_profile_id`, `image_master`, `image_tried`. `images` diisi worker setelah gambar jadi
  (frames: `[gambar]`, ingredients: `[master, gambar]`). Satu kartu per scene; chip tahap Gambar/Video.
- **Akun**: `Worker._pick_image_profile` — akun yang sudah mengerjakan scene proyek ini diisi sampai
  `images_per_account` (bawaan 4) baru pindah akun; jatah `image_daily_limit` (bawaan 40) per akun per hari dihitung di
  profil (`images_used`, `images_day`, `image_limited`) dan reset di jam reset harian. `ImageLimit` → tandai akun, pindah.
- **Revisi**: `POST /api/jobs/{id}/image/regenerate` (prompt sama/baru), `/image/approve`, `/image/use` (riwayat),
  `/api/images/approve-all`. Pengaturan `review_images` (bawaan mati) = berhenti di "Tinjau gambar".
- **Bersihkan**: gambar scene, riwayat, dan master proyek yang sudah dihapus ikut dibuang.
- **Belum dilihat langsung**: teks pesan batas 40 gambar (dicocokkan longgar lewat `image_limit_texts`, ID + EN).
- **Skill Story Creator v3.6**: pilihan "Gambar dibuat di Kolak Durian" → `image_prompts/master.txt` +
  `image_prompts/scene_XX.txt`, validator menerima mode ini.

### Editor Video: video sendiri dari PC
- "+ Proyek dari video": proyek editor tanpa kartu Studio, disimpan di `video_editor/local_projects.json`
  (`POST /api/video-editor/projects/new`). "Hapus dari Editor" menghapus semuanya; "Mulai dari awal" disembunyikan.
- "+ Tambah scene" menerima banyak video sekaligus (urut nama file, semua atau tidak sama sekali); seret & lepas ke
  halaman editor.
- **Bersihkan** (`VideoEditor.cleanup_orphans`) menghapus folder/status editor milik proyek yang kartunya sudah dihapus,
  folder generasi lama, dan file sementara; cache model caption (`speech/`) dibiarkan.
