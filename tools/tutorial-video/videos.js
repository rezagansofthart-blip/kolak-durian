// Naskah 10 video tutorial. Semua teks bahasa Indonesia, tanpa suara.
const TOTAL = 10;
const dots = (n) => Array.from({ length: TOTAL }, (_, i) => `<i class="${i < n ? "on" : ""}"></i>`).join("");

function title(B, n, head, sub, dur = 4.2) {
  B.cursor(false);
  B.layer(`<div class="title-card"><img class="ic" src="icon.png"><div class="kick">VIDEO ${n} DARI ${TOTAL}</div>
    <h1>${head}</h1><p>${sub}</p><div class="dots">${dots(n)}</div></div>`, dur, { title: true, pop: false, fade: .5, fin: B.t === 0 ? 0 : .5 });
  B.wait(dur - .5);
}
function ending(B, n, next) {
  B.hush(); B.cursor(false); B.wait(.3);
  B.layer(`<div class="title-card end-card"><img class="ic" src="icon.png"><div class="kick">VIDEO ${n} SELESAI</div>
    <h2>Selesai ✓</h2><p>${next ? `Berikutnya: <b style="color:#d9f07a">${next}</b>` : "Selamat mencoba Kolak Durian!"}</p><div class="dots">${dots(n)}</div></div>`,
    3.6, { title: true, pop: false, fade: .5 });
  B.wait(3.6);
  return B.finish(0);
}
const zipChip = (name, extra = "") => `<span class="chip"><span class="zip"></span><span>${name}${extra ? `<small>${extra}</small>` : ""}</span></span>`;
const face = `<svg class="photo" viewBox="0 0 120 120" style="background:#dfe9f5"><circle cx="60" cy="46" r="24" fill="#c99b7a"/><path d="M18 120 q42 -58 84 0" fill="#3f6fb5"/><path d="M36 40 q24 -30 48 0 q-4 -22 -24 -22 q-20 0 -24 22z" fill="#3a2a20"/></svg>`;
const bottle = (c) => `<svg class="photo" viewBox="0 0 120 120" style="background:#f6efe2"><rect x="44" y="14" width="32" height="16" rx="4" fill="#5b5b5b"/><rect x="34" y="30" width="52" height="78" rx="14" fill="${c}"/><rect x="42" y="56" width="36" height="26" rx="4" fill="#fff" opacity=".85"/></svg>`;

// Jendela chat tiruan (Claude/ChatGPT/Muse). Posisi jendela di panggung: kiri 300, atas 40, 1320x860.
const CW = { x: 300, y: 22, w: 1320, h: 830 };
const cpos = (x, y) => [CW.x + x, CW.y + y];
function chatWin(tab, inner) {
  const tabs = ["Claude", "ChatGPT", "Muse"].map((t) => `<span class="tab ${t === tab ? "on" : ""}">${t}</span>`).join("");
  return `<div class="dim"></div><div class="win chat" style="left:${CW.x}px;top:${CW.y}px;width:${CW.w}px;height:${CW.h}px">
    <div class="bar"><span class="d"></span><span class="d"></span><span class="d"></span><div class="url">Chat baru</div></div>
    <div class="tabs">${tabs}<span style="margin-left:auto;font-size:21px;color:#6a776f;align-self:center">Langkahnya sama di ketiganya</span></div>
    ${inner}
    <div class="input"><span class="clip">📎</span>${inputText(tab)}<span class="send">➤</span></div></div>`;
}
let INPUTS = [];
function inputText() { return INPUTS.map((x) => `<span style="position:absolute;left:90px;top:24px" data-in="${x[0]}" data-out="${x[1]}" data-anim="none"><span data-type="${x[0]}" data-speed="${x[3] || 24}">${x[2]}</span></span>`).join(""); }
const abs = (x, y, html, at, out, extra = "") => `<div style="position:absolute;left:${x}px;top:${y}px;${extra}" data-in="${at}"${out != null ? ` data-out="${out}"` : ""}>${html}</div>`;
const absR = (r, y, html, at, out) => `<div style="position:absolute;right:${r}px;top:${y}px" data-in="${at}"${out != null ? ` data-out="${out}"` : ""}>${html}</div>`;
const msg = (who, html, cls) => `<div class="msg ${cls}"><div class="who">${who}</div>${html}</div>`;

const VIDEOS = {
  // ------------------------------------------------------------------ 1. akun
  v1() {
    const B = new Builder();
    title(B, 1, "Tambah akun Flow", "Login akun Google sekali. Setelah itu Kolak Durian membuka Flow, membaca kredit, dan memakai akun bergantian.");
    B.shot("gen_home", .5).wait(.5).cursor(true);
    B.say("Buka menu <b>Akun</b> di samping kiri.", "1").go("nav_accounts", 1).spot("nav_accounts", 1.6).wait(.6).click(.6);
    B.shot("acc_empty").wait(.4).say("Klik <b>Tambah akun</b>.", "2").go("add", .9).spot("add", 1.5).wait(.4).click(.6);
    B.shot("acc_modal").cam(1.45, "inp", 1).wait(.9);
    B.say("Isi nama akun, misalnya alamat emailnya.", "3").go("inp", .7).click(.4).shot("acc_modal_typed", .9).wait(1.6);
    B.say("Klik <b>Buka Chrome &amp; login</b>.", "3").go("go", .7).spot("go", 1.2).wait(.4).click(.5);
    // jendela Chrome tiruan
    const L0 = B.t, wx = 330, wy = 60;
    B.cam(1, null, .8);
    B.layer(`<div class="dim"></div><div class="win" style="left:${wx}px;top:${wy}px;width:1260px;height:820px">
      <div class="bar"><span class="d"></span><span class="d"></span><span class="d"></span><div class="url">labs.google/fx/tools/flow</div></div>
      <div style="position:absolute;left:320px;top:110px;width:620px;height:470px;border:2px solid #e3e6e1;border-radius:24px" data-in=".2" data-out="4.6" data-anim="none"></div>
      ${abs(370, 150, `<div style="font-size:40px;font-weight:800">Login</div><div style="font-size:24px;color:#617067;margin-top:8px">Pakai akun Google Anda sendiri</div>`, .2, 4.6)}
      ${abs(370, 290, `<div class="field" style="width:520px"><span data-type=".7" data-speed="20">akun1@gmail.com</span></div>`, .2, 2.2, "")}
      ${abs(370, 290, `<div class="field" style="width:520px"><span class="lbl" style="color:#7a867f;margin-right:16px">Sandi</span><span data-type="2.8" data-speed="14">••••••••••</span></div>`, 2.55, 4.6)}
      ${abs(690, 470, `<span class="btnx">Berikutnya</span>`, .2, 4.6)}
      ${abs(380, 160, `<div style="width:520px;text-align:center"><div class="bigcheck">✓</div><div style="font-size:42px;font-weight:800">Flow siap dipakai</div>
          <div style="font-size:26px;color:#617067;margin-top:12px">Kolak Durian membaca kredit lalu menutup Chrome sendiri.</div></div>`, 4.8)}
    </div>`, 7.4);
    B.say("Chrome terbuka di halaman Flow. <b>Login akun Google Anda sendiri</b> sampai Flow terbuka.", "4");
    B.go([wx + 790, wy + 500], .9).wait(.3).click(.2);          // klik Berikutnya (email)
    B.wait(Math.max(0, L0 + 3.6 - B.t)).click(.2);                 // klik Berikutnya (sandi)
    B.wait(Math.max(0, L0 + 4.8 - B.t)).say("Login terdeteksi otomatis. Anda tidak perlu menutup Chrome sendiri.", "4");
    B.wait(Math.max(0, L0 + 7.0 - B.t));
    B.shot("acc_one", .4).wait(.4).say("Akun siap: kredit sudah terbaca.", "5").spot("card", 2.8, 6).cam(1.35, "card", 1).wait(3);
    B.cam(1, null, 1).shot("acc_three", .6).wait(.6);
    B.say("Ulangi untuk akun lain. <b>Urutan kartu = urutan pemakaian</b>. Akun yang kreditnya habis dilewati otomatis.", "6").spot("list", 4.2, 6).wait(4.4);
    B.say("Klik <b>Cek semua kredit</b> kapan saja untuk memperbarui sisa kredit.", "7").go("check", .9).spot("check", 2.2).wait(.4).click(1.8);
    return ending(B, 1, "Buat proyek cerita dengan skill");
  },

  // ------------------------------------------------------------------ 2. skill story
  v2() {
    const B = new Builder();
    title(B, 2, "Buat proyek cerita dengan skill", "Skill Story Creator membuat ZIP proyek berisi naskah, prompt gambar, dan prompt video. Bisa di Claude, ChatGPT, atau Muse.");
    B.shot("gen_skills", .5).cam(1.3, "story", .01).wait(.5).cursor(true);
    B.say("Di <b>Studio</b>, gulir ke kartu <b>Skill Story Creator</b>, lalu klik <b>Unduh skill</b>.", "1").go("storyBtn", 1).spot("storyBtn", 1.4).wait(.4).click(.5);
    B.shot("gen_skill_toast", .3).cam(1, null, .9).wait(.3).say("File ZIP skill tersimpan di folder <b>Downloads</b>. <b>Jangan diekstrak.</b>", "2", true).spot("toast", 3, 6).wait(3.2);
    B.cursor(false);
    B.layer(`<div class="dim"></div><div class="note" style="left:200px;top:110px;width:1440px">
      <h3>Skill ini bisa dipakai di</h3>
      <div style="display:flex;gap:28px;margin-top:20px">
        ${[["Claude", "Lampirkan ZIP skill di chat. Bisa juga dipasang sekali lewat menu <b>Skills</b> di pengaturan."],
           ["ChatGPT", "Lampirkan ZIP skill di chat. Bisa juga dipasang sekali: <b>Skills → Create → Upload</b>."],
           ["Muse", "Lampirkan ZIP skill di chat, lalu minta Muse menjalankannya."]].map(([n, t], i) =>
          `<div data-in="${.4 + i * .5}" style="flex:1;background:#fff;border:2px solid #dfe7d6;border-radius:20px;padding:26px 28px"><div style="font-size:36px;font-weight:800;color:#173326;margin-bottom:10px">${n}</div><div style="font-size:28px">${t}</div></div>`).join("")}
      </div>
      <div data-in="2.2" style="margin-top:26px;font-size:30px">Cara paling mudah sama untuk ketiganya: <b>lampirkan ZIP skill, lalu ketik "Jalankan skill ini"</b>.</div>
    </div>`, 6.6);
    B.say("Pilih salah satu: <b>Claude</b>, <b>ChatGPT</b>, atau <b>Muse</b>.", "3").wait(6.6);
    // percakapan
    const L = B.t;
    INPUTS = [[1.6, 3.0, "Jalankan skill ini"], [6.6, 9.0, "16:9, 8 detik, 4 scene. Kucing oren mencari rumah baru.", 30]];
    const inner = `
      ${abs(60, 660, zipChip("skill-untuk-Kolak_Durian-v4.5.zip", "Skill Story Creator"), 1.0, 3.1)}
      ${absR(40, 160, msg("Anda", `${zipChip("skill-untuk-Kolak_Durian-v4.5.zip")}<div style="margin-top:12px">Jalankan skill ini</div>`, "me"), 3.2, 9.0)}
      ${abs(40, 390, msg("AI", `Siap! Pilih dulu:<br>Rasio <span class="pill">16:9</span><span class="pill">9:16</span> · Durasi per scene <span class="pill">8 dtk</span><span class="pill">10 dtk</span><br>Jumlah scene <span class="pill">4</span><span class="pill">6</span><span class="pill">8</span> · lalu tulis ide ceritamu.`, "ai"), 4.4, 9.0)}
      ${absR(40, 160, msg("Anda", "16:9, 8 detik, 4 scene. Kucing oren mencari rumah baru.", "me"), 9.2)}
      ${abs(40, 330, msg("AI", `Proyek siap ✓ Unduh ZIP proyek, lalu masukkan ke Kolak Durian.<div style="margin-top:16px;display:flex;align-items:center;gap:18px">${zipChip("proyek-kucing-oren.zip", "4 scene · 16:9")}<span class="btnx">Unduh</span></div>`, "ai"), 10.6)}`;
    B.layer(chatWin("Claude", inner), 14.4, { pop: true });
    B.cursor(true).say("Buka chat baru, klik ikon <b>📎</b>, lalu lampirkan ZIP skill.", "4").go(cpos(84, 760), 1).click(.3);
    B.wait(Math.max(0, L + 1.5 - B.t)).say("Ketik <b>Jalankan skill ini</b>, lalu kirim.", "5");
    B.wait(Math.max(0, L + 2.4 - B.t)).go(cpos(1232, 760), .6).click(.3);
    B.wait(Math.max(0, L + 4.6 - B.t)).say("Jawab pilihan dari AI: rasio, durasi per scene, dan jumlah scene. Lalu tulis ide cerita, atau ketik <b>bebas</b>.", "6");
    B.wait(Math.max(0, L + 8.6 - B.t)).click(.3);
    B.wait(Math.max(0, L + 10.8 - B.t)).say("Tunggu sampai AI memberi <b>ZIP proyek</b>, lalu klik <b>Unduh</b>.", "7");
    B.go(cpos(40 + 26 + 440, 330 + 140), 1).wait(.5).click(.4);
    B.wait(Math.max(0, L + 14.4 - B.t));
    B.cursor(false).shot("gen_skill_howto", .01).cam(1.25, "steps", .01).wait(.4);
    B.say("Lupa langkahnya? Buka <b>Cara pakai</b> di kartu skill. Ada versi baru? Unduh ulang, lalu pakai di chat baru.", "8").spot("steps", 4.2, 6).wait(4.6);
    return ending(B, 2, "Skill Affiliator TikTok");
  },

  // ------------------------------------------------------------------ 3. skill affiliator
  v3() {
    const B = new Builder();
    title(B, 3, "Skill Affiliator TikTok", "Video promosi produk 9:16 dari foto wajah dan foto produk Anda sendiri.");
    B.shot("gen_skills", .5).cam(1.3, "aff", .01).wait(.5).cursor(true);
    B.say("Klik <b>Unduh skill</b> di kartu <b>Skill Affiliator TikTok</b>. File-nya jangan diekstrak.", "1").go("affBtn", 1).spot("affBtn", 1.6).wait(.5).click(1.2);
    const L = B.t;
    INPUTS = [[1.4, 2.9, "Jalankan skill ini"]];
    const inner = `
      ${absR(40, 150, msg("Anda", `${zipChip("skill-affiliator-tiktok-v1.1.zip")}<div style="margin-top:10px">Jalankan skill ini</div>`, "me"), 3.0, 9.4)}
      ${abs(40, 360, msg("AI", `Jawab 7 langkah ini satu per satu:<br><b>1.</b> Gambar → <span class="pill" style="background:#e3f3d6">Hanya prompt</span> &nbsp;<b>2.</b> Foto wajah model<br><b>3.</b> Foto produk &nbsp;<b>4.</b> Detail produk &nbsp;<b>5–7.</b> Durasi, suara, ide promosi`, "ai"), 4.2, 9.4)}
      ${absR(40, 150, msg("Anda", `${face}${bottle("#e9a3b5")}${bottle("#9cc7e8")}<div style="margin-top:10px">Ini foto wajah saya dan foto produknya.</div>`, "me"), 9.6)}
      ${abs(40, 420, msg("AI", `Proyek siap ✓ Foto wajah &amp; produk sudah ada di dalam ZIP.<div style="margin-top:16px;display:flex;align-items:center;gap:18px">${zipChip("proyek-serum-glowing.zip", "9:16 · 5 scene")}<span class="btnx">Unduh</span></div>`, "ai"), 14.6)}`;
    B.layer(chatWin("ChatGPT", inner), 18.6);
    B.say("Lampirkan ZIP skill di chat, ketik <b>Jalankan skill ini</b>, lalu kirim.", "2").go(cpos(1232, 760), 1.4).wait(Math.max(0, L + 2.9 - B.t)).click(.3);
    B.wait(Math.max(0, L + 4.4 - B.t)).say("Untuk gambar pilih <b>Hanya prompt</b>. Gambar dibuat otomatis di Flow dari foto Anda.", "3");
    B.wait(Math.max(0, L + 9.6 - B.t)).say("Kirim <b>foto wajah</b>: satu orang, menghadap depan, terang. Wajah sendiri atau model yang sudah memberi izin.", "4");
    B.wait(Math.max(0, L + 12.2 - B.t)).say("Kirim <b>foto produk</b> asli: depan, belakang, dan label. Kirim foto tiap varian.", "4");
    B.wait(Math.max(0, L + 14.8 - B.t)).say("Salin detail produk persis dari halaman produk. Skincare, makanan, dan minuman wajib ada <b>BPOM</b> atau <b>halal</b>.", "5");
    B.go(cpos(40 + 26 + 500, 420 + 135), 1.2).wait(Math.max(0, L + 17.2 - B.t)).click(.3);
    B.wait(Math.max(0, L + 18.6 - B.t));
    B.cursor(false).shot("gen_aff_howto", .01).cam(1.2, { b: [255, 95, 368, 537] }, .01).wait(.4);
    B.say("Unduh <b>ZIP proyek</b>, lalu masukkan ke <b>Proyek ZIP</b>. Foto wajah dan produk otomatis dilampirkan saat generate.", "6").spot("steps", 4.6, 6).wait(4.8);
    B.say("Cek <b>Scene 01</b> dulu sebelum lanjut. Deskripsi dan hashtag ada di <b>caption.txt</b> di dalam ZIP.", "7").wait(4.2);
    return ending(B, 3, "Impor ZIP & Generate");
  },

  // ------------------------------------------------------------------ 4. impor zip
  v4() {
    const B = new Builder();
    title(B, 4, "Impor ZIP & Generate", "Satu ZIP proyek jadi banyak video: gambar master, storyboard, lalu video per scene.");
    B.shot("gen_zip_empty", .5).cam(1.25, "zip", .01).wait(.6);
    B.say("Seret <b>ZIP proyek</b> dari folder Downloads ke kotak <b>Proyek ZIP</b>, atau klik <b>Pilih ZIP</b>.", "1");
    B.go([1760, 240], .01).cursor(true).wait(.4);
    B.layer(zipChip("proyek-kucing-oren.zip"), 2.0, { follow: true, cls: "follow", pop: false, fade: .2 });
    B.go("zip", 1.6).spot("zip", 1.2).wait(.6);
    B.shot("gen_zip_loaded", .5).cam(1.25, "zip", .8).wait(.7);
    B.say("ZIP hanya dimuat, belum jalan. Cek ringkasannya: jumlah scene, video, dan perkiraan kredit.", "2").spot("zip", 3.6, 6).wait(3.8);
    B.say("Pilih kualitas generate: <b>360p</b> hemat kredit, <b>720p</b> lebih jernih.", "3").cam(1.25, { b: [263, 142, 352, 240] }, .9).spot({ b: [263, 142, 192, 36] }, 3, 6).go("q720", .9).click(2.2);
    B.say("Klik <b>Generate</b>. Semua scene masuk antrean.", "4").go("gen", .9).spot("gen", 1.4).wait(.4).click(.7);
    B.cam(1, null, 1).shot("rev_master", .5).wait(.6);
    B.say("Pertama, <b>gambar master</b> dibuat sekali. Wajah, pakaian, dan lokasi semua scene mengikuti gambar ini.", "5").cam(1.4, "r1", 1).spot("r1", 4.4, 6).wait(4.6);
    B.cam(1, null, 1).shot("gen_run_02", .6).wait(.6);
    B.say("Lalu storyboard tiap scene dibuat dengan master terlampir, dan video dibuat di beberapa akun sekaligus.", "6").spot({ b: [674, 303, 552, 364] }, 4.4, 6).wait(4.6);
    B.shot("gen_run_08", .6).wait(1.6).shot("gen_run_14", .6).wait(.6);
    B.say("Video yang selesai bisa langsung diputar dan diunduh. Kartu scene tampil urut nomor.", "7").spot({ b: [674, 303, 552, 410] }, 4, 6).wait(4.4);
    return ending(B, 4, "Tinjau gambar sebelum video");
  },

  // ------------------------------------------------------------------ 5. tinjau gambar
  v5() {
    const B = new Builder();
    title(B, 5, "Tinjau gambar sebelum video", "Periksa gambar master dan storyboard dulu supaya kredit video tidak terbuang.");
    B.shot("set_top", .5).cam(1.3, { b: [243, 440, 500, 300] }, .01).wait(.6).cursor(true);
    B.say("Di <b>Pengaturan</b>, aktifkan <b>Tinjau gambar sebelum video</b>, lalu simpan.", "1").go({ b: [696, 548, 30, 18] }, 1).spot({ b: [257, 548, 470, 70] }, 3.4, 6).wait(.4).click(2.4);
    B.cam(1, null, .9).shot("rev_review", .6).wait(.6);
    B.say("Setelah gambar jadi, buka tab <b>Tinjau gambar</b>.", "2").go("tab", 1).spot("tab", 1.8).wait(.4).click(1.4);
    B.cam(1.35, "r1", 1).say("Gambar sudah pas? Klik <b>Setujui</b>. Video scene itu langsung dibuat.", "3", true).go("approve", .9).spot("approve", 2.6).wait(2.8);
    B.say("Kurang pas? Klik <b>Buat ulang gambar</b>, atau <b>Edit prompt gambar</b> dulu. Master tetap dipakai.", "4", true).go("regen", .8).spot({ b: [684, 717, 242, 29] }, 3.6).wait(3.8);
    B.cam(1, null, 1).say("Semua sudah oke? Klik <b>Setujui semua</b>.", "5").go("all", 1).spot("all", 2.4).wait(.5).click(2);
    return ending(B, 5, "Buat satu video dari prompt");
  },

  // ------------------------------------------------------------------ 6. satu video
  v6() {
    const B = new Builder();
    title(B, 6, "Buat satu video dari prompt", "Tanpa ZIP: tulis prompt sendiri, atur, lalu generate.");
    B.shot("one_start", .5).cam(1.35, { b: [243, 192, 392, 420] }, .01).wait(.6).cursor(true);
    B.say("Pilih mode di kanan atas kartu <b>Buat video</b>.", "1").go("mode", 1).spot("mode", 1.4).wait(.4).click(.4);
    B.shot("one_menu", .3).wait(.4).say("<b>Teks ke video</b>: hanya prompt. <b>Frame ke video</b>: dari gambar awal/akhir. <b>Referensi ke video</b>: sampai 3 gambar.", "2").spot("menu", 4.4, 6).wait(4.6);
    B.go("m1", .7).click(.4).shot("one_typed", .7).wait(.7);
    B.say("Tulis prompt yang jelas: siapa, sedang apa, di mana, dan gerakan kameranya.", "3").spot("prompt", 3.4, 6).wait(3.6);
    B.say("Atur model, rasio <b>16:9</b> atau <b>9:16</b>, dan jumlah video.", "4").spot({ b: [263, 422, 352, 125] }, 3.4, 6).go("ratio916", 1).wait(2.6);
    B.shot("one_settings", .6).cam(1.35, { b: [243, 110, 392, 300] }, .9).wait(.6);
    B.say("Pilih kualitas generate dan durasi 1–15 detik. Akun gratis Flow maksimal <b>10 detik</b>.", "5").spot({ b: [263, 142, 352, 160] }, 3.6, 6).wait(3.8);
    B.say("Klik <b>Generate</b>.", "6").go("gen", .8).spot("gen", 1.2).wait(.3).click(.6);
    B.cam(1, null, 1).shot("one_running", .5).wait(.6).say("Prosesnya terlihat di kartu sebelah kanan.", "6").spot("r1", 3, 6).wait(3.2);
    B.shot("one_done", .6).wait(.5).say("Selesai! Klik <b>Unduh</b> untuk menyimpan ke folder Downloads.", "7").cam(1.4, "r1", 1).go("dl", 1).spot("dl", 2.4).wait(.4).click(2.2);
    return ending(B, 6, "Gabung jadi satu video");
  },

  // ------------------------------------------------------------------ 7. gabung
  v7() {
    const B = new Builder();
    title(B, 7, "Gabung jadi satu video", "Semua scene proyek disusun urut nomor menjadi satu file MP4.");
    B.shot("mrg_start", .5).wait(.5).cursor(true);
    B.say("Setelah semua scene <b>Selesai</b>, klik <b>Gabung video</b>.", "1").go("merge", 1).spot("merge", 1.8).wait(.5).click(.6);
    B.shot("mrg_dialog", .4).cam(1.4, "dlg", .9).wait(.6);
    B.say("Pilih proyeknya. Scene disusun urut dari nomor 1 sampai terakhir.", "2").go("proj", .9).spot("proj", 2.8).wait(3);
    B.say("Mau tambah musik atau caption dulu? Klik <b>Buka Editor</b>. Kalau tidak, klik <b>Gabungkan</b>.", "3").go("editor", .8).spot("editor", 1.6).wait(1.8).go("submit", .7).spot("submit", 1.6).wait(.4).click(.6);
    B.cam(1, null, .9).shot("mrg_running", .4).wait(.5);
    B.say("Tunggu sebentar sampai kartu <b>Video gabungan</b> siap.", "4").cam(1.35, "m1", 1).spot("m1", 2.8, 6).wait(3);
    B.shot("mrg_done", .5).wait(.4).say("Klik <b>Unduh</b>.", "5").go("dl", 1).spot("dl", 1.6).wait(.4).click(.6);
    B.cam(1, null, .9).shot("mrg_dl", .4).wait(.5).say("File gabungan tersimpan di folder <b>Downloads</b>.", "6", true).spot("toast", 3, 6).wait(3.4);
    return ending(B, 7, "Kalau ada yang gagal");
  },

  // ------------------------------------------------------------------ 8. gagal
  v8() {
    const B = new Builder();
    title(B, 8, "Kalau ada yang gagal", "Kenali tombol yang memakai kredit dan yang tidak.");
    B.shot("fail_list", .5).wait(.5).cursor(true);
    B.say("Buka tab <b>Gagal</b> untuk melihat scene yang bermasalah beserta alasannya.", "1").go("tab", 1).spot("tab", 2.6).wait(.5).click(2);
    B.shot("fail_btns", .6).cam(1.3, { b: [674, 256, 552, 460] }, 1).wait(.8);
    B.say("<b>Unduh ulang</b> muncul kalau video sudah jadi di Flow tapi gagal diunduh. <b>Tanpa kredit.</b>", "2", true).go("redl", .9).spot("redl", 3.6).wait(3.8);
    B.say("Tombol <b>↻ Generate ulang</b> membuat video dari awal dan <b>memakai kredit lagi</b>.", "3", true).go("regen1", .8).spot("regen1", 3.4).wait(3.6);
    B.say("Ditolak Flow? Baca pesannya, ubah prompt lewat <b>Edit prompt</b>, lalu generate ulang.", "4", true).go({ b: [966, 603, 251, 48] }, .9).spot({ b: [966, 603, 251, 48] }, 3.8, 6).wait(4);
    B.cam(1, null, 1).say("Masih bingung? Klik <b>Kirim log</b> supaya admin bisa membantu. Password tidak ikut terkirim.", "5").go("sendlog", 1.1).spot("sendlog", 3.4).wait(3.6);
    return ending(B, 8, "Editor Video");
  },

  // ------------------------------------------------------------------ 9. editor
  v9() {
    const B = new Builder();
    title(B, 9, "Editor Video", "Caption otomatis, gaya font, volume dB, musik, teks, lalu ekspor MP4.");
    B.shot("ed_empty", .5).wait(.5).cursor(true);
    B.say("Buka <b>Editor Video</b>, lalu pilih proyek yang semua scenenya sudah selesai.", "1").go("proj", 1).spot("proj", 2).wait(.5).click(1);
    B.shot("ed_main", .6).wait(.6).say("Pratinjau ada di kiri, pengaturan di kanan, dan linimasa di bawah.", "2").spot("stage", 3, 6).wait(3.2);
    B.shot("ed_cap_ready", .5).wait(.5);
    B.say("Buka tab <b>Caption</b>, lalu klik <b>Buat caption otomatis</b>. Suara diproses di PC ini.", "3").cam(1.35, "insp", 1).go("auto", 1).spot("auto", 1.8).wait(.4).click(1.2);
    B.cam(1.3, "stage", 1).shot("ed_cap_seek", .6).wait(.6);
    B.say("Caption muncul pas dengan suara, dan hilang saat orang berhenti bicara.", "4").spot("overlay", 3.4, 4).wait(3.6);
    B.cam(1, null, 1).shot("ed_cap_lane", .6).wait(.6).say("Semua caption terlihat di jalur <b>Caption</b> pada linimasa. Klik satu untuk mengubah teks atau waktunya.", "5").spot("lane", 3.8, 6).wait(4);
    B.shot("ed_cap_style", .6).cam(1.3, "insp", 1).wait(.6);
    B.say("Atur gaya caption: font gaya CapCut, ukuran, warna, garis tepi, dan posisi.", "6").spot("insp", 3.6, 6).wait(3.8);
    B.shot("ed_scene_vol", .6).wait(.5).say("Volume dalam <b>dB</b>: 0 dB = suara asli. Geser ke kanan lebih keras, ke kiri lebih pelan.", "7").spot({ b: [910, 430, 330, 160] }, 4, 6).wait(4.2);
    B.shot("ed_music", .6).wait(.5).say("Tab <b>Musik</b> untuk musik latar, tab <b>Teks</b> untuk judul atau teks lain.", "8").spot({ b: [990, 205, 250, 40] }, 3.4, 6).wait(3.6);
    B.shot("ed_cap_seek", .6).wait(.5).say("Klik ikon <b>layar penuh</b>, klik dua kali video, atau tekan <b>F</b> untuk pratinjau layar penuh.", "9").go("ed_main:fs", .9).spot("ed_main:fs", 1.4).wait(.4).click(.3);
    B.cursor(false).shot("ed_fullscreen", .5).wait(2.8).cursor(true);
    B.cam(1, null, 1).shot("ed_main", .6).wait(.5).say("Klik <b>Ekspor MP4</b>, pilih resolusi, lalu ekspor.", "10").go("exp", 1).spot("exp", 1.4).wait(.4).click(.5);
    B.shot("ed_export", .4).cam(1.4, "dlg", .9).wait(.6).spot("dlg", 3, 6).go("go", 1).wait(.6).click(1.6);
    return ending(B, 9, "Pengaturan, Bersihkan & Uninstall");
  },

  // ------------------------------------------------------------------ 10. pengaturan
  v10() {
    const B = new Builder();
    title(B, 10, "Semua pengaturan, Bersihkan &amp; Uninstall", "Penjelasan setiap pilihan di Pengaturan, cara mengosongkan ruang penyimpanan, dan cara menghapus aplikasi.");
    let n = 0;
    const row = (key, text, dur = 4.2, z = 1.55) => {
      n += 1;
      const b = B.ref(key);
      B.cam(z, key, .9).say(text, String(n), b.cy > 465).go({ b: [b.x + b.w - 40, b.y + b.h / 2 - 8, 16, 16] }, .9).spot(key, dur - .9, 4).wait(dur - .9);
    };
    B.shot("setA", .5).cam(1.55, "par", .01).wait(.6).cursor(true);
    B.say("Buka menu <b>Pengaturan</b>. Bagian <b>Umum</b> mengatur cara kerja Chrome dan akun.", null).spotAt("umum", B.t, 2.4, 4).wait(2.6);
    row("par", "<b>Generate bersamaan</b>: berapa akun Flow yang bekerja sekaligus (1–6). Makin banyak makin cepat, tapi komputer makin berat.", 4.8);
    row("close", "<b>Tutup Chrome setelah selesai</b>: Chrome ditutup setelah video diunduh. Biarkan menyala supaya komputer tidak berat.");
    row("headless", "<b>Chrome tersembunyi</b>: Chrome bekerja tanpa jendela. Matikan kalau ingin melihat prosesnya.");
    row("keep", "<b>Biarkan Chrome terbuka saat gagal</b>: jendela tidak ditutup kalau ada error, supaya bisa dilihat. Hanya berlaku kalau Chrome tidak tersembunyi.", 4.8);
    row("detect", "<b>Deteksi login otomatis</b>: Chrome ditutup sendiri setelah Anda login. Matikan kalau ingin menutupnya sendiri lewat <b>Selesai login</b>.", 4.8);
    row("demo", "<b>Mode demo</b>: hanya simulasi untuk mencoba tampilan, tidak membuat video sungguhan. <b>Biarkan mati.</b>");
    row("review", "<b>Tinjau gambar sebelum video</b>: aplikasi berhenti setelah gambar jadi, supaya bisa Anda cek dulu sebelum jadi video.", 4.6);
    B.shot("setB", .6);
    row("perAcc", "<b>Gambar per akun</b>: berapa scene yang dikerjakan satu akun sebelum pindah ke akun berikutnya. Batas Flow 40 gambar per akun per hari.", 4.8);
    row("log", "<b>Kirim log error ke admin</b>: kalau ada yang gagal, laporan dikirim otomatis supaya bisa diperbaiki. Password tidak ikut terkirim.", 4.6);
    B.shot("setA", .6).cam(1.55, "model", .9).wait(.6);
    B.say("Bagian <b>Flow</b> mengatur nilai bawaan saat membuat video.", null).spotAt("flow", B.t, 2.4, 4).wait(2.6);
    row("model", "<b>Model default</b>: model Flow yang dipakai kalau tidak dipilih lain. Tulis persis seperti namanya di Flow.");
    row("cost", "<b>Perkiraan biaya / video</b>: hanya cadangan. Biaya asli selalu dibaca dari Flow.", 3.8);
    row("dur", "<b>Durasi default</b>: lama video bawaan, 1–15 detik.", 3.4);
    row("reset", "<b>Jam reset cadangan</b>: jam kredit kembali penuh. Dipakai kalau jadwalnya tidak terbaca dari Flow.", 4.2);
    row("timeout", "<b>Batas waktu generate</b>: kalau prosesnya lebih lama dari ini, video dianggap gagal.", 3.8);
    row("url", "<b>Alamat Flow</b>: alamat situs Google Flow. Tidak perlu diubah.", 3.4);
    row("folder", "<b>Folder unduhan video</b>: tempat video disimpan saat Anda klik <b>Unduh</b>. Bawaannya folder Downloads.", 4.2);
    row("chrome", "<b>Lokasi chrome.exe</b>: kosongkan supaya Chrome dicari otomatis.", 3.4);
    B.shot("setC", .6);
    row("import", "<b>Impor akun dari versi lama</b>: memindahkan akun dan riwayat dari Kolak Durian versi folder/.bat. Data versi ini akan ditimpa.", 4.8);
    n += 1;
    B.cam(1.3, "save", .9).say("Selesai mengubah? Klik <b>Simpan pengaturan</b>. Perubahan dipakai untuk video berikutnya.", String(n)).go("save", .9).spot("save", 2).wait(.5).click(1.2);
    n += 1;
    B.cam(1, null, .9).shot("set_clean_btn", .6).wait(.6).say("Di <b>Studio</b>, ikon <b>tempat sampah</b> membersihkan riwayat dan cache supaya penyimpanan lega.", String(n)).go("clean", 1).spot("clean", 1.8).wait(.4).click(.6);
    B.shot("set_clean_confirm", .4).cam(1.35, { b: [444, 256, 392, 208] }, .9).wait(.6);
    B.say("Login akun, video di folder Downloads, dan video yang masih antre tetap aman. <b>Unduh dulu</b> video yang ingin disimpan.", String(n)).spot({ b: [444, 256, 392, 208] }, 4.4, 6).wait(4.6);
    n += 1;
    B.cam(1.3, { b: [632, 533, 92, 37] }, .9).shot("setC", .5).wait(.5).say("Mau menghapus aplikasi? Di bagian <b>Data</b>, klik <b>Uninstall…</b>.", String(n)).go({ b: [632, 533, 92, 37] }, 1).spot({ b: [632, 533, 92, 37] }, 2).wait(.5).click(.6);
    B.shot("set_uninstall", .4).cam(1.35, "dlg", .9).wait(.6);
    B.say("Pilih <b>Simpan data</b> supaya akun tetap ada saat dipasang lagi, atau <b>Hapus semua data</b>.", String(n)).spot("dlg", 4.4, 6).wait(4.6);
    return ending(B, 10, null);
  },
};
