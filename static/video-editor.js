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
  const ruler = byId("veScale");
  const sceneLane = byId("veScenes");
  const textLane = byId("veTextLane");
  const musicLane = byId("veMusic");
  const timelineGrid = byId("veTimelineGrid");
  const seekInput = byId("veSeek");
  const timeOutput = byId("veTime");
  const previewMeta = byId("vePreviewMeta");
  const projectDialog = byId("veProjectDialog");
  const restorePicker = byId("veRestoreProject");
  const projectCancel = byId("veProjectCancel");
  const projectConfirm = byId("veProjectConfirm");
  const volumeDb = { min: -60, max: 20 };  // 0 dB = suara asli, seperti CapCut
  const numberFormat = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 2 });
  const windowsFonts = ["Segoe UI", "Bahnschrift", "Trebuchet MS", "Georgia", "Impact", "Verdana", "Arial"];
  const windowsFontGroup = { label: "Font Windows", families: windowsFonts.map((name) => ({ name })) };
  const registeredFaces = new Set();
  let fontGroups = [windowsFontGroup];
  let fontNames = new Set(windowsFonts);
  const styleDefault = { font: "Segoe UI", size: 52, color: "#ffffff", outline: "#151c19", outline_width: 3, shadow: 2, bg: null, x: 0.5, y: 0.85, bold: true, italic: false, align: "center" };
  const presets = [
    ["Putih tegas", "Segoe UI", "#ffffff", "#151c19", 3, 2, null, true],
    ["Kuning hangat", "Bahnschrift", "#ffdd64", "#222019", 4, 2, null, true],
    ["Kotak gelap", "Trebuchet MS", "#ffffff", "#16251e", 0, 0, "#182b24", true],
    ["Serif klasik", "Georgia", "#fff0d4", "#25221f", 2, 3, null, false],
    ["Huruf padat", "Impact", "#f7f9f3", "#202822", 4, 1, null, false],
    ["Biru lembut", "Verdana", "#ccedf5", "#18303c", 3, 1, null, true],
    ["Caption jernih", "Atkinson Hyperlegible", "#ffffff", "#121c18", 2, 1, "#182b24", true],
    ["Judul poster", "Archivo Black", "#fff2c4", "#211e16", 3, 2, null, false],
    ["Serif sinematik", "Crimson Text", "#fff3dc", "#231a17", 1, 2, null, true],
    ["Catatan tangan", "Patrick Hand", "#fff7e8", "#32223b", 2, 2, null, false],
    ["Montserrat", "Montserrat", "#ffffff", "#000000", 3, 1, null, true],
    ["Kanit tegas", "Kanit", "#ffffff", "#101010", 4, 2, null, true],
    ["Kuning viral", "Luckiest Guy", "#ffe14d", "#111111", 4, 2, null, false],
    ["Judul Anton", "Anton", "#ffffff", "#000000", 3, 2, null, false],
    ["Bebas", "Bebas Neue", "#ffffff", "#141414", 3, 1, null, false],
    ["Komik", "Bangers", "#ffffff", "#d8322a", 4, 2, null, false],
    ["Lucu", "Lilita One", "#ffd400", "#3b1f00", 4, 2, null, false],
    ["Spidol", "Permanent Marker", "#ffffff", "#1d1d1d", 3, 2, null, false],
  ];
  const tabs = [...editor.querySelectorAll("[data-ve-tab]")];
  const state = {
    project: null, timeline: [], end: 0, time: 0, selectedScene: null, playing: false,
    mediaScene: null, pendingSeek: null, tab: "scene", cue: null, text: null, language: "auto",
    sceneRequest: 0, projectRequest: 0, version: 0, saved: 0, saveTimer: null, saving: null,
    drag: null, scrub: null, overlayDrag: null, busy: false, polling: false, captionPending: false, exportPending: false,
    sceneByOrder: new Map(), cuesByScene: new Map(), overlayKeys: "", overlayScale: 0, previewFrameAt: 0,
    removedProjects: [], projectChanging: false, reloadRequired: false,
  };
  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
  const rounded = (value) => Math.round(value * 1000) / 1000;
  const pretty = (value) => numberFormat.format(value);
  const secs = (value) => `${pretty(value)} dtk`;
  const percentAt = (value) => state.end ? clamp(value, 0, state.end) / state.end * 100 : 0;
  const checked = (value) => value ? " checked" : "";
  const active = () => state.project?.draft;
  const hasUnsavedDraft = () => active() && state.saved !== state.version;
  const projectPath = (project, suffix = "") => `/api/video-editor/${encodeURIComponent(project.editor_key || project.project_id)}${suffix}`;
  const path = (suffix = "") => projectPath(state.project, suffix);
  const generationHeaders = (project) => project.generation ? { "X-Kolak-Editor-Generation": project.generation } : {};
  const taskRunning = (task) => ["queued", "running"].includes(task?.status);
  const captionBusy = () => state.captionStarting || state.captionPending || taskRunning(state.project?.caption_task);
  const ms = (seconds) => {
    const tenths = Math.max(0, Math.floor(seconds * 10 + 0.0001));
    return `${String(Math.floor(tenths / 600)).padStart(2, "0")}:${String(Math.floor(tenths / 10) % 60).padStart(2, "0")}.${tenths % 10}`;
  };
  const safeNumber = (value, fallback) => Number.isFinite(Number(value)) && value !== "" && value !== null ? Number(value) : fallback;
  const legibleId = (item) => item?.scene_id || `Scene ${item.order}`;
  const sceneLabel = (item) => {
    const id = String(item.name || legibleId(item));
    const parsed = id.match(/^scene[\s_#-]*(\d+)$/i);
    return parsed ? `Scene ${parsed[1]}` : id;
  };
  const newId = () => globalThis.crypto?.randomUUID?.() || `ve-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const toggle = (id, visible) => byId(id).classList.toggle("hidden", !visible);
  const q = (id) => inspector.querySelector(`#${id}`);
  const captionSelected = () => active().captions.find((cue) => cue.id === state.cue);
  const textSelected = () => active().texts.find((item) => item.id === state.text);
  const timelineScene = (order) => state.sceneByOrder.get(order);
  const sceneAt = (time) => state.timeline.find((scene) => time >= scene.start && time < scene.end) || state.timeline.at(-1);
  const isVisible = () => editor.classList.contains("active");
  const projectActionsBlocked = () => state.projectChanging || state.busy || state.downloading || state.exportPending ||
    taskRunning(state.project?.export) || captionBusy();

  function postProject(suffix, body = {}) {
    return api(path(suffix), {
      method: "POST",
      headers: { "Content-Type": "application/json", ...generationHeaders(state.project) },
      body: JSON.stringify(body),
    });
  }

  function updateProjectActions() {
    const blocked = projectActionsBlocked();
    toggle("veProjectActions", Boolean(state.project));
    toggle("veRestoreOpen", state.removedProjects.length > 0);
    byId("veResetProject").disabled = blocked;
    byId("veResetProject").classList.toggle("hidden", Boolean(state.project?.local));
    byId("veNewProject").disabled = blocked || state.busy;
    byId("veDeleteProject").disabled = blocked;
    byId("veRestoreOpen").disabled = blocked;
  }

  const projectActions = {
    reset: { suffix: "/reset", method: "POST", title: "Mulai dari awal", success: "Draf baru siap." },
    remove: { suffix: "", method: "DELETE", title: "Hapus dari Editor", success: "Proyek dihapus dari Editor Video." },
    restore: { suffix: "/restore", method: "POST", title: "Mulai lagi dari Studio", success: "Draf baru siap." },
  };
  const projectStatus = byId("veProjectStatus");

  function openProjectAction(action) {
    const restoring = action === "restore";
    if (projectActionsBlocked() || (restoring ? !state.removedProjects.length : !state.project)) return;
    projectDialog.dataset.action = action;
    byId("veProjectDialogTitle").textContent = projectActions[action].title;
    byId("veProjectDialogMessage").textContent = restoring
      ? "Pilih proyek dari Studio untuk membuat draf baru."
      : state.project.local
        ? `Proyek “${state.project.title}” beserta semua video, musik, teks, caption, dan hasil ekspor di Editor akan dihapus permanen. MP4 yang sudah disimpan di Downloads tetap aman.`
        : `Draf “${state.project.title}”, musik, klip tambahan, teks, caption, dan hasil ekspor di Editor akan dihapus. Video di Studio dan MP4 yang sudah disimpan tetap tersedia.`;
    toggle("veRestoreField", restoring);
    if (restoring) {
      restorePicker.replaceChildren(...state.removedProjects.map((project) => new Option(project.title, project.project_id)));
    }
    projectStatus.textContent = "";
    projectStatus.dataset.error = "false";
    projectConfirm.textContent = restoring ? "Mulai proyek" : projectActions[action].title;
    projectConfirm.classList.toggle("primary-btn", restoring);
    projectConfirm.classList.toggle("danger-btn", !restoring);
    projectDialog.showModal();
  }

  async function changeProject(event) {
    event.preventDefault();
    if (projectActionsBlocked()) return;
    const action = projectDialog.dataset.action;
    const operation = projectActions[action];
    const restoring = action === "restore";
    const project = restoring
      ? state.removedProjects.find((item) => item.project_id === restorePicker.value)
      : state.project;
    if (!operation || !project) return;
    pause();
    const pendingSave = restoring ? saveDraft() : state.saving;
    state.projectChanging = true;
    clearTimeout(state.saveTimer);
    state.sceneRequest++;
    state.projectRequest++;
    projectConfirm.disabled = projectCancel.disabled = restorePicker.disabled = true;
    projectStatus.textContent = "Memproses proyek…";
    projectStatus.dataset.error = "false";
    updateProjectActions();
    let completed = false;
    try {
      if (await pendingSave === false && restoring) throw new Error("Simpan draf yang terbuka terlebih dahulu.");
      if (!restoring) releaseMedia();
      await api(projectPath(project, operation.suffix), {
        method: operation.method,
        headers: generationHeaders(project),
      });
      clearProject();
      showEmpty("Memuat proyek…", "", false);
      projectDialog.close();
      completed = true;
    } catch (error) {
      projectStatus.textContent = error.message;
      projectStatus.dataset.error = "true";
      if (!restoring && active()) {
        syncMusicSrc();
        seek(state.time);
        if (hasUnsavedDraft()) saveStatus("Draf belum tersimpan", true);
      }
    } finally {
      state.projectChanging = false;
      projectConfirm.disabled = projectCancel.disabled = restorePicker.disabled = false;
      byId("veRefresh").disabled = false;
      updateProjectActions();
    }
    if (completed) {
      await loadProjects(action === "remove" ? "" : project.project_id, true);
      toast(operation.success);
    }
  }

  function setFontGroups(groups) {
    const available = new Set();
    fontGroups = [];
    for (const group of Array.isArray(groups) ? groups : []) {
      if (!Array.isArray(group?.families) || typeof group.label !== "string") continue;
      const families = [];
      for (const family of group.families) {
        const name = family?.name;
        if (typeof name !== "string" || !/^[A-Za-z0-9 .-]{1,80}$/.test(name) || available.has(name)) continue;
        available.add(name);
        families.push({ name });
        registerFontFaces(name, family.faces);
      }
      if (families.length) fontGroups.push({ label: group.label, families });
    }
    if (!fontGroups.length) fontGroups = [windowsFontGroup];
    fontNames = new Set(fontGroups.flatMap((group) => group.families.map(({ name }) => name)));
  }

  function registerFontFaces(name, faces) {
    if (!Array.isArray(faces)) return;
    for (const face of faces) {
      if (!face || !/^[A-Za-z0-9_-][A-Za-z0-9_.-]*\.(ttf|otf)$/i.test(face.file) ||
          ![400, 700].includes(face.weight) || !["normal", "italic"].includes(face.style)) continue;
      const key = `${name}/${face.file}/${face.weight}/${face.style}`;
      if (registeredFaces.has(key)) continue;
      const url = `/static/editor-fonts/${encodeURIComponent(face.file)}`;
      document.fonts.add(new FontFace(name, `url("${url}")`, {
        weight: String(face.weight), style: face.style, display: "swap",
      }));
      registeredFaces.add(key);
    }
  }

  function fontAppearance(style) {
    const name = fontNames.has(style.font) ? style.font : styleDefault.font;
    return {
      fontFamily: `"${name}", sans-serif`,
      fontWeight: style.bold ? "700" : "400",
      fontStyle: style.italic ? "italic" : "normal",
    };
  }

  function updateFontSample(style) {
    const sample = q("veFontSample");
    if (sample && style) Object.assign(sample.style, fontAppearance(style));
  }

  function showEmpty(title, hint, studio = true) {
    byId("veEmptyTitle").textContent = title;
    byId("veEmptyHint").textContent = hint;
    toggle("veBackStudio", studio);
    toggle("veEmpty", true);
    toggle("veWorkspace", false);
    toggle("veExportOpen", false);
    updateProjectActions();
  }

  function syncProjectCount() {
    const option = chooser.selectedOptions[0];
    const project = state.project;
    if (project && option?.value === project.project_id) {
      option.textContent = `${project.title || "Proyek"} · ${project.scenes.length} scene`;
    }
  }

  function showProject() {
    toggle("veEmpty", false);
    toggle("veWorkspace", true);
    toggle("veExportOpen", true);
    updateProjectActions();
    syncProjectCount();
    recalculate();
    indexCaptions();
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
    if (state.projectChanging) return;
    const request = ++state.projectRequest;
    byId("veRefresh").disabled = true;
    if (!state.project) showEmpty("Memuat proyek…", "", false);
    try {
      const { projects, removed } = await api("/api/video-editor/projects");
      if (request !== state.projectRequest || state.projectChanging) return;
      state.removedProjects = (removed || []).filter((item) => item.ready);
      updateProjectActions();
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
        else syncProjectCount();
      } else if (state.project) {
        chooser.value = "";
        await loadProject("");
      } else if (available.length) {
        showEmpty("Pilih proyek untuk diedit", "Proyek dengan scene yang lengkap siap dibuka di editor.");
      } else if (state.removedProjects.length) {
        showEmpty("Siap mulai lagi", "Pilih Mulai lagi dari Studio untuk membuat draf baru dari video sumber.");
      } else {
        showEmpty("Belum ada proyek siap diedit", "Impor ZIP di Studio dan selesaikan semua scene proyek, atau buat proyek dari video di PC.");
      }
    } catch (err) {
      if (request !== state.projectRequest) return;
      if (state.project) toast(err.message, "err");
      else showEmpty("Daftar proyek gagal dimuat", err.message, false);
    } finally {
      if (request === state.projectRequest) byId("veRefresh").disabled = false;
    }
  }

  function releaseMedia() {
    state.mediaScene = null;
    state.pendingSeek = null;
    for (const media of [video, audio]) {
      media.removeAttribute("src");
      media.load();
    }
  }

  function clearProject() {
    clearTimeout(state.saveTimer);
    window.removeEventListener("beforeunload", saveBeforeUnload);
    state.project = null;
    state.version = state.saved = 0;
    state.reloadRequired = false;
    releaseMedia();
    saveStatus("");
  }

  async function loadProject(id, key = id) {
    if (state.captionStarting || state.captionPending || state.exportPending || state.busy || state.projectChanging) {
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
    clearProject();
    if (!id) {
      if (state.removedProjects.length && ![...chooser.options].some((option) => option.value && !option.disabled)) {
        showEmpty("Siap mulai lagi", "Pilih Mulai lagi dari Studio untuk membuat draf baru dari video sumber.");
      } else {
        showEmpty("Pilih proyek untuk diedit", "Proyek perlu memiliki seluruh video scene.");
      }
      return;
    }
    showEmpty("Membuka proyek…", "", false);
    try {
      const project = await api(`/api/video-editor/${encodeURIComponent(key)}`);
      if (request !== state.sceneRequest) return;
      project.draft = {
        speeds: {}, scene_order: [], dialogue_volume: 1, music: null, captions: [], captions_enabled: true, texts: [],
        resolution: "source", enhance: false, ...project.draft,
        caption_style: { ...styleDefault, ...project.draft?.caption_style },
      };
      state.project = project;
      setFontGroups(project.font_groups);
      showProject();
    } catch (err) {
      if (request !== state.sceneRequest) return;
      chooser.value = "";
      showEmpty("Proyek gagal dibuka", err.message);
    }
  }

  async function refreshProjects() {
    const current = state.project?.project_id || "";
    if (state.reloadRequired) {
      if (!await confirmBox("Muat ulang proyek?", "Perubahan yang belum tersimpan di jendela ini akan dibuang.", "Muat ulang proyek")) return;
      pause();
      clearProject();
    }
    await loadProjects(current, true);
  }

  function saveStatus(message, error = false) {
    const status = byId("veSaveStatus");
    status.textContent = message;
    status.dataset.error = String(error);
    byId("veSaveRetry").textContent = state.reloadRequired ? "Muat ulang proyek" : "Simpan ulang";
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
    if (state.saving) return state.saving;
    if (state.projectChanging) return false;
    clearTimeout(state.saveTimer);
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
            headers: { "Content-Type": "application/json", ...generationHeaders(state.project) },
            body,
            keepalive: keepalive && new Blob([body]).size <= 64 * 1024,
            signal: AbortSignal.timeout(10000),
          });
          state.saved = version;
        }
        window.removeEventListener("beforeunload", saveBeforeUnload);
        state.reloadRequired = false;
        saveStatus("Draf tersimpan");
        return true;
      } catch (error) {
        state.reloadRequired = error.status === 404 || error.status === 409;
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
    return state.projectChanging ? false : saveDraft();
  };
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && hasUnsavedDraft()) saveDraft(true);
  });

  function recalculate() {
    const media = new Map(state.project.scenes.map((scene) => [scene.order, scene]));
    const ordered = new Set([...(active().scene_order || []), ...media.keys()]);
    let time = 0;
    state.timeline = [...ordered].filter((order) => media.has(order)).map((order) => {
      const scene = media.get(order);
      const speed = clamp(safeNumber(active().speeds[scene.order], 1), 0.25, 4);
      const length = scene.duration / speed;
      const span = { ...scene, speed, length, start: time, end: time + length };
      time = span.end;
      return span;
    });
    state.sceneByOrder = new Map(state.timeline.map((item) => [item.order, item]));
    state.end = time;
    byId("veDuration").textContent = ms(time);
    seekInput.max = time;
    ruler.setAttribute("aria-valuemax", Math.round(time * 100) / 100);
  }

  function indexCaptions() {
    const cues = new Map();
    for (const cue of active().captions) {
      if (!cues.has(cue.scene_order)) cues.set(cue.scene_order, []);
      cues.get(cue.scene_order).push(cue);
    }
    state.cuesByScene = cues;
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

  function fontSelect(value) {
    const selected = fontNames.has(value) ? value : styleDefault.font;
    const items = fontGroups.map(({ label, families }) =>
      `<optgroup label="${esc(label)}">${options(families.map(({ name }) => [name, name]), selected)}</optgroup>`).join("");
    return `<div class="ve-field"><label for="veFont">Font</label><select class="input" id="veFont">${items}</select></div>`;
  }

  function styleFields(style, title) {
    return `<section class="ve-style" aria-label="${title}"><h3>${title}</h3>
      <div class="ve-font-controls">${fontSelect(style.font)}${numeric("veFontSize", "Ukuran", style.size, 12, 150, 1)}</div>
      <input id="veFontSizeRange" class="ve-range" type="range" aria-label="Geser ukuran tulisan" min="12" max="150" step="1" value="${Math.round(style.size)}">
      <p id="veFontSample" class="ve-font-sample" aria-hidden="true">Judul video 123</p>
      <div class="ve-presets">${presets.map(([label, font, color, outline, width, , background, bold], index) =>
        fontNames.has(font) ? `<button type="button" class="ve-preset" data-ve-preset="${index}"><b style="font-family:'${font}';color:${color};background:${background || "transparent"};font-weight:${bold ? 700 : 400};-webkit-text-stroke:${width / 3}px ${outline};paint-order:stroke fill">Aa</b><small>${label}</small></button>` : "").join("")}</div>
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
    const position = state.timeline.indexOf(scene);
    const sceneOptions = state.timeline.map((item) => [String(item.order), sceneLabel(item)]);
    return `${fieldSelect("veSceneSelect", "Pilih scene", sceneOptions, String(scene.order))}
      <div class="ve-actions"><button type="button" class="ghost-btn" data-ve-act="scene-left"${position === 0 ? " disabled" : ""}>Geser ke kiri</button><button type="button" class="ghost-btn" data-ve-act="scene-right"${position === state.timeline.length - 1 ? " disabled" : ""}>Geser ke kanan</button></div>
      <p class="muted">Posisi ${position + 1} dari ${state.timeline.length}. Seret scene di linimasa untuk mengubah urutannya.</p>
      <div class="ve-pair">${numeric("veSpeed", "Kecepatan (×)", scene.speed, 0.25, 4, 0.01)}<div class="ve-field"><span>Durasi setelah diubah</span><output class="input">${secs(scene.length)}</output></div></div>
      <div class="ve-actions">${[0.5, 0.75, 1, 1.25, 1.5, 2].map((v) => `<button type="button" class="ghost-btn" data-ve-speed="${v}" aria-pressed="${v === scene.speed}">${pretty(v)}×</button>`).join("")}</div>
      <p class="muted">Durasi awal ${secs(scene.duration)} · Mulai ${ms(scene.start)}</p><hr>
      ${volumeFields("veDialogueVolume", "veDialogueGain", "Volume suara video (dB)", gainToDb(active().dialogue_volume))}`;
  }

  function volumeFields(numberId, rangeId, label, db) {
    return `${numeric(numberId, label, db, volumeDb.min, volumeDb.max, 0.1)}
      <div class="ve-db-row"><input id="${rangeId}" class="ve-range" type="range" list="veDbTicks" aria-label="Geser ${label.toLowerCase()}" min="${volumeDb.min}" max="${volumeDb.max}" step="0.1" value="${db}"><button type="button" class="ghost-btn ve-db-reset" data-ve-db-reset="${numberId}" title="Kembalikan ke suara asli">0 dB</button></div>
      <datalist id="veDbTicks"><option value="-60"></option><option value="-20"></option><option value="0"></option><option value="20"></option></datalist>
      <p class="muted">0 dB = suara asli. Geser ke kanan (+dB) untuk mengeraskan, ke kiri (−dB) untuk mengecilkan. Paling kiri = bisu.</p>`;
  }

  const dbToGain = (db) => (db <= volumeDb.min ? 0 : 10 ** (db / 20));

  function gainToDb(gain) {
    return Math.round(clamp(20 * Math.log10(Math.max(gain, 0.001)), volumeDb.min, volumeDb.max) * 10) / 10;
  }

  function musicPanel() {
    const track = active().music;
    const music = state.project.music;
    const choose = `<button type="button" class="ghost-btn" data-ve-act="upload">${track ? "Ganti musik" : "Pilih berkas audio"}</button>`;
    if (!track || !music) return `<h3>Musik latar</h3><p class="muted">Tambahkan MP3, WAV, M4A, atau berkas audio lain. Geser dan potong klip di linimasa.</p><div>${choose}</div>`;
    const length = track.trim_end - track.trim_start;
    const db = gainToDb(track.volume);
    return `<h3>${esc(music.name)}</h3><p class="muted">Durasi asli ${secs(music.duration)} · Potongan ${secs(length)}</p>
      <div class="ve-actions">${choose}<button type="button" class="ghost-btn" data-ve-act="fit">Sesuaikan ke video</button><button type="button" class="ghost-btn" data-ve-act="remove-music">Hapus</button></div>
      ${numeric("veMusicStart", "Mulai di linimasa (dtk)", track.start, 0, state.end)}
      <div class="ve-pair">${numeric("veTrimIn", "Potong awal (dtk)", track.trim_start, 0, music.duration)}${numeric("veTrimOut", "Potong akhir (dtk)", track.trim_end, 0, music.duration)}</div>
      ${volumeFields("veMusicVolume", "veMusicGain", "Volume musik (dB)", db)}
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
    return `<div class="ve-actions"><button type="button" class="primary-btn" data-ve-act="add-text">Tambah teks</button>${item ? '<button type="button" class="ghost-btn ve-delete-text" data-ve-act="remove-text">Hapus teks</button>' : ""}</div>
      ${itemList(active().texts, "text", state.text)}${item ? `
      <div class="ve-field"><label for="veTextContent">Isi teks</label><textarea class="input" id="veTextContent" rows="2" maxlength="500">${esc(item.text)}</textarea></div>
      <p class="ve-at-time">Seret klip teks di linimasa untuk menggeser waktunya. Tarik tepinya untuk mengubah durasi.</p>
      <div class="ve-pair">${numeric("veTextStart", "Awal (dtk)", item.start, 0, state.end)}${numeric("veTextEnd", "Akhir (dtk)", item.end, 0, state.end)}</div>
      ${styleFields(item.style, "Gaya teks terpilih")}`
      : '<p class="muted">Tambahkan judul atau teks lain, tentukan waktunya, lalu geser posisinya di pratinjau.</p>'}`;
  }

  function renderInspector() {
    if (!active()) return;
    const scroll = inspector.scrollTop;
    const renderers = { scene: scenePanel, music: musicPanel, captions: captionsPanel, texts: textsPanel };
    inspector.innerHTML = renderers[state.tab]();
    updateFontSample(currentStyle());
    inspector.scrollTop = scroll;
  }

  function bounds(item) {
    if (item.scene_order == null) return [item.start, item.end];
    const scene = timelineScene(item.scene_order);
    return scene ? [scene.start + item.start / scene.speed, scene.start + item.end / scene.speed] : [0, 0];
  }

  function renderCaptionLane() {
    byId("veCaptionLane").innerHTML = (active().captions_enabled ? active().captions : []).map((item) => {
      const [start, end] = bounds(item);
      if (start >= state.end || end <= start) return "";
      return `<button type="button" class="ve-segment" data-ve-caption="${esc(item.id)}" aria-pressed="${item.id === state.cue}" title="${esc(item.text)}" aria-label="${esc(item.text)}" style="left:${percentAt(start)}%;width:${percentAt(end) - percentAt(start)}%">${esc(item.text)}</button>`;
    }).join("");
  }

  function renderTextLane() {
    textLane.innerHTML = active().texts.map((item) => {
      if (item.start >= state.end || item.end <= item.start) return "";
      const id = esc(item.id);
      const copy = esc(item.text || "Teks kosong");
      const start = percentAt(item.start);
      const width = percentAt(item.end) - start;
      return `<div class="ve-text-track" data-ve-text-clip="${id}" data-selected="${item.id === state.text}" style="left:${start}%;width:${width}%">
        <button type="button" class="ve-trim ve-trim-start" data-ve-text-edge="left" aria-label="Potong awal teks ${copy}" title="Potong awal teks"></button>
        <button type="button" class="ve-track-body" data-ve-text="${id}" aria-pressed="${item.id === state.text}" aria-label="${copy}" title="${copy} · ${ms(item.start)}">${copy}</button>
        <button type="button" class="ve-trim ve-trim-end" data-ve-text-edge="right" aria-label="Potong akhir teks ${copy}" title="Potong akhir teks"></button>
      </div>`;
    }).join("");
  }

  function renderRuler() {
    const ticks = clamp(Math.round(ruler.clientWidth / 145), 3, 32);
    byId("veTicks").innerHTML = Array.from({ length: ticks + 1 }, (_, index) =>
      `<span style="left:${100 * index / ticks}%">${ms(state.end * index / ticks)}</span>`).join("");
  }

  function renderSceneLane() {
    sceneLane.innerHTML = state.timeline.map((scene) =>
      `<button type="button" class="ve-scene" data-ve-scene="${scene.order}" aria-pressed="${scene.order === state.selectedScene}" style="flex:0 0 ${100 * scene.length / state.end}%" title="${esc(sceneLabel(scene))} · ${pretty(scene.speed)}×"><b>${esc(sceneLabel(scene))}</b><small>${pretty(scene.speed)}×</small></button>`).join("");
  }

  function renderTimeline() {
    renderRuler();
    renderSceneLane();
    renderMusicTrack();
    renderCaptionLane();
    renderTextLane();
  }

  function musicDuration() {
    const music = active()?.music;
    if (!music) return 0;
    const remaining = Math.max(0, state.end - music.start);
    return music.loop ? remaining : Math.min(remaining, music.trim_end - music.trim_start);
  }

  // fade tidak boleh lebih panjang dari bagian lagu yang terdengar (sama dengan server saat menyimpan/ekspor);
  // dipanggil setiap kali posisi / potongan / loop musik atau durasi linimasa berubah
  function clampMusicFades() {
    const track = active()?.music;
    if (!track) return;
    const playable = Math.max(0, musicDuration());
    track.fade_in = rounded(Math.min(track.fade_in || 0, playable));
    track.fade_out = rounded(Math.min(track.fade_out || 0, playable));
    // kolom angka di tab Musik ikut diperbarui (kecuali yang sedang diketik)
    for (const [id, value] of [["veFadeIn", track.fade_in], ["veFadeOut", track.fade_out]]) {
      const input = document.getElementById(id);
      if (input && document.activeElement !== input) input.value = value;
    }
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
    if (byId("veMusicName").textContent !== music.name) byId("veMusicName").textContent = music.name;
    byId("veTrackBody").title = `${music.name} · ${ms(track.start)}`;
    byId("veLoopTail").style.left = `${end}%`;
    byId("veLoopTail").style.right = "0";
    scheduleWave();
  }

  let waveFrame, waveKey;
  function scheduleWave() {
    if (waveFrame) return;
    waveFrame = requestAnimationFrame(() => {
      waveFrame = null;
      drawWave();
    });
  }

  function drawWave() {
    const track = active()?.music;
    const music = state.project?.music;
    const wave = byId("veWave");
    if (!track || !music || !wave.clientWidth || !wave.clientHeight) return;
    const width = wave.clientWidth;
    const height = wave.clientHeight;
    const density = Math.min(window.devicePixelRatio || 1, 4096 / width);
    const len = Math.min(track.trim_end - track.trim_start, Math.max(0, state.end - track.start));
    const key = `${music.id}:${width}:${height}:${density}:${track.trim_start}:${len}`;
    if (key === waveKey) return;
    waveKey = key;
    wave.width = Math.round(width * density);
    wave.height = Math.round(height * density);
    const ctx = wave.getContext("2d");
    const peaks = music.waveform || [];
    ctx.scale(density, density);
    ctx.fillStyle = "#c3dbe9";
    for (let x = 1; x < width; x += 3) {
      const source = (track.trim_start + len * x / width) / music.duration;
      const amplitude = safeNumber(peaks[Math.floor(source * peaks.length)], 0);
      const line = Math.max(1, clamp(amplitude, 0, 1) * (height - 8));
      ctx.fillRect(x, (height - line) * 0.68, 1.5, line);
    }
  }

  function renderTransport(scene = sceneAt(state.time), overlays = true) {
    const total = ms(state.end);
    const now = ms(state.time);
    const clock = `${now} / ${total}`;
    if (timeOutput.textContent !== clock) {
      timeOutput.textContent = clock;
      seekInput.setAttribute("aria-valuetext", `${now} dari ${total}`);
      ruler.setAttribute("aria-valuenow", (Math.floor(state.time * 10) / 10).toString());
      ruler.setAttribute("aria-valuetext", `${now} dari ${total}`);
    }
    seekInput.value = state.time;
    timelineGrid.style.setProperty("--ve-cursor", `${percentAt(state.time)}%`);
    if (state.previewMetaScene !== scene) {
      state.previewMetaScene = scene;
      previewMeta.textContent = scene ? `${sceneLabel(scene)} · ${pretty(scene.speed)}× · ${scene.width}×${scene.height}` : "";
    }
    if (overlays) drawOverlay(false, scene);
  }

  function renderPlayButton() {
    const btn = byId("vePlay");
    const label = state.playing ? "Jeda pratinjau" : "Putar pratinjau";
    if (btn.getAttribute("aria-label") === label) return;
    btn.setAttribute("aria-label", label);
    btn.title = `${label} (Spasi)`;
    btn.innerHTML = state.playing
      ? '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M9 5v14m6-14v14"/></svg>'
      : '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="m9 5 11 7-11 7z"/></svg>';
  }

  function layoutOverlay() {
    const source = state.project?.scenes[0];
    if (!source) return;
    const aspect = source.width / source.height || 16 / 9;
    const host = byId("veStage");
    const width = Math.min(host.clientWidth, host.clientHeight * aspect);
    const height = width / aspect;
    const left = (host.clientWidth - width) / 2;
    const top = (host.clientHeight - height) / 2;
    const key = `${left}:${top}:${width}:${height}`;
    if (state.layout !== key) {
      state.layout = key;
      const pos = { left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px` };
      Object.assign(overlay.style, pos);
      Object.assign(video.style, pos);
      state.overlayScale = height / 1080;
    }
    drawOverlay();
  }

  function drawOverlay(force = true, scene = sceneAt(state.time)) {
    if (!active()) return;
    const time = Math.min(state.time, Math.max(0, state.end - 0.001));
    const visible = (item) => {
      const [start, end] = bounds(item);
      return time >= start && time < end;
    };
    const items = [
      ...active().texts.filter(visible).map((item) => ({ item, kind: "text", style: item.style })),
      ...(active().captions_enabled ? (state.cuesByScene.get(scene?.order) || []).filter(visible).map((item) => ({ item, kind: "caption", style: active().caption_style })) : []),
    ];
    const keys = items.map(({ item, kind }) => `${kind}:${item.id}`).join(" ");
    if (!force && state.overlayKeys === keys) return;
    state.overlayKeys = keys;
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
      const scale = state.overlayScale;
      const tx = style.align === "left" ? 0 : style.align === "right" ? -100 : -50;
      Object.assign(node.style, {
        left: `${style.x * 100}%`, top: `${style.y * 100}%`, transform: `translate(${tx}%, -50%)`,
        lineHeight: 1.18, ...fontAppearance(style), fontSize: `${style.size * scale}px`,
        color: style.color,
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
        // volume draf langsung dipasang (dulu gain bawaan 1 = 0 dB terdengar sesaat saat Play pertama,
        // walau suara dialog diatur −60 dB); musik diatur syncAudio sesuai posisi & fade
        videoGain.gain.value = active()?.dialogue_volume ?? 1;
        musicGain.gain.value = 0;
        audioGraph = { context, videoGain, musicGain };
        video.volume = 1;
        audio.volume = 1;
        syncAudio();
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
      const target = clamp(sourceTime, 0, video.duration || scene.duration);
      if (Math.abs(video.currentTime - target) >= 0.008) video.currentTime = target;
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

  function renderScrub(scrub, now) {
    state.time = clamp(timelineTime(scrub.x), 0, state.end);
    const scene = sceneAt(state.time);
    const preview = now - scrub.previewAt >= 65;
    if (preview && scene) {
      scrub.previewAt = now;
      applySeek(scene, (state.time - scene.start) * scene.speed);
    }
    renderTransport(scene, preview);
  }

  ruler.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || !active() || state.busy || state.drag || state.scrub) return;
    event.preventDefault();
    pause();
    ruler.focus({ preventScroll: true });
    ruler.setPointerCapture(event.pointerId);
    state.scrub = { pointer: event.pointerId, x: event.clientX, previewAt: -Infinity };
    renderScrub(state.scrub, performance.now());
  });
  ruler.addEventListener("pointermove", (event) => {
    const scrub = state.scrub;
    if (scrub?.pointer !== event.pointerId) return;
    scrub.x = event.clientX;
    if (scrub.frame) return;
    scrub.frame = requestAnimationFrame((now) => {
      scrub.frame = null;
      renderScrub(scrub, now);
    });
  });
  function finishScrub(event) {
    const scrub = state.scrub;
    if (scrub?.pointer !== event.pointerId) return;
    if (scrub.frame) cancelAnimationFrame(scrub.frame);
    state.scrub = null;
    seek(timelineTime(event.type === "pointerup" ? event.clientX : scrub.x));
  }
  ruler.addEventListener("pointerup", finishScrub);
  ruler.addEventListener("lostpointercapture", finishScrub);
  ruler.addEventListener("keydown", (event) => {
    if (!active() || state.busy) return;
    const step = dragStep(event);
    if (!step && !["Home", "End"].includes(event.key)) return;
    event.preventDefault();
    pause();
    seek(event.key === "Home" ? 0 : event.key === "End" ? state.end : state.time + step);
  });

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
    if (state.frame !== undefined && state.frame !== null) {
      if (video.cancelVideoFrameCallback) video.cancelVideoFrameCallback(state.frame);
      else cancelAnimationFrame(state.frame);
      state.frame = null;
    }
    video.pause();
    audio.pause();
    renderPlayButton();
  }

  function nextPreviewFrame() {
    state.frame = video.requestVideoFrameCallback
      ? video.requestVideoFrameCallback(followPlayback) : requestAnimationFrame(followPlayback);
  }

  function togglePlayback() {
    if (!active() || !state.end || state.busy || state.scrub || state.drag) return;
    if (state.playing) {
      pause();
      return;
    }
    activateAudio();
    if (state.time >= state.end) seek(0);
    state.playing = true;
    state.previewFrameAt = 0;
    renderPlayButton();
    resumeVideo();
    nextPreviewFrame();
  }

  function followPlayback(now) {
    if (!state.playing) return;
    const scene = timelineScene(state.mediaScene);
    if (now - state.previewFrameAt >= 32 && scene && !video.paused && state.pendingSeek === null && !video.seeking) {
      state.previewFrameAt = now;
      state.time = Math.min(scene.end, scene.start + video.currentTime / scene.speed);
      renderTransport(scene);
      syncAudio();
    }
    nextPreviewFrame();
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
  }).observe(byId("veStage"));
  new ResizeObserver(() => {
    if (!active()) return;
    renderRuler();
    scheduleWave();
  }).observe(ruler);

  function selectScene(order) {
    const scene = timelineScene(order);
    if (!scene) return;
    state.selectedScene = order;
    pause();
    seek(scene.start);
    selectTab("scene");
    sceneLane.querySelector("[aria-pressed='true']")?.setAttribute("aria-pressed", "false");
    sceneLane.querySelector(`[data-ve-scene="${order}"]`)?.setAttribute("aria-pressed", "true");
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
      clampMusicFades();   // linimasa jadi lebih pendek
    }
    // teks di linimasa ikut dirapikan ke durasi baru (sama dengan yang dilakukan server saat menyimpan)
    const minimum = Math.min(0.05, state.end);
    for (const item of active().texts || []) {
      item.end = rounded(Math.min(item.end, state.end));
      item.start = rounded(Math.min(item.start, Math.max(0, item.end - minimum)));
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
    if (isCaption) renderCaptionLane();
    else renderTextLane();
  }

  function addCopy(isCaption) {
    const scene = sceneAt(state.time);
    if (!scene) return;
    const id = newId();
    if (isCaption) {
      const start = rounded(clamp((state.time - scene.start) * scene.speed, 0, Math.max(0, scene.duration - 0.5)));
      active().captions.push({ id, scene_order: scene.order, start, end: rounded(Math.min(scene.duration, start + 2)), text: "Caption baru" });
      active().captions_enabled = true;
      indexCaptions();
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
    if (isCaption) indexCaptions();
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
      if (key === "size" && q("veFontSizeRange")) q("veFontSizeRange").value = val;
    } else {
      style[key] = input.value;
    }
    changed();
    if (key === "font" || key === "bold" || key === "italic") updateFontSample(style);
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
    const map = { veMusicStart: "start", veTrimIn: "trim_start", veTrimOut: "trim_end", veFadeIn: "fade_in", veFadeOut: "fade_out", veLoop: "loop" };
    const key = map[input.id];
    if (!key) return;
    const limits = {
      start: [0, Math.max(0, state.end - 0.05)], trim_start: [0, Math.max(0, track.trim_end - 0.05)],
      trim_end: [Math.min(duration, track.trim_start + 0.05), duration],
      fade_in: [0, musicDuration()], fade_out: [0, musicDuration()],
    };
    if (key === "loop") track.loop = input.checked;
    else {
      track[key] = rounded(clamp(safeNumber(input.value, track[key]), ...limits[key]));
      input.value = track[key];
    }
    clampMusicFades();
    changed();
    renderMusicTrack();
    syncAudio(true);
  }

  function setMusicDb(input) {
    const music = active().music;
    if (!music) return;
    const db = Math.round(clamp(safeNumber(input.value, gainToDb(music.volume)), volumeDb.min, volumeDb.max) * 10) / 10;
    music.volume = dbToGain(db);
    q("veMusicVolume").value = db;
    q("veMusicGain").value = db;
    changed();
    syncAudio();
  }

  function setDialogueDb(input) {
    const db = Math.round(clamp(safeNumber(input.value, gainToDb(active().dialogue_volume)), volumeDb.min, volumeDb.max) * 10) / 10;
    active().dialogue_volume = dbToGain(db);
    q("veDialogueVolume").value = db;
    q("veDialogueGain").value = db;
    changed();
    syncAudio();
  }

  function setFontSize(input) {
    const style = currentStyle();
    if (!style) return;
    style.size = clamp(Math.round(safeNumber(input.value, style.size)), 12, 150);
    q("veFontSize").value = style.size;
    q("veFontSizeRange").value = style.size;
    changed();
    drawOverlay();
  }

  function placeMusic() {
    const track = active().music;
    if (!track) return;
    const left = Math.max(0.05, state.end - track.start);
    const sourceEnd = state.project.music.duration;
    const material = sourceEnd - track.trim_start;
    track.trim_end = rounded(Math.min(sourceEnd, track.trim_start + left));
    track.loop = material < left - 0.01;
    clampMusicFades();
    changed();
    renderAll();
    syncAudio(true);
  }

  function snapped(value) {
    if (!byId("veSnap").checked) return value;
    const threshold = state.end * 10 / (ruler.clientWidth || 1);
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
      // Lagu lebih panjang dari video: pegangan kanan terlihat di ujung video, jadi tarikan dihitung dari situ
      // (dulu dari ujung lagu yang tak terlihat → tarik ke kiri 10 dtk tidak mengubah apa pun di layar).
      const shown = Math.min(baseEnd, state.end);
      const end = snap(shown + delta);
      const trim = end <= shown ? base.trim_start + end - base.start : base.trim_end + end - shown;
      track.trim_end = rounded(clamp(trim, base.trim_start + minClip, duration));
    } else {
      const length = base.trim_end - base.trim_start;
      const candidate = base.start + delta;
      const nearIn = snap(candidate);
      const nearOut = snap(candidate + length) - length;
      const closest = nearIn !== candidate ? nearIn : nearOut;
      // boleh digeser sampai hampir ujung video (sama dengan kolom "Mulai di linimasa"); sisa lagu terpotong di akhir
      track.start = rounded(clamp(closest, 0, Math.max(0, state.end - minClip)));
    }
    clampMusicFades();
    renderMusicTrack();
    syncAudio();
  }

  function timelineTime(clientX) {
    const rect = ruler.getBoundingClientRect();
    return rect.width ? (clientX - rect.left) / rect.width * state.end : 0;
  }

  function bindClipDrag(lane, pick) {
    lane.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || !active() || state.busy || state.drag || state.scrub) return;
      const clip = pick(event.target);
      if (!clip) return;
      lane.setPointerCapture(event.pointerId);
      state.drag = { ...clip, lane, pointer: event.pointerId, origin: timelineTime(event.clientX), x: event.clientX, nextX: event.clientX, moved: false };
      pause();
    });
    function redraw(drag) {
      const time = timelineTime(drag.nextX);
      drag.move(time - drag.origin, time);
    }
    lane.addEventListener("pointermove", (event) => {
      const drag = state.drag;
      if (drag?.lane !== lane || drag.pointer !== event.pointerId) return;
      if (!drag.moved && Math.abs(event.clientX - drag.x) < 3) return;
      drag.moved = true;
      drag.nextX = event.clientX;
      if (drag.frame) return;
      drag.frame = requestAnimationFrame(() => {
        drag.frame = null;
        redraw(drag);
      });
    });
    const finish = (event) => {
      const drag = state.drag;
      if (drag?.lane !== lane || drag.pointer !== event.pointerId) return;
      if (drag.frame) cancelAnimationFrame(drag.frame);
      if (drag.moved) {
        if (event.type === "pointerup") drag.nextX = event.clientX;
        redraw(drag);
      }
      state.drag = null;
      drag.finish(drag.moved);
    };
    lane.addEventListener("pointerup", finish);
    lane.addEventListener("lostpointercapture", finish);
  }

  function arrowDirection(event) {
    if (event.key === "ArrowLeft") return -1;
    if (event.key === "ArrowRight") return 1;
    return 0;
  }

  function dragStep(event) {
    return arrowDirection(event) * (event.shiftKey ? 1 : 0.1);
  }

  const musicModes = { veTrackBody: "body", veTrimStart: "left", veTrimEnd: "right" };
  bindClipDrag(musicLane, (target) => {
    const mode = musicModes[target.closest("button")?.id];
    if (!mode || !active().music) return null;
    const base = { ...active().music };
    return {
      move: (delta) => slideMusic(mode, base, delta),
      finish: (moved) => {
        if (moved) changed();
        selectTab("music");
      },
    };
  });
  musicLane.addEventListener("keydown", (event) => {
    const mode = musicModes[event.target.id];
    const delta = dragStep(event);
    if (!mode || !delta || !active()?.music || state.busy) return;
    event.preventDefault();
    pause();
    slideMusic(mode, { ...active().music }, delta, false);
    changed();
    selectTab("music");
  });
  musicLane.addEventListener("click", (event) => {
    if (!event.detail && musicModes[event.target.closest("button")?.id]) selectTab("music");
  });

  function slideText(item, mode, base, delta, useSnap = true) {
    const snap = useSnap ? snapped : (value) => value;
    const minimum = Math.min(0.05, state.end);
    if (mode === "left") {
      item.start = rounded(clamp(snap(base.start + delta), 0, item.end - minimum));
    } else if (mode === "right") {
      item.end = rounded(clamp(snap(base.end + delta), item.start + minimum, state.end));
    } else {
      const length = Math.min(state.end, base.end - base.start);
      const start = base.start + delta;
      const nearStart = snap(start);
      const target = nearStart !== start ? nearStart : snap(start + length) - length;
      item.start = rounded(clamp(target, 0, state.end - length));
      item.end = rounded(Math.min(state.end, item.start + length));
    }
  }

  bindClipDrag(textLane, (target) => {
    const block = target.closest("[data-ve-text-clip]");
    const button = target.closest("button");
    const item = active().texts.find((row) => row.id === block?.dataset.veTextClip);
    if (!item || !button) return null;
    const mode = button.dataset.veTextEdge || "body";
    const base = { start: item.start, end: Math.min(item.end, state.end) };
    return {
      move: (delta) => {
        slideText(item, mode, base, delta);
        const start = percentAt(item.start);
        block.style.left = `${start}%`;
        block.style.width = `${percentAt(item.end) - start}%`;
        drawOverlay();
      },
      finish: (moved) => {
        if (moved) changed();
        selectCopy("text", item.id, !moved);
        if (!moved) textLane.querySelector(`[data-ve-text="${CSS.escape(item.id)}"]`)?.focus({ preventScroll: true });
      },
    };
  });
  textLane.addEventListener("keydown", (event) => {
    const block = event.target.closest("[data-ve-text-clip]");
    const item = active()?.texts.find((row) => row.id === block?.dataset.veTextClip);
    const delta = dragStep(event);
    if (!item || !delta || state.busy) return;
    event.preventDefault();
    pause();
    const mode = event.target.dataset.veTextEdge || "body";
    const index = Array.from(block.children).indexOf(event.target);
    slideText(item, mode, { start: item.start, end: Math.min(item.end, state.end) }, delta, false);
    changed();
    selectCopy("text", item.id, false);
    textLane.querySelector(`[data-ve-text-clip="${CSS.escape(item.id)}"]`)?.children[index]?.focus({ preventScroll: true });
  });

  function moveScene(order, index) {
    const list = state.timeline.map((scene) => scene.order);
    const previous = list.indexOf(order);
    if (previous === -1) return;
    const to = clamp(index, 0, list.length - 1);
    if (to === previous) {
      selectScene(order);
      return;
    }
    list.splice(previous, 1);
    list.splice(to, 0, order);
    active().scene_order = list;
    state.selectedScene = order;
    recalculate();
    seek(timelineScene(order).start);
    selectTab("scene");
    renderTimeline();
    changed();
  }

  bindClipDrag(sceneLane, (target) => {
    const button = target.closest("[data-ve-scene]");
    if (!button) return null;
    const order = Number(button.dataset.veScene);
    const remaining = state.timeline.filter((scene) => scene.order !== order);
    let drop = state.timeline.findIndex((scene) => scene.order === order);
    return {
      move: (_, time) => {
        const insert = remaining.findIndex((scene) => time < scene.start + scene.length / 2);
        drop = insert === -1 ? remaining.length : insert;
        button.dataset.dragging = "true";
        sceneLane.dataset.reorder = "true";
        sceneLane.style.setProperty("--ve-scene-drop", `${percentAt(remaining[drop]?.start ?? state.end)}%`);
      },
      finish: (moved) => {
        delete button.dataset.dragging;
        delete sceneLane.dataset.reorder;
        if (moved) moveScene(order, drop);
        else selectScene(order);
      },
    };
  });
  sceneLane.addEventListener("keydown", (event) => {
    const order = Number(event.target.dataset.veScene);
    const delta = arrowDirection(event);
    if (!order || !delta || state.busy) return;
    event.preventDefault();
    pause();
    moveScene(order, state.timeline.findIndex((scene) => scene.order === order) + delta);
    sceneLane.querySelector(`[data-ve-scene="${order}"]`)?.focus({ preventScroll: true });
  });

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
    updateProjectActions();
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
      const response = await api(path("/music"), { method: "POST", headers: generationHeaders(project), body: data });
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

  const VIDEO_FILE = /\.(mp4|mov|webm)$/i;

  function videoFiles(list) {
    const files = [...(list || [])];
    const ok = files.filter((file) => VIDEO_FILE.test(file.name));
    if (files.length && ok.length < files.length) toast(`${files.length - ok.length} file dilewati: hanya MP4, MOV, atau WebM.`, "err");
    return ok;
  }

  // "Proyek dari video": proyek editor baru dari video di PC, tanpa generate di Flow
  async function newProjectFromVideos(list) {
    const files = videoFiles(list);
    if (!files.length || state.busy || projectActionsBlocked()) return;
    if (files.length > 50) { toast("Maksimal 50 video sekali pilih.", "err"); return; }
    pause();
    if (state.project && await saveDraft() === false) return;
    setBusy(true);   // sibuk → tarik-lepas file kedua tidak memulai proyek baru lagi
    saveStatus(`Menyiapkan ${files.length} video…`);
    try {
      const data = new FormData();
      for (const file of files) data.append("files", file, file.name);
      const response = await api("/api/video-editor/projects/new", { method: "POST", body: data });
      setBusy(false);   // loadProject() menolak berjalan selama sibuk → lepas dulu supaya proyek baru terbuka
      await loadProjects(`local:${response.editor_key}`, true);
      toast(`Proyek “${response.title}” dibuat dari ${files.length} video.`, "ok");
    } catch (error) {
      saveStatus("Proyek gagal dibuat");   // tanpa tombol "Simpan ulang": tidak ada draf yang gagal disimpan
      toast(error.message, "err");
    } finally {
      setBusy(false);
      byId("veNewFiles").value = "";
    }
  }

  async function uploadScene(list) {
    const files = videoFiles(list instanceof File ? [list] : list);
    if (!files.length || !active() || state.busy) return;
    const project = state.project;
    pause();
    setBusy(true);
    try {
      if (!await saveDraft()) return;
      saveStatus(files.length > 1 ? `Menambahkan ${files.length} video…` : "Menambahkan scene…");
      const data = new FormData();
      for (const file of files) data.append("files", file, file.name);
      const response = await api(path("/scenes"), { method: "POST", headers: generationHeaders(project), body: data });
      if (project !== state.project) return;
      const orders = new Set(project.scenes.map((scene) => scene.order));
      const added = response.scene || response.scenes.find((scene) => !orders.has(scene.order));
      project.scenes = response.scenes;
      project.draft.scene_order = response.draft.scene_order;
      project.draft.speeds = response.draft.speeds;
      syncProjectCount();
      recalculate();
      if (added) selectScene(added.order);
      renderAll();
      saveStatus(files.length > 1 ? `${files.length} video ditambahkan` : "Scene ditambahkan");
    } catch (error) {
      saveStatus("Scene gagal ditambahkan");
      toast(error.message, "err");
    } finally {
      setBusy(false);
      byId("veSceneFile").value = "";
    }
  }

  function renderExport() {
    const task = state.project?.export;
    toggle("veExportStatus", Boolean(task && task.status !== "idle"));
    byId("veExportStatus").innerHTML = taskMarkup(task, "export");
    byId("veExportStatus").setAttribute("aria-busy", String(taskRunning(task)));
    byId("veExportOpen").disabled = state.exportPending || taskRunning(task) || captionBusy();
    updateProjectActions();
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
    const source = state.project.scenes[0];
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
      state.project.export = await postProject("/export", structuredClone(active()));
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
      project.caption_task = await postProject("/captions", { language: state.language });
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
    indexCaptions();
    state.cue = task.captions[0]?.id ?? null;
    renderCaptionLane();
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
    if (input.id === "veMusicGain") {
      setMusicDb(input);
      return;
    }
    if (input.id === "veDialogueGain") {
      setDialogueDb(input);
      return;
    }
    if (input.id === "veFontSizeRange") {
      setFontSize(input);
      return;
    }
    const isCaption = input.id === "veCaptionText";
    if (isCaption || input.id === "veTextContent") {
      const item = isCaption ? captionSelected() : textSelected();
      if (!item) return;
      item.text = input.value;
      changed();
      if (isCaption) renderCaptionLane();
      else renderTextLane();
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
        setDialogueDb(input);
        break;
      case "veMusicVolume":
        setMusicDb(input);
        break;
      case "veLanguage":
        state.language = input.value;
        break;
      case "veCaptionEnabled":
        active().captions_enabled = input.checked;
        changed();
        renderCaptionLane();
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
    const { veTab, veScene, veCaption, veText, vePreset, veSpeed, veAct, veDbReset } = button.dataset;
    if (veDbReset) {
      const input = q(veDbReset);
      input.value = 0;
      if (veDbReset === "veMusicVolume") setMusicDb(input);
      else setDialogueDb(input);
    }
    if (event.detail && (sceneLane.contains(button) || textLane.contains(button))) return;
    if (veTab) selectTab(veTab);
    if (veScene) selectScene(Number(veScene));
    if (veCaption) selectCopy("caption", veCaption);
    if (veText) selectCopy("text", veText);
    if (vePreset !== undefined) setPreset(Number(vePreset));
    if (veSpeed) setSpeed(Number(veSpeed));
    switch (veAct) {
      case "add-scene":
        byId("veSceneFile").click();
        break;
      case "scene-left":
      case "scene-right":
        pause();
        moveScene(state.selectedScene, state.timeline.findIndex((scene) => scene.order === state.selectedScene) + (veAct === "scene-left" ? -1 : 1));
        break;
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
  byId("veRefresh").addEventListener("click", refreshProjects);
  byId("veSaveRetry").addEventListener("click", () => state.reloadRequired ? refreshProjects() : saveDraft());
  byId("veResetProject").addEventListener("click", () => openProjectAction("reset"));
  byId("veDeleteProject").addEventListener("click", () => openProjectAction("remove"));
  byId("veRestoreOpen").addEventListener("click", () => openProjectAction("restore"));
  byId("veProjectForm").addEventListener("submit", changeProject);
  projectCancel.addEventListener("click", () => projectDialog.close());
  projectDialog.addEventListener("cancel", (event) => {
    if (state.projectChanging) event.preventDefault();
  });
  editor.addEventListener("keydown", (event) => {
    if (event.key !== "Delete" || event.repeat || !active() || state.busy || projectDialog.open) return;
    const clip = event.target.closest?.("[data-ve-text-clip], [data-ve-overlay='text']");
    if (!clip) return;
    const id = clip.dataset.veTextClip || clip.dataset.id;
    if (!active().texts.some((item) => item.id === id)) return;
    event.preventDefault();
    state.text = id;
    deleteCopy(false);
    inspector.querySelector("[data-ve-act='add-text']")?.focus();
  });
  byId("veBackStudio").addEventListener("click", () => go("generator"));
  byId("openVideoEditor").addEventListener("click", () => go("editor"));
  byId("veFromMerge").addEventListener("click", () => {
    const id = byId("mergeProject").value;
    byId("mergeDialog").close();
    go("editor");
    if (id) loadProjects(id);
  });
  byId("veMusicFile").addEventListener("change", (event) => uploadMusic(event.target.files[0]));
  byId("veSceneFile").addEventListener("change", (event) => uploadScene(event.target.files));
  byId("veNewProject").addEventListener("click", () => byId("veNewFiles").click());
  byId("veEmptyNew").addEventListener("click", () => byId("veNewFiles").click());
  byId("veNewFiles").addEventListener("change", (event) => newProjectFromVideos(event.target.files));
  // Seret & lepas video dari folder Windows: ke linimasa proyek yang terbuka, atau jadi proyek baru
  const editorPage = byId("page-editor");
  const hasFiles = (event) => [...(event.dataTransfer?.types || [])].includes("Files");
  let dragDepth = 0;
  editorPage.addEventListener("dragenter", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    dragDepth++;
    editorPage.classList.add("ve-dragging");
  });
  editorPage.addEventListener("dragover", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  });
  editorPage.addEventListener("dragleave", (event) => {
    if (!hasFiles(event)) return;
    dragDepth = Math.max(0, dragDepth - 1);
    if (!dragDepth) editorPage.classList.remove("ve-dragging");
  });
  editorPage.addEventListener("drop", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    dragDepth = 0;
    editorPage.classList.remove("ve-dragging");
    if (active()) uploadScene(event.dataTransfer.files);
    else newProjectFromVideos(event.dataTransfer.files);
  });
  byId("veTimelineMusic").addEventListener("click", () => {
    selectTab("music");
    byId("veMusicFile").click();
  });
  seekInput.addEventListener("input", (event) => seek(Number(event.target.value)));

  // Layar penuh: pratinjau + tombol putar/geser memenuhi layar (Esc atau tombol yang sama untuk keluar).
  const previewBox = byId("veStage").closest(".ve-preview");
  const fullscreenButton = byId("veFullscreen");
  function toggleFullscreen() {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else previewBox.requestFullscreen?.().catch(() => {});
  }
  fullscreenButton.addEventListener("click", toggleFullscreen);
  byId("veStage").addEventListener("dblclick", (event) => {
    if (!event.target.closest(".ve-overlay-item")) toggleFullscreen();
  });
  document.addEventListener("fullscreenchange", () => {
    const on = document.fullscreenElement === previewBox;
    previewBox.classList.toggle("ve-fullscreen", on);
    fullscreenButton.setAttribute("aria-label", on ? "Keluar dari layar penuh" : "Layar penuh");
    fullscreenButton.title = on ? "Keluar dari layar penuh (Esc)" : "Layar penuh (F)";
    state.layout = "";
    requestAnimationFrame(layoutOverlay);
  });
  byId("veZoom").addEventListener("change", (event) => {
    const scroll = byId("veTimelineScroll");
    const anchor = percentAt(state.time) / 100;
    const before = ruler.getBoundingClientRect();
    const viewport = scroll.getBoundingClientRect();
    const keepAt = clamp(before.left + anchor * before.width, viewport.left + 80, viewport.right - 14);
    timelineGrid.style.setProperty("--ve-zoom", event.target.value);
    const after = ruler.getBoundingClientRect();
    scroll.scrollLeft += after.left + anchor * after.width - keepAt;
  });
  byId("vePlay").addEventListener("click", togglePlayback);
  document.addEventListener("keydown", (event) => {
    if ((event.code !== "Space" && event.code !== "KeyF") || !isVisible() || !active() || event.defaultPrevented) return;
    if (event.code === "Space" && state.busy) return;
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || event.isComposing) return;
    if (event.target.closest?.("input:not([type=range]), textarea, select, [contenteditable]:not([contenteditable='false']), [role='menu']")) return;
    if (document.querySelector("dialog[open], [aria-modal='true']:not(.hidden):not([hidden])")) return;
    event.preventDefault();
    if (event.repeat) return;
    if (event.code === "KeyF") toggleFullscreen();
    else togglePlayback();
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
