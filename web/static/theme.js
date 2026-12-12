"use strict";
// Runs in <head> before first paint, so the page doesn't flash light then dark.
// data-theme: light | dark | stage | tweed; data-tone: light | dark (for colours shared by dark themes).
(() => {
  const root = document.documentElement;
  window.applyTheme = (pick) => {
    const t = pick === "auto" || !pick ? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light") : pick;
    root.dataset.theme = t;
    root.dataset.tone = t === "dark" || t === "stage" ? "dark" : "light";
  };
  let pick = "auto";
  try { pick = localStorage.getItem("theme") || "auto"; } catch { /* storage blocked: follow the system */ }
  window.applyTheme(pick);
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
    let p = "auto";
    try { p = localStorage.getItem("theme") || "auto"; } catch { /* ignore */ }
    if (p === "auto") window.applyTheme("auto");
  });
})();
