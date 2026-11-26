# Video tutorial animasi (tab Tutorial)

Hasilnya ada di `static/tutorial/NN-nama.mp4` (+ sampul `.jpg`). Video berupa animasi di atas gambar layar
aplikasi mode demo: kursor, sorotan, zoom, dan teks penjelasan bahasa Indonesia, **tanpa suara**.
Tidak ada data pribadi: akun contoh `akunN@gmail.com`, proyek contoh "Kucing Oren Mencari Rumah".

## Membuat ulang (Linux, Python + Playwright + ffmpeg)

1. Salin repo ke folder sementara (mis. `/tmp/kdv`), ubah `config.json` di salinan: `demo_mode: true`,
   `license_server: ""`. Di salinan saja, ganti gambar/video contoh mode demo supaya memakai ilustrasi
   `/tmp/kdassets/img/*.png` dan klip `/tmp/kdassets/clips/*.mp4` (lihat `Worker._demo` dan `make()` di
   `_process_image`). Buat ilustrasinya dengan `capture/draw.py`, klipnya dengan ffmpeg (zoompan 8 detik).
2. Jalankan salinan: `python3 -m app --no-window --stay` (port 8787), lalu jalankan skrip `capture/c1…c10`
   berurutan dari folder `capture/`. Hasilnya `/tmp/cap/shots/*.jpg` dan `/tmp/cap/boxes.json`
   (posisi elemen untuk kursor dan sorotan). Skrip memakai `page.route` untuk menampilkan kartu skill
   dan contoh scene gagal, dan menyembunyikan tanda "Mode demo".
3. Di folder kerja: `boxes.js` (`window.BOXES=` isi boxes.json), `shots/` → gambar layar, `icon.png`.
   Sajikan dengan `python3 -m http.server 8123`, cek frame: `python3 render.py frames v1 2 5 9`,
   render: `python3 render.py full v1` (1600×900, 30 fps, H.264 CRF 24).
4. Naskah semua video ada di `videos.js` (`VIDEOS.v1 … v10`); mesin animasinya `engine.js`.

`tools/check_fresh.py` mengizinkan `.mp4` hanya di `static/tutorial/` dengan nama `NN-nama.mp4`.
