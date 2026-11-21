"use strict";

const statusNote = document.querySelector("#handoffStatus");
const errorNote = document.querySelector("#handoffError");
const setup = document.querySelector("#handoffSetup");
const retry = document.querySelector("#handoffRetry");
const copy = document.querySelector("#handoffCopy");
const downloads = document.querySelector("#handoffDownloads");
const names = { muse: "Muse", gemini: "Gemini" };
const hash = location.hash.slice(1);
const showOnly = hash.startsWith("show=");
const draftToken = showOnly ? hash.slice(5) : hash;
const validToken = /^[A-Za-z0-9_-]{43}$/.test(draftToken);
let draft;
let deadline;
let inProgress = false;
let loading = false;

async function post(path, body = {}) {
  const response = await fetch(path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail);
  return data;
}

function report(status) {
  post("/api/browser-ai/report", { token: draftToken, status }).catch(() => {});
}

function showResult(status) {
  clearTimeout(deadline);
  inProgress = false;
  if (status === "ok") {
    statusNote.textContent = "Draf siap diperiksa di tab AI yang terbuka. Pilih model jika ada, lalu kirim saat siap.";
    retry.classList.add("hidden");
    copy.classList.add("hidden");
    downloads.replaceChildren();
    draft = null;
    report("ready");
    return;
  }
  const descriptions = {
    composer: "Draf belum bisa diisi. Login di tab AI jika diminta, lalu kembali ke sini untuk mencoba lagi.",
    existing: "Sudah ada draf di tab AI. Periksa atau kosongkan draf itu sebelum mencoba lagi.",
    image: "Prompt sudah diisi. Periksa lampiran di tab AI. Unduh gambar dari sini jika lampirannya belum lengkap.",
    prompt: "Prompt belum bisa dikonfirmasi. Periksa isi draf di tab AI sebelum mengirim.",
    error: "Draf belum bisa dikonfirmasi. Periksa tab AI atau coba lagi.",
  };
  const state = Object.hasOwn(descriptions, status) ? status : "error";
  statusNote.textContent = descriptions[state];
  report(state);
  if (!draft) return;
  retry.classList.remove("hidden");
  copy.classList.remove("hidden");
  downloads.replaceChildren(...draft.images.map(({ name, base64 }) => {
    const link = document.createElement("a");
    link.className = "ghost-btn";
    link.textContent = name.includes("storyboard") ? "Unduh storyboard" : `Unduh ${name}`;
    link.href = `data:image/jpeg;base64,${base64}`;
    link.download = name;
    return link;
  }));
}

function showWindowResult(status) {
  clearTimeout(deadline);
  const descriptions = {
    shown: "Tab draf ditampilkan. Periksa isi dan kirim saat siap.",
    handoff: "Halaman persiapan draf ditampilkan.",
    missing: "Tab draf sudah tidak tersedia. Kembali ke editor Kolak Durian dan siapkan draf baru.",
    error: "Tab draf belum bisa ditampilkan. Periksa jendela Chrome untuk layanan ini.",
  };
  statusNote.textContent = Object.hasOwn(descriptions, status) ? descriptions[status] : descriptions.error;
}

function startDraft() {
  if (!draft || inProgress) return;
  inProgress = true;
  errorNote.textContent = "";
  retry.classList.add("hidden");
  copy.classList.add("hidden");
  downloads.replaceChildren();
  statusNote.textContent = `Menyiapkan draf di ${names[draft.provider]}…`;
  window.postMessage({ channel: "kd-browser-draft", action: "fill", ticket: draftToken, draft }, location.origin);
  deadline = setTimeout(() => showResult("error"), 45000);
}

window.addEventListener("message", async (event) => {
  if (event.source !== window || event.origin !== location.origin || event.data?.channel !== "kd-browser-extension") return;
  if (event.data.action === "result" && inProgress && !showOnly) showResult(event.data.status);
  if (event.data.action === "shown" && loading && showOnly) showWindowResult(event.data.status);
  if (event.data.action !== "ready" || loading || !validToken) return;
  loading = true;
  clearTimeout(setupDeadline);
  setup.classList.add("hidden");
  if (showOnly) {
    statusNote.textContent = "Menampilkan tab draf…";
    window.postMessage({ channel: "kd-browser-draft", action: "show", ticket: draftToken }, location.origin);
    deadline = setTimeout(() => showWindowResult("error"), 10000);
    return;
  }
  try {
    draft = await post("/api/browser-ai/take", { token: draftToken });
    history.replaceState(null, "", location.pathname);
    startDraft();
  } catch (error) {
    statusNote.textContent = error.message || "Draf belum bisa dibuka.";
    report("error");
  }
});

const setupDeadline = setTimeout(() => {
  statusNote.textContent = "Ekstensi Kolak Durian belum aktif di profil Chrome ini.";
  setup.classList.remove("hidden");
  if (!showOnly) report("setup");
}, 2300);

if (validToken) {
  window.postMessage({ channel: "kd-browser-draft", action: "check" }, location.origin);
} else {
  clearTimeout(setupDeadline);
  statusNote.textContent = "Siapkan draf baru dari editor scene Kolak Durian.";
}

retry.onclick = startDraft;
copy.onclick = async () => {
  if (!draft) return;
  try {
    await navigator.clipboard.writeText(draft.prompt);
    errorNote.textContent = "";
    statusNote.textContent = "Prompt disalin. Tempel ke draf AI yang terbuka.";
  } catch {
    errorNote.textContent = "Clipboard tidak bisa diakses di profil Chrome ini.";
  }
};
document.querySelector("#handoffReload").onclick = () => location.reload();
document.querySelector("#handoffFolder").onclick = async () => {
  try { await post("/api/browser-ai/extension-folder"); }
  catch (error) { errorNote.textContent = error.message; }
};
