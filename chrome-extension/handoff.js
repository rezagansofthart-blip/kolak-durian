"use strict";

const request = /^(show=)?([A-Za-z0-9_-]{43})$/.exec(location.hash.slice(1));

if (location.pathname === "/browser-ai" && request) {
  const [, show, ticket] = request;
  const announce = () => window.postMessage({ channel: "kd-browser-extension", action: "ready" }, location.origin);
  window.addEventListener("message", async (event) => {
    if (event.source !== window || event.origin !== location.origin || event.data?.channel !== "kd-browser-draft") return;
    if (event.data.action === "check") { announce(); return; }
    if (event.data.ticket !== ticket || event.data.action !== (show ? "show" : "fill")) return;
    let result;
    try {
      const message = show ? { action: "show-draft", ticket } : { action: "fill-draft", ticket, draft: event.data.draft };
      result = await chrome.runtime.sendMessage(message);
    }
    catch { result = { status: "error" }; }
    window.postMessage({ channel: "kd-browser-extension", action: show ? "shown" : "result", status: result?.status || "error" }, location.origin);
  });
  announce();
}
