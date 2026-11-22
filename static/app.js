/* Kolak Durian – front-end */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const setT = (sel, v) => {
  const element = document.querySelector(sel);
  if (element && element.textContent !== String(v)) element.textContent = v;
};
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
  text: { name: "Teks ke video", label: "Teks", desc: "Video dari prompt teks.", slots: [] },
  frames: { name: "Frame ke video", label: "Frame", desc: "Pilih gambar awal dan, jika perlu, gambar akhir.", slots: ["Frame awal", "Frame akhir"] },
  ingredients: { name: "Referensi ke video", label: "Referensi", desc: "Gunakan hingga tiga gambar karakter, objek, atau gaya.", slots: ["Bahan 1", "Bahan 2", "Bahan 3"] },
};
const STEP_KEYS = ["open", "credits_before", "project", "mode", "prompt", "generate", "download", "credits_after"];
const RUN = ["opening", "preparing", "generating", "downloading", "checking"];

const ui = {
  mode: "text", orientation: "landscape", resolution: "720p", quality: "720p", count: 1,
  files: {}, // slot index -> File
  filter: "all", page: "generator", state: null, cardSig: {}, previews: [],
};

/* ---------------- api ---------------- */
async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  let data = null;
  try { data = await r.json(); } catch {}
  if (!r.ok) {
    const error = new Error((data && data.detail) || `HTTP ${r.status}`);
    error.status = r.status;
    throw error;
  }
  return data;
}
const post = (p, body) => api(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : "{}" });
const put = (p, body) => api(p, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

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
const TITLES = { generator: "Studio video", editor: "Editor Video", accounts: "Kelola akun", activity: "Aktivitas", tutorial: "Panduan penggunaan", settings: "Pengaturan" };
function go(page) {
  const previousPage = ui.page;
  ui.page = page;
  $$(".nav-item").forEach((n) => {
    const active = n.dataset.page === page;
    n.classList.toggle("active", active);
    if (active) n.setAttribute("aria-current", "page");
    else n.removeAttribute("aria-current");
  });
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === `page-${page}`));
  $("#pageTitle").textContent = TITLES[page];
  if (page === "settings") {
    loadSettings().catch((err) => toast(err.message, "err"));
  }
  if (previousPage !== page) window.dispatchEvent(new CustomEvent("kd-page-change", { detail: page }));
  if (ui.state?.jobs) render(ui.state);
  if (previousPage !== page && (previousPage === "editor" || page === "editor")) refresh();
}
$$(".nav-item").forEach((n) => n.addEventListener("click", () => go(n.dataset.page)));

/* ---------------- composer ---------------- */
function renderModeMenu() {
  $("#modeMenu").innerHTML = Object.entries(MODES).map(([k, m]) => `
    <button type="button" class="mode-opt ${k === ui.mode ? "on" : ""}" data-mode="${k}" aria-pressed="${k === ui.mode}">
      <span class="mode-ico">${ICONS[k]}</span><span><b>${m.name}</b><small>${m.desc}</small></span>
    </button>`).join("");
  $("#modeIco").innerHTML = ICONS[ui.mode];
  $("#modeName").textContent = MODES[ui.mode].name;
}
function showModeMenu(open) {
  $("#modeMenu").classList.toggle("open", open);
  $("#modeBtn").setAttribute("aria-expanded", String(open));
}
$("#modeBtn").addEventListener("click", (e) => {
  e.stopPropagation();
  showModeMenu(!$("#modeMenu").classList.contains("open"));
});
document.addEventListener("click", (e) => { if (!e.target.closest(".mode-picker")) showModeMenu(false); });
$(".mode-picker").addEventListener("keydown", (e) => {
  if (e.key === "Escape" && $("#modeMenu").classList.contains("open")) {
    showModeMenu(false);
    $("#modeBtn").focus();
  }
});
$("#modeMenu").addEventListener("click", (e) => {
  const b = e.target.closest("[data-mode]");
  if (!b) return;
  if (ui.mode !== b.dataset.mode) {
    ui.mode = b.dataset.mode;
    ui.files = {};
  }
  renderModeMenu(); renderSlots(); renderSummary();
  showModeMenu(false);
  $("#modeBtn").focus();
});

$$(".seg").forEach((seg) => seg.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  setSeg(seg.dataset.name, b.dataset.val);
  renderSummary();
}));

$$("[data-step]").forEach((b) => b.addEventListener("click", () => {
  ui.count = Math.max(1, Math.min(10, ui.count + Number(b.dataset.step)));
  $("#countVal").textContent = ui.count;
  renderSummary();
}));

const dur = $("#durRange");
function updDur() {
  const p = ((dur.value - dur.min) / Math.max(1, dur.max - dur.min)) * 100;
  dur.style.setProperty("--p", p + "%");
  $("#durVal").textContent = `${dur.value} detik`;
  $("#durMax").textContent = `${dur.max} dtk`;
  dur.setAttribute("aria-valuetext", `${dur.value} detik`);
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
  ui.previews.forEach((url) => URL.revokeObjectURL(url));
  ui.previews = [];
  const m = MODES[ui.mode];
  $("#attachBox").classList.toggle("hidden", !m.slots.length);
  $("#attachTitle").textContent = ui.mode === "frames" ? "Frame gambar" : "Bahan / referensi";
  $("#attachHint").textContent = ui.mode === "frames" ? "Pilih 1–2 gambar sekaligus (awal & akhir)." : "Pilih atau seret hingga 3 gambar sekaligus.";
  $("#attachCount").textContent = `${Object.keys(ui.files).length}/${m.slots.length}`;
  $("#slots").style.gridTemplateColumns = `repeat(${Math.max(m.slots.length, 1)},1fr)`;
  $("#slots").innerHTML = m.slots.map((label, i) => {
    const f = ui.files[i];
    if (f) {
      const url = URL.createObjectURL(f);
      ui.previews.push(url);
      return `<div class="slot" data-slot="${i}"><button class="slot-pick" type="button" aria-label="Ganti ${label}"><img src="${url}" alt=""><span class="tag">${label}</span></button><button type="button" class="rm" data-rm="${i}" aria-label="Hapus ${label}">✕</button></div>`;
    }
    return `<div class="slot" data-slot="${i}"><button class="slot-pick" type="button">
      <svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="2"/><path d="M21 16l-5-5-9 9"/></svg>
      <span>${label}${ui.mode === "frames" && i === 1 ? " (opsional)" : ""}</span></button></div>`;
  }).join("");
}
$("#slots").addEventListener("click", (e) => {
  const rm = e.target.closest("[data-rm]");
  if (rm) {
    e.stopPropagation();
    delete ui.files[rm.dataset.rm];
    renderSlots();
    renderSummary();
    $(`[data-slot="${rm.dataset.rm}"] .slot-pick`)?.focus();
    return;
  }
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
  const request = (ui.zipRequest || 0) + 1;
  ui.zipRequest = request;
  btn.disabled = true;
  try {
    const p = await api("/api/imports?dry_run=true", { method: "POST", body: fd });
    if (ui.zipRequest !== request) return;
    if (p.existing_jobs) { toast(`Proyek “${p.title}” sudah diimpor (${p.existing_jobs} video). Hapus kartu video lama sebelum mengimpor ulang.`, "err"); return; }
    ui.zip = { file: f, preview: p };
    setSeg("quality", p.quality);
    renderZip();
    toast(`ZIP “${p.title}” siap. Pilih 360p / 720p lalu tekan Generate.`, "ok");
  } catch (err) {
    if (ui.zipRequest === request) toast(err.message, "err");
  } finally {
    if (ui.zipRequest === request) btn.disabled = false;
  }
}
function setSeg(name, val) {
  const seg = $(`.seg[data-name="${name}"]`);
  const b = seg && $(`button[data-val="${val}"]`, seg);
  if (!b) return;
  $$("button", seg).forEach((x) => {
    x.classList.toggle("on", x === b);
    x.setAttribute("aria-pressed", String(x === b));
  });
  ui[name] = val;
}
function renderZip() {
  const p = ui.zip?.preview;
  $("#zipDrop").classList.toggle("loaded", !!p);
  $("#zipClear").classList.toggle("hidden", !p);
  $("#zipBtn").textContent = p ? "Ganti ZIP" : "Pilih ZIP";
  $("#composer").classList.toggle("zip-mode", !!p);
  // yang diambil dari ZIP diredupkan; hanya "Kualitas generate" dan tombol Generate yang dipakai
  [$(".mode-picker"), $(".prompt-field"), $("#attachBox"), ...$$("#composer .opt").filter((o) => !$('.seg[data-name="quality"]', o))]
    .forEach((el) => { el.classList.toggle("zip-off", !!p); el.inert = !!p; });
  $("#zipText").innerHTML = p
    ? `<b>${esc(p.title)}</b><span>${p.videos} video · ${esc(p.aspect_ratio)} · ${p.duration} dtk. Siap masuk antrean.</span>`
    : "<b>Proyek Story Creator</b><span>Pilih atau seret arsip ZIP.</span>";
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
  $("#genLabel").textContent = z ? `Generate ${z.videos} video` : "Generate";
  if (z) { $("#genCost").textContent = z.credits[ui.quality] ?? "?"; return; }
  const n = promptCount() * ui.count;
  const cost = costPer();
  $("#genCost").textContent = n > 1 ? `${cost} × ${n}` : cost;
}

$("#composer").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (ui.zip) return generateZip();
  const prompt = $("#prompt").value.trim();
  if (!prompt) { toast("Tulis prompt dulu ya.", "err"); $("#prompt").focus(); return; }
  if (ui.mode === "ingredients" && !Object.keys(ui.files).length) { toast("Pilih minimal satu gambar referensi.", "err"); return; }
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
    setFilter("all");
    refresh();
  } catch (err) {
    if (/^(LISENSI|DIBLOKIR):/.test(err.message)) refresh();
    toast(err.message.replace(/^(LISENSI|DIBLOKIR):\s*/, ""), "err");
  }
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
    setFilter("all");
    refresh();
  } catch (err) { toast(err.message, "err"); }
  finally { setTimeout(() => (btn.disabled = false), 400); }
}

/* ---------------- results ---------------- */
function setFilter(filter) {
  ui.filter = filter;
  $$(".tab").forEach((tab) => {
    const active = tab.dataset.filter === filter;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-pressed", String(active));
  });
  if (ui.state) renderResults(ui.state);
}
$("#filterTabs").addEventListener("click", (e) => {
  const tab = e.target.closest(".tab");
  if (tab) setFilter(tab.dataset.filter);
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
    j.manual_scene ? "Klip manual" : null, j.prompt_draft ? "Ada draf prompt" : null,
    MODES[j.mode]?.label, ratio, `${j.duration} dtk`, j.quality && j.quality !== "720p" ? `${j.quality} gen` : null, (j.resolution_got || (j.quality === "360p" ? "360p" : j.resolution) || "").toUpperCase().replace("P", "p"), j.model_used || j.model, j.cost ? `${j.cost} kredit` : null,
  ].filter(Boolean).map((x) => `<span>${esc(x)}</span>`).join("")
    + (j.profile_name ? `<span class="acc-chip">● ${esc(j.profile_name)}</span>` : "")
    + (j.credits_after != null ? `<span>sisa ${j.credits_after}</span>` : "");

  let actions = "";
  if (j.status === "done" && j.video_file) {
    actions += `<button class="dl-btn" title="Simpan ke folder Downloads" data-job-act="download" data-id="${j.id}">${ICONS.dl}Unduh</button>`;
    actions += `<button class="icon-btn" title="Buka di folder" data-job-act="reveal" data-id="${j.id}">${ICONS.folder}</button>`;
  }
  if (j.can_redownload === true) actions += `<button class="dl-btn" title="Video sudah jadi di Flow: unduh lagi tanpa generate (tanpa kredit)" data-job-act="redownload" data-id="${j.id}">${ICONS.dl}Unduh ulang</button>`;
  if (j.status === "done" && j.video_file && !j.project_id && ui.state?.merge_projects?.some((p) => p.missing_scenes?.length)) actions += `<button class="dl-btn" data-job-act="assign" data-id="${j.id}">Gunakan sebagai scene</button>`;
  if (j.manual_scene) actions += `<button class="dl-btn" data-job-act="unassign" data-id="${j.id}">Lepas dari proyek</button>`;
  else if (["failed", "cancelled", "done"].includes(j.status)) {
    actions += `<button class="dl-btn" data-job-act="edit" data-id="${j.id}">Edit prompt</button>`;
    actions += `<button class="icon-btn" title="Generate ulang (memakai kredit lagi)" data-job-act="retry" data-id="${j.id}">${ICONS.retry}</button>`;
  }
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
  const signature = JSON.stringify(merges);
  if (ui.mergeCards === signature) return;
  ui.mergeCards = signature;
  box.classList.toggle("hidden", merges.length === 0);
  box.innerHTML = merges.map((m) => {
    let actions = "";
    if (m.status === "running") {
      actions = `<div class="spinner"></div><span class="merge-status">Menggabungkan…</span>`;
    } else if (m.status === "failed") {
      actions = `<span class="merge-status" title="${esc(m.error || "")}">Gagal menggabungkan</span>
        <button class="icon-btn danger" title="Hapus gabungan yang gagal" data-merge-act="delete" data-id="${m.id}">${ICONS.trash}</button>`;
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

function renderMergePicker(st) {
  const projects = st?.merge_projects || [];
  const picker = $("#mergeProject");
  const signature = JSON.stringify(projects);
  if (ui.mergeChoices !== signature) {
    const selected = picker.value;
    const ready = projects.filter((project) => project.ready);
    const options = [new Option("Pilih proyek", "")];
    options[0].disabled = true;
    for (const project of projects) {
      const size = project.scene_count ? `${project.scene_count} scene` : "Urutan scene tidak tersedia";
      const status = project.merging ? " · Sedang digabung"
        : project.ready ? ""
        : project.scene_count && Number.isInteger(project.completed_scenes) ? ` · ${project.completed_scenes} selesai` : " · Belum siap";
      const label = `${project.title} · ${size}${status}`;
      const option = new Option(label, project.project_id);
      option.disabled = !project.ready;
      options.push(option);
    }
    picker.replaceChildren(...options);
    picker.value = ready.some((project) => project.project_id === selected) ? selected
      : ready.length === 1 ? ready[0].project_id : "";
    $("#mergeChoice").classList.toggle("hidden", !projects.length);
    const missing = projects.length === 1 ? projects[0].missing_scenes || [] : [];
    const missingLabel = missing.slice(0, 8).map((n) => String(n).padStart(2, "0")).join(", ");
    $("#mergeHint").textContent = ready.length ? "Scene proyek yang dipilih akan disusun sesuai urutan."
      : missing.length ? `Scene belum terisi: ${missingLabel}${missing.length > 8 ? ` dan ${missing.length - 8} lainnya` : ""}. Coba ulang scene atau pilih Gunakan sebagai scene pada klip manual.`
      : projects.length ? "Selesaikan semua scene atau tunggu penggabungan yang sedang berjalan."
      : "Impor proyek Story Creator dan buat videonya sebelum menggabungkan scene.";
    ui.mergeChoices = signature;
  }
  $("#mergeSubmit").disabled = ui.merging === true || !projects.some((project) => project.ready && project.project_id === picker.value);
  picker.disabled = ui.merging === true;
}

$("#mergeProject").addEventListener("change", () => {
  $("#mergeError").textContent = "";
  renderMergePicker(ui.state);
});
$("#mergeCancel").addEventListener("click", () => $("#mergeDialog").close());
$("#mergeForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const projectId = $("#mergeProject").value;
  if ($("#mergeSubmit").disabled || !projectId) return;
  ui.merging = true;
  $("#mergeError").textContent = "";
  renderMergePicker(ui.state);
  try {
    const result = await post("/api/merge", { project_id: projectId });
    $("#mergeDialog").close();
    toast(result.reused ? `Gabungan “${result.title}” sudah siap.` : `Menggabungkan ${result.scenes} scene “${result.title}”…`, "ok");
    refresh();
  } catch (err) {
    $("#mergeError").textContent = err.message;
  } finally {
    ui.merging = false;
    renderMergePicker(ui.state);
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
  if (!jobs.length) {
    const empty = {
      all: ["Belum ada video", "Mulai dengan sebuah prompt atau impor proyek Story Creator."],
      active: ["Antrean kosong", "Video yang menunggu atau diproses akan tampil di sini."],
      done: ["Belum ada video selesai", "Video yang siap diputar atau diunduh akan tampil di sini."],
      failed: ["Tak ada video gagal", "Video yang gagal atau dibatalkan akan tampil di sini."],
    }[ui.filter];
    setT("#emptyTitle", empty[0]);
    setT("#emptyMessage", empty[1]);
    $("#emptyAction").classList.toggle("hidden", ui.filter !== "all" || !!ui.zip);
  }
  const ids = new Set(jobs.map((j) => j.id));
  $$(".card", box).forEach((c) => { if (!ids.has(c.dataset.id)) { c.remove(); delete ui.cardSig[c.dataset.id]; } });
  jobs.forEach((j, i) => {
    const sig = JSON.stringify([j.status, j.step, j.steps_done, j.video_file, j.profile_name, j.error,
      j.credits_after, j.slot, j.can_redownload, j.resolution_got, j.model_used, j.cost, j.screenshot,
      j.created, j.finished, j.started, j.demo, j.prompt, j.project_id, j.scene_id, j.manual_scene, j.prompt_draft,
      st.merge_projects?.some((p) => p.missing_scenes?.length)]);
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
  if (ui.page !== "generator") return;
  const now = Date.now() / 1000;
  $$("[data-elapsed]").forEach((e) => (e.textContent = fmtDur(now - Number(e.dataset.elapsed))));
}
setInterval(tickElapsed, 1000);

$("#results").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-job-act]");
  if (!b) return;
  const id = b.dataset.id, act = b.dataset.jobAct;
  const job = ui.state.jobs.find((j) => j.id === id);
  if (!job) return;
  try {
    if (act === "edit") { openSceneEditor(job); return; }
    if (act === "assign") { openSceneAssignment(job); return; }
    if (act === "unassign") { await put(`/api/jobs/${id}/scene`, { project_id: null }); toast("Klip dilepas dari proyek."); }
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

/* ---------------- scene dan koneksi AI ---------------- */
function openSceneEditor(job) {
  ui.editScene = job;
  clearSceneChatGPTPacket();
  $("#scenePrompt").value = job.prompt_draft || job.prompt || "";
  $("#sceneInstruction").value = "";
  $("#sceneSuggestion").value = "";
  $("#sceneSuggestionBox").open = false;
  setT("#sceneAIStatus", "");
  const names = [...new Set([...(Array.isArray(job.images) ? job.images : []), job.storyboard_image])].filter(
    (name) => typeof name === "string" && name && !name.includes("/") && !name.includes("\\"));
  $("#sceneIncludeReferences").checked = false;
  $("#sceneReferenceOption").classList.toggle("hidden", names.length === 0);
  setT("#sceneReferenceLabel", `Sertakan ${names.length} gambar referensi`);
  $("#sceneReferencePreview").replaceChildren(...names.map((name, index) => {
    const image = document.createElement("img");
    image.src = `/uploads/${encodeURIComponent(name)}`;
    image.alt = name === job.storyboard_image ? "Storyboard scene" : `Gambar referensi ${index + 1}`;
    return image;
  }));
  $("#sceneReferencePreview").classList.add("hidden");
  $("#sceneEditDialog details").open = false;
  const history = [...new Set([job.original_prompt || job.prompt, ...(job.prompt_history || []), job.prompt])].filter(Boolean);
  setT("#sceneOriginal", history.join("\n\n────────\n\n"));
  setT("#sceneEditInfo", [job.project_title, job.scene_id, job.model].filter(Boolean).join(" · "));
  setT("#sceneFlowError", job.error || "");
  setT("#sceneEditError", "");
  $("#sceneEditDialog").showModal();
  renderSceneModel();
  renderSceneBrowserDraft();
}

function openSceneAssignment(job) {
  ui.assignClip = job.id;
  const projects = (ui.state?.merge_projects || []).filter((p) => p.missing_scenes?.length && !p.merging);
  $("#assignProject").replaceChildren(...projects.map((p) => new Option(p.title, p.project_id)));
  $("#assignProject").dispatchEvent(new Event("change"));
  setT("#assignSceneError", "");
  $("#assignSceneDialog").showModal();
}
$("#assignProject").addEventListener("change", () => {
  const project = ui.state?.merge_projects?.find((p) => p.project_id === $("#assignProject").value);
  const slots = project?.missing_scenes || [];
  $("#assignOrder").replaceChildren(...slots.map((order) => new Option(`Scene ${String(order).padStart(2, "0")}`, order)));
  $("#assignSceneSubmit").disabled = !slots.length;
});
$("#assignSceneForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("#assignSceneSubmit");
  if (button.disabled) return;
  button.disabled = true;
  const scene = Number($("#assignOrder").value);
  try {
    await put(`/api/jobs/${ui.assignClip}/scene`, { project_id: $("#assignProject").value, scene_order: scene });
    $("#assignSceneDialog").close();
    toast(`Klip dipasang ke Scene ${scene}.`, "ok");
    await refresh();
  } catch (error) { setT("#assignSceneError", error.message); }
  finally { button.disabled = false; }
});
$("#assignSceneClose").onclick = () => $("#assignSceneDialog").close();
$("#sceneEditClose").onclick = () => $("#sceneEditDialog").close();

async function saveScene(retry) {
  const form = $("#sceneEditForm");
  if (ui.savingScene || !form.reportValidity()) return;
  const job = ui.editScene;
  const prompt = $("#scenePrompt").value;
  ui.savingScene = true;
  setT("#sceneEditError", "");
  try {
    if (retry) await post(`/api/jobs/${job.id}/retry`, { prompt });
    else await put(`/api/jobs/${job.id}/prompt`, { prompt });
    if (ui.editScene === job) $("#sceneEditDialog").close();
    toast(retry ? "Scene masuk antrean dengan prompt revisi." : "Draf prompt disimpan.", "ok");
    await refresh();
  } catch (error) { if (ui.editScene === job) setT("#sceneEditError", error.message); }
  finally { ui.savingScene = false; }
}
$("#sceneSaveDraft").onclick = () => saveScene(false);
$("#sceneEditForm").onsubmit = (event) => { event.preventDefault(); saveScene(true); };

function sceneRevisionInput() {
  return { prompt: $("#scenePrompt").value, instruction: $("#sceneInstruction").value,
    include_images: $("#sceneIncludeReferences").checked };
}
const AI_NAMES = { chatgpt: "ChatGPT", muse: "Muse", gemini: "Gemini" };
const sceneBrowserDrafts = new Map();
let sceneChatGPTRequest = null;

function renderSceneModel() {
  const provider = $("#sceneProvider").value;
  const chatGPT = provider === "chatgpt";
  setT("#sceneLoginAI", `Masuk ke ${AI_NAMES[provider]}`);
  setT("#sceneSuggest", chatGPT ? "Siapkan paket revisi" : "Siapkan draf di Chrome");
  $("#sceneSetupAI").classList.toggle("hidden", chatGPT);
  if (chatGPT) {
    setT("#sceneModelHelp", "Masuk langsung di chatgpt.com dan pilih model dari akunmu.");
    return;
  }
  setT("#sceneModelHelp", provider === "muse" ? "Muse memakai model bawaan." :
    "Pilih model yang tersedia di situs AI sesuai akun yang sedang masuk.");
}

function sceneBrowserKey(job, provider) {
  return `${job.id}:${provider}`;
}

function renderSceneBrowserDraft() {
  const provider = $("#sceneProvider").value;
  const chatGPT = provider === "chatgpt";
  const packetReady = chatGPT && sceneChatGPTRequest?.state === "ready";
  $("#sceneChatGPTPacket").classList.toggle("hidden", !packetReady);
  $("#sceneLoginAI").classList.toggle("hidden", packetReady);
  if (chatGPT) {
    const requesting = sceneChatGPTRequest?.state === "requesting";
    $("#sceneSuggest").disabled = requesting;
    $("#sceneShowAI").classList.add("hidden");
    setT("#sceneAIStatus", requesting ? "Menyiapkan paket revisi…" : packetReady ? "Paket revisi siap." : "");
    return;
  }
  const name = AI_NAMES[provider];
  const draft = sceneBrowserDrafts.get(sceneBrowserKey(ui.editScene, provider));
  const state = draft?.state;
  const images = draft?.images;
  const labels = {
    requesting: `Menyiapkan draf di ${name}…`,
    pending: `Menyiapkan draf di ${name}${images ? ` dengan ${images} gambar` : ""} di latar belakang…`,
    ready: `Draf siap di ${name}. Buka Chrome untuk memeriksa isi dan mengirimnya.`,
    composer: `Buka Chrome untuk masuk atau menyelesaikan verifikasi di ${name}, lalu siapkan ulang draf.`,
    existing: `Sudah ada isi di tab ${name}. Buka Chrome untuk memeriksanya.`,
    image: "Prompt sudah terisi. Buka Chrome untuk memeriksa lampiran.",
    prompt: "Isi prompt perlu diperiksa di Chrome.",
    setup: `Buka Chrome dan pasang ekstensi di profil ${name}, lalu siapkan ulang draf.`,
    error: "Draf belum bisa dikonfirmasi. Periksa Chrome atau siapkan ulang.",
    expired: "Draf sudah kedaluwarsa. Siapkan draf baru.",
  };
  $("#sceneSuggest").disabled = state === "requesting" || state === "pending";
  $("#sceneShowAI").classList.toggle("hidden", !draft?.ticket || state === "expired");
  setT("#sceneAIStatus", labels[state] || "");
}

function clearSceneChatGPTPacket() {
  sceneChatGPTRequest = null;
  $("#sceneChatGPTPrompt").value = "";
  $("#sceneChatGPTFiles").replaceChildren();
  $("#sceneChatGPTFiles").classList.add("hidden");
  $("#sceneChatGPTPacket").classList.add("hidden");
}

function invalidateSceneChatGPTPacket() {
  if (!sceneChatGPTRequest) return;
  clearSceneChatGPTPacket();
  renderSceneBrowserDraft();
}

async function prepareSceneChatGPTPacket(job) {
  clearSceneChatGPTPacket();
  const request = { state: "requesting" };
  sceneChatGPTRequest = request;
  setT("#sceneEditError", "");
  renderSceneBrowserDraft();
  try {
    const packet = await post(`/api/jobs/${job.id}/manual-revision`, sceneRevisionInput());
    if (sceneChatGPTRequest !== request) return;
    $("#sceneChatGPTPrompt").value = packet.prompt;
    $("#sceneChatGPTFiles").replaceChildren(...packet.images.map(({ name, base64 }) => {
      const link = document.createElement("a");
      link.className = "ghost-btn";
      link.textContent = `Unduh ${name}`;
      link.href = `data:image/jpeg;base64,${base64}`;
      link.download = name;
      return link;
    }));
    $("#sceneChatGPTFiles").classList.toggle("hidden", packet.images.length === 0);
    request.state = "ready";
  } catch (error) {
    if (sceneChatGPTRequest !== request) return;
    clearSceneChatGPTPacket();
    setT("#sceneEditError", error.message);
  }
  renderSceneBrowserDraft();
}

async function pollSceneBrowserDraft(key, draft) {
  const deadline = Date.now() + 65000;
  while (sceneBrowserDrafts.get(key) === draft && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 1000));
    if (sceneBrowserDrafts.get(key) !== draft) return;
    try {
      const result = await api(`/api/browser-ai/status/${encodeURIComponent(draft.ticket)}`);
      draft.state = result.state;
      draft.images = result.images;
    } catch {
      draft.state = "error";
    }
    if (ui.editScene && $("#sceneEditDialog").open) renderSceneBrowserDraft();
    if (draft.state !== "pending") return;
  }
  if (sceneBrowserDrafts.get(key) === draft) {
    draft.state = "error";
    if (ui.editScene && $("#sceneEditDialog").open) renderSceneBrowserDraft();
  }
}

async function openBrowserAIAccount(button, provider, note) {
  if (button.disabled) return;
  button.disabled = true;
  setT(note, "");
  try {
    await post("/api/browser-ai/login", { provider });
    toast(`Chrome dibuka untuk masuk ke ${AI_NAMES[provider]}.`, "ok");
  } catch (error) {
    setT(note, error.message);
  } finally {
    button.disabled = false;
  }
}

$("#sceneProvider").onchange = () => {
  clearSceneChatGPTPacket();
  renderSceneModel();
  renderSceneBrowserDraft();
  setT("#sceneEditError", "");
};
$("#sceneLoginAI").onclick = (event) => {
  openBrowserAIAccount(event.currentTarget, $("#sceneProvider").value, "#sceneEditError");
};
$$("[data-browser-ai-login]").forEach((button) => button.onclick = () => {
  openBrowserAIAccount(button, button.dataset.browserAiLogin, "#aiSettingsError");
});
$("#sceneIncludeReferences").onchange = () => {
  $("#sceneReferencePreview").classList.toggle("hidden", !$("#sceneIncludeReferences").checked);
  invalidateSceneChatGPTPacket();
};
$("#scenePrompt").addEventListener("input", invalidateSceneChatGPTPacket);
$("#sceneInstruction").addEventListener("input", invalidateSceneChatGPTPacket);
$("#sceneEditDialog").addEventListener("close", clearSceneChatGPTPacket);
$("#sceneChatGPTCopy").onclick = async () => {
  const field = $("#sceneChatGPTPrompt");
  if (!field.value) return;
  setT("#sceneEditError", "");
  try {
    await navigator.clipboard.writeText(field.value);
    toast("Prompt ChatGPT disalin.", "ok");
  } catch {
    field.focus();
    field.select();
    setT("#sceneEditError", "Prompt sudah dipilih. Tekan Ctrl+C untuk menyalinnya.");
  }
};
$("#sceneChatGPTOpen").onclick = (event) => {
  openBrowserAIAccount(event.currentTarget, "chatgpt", "#sceneEditError");
};
$("#sceneSetupAI").onclick = () => {
  setT("#sceneSetupError", "");
  $("#sceneSetupDialog").showModal();
};
$("#sceneSetupClose").onclick = () => $("#sceneSetupDialog").close();
$$("[data-browser-ai-folder]").forEach((button) => button.onclick = async () => {
  const note = button.closest("dialog") ? "#sceneSetupError" : "#aiSettingsError";
  setT(note, "");
  try { await post("/api/browser-ai/extension-folder"); }
  catch (error) { setT(note, error.message); }
});
$("#sceneSuggest").onclick = async (event) => {
  if (event.currentTarget.disabled || !$("#scenePrompt").reportValidity()) return;
  const job = ui.editScene;
  const provider = $("#sceneProvider").value;
  if (provider === "chatgpt") return prepareSceneChatGPTPacket(job);
  const key = sceneBrowserKey(job, provider);
  const draft = { state: "requesting" };
  sceneBrowserDrafts.set(key, draft);
  setT("#sceneEditError", "");
  renderSceneBrowserDraft();
  try {
    const result = await post(`/api/jobs/${job.id}/browser-draft`, { ...sceneRevisionInput(), provider });
    draft.state = "pending";
    draft.ticket = result.ticket;
    draft.images = result.images;
    if ($("#sceneEditDialog").open) renderSceneBrowserDraft();
    await pollSceneBrowserDraft(key, draft);
  } catch (error) {
    sceneBrowserDrafts.delete(key);
    if ($("#sceneEditDialog").open) renderSceneBrowserDraft();
    if (ui.editScene === job && $("#sceneEditDialog").open && $("#sceneProvider").value === provider) {
      setT("#sceneEditError", error.message);
    }
  }
};
$("#sceneShowAI").onclick = async (event) => {
  const button = event.currentTarget;
  const draft = sceneBrowserDrafts.get(sceneBrowserKey(ui.editScene, $("#sceneProvider").value));
  if (button.disabled || !draft?.ticket) return;
  button.disabled = true;
  setT("#sceneEditError", "");
  try {
    await post(`/api/browser-ai/show/${encodeURIComponent(draft.ticket)}`);
  } catch (error) {
    setT("#sceneEditError", error.message);
  } finally {
    button.disabled = false;
  }
};
$("#sceneReadClipboard").onclick = async () => {
  setT("#sceneEditError", "");
  try {
    const value = (await navigator.clipboard.readText()).trim();
    if (!value) throw new Error("Clipboard masih kosong. Salin prompt revisi dari Chrome dahulu.");
    if (new TextEncoder().encode(value).length > 204800) throw new Error("Isi clipboard terlalu panjang untuk satu prompt scene.");
    $("#sceneSuggestion").value = value;
    $("#sceneSuggestion").focus();
  } catch (error) {
    setT("#sceneEditError", error.name === "NotAllowedError" ? "Chrome memblokir akses clipboard. Tempel hasil revisi ke kolom saran." : error.message);
  }
};
$("#sceneApply").onclick = () => {
  if (!$("#sceneSuggestion").value.trim()) {
    setT("#sceneEditError", "Masukkan prompt revisi dahulu.");
    return;
  }
  $("#scenePrompt").value = $("#sceneSuggestion").value;
  invalidateSceneChatGPTPacket();
  setT("#sceneEditError", "");
  $("#scenePrompt").focus();
};

/* ---------------- accounts ---------------- */
function accStatus(p, cost) {
  const out = [];
  if (p.in_use) out.push(["p-gold", "Sedang dipakai"]);
  if (p.login_open) out.push(["p-blue", "Menunggu login… (terdeteksi otomatis)"]);
  if (p.status === "checking") out.push(["p-blue", "Mengecek…"]);
  if (!p.enabled) out.push(["p-mute", "Nonaktif"]);
  else if (p.logged_in === false) out.push(["p-bad", "Belum login"]);
  else if (p.depleted) out.push(["p-bad", "Kredit habis"]);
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
  const markup = st.profiles.map((p, i) => `
    <div class="acc ${p.enabled ? "" : "off"} ${p.in_use ? "inuse" : ""}" data-pid="${p.id}">
      <div class="acc-num">${i + 1}</div>
      <div class="acc-name"><input value="${esc(p.name)}" data-rename="${p.id}" aria-label="Nama akun ${i + 1}">${p.email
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
  if (ui.accountsMarkup !== markup) {
    const action = list.contains(document.activeElement) ? document.activeElement.dataset : null;
    list.innerHTML = markup;
    ui.accountsMarkup = markup;
    if (action?.acc) $$("[data-acc]", list).find((button) => button.dataset.acc === action.acc && button.dataset.id === action.id)?.focus();
  }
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
      $("#mergeError").textContent = "";
      renderMergePicker(ui.state);
      if (!$("#mergeDialog").open) $("#mergeDialog").showModal();
      return;
    }
    if (a === "focus-prompt") {
      $("#prompt").focus();
      return;
    }
    if (a === "add-account") openAdd();
    if (a === "upload-zip") $("#zipInput").click();
    if (a === "close-modal") $("#addModal").classList.add("hidden");
    if (a === "confirm-add") {
      const name = $("#accName").value.trim();
      $("#addModal").classList.add("hidden");
      await post("/api/profiles", { name, login: true });
      toast("Chrome dibuka. Masuk ke Google sampai Flow terbuka, lalu klik Selesai login.", "ok");
      go("accounts");
    }
    if (a === "import-old") {
      const c = await api("/api/import-old");
      if (!c.candidates.length) { toast("Kolak Durian versi lama tidak ditemukan di Downloads, Desktop, atau Documents.", "err"); return; }
      const src = c.candidates[0];
      if (!(await confirmBox("Impor dari Kolak Durian versi lama?", `${src.accounts} akun akan dibawa dari versi yang terakhir digunakan. Data di versi ini akan ditimpa, lalu Kolak Durian dimulai ulang.`, "Impor"))) return;
      if (await window.flushVideoEditorDraft?.() === false) throw new Error("Draf belum tersimpan. Simpan ulang di Editor Video sebelum mengimpor.");
      const r = await post("/api/import-old", { path: src.path });
      toast(`${r.accounts} akun diimpor. Kolak Durian dimulai ulang…`, "ok");
      return;
    }
    if (a === "check-all") { await post("/api/profiles/check-all"); toast("Mengecek kredit semua akun…"); }
    if (a === "send-log") {
      toast("Mengirim log…");
      const r = await post("/api/send-log");
      toast(r && r.ok ? "Log terkirim ke admin." : `Log gagal dikirim: ${(r && r.error) || "coba lagi"}`, r && r.ok ? "ok" : "err");
      return;
    }
    if (a === "reset-depleted") { await post("/api/profiles/reset-depleted"); toast("Status 'habis' direset.", "ok"); }
    if (a === "open-folder") await post("/api/open-videos-folder");
    if (a === "fullscreen") toggleFullscreen();
    if (a === "zip-clear") {
      ui.zipRequest = (ui.zipRequest || 0) + 1;
      $("#zipBtn").disabled = false;
      ui.zip = null;
      renderZip();
    }
    if (a === "cancel-all") {
      if (!(await confirmBox("Batalkan semua?", "Semua video yang antre dan sedang berjalan akan dibatalkan.", "Batalkan semua"))) return;
      await post("/api/jobs/cancel-all"); toast("Semua dibatalkan.");
    }
    if (a === "delete-all") {
      if (!(await confirmBox("Bersihkan semua?", "Kartu hasil (selesai/gagal/dibatalkan), video gabungan, salinan video di aplikasi, gambar ZIP & screenshot lama, cache semua akun, dan folder akun yang sudah dihapus akan dikosongkan. Login akun, video di Downloads, dan video yang masih antre/berjalan tetap aman.", "Bersihkan"))) return;
      toast("Membersihkan…");
      const r = await post("/api/jobs/delete-all");
      const mb = (r && r.freed) ? r.freed / 1048576 : 0;
      const size = mb >= 1024 ? (mb / 1024).toFixed(1) + " GB" : Math.round(mb) + " MB";
      toast(`Bersih. ${size} dilepas` + (r && r.skipped_profiles ? ` (${r.skipped_profiles} akun sedang dipakai dilewati)` : "") + ".", "ok");
    }
    if (a === "quit") {
      const busy = ui.state && (ui.state.worker.busy || ui.state.worker.queued);
      if (!(await confirmBox("Keluar aplikasi?", busy ? "Masih ada video yang diproses/antre. Keluar sekarang akan menghentikannya." : "Aplikasi akan ditutup.", "Keluar"))) return;
      if (await window.flushVideoEditorDraft?.() === false) {
        toast("Draf Editor Video belum tersimpan. Simpan ulang draf, lalu coba keluar lagi.", "err");
        return;
      }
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
  ui.settings = s;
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
  const cur = ui.state?.config || ui.settings;
  if (!cur) { toast("Tunggu pengaturan selesai dimuat, lalu coba lagi.", "err"); return; }
  const models = [...new Set([body.default_model, ...(cur.models || [])])].filter(Boolean);
  body.models = models;
  body.credit_cost = { ...(cur.credit_cost || {}), [body.default_model]: body.default_credit_cost };
  try { ui.settings = await api("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); toast("Pengaturan disimpan.", "ok"); ui.modelsKey = null; refresh(); }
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
  const compact = st.profile_count !== undefined;
  ui.state = compact ? { ...ui.state, license: st.license, version: st.version } : st;
  renderLicense(st.license || {});
  const c = st.config, w = st.worker, t = st.totals;
  setT("#brandName", c.app_name || "Kolak Durian");
  $("#demoPill").classList.toggle("hidden", !c.demo_mode);
  const running = w.running.length;
  $("#navRunDot").classList.toggle("on", running > 0);
  setT("#navAccCount", compact ? st.profile_count : st.profiles.length);
  if (compact || ui.page === "editor") return;

  // model list
  const key = (c.models || []).join("|") + c.default_model;
  if (ui.modelsKey !== key) {
    const models = [...new Set([c.default_model, ...(c.models || [])])];
    $("#modelSel").innerHTML = models.map((m) => `<option ${m === c.default_model ? "selected" : ""}>${esc(m)}</option>`).join("");
    if (!ui.modelsKey) { dur.max = c.max_duration_sec || 15; dur.value = Math.min(c.default_duration_sec || 10, dur.max); updDur(); }
    ui.modelsKey = key;
  }

  const jobs = st.jobs;
  const done = jobs.filter((j) => j.status === "done").length;
  const failed = jobs.filter((j) => j.status === "failed" || j.status === "cancelled").length;
  const active = jobs.filter((j) => j.status === "queued" || RUN.includes(j.status)).length;
  const ready = st.profiles.filter((p) => p.enabled && !p.depleted && p.logged_in !== false && (p.credits == null || p.credits >= t.cost)).length;

  $("#chipRunning").textContent = `${running}/${w.max_parallel}`;
  $("#chipQueue").textContent = w.queued;
  $("#chipCredits").textContent = t.credits ?? "—";
  setT("#chipDone", done);
  setT("#chipReady", ready);
  $("#noteParallel").textContent = w.max_parallel;

  $("#cntAll").textContent = jobs.length;
  $("#cntActive").textContent = active;
  $("#cntDone").textContent = done;
  $("#cntFailed").textContent = failed;


  renderSummary();
  renderMerges(st);
  if ($("#mergeDialog").open) renderMergePicker(st);
  if (ui.page === "generator") renderResults(st);
  if (ui.page === "accounts") renderAccounts(st);
  if (ui.page === "activity") renderLogs(st);
}

let failCount = 0;
let requestedState = 0;
let currentState = 0;
async function refresh() {
  const request = ++requestedState;
  const editorView = ui.page === "editor";
  try {
    const st = await api(editorView ? "/api/state?view=editor" : "/api/state");
    if (request < currentState || editorView !== (ui.page === "editor")) return;
    currentState = request;
    failCount = 0;
    render(st);
    $("#liveDot").classList.add("on");
    setT("#localStatus", "Terhubung");
  } catch {
    if (request < currentState || editorView !== (ui.page === "editor")) return;
    currentState = request;
    $("#liveDot").classList.remove("on");
    setT("#localStatus", "Terputus");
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
  if (b) {
    b.title = document.fullscreenElement ? "Keluar layar penuh (F11 / Esc)" : "Layar penuh (F11)";
    b.setAttribute("aria-label", b.title);
  }
});


/* ---------------- lisensi & update ---------------- */
function renderLicense(L) {
  const blocked = L.allowed === false && L.reason === "terminated";
  const blockOverlay = $("#blockOverlay");
  const showBlocked = blocked && blockOverlay.classList.contains("hidden");
  blockOverlay.classList.toggle("hidden", !blocked);
  const needLic = L.allowed === false && L.reason === "license_required";
  const licenseModal = $("#licenseModal");
  const showLicense = needLic && licenseModal.classList.contains("hidden");
  licenseModal.classList.toggle("hidden", !needLic);
  const updateWasHidden = $("#updateModal").classList.contains("hidden");
  const showUpdate = renderUpdate(L, blocked || needLic);
  const gated = blocked || needLic || showUpdate;
  if (gated && $("#mergeDialog").open) $("#mergeDialog").close();
  if (gated && $("#veExportDialog").open) $("#veExportDialog").close();
  if (gated && $("#veProjectDialog")?.open) $("#veProjectDialog").close();
  if (gated && !$("#workspace").inert) window.dispatchEvent(new Event("kd-editor-suspend"));
  $("#workspace").inert = gated;
  $("#navigation").inert = gated;
  $(".skip-link").inert = gated;
  $("#addModal").inert = gated;
  $("#confirmModal").inert = gated;
  if (showBlocked) $("#blockTitle").focus();
  else if (showLicense) $("#licenseInput").focus();
  else if (showUpdate && updateWasHidden) $("#updateHeading").focus();
  if ((needLic || blocked) && Date.now() - (ui._licCheckedAt || 0) > 15000) {
    ui._licCheckedAt = Date.now();
    api("/api/license?refresh=true").then(() => refresh()).catch(() => {});
  }
}

/* Pembaruan boleh ditunda hanya jika opsional. Kegagalan membuka kembali tombol pasang. */
function fmtMB(b) { return (b / 1048576).toFixed(1); }
function renderUpdate(L, gateHasPriority = false) {
  const up = L.update;
  const progress = L.progress || {};
  const mandatory = up?.mandatory === true;
  const downloading = progress.state === "downloading";
  const installing = progress.state === "installing";
  const working = downloading || installing || ui.startingUpdate === true;
  const failed = !working && progress.state === "error" && (!up?.version || !progress.version || progress.version === up.version);
  const modal = $("#updateModal");
  const visible = !gateHasPriority && (working || ((up?.url || mandatory) && (mandatory || ui.deferredUpdate !== up.version)));
  modal.classList.toggle("hidden", !visible);
  if (!visible) return false;

  const version = up?.version || progress.version;
  setT("#updateTitle", mandatory ? "Pembaruan wajib" : "Pembaruan tersedia");
  setT("#updateVer", version ? `v${version}` : "");
  setT("#updateNote", up?.changelog || (mandatory ? "Pasang pembaruan untuk melanjutkan menggunakan Kolak Durian." : "Versi baru Kolak Durian siap dipasang."));
  const requestError = ui.updateError?.version === version ? ui.updateError?.message : "";
  const error = requestError || (failed ? progress.error || "Pembaruan gagal. Coba pasang lagi." : "");
  setT("#updateErr", !up?.url && !working ? "Tautan pembaruan belum tersedia. Coba lagi setelah tautan tersedia." : error);
  setT("#updateNow", error ? "Coba lagi" : "Unduh & pasang");
  $("#updateNow").disabled = working || !up?.url;
  $("#updateLater").disabled = working || mandatory;
  $("#updateLater").classList.toggle("hidden", mandatory);
  $("#updateProgress").classList.toggle("hidden", !working);

  const bar = $("#updateProgressBar");
  const pct = installing ? 100 : downloading && progress.total > 0 ? Math.min(100, Math.max(0, Math.round((progress.done || 0) / progress.total * 100))) : null;
  bar.classList.toggle("indeterminate", pct === null);
  if (pct === null) bar.removeAttribute("aria-valuenow");
  else bar.setAttribute("aria-valuenow", String(pct));
  $("#updateBar").style.width = pct === null ? "" : `${pct}%`;
  if (installing) setT("#updateStatus", "Memasang pembaruan. Jika aplikasi tidak terbuka kembali, jalankan dari ikon di Desktop.");
  else if (downloading) setT("#updateStatus", pct === null ? `Mengunduh… ${fmtMB(progress.done || 0)} MB`
    : `Mengunduh… ${pct}% (${fmtMB(progress.done || 0)} / ${fmtMB(progress.total)} MB)`);
  else setT("#updateStatus", working ? "Menyiapkan unduhan…" : "");
  return true;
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
$("#updateLater").addEventListener("click", () => {
  const license = ui.state?.license || {};
  if (license.update?.mandatory || $("#updateLater").disabled) return;
  ui.deferredUpdate = license.update?.version;
  renderLicense(license);
  $("#pageTitle").focus();
});
$("#updateNow")?.addEventListener("click", async () => {
  if ($("#updateNow").disabled) return;
  const version = ui.state?.license?.update?.version;
  ui.startingUpdate = true;
  ui.updateError = null;
  renderLicense(ui.state?.license || {});
  try {
    if (await window.flushVideoEditorDraft?.() === false) throw new Error("Draf belum tersimpan. Simpan ulang di Editor Video sebelum memperbarui.");
    const progress = await api("/api/update/install", { method: "POST" });
    if (ui.state?.license) ui.state.license.progress = progress;
  } catch (e) {
    ui.updateError = { version, message: e.message };
  } finally {
    ui.startingUpdate = false;
    renderLicense(ui.state?.license || {});
    refresh();
  }
});
