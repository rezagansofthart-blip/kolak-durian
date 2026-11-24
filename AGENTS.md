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
- Perubahan yang **hanya** menyentuh `server/**` atau file `*.md` **tidak** memicu build installer.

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
  import_zip.py   impor project ZIP Story Creator (manifest.json, schema_version "1.0")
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
  tanpa `store.lock`. Setiap `update_job` menulis ulang `jobs.json`, jadi untuk perubahan massal pakai
  satu kunci + satu `store.save()` (contoh: `Store.cancel_jobs`).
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
- **ZIP Story Creator**: jumlah scene bebas 1–100 (order harus urut mulai 1). Durasi bawaan di `generation.duration_seconds`; sejak 1.12.0 tiap scene boleh punya `duration_seconds` sendiri (minimal 3 detik, maks. `max_duration_sec`). Kalau semua scene punya durasi sendiri, durasi bawaan boleh dikosongkan.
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

## 12. Rencana fitur (BELUM DIKERJAKAN — tunggu perintah pemilik)

### Generate gambar di Flow lalu langsung jadi video (dicatat 24 Nov 2026)
Pemilik meminta ini **dicatat dulu, jangan dikerjakan**. Tanpa PRD; keputusan di bawah sudah disepakati.

- **ZIP**: per scene berisi prompt gambar + prompt video. Satu pengimpor menerima dua jenis isi dan boleh dicampur:
  scene dengan file gambar → langsung dipakai; scene dengan prompt gambar saja → gambar dibuat dulu di Flow.
- **Gambar master** (konsistensi karakter): satu per proyek, **mengikuti isi ZIP** tanpa pengaturan tambahan —
  ada file master → dipakai; hanya prompt master → dibuat sekali di Flow di awal lalu jadi referensi semua scene;
  tidak ada keduanya → tanpa master. Master yang sudah dibuat disimpan supaya tidak dibuat ulang saat pindah akun/ulang.
- **Setelan gambar di Flow**: model **Nano Banana 2.1**; rasio gambar **mengikuti `aspect_ratio` ZIP** (9:16 atau 16:9),
  sama dengan rasio videonya.
- **Pembagian akun**: satu akun mengerjakan **4 scene berbeda, masing-masing 1 gambar** (jatah terpakai 4 gambar per
  akun), lalu scene berikutnya pindah ke akun lain. Contoh 18 scene → 5 akun (4+4+4+4+2). Angka 4 dijadikan pengaturan
  "Gambar per akun" (bawaan 4). Akun berjalan paralel sesuai `max_parallel`.
- **Batas Flow**: gambar tidak memakai kredit, tapi maksimal **40 gambar per akun per hari**. Hitung per akun per hari
  (terpisah dari kredit video); kalau Flow menampilkan pesan batas atau hitungan sudah 40 → tandai "Batas gambar habis",
  pindah akun, ulangi gambar yang gagal; tanda hilang saat batas harian direset.
- **Revisi gambar cacat**: bawaan **otomatis penuh** (gambar → video tanpa berhenti). Sakelar Pengaturan
  "Tinjau gambar sebelum video" (bawaan mati): berhenti di status "Menunggu persetujuan gambar" dengan pilihan Setujui /
  Buat ulang gambar / Edit prompt gambar / Ganti gambar sendiri, plus "Setujui semua". Riwayat gambar disimpan.
  Setelah video jadi tetap bisa revisi lewat Edit prompt & gambar.
- **Tampilan**: tidak ada tab baru. **Satu kartu per scene** di antrean yang sama: tahap "Gambar" (membuat → gambar jadi,
  thumbnail = gambar) lalu tahap "Video" (thumbnail berganti video). Chip tahap Gambar/Video; filter "Menunggu gambar" dan
  tombol "Setujui semua" hanya muncul saat mode tinjau menyala.
- **Gambar jelek → selalu bisa diperbaiki** (mode otomatis maupun tinjau, sebelum atau sesudah video jadi), langsung dari
  kartu: **Buat ulang gambar** (prompt sama, hanya memakai jatah gambar) dan **Edit prompt gambar** (ubah lalu generate
  ulang). Kalau videonya sudah jadi, setelah gambar baru disetujui/jadi → video scene itu dibuat ulang. Gambar lama masuk
  riwayat dan bisa dipilih kembali.
- **Belum dicek di Flow asli** (lakukan pertama kali, lewat Chrome pemilik): tombol/alur pembuatan gambar, apakah gambar
  referensi bisa dipakai saat membuat gambar, apakah generate x4 dihitung 1 atau 4 gambar, teks pesan batas 40 gambar
  (Indonesia + Inggris).
- **Skill Story Creator** perlu diperbarui supaya menulis format ZIP baru (prompt gambar + prompt video per scene).
- Urutan kerja: cek Flow → format ZIP & pembagian akun → otomasi gambar di Flow → sambung ke video → uji & rilis.

### Editor Video: masukkan video sendiri dari PC (dicatat 24 Nov 2026)
Pemilik meminta ini **dicatat dulu, jangan dikerjakan**. Kondisi sekarang: tombol "+ Tambah scene" di Linimasa sudah bisa
menambah 1 video (MP4/MOV/WEBM) dari PC (`POST /api/video-editor/{project}/scenes`), tapi hanya di proyek yang videonya
dibuat di aplikasi, dan satu per satu.

- **Proyek baru dari video PC**: tombol "Proyek baru dari video" di Editor Video → pilih beberapa video sekaligus →
  proyek editor langsung jadi tanpa generate di Flow; musik, caption, teks, dan export berjalan seperti biasa.
- **Pilih banyak video sekaligus** di "+ Tambah scene"; urutan awal mengikuti nama file, bisa digeser di linimasa.
- **Seret & lepas** video dari folder Windows langsung ke linimasa.
- Tidak bergantung pada Flow → bisa diuji di mode demo tanpa akun. File video ikut terhapus saat proyek editor dihapus
  atau "Bersihkan" (jangan menumpuk sebagai cache).
