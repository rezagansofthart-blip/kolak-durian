"use strict";

importScripts("fill-draft.js");

const destinations = Object.freeze({
  muse: "https://muse.ai/",
  gemini: "https://gemini.google.com/app",
});
const trackingKey = "draftTabs";
const ticketPattern = /^[A-Za-z0-9_-]{43}$/;
const retentionMs = 30 * 60 * 1000;
const maxTrackedDrafts = 64;
let windowActions = Promise.resolve();
const preparing = new Set();
const shownTickets = new Map();

// Aktivasi tab dan perubahan jendela berurutan agar klik Lihat tidak kalah oleh proses minimalkan.
function queueWindowAction(action) {
  const pending = windowActions.then(action);
  windowActions = pending.catch(() => {});
  return pending;
}

async function rememberDraft(ticket, handoffTabId, draftTabId) {
  const stored = await chrome.storage.session.get(trackingKey);
  const now = Date.now();
  const recent = Object.entries(stored[trackingKey] || {}).filter(([key, entry]) =>
    key !== ticket && entry.expiresAt > now).sort(([, a], [, b]) => a.expiresAt - b.expiresAt).slice(-(maxTrackedDrafts - 1));
  const tracked = Object.fromEntries(recent);
  tracked[ticket] = { handoffTabId, draftTabId, expiresAt: now + retentionMs };
  await chrome.storage.session.set({ [trackingKey]: tracked });
}

async function focusTab(tabId, ticket) {
  if (!Number.isInteger(tabId)) return false;
  try {
    const tab = await chrome.tabs.update(tabId, { active: true });
    if (!tab) return false;
    const window = await chrome.windows.get(tab.windowId);
    if (window.state === "minimized") await chrome.windows.update(tab.windowId, { state: "normal" });
    await chrome.windows.update(tab.windowId, { focused: true });
    const now = Date.now();
    for (const [key, expiry] of shownTickets) {
      if (key === ticket || expiry <= now) shownTickets.delete(key);
    }
    if (shownTickets.size >= maxTrackedDrafts) shownTickets.delete(shownTickets.keys().next().value);
    shownTickets.set(ticket, now + retentionMs);
    for (const draft of preparing) {
      if (draft.windowId === tab.windowId) draft.keepVisible = true;
    }
    return true;
  } catch { return false; }
}

async function showDraft(ticket, fallbackTabId) {
  const stored = await chrome.storage.session.get(trackingKey);
  const entry = stored[trackingKey]?.[ticket];
  if (entry?.expiresAt > Date.now()) {
    if (await focusTab(entry.draftTabId, ticket)) return { status: "shown" };
    if (await focusTab(entry.handoffTabId, ticket)) return { status: "handoff" };
  }
  return { status: await focusTab(fallbackTabId, ticket) ? "missing" : "error" };
}

async function minimizeDraftWindow(draft) {
  if (!draft.keepVisible && (shownTickets.get(draft.ticket) || 0) <= Date.now()) {
    await chrome.windows.update(draft.windowId, { state: "minimized" });
  }
}

function allowedDraft(draft) {
  return draft && Object.hasOwn(destinations, draft.provider) && typeof draft.prompt === "string" &&
    draft.prompt.trim().length && draft.prompt.length <= 225000 && Array.isArray(draft.images) && draft.images.length <= 4 &&
    draft.images.every((image) => /^KD-0[1-4]-(storyboard|referensi)\.jpg$/.test(image?.name) &&
      typeof image.base64 === "string" && image.base64.length <= 3333340);
}

function waitForDestination(tabId, origin) {
  return new Promise((resolve) => {
    function finish(ready) {
      clearTimeout(timer);
      chrome.tabs.onUpdated.removeListener(updated);
      chrome.tabs.onRemoved.removeListener(removed);
      resolve(ready);
    }
    function check(tab) {
      if (tab.status === "complete" && tab.url && new URL(tab.url).origin === origin) finish(true);
    }
    function updated(id, info, tab) {
      if (id === tabId && info.status === "complete") check(tab);
    }
    function removed(id) { if (id === tabId) finish(false); }
    const timer = setTimeout(() => finish(false), 16000);
    chrome.tabs.onUpdated.addListener(updated);
    chrome.tabs.onRemoved.addListener(removed);
    chrome.tabs.get(tabId).then(check, () => finish(false));
  });
}

async function prepareDraft(ticket, draft, handoff) {
  const url = new URL(destinations[draft.provider]);
  const preparation = { ticket, windowId: handoff.windowId, keepVisible: false };
  try {
    const tab = await queueWindowAction(async () => {
      preparing.add(preparation);
      let created;
      try {
        created = await chrome.tabs.create({ url: url.href, windowId: handoff.windowId, openerTabId: handoff.id, active: true });
        await minimizeDraftWindow(preparation);
        return created;
      } finally {
        await rememberDraft(ticket, handoff.id, created?.id ?? null);
      }
    });
    if (!await waitForDestination(tab.id, url.origin)) return { status: "composer" };
    const [injection] = await chrome.scripting.executeScript({
      target: { tabId: tab.id }, func: fillBrowserDraft,
      args: [url.origin, draft.provider, draft.prompt, draft.images],
    });
    return injection?.result || { status: "error" };
  } finally {
    // Chrome bisa memulihkan jendela ketika tab barunya selesai dimuat.
    // Jangan meminimalkan lagi kalau pengguna sudah memilih Lihat draf.
    await queueWindowAction(() => minimizeDraftWindow(preparation)).catch(() => {});
    preparing.delete(preparation);
  }
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (sender.frameId !== 0 || !Number.isInteger(sender.tab?.id) || !sender.url ||
      typeof message?.ticket !== "string" || !ticketPattern.test(message.ticket)) return false;
  const from = new URL(sender.url);
  if (from.protocol !== "http:" || from.hostname !== "127.0.0.1" || from.pathname !== "/browser-ai") return false;
  let action;
  if (message.action === "fill-draft" && allowedDraft(message.draft)) {
    action = prepareDraft(message.ticket, message.draft, sender.tab);
  } else if (message.action === "show-draft") {
    action = queueWindowAction(() => showDraft(message.ticket, sender.tab.id));
  } else {
    return false;
  }
  action.then(respond, () => respond({ status: "error" }));
  return true;
});
