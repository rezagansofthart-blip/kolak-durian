/* Editor Video Kolak Durian */
(() => {
  "use strict";

  const byId = (id) => document.getElementById(id);
  const editor = byId("page-editor");
  const inspector = byId("veInspector");
  const chooser = byId("veProject");
  const video = byId("veVideo");
  const audio = byId("veAudio");
  const overlay = byId("veOverlay");
  const fonts = ["Segoe UI", "Bahnschrift", "Trebuchet MS", "Georgia", "Impact", "Verdana", "Arial"];
  const styleDefault = { font: "Segoe UI", size: 52, color: "#ffffff", outline: "#151c19", outline_width: 3, shadow: 2, bg: null, x: 0.5, y: 0.85, bold: true, italic: false, align: "center" };
  const presets = [
    ["Putih tegas", "Segoe UI", "#ffffff", "#151c19", 3, 2, null, true],
    ["Kuning hangat", "Bahnschrift", "#ffdd64", "#222019", 4, 2, null, true],
    ["Kotak gelap", "Trebuchet MS", "#ffffff", "#16251e", 0, 0, "#182b24", true],
    ["Serif klasik", "Georgia", "#fff0d4", "#25221f", 2, 3, null, false],
    ["Huruf padat", "Impact", "#f7f9f3", "#202822", 4, 1, null, false],
    ["Biru lembut", "Verdana", "#ccedf5", "#18303c", 3, 1, null, true],
  ];
  const tabs = [...editor.querySelectorAll("[data-ve-tab]")];
  const state = {
    project: null, timeline: [], end: 0, time: 0, selectedScene: null, playing: false,
    mediaScene: null, pendingSeek: null, tab: "scene", cue: null, text: null, language: "auto",
    sceneRequest: 0, projectRequest: 0, version: 0, saved: 0, saveTimer: null, saving: null,
    drag: null, overlayDrag: null, busy: false, polling: false, captionPending: false, exportPending: false,
  };
  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
  const rounded = (value) => Math.round(value * 1000) / 1000;
  const pretty = (value) => new Intl.NumberFormat("id-ID", { maximumFractionDigits: 2 }).format(value);
  const secs = (value) => `${pretty(value)} dtk`;
  const percentAt = (value) => state.end ? clamp(value, 0, state.end) / state.end * 100 : 0;
  const checked = (value) => value ? " checked" : "";
  const active = () => state.project?.draft;
  const hasUnsavedDraft = () => active() && state.saved !== state.version;
  const path = (suffix = "") => `/api/video-editor/${encodeURIComponent(state.project.editor_key || state.project.project_id)}${suffix}`;
  const taskRunning = (task) => ["queued", "running"].includes(task?.status);
  const captionBusy = () => state.captionStarting || state.captionPending || taskRunning(state.project?.caption_task);
  const ms = (seconds) => {
    const tenths = Math.max(0, Math.floor(seconds * 10 + 0.0001));
    return `${String(Math.floor(tenths / 600)).padStart(2, "0")}:${String(Math.floor(tenths / 10) % 60).padStart(2, "0")}.${tenths % 10}`;
  };
  const safeNumber = (value, fallback) => Number.isFinite(Number(value)) && value !== "" && value !== null ? Number(value) : fallback;
  const legibleId = (item) => item?.scene_id || `Scene ${item.order}`;
  const sceneLabel = (item) => {
    const id = String(legibleId(item));
    const parsed = id.match(/^scene[\s_#-]*(\d+)$/i);
    return parsed ? `Scene ${parsed[1]}` : id;
  };
  const newId = () => globalThis.crypto?.randomUUID?.() || `ve-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const toggle = (id, visible) => byId(id).classList.toggle("hidden", !visible);
  const q = (id) => inspector.querySelector(`#${id}`);
  const captionSelected = () => active().captions.find((cue) => cue.id === state.cue);
  const textSelected = () => active().texts.find((item) => item.id === state.text);
  const timelineScene = (order) => state.timeline.find((item) => item.order === order);
  const sceneAt = (time) => state.timeline.find((scene) => time >= scene.start && time < scene.end) || state.timeline.at(-1);
  const isVisible = () => editor.classList.contains("active");

  function showEmpty(title, hint, studio = true) {
    byId("veEmptyTitle").textContent = title;
    byId("veEmptyHint").textContent = hint;
    toggle("veBackStudio", studio);
    toggle("veEmpty", true);
    toggle("veWorkspace", false);
    toggle("veExportOpen", false);
  }

  function showProject() {
    toggle("veEmpty", false);
    toggle("veWorkspace", true);
    toggle("veExportOpen", true);
    recalculate();
    state.time = 0;
    state.selectedScene = state.timeline[0]?.order;
    state.cue = active().captions[0]?.id ?? null;
    state.text = active().texts[0]?.id ?? null;
    layoutOverlay();
    syncMusicSrc();
    seek(0);
    renderAll();
    saveStatus("Draf tersimpan");
  }

  async function loadProjects(requestedId = "", reload = false) {
    const request = ++state.projectRequest;
    byId("veRefresh").disabled = true;
    if (!state.project) showEmpty("Memuat proyek…", "", false);
    try {
      const { projects } = await api("/api/video-editor/projects");
      if (request !== state.projectRequest) return;
      const current = requestedId || state.project?.project_id || chooser.value;
      const options = [new Option("Pilih proyek", "")];
      for (const item of projects) {
        const status = item.ready ? `${item.scene_count} scene` : "Belum lengkap";
        const option = new Option(`${item.title || "Proyek"} · ${status}`, item.project_id);
        option.disabled = !item.ready;
        option.dataset.editorKey = item.editor_key || item.project_id;
        options.push(option);
      }
      chooser.replaceChildren(...options);
      const available = projects.filter((item) => item.ready);
      const selection = available.some((item) => item.project_id === current) ? current : "";
      chooser.value = selection;
      if (selection) {
        if (reload || selection !== state.project?.project_id) await loadProject(selection, chooser.selectedOptions[0]?.dataset.editorKey);
      } else if (state.project) {
        chooser.value = "";
        await loadProject("");
      } else if (available.length) {
        showEmpty("Pilih proyek untuk diedit", "Proyek dengan scene yang lengkap siap dibuka di editor.");
      } else {
        showEmpty("Belum ada proyek siap diedit", "Impor ZIP di Studio dan selesaikan semua scene proyek.");
      }
    } catch (err) {
      if (request !== state.projectRequest) return;
      if (state.project) toast(err.message, "err");
      else showEmpty("Daftar proyek gagal dimuat", err.message, false);
    } finally {
      if (request === state.projectRequest) byId("veRefresh").disabled = false;
    }
  }

  async function loadProject(id, key = id) {
    if (state.captionStarting || state.captionPending || state.exportPending || state.busy) {
      chooser.value = state.project?.project_id || "";
      return;
    }
    const request = ++state.sceneRequest;
    pause();
    if (state.project && !await saveDraft()) {
      chooser.value = state.project.project_id;
      return;
    }
    if (request !== state.sceneRequest) return;
    state.project = null;
    state.mediaScene = null;
    state.pendingSeek = null;
    state.version = state.saved = 0;
    video.removeAttribute("src");
    video.load();
    audio.removeAttribute("src");
    audio.load();
    byId("veSaveStatus").textContent = "";
    if (!id) {
      showEmpty("Pilih proyek untuk diedit", "Proyek perlu memiliki seluruh video scene.");
      return;
    }
    showEmpty("Membuka proyek…", "", false);
    try {
      const project = await api(`/api/video-editor/${encodeURIComponent(key)}`);
      if (request !== state.sceneRequest) return;
      project.draft = {
        speeds: {}, dialogue_volume: 1, music: null, captions: [], captions_enabled: true, texts: [],
        resolution: "source", enhance: false, ...project.draft,
        caption_style: { ...styleDefault, ...project.draft?.caption_style },
      };
      state.project = project;
      showProject();
    } catch (err) {
      if (request !== state.sceneRequest) return;
      chooser.value = "";
      showEmpty("Proyek gagal dibuka", err.message);
    }
  }

  function saveStatus(message, error = false) {
    const status = byId("veSaveStatus");
    status.textContent = message;
    status.dataset.error = String(error);
    toggle("veSaveRetry", error);
  }

  function changed() {
    state.version++;
    saveStatus("Menyimpan draf…");
    window.addEventListener("beforeunload", saveBeforeUnload);
    clearTimeout(state.saveTimer);
    state.saveTimer = setTimeout(saveDraft, 650);
  }

  function saveBeforeUnload(event) {
    if (!hasUnsavedDraft()) return;
    saveDraft(true);
    event.preventDefault();
    event.returnValue = "";
  }

  async function saveDraft(keepalive = false) {
    clearTimeout(state.saveTimer);
    if (state.saving) return state.saving;
    if (!hasUnsavedDraft()) return true;
    state.saving = (async () => {
      try {
        while (state.saved !== state.version) {
          const version = state.version;
          const payload = structuredClone(active());
          if (state.captionPending || taskRunning(state.project.caption_task)) delete payload.captions;
          const body = JSON.stringify(payload);
          await api(path(), {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body,
            keepalive: keepalive && new Blob([body]).size <= 64 * 1024,
            signal: AbortSignal.timeout(10000),
          });
          state.saved = version;
        }
        window.removeEventListener("beforeunload", saveBeforeUnload);
        saveStatus("Draf tersimpan");
        return true;
      } catch (error) {
        const detail = error.name === "TimeoutError" ? "Waktu penyimpanan habis. Coba simpan ulang." : error.message;
        saveStatus(`Gagal menyimpan · ${detail}`, true);
        return false;
      } finally {
        state.saving = null;
      }
    })();
    return state.saving;
  }

  window.flushVideoEditorDraft = () => {
    pause();
    return saveDraft();
  };
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && hasUnsavedDraft()) saveDraft(true);
  });

  function recalculate() {
    let time = 0;
    state.timeline = state.project.scenes.map((scene) => {
      const speed = clamp(safeNumber(active().speeds[scene.order], 1), 0.25, 4);
      const length = scene.duration / speed;
      const span = { ...scene, speed, length, start: time, end: time + length };
      time = span.end;
      return span;
    });
    state.end = time;
    byId("veDuration").textContent = ms(time);
    byId("veSeek").max = time;
  }

  function renderAll() {
    renderInspector();
    renderTimeline();
    renderTransport();
    renderExport();
  }

  function selectTab(name, focus = false) {
    state.tab = name;
    tabs.forEach((tab) => {
      const on = tab.dataset.veTab === name;
      tab.setAttribute("aria-selected", String(on));
      tab.tabIndex = on ? 0 : -1;
      if (on) {
        inspector.setAttribute("aria-labelledby", tab.id);
        if (focus) tab.focus();
      }
    });
    inspector.scrollTop = 0;
    renderInspector();
    drawOverlay();
  }

  const numeric = (id, label, value, min = 0, max = null, step = 0.01) => `
    <label class="ve-field"><span>${label}</span><input class="input" id="${id}" type="number" min="${min}" ${max === null ? "" : `max="${max}"`} step="${step}" value="${rounded(value)}"></label>`;
  const radio = (id, label, value) => `<label class="ve-check"><input type="checkbox" id="${id}"${checked(value)}><span>${label}</span></label>`;
  const options = (pairs, value) => pairs.map(([key, label]) => `<option value="${esc(key)}"${key === value ? " selected" : ""}>${esc(label)}</option>`).join("");
  const fieldSelect = (id, label, pairs, value) => `<div class="ve-field"><label for="${id}">${label}</label><select class="input" id="${id}">${options(pairs, value)}</select></div>`;
  const colorInput = (id, label, color, disabled = false) => `<label class="ve-field"><span>${label}</span><input class="input" id="${id}" type="color" value="${esc(color)}" ${disabled ? "disabled" : ""}></label>`;

  function styleFields(style, title) {
    return `<section class="ve-style" aria-label="${title}"><h3>${title}</h3>
      <div class="ve-presets">${presets.map(([label, font, color, outline, width, , background, bold], index) =>
        `<button type="button" class="ve-preset" data-ve-preset="${index}"><b style="font-family:'${font}';color:${color};background:${background || "transparent"};font-weight:${bold ? 750 : 400};-webkit-text-stroke:${width / 3}px ${outline};paint-order:stroke fill">Aa</b><small>${label}</small></button>`).join("")}</div>
      <div class="ve-pair">${fieldSelect("veFont", "Font", fonts.map((font) => [font, font]), style.font)}${numeric("veFontSize", "Ukuran", style.size, 12, 150, 1)}</div>
      <div class="ve-colors">${colorInput("veColor", "Teks", style.color)}${colorInput("veOutline", "Garis tepi", style.outline)}${colorInput("veBackground", "Latar", style.bg || "#182b24", !style.bg)}</div>
      <div class="ve-pair">${numeric("veOutlineWidth", "Tebal garis", style.outline_width, 0, 12, 1)}${numeric("veShadow", "Bayangan", style.shadow, 0, 12, 1)}</div>
      <div class="ve-actions">${radio("veBold", "Tebal", style.bold)}${radio("veItalic", "Miring", style.italic)}${radio("veBgEnabled", "Latar aktif", Boolean(style.bg))}</div>
      ${fieldSelect("veAlign", "Perataan", [["left", "Kiri"], ["center", "Tengah"], ["right", "Kanan"]], style.align)}
      <div class="ve-pair">${numeric("veX", "Posisi mendatar (%)", style.x * 100, 0, 100, 1)}${numeric("veY", "Posisi vertikal (%)", style.y * 100, 0, 100, 1)}</div>
      <p class="muted">Geser tulisan langsung di pratinjau untuk mengatur posisi.</p>
    </section>`;
  }

  function scenePanel() {
    const scene = timelineScene(state.selectedScene) || state.timeline[0];
    if (!scene) return "<p>Tidak ada scene.</p>";
    const sceneOptions = state.timeline.map((item) => [String(item.order), sceneLabel(item)]);
    return `${fieldSelect("veSceneSelect", "Pilih scene", sceneOptions, String(scene.order))}
      <div class="ve-pair">${numeric("veSpeed", "Kecepatan (×)", scene.speed, 0.25, 4, 0.01)}<div class="ve-field"><span>Durasi setelah diubah</span><output class="input">${secs(scene.length)}</output></div></div>
      <div class="ve-actions">${[0.5, 0.75, 1, 1.25, 1.5, 2].map((v) => `<button type="button" class="ghost-btn" data-ve-speed="${v}" aria-pressed="${v === scene.speed}">${pretty(v)}×</button>`).join("")}</div>
      <p class="muted">Durasi awal ${secs(scene.duration)} · Mulai ${ms(scene.start)}</p><hr>
      ${numeric("veDialogueVolume", "Volume suara video (%)", active().dialogue_volume * 100, 0, 200, 1)}`;
  }

  function musicPanel() {
    const track = active().music;
    const music = state.project.music;
    const choose = `<button type="button" class="ghost-btn" data-ve-act="upload">${track ? "Ganti musik" : "Pilih berkas audio"}</button>`;
    if (!track || !music) return `<h3>Musik latar</h3><p class="muted">Tambahkan MP3, WAV, M4A, atau berkas audio lain. Geser dan potong klip di linimasa.</p><div>${choose}</div>`;
    const length = track.trim_end - track.trim_start;
    return `<h3>${esc(music.name)}</h3><p class="muted">Durasi asli ${secs(music.duration)} · Potongan ${secs(length)}</p>
      <div class="ve-actions">${choose}<button type="button" class="ghost-btn" data-ve-act="fit">Sesuaikan ke video</button><button type="button" class="ghost-btn" data-ve-act="remove-music">Hapus</button></div>
      ${numeric("veMusicStart", "Mulai di linimasa (dtk)", track.start, 0, state.end)}
      <div class="ve-pair">${numeric("veTrimIn", "Potong awal (dtk)", track.trim_start, 0, music.duration)}${numeric("veTrimOut", "Potong akhir (dtk)", track.trim_end, 0, music.duration)}</div>
      ${numeric("veMusicVolume", "Volume musik (%)", track.volume * 100, 0, 200, 1)}
      <div class="ve-pair">${numeric("veFadeIn", "Fade masuk (dtk)", track.fade_in, 0, state.end)}${numeric("veFadeOut", "Fade keluar (dtk)", track.fade_out, 0, state.end)}</div>
      ${radio("veLoop", "Ulangi potongan hingga akhir video", track.loop)}
      <p class="muted">Seret bagian tengah klip untuk menggeser, atau tarik tepinya untuk memotong.</p>`;
  }

  function taskMarkup(task, kind) {
    const caption = kind === "caption";
    if (!task || task.status === "idle") return "";
    if (taskRunning(task)) {
      const progress = clamp(Math.round(safeNumber(task.progress, 0) * 100), 0, 100);
      return `<p>${esc(task.message || (caption ? "Memproses caption" : "Mengekspor video"))} · ${progress}%</p><progress max="100" value="${progress}" aria-label="${caption ? "Progres caption" : "Progres ekspor"}"></progress>`;
    }
    if (task.status === "failed") return `<p>${esc(task.error || "Proses gagal. Coba lagi.")}</p>`;
    if (task.status === "done") {
      return caption
        ? `<p>${active().captions.length ? `${active().captions.length} caption tersedia.` : "Tidak ada dialog yang terdeteksi."}</p>`
        : `<div><strong>Ekspor selesai</strong>${task.filename ? `<p>${esc(task.filename)}</p>` : ""}</div>${task.url ? `<button type="button" class="primary-btn" data-ve-act="download-export"${state.downloading ? " disabled" : ""}>${state.downloading ? "Menyimpan…" : "Unduh MP4"}</button>` : ""}`;
    }
    return "";
  }

  function itemList(items, kind, selected) {
    if (!items.length) return "";
    return `<div class="ve-list" aria-label="${kind === "caption" ? "Daftar caption" : "Daftar teks"}">${items.map((item) => {
      const span = kind === "caption" ? timelineScene(item.scene_order) : null;
      const start = span ? span.start + item.start / span.speed : item.start;
      return `<button type="button" data-ve-${kind}="${esc(item.id)}" aria-pressed="${selected === item.id}"><span class="mono">${ms(start)}</span><span>${esc(item.text || "Teks kosong")}</span></button>`;
    }).join("")}</div>`;
  }

  function captionsPanel() {
    const item = captionSelected();
    const scene = item ? timelineScene(item.scene_order) : null;
    const setup = state.project.caption_setup;
    const task = state.project.caption_task;
    const mb = Math.round(safeNumber(setup?.download_bytes, 0) / 1e6);
    const hint = setup?.available === false ? "Mesin caption lokal belum tersedia di pemasangan ini."
      : setup?.ready === false && mb ? `Pemakaian pertama mengunduh model sekitar ${mb} MB. Audio diproses di PC ini.` : "Caption dibuat dari suara video dan diproses di PC ini.";
    const automatic = `
      ${fieldSelect("veLanguage", "Bahasa percakapan", [["auto", "Deteksi otomatis"], ["id", "Indonesia"], ["en", "Inggris"]], state.language)}
      <div class="ve-actions"><button type="button" class="primary-btn" data-ve-act="generate-captions" ${setup?.available === false || captionBusy() ? "disabled" : ""}>Buat caption otomatis</button><button type="button" class="ghost-btn" data-ve-act="add-caption" ${captionBusy() ? "disabled" : ""}>Tambah manual</button></div>
      <p class="muted">${hint}</p>
      ${radio("veCaptionEnabled", "Tampilkan caption pada video", active().captions_enabled)}
      <div class="ve-task-message" id="veCaptionStatus" role="status" data-error="${task?.status === "failed"}">${taskMarkup(task, "caption")}</div>`;
    const selected = item && scene ? `
      <div class="ve-field"><label for="veCaptionText">Isi caption</label><textarea class="input" id="veCaptionText" rows="2" maxlength="500">${esc(item.text)}</textarea></div>
      <p class="ve-at-time">${esc(sceneLabel(scene))} · Waktu dihitung dari awal scene sumber</p>
      <div class="ve-pair">${numeric("veCaptionStart", "Awal (dtk)", item.start, 0, scene.duration)}${numeric("veCaptionEnd", "Akhir (dtk)", item.end, 0, scene.duration)}</div>
      <div><button type="button" class="ghost-btn" data-ve-act="remove-caption">Hapus caption</button></div>` : "";
    return `${automatic}${itemList(active().captions, "caption", state.cue)}${captionBusy() ? "" : selected}
      ${styleFields(active().caption_style, "Gaya semua caption")}`;
  }

  function textsPanel() {
    const item = textSelected();
    return `<div><button type="button" class="primary-btn" data-ve-act="add-text">Tambah teks</button></div>
      ${itemList(active().texts, "text", state.text)}${item ? `
      <div class="ve-field"><label for="veTextContent">Isi teks</label><textarea class="input" id="veTextContent" rows="2" maxlength="500">${esc(item.text)}</textarea></div>
      <p class="ve-at-time">Waktu dihitung dari awal video gabungan</p>
      <div class="ve-pair">${numeric("veTextStart", "Awal (dtk)", item.start, 0, state.end)}${numeric("veTextEnd", "Akhir (dtk)", item.end, 0, state.end)}</div>
      <div><button type="button" class="ghost-btn" data-ve-act="remove-text">Hapus teks</button></div>
      ${styleFields(item.style, "Gaya teks terpilih")}`
      : '<p class="muted">Tambahkan judul atau teks lain, tentukan waktunya, lalu geser posisinya di pratinjau.</p>'}`;
  }

  function renderInspector() {
    if (!active()) return;
    const scroll = inspector.scrollTop;
    const renderers = { scene: scenePanel, music: musicPanel, captions: captionsPanel, texts: textsPanel };
    inspector.innerHTML = renderers[state.tab]();
    inspector.scrollTop = scroll;
  }

  function bounds(item) {
    if (item.scene_order == null) return [item.start, item.end];
    const scene = timelineScene(item.scene_order);
    return scene ? [scene.start + item.start / scene.speed, scene.start + item.end / scene.speed] : [0, 0];
  }

  function renderSegments(id, items, kind, selected) {
    byId(id).innerHTML = items.map((item) => {
      const [start, end] = bounds(item);
      if (start >= state.end || end <= start) return "";
      return `<button type="button" class="ve-segment" data-ve-${kind}="${esc(item.id)}" aria-pressed="${item.id === selected}" title="${esc(item.text)}" aria-label="${esc(item.text)}" style="left:${percentAt(start)}%;width:${percentAt(end) - percentAt(start)}%">${esc(item.text)}</button>`;
    }).join("");
  }

  function renderTimeline() {
    const ticks = byId("veScale").clientWidth < 360 ? 3 : 6;
    byId("veScale").innerHTML = Array.from({ length: ticks + 1 }, (_, index) =>
      `<span style="left:${100 * index / ticks}%">${ms(state.end * index / ticks)}</span>`).join("");
    byId("veScenes").innerHTML = state.timeline.map((scene) =>
      `<button type="button" class="ve-scene" data-ve-scene="${scene.order}" aria-pressed="${scene.order === state.selectedScene}" style="flex:0 0 ${100 * scene.length / state.end}%" title="${esc(sceneLabel(scene))} · ${pretty(scene.speed)}×"><b>${esc(sceneLabel(scene))}</b><small>${pretty(scene.speed)}×</small></button>`).join("");
    renderMusicTrack();
    renderSegments("veCaptionLane", active().captions_enabled ? active().captions : [], "caption", state.cue);
    renderSegments("veTextLane", active().texts, "text", state.text);
  }

  function musicDuration() {
    const music = active()?.music;
    if (!music) return 0;
    const remaining = Math.max(0, state.end - music.start);
    return music.loop ? remaining : Math.min(remaining, music.trim_end - music.trim_start);
  }

  function renderMusicTrack() {
    const track = active().music;
    const music = state.project.music;
    const visible = Boolean(track && music);
    toggle("veTimelineMusic", !visible);
    toggle("veTrack", visible);
    toggle("veLoopTail", visible && track.loop);
    if (!visible) return;
    const block = byId("veTrack");
    const start = percentAt(track.start);
    const end = percentAt(track.start + track.trim_end - track.trim_start);
    block.style.left = `${start}%`;
    block.style.width = `${end - start}%`;
    byId("veMusicName").textContent = music.name;
    byId("veTrackBody").title = `${music.name} · ${ms(track.start)}`;
    byId("veLoopTail").style.left = `${end}%`;
    byId("veLoopTail").style.right = "0";
    drawWave();
  }

  function drawWave() {
    const track = active()?.music;
    const music = state.project?.music;
    const wave = byId("veWave");
    if (!track || !music || !wave.clientWidth || !wave.clientHeight) return;
    const width = wave.clientWidth;
    const height = wave.clientHeight;
    const density = window.devicePixelRatio || 1;
    wave.width = Math.round(width * density);
    wave.height = Math.round(height * density);
    const ctx = wave.getContext("2d");
    const peaks = music.waveform || [];
    const len = Math.min(track.trim_end - track.trim_start, Math.max(0, state.end - track.start));
    ctx.scale(density, density);
    ctx.fillStyle = "#c3dbe9";
    for (let x = 1; x < width; x += 3) {
      const source = (track.trim_start + len * x / width) / music.duration;
      const amplitude = safeNumber(peaks[Math.floor(source * peaks.length)], 0);
      const line = Math.max(1, clamp(amplitude, 0, 1) * (height - 8));
      ctx.fillRect(x, (height - line) * 0.68, 1.5, line);
    }
  }

  function renderTransport() {
    const total = ms(state.end);
    const now = ms(state.time);
    byId("veTime").textContent = `${now} / ${total}`;
    byId("veSeek").value = state.time;
    byId("veSeek").setAttribute("aria-valuetext", `${now} dari ${total}`);
    byId("vePlayhead").style.left = `${percentAt(state.time)}%`;
    const scene = sceneAt(state.time);
    const label = scene ? `${sceneLabel(scene)} · ${pretty(scene.speed)}× · ${scene.width}×${scene.height}` : "";
    if (byId("vePreviewMeta").textContent !== label) byId("vePreviewMeta").textContent = label;
    drawOverlay();
  }

  function renderPlayButton() {
    const btn = byId("vePlay");
    const label = state.playing ? "Jeda pratinjau" : "Putar pratinjau";
    btn.setAttribute("aria-label", label);
    btn.title = label;
    btn.innerHTML = state.playing
      ? '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M9 5v14m6-14v14"/></svg>'
      : '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="m9 5 11 7-11 7z"/></svg>';
  }

  function layoutOverlay() {
    const source = state.timeline[0];
    if (!source) return;
    const aspect = source.width / source.height || 16 / 9;
    const host = byId("veStage");
    const width = Math.min(host.clientWidth, host.clientHeight * aspect);
    const height = width / aspect;
    const left = (host.clientWidth - width) / 2;
    const top = (host.clientHeight - height) / 2;
    const pos = { left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px` };
    Object.assign(overlay.style, pos);
    Object.assign(video.style, pos);
    drawOverlay();
  }

  function drawOverlay() {
    if (!active()) return;
    const time = Math.min(state.time, Math.max(0, state.end - 0.001));
    const visible = (item) => {
      const [start, end] = bounds(item);
      return time >= start && time < end;
    };
    const items = [
      ...active().texts.filter(visible).map((item) => ({ item, kind: "text", style: item.style })),
      ...(active().captions_enabled ? active().captions.filter(visible).map((item) => ({ item, kind: "caption", style: active().caption_style })) : []),
    ];
    const cache = new Map([...overlay.children].map((node) => [node.dataset.key, node]));
    for (const { item, kind, style } of items) {
      const key = `${kind}:${item.id}`;
      let node = cache.get(key);
      if (!node) {
        node = document.createElement("button");
        node.type = "button";
        node.className = "ve-overlay-item";
        node.dataset.key = key;
        node.dataset.veOverlay = kind;
        node.dataset.id = item.id;
        node.append(document.createElement("span"));
        overlay.append(node);
      }
      cache.delete(key);
      const copy = node.firstElementChild;
      const text = item.text;
      if (copy.textContent !== text) {
        copy.textContent = text;
        node.setAttribute("aria-label", `${kind === "caption" ? "Caption" : "Teks"}: ${text}`);
      }
      node.dataset.selected = String(item.id === (kind === "caption" ? state.cue : state.text));
      const scale = overlay.clientHeight / 1080;
      const tx = style.align === "left" ? 0 : style.align === "right" ? -100 : -50;
      Object.assign(node.style, {
        left: `${style.x * 100}%`, top: `${style.y * 100}%`, transform: `translate(${tx}%, -50%)`,
        lineHeight: 1.18, fontFamily: `"${style.font}", sans-serif`, fontSize: `${style.size * scale}px`,
        color: style.color, fontWeight: style.bold ? "700" : "400", fontStyle: style.italic ? "italic" : "normal",
        textAlign: style.align, webkitTextStroke: `${2 * style.outline_width * scale}px ${style.outline}`,
        paintOrder: "stroke fill", textShadow: style.shadow ? `${style.shadow * scale}px ${style.shadow * scale}px #131b16` : "none",
        background: style.bg || "transparent",
      });
    }
    cache.forEach((node) => node.remove());
  }

  let audioGraph;
  function activateAudio() {
    try {
      if (!audioGraph) {
        const context = new AudioContext();
        const videoGain = context.createGain();
        const musicGain = context.createGain();
        context.createMediaElementSource(video).connect(videoGain).connect(context.destination);
        context.createMediaElementSource(audio).connect(musicGain).connect(context.destination);
        audioGraph = { context, videoGain, musicGain };
        video.volume = 1;
        audio.volume = 1;
      }
      audioGraph.context.resume().catch(() => {});
    } catch {}
  }

  function syncMusicSrc() {
    const url = active()?.music ? state.project.music?.url : null;
    if (url === audio.getAttribute("src")) return;
    audio.pause();
    if (url) audio.src = url;
    else audio.removeAttribute("src");
    audio.load();
  }

  function syncAudio(force = false) {
    if (!active()) return;
    const videoVolume = active().dialogue_volume;
    if (audioGraph) audioGraph.videoGain.gain.value = videoVolume;
    else video.volume = clamp(videoVolume, 0, 1);
    const music = active().music;
    const when = music ? state.time - music.start : -1;
    const duration = musicDuration();
    if (!music || when < 0 || when >= duration || !audio.hasAttribute("src")) {
      audio.pause();
      return;
    }
    const clipDuration = music.trim_end - music.trim_start;
    const target = music.trim_start + (music.loop ? when % clipDuration : when);
    const fadeIn = music.fade_in ? clamp(when / music.fade_in, 0, 1) : 1;
    const fadeOut = music.fade_out ? clamp((duration - when) / music.fade_out, 0, 1) : 1;
    const volume = music.volume * fadeIn * fadeOut;
    if (audioGraph) audioGraph.musicGain.gain.value = volume;
    else audio.volume = clamp(volume, 0, 1);
    if (audio.readyState && (force || Math.abs(audio.currentTime - target) > 0.15)) audio.currentTime = target;
    if (state.playing && !video.paused && video.readyState >= 2) {
      if (audio.paused) audio.play().catch(() => {});
    } else {
      audio.pause();
    }
  }

  function applySeek(scene, sourceTime) {
    if (state.mediaScene !== scene.order) {
      state.mediaScene = scene.order;
      state.pendingSeek = sourceTime;
      toggle("veMediaError", false);
      video.src = scene.video_url;
    } else if (video.readyState >= 1) {
      state.pendingSeek = null;
      video.currentTime = Math.max(0, Math.min(video.duration || scene.duration, sourceTime));
    } else {
      state.pendingSeek = sourceTime;
    }
    video.playbackRate = scene.speed;
  }

  function seek(time) {
    state.time = clamp(time, 0, state.end);
    const scene = sceneAt(state.time);
    if (!scene) return;
    applySeek(scene, (state.time - scene.start) * scene.speed);
    renderTransport();
    syncAudio(true);
    if (state.playing && video.readyState >= 1) resumeVideo();
  }

  function resumeVideo() {
    video.play().catch((err) => {
      if (err.name !== "AbortError" && state.playing) {
        pause();
        toggle("veMediaError", true);
      }
    });
  }

  function pause() {
    state.playing = false;
    cancelAnimationFrame(state.frame);
    video.pause();
    audio.pause();
    renderPlayButton();
  }

  function followPlayback() {
    if (!state.playing) return;
    const scene = timelineScene(state.mediaScene);
    if (scene && !video.paused && state.pendingSeek === null && !video.seeking) {
      state.time = Math.min(scene.end, scene.start + video.currentTime / scene.speed);
      renderTransport();
      syncAudio();
    }
    state.frame = requestAnimationFrame(followPlayback);
  }

  video.addEventListener("loadedmetadata", () => {
    const scene = timelineScene(state.mediaScene);
    if (!scene) return;
    video.playbackRate = scene.speed;
    if (state.pendingSeek !== null) video.currentTime = Math.min(video.duration, state.pendingSeek);
    state.pendingSeek = null;
    if (state.playing) resumeVideo();
    layoutOverlay();
  });
  video.addEventListener("ended", () => {
    if (!state.playing) return;
    const scene = timelineScene(state.mediaScene);
    if (!scene || scene.end >= state.end) {
      pause();
      seek(state.end);
      return;
    }
    audio.pause();
    seek(scene.end);
  });
  video.addEventListener("error", () => {
    if (!active()) return;
    pause();
    toggle("veMediaError", true);
  });
  video.addEventListener("waiting", () => audio.pause());
  audio.addEventListener("loadedmetadata", () => syncAudio(true));

  new ResizeObserver(() => {
    if (!active()) return;
    layoutOverlay();
    drawWave();
  }).observe(byId("veStage"));

  function selectScene(order) {
    const scene = timelineScene(order);
    if (!scene) return;
    state.selectedScene = order;
    pause();
    seek(scene.start);
    selectTab("scene");
    renderTimeline();
  }

  function setSpeed(value) {
    const scene = timelineScene(state.selectedScene);
    if (!scene) return;
    pause();
    active().speeds[scene.order] = rounded(clamp(value, 0.25, 4));
    recalculate();
    if (active().music) {
      const track = active().music;
      track.start = Math.min(track.start, Math.max(0, state.end - 0.05));
    }
    seek(timelineScene(scene.order).start);
    renderAll();
    changed();
  }

  function selectCopy(kind, id, reposition = true) {
    const isCaption = kind === "caption";
    const item = (isCaption ? active().captions : active().texts).find((entry) => entry.id === id);
    if (!item) return;
    if (isCaption) state.cue = id;
    else state.text = id;
    if (reposition) {
      pause();
      const [start, end] = bounds(item);
      seek(Math.min(state.end, start + Math.min(0.025, (end - start) / 2)));
    }
    selectTab(isCaption ? "captions" : "texts");
    renderTimeline();
  }

  function addCopy(isCaption) {
    const scene = sceneAt(state.time);
    if (!scene) return;
    const id = newId();
    if (isCaption) {
      const start = rounded(clamp((state.time - scene.start) * scene.speed, 0, Math.max(0, scene.duration - 0.5)));
      active().captions.push({ id, scene_order: scene.order, start, end: rounded(Math.min(scene.duration, start + 2)), text: "Caption baru" });
      active().captions_enabled = true;
    } else {
      const start = rounded(clamp(state.time, 0, Math.max(0, state.end - 0.5)));
      active().texts.push({ id, start, end: rounded(Math.min(state.end, start + 3)), text: "Teks baru", style: { ...styleDefault, y: 0.28, size: 64 } });
    }
    changed();
    selectCopy(isCaption ? "caption" : "text", id);
    const field = q(isCaption ? "veCaptionText" : "veTextContent");
    field?.focus();
    field?.select();
  }

  function deleteCopy(isCaption) {
    const items = isCaption ? active().captions : active().texts;
    const index = items.findIndex((item) => item.id === (isCaption ? state.cue : state.text));
    if (index === -1) return;
    items.splice(index, 1);
    const next = items[Math.min(index, items.length - 1)]?.id ?? null;
    if (isCaption) state.cue = next;
    else state.text = next;
    changed();
    if (next) selectCopy(isCaption ? "caption" : "text", next);
    else renderAll();
  }

  function currentStyle() {
    if (state.tab === "captions") return active().caption_style;
    if (state.tab === "texts") return textSelected()?.style;
    return null;
  }

  function setPreset(index) {
    const style = currentStyle();
    const [, font, color, outline, outline_width, shadow, bg, bold] = presets[index];
    if (!style) return;
    Object.assign(style, { font, color, outline, outline_width, shadow, bg, bold, italic: false });
    changed();
    renderInspector();
    drawOverlay();
  }

  function updateStyle(input) {
    const fields = {
      veFont: "font", veFontSize: "size", veColor: "color", veOutline: "outline", veBackground: "bg",
      veOutlineWidth: "outline_width", veShadow: "shadow", veBold: "bold", veItalic: "italic",
      veBgEnabled: "bg", veAlign: "align", veX: "x", veY: "y",
    };
    const key = fields[input.id];
    const style = currentStyle();
    if (!key || !style) return false;
    if (input.id === "veBgEnabled") {
      const picker = q("veBackground");
      style.bg = input.checked ? picker.value : null;
      picker.disabled = !input.checked;
    } else if (input.type === "checkbox") {
      style[key] = input.checked;
    } else if (input.type === "number") {
      const factor = key === "x" || key === "y" ? 100 : 1;
      const val = clamp(safeNumber(input.value, style[key] * factor), Number(input.min), Number(input.max));
      input.value = val;
      style[key] = val / factor;
    } else {
      style[key] = input.value;
    }
    changed();
    drawOverlay();
    return true;
  }

  function setTimedCopy(input, kind, edge) {
    const item = kind === "caption" ? captionSelected() : textSelected();
    if (!item) return;
    const max = kind === "caption" ? timelineScene(item.scene_order)?.duration || 0 : state.end;
    const value = safeNumber(input.value, item[edge]);
    const minLength = Math.min(0.05, max);
    const end = Math.min(item.end, max);
    const start = Math.min(item.start, Math.max(0, end - minLength));
    item.start = rounded(edge === "start" ? clamp(value, 0, Math.max(0, end - minLength)) : start);
    item.end = rounded(edge === "end" ? clamp(value, start + minLength, max) : end);
    input.value = item[edge];
    changed();
    selectCopy(kind, item.id);
  }

  function setMusicInput(input) {
    const track = active().music;
    const duration = state.project.music?.duration;
    if (!track || !duration) return;
    const map = { veMusicStart: "start", veTrimIn: "trim_start", veTrimOut: "trim_end", veMusicVolume: "volume", veFadeIn: "fade_in", veFadeOut: "fade_out", veLoop: "loop" };
    const key = map[input.id];
    if (!key) return;
    const limits = {
      start: [0, Math.max(0, state.end - 0.05)], trim_start: [0, Math.max(0, track.trim_end - 0.05)],
      trim_end: [Math.min(duration, track.trim_start + 0.05), duration], volume: [0, 2],
      fade_in: [0, musicDuration()], fade_out: [0, musicDuration()],
    };
    if (key === "loop") track.loop = input.checked;
    else {
      const factor = key === "volume" ? 100 : 1;
      track[key] = rounded(clamp(safeNumber(input.value, track[key] * factor) / factor, ...limits[key]));
      input.value = rounded(track[key] * factor);
    }
    changed();
    renderMusicTrack();
    syncAudio(true);
  }

  function placeMusic() {
    const track = active().music;
    if (!track) return;
    const left = Math.max(0.05, state.end - track.start);
    const sourceEnd = state.project.music.duration;
    const material = sourceEnd - track.trim_start;
    track.trim_end = rounded(Math.min(sourceEnd, track.trim_start + left));
    track.loop = material < left - 0.01;
    changed();
    renderAll();
    syncAudio(true);
  }

  function snapped(value) {
    if (!byId("veSnap").checked) return value;
    const threshold = state.end * 10 / (byId("veMusic").clientWidth || 1);
    const markers = [0, ...state.timeline.map((scene) => scene.end)];
    return markers.reduce((pick, edge) => Math.abs(edge - value) < Math.abs(pick - value) ? edge : pick,
      markers.find((edge) => Math.abs(edge - value) <= threshold) ?? value);
  }

  function slideMusic(kind, base, delta, useSnap = true) {
    const track = active().music;
    const duration = state.project.music.duration;
    const snap = useSnap ? snapped : (value) => value;
    const minClip = Math.min(0.05, duration);
    if (kind === "left") {
      const lower = Math.max(-base.start, -base.trim_start);
      const upper = Math.min(base.trim_end - base.trim_start - minClip, state.end - base.start - minClip);
      const offset = clamp(snap(base.start + delta) - base.start, lower, upper);
      track.start = rounded(base.start + offset);
      track.trim_start = rounded(base.trim_start + offset);
    } else if (kind === "right") {
      const baseEnd = base.start + base.trim_end - base.trim_start;
      const end = snap(baseEnd + delta);
      track.trim_end = rounded(clamp(base.trim_end + end - baseEnd, base.trim_start + minClip, duration));
    } else {
      const length = base.trim_end - base.trim_start;
      const candidate = base.start + delta;
      const nearIn = snap(candidate);
      const nearOut = snap(candidate + length) - length;
      const closest = nearIn !== candidate ? nearIn : nearOut;
      track.start = rounded(clamp(closest, 0, Math.max(0, state.end - Math.min(length, state.end))));
    }
    renderMusicTrack();
    syncAudio(true);
  }

  function musicGestures(id, mode) {
    const element = byId(id);
    element.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || !active()?.music || state.busy) return;
      element.setPointerCapture(event.pointerId);
      state.drag = { pointer: event.pointerId, x: event.clientX, mode, base: { ...active().music }, moved: false };
      pause();
    });
    element.addEventListener("pointermove", (event) => {
      const drag = state.drag;
      if (drag?.pointer !== event.pointerId || !active()?.music) return;
      const distance = event.clientX - drag.x;
      if (!drag.moved && Math.abs(distance) < 2) return;
      drag.moved = true;
      slideMusic(mode, drag.base, distance / byId("veMusic").clientWidth * state.end);
    });
    const finish = (event) => {
      if (state.drag?.pointer !== event.pointerId) return;
      if (state.drag.moved) changed();
      state.drag = null;
      selectTab("music");
    };
    element.addEventListener("pointerup", finish);
    element.addEventListener("lostpointercapture", finish);
    element.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight"].includes(event.key) || !active()?.music || state.busy) return;
      event.preventDefault();
      pause();
      const delta = (event.key === "ArrowLeft" ? -1 : 1) * (event.shiftKey ? 1 : 0.1);
      slideMusic(mode, { ...active().music }, delta, false);
      changed();
      selectTab("music");
    });
    element.addEventListener("click", (event) => { if (!event.detail) selectTab("music"); });
  }
  musicGestures("veTrackBody", "body");
  musicGestures("veTrimStart", "left");
  musicGestures("veTrimEnd", "right");

  overlay.addEventListener("pointerdown", (event) => {
    const item = event.target.closest("[data-ve-overlay]");
    if (!item || event.button !== 0 || state.busy) return;
    const { veOverlay: kind, id } = item.dataset;
    const style = kind === "caption" ? active().caption_style : active().texts.find((text) => text.id === id)?.style;
    if (!style) return;
    pause();
    overlay.setPointerCapture(event.pointerId);
    state.overlayDrag = { kind, id, style, pointer: event.pointerId, x: event.clientX, y: event.clientY, baseX: style.x, baseY: style.y, moved: false };
  });
  overlay.addEventListener("pointermove", (event) => {
    const drag = state.overlayDrag;
    if (drag?.pointer !== event.pointerId) return;
    const dx = event.clientX - drag.x;
    const dy = event.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 2) return;
    drag.moved = true;
    drag.style.x = rounded(clamp(drag.baseX + dx / overlay.clientWidth, 0, 1));
    drag.style.y = rounded(clamp(drag.baseY + dy / overlay.clientHeight, 0, 1));
    drawOverlay();
  });
  function finishOverlay(event) {
    const drag = state.overlayDrag;
    if (drag?.pointer !== event.pointerId) return;
    if (drag.moved) changed();
    state.overlayDrag = null;
    selectCopy(drag.kind, drag.id, false);
  }
  overlay.addEventListener("pointerup", finishOverlay);
  overlay.addEventListener("lostpointercapture", finishOverlay);
  overlay.addEventListener("click", (event) => {
    const item = event.target.closest("[data-ve-overlay]");
    if (item && !event.detail) selectCopy(item.dataset.veOverlay, item.dataset.id, false);
  });

  function setBusy(value) {
    state.busy = value;
    editor.querySelector(".ve-toolbar").inert = value;
    byId("veWorkspace").inert = value;
  }

  async function uploadMusic(file) {
    if (!file || !active() || state.busy) return;
    const project = state.project;
    pause();
    setBusy(true);
    try {
      if (!await saveDraft()) return;
      saveStatus("Menyiapkan musik…");
      const data = new FormData();
      data.append("file", file);
      const response = await api(path("/music"), { method: "POST", body: data });
      if (project !== state.project) return;
      project.music = response.music;
      project.draft.music = response.draft.music;
      syncMusicSrc();
      renderAll();
      saveStatus("Musik tersimpan");
    } catch (error) {
      saveStatus("Musik gagal ditambahkan");
      toast(error.message, "err");
    } finally {
      setBusy(false);
      byId("veMusicFile").value = "";
    }
  }

  function renderExport() {
    const task = state.project?.export;
    toggle("veExportStatus", Boolean(task && task.status !== "idle"));
    byId("veExportStatus").innerHTML = taskMarkup(task, "export");
    byId("veExportStatus").setAttribute("aria-busy", String(taskRunning(task)));
    byId("veExportOpen").disabled = state.exportPending || taskRunning(task) || captionBusy();
  }

  function renderCaptionStatus(replace = false) {
    if (state.tab !== "captions") return;
    if (replace) {
      renderInspector();
      return;
    }
    const status = q("veCaptionStatus");
    if (!status) return;
    const task = state.project.caption_task;
    status.dataset.error = String(task?.status === "failed");
    status.innerHTML = taskMarkup(task, "caption");
  }

  function showExportDialog() {
    const draft = active();
    if (!draft) return;
    const source = state.timeline[0];
    const portrait = source?.height > source?.width;
    byId("veResolutionHint").textContent = `1080p menyesuaikan rasio sumber, misalnya ${portrait ? "1080 × 1920 untuk 9:16" : "1920 × 1080 untuk 16:9"}.`;
    byId("veResolution").value = draft.resolution;
    byId("veEnhance").checked = draft.enhance;
    syncResolution();
    byId("veExportDialog").showModal();
  }

  function syncResolution() {
    const enhance = byId("veEnhance").checked;
    if (enhance) byId("veResolution").value = "1080p";
    byId("veResolution").disabled = enhance;
  }

  async function exportVideo(event) {
    event.preventDefault();
    const draft = active();
    if (!draft || state.exportPending || taskRunning(state.project.export)) return;
    pause();
    state.exportPending = true;
    chooser.disabled = true;
    draft.resolution = byId("veResolution").value;
    draft.enhance = byId("veEnhance").checked;
    byId("veExportDialog").close();
    changed();
    renderExport();
    try {
      if (!await saveDraft()) return;
      state.project.export = await post(path("/export"), structuredClone(active()));
      renderExport();
      byId("veExportStatus").scrollIntoView({ block: "nearest" });
    } catch (err) {
      toast(err.message, "err");
    } finally {
      state.exportPending = false;
      chooser.disabled = false;
      renderExport();
    }
  }

  async function downloadExport() {
    const project = state.project;
    const url = project.export?.url;
    if (!url || state.downloading) return;
    state.downloading = true;
    renderExport();
    try {
      const result = await post(url);
      toast(`Video tersimpan ke folder unduhan · ${result.name}`);
    } catch (err) {
      toast(err.message, "err");
    } finally {
      state.downloading = false;
      if (project === state.project) renderExport();
    }
  }

  async function generateCaptions() {
    if (captionBusy() || state.exportPending || taskRunning(state.project.export)) return;
    if (active().captions.length && !await confirmBox("Buat ulang caption?", "Caption baru akan mengganti caption proyek yang sekarang.", "Buat ulang caption")) return;
    const project = state.project;
    state.captionStarting = true;
    chooser.disabled = true;
    renderCaptionStatus(true);
    renderExport();
    try {
      if (!await saveDraft()) return;
      state.captionPending = true;
      project.caption_task = await post(path("/captions"), { language: state.language });
      consumeCaptions(project.caption_task);
    } catch (err) {
      toast(err.message, "err");
    } finally {
      chooser.disabled = false;
      state.captionStarting = false;
      state.captionPending = false;
      if (project === state.project) {
        renderCaptionStatus(true);
        renderExport();
      }
    }
  }

  function consumeCaptions(task) {
    if (task.status !== "done" || !Array.isArray(task.captions)) return false;
    active().captions = task.captions;
    state.cue = task.captions[0]?.id ?? null;
    renderTimeline();
    drawOverlay();
    return true;
  }

  async function pollTasks() {
    if (!isVisible() || !active() || state.polling || state.busy) return;
    const project = state.project;
    const caption = taskRunning(project.caption_task);
    const exportTask = taskRunning(project.export);
    if (!caption && !exportTask) return;
    state.polling = true;
    try {
      const [captionResult, exportResult] = await Promise.allSettled([
        caption ? api(path("/captions")) : Promise.resolve(null),
        exportTask ? api(path("/export")) : Promise.resolve(null),
      ]);
      if (project !== state.project) return;
      if (captionResult.status === "fulfilled" && captionResult.value) {
        const task = captionResult.value;
        project.caption_task = task;
        const consumed = consumeCaptions(task);
        renderCaptionStatus(consumed || !taskRunning(task));
        if (!taskRunning(task)) renderExport();
      }
      if (exportResult.status === "fulfilled" && exportResult.value) {
        project.export = exportResult.value;
        renderExport();
      }
    } finally {
      state.polling = false;
    }
  }

  editor.addEventListener("input", (event) => {
    const input = event.target;
    if (!active()) return;
    const isCaption = input.id === "veCaptionText";
    if (isCaption || input.id === "veTextContent") {
      const item = isCaption ? captionSelected() : textSelected();
      if (!item) return;
      item.text = input.value;
      changed();
      renderTimeline();
      drawOverlay();
    }
  });

  inspector.addEventListener("change", (event) => {
    const input = event.target;
    if (!active() || updateStyle(input)) return;
    switch (input.id) {
      case "veSceneSelect":
        selectScene(Number(input.value));
        break;
      case "veSpeed":
        setSpeed(safeNumber(input.value, timelineScene(state.selectedScene).speed));
        break;
      case "veDialogueVolume":
        active().dialogue_volume = clamp(safeNumber(input.value, 100) / 100, 0, 2);
        input.value = Math.round(active().dialogue_volume * 100);
        changed();
        syncAudio();
        break;
      case "veLanguage":
        state.language = input.value;
        break;
      case "veCaptionEnabled":
        active().captions_enabled = input.checked;
        changed();
        renderTimeline();
        drawOverlay();
        break;
      case "veCaptionStart":
      case "veCaptionEnd":
        setTimedCopy(input, "caption", input.id === "veCaptionStart" ? "start" : "end");
        break;
      case "veTextStart":
      case "veTextEnd":
        setTimedCopy(input, "text", input.id === "veTextStart" ? "start" : "end");
        break;
      default:
        if (state.tab === "music") setMusicInput(input);
    }
  });

  editor.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!active() || !button) return;
    const { veTab, veScene, veCaption, veText, vePreset, veSpeed, veAct } = button.dataset;
    if (veTab) selectTab(veTab);
    if (veScene) selectScene(Number(veScene));
    if (veCaption) selectCopy("caption", veCaption);
    if (veText) selectCopy("text", veText);
    if (vePreset !== undefined) setPreset(Number(vePreset));
    if (veSpeed) setSpeed(Number(veSpeed));
    switch (veAct) {
      case "upload":
        byId("veMusicFile").click();
        break;
      case "fit":
        placeMusic();
        break;
      case "remove-music":
        active().music = null;
        changed();
        syncMusicSrc();
        renderAll();
        break;
      case "generate-captions":
        generateCaptions();
        break;
      case "add-caption":
      case "add-text":
        addCopy(veAct === "add-caption");
        break;
      case "remove-caption":
      case "remove-text":
        deleteCopy(veAct === "remove-caption");
        break;
      case "download-export":
        downloadExport();
        break;
    }
  });

  tabs[0].parentElement.addEventListener("keydown", (event) => {
    const keys = ["ArrowLeft", "ArrowRight", "Home", "End"];
    const index = tabs.indexOf(event.target);
    if (index < 0 || !keys.includes(event.key)) return;
    event.preventDefault();
    const next = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1
      : (index + (event.key === "ArrowLeft" ? -1 : 1) + tabs.length) % tabs.length;
    selectTab(tabs[next].dataset.veTab, true);
  });

  chooser.addEventListener("change", () => loadProject(chooser.value, chooser.selectedOptions[0]?.dataset.editorKey));
  byId("veRefresh").addEventListener("click", () => loadProjects("", true));
  byId("veSaveRetry").addEventListener("click", () => saveDraft());
  byId("veBackStudio").addEventListener("click", () => go("generator"));
  byId("openVideoEditor").addEventListener("click", () => go("editor"));
  byId("veFromMerge").addEventListener("click", () => {
    const id = byId("mergeProject").value;
    byId("mergeDialog").close();
    go("editor");
    if (id) loadProjects(id);
  });
  byId("veMusicFile").addEventListener("change", (event) => uploadMusic(event.target.files[0]));
  byId("veTimelineMusic").addEventListener("click", () => {
    selectTab("music");
    byId("veMusicFile").click();
  });
  byId("veSeek").addEventListener("input", (event) => seek(Number(event.target.value)));
  byId("veScale").addEventListener("click", (event) => {
    const rect = event.currentTarget.getBoundingClientRect();
    if (active() && rect.width) seek((event.clientX - rect.left) / rect.width * state.end);
  });
  byId("vePlay").addEventListener("click", () => {
    if (state.playing) {
      pause();
      return;
    }
    if (!active() || !state.end) return;
    activateAudio();
    if (state.time >= state.end) seek(0);
    state.playing = true;
    renderPlayButton();
    resumeVideo();
    state.frame = requestAnimationFrame(followPlayback);
  });
  byId("veExportOpen").addEventListener("click", showExportDialog);
  byId("veExportCancel").addEventListener("click", () => byId("veExportDialog").close());
  byId("veEnhance").addEventListener("change", syncResolution);
  byId("veExportForm").addEventListener("submit", exportVideo);
  window.addEventListener("kd-page-change", (event) => {
    if (event.detail === "editor") {
      layoutOverlay();
      loadProjects();
      pollTasks();
    } else if (state.project) {
      pause();
      saveDraft();
    }
  });
  window.addEventListener("kd-editor-suspend", pause);
  setInterval(pollTasks, 1100);
})();
