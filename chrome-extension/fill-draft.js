"use strict";

// Fungsi ini berjalan hanya di tab baru yang dibuka oleh ekstensi.
async function fillBrowserDraft(origin, provider, prompt, images) {
  if (location.origin !== origin) return { status: "composer" };

  const selectors = {
    muse: 'textarea[aria-label="Message"]',
    gemini: '.ql-editor[role="textbox"][contenteditable="true"]',
  };
  const editor = () => [...document.querySelectorAll(selectors[provider])].find((node) =>
    node.getClientRects().length && !node.disabled && node.getAttribute("aria-disabled") !== "true");
  const value = (node) => (node.value ?? node.innerText ?? "").replace(/\s+/g, " ").trim();

  function needsUser() {
    if (/just a moment|verify you are human|verifikasi bahwa anda manusia/i.test(document.title)) return true;
    return [...document.querySelectorAll('button, a, [role="button"]')].some((node) =>
      node.getClientRects().length && !node.closest('[aria-hidden="true"]') &&
      /^(?:log in|login|sign in|masuk|masuk dengan google)$/i.test((node.getAttribute("aria-label") || node.innerText || "").trim()));
  }

  function waitFor(read, duration) {
    return new Promise((resolve) => {
      const initial = read();
      if (initial) { resolve(initial); return; }
      const observer = new MutationObserver(() => {
        const now = read();
        if (now) finish(now);
      });
      const timeout = setTimeout(() => finish(read()), duration);
      function finish(result) {
        clearTimeout(timeout);
        observer.disconnect();
        resolve(result);
      }
      observer.observe(document.body, { childList: true, subtree: true, attributes: true, characterData: true });
    });
  }

  function composer(node) {
    if (provider === "muse") return node.closest('[role="button"],form') || node.parentElement.parentElement;
    if (provider === "gemini" && node.closest("fieldset")) return node.closest("fieldset");
    if (node.closest("form")) return node.closest("form");
    for (let parent = node.parentElement; parent && parent !== document.body; parent = parent.parentElement) {
      if (parent.querySelector('input[type="file"][accept*="image/"]')) return parent;
    }
    return node.parentElement;
  }

  function uploadInput(scope) {
    if (provider === "gemini") return scope.querySelector('input[type="file"][accept*="image/"]');
    const inputs = scope.querySelectorAll('input[type="file"]');
    return inputs.length === 1 ? inputs[0] : null;
  }

  function attachmentNodes(scope) {
    return [...scope.querySelectorAll('[title], [aria-label], img[alt], img[src^="blob:"]')];
  }

  function filesVisible(files, scope, before) {
    const nodes = attachmentNodes(scope).filter((node) => !before.has(node));
    const labels = nodes.map((node) => [node.getAttribute("title"), node.getAttribute("aria-label"), node.getAttribute("alt")].join(" "));
    if (files.every((file) => labels.some((label) => label.includes(file.name)) || scope.innerText.includes(file.name))) return true;
    const previews = nodes.filter((node) => node.tagName === "IMG" &&
      (node.getAttribute("src")?.startsWith("blob:") || /^(uploaded image|gambar yang diunggah|image preview|pratinjau gambar)$/i.test(node.alt)) &&
      node.getClientRects().length);
    return previews.length >= files.length;
  }

  let target = await waitFor(() => needsUser() || editor(), 9000);
  if (!target || target === true) return { status: "composer" };
  // Beberapa editor memuat draf tersimpan setelah kolomnya pertama muncul.
  await new Promise((resolve) => setTimeout(resolve, 400));
  target = editor();
  if (!target || needsUser()) return { status: "composer" };
  const existing = attachmentNodes(composer(target)).some((node) =>
    /^(?:remov[e]|hapus) (?:attachment|lampiran|.+\.(png|jpe?g|webp|gif|pdf|txt))\b/i.test(node.getAttribute("aria-label") || ""));
  if (value(target) || existing) return { status: "existing" };

  let attached = images.length === 0;
  if (images.length) {
    const files = images.map(({ name, base64 }) => new File(
      [Uint8Array.from(atob(base64), (character) => character.charCodeAt(0))], name, { type: "image/jpeg" },
    ));
    const scope = composer(target);
    const before = new Set(attachmentNodes(scope));
    const input = uploadInput(scope);
    const transfer = new DataTransfer();
    files.forEach((file) => transfer.items.add(file));
    if (input && (input.multiple || files.length === 1)) {
      input.files = transfer.files;
      input.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
    } else {
      target.focus();
      target.dispatchEvent(new ClipboardEvent("paste", { clipboardData: transfer, bubbles: true, cancelable: true, composed: true }));
    }
    attached = Boolean(await waitFor(() => {
      const field = editor();
      return field && filesVisible(files, composer(field), before);
    }, 6500));
    target = editor();
    if (!target || needsUser()) return { status: "composer" };
    if (value(target)) return { status: "existing" };
  }

  target.focus();
  if (target instanceof HTMLTextAreaElement) {
    const setValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
    setValue.call(target, prompt);
    target.dispatchEvent(new InputEvent("input", { inputType: "insertText", bubbles: true, composed: true, data: prompt }));
  } else {
    document.execCommand("insertText", false, prompt);
  }
  const normalized = prompt.replace(/\s+/g, " ").trim();
  const promptMatches = await waitFor(() => {
    const field = editor();
    return field && value(field) === normalized;
  }, 1500);
  return { status: !promptMatches ? "prompt" : attached ? "ok" : "image" };
}
