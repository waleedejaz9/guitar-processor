"use strict";
// Patch Lab front end: upload -> breakdown -> tweak -> download. The server is stateless:
// the current patch lives here as base64 and every tweak sends it back with the edit.

const $ = (id) => document.getElementById(id);
const state = { firmware: "4.0", original: null, current: null, history: [], breakdown: null, fileName: "",
                libraryRef: null, unsaved: [] };

// --- player identity for the library (#16): a private random key kept in this browser ----------
function playerKey() {
  let k = localStorage.getItem("playerKey");
  if (!k || !/^[A-Za-z0-9_-]{32,128}$/.test(k)) {
    const b = crypto.getRandomValues(new Uint8Array(32));
    k = btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    localStorage.setItem("playerKey", k);
  }
  return k;
}
const playerName = () => localStorage.getItem("playerName") || "";

function el(tag, attrs = {}, ...children) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    n.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return n;
}

let toastTimer;
function toast(msg, isError = false) {
  const t = $("toast");
  t.textContent = msg;
  t.className = "toast" + (isError ? " error" : "");
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), isError ? 6000 : 2500);
}

async function api(path, body) {
  document.body.classList.add("busy");
  try {
    const headers = { "X-Player-Key": playerKey(), "X-Player-Name": encodeURIComponent(playerName()) };
    const res = await fetch(path, body === undefined ? { headers } : {
      method: "POST", headers: { ...headers, "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({ error: `server error ${res.status}` }));
    if (!res.ok) throw new Error(data.error || `server error ${res.status}`);
    return data;
  } finally {
    document.body.classList.remove("busy");
  }
}

function toBase64(buf) {
  let s = "";
  const bytes = new Uint8Array(buf);
  for (let i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
  return btoa(s);
}

// --- loading ------------------------------------------------------------------
async function loadFile(file) {
  if (!file) return;
  if (file.size > 64 * 1024) return toast("That file is too big to be an Ampero patch.", true);
  try {
    const b64 = toBase64(await file.arrayBuffer());
    const breakdown = await api("/api/describe", { file: b64, firmware: state.firmware });
    openPatch(b64, file.name, breakdown);
  } catch (e) {
    toast(e.message, true);
  }
}

function openPatch(b64, fileName, breakdown, libraryRef = null) {
  Object.assign(state, { original: b64, current: b64, history: [], breakdown, fileName, libraryRef, unsaved: [] });
  $("log").replaceChildren(el("li", { class: "muted" }, "Nothing changed yet."));
  $("byhand").replaceChildren();
  $("byhand-wrap").hidden = true;
  $("work").hidden = false;
  $("drop").classList.add("compact");
  $("drop").querySelector(".drop-title").textContent = `${fileName}: drop another patch to replace it`;
  render();
  showView("open");
}

async function edit(edits, label) {
  try {
    const r = await api("/api/apply", { file: state.current, firmware: state.firmware, edits });
    if (!r.changes.length && !r.by_hand.length) {
      toast("No change: the patch already has that.");
      render();
      return true;
    }
    state.history.push({ file: state.current, breakdown: state.breakdown });
    state.current = r.file;
    state.breakdown = r.breakdown;
    state.unsaved.push(...(r.changes.length ? r.changes : [label]).filter(Boolean));
    addLog(label, r.changes, r.by_hand);
    render();
    return true;
  } catch (e) {
    toast(e.message, true);
    render(); // put controls back to the patch's real values
    return false;
  }
}

function addLog(label, changes, byHand) {
  const log = $("log");
  if (log.querySelector(".muted")) log.replaceChildren();
  for (const c of changes) log.append(el("li", {}, c));
  if (!changes.length && label) log.append(el("li", {}, label));
  log.scrollTop = log.scrollHeight;
  if (byHand.length) {
    $("byhand-wrap").hidden = false;
    for (const h of byHand) $("byhand").append(el("li", {}, h));
  }
}

// --- rendering ----------------------------------------------------------------
function render() {
  const b = state.breakdown;
  $("name").value = b.name;
  $("tempo").value = b.tempo;
  $("undo").disabled = !state.history.length;
  const ref = state.libraryRef;
  $("save-lib").textContent = ref && ref.mine ? "Save as new version" : "Save to library";
  $("save-lib").title = ref ? (ref.mine ? `Adds a version to '${ref.title}' in your library` : `Saves your own copy of ${ref.owner}'s patch`) : "Keeps this patch, with every later version, in your library";
  $("reset").disabled = state.current === state.original;
  $("summary").textContent = b.summary;
  $("format").textContent = `File format ${b.format.version}: ${b.format.note}.` +
    (b.user_ir ? ` Uses User IR ${b.user_ir.slot} (${b.user_ir.name}).` : "");

  const problems = b.findings.filter((f) => f.level !== "info");
  $("findings").replaceChildren(...(problems.length
    ? problems.map((f) => el("li", { class: f.level }, `${f.where}: ${f.text}`))
    : [el("li", { class: "ok" }, "Checker: no problems found for firmware " + b.firmware + ".")]));

  $("chain").replaceChildren(...b.blocks.map((blk) => el("li", {},
    el("a", { href: `#blk-${blk.slot}`, class: blk.on ? "" : "off",
              title: blk.on ? "on" : "off at load",
              onclick: (ev) => { ev.preventDefault(); focusBlock(blk.slot); } },
      el("b", {}, blk.slot), blk.model || `#${blk.number}`))));

  $("blocks").replaceChildren(...b.blocks.map(renderBlock));
  $("controls").replaceChildren(...b.controls.lines.map((l) => el("li", {}, l)));
  $("controls-note").textContent = b.controls.note;
}

function focusBlock(slot) {
  const n = $(`blk-${slot}`);
  n.scrollIntoView({ behavior: "smooth", block: "center" });
  n.classList.add("flash");
  setTimeout(() => n.classList.remove("flash"), 900);
}

function renderBlock(blk) {
  const sw = el("button", {
    class: "switch", role: "switch", "aria-checked": String(blk.on),
    "aria-label": `${blk.slot} on/off`, title: blk.on ? "Switch off" : "Switch on",
    onclick: () => edit({ slots: { [blk.slot]: { on: !blk.on } } }),
  });
  const head = el("div", { class: "block-head" },
    el("div", {},
      el("div", { class: "role" }, blk.role.toUpperCase() === blk.slot ? blk.slot : `${blk.slot} · ${blk.role}`, blk.ctrl ? el("span", { class: "tag" }, "CTRL") : null,
         blk.confidence !== "confirmed" && blk.model ? el("span", { class: "tag", title: "How sure the model identification is" }, blk.confidence) : null),
      el("div", { class: "model" }, blk.model || `Unknown model #${blk.number}`),
      blk.based_on ? el("div", { class: "based" }, `Based on ${blk.based_on}`) : null),
    sw);

  const parts = [head, el("p", { class: "sentence" }, blk.sentence)];
  if (blk.fit_warning) parts.push(el("div", { class: "warnline" }, blk.fit_warning));

  if (blk.models.length > 1 && blk.type !== "user-ir") {
    const sel = el("select", { class: "model-pick", "aria-label": `${blk.slot} model`,
      onchange: (ev) => {
        if (!ev.target.value) return;
        const keep = blk.slot === "CAB" ? "" : " Its knobs will be reset to defaults.";
        if (confirm(`Change ${blk.slot} to ${ev.target.value}?${keep}`)) edit({ slots: { [blk.slot]: { model: ev.target.value } } });
        else ev.target.value = "";
      } });
    sel.append(el("option", { value: "" }, "Swap model…"));
    const groups = new Map();
    for (const m of blk.models) {
      const g = m.category || "Models";
      if (!groups.has(g)) groups.set(g, el("optgroup", { label: g }));
      groups.get(g).append(el("option", { value: m.name, disabled: m.name === blk.model }, m.name));
    }
    sel.append(...groups.values());
    parts.push(sel);
  }

  if (blk.knobs.length) parts.push(el("div", { class: "knobs" }, blk.knobs.map((k) => renderKnob(blk, k))));
  return el("section", { class: "block" + (blk.on ? "" : " off"), id: `blk-${blk.slot}` }, parts);
}

function renderKnob(blk, k) {
  const send = (v) => edit({ slots: { [blk.slot]: { knobs: { [k.index]: v } } } });
  const row = [el("span", { class: "kname", title: k.name }, k.name)];
  if (!k.editable) {
    row.push(el("span", { class: "ro" }, k.display));
  } else if (k.options) {
    const sel = el("select", { "aria-label": k.name, onchange: (ev) => send(Number(ev.target.value)) },
      k.options.map((o, i) => el("option", { value: i, selected: i === k.value }, o)));
    row.push(sel);
  } else {
    const step = 1;
    const range = el("input", { type: "range", min: k.min, max: k.max, step, value: k.value, "aria-label": k.name });
    const num = el("input", { type: "number", min: k.min, max: k.max, step, value: k.value, "aria-label": `${k.name} value` });
    range.addEventListener("input", () => (num.value = range.value));
    range.addEventListener("change", () => send(Number(range.value)));
    num.addEventListener("change", () => {
      const v = Number(num.value);
      if (!Number.isFinite(v)) return render();
      send(Math.min(k.max, Math.max(k.min, v)));
    });
    row.push(range, num);
  }
  if (k.note) row.push(el("span", { class: "knote" }, k.note));
  return el("div", { class: "knob", title: k.unit ? `${k.min}–${k.max} ${k.unit}` : "" }, row);
}

// --- actions --------------------------------------------------------------------
function safeName(name) {
  return (name || "patch").replace(/[^A-Za-z0-9 _.-]/g, "").trim() || "patch";
}

function saveBlob(blob, fileName) {
  const a = el("a", { href: URL.createObjectURL(blob), download: fileName });
  document.body.append(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
}

function savePatch(b64, name, ext = "prst") {
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  saveBlob(new Blob([bytes], { type: "application/octet-stream" }), `${safeName(name)}.${ext}`);
}

function download() {
  savePatch(state.current, state.breakdown.name);
}

// --- views ------------------------------------------------------------------------
function showView(view, hash = `#${view}`) {
  for (const v of ["make", "open", "translate", "irs", "library"]) {
    $(`view-${v}`).hidden = v !== view;
    $(`tab-${v}`).setAttribute("aria-selected", String(v === view));
  }
  if (location.hash !== hash) history.replaceState(null, "", hash);
  if (view === "library") loadLibrary();
  // One result panel serves Make and Translate: move it to the view on screen.
  const home = view === "translate" ? "tr-out" : "make-out";
  if (view === "translate" || view === "make") {
    $(home).append($("make-result"));
    const mine = make.result && Boolean(make.result.translated) === (view === "translate");
    $("make-result").hidden = !mine;
    $("make-empty").hidden = view === "make" && mine;
    $("tr-empty").hidden = view === "translate" && mine;
  }
}

function route() {
  const h = location.hash;
  const m = h.match(/^#p\/([A-Za-z0-9_-]{8,40})$/);
  if (m) { lib.current = m[1]; showView("library", h); }
  else if (["#open", "#library", "#translate", "#irs"].includes(h)) showView(h.slice(1));
  else showView("make");
}

// --- library (#16) ----------------------------------------------------------------
const lib = { list: [], current: null, detail: null };
const when = (s) => new Date(s * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const starText = (avg) => avg == null ? "not rated" : "★".repeat(Math.round(avg)) + "☆".repeat(5 - Math.round(avg)) + ` ${avg.toFixed(1)}`;
const guitarName = (id) => (make.guitars.find((g) => g.id === id) || {}).name || id || "";

async function loadLibrary() {
  try {
    lib.list = (await api("/api/library/mine?q=" + encodeURIComponent($("lib-filter").value.trim()))).patches;
  } catch (e) {
    return toast(e.message, true);
  }
  renderLibList();
  if (lib.current) openLibPatch(lib.current);
}

function renderLibList() {
  $("lib-list").replaceChildren(...(lib.list.length ? lib.list.map((p) => el("button", {
    type: "button", class: "lib-item", "aria-current": String(p.token === lib.current),
    onclick: () => { lib.current = p.token; showView("library", `#p/${p.token}`); },
  }, el("div", { class: "t" }, p.title, p.shared ? el("span", { class: "badge on" }, "shared") : null),
     el("div", { class: "m" }, [`v${p.versions}`, guitarName(p.guitar), starText(p.rating.average), `updated ${when(p.updated)}`]
       .filter(Boolean).join(" · "))))
    : [el("p", { class: "muted small" }, $("lib-filter").value ? "Nothing matches." : "No saved patches yet.")]));
}

async function openLibPatch(token) {
  try {
    lib.detail = await api(`/api/library/p/${token}`);
  } catch (e) {
    lib.detail = null;
    $("lib-detail").replaceChildren(el("article", { class: "card empty" }, el("h2", {}, "Patch not found"),
      el("p", { class: "muted" }, "The link may be wrong, or the owner stopped sharing it.")));
    return;
  }
  renderLibDetail();
  renderLibList();
}

function shareUrl(token) {
  return `${location.origin}${location.pathname}#p/${token}`;
}

async function libAction(path, body, okMsg) {
  try {
    const r = await api(`/api/library/p/${lib.detail.token}/${path}`, body);
    if (okMsg) toast(okMsg);
    return r;
  } catch (e) {
    toast(e.message, true);
    return null;
  }
}

async function openVersion(n, alsoDownload = false) {
  const p = lib.detail;
  try {
    const v = await api(`/api/library/p/${p.token}/v/${n}`);
    if (alsoDownload) return savePatch(v.file, v.name);
    const breakdown = await api("/api/describe", { file: v.file, firmware: v.firmware });
    openPatch(v.file, `${v.name}.prst`, breakdown, { token: p.token, mine: p.mine, version: n, title: p.title, owner: p.owner_name });
  } catch (e) {
    toast(e.message, true);
  }
}

async function versionRecipe(n) {
  const v = await api(`/api/library/p/${lib.detail.token}/v/${n}`);
  saveBlob(new Blob([JSON.stringify(v.recipe, null, 1)], { type: "application/json" }), `${safeName(v.name)}.json`);
}

function starPicker(current, onPick) {
  const wrap = el("span", { class: "stars", role: "radiogroup", "aria-label": "Your rating" });
  for (let i = 1; i <= 5; i++) {
    wrap.append(el("button", { type: "button", class: i <= current ? "lit" : "", role: "radio",
      "aria-checked": String(i === current), "aria-label": `${i} star${i > 1 ? "s" : ""}`, onclick: () => onPick(i) }, "★"));
  }
  return wrap;
}

function renderLibDetail() {
  const p = lib.detail;
  const mineRating = p.ratings.find((r) => r.mine);
  let stars = mineRating ? mineRating.stars : 0;
  const comment = el("input", { class: "filter", maxlength: 500, placeholder: "A note for the owner (optional)",
    value: mineRating ? mineRating.comment : "" });
  const picker = el("span");
  const drawPicker = () => picker.replaceChildren(starPicker(stars, (i) => { stars = i; drawPicker(); }));
  drawPicker();

  const head = el("article", { class: "card" },
    p.mine
      ? el("input", { class: "title-input", value: p.title, maxlength: 60, "aria-label": "Title",
          onchange: async (ev) => { if (await libAction("update", { title: ev.target.value }, "Renamed.")) loadLibrary(); } })
      : el("div", { class: "model big" }, p.title),
    el("div", { class: "based" }, [p.mine ? "Yours" : `Shared by ${p.owner_name}`, guitarName(p.guitar),
      `${p.versions} version${p.versions === 1 ? "" : "s"}`, p.copied_from ? "a copy of a friend's patch" : ""].filter(Boolean).join(" · "),
      el("span", { class: "badge" + (p.shared ? " on" : "") }, p.shared ? "shared" : "private")),
    el("p", {}, el("span", { class: "stars-static" }, starText(p.rating.average)),
      p.rating.count ? el("span", { class: "muted small" }, ` from ${p.rating.count} rating${p.rating.count > 1 ? "s" : ""}`) : null),
    p.latest ? el("p", { class: "small" }, p.latest.summary) : null,
    p.mine
      ? el("div", { class: "share-row" },
          el("label", { class: "small" }, el("input", { type: "checkbox", checked: p.shared,
            onchange: async (ev) => { if (await libAction("update", { shared: ev.target.checked },
              ev.target.checked ? "Shared: anyone with the link can open it." : "Private again: the link no longer works.")) openLibPatch(p.token); } }),
            " Share with a link"),
          p.shared ? el("input", { readonly: true, value: shareUrl(p.token), "aria-label": "Share link", onfocus: (ev) => ev.target.select() }) : null,
          p.shared ? el("button", { type: "button", onclick: () => navigator.clipboard.writeText(shareUrl(p.token)).then(() => toast("Link copied.")) }, "Copy link") : null,
          el("button", { type: "button", class: "danger", onclick: async () => {
            if (!confirm(`Delete '${p.title}' and all ${p.versions} versions? Friends' copies stay.`)) return;
            if (await libAction("delete", {}, "Deleted.")) { lib.current = null; showView("library"); resetLibDetail(); }
          } }, "Delete"))
      : el("div", { class: "share-row" }, el("button", { type: "button", class: "primary", onclick: async () => {
          const r = await libAction("copy", {}, "Saved a copy to your library.");
          if (r) { lib.current = r.token; showView("library", `#p/${r.token}`); }
        } }, "Save a copy to my library")));

  const versions = el("article", { class: "card" }, el("h2", {}, "Versions"),
    el("ol", { class: "versions" }, p.history.map((v) => el("li", {},
      el("div", { class: "vhead" },
        el("div", {}, el("span", { class: "vnum" }, `v${v.number}`), ` · ${v.name} · ${when(v.created)} · firmware ${v.firmware}`),
        el("div", { class: "vactions" },
          el("button", { type: "button", onclick: () => openVersion(v.number, true) }, "Download"),
          el("button", { type: "button", onclick: () => openVersion(v.number) }, "Open in editor"),
          v.has_recipe ? el("button", { type: "button", class: "ghost", onclick: () => versionRecipe(v.number) }, "Recipe") : null)),
      v.note ? el("p", { class: "vnote" }, v.note) : null))));

  const ratings = el("article", { class: "card" }, el("h2", {}, "Ratings"),
    el("div", { class: "share-row" }, picker, comment,
      el("button", { type: "button", onclick: async () => {
        if (!stars) return toast("Pick 1 to 5 stars first.", true);
        if (await libAction("rate", { stars, comment: comment.value }, "Rating saved.")) openLibPatch(p.token);
      } }, "Save rating"),
      mineRating ? el("button", { type: "button", class: "ghost", onclick: async () => {
        if (await libAction("rate", { stars: 0 }, "Rating removed.")) openLibPatch(p.token);
      } }, "Remove mine") : null),
    p.ratings.length
      ? el("ul", { class: "ratings" }, p.ratings.map((r) => el("li", {},
          el("span", { class: "stars-static" }, "★".repeat(r.stars) + "☆".repeat(5 - r.stars)),
          ` ${r.mine ? "You" : r.name}`, el("span", { class: "muted small" }, ` · ${when(r.created)}`),
          r.comment ? el("div", { class: "vnote" }, r.comment) : null)))
      : el("p", { class: "muted small" }, "No ratings yet."));

  $("lib-detail").replaceChildren(head, versions, ratings);
}

function resetLibDetail() {
  $("lib-detail").replaceChildren(el("article", { class: "card empty" }, el("h2", {}, "Your library"),
    el("p", { class: "muted" }, "Pick a patch on the left.")));
}

async function saveFromEditor() {
  const ref = state.libraryRef;
  const own = ref && ref.mine;
  const note = state.unsaved.length ? state.unsaved.join("\n")
    : own ? "Saved again without changes." : ref ? `Based on ${ref.owner}'s '${ref.title}' v${ref.version}.` : `Uploaded ${state.fileName}.`;
  try {
    const r = await api("/api/library/save", { file: state.current, firmware: state.firmware, note,
      token: own ? ref.token : null, title: own ? null : (ref ? ref.title : state.breakdown.name) });
    state.libraryRef = { token: r.token, mine: true, version: r.version, title: own ? ref.title : (ref ? ref.title : state.breakdown.name), owner: playerName() };
    state.unsaved = [];
    toast(own ? `Saved as version ${r.version}.` : "Saved to your library.");
    render();
  } catch (e) {
    toast(e.message, true);
  }
}

async function saveFromMake() {
  const r = make.result;
  if (r.saved) return toast("Already in your library.");
  try {
    const s = await api("/api/library/save", { file: r.file, firmware: r.breakdown.firmware, recipe: r.recipe,
      title: r.recipe.name || r.name, note: r.report.notes.join("\n") });
    r.saved = { token: s.token, mine: true, version: 1, title: r.recipe.name || r.name, owner: playerName() };
    $("r-save").textContent = "Saved ✓";
    toast("Saved to your library.");
  } catch (e) {
    toast(e.message, true);
  }
}

// --- make a patch (#14) -------------------------------------------------------------
const make = { tones: [], guitars: [], devices: [], claude: false, result: null };

// --- Zoom G1 On / G1X On: show the patch, send it over USB MIDI (#19) ----------------
function renderZoom(r) {
  $("z-effects").replaceChildren(...r.zoom.effects.map((e, i) => el("tr", {},
    el("td", { class: "slot" }, `FX${i + 1}`),
    el("td", { class: "what" }, el("b", {}, e.model), e.on ? "" : " (off)"),
    el("td", { class: "why" }, Object.entries(e.values).filter(([, v]) => v !== null).map(([k, v]) => `${k} ${v}`).join(" · ")))));
  $("z-status").textContent = window.ZoomMidi && ZoomMidi.connected() ? ZoomMidi.describe() : "";
  $("z-send").disabled = $("z-store").disabled = !(window.ZoomMidi && ZoomMidi.connected());
  $("z-warn").replaceChildren(...r.report.by_hand.filter((b) => /can't be sent|G1Xon,/.test(b)).map((b) => el("li", {}, b)));
}

async function zoomConnect() {
  try {
    $("z-status").textContent = "Looking for the pedal…";
    await ZoomMidi.connect();
    $("z-status").textContent = ZoomMidi.describe();
    $("z-send").disabled = $("z-store").disabled = false;
  } catch (e) {
    $("z-status").textContent = e.message;
    toast(e.message, true);
  }
}

async function zoomSend(store) {
  const r = make.result;
  const slot = store ? Number($("z-slot").value) : null;
  const label = store ? $("z-slot").selectedOptions[0].textContent : "";
  if (store && !confirm(`Load '${r.name}' into memory ${label}? It replaces what's there once you press the pedal's store button.`)) return;
  try {
    const plan = await api("/api/zoom/sysex", { patch: r.zoom, device: r.device, action: store ? "store" : "edit", slot,
                                                pedal: ZoomMidi.info() });
    await ZoomMidi.sendAll(plan.messages, (msg) => ($("z-status").textContent = msg));
    $("z-status").textContent = (store ? `Loaded into memory ${label}. ` : "Sent: the pedal is playing it now. ")
      + plan.notes.join(" ");
  } catch (e) {
    $("z-status").textContent = e.message;
    toast(e.message, true);
  }
}

function fillMemories() {
  // G1 On / G1X On memories: banks A-J, patches 0-9 (100 in all).
  $("z-slot").replaceChildren(...Array.from({ length: 100 }, (_, n) =>
    el("option", { value: String(n) }, `${"ABCDEFGHIJ"[Math.floor(n / 10)]}${n % 10}`)));
}

function fillPickups() {
  const g = make.guitars.find((x) => x.id === $("guitar").value);
  if (!g) return;
  $("pickup").replaceChildren(el("option", { value: "" }, "Whatever suits the tone"),
    ...g.positions.map((p) => el("option", { value: p }, p)));
  localStorage.setItem("guitar", g.id);
}

function renderTones() {
  const q = $("tone-filter").value.trim().toLowerCase();
  const chosen = document.querySelector('input[name="tone"]:checked')?.value;
  const shown = make.tones.filter((t) => !q ||
    [t.name, t.description, t.role, ...t.styles].join(" ").toLowerCase().includes(q));
  $("tones").replaceChildren(...(shown.length ? shown.map((t) => el("label", { class: "tone" },
    el("input", { type: "radio", name: "tone", value: t.id, checked: t.id === chosen }),
    el("div", { class: "tone-name" }, t.name),
    el("div", { class: "tone-meta" }, [t.role, t.styles.join(", "), t.pickup && `${t.pickup} pickup`].filter(Boolean).join(" · ")),
    el("div", { class: "tone-desc" }, t.description))) : [el("p", { class: "muted small" }, "No saved tone matches.")]));
}

function setSource() {
  const src = document.querySelector('input[name="src"]:checked').value;
  $("src-saved").hidden = src !== "saved";
  $("src-request").hidden = src !== "request";
  if (src === "request") $("request").focus();
}

async function makePatch(ev) {
  ev.preventDefault();
  const src = document.querySelector('input[name="src"]:checked').value;
  const spec = {
    device: $("device").value, firmware: state.firmware, guitar: $("guitar").value,
    pickup: $("pickup").value || null, name: $("make-name").value.trim() || null,
    bpm: $("make-bpm").value ? Number($("make-bpm").value) : null, fix: $("make-fix").value.trim() || null,
    zoom_out: isZoom() ? $("zoom-out").value : null,
  };
  if (src === "saved") {
    const t = document.querySelector('input[name="tone"]:checked');
    if (!t) return toast("Pick a saved tone first.", true);
    spec.tone = { saved: t.value };
  } else {
    const text = $("request").value.trim();
    if (!text) return toast("Describe the tone you want.", true);
    spec.tone = { request: text };
  }
  const go = $("make-go");
  go.disabled = true;
  $("make-wait").hidden = false;
  $("make-wait").replaceChildren(el("span", { class: "spinner" }),
    src === "request" ? "Asking Claude for the tone, then building the patch. This can take a minute or two." : "Building the patch…");
  try {
    make.result = await api("/api/make", spec);
    $("make-out").append($("make-result"));
    renderResult();
  } catch (e) {
    toast(e.message, true);
  } finally {
    go.disabled = false;
    $("make-wait").hidden = true;
  }
}

function list(id, items, empty) {
  $(id).replaceChildren(...(items.length ? items.map((x) => el("li", {}, x)) : [el("li", { class: "muted" }, empty)]));
}

function isZoom() {
  return $("device").value.startsWith("zoom");
}

function deviceChanged() {
  const zoom = isZoom();
  $("zoom-out-wrap").hidden = !zoom;
  $("make-name").maxLength = zoom ? 10 : 16;
  $("make-name").value = $("make-name").value.slice(0, $("make-name").maxLength);
  localStorage.setItem("device", $("device").value);
}

function renderResult() {
  const r = make.result, rep = r.report;
  const guitar = make.guitars.find((g) => g.id === (r.recipe.guitar || {}).profile);
  const zoom = Boolean(r.zoom), podgo = Boolean(r.pgp);
  $(r.translated ? "tr-empty" : "make-empty").hidden = true;
  $("r-save").textContent = "Save to library";
  $("make-result").hidden = false;
  $("r-name").textContent = r.name;
  const dev = (make.devices.find((d) => d.id === (r.device || "ampero")) || {}).name || "";
  const srcDev = r.source ? (make.devices.find((d) => d.id === r.source.device) || {}).name : "";
  const gpart = guitar ? `${guitar.name} · ${rep.pickup} pickup` : "";
  const who = r.translated ? [`translated from ${srcDev} '${r.source.name}'`, gpart].filter(Boolean).join(" · ") : gpart;
  $("r-sub").textContent = zoom ? `${dev} · ${who}`
    : podgo ? `${dev} · ${who} · firmware ${r.podgo.firmware} · ${r.podgo.tempo} BPM`
    : `${dev} · ${who} · firmware ${r.breakdown.firmware} · ${r.breakdown.tempo} BPM`;
  renderMissing(r.missing);
  renderToneIrs(r.irs);
  $("r-summary").textContent = zoom || podgo ? r.summary : r.breakdown.summary;
  $("r-ampero-actions").hidden = $("r-ampero-note").hidden = zoom || podgo;
  $("zoom-card").hidden = !zoom;
  $("podgo-card").hidden = !podgo;
  if (podgo) $("pg-dsp").textContent = `DSP: about ${Math.round(r.podgo.dsp)} on POD Go Edit's scale (the fullest stock presets reach ~79).`;
  if (zoom) renderZoom(r);
  $("r-blocks").replaceChildren(...rep.blocks.map((b) => el("tr", {},
    el("td", { class: "slot" }, b.slot),
    el("td", { class: "what" }, el("b", {}, b.model), b.on ? "" : " (off)", el("br"),
       el("span", { class: "muted small" }, b.type.replace(/-/g, " "))),
    el("td", { class: "why" }, b.why || "", b.notes.map((n) => el("span", { class: "cnote" }, n))))));
  $("r-guitar-card").hidden = !rep.guitar_changes.length;
  list("r-guitar", rep.guitar_changes, "");
  list("r-controls", rep.controls, "No footswitch or pedal assignments.");
  list("r-byhand", rep.by_hand, "Nothing.");
  $("r-dropped-wrap").hidden = !rep.dropped.length;
  list("r-dropped", rep.dropped, "");
  list("r-notes", rep.notes, "");
  $("make-result").scrollIntoView({ behavior: "smooth", block: "start" });
}

// --- IR suggestions (#18) -------------------------------------------------------------
function irPicks(res, emptyText) {
  const pick = (i) => el("div", { class: "ir-pick" },
    el("a", { href: i.url, target: "_blank", rel: "noopener noreferrer" }, el("b", {}, i.name)),
    ` by ${i.maker}`, el("span", { class: `lic ${i.license}` }, i.license === "paid" ? i.price : i.license_words),
    el("br"),
    el("span", { class: "small" }, i.cab),
    el("span", { class: "muted small" }, ` · ${i.why.join(", ")}`),
    i.note ? el("div", { class: "muted small" }, i.note) : "");
  const out = [];
  for (const [side, head] of [["free", "Free"], ["paid", "Paid"]]) {
    if (!res[side].length) continue;
    out.push(el("h3", { class: "ir-side" }, head), ...res[side].map(pick));
  }
  return out.length ? out : [el("p", { class: "muted small" }, emptyText)];
}

function renderToneIrs(res) {
  $("r-irs-card").hidden = !res || !res.words;
  if (!res || !res.words) return;
  $("r-irs-head").textContent = `The tone wants a ${res.words}.` + (res.want.chosen ? ` The recipe names the IR '${res.want.chosen}'.` : "");
  $("r-irs").replaceChildren(...irPicks(res, "No IR pack in the list captures this kind of cab yet; the device's own cab model is used."));
  $("r-irs-how").textContent = res.how || "";
}

async function irFindInit() {
  try {
    const { cabs } = await api("/api/ir/cabs");
    $("irf-cab").replaceChildren(...cabs.map((c) => el("option", { value: c.name }, c.based_on ? `${c.name} (${c.based_on})` : c.name)));
  } catch (e) {
    $("irf-head").textContent = e.message;
  }
}

async function irFind(ev) {
  ev.preventDefault();
  try {
    const res = await api("/api/ir/suggest", { cab: $("irf-cab").value });
    $("irf-head").textContent = `IR packs for a ${res.words}:`;
    $("irf-list").replaceChildren(...irPicks(res, "No IR pack in the list captures this kind of cab yet."));
  } catch (e) {
    toast(e.message, true);
  }
}

// --- translate (#20) ------------------------------------------------------------------
const trans = { source: null, label: "" };

function renderMissing(m) {
  $("r-missing-card").hidden = !m;
  if (!m) return;
  $("r-missing-head").textContent = m.headline;
  $("r-missing").replaceChildren(...m.rows.map((x) => el("tr", { class: `lvl-${x.level}` },
    el("td", { class: "what" }, el("b", {}, x.from || "?"), el("br"), el("span", { class: "muted small" },
      x.from_based_on || x.type.replace(/-/g, " "))),
    el("td", { class: "what" }, x.to ? el("b", {}, x.to) : el("i", {}, "left out"), el("br"),
      el("span", { class: "muted small" }, x.to_based_on || "")),
    el("td", { class: "why" }, el("span", { class: `badge lvl-${x.level}` }, x.level_words),
      x.importance === "core" ? " · core of the tone" : "",
      x.gap ? el("span", { class: "cnote" }, `To close the gap: ${x.gap}`) : ""))));
  $("r-gear-wrap").hidden = !m.gear.length;
  list("r-gear", m.gear, "");
  $("r-lostctl-wrap").hidden = !m.controls.length;
  list("r-lostctl", m.controls, "");
  $("r-missing-note").textContent = m.note;
  const g = m.guitar;
  $("r-gmove-wrap").hidden = !g;
  if (g) {
    const gname = (id, p) => (id === "reference" ? "a medium passive humbucker" : guitarName(id)) + (p ? `, ${p}` : "");
    $("r-gmove-head").textContent = `Guitar: from ${gname(g.from, g.from_pickup)} to ${gname(g.to, g.to_pickup)}`;
    list("r-gmove", g.notes, "Nothing the patch can't handle: the settings were adjusted (see \"Adjusted for your guitar\").");
  }
}

function setTransSource(source, label) {
  trans.source = source;
  trans.label = label;
  $("tr-source").textContent = `Patch: ${label}`;
  $("tr-source").classList.remove("muted");
  $("tr-go").disabled = false;
}

async function transFile(file) {
  if (!file) return;
  if (file.size > 256 * 1024) return toast("That file is too big to be a patch.", true);
  try {
    if (/\.prst$/i.test(file.name)) {
      setTransSource({ prst: toBase64(await file.arrayBuffer()) }, `${file.name} (Ampero, firmware ${state.firmware})`);
    } else if (/\.pgp$/i.test(file.name)) {
      setTransSource({ pgp: toBase64(await file.arrayBuffer()) }, `${file.name} (POD Go)`);
    } else {
      const doc = JSON.parse(await file.text());
      const patch = doc.patch || doc;
      if (!Array.isArray(patch.effects)) throw new Error("That JSON isn't a Zoom patch from this site.");
      setTransSource({ zoom: patch }, `${file.name} (Zoom '${patch.name || ""}')`);
      // Saved from this site: the file says which guitar it was made for.
      const g = doc.recipe && doc.recipe.guitar;
      if (g && make.guitars.some((x) => x.id === g.profile)) {
        $("tr-from-g").value = g.profile;
        $("tr-from-g").dispatchEvent(new Event("change"));
        $("tr-from-p").value = (doc.report && doc.report.pickup) || g.pickup || "";
      }
    }
  } catch (e) {
    toast(e.message, true);
  }
}

async function transRead() {
  try {
    if (!ZoomMidi.connected()) {
      $("tr-source").textContent = "Looking for the pedal…";
      await ZoomMidi.connect();
    }
    const id = ZoomMidi.info().model.toString(16).padStart(2, "0");
    $("tr-source").textContent = "Reading the patch on the pedal…";
    await ZoomMidi.sendAll([{ hex: `f0 52 00 ${id} 50 f7`, wait_ms: 250, label: "Editor mode on" }]);
    const hex = await ZoomMidi.request({ hex: `f0 52 00 ${id} 29 f7`, expect: `f0 52 00 ${id} 28`, timeout_ms: 3000 });
    const { patch, unknown } = await api("/api/zoom/decode", { hex });
    setTransSource({ zoom: patch }, `'${patch.name}' read from the ${ZoomMidi.info().model === 0x63 ? "G1 On" : "G1X On"}`
      + (unknown.length ? ` (${unknown.length} effect${unknown.length > 1 ? "s" : ""} not recognised)` : ""));
  } catch (e) {
    $("tr-source").textContent = e.message;
    toast(e.message, true);
  }
}

function guitarPickups(gid, sel, first) {
  const g = make.guitars.find((x) => x.id === gid);
  sel.replaceChildren(el("option", { value: "" }, first), ...(g ? g.positions.map((p) => el("option", { value: p }, p)) : []));
  sel.disabled = !g;
}

function fillTransGuitars() {
  const opts = (first) => [el("option", { value: "" }, first), ...make.guitars.map((g) => el("option", { value: g.id }, g.name))];
  $("tr-from-g").replaceChildren(...opts("Don't know (medium humbucker)"));
  $("tr-to-g").replaceChildren(...opts("Same guitar: no change"));
  const updFrom = () => guitarPickups($("tr-from-g").value, $("tr-from-p"), "Default position");
  const updTo = () => guitarPickups($("tr-to-g").value, $("tr-to-p"), "Same position");
  $("tr-from-g").addEventListener("change", updFrom);
  $("tr-to-g").addEventListener("change", updTo);
  updFrom();
  updTo();
}

function transDeviceChanged() {
  const zoom = $("tr-device").value.startsWith("zoom");
  $("tr-out-wrap").hidden = !zoom;
  $("tr-name").maxLength = zoom ? 10 : 16;
  $("tr-name").value = $("tr-name").value.slice(0, $("tr-name").maxLength);
}

async function translatePatch(ev) {
  ev.preventDefault();
  if (!trans.source) return toast("Choose a patch first.", true);
  const go = $("tr-go");
  go.disabled = true;
  try {
    const r = await api("/api/translate", { source: trans.source, device: $("tr-device").value, firmware: state.firmware,
      zoom_out: $("tr-device").value.startsWith("zoom") ? $("tr-zoom-out").value : null,
      name: $("tr-name").value.trim() || null,
      from_guitar: $("tr-from-g").value ? { profile: $("tr-from-g").value, pickup: $("tr-from-p").value || null } : null,
      to_guitar: $("tr-to-g").value ? { profile: $("tr-to-g").value, pickup: $("tr-to-p").value || null } : null });
    make.result = r;
    $("tr-out").append($("make-result"));
    renderResult();
  } catch (e) {
    toast(e.message, true);
  } finally {
    go.disabled = false;
  }
}

// --- IR conversion (#17) --------------------------------------------------------------
const irs = { files: [], result: null };
const IR_MAX = 24 * 1024 * 1024;

function irChoose(list) {
  const picked = [...list].filter((f) => /\.(wav|zip)$/i.test(f.name));
  if (!picked.length) return toast("Pick .wav files or a .zip of them.", true);
  const total = picked.reduce((n, f) => n + f.size, 0);
  if (total > IR_MAX) return toast("That's more than 24 MB at once: convert it in smaller batches.", true);
  irs.files = picked;
  $("ir-chosen").replaceChildren(...picked.map((f) => el("li", {}, `${f.name} (${(f.size / 1024).toFixed(0)} KB)`)));
  $("ir-go").disabled = false;
}

async function irConvert(ev) {
  ev.preventDefault();
  if (!irs.files.length) return toast("Choose IR files first.", true);
  const go = $("ir-go");
  go.disabled = true;
  try {
    const files = await Promise.all(irs.files.map(async (f) => ({ name: f.name, data: toBase64(await f.arrayBuffer()) })));
    const r = await api("/api/ir/convert", { files, channel: $("ir-channel").value,
      normalize: $("ir-normalize").checked ? "peak" : "none", keep_delay: $("ir-keep-delay").checked });
    irs.result = r;
    renderIrs();
  } catch (e) {
    toast(e.message, true);
  } finally {
    go.disabled = false;
  }
}

function fromBase64(b64) {
  const s = atob(b64), out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}

function renderIrs() {
  const r = irs.result;
  $("ir-empty").hidden = true;
  $("ir-result").hidden = false;
  $("ir-head").textContent = r.results.length
    ? `${r.results.length} IR${r.results.length > 1 ? "s" : ""} ready for the Ampero`
    : "Nothing could be converted";
  $("ir-zip").hidden = !r.zip;
  $("ir-list").replaceChildren(...r.results.map((x) => el("tr", {},
    el("td", { class: "what" }, el("b", {}, x.name), el("br"), el("span", { class: "muted small" }, `was ${x.source}`), el("br"),
      el("button", { type: "button", class: "link", onclick: () => saveBlob(new Blob([fromBase64(x.data)], { type: "audio/wav" }), x.name) }, "Download")),
    el("td", { class: "why" }, x.changes.join("; ") || "already in the right format",
      x.warnings.map((w) => el("span", { class: "cnote" }, w))))));
  $("ir-errors-wrap").hidden = !r.errors.length;
  list("ir-errors", r.errors, "");
  $("ir-result").scrollIntoView({ behavior: "smooth", block: "start" });
}

async function changeFirmware() {
  state.firmware = $("firmware").value;
  if (!state.current) return;
  try {
    state.breakdown = await api("/api/describe", { file: state.current, firmware: state.firmware });
    render();
  } catch (e) {
    toast(e.message, true);
  }
}

async function init() {
  try {
    const meta = await api("/api/meta");
    $("firmware").replaceChildren(...meta.firmwares.map((f) => el("option", { value: f, selected: f === "4.0" }, f)));
    $("device").replaceChildren(...meta.devices.map((d) =>
      el("option", { value: d.id, disabled: !d.ready }, d.ready ? d.name : `${d.name} (${d.note})`)));
    make.guitars = meta.guitars;
    make.devices = meta.devices;
    const dsaved = localStorage.getItem("device");
    if (dsaved && meta.devices.some((d) => d.id === dsaved && d.ready)) $("device").value = dsaved;
    deviceChanged();
    make.claude = meta.claude;
    const saved = localStorage.getItem("guitar");
    $("guitar").replaceChildren(...meta.guitars.map((g) => el("option", { value: g.id, selected: g.id === saved }, g.name)));
    fillPickups();
    $("claude-status").textContent = meta.claude
      ? "Claude designs the tone from your words, then it's built for your guitar. Name songs, artists or how it should feel."
      : "Needs a Claude API key (not set up on this server). Saved tones work without it.";
    $("claude-status").classList.toggle("status-warn", !meta.claude);
    make.tones = (await api("/api/tones")).tones;
    renderTones();
    $("chips").replaceChildren(...meta.fixes.map((f) =>
      el("button", { type: "button", class: "chip", title: f.what,
                     onclick: () => { $("fix").value = f.example; $("fix").focus(); } }, f.example)));
  } catch (e) {
    toast("Can't reach the server: " + e.message, true);
  }

  const drop = $("drop");
  $("pick").addEventListener("click", (ev) => { ev.stopPropagation(); $("file").click(); });
  drop.addEventListener("click", () => $("file").click());
  drop.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); $("file").click(); } });
  $("file").addEventListener("change", (ev) => { loadFile(ev.target.files[0]); ev.target.value = ""; });
  for (const t of ["dragenter", "dragover"]) drop.addEventListener(t, (ev) => { ev.preventDefault(); drop.classList.add("over"); });
  for (const t of ["dragleave", "drop"]) drop.addEventListener(t, (ev) => { ev.preventDefault(); drop.classList.remove("over"); });
  drop.addEventListener("drop", (ev) => loadFile(ev.dataTransfer.files[0]));
  // Dropping anywhere on the page shouldn't open the file in the browser.
  window.addEventListener("dragover", (ev) => ev.preventDefault());
  window.addEventListener("drop", (ev) => {
    ev.preventDefault();
    if (drop.contains(ev.target)) return;
    const files = [...ev.dataTransfer.files];
    if (files.length && files.every((f) => /\.(wav|zip)$/i.test(f.name))) {  // IRs: off to the IRs tab
      location.hash = "#irs";
      irChoose(files);
    } else if (files[0]) {
      loadFile(files[0]);
    }
  });

  $("firmware").addEventListener("change", changeFirmware);
  $("name").addEventListener("change", () => edit({ name: $("name").value }));
  $("tempo").addEventListener("change", () => {
    const v = Number($("tempo").value);
    if (!Number.isFinite(v) || v < 40 || v > 250) { toast("Tempo must be 40–250 BPM.", true); return render(); }
    edit({ bpm: v });
  });
  $("fix-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const text = $("fix").value.trim();
    if (text) edit({ fix: text }, `fix: ${text}`).then((ok) => { if (ok) $("fix").value = ""; });
  });
  $("undo").addEventListener("click", () => {
    const prev = state.history.pop();
    if (!prev) return;
    state.current = prev.file;
    state.breakdown = prev.breakdown;
    $("log").append(el("li", { class: "muted" }, "Undid the last change."));
    state.unsaved.push("Undid a change.");
    render();
  });
  $("reset").addEventListener("click", async () => {
    if (!confirm("Throw away all changes and go back to the uploaded file?")) return;
    state.history.push({ file: state.current, breakdown: state.breakdown });
    state.current = state.original;
    state.breakdown = await api("/api/describe", { file: state.original, firmware: state.firmware });
    $("log").append(el("li", { class: "muted" }, "Back to the original file."));
    state.unsaved.push("Went back to the original file.");
    render();
  });
  $("download").addEventListener("click", download);

  $("guitar").addEventListener("change", fillPickups);
  $("device").addEventListener("change", deviceChanged);
  $("tr-device").replaceChildren(...[...$("device").options].map((o) => o.cloneNode(true)));
  $("tr-zoom-out").replaceChildren(...[...$("zoom-out").options].map((o) => o.cloneNode(true)));
  $("tr-device").value = $("device").value.startsWith("zoom") ? "ampero" : "zoom-g1x-on";
  transDeviceChanged();
  fillTransGuitars();
  $("ir-pick").addEventListener("click", (ev) => { ev.stopPropagation(); $("ir-file").click(); });
  $("ir-drop").addEventListener("click", () => $("ir-file").click());
  $("ir-drop").addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); $("ir-file").click(); } });
  $("ir-file").addEventListener("change", (ev) => { irChoose(ev.target.files); ev.target.value = ""; });
  for (const t of ["dragenter", "dragover"]) $("ir-drop").addEventListener(t, (ev) => { ev.preventDefault(); $("ir-drop").classList.add("over"); });
  for (const t of ["dragleave", "drop"]) $("ir-drop").addEventListener(t, (ev) => { ev.preventDefault(); $("ir-drop").classList.remove("over"); });
  $("ir-drop").addEventListener("drop", (ev) => { ev.stopPropagation(); irChoose(ev.dataTransfer.files); });
  $("ir-form").addEventListener("submit", irConvert);
  $("irf-form").addEventListener("submit", irFind);
  irFindInit();
  $("ir-zip").addEventListener("click", () => saveBlob(new Blob([fromBase64(irs.result.zip)], { type: "application/zip" }), "ampero-irs.zip"));
  $("tr-device").addEventListener("change", transDeviceChanged);
  $("tr-pick").addEventListener("click", () => $("tr-file").click());
  $("tr-file").addEventListener("change", (ev) => { transFile(ev.target.files[0]); ev.target.value = ""; });
  $("tr-read").addEventListener("click", transRead);
  $("tr-form").addEventListener("submit", translatePatch);
  $("to-translate").addEventListener("click", () => {
    setTransSource({ prst: state.current }, `${$("name").value || state.fileName} (Ampero, from the editor)`);
    location.hash = "#translate";
  });
  fillMemories();
  $("z-connect").addEventListener("click", zoomConnect);
  $("z-send").addEventListener("click", () => zoomSend(false));
  $("z-store").addEventListener("click", () => zoomSend(true));
  $("z-json").addEventListener("click", () => saveBlob(new Blob([JSON.stringify({ patch: make.result.zoom, report: make.result.report,
    recipe: make.result.recipe }, null, 1)], { type: "application/json" }), `${safeName(make.result.name)}.zoom.json`));
  $("tone-filter").addEventListener("input", renderTones);
  for (const r of document.querySelectorAll('input[name="src"]')) r.addEventListener("change", setSource);
  $("make-form").addEventListener("submit", makePatch);
  $("r-download").addEventListener("click", () => savePatch(make.result.file, make.result.name));
  $("r-recipe").addEventListener("click", () => saveBlob(
    new Blob([JSON.stringify(make.result.recipe, null, 1)], { type: "application/json" }), `${safeName(make.result.name)}.json`));
  $("pg-download").addEventListener("click", () => savePatch(make.result.pgp, make.result.name, "pgp"));
  $("pg-recipe").addEventListener("click", () => $("r-recipe").click());
  $("r-edit").addEventListener("click", () => openPatch(make.result.file, `${make.result.name}.prst`, make.result.breakdown, make.result.saved || null));
  $("r-save").addEventListener("click", saveFromMake);
  $("save-lib").addEventListener("click", saveFromEditor);
  $("player-name").value = playerName();
  $("player-name").addEventListener("change", (ev) => { localStorage.setItem("playerName", ev.target.value.trim()); toast("Name saved."); });
  $("player-key").value = playerKey();
  $("key-copy").addEventListener("click", () => navigator.clipboard.writeText(playerKey()).then(() => toast("Key copied. Keep it private.")));
  $("key-use").addEventListener("click", () => {
    const k = $("key-import").value.trim();
    if (!/^[A-Za-z0-9_-]{32,128}$/.test(k)) return toast("That doesn't look like a player key.", true);
    if (!confirm("Switch this browser to that library? This browser's current key is replaced, so copy it first if you need it.")) return;
    localStorage.setItem("playerKey", k);
    $("player-key").value = k;
    $("key-import").value = "";
    lib.current = null;
    resetLibDetail();
    loadLibrary();
  });
  let filterTimer;
  $("lib-filter").addEventListener("input", () => { clearTimeout(filterTimer); filterTimer = setTimeout(loadLibrary, 250); });
  window.addEventListener("hashchange", route);
  route();
}

init();
