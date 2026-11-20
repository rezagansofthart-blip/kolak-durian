/* Kolak Durian – front-end */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const setT = (sel, v) => { const e = document.querySelector(sel); if (e) e.textContent = v; };
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const ICONS = {
  clock: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  mail: '<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/></svg>',
  text: '<svg viewBox="0 0 24 24"><path d="M4 6h16M4 12h10M4 18h7"/></svg>',
  frames: '<svg viewBox="0 0 24 24"><rect x="3" y="5" width="8" height="14" rx="2"/><rect x="13" y="5" width="8" height="14" rx="2"/></svg>',
  ingredients: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="8" height="8" rx="2"/><rect x="13" y="3" width="8" height="8" rx="2"/><rect x="3" y="13" width="8" height="8" rx="2"/><path d="M17 14v6M14 17h6"/></svg>',
  dl: '<svg viewBox="0 0 24 24"><path d="M12 4v11M7 10l5 5 5-5M5 20h14"/></svg>',
  folder: '<svg viewBox="0 0 24 24"><path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/></svg>',
  retry: '<svg viewBox="0 0 24 24"><path d="M3 12a9 9 0 103-6.7L3 8M3 3v5h5"/></svg>',
  copy: '<svg viewBox="0 0 24 24"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a1 1 0 011-1h10"/></svg>',
  trash: '<svg viewBox="0 0 24 24"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>',
  stop: '<svg viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>',
  clock: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  x: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/></svg>',
  check: '<svg viewBox="0 0 24 24"><path d="M5 12l5 5 9-10"/></svg>',
  up: '<svg viewBox="0 0 24 24"><path d="M6 15l6-6 6 6"/></svg>',
  down: '<svg viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>',
  refresh: '<svg viewBox="0 0 24 24"><path d="M21 12a9 9 0 11-3-6.7L21 8M21 3v5h-5"/></svg>',
  login: '<svg viewBox="0 0 24 24"><path d="M15 3h4a2 2 0 012 2v14a2 2 0 01-2 2h-4M10 17l5-5-5-5M15 12H3"/></svg>',
  power: '<svg viewBox="0 0 24 24"><path d="M12 3v9M6.3 6.3a8 8 0 1011.4 0"/></svg>',
  expand: '<svg viewBox="0 0 24 24"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>',
};

const MODES = {
  text: { name: "Text to Video", desc: "Video dari teks prompt saja.", slots: [] },
  frames: { name: "Frames to Video", desc: "Mulai (dan opsional akhiri) dari gambar yang kamu pilih.", slots: ["Frame awal", "Frame akhir"] },
  ingredients: { name: "Ingredients to Video", desc: "Gabungkan hingga 3 gambar referensi (karakter, objek, gaya).", slots: ["Bahan 1", "Bahan 2", "Bahan 3"] },
};
const STEP_KEYS = ["open", "credits_before", "project", "mode", "prompt", "generate", "download", "credits_after"];
const RUN = ["opening", "preparing", "generating", "downloading", "checking"];

const ui = {
  mode: "text", orientation: "landscape", resolution: "720p", quality: "720p", count: 1,
  files: {}, // slot index -> File
  filter: "all", page: "generator", state: null, cardSig: {}, settingsLoaded: false,
};

/* ---------------- api ---------------- */
async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  let data = null;
  try { data = await r.json(); } catch {}
  if (!r.ok) throw new Error((data && data.detail) || `HTTP ${r.status}`);
  return data;
}
const post = (p, body) => api(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : "{}" });

function toast(msg, kind = "") {
  const t = document.createElement("div");
  t.className = `toast ${kind}`;
  t.textContent = msg;
  $("#toasts").appendChild(t);
  setTimeout(() => { t.style.opacity = "0"; t.style.transition = ".3s"; setTimeout(() => t.remove(), 300); }, 3800);
}

// checkLabel (opsional): tampilkan kotak centang; hasil "Ya" menjadi { checked: true/false }
function confirmBox(title, text, yes = "Ya, lanjut", checkLabel = "") {
  return new Promise((res) => {
    $("#confirmTitle").textContent = title;
    $("#confirmText").textContent = text;
    $("#confirmYes").textContent = yes;
    $("#confirmCheckRow").classList.toggle("hidden", !checkLabel);
    $("#confirmCheck").checked = false;
    $("#confirmCheckLabel").textContent = checkLabel;
    $("#confirmModal").classList.remove("hidden");
    const done = (v) => { $("#confirmModal").classList.add("hidden"); $("#confirmYes").onclick = $("#confirmNo").onclick = null; res(v); };
    $("#confirmYes").onclick = () => done(checkLabel ? { checked: $("#confirmCheck").checked } : true);
    $("#confirmNo").onclick = () => done(false);
  });
}

/* ---------------- navigation ---------------- */
const TITLES = { generator: "Studio", accounts: "Akun", activity: "Aktivitas", tutorial: "Tutorial", settings: "Pengaturan" };
function go(page) {
  ui.page = page;
  $$(".nav-item").forEach((n) => n.classList.toggle("active", n.dataset.page === page));
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === `page-${page}`));
  $("#pageTitle").textContent = TITLES[page];
  if (page === "settings") loadSettings();
  if (ui.state) render(ui.state);
}
$$(".nav-item").forEach((n) => n.addEventListener("click", () => go(n.dataset.page)));

/* ---------------- composer ---------------- */
function renderModeMenu() {
  $("#modeMenu").innerHTML = Object.entries(MODES).map(([k, m]) => `
    <button type="button" class="mode-opt ${k === ui.mode ? "on" : ""}" data-mode="${k}">
      <span class="mode-ico">${ICONS[k]}</span><span><b>${m.name}</b><small>${m.desc}</small></span>
    </button>`).join("");
  $("#modeIco").innerHTML = ICONS[ui.mode];
  $("#modeName").textContent = MODES[ui.mode].name;
}
$("#modeBtn").addEventListener("click", (e) => { e.stopPropagation(); $("#modeMenu").classList.toggle("open"); });
document.addEventListener("click", () => $("#modeMenu").classList.remove("open"));
$("#modeMenu").addEventListener("click", (e) => {
  const b = e.target.closest("[data-mode]");
  if (!b) return;
  ui.mode = b.dataset.mode;
  ui.files = {};
  renderModeMenu(); renderSlots(); renderSummary();
});

$$(".seg").forEach((seg) => seg.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  $$("button", seg).forEach((x) => x.classList.toggle("on", x === b));
  ui[seg.dataset.name] = b.dataset.val;
  renderSummary();
}));

$$("[data-step]").forEach((b) => b.addEventListener("click", () => {
  ui.count = Math.max(1, Math.min(10, ui.count + Number(b.dataset.step)));
  $("#countVal").textContent = ui.count;
  renderSummary();
}));

const dur = $("#durRange");
function updDur() {
  const p = ((dur.value - dur.min) / (dur.max - dur.min)) * 100;
  dur.style.setProperty("--p", p + "%");
  $("#durVal").textContent = `${dur.value} detik`;
  $("#durVal").title = dur.value < 3 ? "Flow minimal 3 detik: video dibuat 3 detik lalu dipotong otomatis" : "";
  renderSummary();
}
dur.addEventListener("input", updDur);

$("#prompt").addEventListener("input", () => { $("#charCount").textContent = $("#prompt").value.length; renderSummary(); });
$("#batchChk").addEventListener("change", renderSummary);
$("#modelSel").addEventListener("change", renderSummary);

/* slots */
let pickSlot = 0;
function renderSlots() {
  const m = MODES[ui.mode];
  $("#attachBox").classList.toggle("hidden", !m.slots.length);
  $("#attachTitle").textContent = ui.mode === "frames" ? "Frame gambar" : "Bahan / referensi";
  $("#attachHint").textContent = ui.mode === "frames" ? "Pilih 1–2 gambar sekaligus (awal & akhir)." : "Pilih atau seret hingga 3 gambar sekaligus.";
  $("#attachCount").textContent = `${Object.keys(ui.files).length}/${m.slots.length}`;
  $("#slots").style.gridTemplateColumns = `repeat(${Math.max(m.slots.length, 1)},1fr)`;
  $("#slots").innerHTML = m.slots.map((label, i) => {
    const f = ui.files[i];
    if (f) {
      return `<div class="slot" data-slot="${i}"><img src="${URL.createObjectURL(f)}"><span class="tag">${label}</span><button type="button" class="rm" data-rm="${i}">✕</button></div>`;
    }
    return `<div class="slot" data-slot="${i}">
      <svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="2"/><path d="M21 16l-5-5-9 9"/></svg>
      <span>${label}${ui.mode === "frames" && i === 1 ? " (opsional)" : ""}</span></div>`;
  }).join("");
}
$("#slots").addEventListener("click", (e) => {
  const rm = e.target.closest("[data-rm]");
  if (rm) { e.stopPropagation(); delete ui.files[rm.dataset.rm]; renderSlots(); renderSummary(); return; }
  const s = e.target.closest("[data-slot]");
  if (!s) return;
  pickSlot = Number(s.dataset.slot);
  $("#fileInput").click();
});
// Isi beberapa gambar sekaligus: mulai dari slot yang diklik, lalu slot kosong berikutnya
function addFiles(files, startSlot = 0) {
  const n = MODES[ui.mode].slots.length;
  const imgs = [...files].filter((f) => /image\/(png|jpe?g|webp)/.test(f.type));
  if (!imgs.length) return;
  let slot = startSlot;
  for (const f of imgs) {
    if (ui.files[slot] && slot !== startSlot) {
      while (slot < n && ui.files[slot]) slot++;
    }
    if (slot >= n) {
      slot = 0;
      while (slot < n && ui.files[slot]) slot++;
    }
    if (slot >= n) break;
    ui.files[slot] = f;
    slot++;
  }
  const extra = imgs.length - n;
  if (extra > 0) toast(`Maksimal ${n} gambar; ${extra} gambar lainnya dilewati.`, "err");
  renderSlots(); renderSummary();
}
$("#fileInput").addEventListener("change", (e) => {
  addFiles(e.target.files, pickSlot);
  e.target.value = "";
});

/* impor project ZIP Story Creator (tombol atau tarik-lepas) */
$("#zipInput").addEventListener("change", (e) => {
  const f = e.target.files[0];
  e.target.value = "";
  if (f) importZip(f);
});
["dragover", "dragleave", "drop"].forEach((ev) => $("#zipDrop").addEventListener(ev, (e) => {
  e.preventDefault();
  $("#zipDrop").classList.toggle("drag", ev === "dragover");
  if (ev === "drop" && e.dataTransfer.files[0]) importZip(e.dataTransfer.files[0]);
}));
// ZIP dimuat ke panel dulu (belum dikerjakan). Kualitas dipilih di "Kualitas generate", lalu tombol Generate.
async function importZip(f) {
  if (!/\.zip$/i.test(f.name)) { toast("Pilih file .zip dari Story Creator.", "err"); return; }
  const btn = $("#zipBtn");
  const fd = new FormData();
  fd.append("file", f);
  btn.disabled = true;
  try {
    const p = await api("/api/imports?dry_run=true", { method: "POST", body: fd });
    if (p.existing_jobs) { toast(`Project “${p.title}” sudah diimpor (${p.existing_jobs} video). Hapus job lama dulu untuk mengimpor ulang.`, "err"); return; }
    ui.zip = { file: f, preview: p };
    setSeg("quality", p.quality);
    renderZip();
    toast(`ZIP “${p.title}” siap. Pilih 360p / 720p lalu tekan Generate.`, "ok");
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
  }
}
function setSeg(name, val) {
  const seg = $(`.seg[data-name="${name}"]`);
  const b = seg && $(`button[data-val="${val}"]`, seg);
  if (!b) return;
  $$("button", seg).forEach((x) => x.classList.toggle("on", x === b));
  ui[name] = val;
}
function renderZip() {
  const p = ui.zip?.preview;
  $("#zipDrop").classList.toggle("loaded", !!p);
  $("#zipClear").classList.toggle("hidden", !p);
  $("#zipBtn").textContent = p ? "Ganti ZIP" : "Upload ZIP";
  $("#composer").classList.toggle("zip-mode", !!p);
  // yang diambil dari ZIP diredupkan; hanya "Kualitas generate" dan tombol Generate yang dipakai
  [".mode-picker", ".prompt-box", "#attachBox", ...$$("#composer .opt").filter((o) => !$('.seg[data-name="quality"]', o)).map((o) => o)]
    .forEach((x) => (typeof x === "string" ? $$(x) : [x]).forEach((el) => el.classList.toggle("zip-off", !!p)));
  $("#zipText").innerHTML = p
    ? `<b>ZIP siap: ${esc(p.title)}</b><span>${p.videos} video · ${esc(p.aspect_ratio)} · ${p.duration} dtk · ${esc(p.model)} (dari ZIP). Pilih 360p / 720p di atas lalu tekan Generate.</span>`
    : `<b>Impor project Story Creator</b><span>Upload / tarik file ZIP ke sini, pilih 360p / 720p, lalu tekan Generate.</span>`;
  renderSummary();
}
["dragover", "dragleave", "drop"].forEach((ev) => $("#slots").addEventListener(ev, (e) => {
  const s = e.target.closest("[data-slot]");
  e.preventDefault();
  $$(".slot").forEach((x) => x.classList.remove("drag"));
  if (!s) return;
  if (ev === "dragover") s.classList.add("drag");
  if (ev === "drop" && e.dataTransfer.files.length) addFiles(e.dataTransfer.files, Number(s.dataset.slot));
}));

function promptCount() {
  const v = $("#prompt").value.trim();
  if (!v) return 0;
  return $("#batchChk").checked ? v.split("\n").filter((l) => l.trim()).length : 1;
}
function costPer() {
  const st = ui.state;
  if (!st) return 30;
  const model = $("#modelSel").value || st.config.default_model;
  const sec = Math.max(3, Number(dur.value)); // Flow minimal 3 dtk; 1–2 dtk dibuat 3 dtk lalu dipotong
  const learnedAll = st.costs || {};
  const learned = learnedAll[`${model}|${sec}|${ui.quality}`]
    ?? (ui.quality === "720p" ? learnedAll[`${model}|${sec}`] : undefined);
  if (learned != null) return learned;
  const rate = st.config.credit_rate?.[model]?.[ui.quality];
  if (rate) return Math.min(sec, 10) * rate[0] + Math.max(0, sec - 10) * rate[rate.length - 1];
  const c = st.config.credit_cost || {};
  return c[model] ?? st.config.default_credit_cost ?? 20;
}
function renderSummary() {
  const z = ui.zip?.preview;
  $(".gen-label").lastChild.textContent = z ? `Generate ${z.videos} scene` : "Generate";
  if (z) { $("#genCost").textContent = z.credits[ui.quality] ?? "?"; return; }
  const n = promptCount() * ui.count;
  const cost = costPer();
  $("#genCost").textContent = n > 1 ? `${cost} × ${n}` : cost;
  setT("#costLabel", `${cost} kredit / video`);
  if (!$("#summary")) return;
  $("#summary").innerHTML = [
    MODES[ui.mode].name, ui.orientation === "landscape" ? "16:9" : "9:16", `${ui.quality} generate`, `${ui.resolution} unduh`, `${dur.value}s`,
    $("#modelSel").value || "Model", n > 1 ? `${n} video` : "1 video",
  ].map((x) => `<span>${esc(x)}</span>`).join("");
}

$("#composer").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (ui.zip) return generateZip();
  const prompt = $("#prompt").value.trim();
  if (!prompt) { toast("Tulis prompt dulu ya.", "err"); $("#prompt").focus(); return; }
  if (ui.mode === "ingredients" && !Object.keys(ui.files).length) { toast("Mode Ingredients butuh minimal 1 gambar.", "err"); return; }
  if (ui.mode === "frames" && !ui.files[0]) { toast("Pilih gambar frame awal dulu.", "err"); return; }
  if (ui.state && !ui.state.profiles.length && !ui.state.config.demo_mode) {
    toast("Belum ada akun Flow. Tambahkan akun dulu.", "err"); openAdd(); return;
  }
  const fd = new FormData();
  fd.append("prompt", prompt);
  fd.append("mode", ui.mode);
  fd.append("orientation", ui.orientation);
  fd.append("resolution", ui.resolution);
  fd.append("quality", ui.quality);
  fd.append("duration", dur.value);
  fd.append("model", $("#modelSel").value);
  fd.append("batch", $("#batchChk").checked);
  fd.append("count", ui.count);
  Object.keys(ui.files).sort().forEach((k) => fd.append("images", ui.files[k]));
  const btn = $("#genBtn");
  btn.disabled = true;
  try {
    const r = await api("/api/jobs", { method: "POST", body: fd });
    toast(`${r.created.length} video masuk antrean.`, "ok");
    $("#prompt").value = ""; $("#charCount").textContent = "0";
    renderSummary();
    ui.filter = "all"; $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.filter === "all"));
    refresh();
  } catch (err) { if (/^LISENSI|^DIBLOKIR/.test(err.message)) { ui._licClosed = false; refresh(); } toast(err.message.replace(/^(LISENSI|DIBLOKIR):\s*/, ""), "err"); }
  finally { setTimeout(() => (btn.disabled = false), 400); }
});

async function generateZip() {
  const btn = $("#genBtn");
  const fd = new FormData();
  fd.append("file", ui.zip.file);
  btn.disabled = true;
  try {
    const r = await api(`/api/imports?quality=${encodeURIComponent(ui.quality)}`, { method: "POST", body: fd });
    toast(`${r.videos} video dari “${r.title}” masuk antrean (${r.quality}).`, "ok");
    ui.zip = null;
    renderZip();
    ui.filter = "all"; $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.filter === "all"));
    refresh();
  } catch (err) { toast(err.message, "err"); }
  finally { setTimeout(() => (btn.disabled = false), 400); }
}

/* ---------------- results ---------------- */
$("#filterTabs").addEventListener("click", (e) => {
  const t = e.target.closest(".tab");
  if (!t) return;
  ui.filter = t.dataset.filter;
  $$(".tab").forEach((x) => x.classList.toggle("active", x === t));
  ui.cardSig = {};
  renderResults(ui.state);
});

function fmtDur(sec) {
  sec = Math.max(0, Math.floor(sec));
  const m = Math.floor(sec / 60), s = sec % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}
function fmtTime(t) { return new Date(t * 1000).toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit" }); }

function statusInfo(j) {
  if (j.status === "queued") return ["b-queued", j.tried_profiles?.length ? "Menunggu akun" : "Antre"];
  if (RUN.includes(j.status)) return ["b-run", { opening: "Membuka", preparing: "Menyiapkan", generating: "Generating", downloading: "Mengunduh", checking: "Cek kredit" }[j.status]];
  if (j.status === "done") return ["b-done", j.demo ? "Selesai · demo" : "Selesai"];
  if (j.status === "cancelled") return ["b-cancelled", "Dibatalkan"];
  return ["b-failed", "Gagal"];
}

function cardHTML(j) {
  const [bc, bt] = statusInfo(j);
  const running = RUN.includes(j.status);
  const ratio = j.orientation === "portrait" ? "9:16" : "16:9";
  let media;
  if (j.status === "done" && j.video_file) {
    media = `<video src="/videos/${esc(j.video_file)}" controls preload="metadata" playsinline loop></video>
      <button class="expand-btn" title="Putar ukuran besar" data-job-act="expand" data-id="${j.id}">${ICONS.expand}</button>`;
  } else if (j.status === "done") {
    media = `<div class="ph"><div class="ph-icon" style="color:var(--green)">${ICONS.check}</div><div class="ph-step">Simulasi selesai</div><div class="ph-msg">Mode demo tidak membuat video sungguhan.</div></div>`;
  } else if (running) {
    media = `<div class="shimmer"></div><div class="ph"><div class="spinner"></div><div class="ph-step">${esc(j.step)}</div><div class="ph-time" data-elapsed="${j.started || j.created}">0:00</div></div>`;
  } else if (j.status === "queued") {
    media = `<div class="ph"><div class="ph-icon" style="color:var(--muted)">${ICONS.clock}</div><div class="ph-step">${esc(j.step || "Menunggu antrean")}</div><div class="ph-msg">Akan jalan otomatis saat ada akun yang bebas.</div></div>`;
  } else if (j.status === "cancelled") {
    media = `<div class="ph"><div class="ph-icon" style="color:var(--muted)">${ICONS.stop}</div><div class="ph-step">Dibatalkan</div></div>`;
  } else {
    media = `<div class="ph"><div class="ph-icon" style="color:var(--red)">${ICONS.x}</div><div class="ph-step">Gagal di: ${esc(j.step)}</div></div>`;
  }

  const done = new Set(j.steps_done || []);
  const curIdx = STEP_KEYS.findIndex((k) => !done.has(k));
  const bars = STEP_KEYS.map((k, i) => {
    let c = done.has(k) || j.status === "done" ? "ok" : "";
    if (running && i === curIdx) c = "now";
    if (j.status === "failed" && i === curIdx) c = "err";
    return `<i class="${c}"></i>`;
  }).join("");

  const meta = [
    j.project_title ? `${j.project_title}${j.scene_id ? ` · ${j.scene_id}` : ""}` : null,
    MODES[j.mode]?.name.replace(" to Video", ""), ratio, `${j.duration}s`, j.quality && j.quality !== "720p" ? `${j.quality} gen` : null, (j.resolution_got || (j.quality === "360p" ? "360p" : j.resolution)).toUpperCase().replace("P", "p"), j.model_used || j.model, j.cost ? `${j.cost} kredit` : null,
  ].filter(Boolean).map((x) => `<span>${esc(x)}</span>`).join("")
    + (j.profile_name ? `<span class="acc-chip">● ${esc(j.profile_name)}</span>` : "")
    + (j.credits_after != null ? `<span>sisa ${j.credits_after}</span>` : "");

  let actions = "";
  if (j.status === "done" && j.video_file) {
    actions += `<button class="dl-btn" title="Simpan ke folder Downloads" data-job-act="download" data-id="${j.id}">${ICONS.dl}Unduh</button>`;
    actions += `<button class="icon-btn" title="Buka di folder" data-job-act="reveal" data-id="${j.id}">${ICONS.folder}</button>`;
  }
  const madeInFlow = j.status === "failed" && (j.steps_done || []).includes("generate") && j.profile_id;
  if (madeInFlow) actions += `<button class="dl-btn" title="Video sudah jadi di Flow: unduh lagi tanpa generate (tanpa kredit)" data-job-act="redownload" data-id="${j.id}">${ICONS.dl}Unduh ulang</button>`;
  if (["failed", "cancelled", "done"].includes(j.status)) actions += `<button class="icon-btn" title="Generate ulang (memakai kredit lagi)" data-job-act="retry" data-id="${j.id}">${ICONS.retry}</button>`;
  actions += `<button class="icon-btn" title="Salin prompt" data-job-act="copy" data-id="${j.id}">${ICONS.copy}</button>`;
  if (running || j.status === "queued") actions += `<button class="icon-btn danger" title="Batalkan" data-job-act="cancel" data-id="${j.id}">${ICONS.stop}</button>`;
  else actions += `<button class="icon-btn danger" title="Hapus" data-job-act="delete" data-id="${j.id}">${ICONS.trash}</button>`;

  const err = j.status === "failed" && j.error
    ? `<div class="err-box" title="${esc(j.error)}">${esc(j.error.split("\n")[0])}${j.screenshot ? ` · <a href="/screenshots/${esc(j.screenshot)}" target="_blank">lihat screenshot</a>` : ""}</div>` : "";

  return `
    <div class="media ${j.status === "done" && j.video_file ? (j.orientation === "portrait" ? "portrait" : "landscape") : ""}"><span class="badge ${bc}">${bt}</span>${j.slot && running ? `<span class="slot-tag">Chrome #${j.slot}</span>` : ""}${media}</div>
    <div class="steps">${bars}</div>
    <div class="card-body">
      <div class="card-prompt" title="${esc(j.prompt)}">${esc(j.prompt)}</div>
      <div class="meta">${meta}</div>
      ${err}
      <div class="card-foot"><span class="card-time">${fmtTime(j.created)}${j.finished && j.started ? ` · ${fmtDur(j.finished - j.started)}` : ""}</span><div class="card-actions">${actions}</div></div>
    </div>`;
}

function openVideo(file, caption) {
  $$(".card video").forEach((v) => v.pause());
  const el = document.createElement("div");
  el.className = "player";
  el.innerHTML = `<button class="player-close" title="Tutup">✕</button>
    <video src="/videos/${esc(file)}" controls autoplay playsinline loop></video>
    <div class="player-caption">${esc(caption || "")}</div>`;
  const close = () => { el.querySelector("video").pause(); el.remove(); document.removeEventListener("keydown", onKey); };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  el.addEventListener("click", (e) => { if (e.target === el || e.target.closest(".player-close")) close(); });
  document.addEventListener("keydown", onKey);
  document.body.appendChild(el);
}

function openPlayer(j) {
  openVideo(j.video_file, j.prompt.split("\n")[0]);
}

function matchFilter(j) {
  if (ui.filter === "active") return j.status === "queued" || RUN.includes(j.status);
  if (ui.filter === "done") return j.status === "done";
  if (ui.filter === "failed") return j.status === "failed" || j.status === "cancelled";
  return true;
}

function renderMerges(st) {
  const box = $("#mergeList");
  if (!box) return;
  const merges = st.merges || [];
  box.classList.toggle("hidden", merges.length === 0);
  box.innerHTML = merges.map((m) => {
    let actions = "";
    if (m.status === "running") {
      actions = `<div class="spinner"></div><span class="merge-status">Menggabungkan…</span>`;
    } else if (m.status === "failed") {
      actions = `<span class="merge-status" title="${esc(m.error || "")}">Gagal menggabungkan</span>`;
    } else {
      actions = `<button class="icon-btn" title="Putar gabungan" data-merge-act="play" data-id="${m.id}">${ICONS.expand}</button>
        <button class="dl-btn" title="Simpan ke folder Downloads" data-merge-act="download" data-id="${m.id}">${ICONS.dl}Unduh</button>
        <button class="icon-btn danger" title="Hapus gabungan" data-merge-act="delete" data-id="${m.id}">${ICONS.trash}</button>`;
    }
    const info = m.status === "running" ? "Menyiapkan file…"
      : `${m.scenes || 0} scene${m.duration ? ` · ${fmtDur(m.duration)}` : ""}${m.size ? ` · ${(m.size / 1024 / 1024).toFixed(0)} MB` : ""}`;
    return `<div class="merge-card ${m.status}">
      <div class="merge-info"><span class="eyebrow">VIDEO GABUNGAN</span><b>${esc(m.title || m.project_id)}</b><span class="muted">${esc(info)}</span></div>
      <div class="merge-actions">${actions}</div>
    </div>`;
  }).join("");
}

$("#mergeList").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-merge-act]");
  if (!b) return;
  const m = (ui.state?.merges || []).find((x) => x.id === b.dataset.id);
  if (!m) return;
  if (b.dataset.mergeAct === "play") { if (m.file) openVideo(m.file, m.title || "Video gabungan"); return; }
  if (b.dataset.mergeAct === "download") {
    try { const r = await post(`/api/merges/${m.id}/download`); toast(`Tersimpan di Downloads: ${r.name}`, "ok"); }
    catch (err) { toast(err.message, "err"); }
    return;
  }
  if (b.dataset.mergeAct === "delete") {
    if (!(await confirmBox("Hapus video gabungan?", "File gabungan dihapus dari folder video. Video scene tetap aman.", "Hapus"))) return;
    try { await api(`/api/merges/${m.id}`, { method: "DELETE" }); toast("Gabungan dihapus."); refresh(); }
    catch (err) { toast(err.message, "err"); }
  }
});

function renderResults(st) {
  const box = $("#results");
  const rank = (j) => (RUN.includes(j.status) ? 0 : j.status === "queued" ? 1 : 2);
  const sceneNo = (j) => j.scene_order ?? (String(j.scene_id || "").match(/\d+/) ? +String(j.scene_id).match(/\d+/)[0] : null);
  const jobs = st.jobs.filter(matchFilter).sort((a, b) => {
    if (rank(a) !== rank(b)) return rank(a) - rank(b);
    if (rank(a) === 1) return a.created - b.created;           // antrean: terlama dulu
    // scene dari project ZIP yang sama → urut sesuai nomor; sisanya terbaru dulu
    if (a.project_id && a.project_id === b.project_id && sceneNo(a) != null && sceneNo(b) != null) return sceneNo(a) - sceneNo(b);
    return b.created - a.created;
  });
  $("#emptyState").classList.toggle("hidden", jobs.length > 0 || (st.merges || []).length > 0);
  const ids = new Set(jobs.map((j) => j.id));
  $$(".card", box).forEach((c) => { if (!ids.has(c.dataset.id)) { c.remove(); delete ui.cardSig[c.dataset.id]; } });
  jobs.forEach((j, i) => {
    const sig = [j.status, j.step, (j.steps_done || []).length, j.video_file, j.profile_name, j.error, j.credits_after, j.slot].join("|");
    let el = box.querySelector(`.card[data-id="${j.id}"]`);
    if (!el) {
      el = document.createElement("div");
      el.className = "card";
      el.dataset.id = j.id;
    }
    if (ui.cardSig[j.id] !== sig) {
      el.innerHTML = cardHTML(j);
      el.classList.toggle("running", RUN.includes(j.status));
      ui.cardSig[j.id] = sig;
    }
    if (box.children[i] !== el) box.insertBefore(el, box.children[i] || null);
  });
  tickElapsed();
}
function tickElapsed() {
  const now = Date.now() / 1000;
  $$("[data-elapsed]").forEach((e) => (e.textContent = fmtDur(now - Number(e.dataset.elapsed))));
}
setInterval(tickElapsed, 1000);

$("#results").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-job-act]");
  if (!b) return;
  const id = b.dataset.id, act = b.dataset.jobAct;
  const job = ui.state.jobs.find((j) => j.id === id);
  try {
    if (act === "copy") { await navigator.clipboard.writeText(job.prompt); toast("Prompt disalin."); return; }
    if (act === "expand") { openPlayer(job); return; }
    if (act === "cancel") { await post(`/api/jobs/${id}/cancel`); toast("Membatalkan…"); }
    if (act === "redownload") { await post(`/api/jobs/${id}/redownload`); toast("Unduh ulang dari Flow dimulai (tanpa kredit).", "ok"); }
    if (act === "retry") { await post(`/api/jobs/${id}/retry`); toast("Masuk antrean lagi.", "ok"); }
    if (act === "reveal") { await post(`/api/jobs/${id}/reveal`); }
    if (act === "download") { const r = await post(`/api/jobs/${id}/download`); toast(`Tersimpan di Downloads: ${r.name}`, "ok"); return; }
    if (act === "delete") { await api(`/api/jobs/${id}`, { method: "DELETE" }); }
    refresh();
  } catch (err) { toast(err.message, "err"); }
});

/* ---------------- accounts ---------------- */
function accStatus(p, cost) {
  const out = [];
  if (p.in_use) out.push(["p-gold", "Sedang dipakai"]);
  if (p.login_open) out.push(["p-blue", "Menunggu login… (terdeteksi otomatis)"]);
  if (p.status === "checking") out.push(["p-blue", "Mengecek…"]);
  if (!p.enabled) out.push(["p-mute", "Nonaktif"]);
  else if (p.logged_in === false) out.push(["p-bad", "Belum login"]);
  else if (p.depleted) out.push(["p-bad", "Kredit habis"]);
  else if ((p.cooldown_until || 0) * 1000 > Date.now())
    out.push(["p-warn", `Istirahat sampai ${new Date(p.cooldown_until * 1000).toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit" })}`]);
  else if (p.credits == null) out.push(["p-warn", "Kredit belum dicek"]);
  else out.push(["p-ok", "Siap"]);
  return out.map(([c, t]) => `<span class="pill ${c}">${t}</span>`).join("");
}
function resetLabel(at) {
  if (at) {
    const d = new Date(at * 1000);
    return d.toLocaleString("id-ID", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  }
  const t = ui.state?.totals?.next_reset;
  if (!t) return "jam 01:00";
  const d = new Date(t * 1000);
  return `jam ${d.toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit" })}`;
}
function ago(t) {
  if (!t) return "belum pernah";
  const s = Date.now() / 1000 - t;
  if (s < 60) return "baru saja";
  if (s < 3600) return `${Math.floor(s / 60)} mnt lalu`;
  if (s < 86400) return `${Math.floor(s / 3600)} jam lalu`;
  return `${Math.floor(s / 86400)} hari lalu`;
}
function renderAccounts(st) {
  const cost = st.totals.cost;
  const list = $("#accList");
  if (document.activeElement && document.activeElement.closest("#accList input")) return; // jangan ganggu saat mengetik
  $("#accEmpty").classList.toggle("hidden", st.profiles.length > 0);
  list.innerHTML = st.profiles.map((p, i) => `
    <div class="acc ${p.enabled ? "" : "off"} ${p.in_use ? "inuse" : ""}" data-pid="${p.id}">
      <div class="acc-num">${i + 1}</div>
      <div class="acc-name"><input value="${esc(p.name)}" data-rename="${p.id}">${p.email
        ? `<div class="acc-email" title="${esc(p.google_name ? `${p.google_name} · ${p.email}` : p.email)}">${ICONS.mail}<span>${esc(p.email)}</span></div>`
        : `<div class="acc-email muted">${ICONS.mail}<span>Email terbaca setelah cek kredit</span></div>`}<div class="acc-status">${accStatus(p, cost)}</div></div>
      <div class="acc-credit"><b>${p.credits ?? "—"}</b><small>kredit · ≈ ${p.credits != null ? Math.floor(p.credits / cost) : "?"} video</small></div>
      <div class="acc-meta"><b>${p.videos_made || 0} video</b><small>dicek ${ago(p.last_checked)}</small>${p.reset_daily || p.reset_at ? `<span class="acc-reset">${ICONS.clock}${p.reset_daily ? `Kredit diperbarui setiap hari pukul ${esc(p.reset_daily)}` : `Kredit direset ${resetLabel(p.reset_at)}`}</span>` : ""}</div>
      <div class="acc-actions">
        ${p.login_open
          ? `<button class="btn btn-primary" data-acc="login-done" data-id="${p.id}">${ICONS.check}Selesai login</button>`
          : `<button class="btn btn-ghost" data-acc="login" data-id="${p.id}" ${p.in_use ? "disabled" : ""}>${ICONS.login}Login</button>`}
        <button class="icon-btn" title="Cek kredit" data-acc="check" data-id="${p.id}">${ICONS.refresh}</button>
        <button class="icon-btn" title="${p.enabled ? "Nonaktifkan" : "Aktifkan"}" data-acc="toggle" data-id="${p.id}" style="${p.enabled ? "color:var(--green)" : ""}">${ICONS.power}</button>
        <button class="icon-btn" title="Naikkan urutan" data-acc="up" data-id="${p.id}">${ICONS.up}</button>
        <button class="icon-btn" title="Turunkan urutan" data-acc="down" data-id="${p.id}">${ICONS.down}</button>
        <button class="icon-btn danger" title="Hapus akun" data-acc="delete" data-id="${p.id}">${ICONS.trash}</button>
      </div>
    </div>`).join("");
}
$("#accList").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-acc]");
  if (!b) return;
  const id = b.dataset.id, act = b.dataset.acc;
  const p = ui.state.profiles.find((x) => x.id === id);
  try {
    if (act === "login") { await post(`/api/profiles/${id}/login`); toast("Chrome dibuka. Setelah login, klik 'Selesai login'.", "ok"); }
    if (act === "login-done") { await post(`/api/profiles/${id}/login-done`); toast(`Menutup Chrome & mengecek ${p.name}…`, "ok"); }
    if (act === "check") { await post(`/api/profiles/${id}/check`); toast(`Mengecek kredit ${p.name}…`); }
    if (act === "toggle") { await api(`/api/profiles/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: !p.enabled }) }); }
    if (act === "up" || act === "down") { await post(`/api/profiles/${id}/move/${act}`); }
    if (act === "delete") {
      const ans = await confirmBox("Hapus akun?",
        `Akun "${p.name}"${p.email ? ` (${p.email})` : ""} dihapus dari daftar Kolak Durian, beserta data login-nya di PC ini. Untuk memakai akun ini lagi harus tambah akun & login ulang. Akun Google-nya sendiri tidak terhapus.`,
        "Hapus");
      if (!ans) return;
      const r = await api(`/api/profiles/${id}`, { method: "DELETE" });
      toast(r.message || "Akun dihapus.", r.purge_failed ? "err" : "ok");
    }
    refresh();
  } catch (err) { toast(err.message, "err"); }
});
$("#accList").addEventListener("change", async (e) => {
  const inp = e.target.closest("[data-rename]");
  if (!inp) return;
  await api(`/api/profiles/${inp.dataset.rename}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: inp.value.trim() || "Akun" }) });
  inp.blur();
  toast("Nama akun disimpan.", "ok");
  refresh();
});
$("#accList").addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.matches("[data-rename]")) e.target.blur(); });

function openAdd() {
  $("#accName").value = "";
  $("#addModal").classList.remove("hidden");
  setTimeout(() => $("#accName").focus(), 50);
}

/* ---------------- global actions ---------------- */
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-action]");
  if (!b) return;
  const a = b.dataset.action;
  try {
    if (a === "merge-videos") {
      const done = (ui.state?.jobs || []).filter((j) => j.status === "done" && j.project_id);
      if (!done.length) { toast("Belum ada video selesai untuk digabung.", "err"); return; }
      const groups = {};
      done.forEach((j) => {
        const g = groups[j.project_id] || (groups[j.project_id] = { id: j.project_id, title: j.project_title || j.project_id, finished: 0 });
        g.finished = Math.max(g.finished, j.finished || j.created || 0);
      });
      const project = Object.values(groups).sort((x, y) => y.finished - x.finished)[0];
      const r = await post("/api/merge", { project_id: project.id });
      toast(r.reused ? `Gabungan “${r.title}” sudah siap.` : `Menggabungkan ${r.scenes} scene “${r.title}”…`, "ok");
      refresh();
      return;
    }
    if (a === "add-account") openAdd();
    if (a === "upload-zip") $("#zipInput").click();
    if (a === "close-modal") $("#addModal").classList.add("hidden");
    if (a === "confirm-add") {
      const name = $("#accName").value.trim();
      $("#addModal").classList.add("hidden");
      await post("/api/profiles", { name, login: true });
      toast("Chrome dibuka. Login akun Google-mu, sisanya otomatis.", "ok");
      go("accounts");
    }
    if (a === "import-old") {
      const c = await api("/api/import-old");
      if (!c.candidates.length) { toast("Kontools lama tidak ditemukan di Downloads, Desktop, atau Documents.", "err"); return; }
      const src = c.candidates[0];
      if (!(await confirmBox("Impor dari Kontools lama?", `${src.accounts} akun akan dibawa dari ${src.path}. Data di versi ini akan ditimpa, lalu Kolak Durian dimulai ulang.`, "Impor"))) return;
      const r = await post("/api/import-old", { path: src.path });
      toast(`${r.accounts} akun diimpor. Kolak Durian dimulai ulang…`, "ok");
      return;
    }
    if (a === "check-all") { await post("/api/profiles/check-all"); toast("Mengecek kredit semua akun…"); }
    if (a === "reset-depleted") { await post("/api/profiles/reset-depleted"); toast("Status 'habis' & 'istirahat' direset — semua akun bisa dipakai lagi.", "ok"); }
    if (a === "open-folder") await post("/api/open-videos-folder");
    if (a === "fullscreen") toggleFullscreen();
    if (a === "zip-clear") { ui.zip = null; renderZip(); }
    if (a === "cancel-all") {
      if (!(await confirmBox("Batalkan semua?", "Semua video yang antre dan sedang berjalan akan dibatalkan.", "Batalkan semua"))) return;
      await post("/api/jobs/cancel-all"); toast("Semua dibatalkan.");
    }
    if (a === "delete-all") {
      if (!(await confirmBox("Bersihkan semua?", "Kartu hasil (selesai/gagal/dibatalkan), gambar ZIP & screenshot lama, cache semua akun, dan folder akun yang sudah dihapus akan dikosongkan. Login akun, video di Downloads, dan video yang masih antre/berjalan tetap aman.", "Bersihkan"))) return;
      toast("Membersihkan…");
      const r = await post("/api/jobs/delete-all");
      const mb = (r && r.freed) ? r.freed / 1048576 : 0;
      const size = mb >= 1024 ? (mb / 1024).toFixed(1) + " GB" : Math.round(mb) + " MB";
      toast(`Bersih. ${size} dilepas` + (r && r.skipped_profiles ? ` (${r.skipped_profiles} akun sedang dipakai dilewati)` : "") + ".", "ok");
    }
    if (a === "quit") {
      const busy = ui.state && (ui.state.worker.busy || ui.state.worker.queued);
      if (!(await confirmBox("Keluar aplikasi?", busy ? "Masih ada video yang diproses/antre. Keluar sekarang akan menghentikannya." : "Aplikasi akan ditutup.", "Keluar"))) return;
      await post("/api/quit");
      document.body.innerHTML = '<div style="display:grid;place-items:center;height:100vh;color:#888;font-family:sans-serif">Aplikasi ditutup. Jendela ini boleh ditutup.</div>';
      setTimeout(() => window.close(), 600);
    }
    refresh();
  } catch (err) { toast(err.message, "err"); }
});
$("#accName").addEventListener("keydown", (e) => { if (e.key === "Enter") $('[data-action="confirm-add"]').click(); });

/* ---------------- activity ---------------- */
function renderLogs(st) {
  const logs = [...st.logs].reverse();
  $("#logList").innerHTML = logs.length ? logs.map((l) => `
    <div class="log-row"><time>${new Date(l.t * 1000).toLocaleTimeString("id-ID")}</time>
    <span class="lv lv-${l.level}">${l.level}</span><span class="log-prof">${esc(l.profile || "")}</span><span>${esc(l.msg)}</span></div>`).join("")
    : '<div class="log-empty">Belum ada aktivitas.</div>';
}

/* ---------------- settings ---------------- */
async function loadSettings() {
  const s = await api("/api/settings");
  const f = $("#settingsForm");
  for (const [k, v] of Object.entries(s)) {
    const el = f.elements[k];
    if (!el) continue;
    if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? "";
  }
}
$("#settingsForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, body = {};
  [...f.elements].forEach((el) => {
    if (!el.name) return;
    body[el.name] = el.type === "checkbox" ? el.checked : el.type === "number" ? Number(el.value) : el.value;
  });
  body.default_duration_sec = Math.min(15, Math.max(1, body.default_duration_sec || 10));
  body.max_parallel = Math.min(6, Math.max(1, body.max_parallel || 1));
  // pastikan model default ada di daftar & punya biaya
  const cur = ui.state.config;
  const models = [...new Set([body.default_model, ...(cur.models || [])])].filter(Boolean);
  body.models = models;
  body.credit_cost = { ...(cur.credit_cost || {}), [body.default_model]: body.default_credit_cost };
  try { await api("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); toast("Pengaturan disimpan.", "ok"); ui.modelsKey = null; refresh(); }
  catch (err) { toast(err.message, "err"); }
});

/* ---------------- render all ---------------- */
function render(st) {
  // Muat ulang otomatis kalau Kolak Durian diperbarui (versi server berubah)
  if (st.version) {
    if (ui.version && ui.version !== st.version) { location.reload(); return; }
    ui.version = st.version;
    setT("#appVer", `v${st.version}`);
  }
  ui.state = st;
  renderLicense(st.license || {});
  const c = st.config, w = st.worker, t = st.totals;
  $("#brandName").textContent = c.app_name || "Kolak Durian";
  $("#demoPill").classList.toggle("hidden", !c.demo_mode);

  // model list
  const key = (c.models || []).join("|") + c.default_model;
  if (ui.modelsKey !== key) {
    const models = [...new Set([c.default_model, ...(c.models || [])])];
    $("#modelSel").innerHTML = models.map((m) => `<option ${m === c.default_model ? "selected" : ""}>${esc(m)}</option>`).join("");
    if (!ui.modelsKey) { dur.max = c.max_duration_sec || 15; dur.value = Math.min(c.default_duration_sec || 10, dur.max); updDur(); }
    ui.modelsKey = key;
  }

  const running = w.running.length;
  const jobs = st.jobs;
  const done = jobs.filter((j) => j.status === "done").length;
  const failed = jobs.filter((j) => j.status === "failed" || j.status === "cancelled").length;
  const active = jobs.filter((j) => j.status === "queued" || RUN.includes(j.status)).length;
  const ready = st.profiles.filter((p) => p.enabled && !p.depleted && p.logged_in !== false && !((p.cooldown_until || 0) * 1000 > Date.now()) && (p.credits == null || p.credits >= t.cost)).length;

  $("#chipRunning").textContent = `${running}/${w.max_parallel}`;
  $("#liveDot").classList.toggle("on", running > 0);
  $("#navRunDot").classList.toggle("on", running > 0);
  $("#chipQueue").textContent = w.queued;
  $("#chipCredits").textContent = t.credits ?? "—";
  setT("#chipDone", done);
  setT("#chipReady", ready);
  $("#noteParallel").textContent = w.max_parallel;
  $("#navAccCount").textContent = st.profiles.length;

  setT("#stRunning", running);
  setT("#stRunningSub", `dari maks. ${w.max_parallel} Chrome`);
  setT("#stQueue", w.queued);
  setT("#stDone", done);
  setT("#stReady", ready);
  setT("#stReadySub", `dari ${st.profiles.length} akun`);
  $("#cntAll").textContent = jobs.length;
  $("#cntActive").textContent = active;
  $("#cntDone").textContent = done;
  $("#cntFailed").textContent = failed;

  setT("#ccValue", t.credits ?? "—");
  setT("#ccSub", st.profiles.length ? (t.videos_left != null ? `≈ ${t.videos_left} video lagi dari ${st.profiles.length} akun` : `${st.profiles.length} akun · kredit belum dicek`) : "Belum ada akun Flow");
  const maxC = Math.max(1, ...st.profiles.map((p) => p.credits || 0)) * Math.max(1, st.profiles.length);
  if ($("#ccBar")) $("#ccBar").style.width = t.credits ? Math.min(100, (t.credits / maxC) * 100) + "%" : "0%";
  setT("#ccActive", t.active_profile ? `Akun berikutnya: ${t.active_profile}` : `Tidak ada akun siap · reset ${resetLabel()}`);

  renderSummary();
  renderMerges(st);
  if (ui.page === "generator") renderResults(st);
  if (ui.page === "accounts") renderAccounts(st);
  if (ui.page === "activity") renderLogs(st);
}

let failCount = 0;
async function refresh() {
  try {
    const st = await api("/api/state");
    failCount = 0;
    render(st);
  } catch {
    if (++failCount === 3) toast("Tidak tersambung ke aplikasi. Jalankan ulang dari ikon di Desktop.", "err");
  }
}

renderModeMenu();
renderSlots();
updDur();
refresh();
setInterval(refresh, 1500);

/* layar penuh: tombol di bar atas atau F11 */
function toggleFullscreen() {
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  else document.documentElement.requestFullscreen().catch(() => toast("Layar penuh tidak bisa dibuka di jendela ini.", "err"));
}
document.addEventListener("keydown", (e) => {
  if (e.key === "F11") { e.preventDefault(); toggleFullscreen(); }
});
document.addEventListener("fullscreenchange", () => {
  const b = $("#fsBtn");
  if (b) b.title = document.fullscreenElement ? "Keluar layar penuh (F11 / Esc)" : "Layar penuh (F11)";
});


/* ---------------- lisensi & update ---------------- */
function renderLicense(L) {
  // blokir kalau dihentikan pemilik
  const blocked = L.allowed === false && L.reason === "terminated";
  $("#blockOverlay").classList.toggle("hidden", !blocked);
  if (blocked) { $("#blockTitle").textContent = "Akses dihentikan"; $("#blockMsg").textContent = "Akses Kolak Durian di komputer ini dihentikan oleh pemilik."; }
  // minta lisensi
  const needLic = L.allowed === false && L.reason === "license_required";
  if (needLic && !ui._licClosed) $("#licenseModal").classList.remove("hidden");
  if (!needLic) $("#licenseModal").classList.add("hidden");
  // lisensi masih diminta / akses diblokir → tanya server lagi tiap 15 dtk,
  // supaya kalau pemilik mematikan lisensi, popup langsung hilang tanpa menunggu cek rutin 5 menit
  if ((needLic || blocked) && Date.now() - (ui._licCheckedAt || 0) > 15000) {
    ui._licCheckedAt = Date.now();
    api("/api/license?refresh=true").then(() => refresh()).catch(() => {});
  }
  renderUpdate(L);
}

/* popup update: muncul sekali saat aplikasi dibuka; selama mengunduh/memasang tetap tampil dengan progres */
function fmtMB(b) { return (b / 1048576).toFixed(1); }
function renderUpdate(L) {
  const up = L.update, P = L.progress || {};
  const working = P.state === "downloading" || P.state === "installing";
  const modal = $("#updateModal");
  if (!working && (!up || !up.url || ui._updateShown)) {
    if (!ui._updateOpen) modal.classList.add("hidden");
    return;
  }
  if (!ui._updateShown) {           // pertama kali sejak aplikasi dibuka
    ui._updateShown = true; ui._updateOpen = true;
    $("#updateVer").textContent = up && up.version ? "v" + up.version : "";
    $("#updateNote").textContent = (up && up.changelog) || "Versi baru Kolak Durian siap dipasang.";
  }
  if (!ui._updateOpen && !working) return;
  modal.classList.remove("hidden");
  const prog = $("#updateProgress"), bar = $("#updateBar"), stat = $("#updateStatus");
  $("#updateErr").textContent = P.state === "error" ? "Update gagal: " + (P.error || "") : "";
  $("#updateNow").disabled = working;
  $("#updateLater").disabled = working;
  prog.classList.toggle("hidden", !working);
  if (P.state === "downloading") {
    const pct = P.total ? Math.min(100, Math.round(P.done / P.total * 100)) : null;
    bar.parentElement.classList.toggle("indeterminate", pct === null);
    bar.style.width = pct === null ? "" : pct + "%";
    stat.textContent = pct === null ? `Mengunduh… ${fmtMB(P.done)} MB`
                                    : `Mengunduh… ${pct}% (${fmtMB(P.done)} / ${fmtMB(P.total)} MB)`;
  } else if (P.state === "installing") {
    bar.parentElement.classList.remove("indeterminate");
    bar.style.width = "100%";
    stat.textContent = "Memasang… Kolak Durian akan menutup lalu terbuka lagi otomatis dengan versi baru.";
  }
}

$("#licenseSubmit")?.addEventListener("click", async () => {
  const key = $("#licenseInput").value.trim();
  $("#licenseErr").textContent = "";
  try {
    const fd = new FormData(); fd.append("key", key);
    await api("/api/license/activate", { method: "POST", body: fd });
    $("#licenseModal").classList.add("hidden");
    toast("Lisensi aktif.", "ok"); refresh();
  } catch (e) { $("#licenseErr").textContent = e.message; }
});
$("#updateLater")?.addEventListener("click", () => { ui._updateOpen = false; $("#updateModal").classList.add("hidden"); });
$("#updateNow")?.addEventListener("click", async () => {
  $("#updateNow").disabled = true; $("#updateLater").disabled = true; $("#updateErr").textContent = "";
  try { await api("/api/update/install", { method: "POST" }); refresh(); }
  catch (e) { $("#updateErr").textContent = e.message; $("#updateNow").disabled = false; $("#updateLater").disabled = false; }
});
