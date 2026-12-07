/* Kolak Durian – front-end */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const setT = (sel, v) => {
  const element = document.querySelector(sel);
  if (element && element.textContent !== String(v)) element.textContent = v;
};
// Catatan pembaruan dari dashboard: baris "• ..." / "- ..." / "* ..." jadi daftar, baris lain jadi paragraf.
// Catatan yang ditulis dalam satu baris ("Judul • poin 1 • poin 2") juga dipecah per "•". Hanya textContent (aman).
function renderUpdateNote(text) {
  const el = document.querySelector("#updateNote");
  const raw = String(text ?? "");
  if (!el || el.dataset.raw === raw) return;
  el.dataset.raw = raw;
  el.replaceChildren();
  const lines = raw.replace(/\r\n?/g, "\n").split("\n")
    .flatMap((line) => line.split(/\s+(?=•)/))
    .map((line) => line.trim()).filter(Boolean);
  let list = null, first = true;
  for (const line of lines) {
    const m = line.match(/^(?:•\s*|[*\-–]\s+|\d+[.)]\s+)(.*)$/);
    if (m && m[1]) {
      if (!list) { list = document.createElement("ul"); el.append(list); }
      const li = document.createElement("li");
      li.textContent = m[1];
      list.append(li);
    } else {
      list = null;
      const p = document.createElement("p");
      p.textContent = line;
      if (first && lines.length > 1) p.className = "upd-lead";
      el.append(p);
    }
    first = false;
  }
}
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
  folderX: '<svg viewBox="0 0 24 24"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="m10 11 4 4M14 11l-4 4"/></svg>',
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
  jobPage: 0,   // halaman daftar kartu (proyek 1.000+ scene: tidak semua kartu dirender sekaligus)
};
const JOBS_PER_PAGE = 50;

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
const TITLES = { generator: "Studio video", editor: "Editor Video", publish: "Publikasi", accounts: "Kelola akun", activity: "Aktivitas", tutorial: "Panduan penggunaan", settings: "Pengaturan" };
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

/* ---------------- video tutorial ---------------- */
// Satu video di setiap langkah Tutorial. Hanya satu yang diputar; semuanya berhenti saat pindah halaman.
$$(".tut-video").forEach((v) => v.addEventListener("play", () => {
  $$(".tut-video").forEach((o) => { if (o !== v) o.pause(); });
}));
$(".tut-jumps")?.addEventListener("click", (e) => {
  const b = e.target.closest("[data-tut-jump]");
  if (b) $(`#tut-${b.dataset.tutJump}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
});
window.addEventListener("kd-page-change", (e) => { if (e.detail !== "tutorial") $$(".tut-video").forEach((v) => v.pause()); });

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
    const done = new Set(p.imported_orders || []);
    const left = (p.scene_orders || []).filter((o) => !done.has(o));
    if (p.existing_jobs && !left.length) { toast(`Semua scene “${p.title}” sudah diimpor (${p.existing_jobs} video). Hapus kartu video lama sebelum mengimpor ulang.`, "err"); return; }
    const orders = p.scene_orders || [];
    // bawaan: rentang berurutan PERTAMA yang belum diimpor (1–50 kalau 51–100 sudah; 12–12 kalau hanya scene 12
    // yang dihapus), supaya rentang bawaan tidak pernah bentrok dengan scene yang sudah diimpor
    let to = left.length ? left[0] : orders[orders.length - 1] || p.scenes;
    if (left.length) {
      for (let i = orders.indexOf(left[0]); i < orders.length && !done.has(orders[i]); i++) to = orders[i];
    }
    ui.zip = { file: f, preview: p, from: left.length ? left[0] : orders[0] || 1, to };
    $("#zipFrom").value = ui.zip.from;   // ZIP baru: isi ulang walau kolomnya sedang fokus
    $("#zipTo").value = ui.zip.to;
    setSeg("quality", p.quality);
    renderZip();
    toast(`ZIP “${p.title}” siap. Pilih 360p / 720p lalu tekan Generate.`, "ok");
    if (p.publish_warnings?.length) toast(p.publish_warnings.join(" "), "err");   // publish.json: bagian yang diabaikan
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
function zipSelection() {
  const z = ui.zip, p = z?.preview;
  if (!p?.scene_orders) return null;
  const lo = Math.min(z.from, z.to), hi = Math.max(z.from, z.to);
  const idx = p.scene_orders.map((o, i) => (o >= lo && o <= hi ? i : -1)).filter((i) => i >= 0);
  const done = new Set(p.imported_orders || []);
  const clash = idx.filter((i) => done.has(p.scene_orders[i])).length;
  const credits = Object.fromEntries(Object.entries(p.scene_costs || {}).map(([q, list]) => [q, idx.reduce((s, i) => s + (list[i] || 0), 0)]));
  return { lo, hi, scenes: idx.length, videos: idx.length * (p.outputs_per_scene || 1), credits, clash,
           full: idx.length === p.scene_orders.length };
}
function renderZipRange() {
  const p = ui.zip?.preview;
  const show = !!p && (p.scene_total || 0) > 1;
  $("#zipRange").classList.toggle("hidden", !show);
  if (!show) return;
  if (document.activeElement !== $("#zipFrom")) $("#zipFrom").value = ui.zip.from;
  if (document.activeElement !== $("#zipTo")) $("#zipTo").value = ui.zip.to;
  const sel = zipSelection();
  const done = (p.imported_orders || []).length;
  $("#zipRangeNote").innerHTML = `dari ${p.scene_total} scene${done ? ` · ${done} sudah diimpor` : ""}`
    + (sel.clash ? ` · <b class="warn">${sel.clash} scene di rentang ini sudah diimpor</b>` : "");
}
["zipFrom", "zipTo"].forEach((id) => $(`#${id}`).addEventListener("input", (e) => {
  if (!ui.zip) return;
  const v = Math.round(Number(e.target.value));
  if (!Number.isFinite(v) || v < 1) return;
  ui.zip[id === "zipFrom" ? "from" : "to"] = v;
  renderZipRange();
  renderSummary();
}));
// Saat kolom ditinggalkan, rapikan angka ke rentang scene yang ada (mis. 99999 → scene terakhir).
["zipFrom", "zipTo"].forEach((id) => $(`#${id}`).addEventListener("change", () => {
  const orders = ui.zip?.preview?.scene_orders;
  if (!orders?.length) return;
  const first = orders[0], last = orders[orders.length - 1];
  const fit = (v) => Math.min(last, Math.max(first, Math.round(Number(v)) || first));
  ui.zip.from = fit(ui.zip.from);
  ui.zip.to = fit(ui.zip.to);
  $("#zipFrom").value = ui.zip.from;
  $("#zipTo").value = ui.zip.to;
  renderZipRange();
  renderSummary();
}));
function renderZip() {
  const p = ui.zip?.preview;
  renderZipRange();
  $("#zipDrop").classList.toggle("loaded", !!p);
  $("#zipClear").classList.toggle("hidden", !p);
  $("#zipBtn").textContent = p ? "Ganti ZIP" : "Pilih ZIP";
  $("#composer").classList.toggle("zip-mode", !!p);
  // yang diambil dari ZIP diredupkan; hanya "Kualitas generate" dan tombol Generate yang dipakai
  [$(".mode-picker"), $(".prompt-field"), $("#attachBox"), ...$$("#composer .opt").filter((o) => !$('.seg[data-name="quality"]', o))]
    .forEach((el) => { el.classList.toggle("zip-off", !!p); el.inert = !!p; });
  $("#zipText").innerHTML = p
    ? `<b>${esc(p.title)}</b><span>${p.scenes} scene · ${p.videos} video${p.image_scenes ? ` · ${p.image_scenes} gambar dibuat di Flow${p.master_prompt ? " + master" : ""}` : ""}${p.reference_photos ? ` · ${p.reference_photos} foto wajah/produk dilampirkan` : ""}${p.references ? ` · ${p.references} gambar referensi${p.references_prompt ? ` (${p.references_prompt} dibuat di Flow)` : ""} · maks. ${p.max_inputs} gambar per video` : ""} · ${esc(p.aspect_ratio)} · ${p.duration_min && p.duration_min !== p.duration_max ? `${p.duration_min}–${p.duration_max}` : p.duration} dtk.${p.publish ? ` Publikasi: ${p.publish.platforms.map((k) => ({ youtube: "YouTube", facebook: "Facebook Reels", tiktok: "TikTok" })[k]).join(", ")}${p.publish.thumbnail ? (p.publish.platforms.length ? " + thumbnail" : "thumbnail") : ""} (tab Publikasi).` : ""} Siap masuk antrean.</span>`
    : "<b>Proyek ZIP</b><span>Pilih atau seret ZIP dari skill Story Creator atau Affiliator TikTok.</span>";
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
  const sel = z && zipSelection();
  $("#genLabel").textContent = z ? `Generate ${sel ? sel.videos : z.videos} video` : "Generate";
  if (z) { $("#genCost").textContent = (sel ? sel.credits[ui.quality] : z.credits[ui.quality]) ?? "?"; return; }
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
    const sel = zipSelection();
    const range = sel && !sel.full ? `&scene_from=${sel.lo}&scene_to=${sel.hi}` : "";
    if (sel && !sel.scenes) throw new Error("Tidak ada scene di rentang itu.");
    const r = await api(`/api/imports?quality=${encodeURIComponent(ui.quality)}${range}`, { method: "POST", body: fd });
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
  ui.jobPage = 0;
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
  if (j.image_status === "review" && j.status === "queued") return ["b-review", "Tinjau gambar"];
  if (j.status === "queued" && j.image_status === "pending") return ["b-queued", "Antre gambar"];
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
  } else if (j.image_file && !running) {
    // tahap gambar Flow: tampilkan gambar scene sebelum videonya jadi
    const cap = j.image_status === "review" ? "Gambar jadi · menunggu persetujuan" : j.status === "failed" ? `Gagal di: ${j.step}` : (j.step || "Gambar jadi");
    media = `<img class="img-thumb" src="/uploads/${encodeURIComponent(j.image_file)}" alt="Gambar scene" loading="lazy" decoding="async"><div class="img-cap">${esc(cap)}</div>`;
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

  const stage = j.image_prompt
    ? `<span class="stage-chip ${j.image_status === "done" ? "vid" : "img"}">${j.image_status === "done" ? "Video" : "Gambar"}</span>` : "";
  const meta = stage + [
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
  if (j.image_status === "review" && j.status === "queued" && !running) {
    actions += `<button class="dl-btn primary" data-job-act="img-approve" data-id="${j.id}">Setujui</button>`;
    actions += `<button class="dl-btn" title="Ganti gambar dengan gambar sendiri" data-job-act="edit" data-id="${j.id}">Ganti gambar</button>`;
  }
  if (j.image_prompt && !running) {
    // Video sudah jadi → gambar baru berarti video scene ini dibuat ulang juga (memakai kredit video)
    const redoVideo = j.status === "done" && j.video_file;
    actions += `<button class="dl-btn" title="${redoVideo ? "Buat gambar baru dengan prompt yang sama, lalu video scene ini dibuat ulang. Gambar gratis, video memakai kredit." : "Buat gambar baru dengan prompt yang sama. Gratis, hanya memakai jatah gambar."}" data-job-act="img-regen" data-id="${j.id}">Buat ulang gambar</button>`;
    actions += `<button class="dl-btn" title="Ubah teks prompt untuk gambar (Nano Banana), lalu gambar dibuat ulang${redoVideo ? " dan videonya juga" : ""}." data-job-act="img-edit" data-id="${j.id}">Edit prompt gambar</button>`;
  }
  if (j.manual_scene) actions += `<button class="dl-btn" data-job-act="unassign" data-id="${j.id}">Lepas dari proyek</button>`;
  else if (["failed", "cancelled", "done"].includes(j.status)) {
    // Kartu dengan tahap gambar Flow: tombol ini khusus prompt VIDEO (gambar bisa diganti dengan gambar sendiri)
    const editLabel = j.image_prompt ? "Edit prompt video" : MODES[j.mode]?.slots.length ? "Edit prompt & gambar" : "Edit prompt";
    const editTitle = j.image_prompt ? "Ubah prompt untuk video, atau ganti gambarnya dengan gambar sendiri" : "Ubah prompt video dan gambar bahannya";
    actions += `<button class="dl-btn" title="${editTitle}" data-job-act="edit" data-id="${j.id}">${editLabel}</button>`;
    actions += `<button class="icon-btn" title="Buat ulang video dengan prompt & gambar yang sama (memakai kredit)" data-job-act="retry" data-id="${j.id}">${ICONS.retry}</button>`;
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
  // judul pemutar = baris pertama prompt; kartu ringkas memotong prompt 400 karakter → beri tanda "…"
  openVideo(j.video_file, j.prompt.split("\n")[0] + (j.prompt_cut && !j.prompt.includes("\n") ? "…" : ""));
}

function matchFilter(j) {
  if (ui.filter === "active") return j.status === "queued" || RUN.includes(j.status);
  if (ui.filter === "done") return j.status === "done";
  if (ui.filter === "failed") return j.status === "failed" || j.status === "cancelled";
  if (ui.filter === "review") return j.image_status === "review" && j.status === "queued";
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
      : "Impor proyek ZIP dan buat videonya sebelum menggabungkan scene.";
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
  // Scene satu proyek ZIP tampil berkelompok (urut nomor scene); kelompok & kartu lain diurut terbaru dulu.
  // Waktu kelompok = kartu terbaru di proyek itu (per peringkat), supaya urutan tetap konsisten (transitif) walau
  // satu scene di-"Ulangi" dan waktunya jadi paling baru — dulu kartu bisa teracak.
  const filtered = st.jobs.filter(matchFilter);
  const groupTime = new Map();
  for (const j of filtered) {
    if (!j.project_id || sceneNo(j) == null) continue;
    const key = `${rank(j)}|${j.project_id}`;
    groupTime.set(key, Math.max(groupTime.get(key) ?? -Infinity, j.created));
  }
  const when = (j) => (j.project_id && sceneNo(j) != null ? groupTime.get(`${rank(j)}|${j.project_id}`) : j.created);
  const jobs = filtered.sort((a, b) => {
    if (rank(a) !== rank(b)) return rank(a) - rank(b);
    if (rank(a) === 1) return a.created - b.created;           // antrean: terlama dulu
    const grouped = (j) => j.project_id && sceneNo(j) != null;
    if (grouped(a) && grouped(b) && a.project_id === b.project_id) return sceneNo(a) - sceneNo(b) || b.created - a.created;
    return (when(b) - when(a)) || String(a.project_id || a.id).localeCompare(String(b.project_id || b.id));
  });
  $("#emptyState").classList.toggle("hidden", jobs.length > 0 || (st.merges || []).length > 0);
  if (!jobs.length) {
    const empty = {
      all: ["Belum ada video", "Mulai dengan sebuah prompt atau impor proyek ZIP."],
      active: ["Antrean kosong", "Video yang menunggu atau diproses akan tampil di sini."],
      done: ["Belum ada video selesai", "Video yang siap diputar atau diunduh akan tampil di sini."],
      failed: ["Tak ada video gagal", "Video yang gagal atau dibatalkan akan tampil di sini."],
      review: ["Tak ada gambar yang menunggu", "Gambar yang perlu disetujui sebelum jadi video akan tampil di sini."],
    }[ui.filter];
    setT("#emptyTitle", empty[0]);
    setT("#emptyMessage", empty[1]);
    $("#emptyAction").classList.toggle("hidden", ui.filter !== "all" || !!ui.zip);
  }
  // paginasi: hanya JOBS_PER_PAGE kartu yang dirender (dan video/gambarnya dimuat)
  const pages = Math.max(1, Math.ceil(jobs.length / JOBS_PER_PAGE));
  ui.jobPage = Math.min(Math.max(0, ui.jobPage), pages - 1);
  const first = ui.jobPage * JOBS_PER_PAGE;
  const pageJobs = jobs.slice(first, first + JOBS_PER_PAGE);
  renderPager(pages, first, pageJobs.length, jobs.length);
  const ids = new Set(pageJobs.map((j) => j.id));
  $$(".card", box).forEach((c) => { if (!ids.has(c.dataset.id)) { c.remove(); delete ui.cardSig[c.dataset.id]; } });
  pageJobs.forEach((j, i) => {
    const sig = JSON.stringify([j.status, j.step, j.steps_done, j.video_file, j.profile_name, j.error,
      j.credits_after, j.slot, j.can_redownload, j.resolution_got, j.model_used, j.cost, j.screenshot,
      j.created, j.finished, j.started, j.demo, j.prompt, j.prompt_len, j.project_id, j.scene_id, j.manual_scene, j.prompt_draft,
      j.image_status, j.image_file, j.image_prompt,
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
function renderPager(pages, first, shown, total) {
  const pager = $("#jobPager");
  pager.classList.toggle("hidden", pages <= 1);
  if (pages <= 1) return;
  const key = `${pages}|${ui.jobPage}|${total}`;
  if (pager.dataset.key === key) return;
  pager.dataset.key = key;
  const opts = Array.from({ length: pages }, (_, p) => {
    const a = p * JOBS_PER_PAGE + 1, b = Math.min(total, (p + 1) * JOBS_PER_PAGE);
    return `<option value="${p}" ${p === ui.jobPage ? "selected" : ""}>${a}–${b}</option>`;
  }).join("");
  pager.innerHTML = `<button type="button" class="ghost-btn" data-page-go="-1" ${ui.jobPage ? "" : "disabled"}>‹ Sebelumnya</button>
    <label>Kartu <select class="input" data-page-pick aria-label="Pilih halaman">${opts}</select> dari ${total}</label>
    <button type="button" class="ghost-btn" data-page-go="1" ${ui.jobPage < pages - 1 ? "" : "disabled"}>Berikutnya ›</button>`;
}
document.addEventListener("click", (e) => {
  const go = e.target.closest("[data-page-go]");
  if (!go || !ui.state) return;
  ui.jobPage += Number(go.dataset.pageGo);
  renderResults(ui.state);
  $("#resultsTitle")?.scrollIntoView({ block: "start", behavior: "smooth" });
});
document.addEventListener("change", (e) => {
  if (!e.target.matches("[data-page-pick]") || !ui.state) return;
  ui.jobPage = Number(e.target.value);
  renderResults(ui.state);
});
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
    if (act === "edit") { openSceneEditor(await api(`/api/jobs/${id}`)); return; }   // kartu hanya membawa potongan prompt
    if (act === "img-edit") { openImagePrompt(job); return; }
    if (act === "img-regen") {
      await post(`/api/jobs/${id}/image/regenerate`);
      toast(job.status === "done" && job.video_file ? "Gambar baru sedang dibuat, lalu videonya dibuat ulang." : "Gambar baru sedang dibuat (gratis).", "ok");
    }
    if (act === "img-approve") { await post(`/api/jobs/${id}/image/approve`); toast("Gambar disetujui → lanjut ke video.", "ok"); }
    if (act === "assign") { openSceneAssignment(job); return; }
    if (act === "unassign") { await put(`/api/jobs/${id}/scene`, { project_id: null }); toast("Klip dilepas dari proyek."); }
    if (act === "copy") {
      const full = job.prompt_cut ? (await api(`/api/jobs/${id}`)).prompt : job.prompt;
      await navigator.clipboard.writeText(full); toast("Prompt disalin."); return;
    }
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

/* ---------------- edit prompt gambar (tahap gambar Flow) ---------------- */
function openImagePrompt(job) {
  ui.imageJob = job;
  $("#imagePromptText").value = job.image_prompt || "";
  setT("#imagePromptInfo", [job.project_title, job.scene_id, job.orientation === "portrait" ? "9:16" : "16:9"].filter(Boolean).join(" · "));
  setT("#imagePromptError", "");
  setT("#imagePromptNote", job.status === "done" && job.video_file
    ? "Video scene ini sudah jadi. Setelah gambar baru selesai, videonya dibuat ulang memakai gambar baru (memakai kredit video)."
    : "Pembuatan gambar gratis, hanya memakai jatah gambar akun (maks. 40 per hari).");
  const history = (job.image_history || []).filter(Boolean);
  $("#imageHistoryBox").classList.toggle("hidden", !history.length);
  $("#imageHistory").innerHTML = history.map((name) =>
    `<button type="button" data-history="${esc(name)}" title="Pakai gambar ini lagi"><img src="/uploads/${encodeURIComponent(name)}" alt="Gambar sebelumnya"></button>`).join("");
  $("#imagePromptDialog").showModal();
}
$("#imagePromptClose").onclick = () => $("#imagePromptDialog").close();
$("#imagePromptForm").onsubmit = async (event) => {
  event.preventDefault();
  const job = ui.imageJob;
  try {
    await post(`/api/jobs/${job.id}/image/regenerate`, { image_prompt: $("#imagePromptText").value });
    $("#imagePromptDialog").close();
    toast(job.status === "done" && job.video_file ? "Prompt gambar disimpan · gambar & video dibuat ulang." : "Prompt gambar disimpan · gambar baru sedang dibuat.", "ok");
    refresh();
  } catch (error) { setT("#imagePromptError", error.message); }
};
$("#imageHistory").addEventListener("click", async (event) => {
  const pick = event.target.closest("[data-history]");
  if (!pick) return;
  try {
    await post(`/api/jobs/${ui.imageJob.id}/image/use`, { name: pick.dataset.history });
    $("#imagePromptDialog").close();
    toast("Gambar lama dipakai lagi → video dibuat ulang.", "ok");
    refresh();
  } catch (error) { setT("#imagePromptError", error.message); }
});
$("#approveAll").addEventListener("click", async () => {
  try {
    const r = await post("/api/images/approve-all");
    toast(`${r.approved} gambar disetujui → lanjut ke video.`, "ok");
    refresh();
  } catch (error) { toast(error.message, "err"); }
});

/* ---------------- edit prompt & gambar ---------------- */
// Slot gambar dialog edit: { name } = gambar lama di uploads, { file, url } = gambar baru, null = kosong
const sceneImg = { slots: [], pick: 0, changed: false };

// = max_video_inputs di pengaturan (bawaan 8: batas bahan Omni di Flow, diuji Nov 2026)
const maxIngredients = () => Math.max(3, Number(ui.state?.config?.max_video_inputs) || 8);
function sceneImageLabels(job) {
  const base = MODES[job.mode]?.slots || [];
  if (job.mode !== "ingredients") return base;
  // kartu schema 2.0 bisa berisi sampai 8 gambar → jangan sampai gambar ke-4 dst. hilang saat disimpan
  const have = (Array.isArray(job.images) ? job.images : []).length;
  const max = maxIngredients();
  const n = Math.min(Math.max(max, have), Math.max(base.length, have, job.schema === "2.0" ? max : 0));
  return Array.from({ length: n }, (_, i) => `Bahan ${i + 1}`);
}

function freeSceneImagePreviews() {
  sceneImg.slots.forEach((slot) => { if (slot?.url) URL.revokeObjectURL(slot.url); });
}

function renderSceneImages() {
  const job = ui.editScene;
  const labels = sceneImageLabels(job);
  $("#sceneImages").classList.toggle("hidden", !labels.length);
  if (!labels.length) return;
  setT("#sceneImagesTitle", job.image_prompt ? "Gambar (opsional: ganti dengan gambar sendiri)" : job.mode === "frames" ? "Frame gambar" : "Bahan / referensi");
  setT("#sceneImageHint", job.mode === "frames"
    ? "Klik gambar untuk mengganti. Frame awal wajib, frame akhir opsional."
    : "Klik gambar untuk mengganti, ✕ untuk menghapus. Minimal 1 gambar.");
  setT("#sceneImageCount", `${sceneImg.slots.filter(Boolean).length}/${labels.length}`);
  $("#sceneImageSlots").style.gridTemplateColumns = `repeat(${Math.min(labels.length, 4)},1fr)`;
  $("#sceneImageSlots").classList.toggle("many", labels.length > 4);
  $("#sceneImageSlots").innerHTML = labels.map((label, i) => {
    const slot = sceneImg.slots[i];
    if (slot) {
      const src = slot.url || `/uploads/${encodeURIComponent(slot.name)}`;
      const tag = slot.file ? `${label} · baru` : label;
      return `<div class="slot" data-scene-slot="${i}"><button class="slot-pick" type="button" aria-label="Ganti ${label}"><img src="${src}" alt=""><span class="tag">${esc(tag)}</span></button><button type="button" class="zoom" data-scene-zoom="${i}" title="Perbesar" aria-label="Perbesar ${label}">⤢</button><button type="button" class="rm" data-scene-rm="${i}" aria-label="Hapus ${label}">✕</button></div>`;
    }
    return `<div class="slot" data-scene-slot="${i}"><button class="slot-pick" type="button">
      <svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="2"/><path d="M21 16l-5-5-9 9"/></svg>
      <span>${label}${job.mode === "frames" && i === 1 ? " (opsional)" : ""}</span></button></div>`;
  }).join("");
}

$("#sceneImageSlots").addEventListener("click", (e) => {
  const zoom = e.target.closest("[data-scene-zoom]");
  if (zoom) {
    const slot = sceneImg.slots[Number(zoom.dataset.sceneZoom)];
    if (!slot) return;
    $("#sceneImageZoomImg").src = slot.url || `/uploads/${encodeURIComponent(slot.name)}`;
    $("#sceneImageZoom").showModal();
    return;
  }
  const rm = e.target.closest("[data-scene-rm]");
  if (rm) {
    const i = Number(rm.dataset.sceneRm);
    if (sceneImg.slots[i]?.url) URL.revokeObjectURL(sceneImg.slots[i].url);
    sceneImg.slots[i] = null;
    sceneImg.changed = true;
    renderSceneImages();
    $(`[data-scene-slot="${i}"] .slot-pick`)?.focus();
    return;
  }
  const slot = e.target.closest("[data-scene-slot]");
  if (!slot) return;
  sceneImg.pick = Number(slot.dataset.sceneSlot);
  $("#sceneImageInput").click();
});
$("#sceneImageInput").addEventListener("change", (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  if (!/image\/(png|jpe?g|webp)/.test(file.type)) { setT("#sceneEditError", "Pakai gambar PNG, JPG, atau WEBP."); return; }
  if (file.size > 20 * 1048576) { setT("#sceneEditError", "Gambar lebih dari 20 MB. Pilih gambar yang lebih kecil."); return; }
  const old = sceneImg.slots[sceneImg.pick];
  if (old?.url) URL.revokeObjectURL(old.url);
  sceneImg.slots[sceneImg.pick] = { file, url: URL.createObjectURL(file) };
  sceneImg.changed = true;
  setT("#sceneEditError", "");
  renderSceneImages();
});

function openSceneEditor(job) {
  ui.editScene = job;
  setT("#sceneEditTitle", job.image_prompt ? "Edit prompt video" : sceneImageLabels(job).length ? "Edit prompt & gambar" : "Edit prompt");
  freeSceneImagePreviews();
  const labels = sceneImageLabels(job);
  const names = (Array.isArray(job.images) ? job.images : []).filter(
    (name) => typeof name === "string" && name && !name.includes("/") && !name.includes("\\"));
  sceneImg.slots = labels.map((_, i) => (names[i] ? { name: names[i] } : null));
  sceneImg.changed = false;
  $("#scenePrompt").value = job.prompt_draft || job.prompt || "";
  $("#sceneEditDialog details").open = false;
  const history = [...new Set([job.original_prompt || job.prompt, ...(job.prompt_history || []), job.prompt])].filter(Boolean);
  setT("#sceneOriginal", history.join("\n\n────────\n\n"));
  setT("#sceneEditInfo", [job.project_title, job.scene_id, job.model, MODES[job.mode]?.name].filter(Boolean).join(" · "));
  setT("#sceneFlowError", job.error || "");
  setT("#sceneEditError", "");
  setT("#sceneSaveRetry", job.image_status === "review" && job.status === "queued" ? "Simpan & setujui" : "Simpan & coba ulang");
  renderSceneImages();
  $("#sceneEditDialog").showModal();
}
$("#sceneImageZoomClose").onclick = () => $("#sceneImageZoom").close();
$("#sceneImageZoom").addEventListener("click", (e) => { if (e.target === e.currentTarget) $("#sceneImageZoom").close(); });
$("#sceneEditDialog").addEventListener("close", () => {
  freeSceneImagePreviews();
  sceneImg.slots = [];
});

// Kirim susunan gambar baru ke server (hanya kalau ada yang diubah)
async function saveSceneImages(job) {
  if (!sceneImg.changed) return;
  const filled = sceneImg.slots.filter(Boolean);
  if (job.mode === "frames" && !sceneImg.slots[0]) throw new Error("Isi frame awal dulu.");
  if (job.mode === "ingredients" && !filled.length) throw new Error("Mode Referensi butuh minimal 1 gambar.");
  const form = new FormData();
  const order = [];
  sceneImg.slots.forEach((slot, index) => {   // slot = nomor slot asal → server tahu persis slot gambar scene
    if (!slot) return;
    if (slot.file) {
      order.push({ file: form.getAll("files").length, slot: index });
      form.append("files", slot.file, slot.file.name);
    } else order.push({ keep: slot.name, slot: index });
  });
  form.append("order", JSON.stringify(order));
  const r = await api(`/api/jobs/${job.id}/images`, { method: "PUT", body: form });
  // setelah tersimpan, slot menunjuk ke file di server supaya simpan ulang tidak mengunggah dua kali
  freeSceneImagePreviews();
  sceneImg.slots = sceneImageLabels(job).map((_, i) => (r.images[i] ? { name: r.images[i] } : null));
  sceneImg.changed = false;
  renderSceneImages();   // pratinjau blob: sudah dicabut → tampilkan gambar dari server (kalau simpan prompt gagal)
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
  const imagesChanged = sceneImg.changed;
  ui.savingScene = true;
  setT("#sceneEditError", "");
  try {
    await saveSceneImages(job);
    const r = retry ? await post(`/api/jobs/${job.id}/retry`, { prompt }) : await put(`/api/jobs/${job.id}/prompt`, { prompt });
    if (ui.editScene === job) $("#sceneEditDialog").close();
    const what = imagesChanged ? "prompt & gambar" : "prompt";
    toast(r?.approved ? `Gambar disetujui · ${what} disimpan, lanjut ke video.`
      : retry ? `Scene masuk antrean dengan ${what} baru.` : `Draf ${what} disimpan.`, "ok");
    await refresh();
  } catch (error) { if (ui.editScene === job) setT("#sceneEditError", error.message); }
  finally { ui.savingScene = false; }
}
$("#sceneSaveDraft").onclick = () => saveScene(false);
$("#sceneEditForm").onsubmit = (event) => { event.preventDefault(); saveScene(true); };

/* ---------------- accounts ---------------- */
// akun yang pernah ditolak Flow dilewati sampai hitungannya dinolkan (Pengaturan: skip_rejected_accounts)
const resting = (p) => ui.state?.config?.skip_rejected_accounts !== false && (p.flow_rejects || 0) > 0;
function accStatus(p, cost) {
  const out = [];
  if (p.in_use) out.push(["p-gold", "Sedang dipakai"]);
  if (p.login_open) out.push(["p-blue", "Menunggu login… (terdeteksi otomatis)"]);
  if (p.status === "checking") out.push(["p-blue", "Mengecek…"]);
  if (p.cleaning != null) out.push(["p-blue", p.cleaning < 0 ? "Antre hapus project Flow" : `Menghapus project Flow… ${p.cleaning} terhapus`]);
  if (!p.enabled) out.push(["p-mute", "Nonaktif"]);
  else if (p.logged_in === false) out.push(["p-bad", "Belum login"]);
  else if (p.depleted) out.push(["p-bad", "Kredit habis"]);
  else if (resting(p)) out.push(["p-warn", "Diistirahatkan (ditolak Flow)"]);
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
function whenLabel(t) {
  if (!t) return "—";
  const d = new Date(t * 1000), now = new Date();
  const hm = d.toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === now.toDateString() ? `hari ini ${hm}` : `${d.toLocaleDateString("id-ID", { day: "numeric", month: "short" })} ${hm}`;
}
function renderRejects(st) {
  const box = $("#accRejects");
  if (!box) return;
  const order = new Map(st.profiles.map((p, i) => [p.id, i + 1]));
  const rows = st.profiles.filter((p) => (p.flow_rejects || 0) > 0)
    .sort((a, b) => (b.flow_rejects - a.flow_rejects) || ((a.flow_ok || 0) - (b.flow_ok || 0)));
  box.classList.toggle("hidden", rows.length === 0);
  const markup = rows.map((p) => `
    <div class="rej-row">
      <span class="rej-no">#${order.get(p.id)}</span>
      <span class="rej-name"><b>${esc(p.name)}</b><small>${esc(p.email || "email belum terbaca")}</small></span>
      <span class="rej-count"><b>${p.flow_rejects}x</b> ditolak</span>
      <span class="rej-ok">${p.flow_ok || 0} berhasil</span>
      <span class="rej-last">terakhir ${whenLabel(p.flow_reject_last)}</span>
      <span class="rej-act">${p.login_open
        ? `<button class="btn btn-primary" data-acc="login-done" data-id="${p.id}">${ICONS.check}Selesai login</button>`
        : `<button class="btn btn-ghost" data-acc="login" data-id="${p.id}" ${p.in_use ? "disabled" : ""}>${ICONS.login}Login ulang</button>`}
        <button class="icon-btn" title="Nolkan hitungan akun ini" data-acc="reset-rejects" data-id="${p.id}">${ICONS.refresh}</button></span>
    </div>`).join("");
  if (ui.rejectsMarkup !== markup) { $("#accRejList").innerHTML = markup; ui.rejectsMarkup = markup; }
}
function renderAccounts(st) {
  const cost = st.totals.cost;
  renderRejects(st);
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
      <div class="acc-meta"><b>${p.videos_made || 0} video</b><small>dicek ${ago(p.last_checked)}</small>${p.flow_rejects ? `<span class="pill p-bad" title="Ditolak Flow (aktivitas tidak biasa/server sibuk) sejak login terakhir. Selama hitungan belum dinolkan, akun ini tidak dipakai generate (kalau sakelar di Pengaturan aktif). Login ulang atau klik Nolkan untuk memakainya lagi.">Ditolak Flow ${p.flow_rejects}x · tidak dipakai</span>` : ""}${p.reset_daily || p.reset_at ? `<span class="acc-reset">${ICONS.clock}${p.reset_daily ? `Kredit diperbarui setiap hari pukul ${esc(p.reset_daily)}` : `Kredit direset ${resetLabel(p.reset_at)}`}</span>` : ""}</div>
      <div class="acc-actions">
        ${p.login_open
          ? `<button class="btn btn-primary" data-acc="login-done" data-id="${p.id}">${ICONS.check}Selesai login</button>`
          : `<button class="btn btn-ghost" data-acc="login" data-id="${p.id}" ${p.in_use ? "disabled" : ""}>${ICONS.login}Login</button>`}
        <button class="icon-btn" title="Cek kredit" data-acc="check" data-id="${p.id}">${ICONS.refresh}</button>
        ${p.cleaning != null
          ? `<button class="icon-btn danger" title="Hentikan hapus project" data-acc="stop-projects" data-id="${p.id}">${ICONS.stop}</button>`
          : `<button class="icon-btn danger" title="Hapus semua project di Flow akun ini" data-acc="del-projects" data-id="${p.id}" ${p.login_open ? "disabled" : ""}>${ICONS.folderX}</button>`}
        <button class="icon-btn" title="${p.enabled ? "Nonaktifkan" : "Aktifkan"}" data-acc="toggle" data-id="${p.id}" style="${p.enabled ? "color:var(--green)" : ""}">${ICONS.power}</button>
        <button class="icon-btn" title="Naikkan urutan" data-acc="up" data-id="${p.id}">${ICONS.up}</button>
        <button class="icon-btn" title="Turunkan urutan" data-acc="down" data-id="${p.id}">${ICONS.down}</button>
        <button class="icon-btn danger" title="Hapus akun" data-acc="delete" data-id="${p.id}">${ICONS.trash}</button>
      </div>
    </div>`).join("");
  const cleaning = st.profiles.some((p) => p.cleaning != null);
  $("#stopProjectsBtn")?.classList.toggle("hidden", !cleaning);
  if (ui.accountsMarkup !== markup) {
    const action = list.contains(document.activeElement) ? document.activeElement.dataset : null;
    list.innerHTML = markup;
    ui.accountsMarkup = markup;
    if (action?.acc) $$("[data-acc]", list).find((button) => button.dataset.acc === action.acc && button.dataset.id === action.id)?.focus();
  }
}
async function accClick(e) {
  const b = e.target.closest("[data-acc]");
  if (!b) return;
  const id = b.dataset.id, act = b.dataset.acc;
  const p = ui.state.profiles.find((x) => x.id === id);
  try {
    if (act === "login") { await post(`/api/profiles/${id}/login`); toast("Chrome dibuka. Setelah login, klik 'Selesai login'.", "ok"); }
    if (act === "login-done") { await post(`/api/profiles/${id}/login-done`); toast(`Menutup Chrome & mengecek ${p.name}…`, "ok"); }
    if (act === "check") { await post(`/api/profiles/${id}/check`); toast(`Mengecek kredit ${p.name}…`); }
    if (act === "del-projects") {
      const ans = await confirmBox("Hapus semua project Flow di akun ini?",
        `Semua project di Google Flow akun "${p.name}"${p.email ? ` (${p.email})` : ""} dihapus permanen, termasuk project yang dibuat di luar Kolak Durian, beserta klip dan gambarnya di Flow. Video yang sudah terunduh di PC tetap aman. Akun ini tidak dipakai generate selama proses berjalan.`,
        "Hapus semua project", "Saya paham, project yang dihapus tidak bisa dikembalikan");
      if (!ans) return;
      if (!ans.checked) { toast("Centang dulu kotak 'Saya paham' untuk melanjutkan.", "err"); return; }
      const r = await post(`/api/profiles/${id}/delete-projects`);
      toast(r.queued ? `Menghapus semua project Flow di ${p.name}…` : `${p.name} sudah antre/sedang dihapus.`, "ok");
    }
    if (act === "stop-projects") { await post("/api/profiles/delete-projects-stop", { id }); toast(`Hapus project ${p.name} dihentikan.`); }
    if (act === "reset-rejects") { await post(`/api/profiles/${id}/reset-rejects`); toast(`Hitungan ditolak ${p.name} dinolkan.`, "ok"); }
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
}
$("#accList").addEventListener("click", accClick);
$("#accRejects")?.addEventListener("click", accClick);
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
    if (a === "stop-rest") { await post("/api/worker/stop-rest", {}); toast("Jeda aman dihentikan. Antrean lanjut sekarang.", "ok"); refresh(); return; }
    if (a === "upload-zip") $("#zipInput").click();
    if (a === "close-modal") $("#addModal").classList.add("hidden");
    if (a === "confirm-add") {
      const name = $("#accName").value.trim();
      $("#addModal").classList.add("hidden");
      await post("/api/profiles", { name, login: true });
      toast("Chrome dibuka. Masuk ke Google sampai Flow terbuka, lalu klik Selesai login.", "ok");
      go("accounts");
    }
    if (a === "uninstall") { openUninstall(); return; }
    if (a === "import-old") {
      const c = await api("/api/import-old");
      if (!c.candidates.length) { toast("Kolak Durian versi lama tidak ditemukan di Downloads, Desktop, atau Documents.", "err"); return; }
      const src = c.candidates[0];
      if (!(await confirmBox("Impor dari Kolak Durian versi lama?", `${src.accounts} akun akan dibawa dari versi yang terakhir digunakan. Data di versi ini akan ditimpa, lalu Kolak Durian dimulai ulang.`, "Impor"))) return;
      if (await window.flushVideoEditorDraft?.() === false) throw new Error("Draf belum tersimpan. Simpan ulang di Editor Video sebelum mengimpor.");
      await window.flushPublishDraft?.();
      const r = await post("/api/import-old", { path: src.path });
      toast(`${r.accounts} akun diimpor. Kolak Durian dimulai ulang…`, "ok");
      return;
    }
    if (a === "check-all") { await post("/api/profiles/check-all"); toast("Mengecek kredit semua akun…"); }
    if (a === "delete-projects-all") {
      const ans = await confirmBox("Hapus semua project Flow di SEMUA akun?",
        "Semua project di Google Flow setiap akun yang aktif & sudah login dihapus permanen, termasuk project yang dibuat di luar Kolak Durian, beserta klip dan gambarnya di Flow. Video yang sudah terunduh di PC tetap aman. Akun yang sedang generate menunggu sampai selesai, lalu dikerjakan bergantian.",
        "Hapus semua project", "Saya paham, project yang dihapus tidak bisa dikembalikan");
      if (!ans) return;
      if (!ans.checked) { toast("Centang dulu kotak 'Saya paham' untuk melanjutkan.", "err"); return; }
      const r = await post("/api/profiles/delete-projects-all");
      toast(r.queued ? `Menghapus project Flow di ${r.queued} akun…` : "Tidak ada akun aktif yang sudah login.", r.queued ? "ok" : "err");
    }
    if (a === "delete-projects-stop") { const r = await post("/api/profiles/delete-projects-stop"); toast(`Hapus project dihentikan (${r.stopped} akun).`); }
    if (a === "skill-download") {
      if (b.disabled) return;
      b.disabled = true;
      b.textContent = "Mengunduh…";
      try {
        const r = await post(`/api/skill/download?kind=${encodeURIComponent(b.dataset.kind || "story")}`);
        toast(`Skill v${r.version} tersimpan di Downloads (${r.name}).`, "ok");
      } catch (error) { toast(error.message, "err"); }
      finally { b.disabled = false; b.textContent = "Unduh skill"; }
      return;
    }
    if (a === "send-log") {
      if (b.disabled) return;
      if (!(await confirmBox("Kirim log ke admin?", "Log aktivitas dan screenshot error terakhir dikirim supaya masalahnya bisa diperbaiki. Tanpa password; email akun disamarkan.", "Kirim log"))) return;
      b.disabled = true;
      const label = b.querySelector("b");
      if (label) label.textContent = "Mengirim…";
      try {
        const r = await post("/api/send-log");
        toast(r && r.ok ? "Log terkirim. Kabari admin bahwa log sudah dikirim." : `Log gagal dikirim: ${(r && r.error) || "coba lagi"}`, r && r.ok ? "ok" : "err");
      } finally {
        b.disabled = false;
        if (label) label.textContent = "Kirim log";
      }
      return;
    }
    if (a === "reset-depleted") { await post("/api/profiles/reset-depleted"); toast("Status 'habis' direset.", "ok"); }
    if (a === "reset-rejects-all") { await post("/api/profiles/reset-rejects-all"); toast("Semua hitungan ditolak dinolkan.", "ok"); ui.rejectsMarkup = null; }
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
      const busy = Boolean(ui.state?.worker?.busy || ui.state?.worker?.queued);
      if (!(await confirmBox("Keluar aplikasi?", busy ? "Masih ada video yang diproses/antre. Keluar sekarang akan menghentikannya." : "Aplikasi akan ditutup.", "Keluar"))) return;
      if (await window.flushVideoEditorDraft?.() === false) {
        toast("Draf Editor Video belum tersimpan. Simpan ulang draf, lalu coba keluar lagi.", "err");
        return;
      }
      await window.flushPublishDraft?.();   // suntingan tab Publikasi yang belum tersimpan (jeda 0,7 dtk)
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
    if (el.type === "number" && el.value.trim() === "") return;   // kosong → nilai lama tetap dipakai (bukan 0)
    body[el.name] = el.type === "checkbox" ? el.checked : el.type === "number" ? Number(el.value) : el.value;
  });
  // kolom dikosongkan → tidak dikirim (nilai lama tetap), bukan diam-diam jadi 10 / 1
  if (body.default_duration_sec !== undefined) body.default_duration_sec = Math.min(15, Math.max(1, body.default_duration_sec || 10));
  if (body.max_parallel !== undefined) body.max_parallel = Math.min(6, Math.max(1, body.max_parallel || 1));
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
  // di Editor Video server mengirim state ringkas; worker tetap disimpan untuk peringatan tombol Keluar
  ui.state = compact ? { ...ui.state, license: st.license, version: st.version, worker: { ...(ui.state?.worker || {}), ...(st.worker || {}) } } : st;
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
  const ready = st.profiles.filter((p) => p.enabled && !p.depleted && p.logged_in !== false && !resting(p)
    && (p.credits == null || p.credits >= t.cost)).length;

  $("#chipRunning").textContent = `${running}/${w.max_parallel}`;
  $("#chipQueue").textContent = w.rest_until
    ? `${w.queued} · jeda s/d ${new Date(w.rest_until * 1000).toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit" })}`
    : w.queued;
  $("#restStop").classList.toggle("hidden", !w.rest_until);
  $("#chipCredits").textContent = t.credits ?? "—";
  setT("#chipDone", done);
  setT("#chipReady", ready);
  $("#noteParallel").textContent = w.max_parallel;

  $("#cntAll").textContent = jobs.length;
  $("#cntActive").textContent = active;
  $("#cntDone").textContent = done;
  $("#cntFailed").textContent = failed;
  const reviewing = jobs.filter((j) => j.image_status === "review" && j.status === "queued").length;
  $("#cntReview").textContent = reviewing;
  $("#tabReview").classList.toggle("hidden", !reviewing && ui.filter !== "review");
  $("#approveAll").classList.toggle("hidden", !reviewing);
  $("#approveAll").textContent = `Setujui semua (${reviewing})`;
  if (!reviewing && ui.filter === "review") setFilter("all");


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
const SKILL_CARDS = [
  { kind: "story", prefix: "#skill", text: "Pembuat ZIP proyek untuk Claude, ChatGPT, atau Muse.ai" },
  { kind: "affiliate", prefix: "#skillAff", text: "Video promosi produk 9:16 dari foto wajah dan produk Anda" },
];

function renderSkill(skills) {
  for (const card of SKILL_CARDS) {
    const skill = (skills || {})[card.kind];
    const ok = Boolean(skill && skill.url);
    setT(`${card.prefix}Version`, ok && skill.version ? `v${skill.version}` : "");
    const kb = ok && skill.size ? `${Math.max(1, Math.round(skill.size / 1024))} KB` : "";
    setT(`${card.prefix}Meta`, ok ? [card.text, kb].filter(Boolean).join(" · ")
                                 : "Skill belum tersedia di server. Hubungi admin.");
    $(`${card.prefix}Btn`).disabled = !ok;
  }
}

function renderLicense(L) {
  renderSkill(L.skills || (L.skill ? { story: L.skill } : {}));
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
  if (gated) {   // <dialog> modal tampil di "top layer" → tetap di atas layar blokir/lisensi kalau tidak ditutup
    for (const id of ["#mergeDialog", "#veExportDialog", "#veProjectDialog", "#sceneEditDialog", "#imagePromptDialog",
                      "#sceneImageZoom", "#assignSceneDialog", "#uninstallDialog"]) {
      const d = $(id);
      if (d?.open) d.close();
    }
  }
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
  renderUpdateNote(up?.changelog || (mandatory ? "Pasang pembaruan untuk melanjutkan menggunakan Kolak Durian." : "Versi baru Kolak Durian siap dipasang."));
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
    await window.flushPublishDraft?.();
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

/* ---------------- uninstall dari aplikasi (Pengaturan → Data) ---------------- */
function unPick() {
  const choice = document.querySelector('input[name="unChoice"]:checked').value;
  const remove = choice === "remove";
  document.querySelectorAll(".un-choice").forEach((el) => el.classList.toggle("on", el.dataset.c === choice));
  $("#unExtra").classList.toggle("hidden", !remove);
  $("#unGo").classList.toggle("danger", remove);
  $("#unGo").textContent = remove ? "Hapus data & uninstall" : "Uninstall";
  $("#unGo").disabled = !$("#uninstallDialog").dataset.ok || (remove && !$("#unSure").checked);
}

async function openUninstall() {
  const dlg = $("#uninstallDialog");
  $("#uninstallForm").reset();
  $("#unError").textContent = "";
  dlg.dataset.ok = "";
  $("#unBusy").classList.add("hidden");
  unPick();
  dlg.showModal();
  try {
    const info = await api("/api/uninstall");
    if (!info.available) {
      $("#unError").textContent = "Uninstall dari sini hanya untuk Kolak Durian yang dipasang dengan installer.";
    } else {
      dlg.dataset.ok = "1";
    }
    if (info.active_jobs) {
      $("#unBusy").textContent = `Masih ada ${info.active_jobs} video yang antre atau sedang dibuat. Prosesnya akan berhenti kalau Anda lanjut uninstall.`;
      $("#unBusy").classList.remove("hidden");
    }
  } catch (e) {
    $("#unError").textContent = e.message;
  }
  unPick();
}

document.querySelectorAll('#uninstallForm input').forEach((i) => i.addEventListener("change", unPick));
$("#unCancel").addEventListener("click", () => $("#uninstallDialog").close());
$("#uninstallForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const remove = document.querySelector('input[name="unChoice"]:checked').value === "remove";
  $("#unGo").disabled = true;
  $("#unGo").textContent = "Memulai uninstall…";
  try {
    await post("/api/uninstall", { remove_data: remove, remove_videos: remove && $("#unVideos").checked });
    $("#uninstallForm").innerHTML = `<h3>Menghapus Kolak Durian…</h3><p class="muted">${remove ? "Aplikasi dan datanya" : "Aplikasinya"} sedang dihapus. Jendela ini akan tertutup sendiri.</p>`;
  } catch (e) {
    $("#unError").textContent = e.message;
    unPick();
  }
});
