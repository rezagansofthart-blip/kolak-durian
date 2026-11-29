# Kolak Durian

> **Mau memperbaiki atau menambah fitur (manusia maupun AI seperti Codex, Claude, DeepSeek, GLM)?** Baca **[AGENTS.md](AGENTS.md)** dulu: aturan yang tidak boleh diubah, alur branch → PR, cara menaikkan versi, cara menguji, dan protokol server lisensi.

Aplikasi lokal (Windows) untuk generate video di Google Flow secara otomatis dengan beberapa akun.

- Dashboard lokal: Text / Frames / Ingredients to Video, 16:9 / 9:16, durasi 1–15 detik (1–2 detik dibuat 3 detik lalu dipotong otomatis), kualitas generate 360p (hemat kredit) atau 720p, unduhan 720p/1080p/4K, selalu x1
- Chrome headless per akun, beberapa generate berjalan bersamaan
- Impor project ZIP Story Creator (manifest 1.0): semua scene langsung masuk antrean, Master Reference + storyboard dipasang otomatis
- Penahan gambar sebelum video: tinjau/setujui/tolak board per scene, buat ulang master proyek dengan prompt baru
- Gabung video scene 1..N jadi satu file (ffmpeg) otomatis setelah semua scene selesai; hasil disalin ke `Downloads/kolakdurian-drop/merges` + file `<proyek>.done.json`
- Antre satu proyek dalam satu waktu untuk multi-ZIP, retry job dari kondisi apa pun, dan salinan board tetap di `data/images/<proyek>/scene_XX.png`
- Cek kredit otomatis; akun yang kreditnya habis dilewati sampai jadwal reset
- Login akun terdeteksi otomatis

## Pasang (paling mudah)
1. Buka tab **Releases** di repo ini, unduh **KolakDurian-Setup-x.y.z.exe** terbaru.
2. Jalankan installer-nya. Kalau muncul "Windows protected your PC": klik *More info* → *Run anyway*.
3. Buka dari ikon **Kolak Durian** di Desktop.

Instalasi baru selalu mulai bersih. Data (akun, video, log, pengaturan) disimpan di `%LOCALAPPDATA%\KolakDurian` (versi lama: `Kontools`, dipindah otomatis).

Installer dibuat otomatis oleh GitHub Actions setiap ada perubahan di branch `main`
(`.github/workflows/build-windows.yml`), dan build gagal kalau ada data bekas yang ikut (`tools/check_fresh.py`).

## Pasang dari source (alternatif)
1. Unduh / clone repo ini ke folder tetap.
2. Klik 2x `PASANG (klik 2x).bat` (sekali saja).
3. Buka dari ikon **Kolak Durian** di Desktop.

Panduan lengkap: `BACA SAYA.txt`.

> Catatan: Google tidak mengizinkan akses otomatis ke layanannya; akun bisa dibatasi. Gunakan dengan bijak.
