// Mesin animasi tutorial Kolak Durian. Semua digambar dari waktu t (detik), jadi setiap frame bisa
// dirender ulang persis sama: window.seek(t) lalu screenshot.
const W = 1920, H = 1080, BASE = 1.5;            // gambar layar 1280x720 → panggung 1920x1080
const BOX = window.BOXES || {};
const ease = (x) => x < 0 ? 0 : x > 1 ? 1 : (x < .5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const lerp = (a, b, k) => a + (b - a) * k;

class Builder {
  constructor() {
    this.t = 0; this.shots = []; this.cams = []; this.moves = []; this.clicks = []; this.spots = [];
    this.caps = []; this.layers = []; this.cursorVis = [{ t: 0, on: false }]; this.cur = null; this.steps = [];
    this.pos = { space: "stage", x: 1500, y: 760 };
  }
  wait(d) { this.t += d; return this; }
  ref(r) {
    if (r && r.b) return { x: r.b[0], y: r.b[1], w: r.b[2], h: r.b[3], cx: r.b[0] + r.b[2] / 2, cy: r.b[1] + r.b[3] / 2 };
    const [shot, key] = r.includes(":") ? r.split(":") : [this.cur, r];
    const b = (BOX[shot] || {})[key];
    if (!b) throw new Error("box tidak ada: " + shot + ":" + key);
    return { x: b[0], y: b[1], w: b[2], h: b[3], cx: b[0] + b[2] / 2, cy: b[1] + b[3] / 2 };
  }
  shot(name, fade = .35) { this.shots.push({ t: this.t, name, fade }); this.cur = name; return this; }
  cam(z = 1, target = null, dur = 1.1) {
    let cx = 640, cy = 360;
    if (target && (typeof target === "string" || target.b)) { const b = this.ref(target); cx = b.cx; cy = b.cy; }
    else if (target) { cx = target[0]; cy = target[1]; }
    this.cams.push({ t: this.t, dur, z, cx, cy }); return this;
  }
  cursor(on) { this.cursorVis.push({ t: this.t, on }); return this; }
  go(target, dur = .8, dx = 0, dy = 0) {
    let to;
    if (Array.isArray(target)) to = { space: "stage", x: target[0], y: target[1] };
    else { const b = this.ref(target); to = { space: "shot", x: b.cx + dx, y: b.cy + dy }; }
    this.moves.push({ t0: this.t, t1: this.t + dur, from: this.pos, to }); this.pos = to; this.t += dur; return this;
  }
  click(after = .25) { this.clicks.push(this.t); this.t += after; return this; }
  spot(target, dur, pad = 8, round = 14) {
    const b = this.ref(target);
    this.spots.push({ t0: this.t, t1: this.t + dur, x: b.x - pad, y: b.y - pad, w: b.w + pad * 2, h: b.h + pad * 2, r: round }); return this;
  }
  spotAt(target, t0, dur, pad = 8) { const s = this.t; this.t = t0; this.spot(target, dur, pad); this.t = s; return this; }
  say(html, step = null, top = false) {
    const last = this.caps[this.caps.length - 1]; if (last && last.t1 == null) last.t1 = this.t;
    this.caps.push({ t0: this.t, t1: null, html, step, top }); return this;
  }
  hush() { const last = this.caps[this.caps.length - 1]; if (last && last.t1 == null) last.t1 = this.t; return this; }
  layer(html, dur, opts = {}) { this.layers.push({ t0: this.t, t1: this.t + dur, html, ...opts }); return this; }
  layerAt(t0, html, dur, opts = {}) { this.layers.push({ t0, t1: t0 + dur, html, ...opts }); return this; }
  finish(pad = .6) { this.t += pad; this.hush(); this.duration = this.t; return this; }
}

// ---------------------------------------------------------------------------------- render
let V = null, els = {};
function camAt(t) {
  let z = 1, cx = 640, cy = 360;
  for (const c of V.cams) {
    if (t < c.t) break;
    const k = ease((t - c.t) / c.dur);
    z = lerp(z, c.z, k); cx = lerp(cx, c.cx, k); cy = lerp(cy, c.cy, k);
    if (k < 1) break;
  }
  const hw = 640 / z, hh = 360 / z;
  cx = clamp(cx, hw, 1280 - hw); cy = clamp(cy, hh, 720 - hh);
  return { z, cx, cy };
}
// Kamera dihitung bertahap: tiap keyframe mulai dari posisi akhir keyframe sebelumnya.
function camAt2(t) {
  let st = { z: 1, cx: 640, cy: 360 };
  for (const c of V.cams) {
    if (t < c.t) break;
    const k = ease((t - c.t) / c.dur);
    st = { z: lerp(st.z, c.z, k), cx: lerp(st.cx, c.cx, k), cy: lerp(st.cy, c.cy, k) };
  }
  const hw = 640 / st.z, hh = 360 / st.z;
  return { z: st.z, cx: clamp(st.cx, hw, 1280 - hw), cy: clamp(st.cy, hh, 720 - hh) };
}
function toStage(cam, x, y) { const s = BASE * cam.z; return { x: (x - cam.cx) * s + W / 2, y: (y - cam.cy) * s + H / 2 }; }

function curAt(t, cam) {
  let p = V.moves.length ? V.moves[0].from : { space: "stage", x: 1500, y: 760 };
  let seg = null;
  for (const m of V.moves) { if (t >= m.t0) seg = m; else break; }
  const conv = (q) => q.space === "shot" ? toStage(cam, q.x, q.y) : { x: q.x, y: q.y };
  if (!seg) return conv(p);
  const a = conv(seg.from), b = conv(seg.to), k = ease((t - seg.t0) / (seg.t1 - seg.t0));
  return { x: lerp(a.x, b.x, k), y: lerp(a.y, b.y, k) - Math.sin(Math.PI * clamp(k, 0, 1)) * 18 };
}
function visAt(t) {
  let on = false, since = 0;
  for (const v of V.cursorVis) { if (t >= v.t) { on = v.on; since = v.t; } }
  const k = clamp((t - since) / .25, 0, 1);
  return on ? k : 1 - k;
}

function build(video) {
  V = video;
  const stage = document.getElementById("stage");
  stage.innerHTML = `<div id="cam"><img id="shotA" class="shot"><img id="shotB" class="shot"></div>
    <div id="spots"></div><div id="layersBelow"></div><div id="cap"><div class="cap-in"><span class="cap-step"></span><span class="cap-text"></span></div></div>
    <div id="layers"></div><div id="ripple"></div><div id="cursor"><svg viewBox="0 0 32 32" width="46" height="46"><path d="M5 3 L5 25 L11 19.5 L15 28.5 L19.5 26.5 L15.5 17.8 L23.5 17.8 Z" fill="#fff" stroke="#10241a" stroke-width="2" stroke-linejoin="round"/></svg></div>
    <div id="brand"><img src="icon.png"><span>Tutorial Kolak Durian</span></div>`;
  els = {
    cam: document.getElementById("cam"), A: document.getElementById("shotA"), B: document.getElementById("shotB"),
    spots: document.getElementById("spots"), cap: document.getElementById("cap"), layers: document.getElementById("layers"),
    below: document.getElementById("layersBelow"), cursor: document.getElementById("cursor"), ripple: document.getElementById("ripple"),
    capStep: document.querySelector(".cap-step"), capText: document.querySelector(".cap-text"), brand: document.getElementById("brand"),
  };
  for (const L of V.layers) {
    const d = document.createElement("div"); d.className = "layer " + (L.cls || ""); d.innerHTML = L.html;
    (L.below ? els.below : els.layers).appendChild(d); L.el = d;
    L.kids = [...d.querySelectorAll("[data-in]")].map((e) => ({ e, at: +e.dataset.in, out: e.dataset.out ? +e.dataset.out : null, anim: e.dataset.anim || "up" }));
    L.types = [...d.querySelectorAll("[data-type]")].map((e) => ({ e, at: +e.dataset.type, full: e.textContent, speed: +(e.dataset.speed || 22) }));
    L.types.forEach((x) => (x.e.textContent = ""));
  }
  for (const s of V.spots) { const d = document.createElement("div"); d.className = "spot"; els.spots.appendChild(d); s.el = d; }
  const pre = [...new Set(V.shots.map((s) => s.name))];
  return Promise.all(pre.map((n) => new Promise((ok) => { const i = new Image(); i.onload = i.onerror = ok; i.src = `shots/${n}.jpg`; })));
}

function seek(t) {
  // gambar layar + crossfade
  let ci = -1; V.shots.forEach((s, i) => { if (t >= s.t) ci = i; });
  if (ci >= 0) {
    const cur = V.shots[ci], prev = V.shots[ci - 1];
    const k = cur.fade ? clamp((t - cur.t) / cur.fade, 0, 1) : 1;
    const src = `shots/${cur.name}.jpg`;
    if (els.A.dataset.src !== src) { els.A.src = src; els.A.dataset.src = src; }
    els.A.style.opacity = 1;
    if (prev && k < 1) {
      const ps = `shots/${prev.name}.jpg`;
      if (els.B.dataset.src !== ps) { els.B.src = ps; els.B.dataset.src = ps; }
      els.B.style.opacity = 1 - k; els.B.style.display = "block";
    } else els.B.style.display = "none";
    // gambar baru di bawah, lama memudar di atas
    els.A.style.zIndex = 1; els.B.style.zIndex = 2;
  }
  const cam = camAt2(t);
  const s = BASE * cam.z;
  els.cam.style.transform = `translate(${W / 2 - cam.cx * s}px, ${H / 2 - cam.cy * s}px) scale(${s})`;

  // sorotan
  for (const sp of V.spots) {
    const o = Math.min(clamp((t - sp.t0) / .3, 0, 1), clamp((sp.t1 - t) / .3, 0, 1));
    if (o <= 0) { sp.el.style.display = "none"; continue; }
    const a = toStage(cam, sp.x, sp.y), b = toStage(cam, sp.x + sp.w, sp.y + sp.h);
    const pulse = 1 + .03 * Math.sin((t - sp.t0) * 5);
    Object.assign(sp.el.style, { display: "block", left: a.x + "px", top: a.y + "px", width: (b.x - a.x) + "px", height: (b.y - a.y) + "px",
      opacity: o, borderRadius: sp.r * s + "px", transform: `scale(${pulse})` });
  }
  // lapisan
  for (const L of V.layers) {
    const fi = L.fade ?? .4;
    const fin = L.fin ?? fi;
    const o = Math.min(fin > 0 ? clamp((t - L.t0) / fin, 0, 1) : (t >= L.t0 ? 1 : 0), clamp((L.t1 - t) / fi, 0, 1));
    if (o <= 0) { L.el.style.display = "none"; continue; }
    L.el.style.display = "block"; L.el.style.opacity = o;
    const enter = ease(clamp((t - L.t0) / .5, 0, 1));
    L.el.style.transform = L.pop === false ? "none" : `translateY(${(1 - enter) * 30}px) scale(${.97 + .03 * enter})`;
    const lt = t - L.t0;
    for (const k of L.kids) {
      let v = ease(clamp((lt - k.at) / .35, 0, 1));
      if (k.out != null) v = Math.min(v, 1 - ease(clamp((lt - k.out) / .3, 0, 1)));
      k.e.style.opacity = v;
      k.e.style.transform = k.anim === "none" ? "none" : k.anim === "pop" ? `scale(${.85 + .15 * v})` : `translateY(${(1 - v) * 16}px)`;
      k.e.style.visibility = v <= 0 ? "hidden" : "visible";
    }
    for (const ty of L.types) {
      const n = Math.floor(clamp((lt - ty.at) * ty.speed, 0, ty.full.length));
      const blink = lt > ty.at && n < ty.full.length ? "|" : "";
      ty.e.textContent = ty.full.slice(0, n) + blink;
    }
    if (L.follow) { // ikut kursor (mis. file yang diseret)
      const c = curAt(t, cam); L.el.style.left = (c.x + 26) + "px"; L.el.style.top = (c.y + 22) + "px";
    }
  }
  // teks penjelasan
  let cap = null; for (const c of V.caps) if (t >= c.t0 && t < (c.t1 ?? 1e9)) cap = c;
  if (cap) {
    const o = Math.min(clamp((t - cap.t0) / .35, 0, 1), clamp(((cap.t1 ?? 1e9) - t) / .35, 0, 1));
    if (els.capText.dataset.h !== cap.html) { els.capText.innerHTML = cap.html; els.capText.dataset.h = cap.html; }
    els.cap.classList.toggle("top", !!cap.top);
    els.capStep.textContent = cap.step || ""; els.capStep.style.display = cap.step ? "inline-flex" : "none";
    els.cap.style.opacity = o; els.cap.style.transform = `translate(-50%, ${(1 - ease(o)) * 24}px)`;
  } else els.cap.style.opacity = 0;
  // kursor + klik
  const c = curAt(t, cam), vis = visAt(t);
  let press = 0; for (const ct of V.clicks) { const d = t - ct; if (d >= 0 && d < .5) press = Math.max(press, 1 - d / .5); }
  els.cursor.style.opacity = vis;
  els.cursor.style.transform = `translate(${c.x - 8}px, ${c.y - 6}px) scale(${1 - .18 * Math.sin(Math.PI * Math.min(1, (1 - press) * 2.2)) * (press > 0 ? 1 : 0)})`;
  let rip = null; for (const ct of V.clicks) { const d = t - ct; if (d >= 0 && d < .6) rip = d; }
  if (rip != null && vis > 0) {
    const k = rip / .6;
    Object.assign(els.ripple.style, { display: "block", left: c.x + "px", top: c.y + "px", opacity: 1 - k, transform: `translate(-50%,-50%) scale(${.3 + k * 1.4})` });
  } else els.ripple.style.display = "none";
  const titleOn = V.layers.some((L) => L.title && t >= L.t0 && t < L.t1);
  els.brand.style.opacity = titleOn || (cap && cap.top) ? 0 : 1;
}
window.seek = seek;
