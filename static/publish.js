/* Tab Publikasi: thumbnail (dibuat di Flow) + judul/deskripsi/hashtag/tag dari publish.json di ZIP.
   Memakai helper global dari app.js: $, esc, api, post, toast. */
(() => {
  const PLATFORM = {
    youtube: { label: "YouTube", hint: "Judul, deskripsi, hashtag & tag untuk video YouTube / Shorts." },
    facebook: { label: "Facebook Reels", hint: "Judul & deskripsi (caption) untuk Reels Facebook." },
    tiktok: { label: "TikTok Affiliate", hint: "Nama & deskripsi produk serta hashtag untuk keranjang kuning." },
  };
  const FIELDS = {
    youtube: [["title", "Judul", 2], ["description", "Deskripsi", 9], ["hashtags", "Hashtag", 2], ["tags", "Tag", 3]],
    facebook: [["title", "Judul", 2], ["description", "Deskripsi / caption", 8], ["hashtags", "Hashtag", 2]],
    tiktok: [["product_name", "Nama produk", 2], ["product_description", "Deskripsi produk", 9], ["hashtags", "Hashtag produk", 2]],
  };
  const THUMB_STATUS = {
    pending: ["Menunggu antrean", "wait"], running: ["Sedang dibuat di Flow…", "run"],
    done: ["Siap", "ok"], failed: ["Gagal", "err"],
  };
  const pub = { projects: [], limits: {}, current: null, tab: null, timer: null, saveTimer: null, pending: {},
                saving: 0, edits: 0, promptDraft: {}, savePromise: null };
  // pub.pending = { project_id: { platform: { kolom: teks } } } — draf PER PROYEK, jadi suntingan proyek A tidak
  // pernah terkirim ke proyek B walau dropdown diganti / simpan gagal
  const hasPending = (id) => (id ? !!pub.pending[id] : Object.keys(pub.pending).length > 0);
  const page = () => $("#page-publish");
  const project = () => pub.projects.find((p) => p.project_id === pub.current);
  const keyOf = (id) => encodeURIComponent(pub.projects.find((p) => p.project_id === id)?.key || "");

  // sama dengan publish.hashtags() di server: dipisah spasi/koma, # di depan, tanpa tanda baca, tanpa duplikat
  function hashtagList(text) {
    const seen = new Set();
    return text.split(/[\s,]+/).map((w) => w.replace(/^#+/, "").replace(/[^\p{L}\p{N}_]/gu, "")).filter((t) => {
      const k = t.toLowerCase();
      if (!t || seen.has(k)) return false;
      seen.add(k);
      return true;
    });
  }

  const asText = (platform, key, data) => {
    const v = data?.[key];
    if (key === "hashtags") return (v || []).join(" ");
    if (key === "tags") return (v || []).join(", ");
    return v || "";
  };
  function counter(platform, key, text) {
    const lim = pub.limits[platform] || {};
    if (key === "hashtags") {
      const n = hashtagList(text).length;
      return { label: `${n} hashtag`, over: lim.hashtags ? n > lim.hashtags : false, max: lim.hashtags };
    }
    if (key === "tags") {
      const n = text.split(",").map((t) => t.trim()).filter(Boolean).join(",").length;
      return { label: `${n}/${lim.tags_chars || 500} karakter`, over: n > (lim.tags_chars || 500) };
    }
    const max = lim[key];
    return { label: max ? `${text.length}/${max}` : `${text.length} karakter`, over: max ? text.length > max : false };
  }

  async function load(keep = true) {
    const edits = pub.edits;
    const r = await api("/api/publish");
    const fresh = r.projects || [];
    // ada suntingan yang belum / sedang disimpan, atau baru tersimpan setelah permintaan ini dikirim: teks platform
    // proyek ini jangan ditimpa data lama dari server (thumbnail tetap diperbarui)
    if (hasPending(pub.current) || pub.saving || edits !== pub.edits) {
      const local = project();
      const i = fresh.findIndex((p) => p.project_id === local?.project_id);
      if (local && i >= 0) for (const k of ["youtube", "facebook", "tiktok"]) if (local[k]) fresh[i][k] = local[k];
    }
    pub.projects = fresh;
    pub.limits = r.limits || {};
    if (!keep || !project()) pub.current = pub.projects[0]?.project_id || null;
    render();
    schedule();
  }
  function schedule() {
    clearTimeout(pub.timer);
    const busy = pub.projects.some((p) => ["pending", "running"].includes(p.thumbnail?.status));
    if (busy && page()?.classList.contains("active")) pub.timer = setTimeout(() => load().catch(() => {}), 3000);
  }

  function render() {
    const sel = $("#pubProject");
    sel.innerHTML = pub.projects.map((p) => `<option value="${esc(p.project_id)}" ${p.project_id === pub.current ? "selected" : ""}>${esc(p.title)}</option>`).join("");
    sel.disabled = !pub.projects.length;
    const p = project();
    $("#pubEmpty").classList.toggle("hidden", !!p);
    $("#pubWrap").classList.toggle("hidden", !p);
    if (!p) return;
    if (!p.platforms.includes(pub.tab)) pub.tab = p.platforms[0] || null;
    $("#pubMeta").textContent = `${p.videos_done}/${p.videos} video selesai` + (p.zip_name ? ` · ZIP “${p.zip_name}”` : "");
    renderThumb(p);
    renderTabs(p);
    renderPanel(p);
  }

  function renderThumb(p) {
    const box = $("#pubThumb");
    if (box.dataset.key === p.project_id && document.activeElement?.id === "pubPrompt") return;  // sedang mengetik prompt
    box.dataset.key = p.project_id;
    const t = p.thumbnail;
    if (!t) {
      box.innerHTML = `<div class="pub-thumb-empty"><b>Tanpa thumbnail</b><span>ZIP ini tidak berisi <code>thumbnail.prompt</code> di publish.json.</span></div>`;
      return;
    }
    let [label, kind] = THUMB_STATUS[t.status] || ["—", "wait"];
    if (t.status === "pending" && t.wait) label = t.wait;   // mis. "Menunggu gambar referensi 'char_01'…"
    const portrait = t.aspect_ratio === "9:16";
    const img = t.status === "done" && t.file
      ? `<img src="/uploads/${encodeURIComponent(t.file)}" alt="Thumbnail ${esc(p.title)}">`
      : `<div class="pub-thumb-wait">${t.status === "failed" ? "Thumbnail gagal dibuat" : esc(label)}</div>`;
    const history = (t.history || []).map((h) => `<button type="button" class="pub-hist" data-pub-use="${esc(h)}" title="Pakai thumbnail ini lagi"><img src="/uploads/${encodeURIComponent(h)}" alt="" loading="lazy"></button>`).join("");
    const editing = !!box.querySelector("details.pub-prompt[open]") || pub.promptDraft[p.project_id] !== undefined;
    box.innerHTML = `
      <div class="pub-thumb-head"><b>Thumbnail</b><span class="pub-status s-${kind}">${esc(label)}</span><span class="muted">${esc(t.aspect_ratio || "16:9")}</span></div>
      <div class="pub-thumb-img ${portrait ? "portrait" : ""}">${img}</div>
      ${t.status === "failed" && t.error ? `<p class="pub-error">${esc(t.error)}</p>` : ""}
      <div class="pub-thumb-actions">
        <button type="button" class="primary-btn" data-pub="download" ${t.status === "done" ? "" : "disabled"}>Unduh</button>
        <button type="button" class="ghost-btn" data-pub="remake" ${["pending", "running"].includes(t.status) ? "disabled" : ""}>Buat ulang</button>
      </div>
      ${history ? `<div class="pub-hist-row"><span class="muted">Sebelumnya</span>${history}</div>` : ""}
      <details class="pub-prompt" ${editing ? "open" : ""}><summary>Prompt thumbnail</summary>
        <textarea id="pubPrompt" rows="6">${esc(pub.promptDraft[p.project_id] ?? t.prompt ?? "")}</textarea>
        <button type="button" class="ghost-btn" data-pub="remake-prompt" ${["pending", "running"].includes(t.status) ? "disabled" : ""}>Buat dengan prompt ini</button>
      </details>`;
  }

  function renderTabs(p) {
    $("#pubTabs").innerHTML = p.platforms.map((k) => `<button type="button" data-pub-tab="${k}" class="${k === pub.tab ? "on" : ""}">${esc(PLATFORM[k].label)}</button>`).join("");
  }

  function renderPanel(p) {
    const k = pub.tab;
    const panel = $("#pubPanel");
    if (!k) { panel.innerHTML = `<div class="empty small"><b>Tidak ada teks</b><span>publish.json hanya berisi thumbnail.</span></div>`; return; }
    // sedang mengetik / suntingan belum tersimpan → jangan diganti isi dari server
    if (panel.dataset.key === `${p.project_id}|${k}` && (panel.contains(document.activeElement)
        || hasPending(p.project_id) || pub.saving)) return;
    panel.dataset.key = `${p.project_id}|${k}`;
    const data = p[k] || {};
    panel.innerHTML = `
      <div class="pub-panel-head"><p class="muted">${esc(PLATFORM[k].hint)}</p>
        <div class="pub-panel-actions"><span class="pub-saved muted" id="pubSaved">${data.edited ? "Sudah disunting" : "Dari ZIP"}</span>
        <button type="button" class="ghost-btn" data-pub="copy-all">Salin semua</button></div></div>
      ${FIELDS[k].map(([key, label, rows]) => {
        const text = asText(k, key, data);
        const c = counter(k, key, text);
        return `<div class="pub-field">
          <div class="pub-field-head"><label for="pub-${key}">${esc(label)}</label>
            <span class="pub-count ${c.over ? "over" : ""}" data-count="${key}">${esc(c.label)}</span>
            <button type="button" class="link-btn" data-pub-copy="${key}">Salin</button></div>
          <textarea id="pub-${key}" data-field="${key}" rows="${rows}" placeholder="${key === "hashtags" ? "#contoh #hashtag" : key === "tags" ? "tag satu, tag dua" : ""}">${esc(text)}</textarea>
        </div>`;
      }).join("")}`;
  }

  function fieldValue(key) { return $(`#pub-${key}`)?.value || ""; }
  function copyText(text, what) {
    navigator.clipboard.writeText(text).then(() => toast(`${what} disalin.`, "ok"), () => toast("Gagal menyalin.", "err"));
  }
  function allText(k) {
    const v = (key) => fieldValue(key).trim();
    if (k === "youtube") return [v("title"), v("description"), v("hashtags"), v("tags") ? `Tag: ${v("tags")}` : ""].filter(Boolean).join("\n\n");
    if (k === "facebook") return [v("title"), v("description"), v("hashtags")].filter(Boolean).join("\n\n");
    return [v("product_name"), v("product_description"), v("hashtags")].filter(Boolean).join("\n\n");
  }

  function queueSave(k, key, value) {
    const id = pub.current;
    const draft = (pub.pending[id] ||= {});
    draft[k] = { ...(draft[k] || {}), [key]: value };
    $("#pubSaved").textContent = "Menyimpan…";
    clearTimeout(pub.saveTimer);
    pub.saveTimer = setTimeout(saveNow, 700);
  }
  // Simpan berurutan: satu PUT pada satu waktu; pemanggil (ganti tab, Keluar, update) menunggu PUT yang sedang
  // berjalan DAN draf baru yang masuk selama itu sampai semuanya tersimpan.
  function saveNow() {
    clearTimeout(pub.saveTimer);
    const run = (pub.savePromise || Promise.resolve()).then(drain, drain);
    pub.savePromise = run;
    run.then(() => { if (pub.savePromise === run) pub.savePromise = null; });
    return run;
  }
  async function drain() {
    for (let round = 0; round < 5 && hasPending(); round++) {
      for (const id of Object.keys(pub.pending)) {
        const body = pub.pending[id];
        delete pub.pending[id];
        const known = pub.projects.find((p) => p.project_id === id);
        if (!known || !Object.keys(body).length) continue;   // proyeknya sudah dihapus: draf dibuang
        pub.saving += 1;
        try {
          const view = await api(`/api/publish/${keyOf(id)}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
          const i = pub.projects.findIndex((p) => p.project_id === id);
          if (i >= 0) pub.projects[i] = { ...view, thumbnail: pub.projects[i].thumbnail ?? view.thumbnail };
          pub.edits += 1;
        } catch (err) {
          if (err.status !== 404) {
            // gagal sementara: kembalikan ke draf proyek YANG SAMA, digabung per platform (kolom yang diketik
            // setelahnya menang, kolom lain tidak hilang); dicoba lagi pada simpan berikutnya
            const cur = (pub.pending[id] ||= {});
            for (const [plat, fields] of Object.entries(body)) cur[plat] = { ...fields, ...(cur[plat] || {}) };
          }
          toast(err.message, "err");
          return;   // jangan berputar terus saat server bermasalah
        } finally { pub.saving -= 1; }
      }
    }
    const saved = $("#pubSaved");
    if (saved && !hasPending(pub.current)) saved.textContent = "Tersimpan";
  }
  window.flushPublishDraft = saveNow;   // dipanggil tombol Keluar (app.js) supaya suntingan terakhir tidak hilang

  document.addEventListener("input", (e) => {
    if (e.target.id === "pubPrompt" && pub.current) { pub.promptDraft[pub.current] = e.target.value; return; }
    const el = e.target.closest?.("#pubPanel textarea[data-field]");
    if (!el || !pub.tab) return;
    const key = el.dataset.field;
    const c = counter(pub.tab, key, el.value);
    const badge = $(`#pubPanel [data-count="${key}"]`);
    badge.textContent = c.label;
    badge.classList.toggle("over", c.over);
    queueSave(pub.tab, key, el.value);
  });
  document.addEventListener("change", (e) => {
    if (e.target.id !== "pubProject") return;
    saveNow();
    pub.current = e.target.value;
    pub.tab = null;
    $("#pubPanel").dataset.key = "";
    render();
  });
  document.addEventListener("click", async (e) => {
    const tab = e.target.closest("[data-pub-tab]");
    if (tab) { await saveNow(); pub.tab = tab.dataset.pubTab; render(); return; }
    const copy = e.target.closest("[data-pub-copy]");
    if (copy) {
      const key = copy.dataset.pubCopy;
      const label = FIELDS[pub.tab].find(([k]) => k === key)?.[1] || "Teks";
      copyText(fieldValue(key).trim(), label);
      return;
    }
    const use = e.target.closest("[data-pub-use]");
    if (use) {
      try { await post(`/api/publish/${keyOf(pub.current)}/thumbnail/use`, { name: use.dataset.pubUse }); await load(); }
      catch (err) { toast(err.message, "err"); }
      return;
    }
    const act = e.target.closest("[data-pub]")?.dataset.pub;
    if (!act || !pub.current) return;
    const id = keyOf(pub.current);
    try {
      if (act === "copy-all") copyText(allText(pub.tab), `Semua teks ${PLATFORM[pub.tab].label}`);
      if (act === "download") {
        const r = await post(`/api/publish/${id}/thumbnail/download`);
        toast(`Thumbnail disimpan: ${r.name}`, "ok");
      }
      if (act === "remake") { await post(`/api/publish/${id}/thumbnail`); toast("Thumbnail diantrekan untuk dibuat di Flow.", "ok"); await load(); }
      if (act === "remake-prompt") {
        const prompt = $("#pubPrompt").value.trim();
        if (!prompt) { toast("Prompt thumbnail kosong.", "err"); return; }
        $("#pubPrompt").blur();
        await post(`/api/publish/${id}/thumbnail`, { prompt });
        delete pub.promptDraft[pub.current];
        toast("Thumbnail diantrekan dengan prompt baru.", "ok");
        await load();
      }
    } catch (err) { toast(err.message, "err"); }
  });
  window.addEventListener("kd-page-change", (e) => {
    if (e.detail === "publish") load().catch((err) => toast(err.message, "err"));
    else { saveNow(); clearTimeout(pub.timer); }
  });
})();
