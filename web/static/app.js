"use strict";
// Patch Lab front end: upload -> breakdown -> tweak -> download. The server is stateless:
// the current patch lives here as base64 and every tweak sends it back with the edit.

const $ = (id) => document.getElementById(id);
const state = { firmware: "4.0", original: null, current: null, history: [], breakdown: null, fileName: "",
                libraryRef: null, unsaved: [], flags: {} };
// The biggest patch file the server takes (its 256 KB request limit, less base64's third).
const PATCH_MAX = 150 * 1024;
// What each device's file is called, for messages.
const DEVICE_FILES = { ampero: "Ampero .prst", podgo: "POD Go .pgp", zoom: "Zoom .zoom.json" };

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
// action: {label, run} adds a button (e.g. Undo) and keeps the message up longer.
function toast(msg, isError = false, action = null) {
  const t = $("toast");
  t.replaceChildren(msg);
  if (action) {
    t.append(" ", el("button", { type: "button", class: "toast-action", onclick: () => { t.hidden = true; action.run(); } }, action.label));
  }
  t.className = "toast" + (isError ? " error" : "");
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), isError || action ? 6500 : 2500);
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
// True when the editor holds changes that were neither downloaded nor saved to the library.
function editsAtRisk() {
  return Boolean(state.current && state.current !== state.original && state.current !== state.kept)
    || (typeof ctlDraft !== "undefined" && ctlDraft.dirty && ctlDraft.origin === state.original);
}

async function loadFile(file) {
  if (!file) return;
  if (editsAtRisk() && !confirm(`Open ${file.name}? Your changes to '${state.breakdown.name}' haven't been downloaded or saved, and will be lost.`)) return;
  if (file.size > PATCH_MAX) return toast("That file is too big to be a patch (.prst, .pgp or .zoom.json).", true);
  try {
    const b64 = toBase64(await file.arrayBuffer());
    const breakdown = await api("/api/describe", { file: b64, firmware: state.firmware });
    openPatch(b64, file.name, breakdown, null, {});
  } catch (e) {
    toast(e.message, true);
  }
}

// flags: slot -> {level, words} for blocks that stand in for something the device doesn't have.
// origin: one line saying where the patch came from (a made tone, a translation...); files and
// library versions describe themselves.
function openPatch(b64, fileName, breakdown, libraryRef = null, flags = {}, origin = "", guitar = null) {
  const mf = breakdown.made_for;
  guitar = guitar || (mf && mf.profile ? { id: mf.profile, pickup: mf.pickup || "" } : null);
  Object.assign(state, { guitar, original: b64, current: b64, kept: b64, history: [], breakdown, fileName, libraryRef, unsaved: [], flags,
    origin: origin || (libraryRef ? `From ${libraryRef.mine ? "your" : `${libraryRef.owner}'s`} library: '${libraryRef.title}', version ${libraryRef.version}`
      : `Opened from the file ${fileName}`) });
  $("log").replaceChildren(el("li", { class: "muted" }, "Nothing changed yet."));
  $("byhand").replaceChildren();
  $("byhand-wrap").hidden = true;
  $("work").hidden = false;
  $("drop").classList.add("compact");
  $("drop").querySelector(".drop-title").textContent = `${fileName}: drop another patch to replace it`;
  render();
  showView("open");
}

async function edit(edits, label, banner = null) {
  try {
    const r = await api("/api/apply", { file: state.current, firmware: state.firmware, edits });
    if (!r.changes.length && !r.by_hand.length) {
      toast("No change: the patch already has that.");
      render();
      return true;
    }
    state.history.push({ file: state.current, breakdown: state.breakdown, flags: { ...state.flags } });
    state.current = r.file;
    state.breakdown = r.breakdown;
    state.unsaved.push(...(r.changes.length ? r.changes : [label]).filter(Boolean));
    addLog(label, r.changes, r.by_hand);
    render();
    if (banner) changesBanner(banner, r.changes, r.by_hand, true);
    return true;
  } catch (e) {
    toast(e.message, true);
    render(); // put controls back to the patch's real values
    return false;
  }
}

// A banner at the side listing what a quick fix changed, knob by knob (old -> new), so every move
// can be traced. In the editor a click on a line shows the block it changed. Stays until closed
// while the pointer is on it; otherwise fades after 20 s. The newest is on top, at most three.
function changesBanner(title, changes, byHand = [], inEditor = false, opts = {}) {
  const box = $("changes");
  const slots = inEditor ? (state.breakdown.blocks || []).map((b) => b.slot).sort((a, b) => b.length - a.length) : [];
  const row = (text) => {
    const t = text.replace(/^fix:\s*/i, "");
    const [left, rest] = t.split(/\s+->\s+/);
    // "amp gain 43 -> 63: the pickup is weaker" : the value, then the reason in small print
    const [to, reason] = rest === undefined ? [undefined, ""] : (([a, ...b]) => [a, b.join(": ")])(rest.split(/:\s+/));
    const m = to !== undefined && /^(.*?)\s+([-+]?\d[\d.]*\s*(?:%|s|ms|Hz|kHz|dB)?)$/.exec(left);
    const slot = slots.find((s) => t.startsWith(`${s} `));
    const what = m ? m[1] : t;
    const li = el("li", { class: "chg" },
      el("span", { class: "chg-what" }, slot ? el("span", { class: "chg-slot" }, slot) : "", slot ? what.slice(slot.length + 1) : what),
      m ? el("span", { class: "chg-val" }, el("s", {}, m[2]), " → ",
        el("b", { class: parseFloat(to) > parseFloat(m[2]) ? "up" : parseFloat(to) < parseFloat(m[2]) ? "down" : "" }, to)) : "",
      reason ? el("span", { class: "chg-reason" }, reason) : "");
    if (slot) {
      li.classList.add("go");
      li.tabIndex = 0;
      li.title = "Show this block";
      const show = () => flashBlock(slot);
      li.addEventListener("click", show);
      li.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); show(); } });
    }
    return li;
  };
  const card = el("section", { class: "chg-card", role: "status" },
    el("header", {}, el("span", { class: "chg-icon", "aria-hidden": "true" }, opts.icon || "✦"), el("b", {}, title),
      el("button", { type: "button", class: "chg-x", "aria-label": "Close", onclick: () => card.remove() }, "×")),
    opts.sub ? el("p", { class: "chg-sub" }, opts.sub) : "",
    changes.length ? el("ol", { class: "chg-list" }, ...changes.map(row))
      : el("p", { class: "muted small" }, "Nothing needed changing: the patch already fits."),
    byHand.length ? el("p", { class: "chg-hand" }, `Set by hand: ${byHand.join("; ")}`) : "",
    opts.why && opts.why.length ? el("details", { class: "chg-whys", open: true }, el("summary", {}, "Why"),
      el("ul", {}, ...opts.why.map((w) => el("li", {}, w)))) : "",
    el("div", { class: "chg-foot muted small" }, `${changes.length} change${changes.length === 1 ? "" : "s"}${inEditor ? " · also in Changes below · Undo takes them back" : ""}`));
  box.prepend(card);
  while (box.children.length > 3) box.lastElementChild.remove();
  let timer;
  const later = () => { clearTimeout(timer); timer = setTimeout(() => { card.classList.add("gone"); setTimeout(() => card.remove(), 400); }, opts.ms || 20000); };
  card.addEventListener("mouseenter", () => clearTimeout(timer));
  card.addEventListener("focusin", () => clearTimeout(timer));
  card.addEventListener("mouseleave", later);
  later();
  if (inEditor) for (const s of new Set(changes.map((c) => slots.find((x) => c.replace(/^fix:\s*/i, "").startsWith(`${x} `))).filter(Boolean))) flashBlock(s, false);
}

// The same tone on another guitar: what moved and why, so players learn how pickups change a patch.
function guitarBanner(gc) {
  if (!gc) return;
  const side = (s) => `${s.name}${s.pickup ? ` (${s.pickup})` : ""}`;
  changesBanner("Changed for your guitar", gc.changes || [], [], false, {
    icon: "⇄", sub: `${side(gc.from)} → ${side(gc.to)}`, why: gc.why || [], ms: 45000 });
}

// Light up a block on the editor's board (and bring it into view when asked).
function flashBlock(slot, scroll = true) {
  const card = document.querySelector(`#work [data-slot="${CSS.escape(slot)}"]`);
  if (!card) return;
  card.classList.remove("just-changed");
  void card.offsetWidth;            // restart the animation
  card.classList.add("just-changed");
  if (scroll) card.scrollIntoView({ behavior: "smooth", block: "center" });
  setTimeout(() => card.classList.remove("just-changed"), 2600);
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

// The patch in the editor becomes Translate's source; with a device, it's translated at once.
function editorToTranslate(device = null) {
  const b = state.breakdown, label = `${$("name").value || state.fileName} (${b.device_name}, from the editor)`;
  if (b.device === "podgo") setTransSource({ pgp: state.current }, label);
  else if (b.device === "zoom") setTransSource({ zoom: editorZoom() }, label);
  else setTransSource({ prst: state.current }, label);
  $("tr-src-dev").value = b.device_id;
  $("tr-src-dev").dispatchEvent(new Event("change"));
  // The patch is already set up for its guitar: say so, or Translate would undo that as if it were a humbucker.
  const g = state.guitar;
  $("tr-from-g").value = g ? g.id : "";
  $("tr-from-g").dispatchEvent(new Event("change"));
  if (g && [...$("tr-from-p").options].some((o) => o.value === g.pickup)) {
    $("tr-from-p").value = g.pickup;
    $("tr-from-p").dispatchEvent(new Event("change"));
  }
  if (device) {
    $("tr-device").value = device;
    $("tr-device").dispatchEvent(new Event("change"));
  }
  location.hash = "#translate";
  if (device) {
    $("tr-form").requestSubmit();
    toast("Translating… To fit it to your friend's guitar too, pick it under 'Play it on' and press Translate again.");
  }
}

function renderConvertCards() {
  const b = state.breakdown;
  $("convert-cards").replaceChildren(...make.devices.filter((d) => d.ready && d.id !== b.device_id).map((d) => {
    const c = el("button", { type: "button", class: "convert-card", title: `Translate this patch for the ${d.name}`, onclick: () => editorToTranslate(d.id) },
      deco(Art.device(d.id, { title: d.name })), el("span", {}, d.name.replace(/^(Hotone|Line 6) /, "")));
    return c;
  }));
}

// --- rendering ----------------------------------------------------------------
function render() {
  const b = state.breakdown;
  const ampero = b.device === "ampero";
  $("name").value = b.name;
  $("name").maxLength = b.name_max || 16;
  // The Zoom stores no tempo: the site's file remembers it; without it, delays are read as if set at 120.
  $("tempo").value = b.tempo ?? "";
  $("tempo").disabled = b.tempo == null && b.device !== "zoom";
  $("tempo").placeholder = b.tempo == null && b.device === "zoom" ? "not known" : "";
  $("tempo-hint").hidden = $("tempo").disabled;
  $("tempo").title = b.device === "zoom" ? "The pedal stores no tempo: type the song's BPM and the delays move to stay in time" : "";
  $("ed-dev-name").textContent = b.device_name;
  $("ed-dev-origin").textContent = state.origin;
  $("device-line").textContent = `Only the ${b.device_name}'s own models are offered below. Downloads as ${DEVICE_FILES[b.device]}.`;
  if ($("ed-dev-art").dataset.dev !== b.device_id) {
    $("ed-dev-art").dataset.dev = b.device_id;
    $("ed-dev-art").replaceChildren(Art.el(Art.device(b.device_id, { title: b.device_name })));
    renderConvertCards();
  }
  document.title = `${b.name} · ${b.device_name} · Patch Lab`;
  $("save-lib").hidden = !ampero;
  $("ed-send").hidden = b.device !== "zoom";
  $("download").textContent = `Download .${b.ext}`;
  showFirmware();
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
    : [el("li", { class: "ok" }, "Checker: no problems found" + (b.firmware ? (ampero ? " for firmware " : " (firmware ") + b.firmware + (ampero ? "." : ").") : "."))]));

  $("chain").replaceChildren(...b.blocks.map((blk) => el("li", {},
    el("a", { href: `#blk-${blk.slot}`, class: [blk.on ? "" : "off", state.flags[blk.slot] ? `flag-${state.flags[blk.slot].level}` : ""].join(" ").trim(),
              title: blk.empty ? "empty" : blk.on ? "on" : "off at load",
              onclick: (ev) => { ev.preventDefault(); focusBlock(blk.slot); } },
      el("b", {}, blk.slot), blk.model || (blk.empty ? "empty" : `#${blk.number}`)))));

  renderBoard();
  $("blocks").replaceChildren(...b.blocks.map(renderBlock));
  $("controls").replaceChildren(...b.controls.lines.map((l) => el("li", {}, l)));
  $("controls-note").textContent = b.controls.note;
  renderControlsEditor(b);
}

function focusBlock(slot) {
  const n = $(`blk-${slot}`);
  n.scrollIntoView({ behavior: "smooth", block: "center" });
  n.classList.add("flash");
  setTimeout(() => n.classList.remove("flash"), 900);
}

function renderBlock(blk) {
  const flag = blk.empty ? null : state.flags[blk.slot];
  const sw = blk.empty ? el("span") : el("button", {
    class: "switch", role: "switch", "aria-checked": String(blk.on),
    "aria-label": `${blk.slot} on/off`, title: blk.on ? "Switch off" : "Switch on",
    onclick: () => edit({ slots: { [blk.slot]: { on: !blk.on } } }),
  });
  const head = el("div", { class: "block-head" },
    el("div", {},
      el("div", { class: "role" }, blk.role.toUpperCase() === blk.slot ? blk.slot : `${blk.slot} · ${blk.role}`, blk.ctrl ? el("span", { class: "tag" }, blk.switch || "CTRL") : null,
         flag ? el("span", { class: `badge lvl-${flag.level}` }, flag.level === "other" ? "stand-in" : "same kind") : null,
         blk.confidence !== "confirmed" && blk.model ? el("span", { class: "tag", title: "How sure the model identification is" }, blk.confidence) : null),
      el("div", { class: "model" }, blk.model || (blk.empty ? "Empty slot" : `Unknown model #${blk.number}`)),
      blk.based_on ? el("div", { class: "based" }, `Based on ${blk.based_on}`) : null),
    sw);

  const parts = [head, el("p", { class: "sentence" }, blk.sentence)];
  if (flag) parts.push(el("div", { class: `flagline lvl-${flag.level}` }, `Not on ${state.breakdown.device_name}: ${flag.words}.`));
  if (blk.fit_warning) parts.push(el("div", { class: "warnline" }, blk.fit_warning));

  if ((blk.models.length > 1 || blk.empty) && blk.type !== "user-ir") {
    const sel = el("select", { class: "model-pick", "aria-label": `${blk.slot} model`,
      onchange: (ev) => {
        if (!ev.target.value) return;
        const v = ev.target.value;
        const keep = (blk.slot === "CAB" || blk.empty ? "" : " Its knobs will be reset to defaults.") +
          (state.breakdown.controls.exp.some((e) => e.slot === blk.slot) ? " The expression pedal will stop moving it (set it again under Footswitch and pedal)." : "");
        const ask = v === "(none)" ? `Remove ${blk.model} from ${blk.slot}?` : blk.empty ? `Add ${v} in ${blk.slot}?` : `Change ${blk.slot} to ${v}?${keep}`;
        if (confirm(ask)) {
          if (v !== "(none)") delete state.flags[blk.slot];   // a model picked by hand isn't a stand-in
          edit({ slots: { [blk.slot]: { model: v } } });
        }
        else ev.target.value = "";
      } });
    sel.append(el("option", { value: "" }, blk.empty ? "Add an effect…" : "Swap model…"));
    const groups = new Map();
    for (const m of blk.models) {
      const g = m.category || "Models";
      if (!groups.has(g)) groups.set(g, el("optgroup", { label: g }));
      groups.get(g).append(el("option", { value: m.name, disabled: m.name === blk.model }, m.name));
    }
    sel.append(...groups.values());
    parts.push(sel);
  }

  const face = blk.empty ? null : blockFace(blk);
  if (face) parts.push(face.node);
  if (blk.knobs.length) parts.push(el("div", { class: "knobs" }, blk.knobs.map((k) => renderKnob(blk, k, face))));
  return el("section", { class: "block" + (blk.on || blk.empty ? "" : " off") + (blk.empty ? " empty" : "") + (flag ? ` flag-${flag.level}` : ""),
                         id: `blk-${blk.slot}` }, parts);
}

// The block's panel drawn big: its knobs turn and its faders slide as the settings change, and
// dragging one up or down (Shift for fine) changes the setting like the slider below it.
function blockFace(blk) {
  const ctrls = blk.knobs.filter((k) => k.editable)
    .map((k) => ({ i: k.index, name: k.name, k, f: Art.frac(k),
                   kind: k.options ? "sel" : blk.type === "graphic-eq" || /\d\s*k?hz$/i.test(k.name) ? "fader" : "rot" }))
    .filter((c) => c.f !== null);
  if (!ctrls.length) return null;
  const svgNode = Art.el(Art.face(blk, ctrls));
  // Drawn at about its natural size: a two-knob pedal shouldn't fill the card.
  const vbW = Number((svgNode.getAttribute("viewBox") || "").split(" ")[2]) || 300;
  svgNode.style.maxWidth = `${Math.round(Math.min(380, vbW * 1.25))}px`;
  const node = el("div", { class: "face" }, svgNode);
  const binds = new Map();
  const part = (i) => svgNode.querySelector(`.fk[data-i="${i}"]`);
  const show = (i, f) => {
    const g = part(i);
    if (!g) return;
    const turn = g.querySelector(".fk-turn"), slide = g.querySelector(".fk-slide");
    if (turn) turn.style.transform = `rotate(${Art.angle(f)}deg)`;
    if (slide) slide.style.transform = `translateY(${((1 - f) * 70).toFixed(1)}px)`;
  };
  for (const c of ctrls) show(c.i, c.f);
  // value <-> 0..1, rounded the way the device steps
  const toValue = (k, f) => {
    if (k.options) return Math.round(f * (k.options.length - 1));
    const step = k.step || 1, v = k.min + f * (k.max - k.min);
    return Number((Math.round(v / step) * step).toFixed(4));
  };
  svgNode.addEventListener("pointerdown", (ev) => {
    const g = ev.target.closest(".fk");
    if (!g) return;
    const c = ctrls.find((x) => String(x.i) === g.dataset.i);
    const b = binds.get(c.i);
    if (!b) return;
    ev.preventDefault();
    g.setPointerCapture(ev.pointerId);
    node.classList.add("turning");
    const y0 = ev.clientY, f0 = Art.frac({ ...c.k, value: b.value() });
    let last = b.value();
    const move = (e) => {
      const f = Math.max(0, Math.min(1, f0 + (y0 - e.clientY) / (e.shiftKey ? 600 : 160)));
      const v = toValue(c.k, f);
      if (v === last) return;
      last = v;
      show(c.i, Art.frac({ ...c.k, value: v }));
      b.preview(v);
    };
    const up = () => {
      g.removeEventListener("pointermove", move);
      node.classList.remove("turning");
      if (last !== c.k.value) b.commit(last);
    };
    g.addEventListener("pointermove", move);
    g.addEventListener("pointerup", up, { once: true });
    g.addEventListener("pointercancel", up, { once: true });
  });
  return { node, show: (k, v) => show(k.index, Art.frac({ ...k, value: v })), bind: (i, b) => binds.set(i, b) };
}

function renderKnob(blk, k, face) {
  const send = (v) => edit({ slots: { [blk.slot]: { knobs: { [k.index]: v } } } });
  // "The pedal can move this" / "moved by EXP 1": a small badge, not a line under every knob.
  const exp = /^the pedal can move this$/i.test(k.note || "") ? "EXP" : ((k.note || "").match(/^moved by (EXP \d)$/) || [])[1];
  const row = [el("span", { class: "kname", title: k.name }, k.name,
    exp ? el("span", { class: "kbadge", title: exp === "EXP" ? "The expression pedal can move this knob" : `Moved by ${exp}` }, exp) : "")];
  if (!k.editable) {
    row.push(el("span", { class: "ro" }, k.display));
  } else if (k.options) {
    const sel = el("select", { "aria-label": k.name, onchange: (ev) => { face && face.show(k, Number(ev.target.value)); send(Number(ev.target.value)); } },
      [k.value < 0 ? el("option", { value: "", selected: true, disabled: true }, k.display || "not set") : null,
       ...k.options.map((o, i) => el("option", { value: i, selected: i === k.value }, o))]);
    row.push(sel);
    if (face) face.bind(k.index, { value: () => Number(sel.value), preview: (v) => (sel.value = v), commit: send });
  } else {
    const step = k.step || 1;
    const range = el("input", { type: "range", min: k.min, max: k.max, step, value: k.value, "aria-label": k.name });
    const num = el("input", { type: "number", min: k.min, max: k.max, step, value: k.value, "aria-label": `${k.name} value` });
    range.addEventListener("input", () => { num.value = range.value; if (face) face.show(k, Number(range.value)); });
    if (face) face.bind(k.index, { value: () => Number(range.value), preview: (v) => { range.value = num.value = v; }, commit: send });
    range.addEventListener("change", () => send(Number(range.value)));
    num.addEventListener("change", () => {
      const v = Number(num.value);
      if (!Number.isFinite(v)) return render();
      send(Math.min(k.max, Math.max(k.min, v)));
    });
    row.push(range, num);
  }
  if (k.note && !exp) row.push(el("span", { class: "knote" }, k.note));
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
  state.kept = state.current;
  savePatch(state.current, state.breakdown.name, state.breakdown.ext || "prst");
}

// The Zoom editor's patch file is JSON: {patch, recipe: {guitar}}.
function editorZoom() {
  const doc = JSON.parse(new TextDecoder().decode(fromBase64(state.current)));
  return doc.patch || doc;
}

async function editorSend() {
  try {
    if (!ZoomMidi.connected()) await ZoomMidi.connect();
    const patch = editorZoom();
    const plan = await api("/api/zoom/sysex", { patch, device: state.breakdown.device_id, action: "edit", slot: null,
                                                pedal: ZoomMidi.info() });
    await ZoomMidi.sendAll(plan.messages, (msg) => toast(msg));
    toast("Sent: the pedal is playing it now. " + plan.notes.join(" "));
  } catch (e) {
    toast(e.message, true);
  }
}

// Slots the result flagged (stand-ins for effects the device lacks), keyed by the editor's slot names.
function resultFlags(r) {
  const out = {};
  for (const b of r.report.blocks) if (b.flag) out[b.slot] = { level: b.flag, words: b.flag_words };
  return out;
}

// Ampero firmware matters only to Ampero patches: hide the picker elsewhere.
function showFirmware() {
  const v = Object.fromEntries(["start", "make", "open", "translate", "irs", "library"].map((x) => [x, !$(`view-${x}`).hidden]));
  const src = trans.source || {};
  $("fw-wrap").hidden = !(v.library || (v.make && $("device").value === "ampero")
    || (v.open && state.breakdown && state.breakdown.device === "ampero")
    || (v.translate && (src.prst || $("tr-device").value === "ampero")));
}

// --- views ------------------------------------------------------------------------
function showView(view, hash = `#${view}`) {
  for (const v of ["start", "make", "open", "translate", "irs", "library"]) {
    $(`view-${v}`).hidden = v !== view;
    $(`tab-${v}`).setAttribute("aria-selected", String(v === view));
  }
  if (location.hash !== hash) history.replaceState(null, "", hash);
  if (view === "library") loadLibrary();
  showFirmware();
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
  else if (["#make", "#open", "#library", "#translate", "#irs"].includes(h)) {
    if (h === "#library") lib.current = null;
    showView(h.slice(1));
  }
  else showView("start");
}

// IRs: what each device does with them. The Ampero needs its exact format (converted here);
// POD Go Edit converts IRs itself on import (POD Go manual: shortened or lengthened to 1,024
// samples, stereo mixed or one side by its preference); the Zoom G1 On / G1X On can't load IRs.
const IR_NOTES = {
  podgo: { steps: [
    "Connect the POD Go with USB and open POD Go Edit.",
    "Click the IRs folder and drag your IR files (.wav) into its list: POD Go Edit trims them to 1,024 samples and sends them to the POD Go (128 slots).",
    "Stereo IRs: in POD Go Edit's Preferences, choose left, right or a mix of both.",
    "In a preset, pick the IR in the Cab/IR block's IR Select knob." ],
    why: "No conversion needed for the POD Go: drop the original files straight into POD Go Edit. Finding IRs for a cab works the same below." },
  zoom: { steps: [
    "The G1 On and G1X On can't load IRs: their cabs are built into each amp model.",
    "To use an IR, put an IR loader pedal after the Zoom and set the amp effect's CAB to OFF, so the cab isn't heard twice." ],
    why: "Finding IRs for a cab below still helps if you have an IR loader." },
};

function irDeviceChanged() {
  const id = $("ir-dev").value, kind = id.startsWith("zoom") ? "zoom" : id;
  localStorage.setItem("irDevice", id);
  $("ir-form").hidden = kind !== "ampero";
  $("ir-out").hidden = kind !== "ampero";     // converted files only exist for the Ampero
  const info = IR_NOTES[kind];
  $("ir-dev-note").hidden = !info;
  if (info) $("ir-dev-note").replaceChildren(el("ol", { class: "src-steps" }, ...info.steps.map((t) => el("li", {}, t))),
    el("p", { class: "hint" }, info.why));
}

// --- Start: everyday use cases, each opening the right tool already set up -----------------------
function useCases() {
  const g = make.guitars.find((x) => x.shape === "strat") || make.guitars[0];
  const toMake = (src) => {
    showView("make");
    const r = document.querySelector(`input[name="src"][value="${src}"]`);
    r.checked = true;
    setSource();
  };
  const scrollTo = (id) => $(id).scrollIntoView({ behavior: "smooth", block: "start" });
  return [
    { title: "Get the tone of a song", art: Art.pedal("drive", { on: true }),
      text: "Heard it on a record, a reel or a video? Name the song and the part; Claude builds it for your guitar and pedal.",
      go: () => { toMake("request"); $("request").placeholder = "e.g. the clean intro of 'Where the Streets Have No Name' by U2, on the neck pickup"; $("request").focus(); } },
    { title: "Start from a ready-made tone", art: Art.pedal("reverb", { on: true }),
      text: "Worship cleans, crunch, nu-metal, ambient swells: tested tones, adjusted to your pickups.",
      go: () => { toMake("saved"); scrollTo("src-saved"); } },
    { title: "Play a friend's patch on my pedal", art: Art.device("podgo"),
      text: "Their patch is on a different processor? Translate it, and see part by part what changes.",
      go: () => { trans.keepSame = false; showView("translate"); renderSourcePanel(); scrollTo("tr-src-cards"); } },
    { title: "Move a patch to another guitar", art: g ? Art.guitar(g) : Art.icon("guitar"),
      text: "Same pedal, different guitar or pickup: gain, EQ and noise gate are re-balanced for the new pickups.",
      go: () => {
        showView("translate");
        trans.keepSame = true;
        $("tr-device").value = $("tr-src-dev").value;
        $("tr-device").dispatchEvent(new Event("change"));
        scrollTo("tr-to-pick");
        toast("Pick the processor and the patch in step 1, then the guitar it was made on and the one you'll play.");
      } },
    { title: "Fix a patch that sounds wrong", art: Art.pedal("eq", { on: true }),
      text: "Too harsh, muddy, thin, too much reverb? Open the patch and say what's wrong: the right knobs move a little.",
      go: () => { showView("open"); $("drop").focus(); } },
    { title: "Fit delays to a song's tempo", art: Art.pedal("delay", { on: true }),
      text: "Type the song's BPM: delays set to a note value (like a dotted eighth) stay in time.",
      go: () => { showView("open"); $("drop").focus(); toast("Open the patch, then type the tempo next to its name."); } },
    { title: "Put a tone on a Zoom pedal", art: Art.device("zoom-g1x-on"),
      text: "Make or translate a tone, then send it to the G1 On / G1X On over USB, straight from the browser.",
      go: () => {
        showView("make");
        if (!$("device").value.startsWith("zoom")) { $("device").value = "zoom-g1x-on"; $("device").dispatchEvent(new Event("change")); }
        scrollTo("make-form");
      } },
    { title: "Share a tone with friends", art: Art.pedal("chorus", { on: true }),
      text: "Save patches to your library with every version, share a link; friends can copy, rate and remake it for their gear.",
      go: () => { lib.current = null; showView("library"); } },
    { title: "Make my cab sound real (IRs)", art: Art.cab("2x12"),
      text: "Find impulse responses for the cab in your patch, or convert IR files so your device can load them.",
      go: () => showView("irs") },
  ];
}

// The Start page's rig: guitar, three pedals and an amp joined by cables with signal running.
function renderRig() {
  const g = make.guitars.find((x) => x.id === localStorage.getItem("guitar")) || make.guitars[0];
  const cable = () => el("span", { class: "rig-cable" });
  const parts = [];
  if (g) parts.push(el("span", { class: "rig-gtr" }, deco(Art.guitar(g, [g.default_pickup]))), cable());
  for (const [fam, title, basedOn] of [["drive", "Drive", "TS808"], ["delay", "Delay", ""], ["reverb", "Reverb", ""]]) {
    parts.push(el("span", { class: "rig-pedal" }, deco(Art.pedal(fam, { title, basedOn, knobs: [.35, .6, .5] }))), cable());
  }
  parts.push(el("span", { class: "rig-amp" }, deco(Art.amp("Clean", { basedOn: "Fender Twin" }))));
  $("hero-rig").replaceChildren(...parts);
}

function renderStart() {
  if ($("hero-rig") && make.guitars.length) renderRig();
  $("cases").replaceChildren(...useCases().map((c) => {
    const b = el("button", { type: "button", class: "case", onclick: c.go },
      el("span", { class: "case-art" }, deco(c.art)),
      el("span", { class: "case-title" }, c.title),
      el("span", { class: "case-text" }, c.text));
    return b;
  }));
}

// --- library (#16) ----------------------------------------------------------------
const lib = { list: [], current: null, detail: null, device: "", kind: "" };
const when = (s) => new Date(s * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const starText = (avg) => avg == null ? "not rated" : "★".repeat(Math.round(avg)) + "☆".repeat(5 - Math.round(avg)) + ` ${avg.toFixed(1)}`;
const guitarName = (id) => (make.guitars.find((g) => g.id === id) || {}).name || id || "";
const libGuitar = (id) => guitarName(id).replace(/\s*\(.*\)\s*$/, "").replace(/^Squier Affinity /, "Squier ");
const LIB_DEVICES = { ampero: ["Ampero", "prst"], "zoom-g1x-on": ["Zoom G1X On", "zoom.json"],
  "zoom-g1-on": ["Zoom G1 On", "zoom.json"], podgo: ["POD Go", "pgp"] };
const libDevice = (d) => (LIB_DEVICES[d] || [d || "Ampero"])[0];
const libExt = (d) => (LIB_DEVICES[d] || [, "prst"])[1];
const devKey = (d) => (d || "ampero").startsWith("zoom") ? "zoom" : d === "podgo" ? "podgo" : "ampero";
const KINDS = ["Clean", "Edge of breakup", "Crunch", "High gain", "Ambient", "Acoustic"];
const kindKey = (k) => (k || "other").toLowerCase().replace(/[^a-z]+/g, "-");
// The chain as players name the blocks; cab, EQ and gate are left out to keep the card readable.
const BLOCK_WORDS = { compressor: "Comp", overdrive: "Drive", distortion: "Dist", fuzz: "Fuzz", boost: "Boost",
  amp: "Amp", chorus: "Chorus", flanger: "Flanger", phaser: "Phaser", tremolo: "Trem", vibrato: "Vibe", univibe: "Vibe",
  rotary: "Rotary", delay: "Delay", reverb: "Reverb", "auto-swell": "Swell", volume: "Swell", wah: "Wah", pitch: "Pitch",
  octave: "Octave", "acoustic-sim": "Acoustic", "acoustic-body": "Body" };
const BLOCK_FAMILY = { Comp: "dyn", Swell: "dyn", Drive: "drive", Dist: "drive", Fuzz: "drive", Boost: "drive", Amp: "amp",
  Acoustic: "amp", Body: "amp", Chorus: "mod", Flanger: "mod", Phaser: "mod", Trem: "mod", Vibe: "mod", Rotary: "mod",
  Wah: "mod", Pitch: "mod", Octave: "mod", Delay: "time", Reverb: "time" };
function chainPills(look, big = false) {
  const seen = [];
  for (const b of (look && look.chain) || []) {
    const w = BLOCK_WORDS[b.type];
    if (w && !seen.some((x) => x.w === w)) seen.push({ w, on: b.on !== false });
  }
  return el("div", { class: "pills" + (big ? " big" : "") }, seen.flatMap((x, i) => [
    i ? el("span", { class: "pill-arrow", "aria-hidden": "true" }, "›") : null,
    el("span", { class: `pill fam-${BLOCK_FAMILY[x.w] || "amp"}${x.on ? "" : " off"}`,
                 title: x.on ? "" : "Off when the patch loads (a footswitch brings it in)" }, x.w)]));
}
function ago(s) {
  const d = Date.now() / 1000 - s;
  if (d < 90) return "just now";
  if (d < 3600) return `${Math.round(d / 60)} min ago`;
  if (d < 86400) return `${Math.round(d / 3600)} h ago`;
  if (d < 86400 * 14) return `${Math.round(d / 86400)} days ago`;
  return new Date(s * 1000).toLocaleDateString([], { dateStyle: "medium" });
}
const roleWord = (r) => ({ lead: "Lead", rhythm: "Rhythm", ambient: "", clean: "" })[r] ?? "";

async function loadLibrary() {
  try {
    lib.list = (await api("/api/library/mine")).patches;
  } catch (e) {
    return toast(e.message, true);
  }
  renderLibFilters();
  renderLibList();
  if (lib.current) openLibPatch(lib.current);
  else showLibBrowse();
}

function showLibBrowse() {
  $("lib-browse").hidden = false;
  $("lib-detail").hidden = true;
}

function libMatches(p, ignore = "") {
  const q = $("lib-filter").value.trim().toLowerCase();
  if (ignore !== "device" && lib.device && devKey(p.device) !== lib.device) return false;
  if (ignore !== "kind" && lib.kind && kindKey(p.look && p.look.character) !== lib.kind) return false;
  if ($("lib-guitar").value && p.guitar !== $("lib-guitar").value) return false;
  if (!q) return true;
  const hay = [p.title, guitarName(p.guitar), libDevice(p.device), p.look && p.look.character, p.look && p.look.role,
    p.latest && p.latest.summary, p.owner_name].filter(Boolean).join(" ").toLowerCase();
  return q.split(/\s+/).every((w) => hay.includes(w));
}

function renderLibFilters() {
  const seg = (box, items, current, set, ignore) => box.replaceChildren(...items.map(([key, label, cls]) => {
    const n = lib.list.filter((p) => libMatches(p, ignore) && (!key || (ignore === "device" ? devKey(p.device) : kindKey(p.look && p.look.character)) === key)).length;
    return el("button", { type: "button", class: `seg-btn ${cls || ""}`, "aria-pressed": String(current === key),
      disabled: key && !n && current !== key ? true : null,
      onclick: () => { set(current === key ? "" : key); renderLibFilters(); renderLibList(); } },
      label, el("span", { class: "seg-n" }, String(n)));
  }));
  const devs = [...new Set(lib.list.map((p) => devKey(p.device)))];
  seg($("lib-devices"), [["", "All devices"], ...["ampero", "zoom", "podgo"].filter((d) => devs.includes(d))
    .map((d) => [d, { ampero: "Ampero", zoom: "Zoom G1X On", podgo: "POD Go" }[d], `dev-${d}`])], lib.device, (v) => { lib.device = v; }, "device");
  const kinds = KINDS.filter((k) => lib.list.some((p) => p.look && p.look.character === k));
  seg($("lib-kinds"), [["", "Every sound"], ...kinds.map((k) => [kindKey(k), k, `kind-${kindKey(k)}`])], lib.kind, (v) => { lib.kind = v; }, "kind");
  const gsel = $("lib-guitar"), had = gsel.value;
  const gs = [...new Set(lib.list.map((p) => p.guitar).filter(Boolean))];
  gsel.replaceChildren(el("option", { value: "" }, "All guitars"), ...gs.map((g) => el("option", { value: g }, libGuitar(g))));
  gsel.value = gs.includes(had) ? had : "";
}

function libCard(p) {
  const look = p.look || {}, kind = kindKey(look.character);
  return el("button", { type: "button", class: `lib-card dev-${devKey(p.device)} kind-${kind}`,
    "aria-label": `${p.title}, ${libDevice(p.device)}${look.character ? ", " + look.character : ""}`,
    onclick: () => { lib.current = p.token; showView("library", `#p/${p.token}`); } },
    el("div", { class: "lc-band", "aria-hidden": "true" }),
    el("div", { class: "lc-top" },
      el("span", { class: `dev-badge dev-${devKey(p.device)}` }, libDevice(p.device)),
      look.character ? el("span", { class: `kind-tag kind-${kind}` }, look.character) : null,
      roleWord(look.role) ? el("span", { class: "role-tag" }, roleWord(look.role)) : null,
      p.shared ? el("span", { class: "badge on" }, "shared") : null),
    el("div", { class: "lc-title" }, p.title),
    el("div", { class: "lc-guitar" }, [libGuitar(p.guitar), look.pickup ? `${look.pickup} pickup` : ""].filter(Boolean).join(" · ") || " "),
    chainPills(look),
    el("div", { class: "lc-foot" },
      el("span", {}, `v${p.versions}`),
      el("span", { class: p.rating.average == null ? "muted" : "stars-static" }, p.rating.average == null ? "not rated" : starText(p.rating.average)),
      el("span", { class: "muted" }, ago(p.updated))));
}

function renderLibList() {
  const sort = $("lib-sort").value;
  const shown = lib.list.filter((p) => libMatches(p)).sort((a, b) =>
    sort === "title" ? a.title.localeCompare(b.title)
    : sort === "rating" ? ((b.rating.average ?? -1) - (a.rating.average ?? -1)) || b.updated - a.updated
    : b.updated - a.updated);
  const total = lib.list.length;
  $("lib-count").textContent = !total ? "" : shown.length === total ? `${total} patch${total === 1 ? "" : "es"}`
    : `${shown.length} of ${total} patches`;
  if (!total) {
    return $("lib-list").replaceChildren(el("article", { class: "card empty lib-empty" }, el("h2", {}, "No saved patches yet"),
      el("p", { class: "muted" }, "Patches you save from Make a patch or the editor show up here, with every version kept. Share one to get a link for friends: they can download it, rate it and save a copy."),
      el("p", { class: "empty-actions" }, el("a", { class: "button primary", href: "#make" }, "Make a patch"), " ",
        el("a", { class: "button", href: "#open" }, "Open a patch file"))));
  }
  $("lib-list").replaceChildren(...(shown.length ? shown.map(libCard) : [el("article", { class: "card empty lib-empty" },
    el("p", { class: "muted" }, "Nothing matches."),
    el("p", {}, el("button", { type: "button", onclick: () => {
      lib.device = lib.kind = ""; $("lib-filter").value = ""; $("lib-guitar").value = ""; renderLibFilters(); renderLibList();
    } }, "Show all patches")))]));
}

async function openLibPatch(token) {
  $("lib-browse").hidden = true;
  $("lib-detail").hidden = false;
  try {
    lib.detail = await api(`/api/library/p/${token}`);
  } catch (e) {
    lib.detail = null;
    $("lib-detail").replaceChildren(backLink(), el("article", { class: "card empty" }, el("h2", {}, "Patch not found"),
      el("p", { class: "muted" }, "The link may be wrong (check it was copied whole), or the owner stopped sharing it. Ask them to send it again."),
      el("p", { class: "empty-actions" }, el("a", { class: "button primary", href: "#make" }, "Make a patch"), " ",
        el("a", { class: "button", href: "#start" }, "Start page"))));
    return;
  }
  renderLibDetail();
}

function backLink() {
  return el("p", { class: "lib-back" }, el("a", { href: "#library", onclick: () => { lib.current = null; } }, "← All saved patches"));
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
    const ext = libExt(p.device);
    if (alsoDownload) return savePatch(v.file, v.name, ext);
    const breakdown = await api("/api/describe", { file: v.file, firmware: v.firmware || state.firmware });
    openPatch(v.file, `${v.name}.${ext}`, breakdown, { token: p.token, mine: p.mine, version: n, title: p.title, owner: p.owner_name });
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
  const p = lib.detail, look = p.look || {}, kind = kindKey(look.character), latest = p.history[0];
  const mineRating = p.ratings.find((r) => r.mine);
  let stars = mineRating ? mineRating.stars : 0;
  const comment = el("input", { class: "filter", maxlength: 500, placeholder: "A note for the owner (optional)",
    value: mineRating ? mineRating.comment : "" });
  const picker = el("span");
  const drawPicker = () => picker.replaceChildren(starPicker(stars, (i) => { stars = i; drawPicker(); }));
  drawPicker();

  const facts = [
    ["Device", libDevice(p.device)],
    ["Guitar", libGuitar(p.guitar) || "any"],
    look.pickup ? ["Pickup", look.pickup] : null,
    look.bpm ? ["Tempo", `${look.bpm} BPM`] : null,
    ["Versions", String(p.versions)],
    ["Rating", p.rating.average == null ? "not rated" : `${starText(p.rating.average)} (${p.rating.count})`],
  ].filter(Boolean);

  const hero = el("article", { class: `card lib-hero dev-${devKey(p.device)} kind-${kind}` },
    el("div", { class: "lc-band", "aria-hidden": "true" }),
    el("div", { class: "lc-top" },
      el("span", { class: `dev-badge dev-${devKey(p.device)}` }, libDevice(p.device)),
      look.character ? el("span", { class: `kind-tag kind-${kind}` }, look.character) : null,
      roleWord(look.role) ? el("span", { class: "role-tag" }, roleWord(look.role)) : null,
      el("span", { class: "badge" + (p.shared ? " on" : "") }, p.shared ? "shared" : "private")),
    p.mine
      ? el("input", { class: "title-input hero-title", value: p.title, maxlength: 60, "aria-label": "Title (click to rename)",
          onchange: async (ev) => { if (await libAction("update", { title: ev.target.value }, "Renamed.")) openLibPatch(p.token); } })
      : el("h1", { class: "hero-title" }, p.title),
    el("p", { class: "muted small hero-by" }, p.mine ? `Yours · updated ${ago(p.updated)}` : `Shared by ${p.owner_name} · updated ${ago(p.updated)}`,
      p.copied_from ? " · a copy of a friend's patch" : ""),
    chainPills(look, true),
    p.latest ? el("p", { class: "hero-summary" }, p.latest.summary) : null,
    el("dl", { class: "facts" }, facts.map(([k, v]) => el("div", {}, el("dt", {}, k), el("dd", {}, v)))),
    el("div", { class: "hero-actions" },
      el("button", { type: "button", class: "primary", onclick: () => openVersion(latest.number) }, "Open in editor"),
      el("button", { type: "button", onclick: () => openVersion(latest.number, true) }, `Download .${libExt(p.device)}`),
      latest.has_recipe ? el("button", { type: "button", class: "ghost", onclick: () => versionRecipe(latest.number) }, "Recipe") : null,
      p.mine ? null : el("button", { type: "button", onclick: async () => {
        const r = await libAction("copy", {}, "Saved a copy to your library.");
        if (r) { lib.current = r.token; showView("library", `#p/${r.token}`); }
      } }, "Save a copy to my library")),
    p.mine
      ? el("div", { class: "share-row" },
          el("label", { class: "small" }, el("input", { type: "checkbox", checked: p.shared,
            onchange: async (ev) => { if (await libAction("update", { shared: ev.target.checked },
              ev.target.checked ? "Shared: anyone with the link can open it." : "Private again: the link no longer works.")) openLibPatch(p.token); } }),
            " Share with a link"),
          p.shared ? el("input", { readonly: true, value: shareUrl(p.token), "aria-label": "Share link", onfocus: (ev) => ev.target.select() }) : null,
          p.shared ? el("button", { type: "button", onclick: () => navigator.clipboard.writeText(shareUrl(p.token)).then(() => toast("Link copied.")) }, "Copy link") : null,
          el("button", { type: "button", class: "danger ghost", onclick: async () => {
            if (!confirm(`Delete '${p.title}'${p.versions === 1 ? "" : ` and all ${p.versions} versions`}? This can't be undone; friends' copies stay.`)) return;
            if (await libAction("delete", {}, "Deleted.")) { lib.current = null; showView("library"); }
          } }, "Delete"))
      : null);

  const versions = el("article", { class: "card" }, el("h2", {}, "Versions"),
    el("ol", { class: "versions timeline" }, p.history.map((v, i) => el("li", { class: i ? "" : "latest" },
      el("div", { class: "vhead" },
        el("div", {}, el("span", { class: "vnum" }, `v${v.number}`), i ? null : el("span", { class: "badge on" }, "latest"),
          el("span", { class: "muted small" }, ` ${v.name} · ${when(v.created)}${v.firmware ? ` · firmware ${v.firmware}` : ""}`)),
        el("div", { class: "vactions" },
          el("button", { type: "button", onclick: () => openVersion(v.number) }, "Open"),
          el("button", { type: "button", onclick: () => openVersion(v.number, true) }, "Download"),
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

  $("lib-detail").replaceChildren(backLink(), hero, el("div", { class: "lib-detail-cols" }, versions, ratings));
}

async function saveFromEditor() {
  const ref = state.libraryRef;
  const own = ref && ref.mine;
  const note = state.unsaved.length ? state.unsaved.join("\n")
    : own ? "Saved again without changes." : ref ? `Based on ${ref.owner}'s '${ref.title}' v${ref.version}.` : `${state.origin || `Uploaded ${state.fileName}`}.`;
  try {
    const r = await api("/api/library/save", { file: state.current, firmware: state.firmware, note,
      token: own ? ref.token : null, title: own ? null : (ref ? ref.title : state.breakdown.name) });
    state.libraryRef = { token: r.token, mine: true, version: r.version, title: own ? ref.title : (ref ? ref.title : state.breakdown.name), owner: playerName() };
    state.unsaved = [];
    state.kept = state.current;
    toast(own ? `Saved as version ${r.version}.` : "Saved to your library.");
    render();
  } catch (e) {
    toast(e.message, true);
  }
}

// The made patch's file for the device it was made for (a Zoom patch becomes a .zoom.json).
function resultFile(r) {
  if (r.zoom) return toBase64(new TextEncoder().encode(JSON.stringify(
    { patch: r.zoom, recipe: { guitar: r.recipe.guitar }, tempo: (r.recipe.tempo || {}).bpm })));
  return r.pgp || r.file;
}

async function saveFromMake() {
  const r = make.result;
  if (r.saved) return toast("Already in your library.");
  try {
    const s = await api("/api/library/save", { file: resultFile(r), firmware: (r.breakdown || {}).firmware || state.firmware, recipe: r.recipe,
      title: r.recipe.name || r.name, note: r.report.notes.join("\n") });
    r.saved = { token: s.token, mine: true, version: 1, title: r.recipe.name || r.name, owner: playerName() };
    for (const b of document.querySelectorAll(".lib-save")) b.textContent = "Saved ✓";
    toast("Saved to your library.");
  } catch (e) {
    toast(e.message, true);
  }
}

// --- make a patch (#14) -------------------------------------------------------------
const make = { tones: [], guitars: [], devices: [], claude: false, result: null };

// --- Ampero: can the browser see it? (first step towards a Send button) -------------------
async function amperoProbe() {
  const go = $("amp-probe-go"), verdict = $("amp-probe-verdict"), out = $("amp-probe-out");
  go.disabled = true;
  verdict.textContent = "Looking…";
  try {
    const r = await MidiProbe.run();
    const text = MidiProbe.report(r);
    out.textContent = text;
    out.hidden = $("amp-probe-copy").hidden = false;
    $("amp-probe-copy").onclick = () => navigator.clipboard.writeText(text).then(() => toast("Report copied."));
    verdict.className = "small " + (r.replies.length ? "ok-line" : r.found.length ? "" : "status-warn");
    verdict.textContent = r.replies.length
      ? "The Ampero is there and it answered. A Send button looks possible: copy the report and send it, then the next step is a USB recording of Ampero Editor loading a patch."
      : r.found.length
        ? "The browser sees the Ampero as a MIDI device, but it didn't answer the question. That still helps: copy the report and send it."
        : r.ports.length
          ? "The browser sees MIDI devices, but none looks like the Ampero. Is it plugged in, on, and Ampero Editor closed? If it is, copy the report and send it: the Ampero may use a name the check doesn't know."
          : "The browser sees no MIDI devices at all. If the Ampero is plugged in and on, it doesn't show up as MIDI, so a browser can't reach it. Copy the report and send it anyway.";
  } catch (e) {
    verdict.className = "small status-warn";
    verdict.textContent = e.message;
  } finally {
    go.disabled = false;
  }
}

// --- Zoom G1 On / G1X On: show the patch, send it over USB MIDI (#19) ----------------
function renderZoom(r) {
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
  $("pickup").replaceChildren(el("option", { value: "", "data-hint": "Auto: the tone picks the pickup it suits best. Click a pickup or a switch position to choose one yourself." }, "Auto"),
    ...g.positions.map((p) => el("option", { value: p }, p)));
  localStorage.setItem("guitar", g.id);
}

// The guitar and pickup a made or translated patch is set up for.
function resultGuitar(r) {
  const id = (r.recipe.guitar || {}).profile;
  return id && make.guitars.some((g) => g.id === id) ? { id, pickup: r.report.pickup || "" } : null;
}

// Where a made or translated patch came from, for the editor's header.
function resultOrigin(r) {
  const g = make.guitars.find((x) => x.id === (r.recipe.guitar || {}).profile);
  const gpart = g ? ` for the ${g.name}, ${r.report.pickup} pickup` : "";
  if (r.translated) {
    const src = ([...make.devices, ...(make.sources || [])].find((d) => d.id === r.source.device) || {}).name || "another device";
    return `Translated from the ${src} patch '${r.source.name}'${gpart}`;
  }
  const t = make.tones.find((x) => x.id === r.tone_id);
  return t ? `Made from the saved tone '${t.name}'${gpart}` : `Made here: '${r.recipe.name || r.name}'${gpart}`;
}

// Saved tones (#14): role chips and a search narrow the pedalboard below.
const toneView = { role: "all" };

function renderToneChips() {
  const roles = [...new Set(make.tones.map((t) => t.role))].sort();
  const count = (r) => make.tones.filter((t) => r === "all" || t.role === r).length;
  $("tone-chips").replaceChildren(...["all", ...roles].map((r) => el("button", {
    type: "button", class: "tone-chip", "aria-pressed": String(toneView.role === r),
    onclick: () => { toneView.role = r; renderToneChips(); renderTones(); },
  }, `${r === "all" ? "All" : r[0].toUpperCase() + r.slice(1)} `, el("span", { class: "tone-chip-n" }, String(count(r))))));
}

// The saved tones as a pedalboard: one shelf per kind of sound (a preset bank), each tone a
// stompbox with its name on a strip of tape. Shelves scroll sideways, so the page stays short;
// the picked pedal lights up and the amp screen below shows what's in it.
const TB_SHELVES = [
  { key: "clean", label: "Clean & acoustic", has: (c) => c === "Clean" || c === "Acoustic" || c === "Edge of breakup" },
  { key: "crunch", label: "Crunch", has: (c) => c === "Crunch" },
  { key: "high-gain", label: "High gain", has: (c) => c === "High gain" },
  { key: "ambient", label: "Ambient", has: (c) => c === "Ambient" },
];
const TB_WORDS = { compressor: "CMP", overdrive: "OD", distortion: "DIST", fuzz: "FUZZ", boost: "BST", amp: "AMP", cab: "CAB",
  eq: "EQ", chorus: "CHO", delay: "DLY", reverb: "REV", gate: "GATE", tremolo: "TREM", phaser: "PHAS", flanger: "FLNG",
  wah: "WAH", octave: "OCT", "pitch-shift": "PITCH", "auto-swell": "SWELL", vibe: "VIBE", "acoustic-sim": "ACOU", "acoustic-body": "BODY",
  "noise-gate": "GATE", detune: "DTUN" };

function tbShelf(t) {
  return TB_SHELVES.find((s) => s.has(t.character)) || TB_SHELVES[1];
}

function tbPedal(t, slot, chosen) {
  const role = { lead: "LEAD", rhythm: "RHYTHM", ambient: "PAD", clean: "CLEAN", heavy: "HEAVY" }[t.role] || (t.role || "").toUpperCase();
  return el("label", { class: `tb-pedal kind-${t.character.toLowerCase().replace(/\s+/g, "-") || "other"}`, title: t.description },
    el("input", { type: "radio", name: "tone", value: t.id, checked: t.id === chosen, onchange: () => { renderToneDetail(); tbStomp(); } }),
    el("span", { class: "tb-top" }, el("span", { class: "tb-slot" }, slot), el("span", { class: "tb-led" })),
    el("span", { class: "tb-tape" }, t.name),
    el("span", { class: "tb-role" }, role),
    el("span", { class: "tb-switch" }));
}

// A little press when a pedal is picked.
function tbStomp() {
  const p = document.querySelector(".tb-pedal:has(input:checked)");
  if (!p) return;
  p.classList.remove("stomp");
  void p.offsetWidth;
  p.classList.add("stomp");
}

function renderTones() {
  const q = $("tone-filter").value.trim().toLowerCase();
  const chosen = document.querySelector('input[name="tone"]:checked')?.value;
  const shown = make.tones.filter((t) => (toneView.role === "all" || t.role === toneView.role) && (!q ||
    [t.name, t.description, t.role, t.character, t.written_for || "", ...t.styles].join(" ").toLowerCase().includes(q)));
  const shelves = TB_SHELVES.map((s, i) => {
    const items = shown.filter((t) => tbShelf(t) === s);
    if (!items.length) return null;
    const bank = "ABCDEFGH"[i];
    return el("div", { class: `tb-shelf kind-${s.key}` },
      el("div", { class: "tb-label" }, el("span", { class: "tb-bank" }, bank), s.label, el("span", { class: "tb-n" }, String(items.length))),
      el("div", { class: "tb-rail" }, ...items.map((t, n) => tbPedal(t, `${bank}${n + 1}`, chosen))));
  }).filter(Boolean);
  $("tones").replaceChildren(...(shelves.length ? shelves : [el("p", { class: "muted small" }, "No saved tone matches.")]));
  document.querySelectorAll(".tb-rail").forEach((r) => {
    const mark = () => { r.classList.toggle("more", r.scrollWidth > r.clientWidth + 2);
      r.classList.toggle("end", r.scrollLeft + r.clientWidth >= r.scrollWidth - 4); };
    r.addEventListener("scroll", mark, { passive: true });
    requestAnimationFrame(mark);
  });
  renderToneDetail();
}

function renderToneDetail() {
  const id = document.querySelector('input[name="tone"]:checked')?.value;
  const t = make.tones.find((x) => x.id === id);
  const box = $("tone-detail");
  box.hidden = false;
  if (!t) {
    box.replaceChildren(el("div", { class: "tb-screen idle" },
      el("div", { class: "tb-screen-name" }, "STOMP A PEDAL", el("span", { class: "tb-cursor" }, "_")),
      el("div", { class: "tb-screen-line" }, `${make.tones.length} tones on the board`)));
    return;
  }
  const chain = (t.chain || []).filter((b) => b.type !== "cab" && !/eq$/.test(b.type));
  box.replaceChildren(
    el("div", { class: `tb-screen kind-${t.character.toLowerCase().replace(/\s+/g, "-") || "other"}` },
      el("div", { class: "tb-screen-name" }, t.name),
      el("div", { class: "tb-screen-line" }, [t.character, t.role, t.pickup && `${t.pickup} pickup`, t.bpm && `${t.bpm} bpm`]
        .filter(Boolean).join("  ·  ").toUpperCase()),
      chain.length ? el("div", { class: "tb-chain" }, ...chain.flatMap((b, i) => [
        i ? el("span", { class: "tb-arrow" }, "›") : "",
        el("span", { class: b.on === false ? "tb-fx off" : "tb-fx" }, TB_WORDS[b.type] || b.type.slice(0, 4).toUpperCase())])) : ""),
    el("p", { class: "tone-desc" }, t.description),
    t.written_for ? el("p", { class: "muted small" }, `Written for: ${t.written_for}. It's adjusted to the guitar you picked above.`) : "");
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
  const prev = make.result;
  const prevG = prev && !prev.translated && prev.tone_id && prev.tone_id === spec.tone.saved && prev.recipe && prev.recipe.guitar;
  if (prevG && (prevG.profile !== spec.guitar || (spec.pickup && prevG.pickup !== spec.pickup)))
    spec.compare_guitar = { profile: prevG.profile, pickup: prevG.pickup };
  const go = $("make-go");
  go.disabled = true;
  $("make-wait").hidden = false;
  $("make-wait").replaceChildren(el("span", { class: "eqbars", "aria-hidden": "true" }, el("i"), el("i"), el("i"), el("i"), el("i")),
    src === "request" ? "Asking Claude for the tone, then building the patch. This can take a minute or two." : "Building the patch…");
  try {
    make.result = await api("/api/make", spec);
    make.result.tone_id = spec.tone.saved || null;
    $("make-out").append($("make-result"));
    renderResult();
    guitarBanner(make.result.guitar_compare);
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

const MAKE_EMPTY = {
  ampero: "You'll get a .prst file to import with Ampero Editor, a list of what was chosen and why, and anything to set by hand.",
  zoom: "You can send it straight to the pedal over USB (or save it), with a list of what was chosen and why, and anything to set by hand.",
  podgo: "You'll get a .pgp preset to import with POD Go Edit, a list of what was chosen and why, and anything to set by hand.",
};

function deviceChanged() {
  const zoom = isZoom();
  const kind = zoom ? "zoom" : $("device").value === "podgo" ? "podgo" : "ampero";
  $("make-empty-text").replaceChildren("Pick your guitar and a tone, then press ", el("b", {}, "Make patch"), `. ${MAKE_EMPTY[kind]}`);
  $("zoom-out-wrap").hidden = !zoom;
  $("make-name").maxLength = zoom ? 10 : 16;
  $("make-name").value = $("make-name").value.slice(0, $("make-name").maxLength);
  localStorage.setItem("device", $("device").value);
  showFirmware();
}

function renderResult() {
  const r = make.result, rep = r.report;
  const guitar = make.guitars.find((g) => g.id === (r.recipe.guitar || {}).profile);
  const zoom = Boolean(r.zoom), podgo = Boolean(r.pgp);
  $(r.translated ? "tr-empty" : "make-empty").hidden = true;
  for (const b of document.querySelectorAll(".lib-save")) b.textContent = "Save to library";
  $("make-result").hidden = false;
  $("r-name").textContent = r.name;
  const dev = (make.devices.find((d) => d.id === (r.device || "ampero")) || {}).name || "";
  const srcDev = r.source ? ([...make.devices, ...(make.sources || [])].find((d) => d.id === r.source.device) || {}).name : "";
  const gpart = guitar ? `${guitar.name} · ${rep.pickup} pickup` : "";
  const who = r.translated ? [`translated from ${srcDev} '${r.source.name}'`, gpart].filter(Boolean).join(" · ") : gpart;
  $("r-sub").textContent = zoom ? `${dev} · ${who}`
    : podgo ? `${dev} · ${who} · firmware ${r.podgo.firmware} · ${r.podgo.tempo} BPM`
    : `${dev} · ${who} · firmware ${r.breakdown.firmware} · ${r.breakdown.tempo} BPM`;
  renderMissing(r.missing);
  renderToneIrs(r.irs);
  const fixNote = (rep.notes || []).map((n) => /^Quick fix '(.+?)': (.*)$/.exec(n)).find(Boolean);
  if (fixNote && !r.fix_shown) {
    r.fix_shown = true;                 // once per result, not on every redraw
    changesBanner(`Quick fix: ${fixNote[1]}`, fixNote[2] === "nothing needed changing" ? [] : fixNote[2].split("; "), [], false);
  }
  // Auto pickup: light the position the tone chose on the switch.
  const [pSel, redraw] = r.translated ? [$("tr-to-p"), trans.drawTo] : [$("pickup"), make.drawGuitar];
  if (pSel && redraw && !pSel.value) { pSel.dataset.autoPicked = rep.pickup || ""; redraw(); }
  $("r-dev-art").replaceChildren(Art.el(Art.device(r.device || "ampero", { title: dev })));
  $("r-summary").textContent = zoom || podgo ? r.summary : r.breakdown.summary;
  $("ampero-card").hidden = zoom || podgo;
  renderDial(r, dev);
  $("zoom-card").hidden = !zoom;
  $("podgo-card").hidden = !podgo;
  if (podgo) $("pg-dsp").textContent = `DSP: about ${Math.round(r.podgo.dsp)} on POD Go Edit's scale (the fullest stock presets reach ~79).`;
  if (zoom) renderZoom(r);
  const lost = r.missing ? r.missing.rows.filter((x) => x.level === "lost") : [];
  $("r-flag-note").hidden = !rep.blocks.some((b) => b.flag) && !lost.length;
  $("r-blocks").replaceChildren(...rep.blocks.map((b) => el("tr", { class: b.flag ? `lvl-${b.flag}` : "" },
    el("td", { class: "slot" }, b.slot),
    el("td", { class: "what" }, el("b", {}, b.model), b.on ? "" : " (off)", el("br"),
       el("span", { class: "muted small" }, b.type.replace(/-/g, " "))),
    el("td", { class: "why" }, b.flag ? el("span", { class: `badge lvl-${b.flag}` }, b.flag === "other" ? "stand-in" : "same kind") : "",
       b.flag ? " " : "", b.why || "", b.flag ? el("span", { class: "cnote" }, `Not on ${dev}: ${b.flag_words}.`) : "",
       b.notes.map((n) => el("span", { class: "cnote" }, n))))),
    ...lost.map((x) => el("tr", { class: "lvl-lost" },
      el("td", { class: "slot" }, "—"),
      el("td", { class: "what" }, el("b", {}, x.from || "?"), el("br"), el("span", { class: "muted small" }, x.type.replace(/-/g, " "))),
      el("td", { class: "why" }, el("span", { class: "badge lvl-lost" }, "left out"), " ", lostWhy(x, rep, dev),
         x.gap ? el("span", { class: "cnote" }, `To close the gap: ${x.gap}`) : ""))));
  $("r-guitar-card").hidden = !rep.guitar_changes.length;
  list("r-guitar", rep.guitar_changes, "");
  list("r-controls", rep.controls, "No footswitch or pedal assignments.");
  list("r-byhand", rep.by_hand, "Nothing.");
  $("r-dropped-wrap").hidden = !rep.dropped.length;
  list("r-dropped", rep.dropped, "");
  list("r-notes", rep.notes, "");
  showFirmware();
  renderResultBoard(r);
  $("make-result").scrollIntoView({ behavior: "smooth", block: "start" });
}

// Why a part isn't in the patch: the writer's own reason ("only 4 free blocks") when it gave one.
function lostWhy(row, rep, dev) {
  const d = rep.dropped.find((x) => x.startsWith(`${row.part} (`));
  const why = d && d.includes("): ") ? d.slice(d.indexOf("): ") + 3) : "";
  return why ? `Not in the patch: ${why}.` : `Not in the patch: ${dev} has nothing that can stand in for it.`;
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

// "Find more free IRs online" (#39): Claude searches the web in the background; results come in when ready.
function onlineIrs(request) {
  const box = el("div", { class: "ir-online" });
  const show = (r) => {
    const packs = r.packs || [];
    box.replaceChildren(
      el("h3", { class: "ir-side" }, "Found online ", el("span", { class: "muted small" }, "(free, checked by Claude on the maker's page; not hand-checked here)")),
      ...packs.map((p) => el("div", { class: "ir-pick" },
        el("a", { href: p.url, target: "_blank", rel: "noopener noreferrer" }, el("b", {}, p.name)), ` by ${p.maker}`,
        el("span", { class: `lic ${p.license}` }, p.license === "free-to-share" ? "Free, and may be shared" : "Free download"),
        el("span", { class: `lic match-${p.match}` }, p.match === "exact" ? "this cab" : "closest free match"),
        el("br"), el("span", { class: "small" }, p.cab),
        el("div", { class: "muted small" }, [p.why, p.formats, p.signup ? "needs an email sign-up" : "", p.license_note].filter(Boolean).join(" · ")))),
      packs.length ? "" : el("p", { class: "muted small" }, "Nothing free found for this cab."),
      r.summary ? el("p", { class: "muted small" }, r.summary) : "",
      el("p", { class: "muted small" }, "Check the license on the maker's page before you share any IR files."));
  };
  const go = el("button", { type: "button", class: "ghost" }, "Find more free IRs online");
  go.addEventListener("click", async () => {
    go.disabled = true;
    box.replaceChildren(el("p", { class: "muted small" }, el("span", { class: "eqbars", "aria-hidden": "true" }, el("i"), el("i"), el("i")),
      " Searching the web for free IRs of this cab… keep using the site, this takes a minute or two."));
    try {
      let r = await api("/api/ir/online", request);
      for (let i = 0; r.status === "running" && i < 90; i++) {
        await new Promise((ok) => setTimeout(ok, 4000));
        r = await api(`/api/ir/online?job=${encodeURIComponent(r.job)}`);
      }
      if (r.status === "error") throw new Error(r.error);
      if (r.status !== "done") throw new Error("The search didn't finish; try again later.");
      show(r);
      if (!box.isConnected) toast(`Free IRs found online: ${(r.packs || []).length} for the ${request.gear || "cab"}.`);
    } catch (e) {
      box.replaceChildren(el("p", { class: "err small" }, e.message),
        el("p", { class: "muted small" }, "The packs listed above were checked by hand and don't need the online search."));
      go.disabled = false;
      go.textContent = "Try the online search again";
    }
  });
  return [go, box];
}

function renderToneIrs(res) {
  $("r-irs-card").hidden = !res || !res.words;
  if (!res || !res.words) return;
  $("r-irs-head").textContent = `The tone wants a ${res.words}.` + (res.want.chosen ? ` The recipe names the IR '${res.want.chosen}'.` : "");
  const w = res.want || {};
  $("r-irs").replaceChildren(...irPicks(res, "No IR pack in the list captures this kind of cab yet; the device's own cab model is used."),
    ...onlineIrs({ gear: w.gear || res.words, family: w.family, group: w.group, size: w.size }));
  $("r-irs-how").textContent = res.how || "";
  // The Zoom can't load IRs: keep the packs out of the way unless the player has an IR loader.
  const zoom = Boolean(make.result && make.result.zoom);
  $("r-irs-fold").open = !zoom;
  $("r-irs-sum").textContent = zoom ? "Using an IR loader pedal after the Zoom? IR packs for this cab" : "IR packs that capture this cab";
}

async function irFindInit() {
  try {
    const { cabs } = await api("/api/ir/cabs");
    // Start on the cab picked last time, or a common one (not the first in the list, a tiny 1x6).
    const want = localStorage.getItem("irf-cab") || "Black Twin 2x12";
    const pick = cabs.some((c) => c.name === want) ? want : (cabs.find((c) => /2x12|4x12/.test(c.name)) || cabs[0] || {}).name;
    $("irf-cab").replaceChildren(...cabs.map((c) => el("option", { value: c.name, selected: c.name === pick },
      c.based_on ? `${c.name} (${c.based_on})` : c.name)));
  } catch (e) {
    $("irf-head").textContent = e.message;
  }
}

async function irFind(ev) {
  ev.preventDefault();
  try {
    const res = await api("/api/ir/suggest", { cab: $("irf-cab").value });
    localStorage.setItem("irf-cab", $("irf-cab").value);
    $("irf-result").hidden = false;
    $("ir-empty").hidden = true;
    $("irf-head").textContent = `IR packs for a ${res.words}:`;
    $("irf-list").replaceChildren(...irPicks(res, "No IR pack in the list captures this kind of cab yet."),
      ...onlineIrs({ cab: $("irf-cab").value }));
    if (window.innerWidth < 900) $("irf-result").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) {
    toast(e.message, true);
  }
}

// --- translate (#20) ------------------------------------------------------------------
const trans = { source: null, label: "", keepSame: false };   // keepSame: same device, another guitar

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
    if (!g.shown) {
      g.shown = true;                     // once per result, not on every redraw
      const side = (id, p) => ({ name: id === "reference" ? "a medium passive humbucker" : guitarName(id), pickup: p });
      guitarBanner({ from: side(g.from, g.from_pickup), to: side(g.to, g.to_pickup), changes: g.changes, why: g.notes });
    }
  }
}

function setTransSource(source, label) {
  trans.source = source;
  trans.label = label;
  $("tr-source").replaceChildren(el("span", { class: "ok-mark", "aria-hidden": "true" }, "✓"), ` Patch loaded: ${label} `,
    el("button", { type: "button", class: "link", onclick: () => {
      trans.source = null;
      $("tr-source").textContent = "No patch yet.";
      $("tr-go").disabled = true;
      renderSourceLoaded();
    } }, "Change"));
  renderSourceLoaded();
  $("tr-source").classList.remove("muted");
  $("tr-go").disabled = false;
  showFirmware();
}

async function transFile(file) {
  if (!file) return;
  if (file.size > PATCH_MAX) return toast("That file is too big to be a patch.", true);
  try {
    const kind = /\.prst$/i.test(file.name) ? "ampero" : /\.pgp$/i.test(file.name) ? "podgo" : /\.hlx$/i.test(file.name) ? "helix" : "zoom";
    if (!$("tr-src-dev").value.startsWith(kind)) {
      $("tr-src-dev").value = kind === "zoom" ? "zoom-g1x-on" : kind;
      $("tr-src-dev").dispatchEvent(new Event("change"));
    }
    if (/\.prst$/i.test(file.name)) {
      const b64 = toBase64(await file.arrayBuffer());
      await api("/api/describe", { file: b64, firmware: state.firmware });   // a broken file is caught now, not at Translate
      setTransSource({ prst: b64 }, `${file.name} (Ampero, firmware ${state.firmware})`);
    } else if (/\.pgp$/i.test(file.name)) {
      setTransSource({ pgp: toBase64(await file.arrayBuffer()) }, `${file.name} (POD Go)`);
    } else if (/\.hlx$/i.test(file.name)) {
      setTransSource({ hlx: toBase64(await file.arrayBuffer()) }, `${file.name} (Helix)`);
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
        $("tr-from-p").dispatchEvent(new Event("change"));
      }
    }
  } catch (e) {
    toast(e.message, true);
  }
}

// Step 1 of Translate: which processor the patch is on now, and how to get it from there.
// Only the Zoom can be read straight off the pedal (standard USB MIDI); the Ampero and POD Go
// talk only to their own editor apps, so for them the panel walks through exporting the file.
const SOURCE_STEPS = {
  ampero: { ext: ".prst", steps: [
    "Connect the Ampero to the computer with USB and open Hotone's Ampero Editor.",
    "Select the patch, then export it: you get a .prst file.",
    "Choose that file below, or drop it on this box." ],
    why: "The Ampero only talks to its own editor app, so a browser can't read it directly." },
  podgo: { ext: ".pgp", steps: [
    "Connect the POD Go with USB and open Line 6 POD Go Edit.",
    "Select the preset, then export it: you get a .pgp file.",
    "Choose that file below, or drop it on this box." ],
    why: "The POD Go only talks to POD Go Edit, so a browser can't read it directly." },
  helix: { ext: ".hlx", steps: [
    "In HX Edit (Helix Floor, LT, Rack, HX Stomp) or the Helix Native plugin, select the preset.",
    "Export it (Preset menu → Export, or drag it out of the list): you get a .hlx file.",
    "Choose that file below, or drop it on this box. Presets from the Line 6 site or friends work too." ],
    why: "The site reads Helix presets but can't write them: it puts the tone on your Ampero, Zoom or POD Go. Helix models the POD Go doesn't have are listed as unread." },
  zoom: { ext: ".zoom.json", steps: [
    "Connect the pedal to this computer with a USB cable and switch it on.",
    "Close Zoom Guitar Lab if it's open (only one app can use the pedal).",
    "Select the patch on the pedal, then press Read from the pedal." ],
    why: "" },
};

function renderSourcePanel() {
  const id = $("tr-src-dev").value;
  const dev = make.devices.find((d) => d.id === id) || {};
  const kind = id.startsWith("zoom") ? "zoom" : id;
  const info = SOURCE_STEPS[kind];
  const pickBtn = el("button", { type: "button", class: kind === "zoom" ? "" : "primary", onclick: () => $("tr-file").click() },
    kind === "zoom" ? "Or choose a .zoom.json file" : `Choose the ${info.ext} file`);
  const actions = el("div", { class: "result-actions" });
  if (kind === "zoom") {
    const read = el("button", { type: "button", id: "tr-read", class: "primary", onclick: transRead }, `Read from the ${dev.name || "pedal"}`);
    if (!ZoomMidi.available()) { read.disabled = true; read.title = ZoomMidi.unavailableReason(); }
    actions.append(read);
  }
  actions.append(pickBtn);
  $("tr-src-panel").replaceChildren(
    el("ol", { class: "src-steps" }, ...info.steps.map((t) => el("li", {}, t))),
    actions,
    info.why ? el("p", { class: "hint" }, info.why) : "",
    kind === "zoom" && !ZoomMidi.available() ? el("p", { class: "hint" }, ZoomMidi.unavailableReason()) : "");
  $("tr-file").accept = kind === "zoom" ? ".json" : info.ext;
  localStorage.setItem("trSource", id);
  // Translating to the device it's already on only makes sense to move it to another guitar.
  if (trans.keepSame) {
    if ($("tr-device").value !== id) { $("tr-device").value = id; $("tr-device").dispatchEvent(new Event("change")); }
  } else if ($("tr-device").value === id) {
    const other = [...$("tr-device").options].find((o) => !o.disabled && o.value !== id && o.value === $("device").value)
      || [...$("tr-device").options].find((o) => !o.disabled && o.value !== id && !(o.value.startsWith("zoom") && id.startsWith("zoom")));
    if (other) { $("tr-device").value = other.value; $("tr-device").dispatchEvent(new Event("change")); }
  }
  renderSourceLoaded();
}

// Once a patch is loaded, step 1 shrinks to a line saying which one, with a way to change it.
function renderSourceLoaded() {
  const loaded = Boolean(trans.source);
  $("tr-src-panel").classList.toggle("done", loaded);
  $("tr-source").classList.toggle("ok-line", loaded);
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
    setTransSource({ zoom: patch }, `'${patch.name}' read from the ${ZoomMidi.modelName()}`
      + (unknown.length ? ` (${unknown.length} effect${unknown.length > 1 ? "s" : ""} not recognised)` : ""));
  } catch (e) {
    $("tr-source").textContent = e.message;
    toast(e.message, true);
  }
}

function guitarPickups(gid, sel, first, hint) {
  const g = make.guitars.find((x) => x.id === gid);
  sel.replaceChildren(el("option", { value: "", "data-hint": hint }, first), ...(g ? g.positions.map((p) => el("option", { value: p }, p)) : []));
  sel.disabled = !g;
}

function fillTransGuitars() {
  const opts = (first) => [el("option", { value: "" }, first), ...make.guitars.map((g) => el("option", { value: g.id }, g.name))];
  $("tr-from-g").replaceChildren(...opts("Don't know (medium humbucker)"));
  $("tr-to-g").replaceChildren(...opts("Same guitar: no change"));
  const updFrom = () => guitarPickups($("tr-from-g").value, $("tr-from-p"), "Not sure",
    "Not sure which pickup the patch was made on: Translate assumes the one the patch suits. Pick one if you know.");
  const updTo = () => guitarPickups($("tr-to-g").value, $("tr-to-p"), "Same as before",
    "Plays on the same pickup position as the original. Pick one to move the patch to another pickup.");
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
  showFirmware();
}

async function translatePatch(ev) {
  ev.preventDefault();
  if (!trans.source) return toast("Choose a patch first.", true);
  const sameGuitar = !$("tr-to-g").value || ($("tr-to-g").value === $("tr-from-g").value && $("tr-to-p").value === $("tr-from-p").value);
  if ($("tr-src-dev").value === $("tr-device").value && sameGuitar && !$("tr-fix").value.trim())
    return toast("That's the same device and the same guitar, so there's nothing to translate: pick another device under 2, a guitar under 'Play it on', or type a quick fix.", true);
  const go = $("tr-go");
  go.disabled = true;
  go.textContent = "Translating…";
  try {
    const r = await api("/api/translate", { source: trans.source, device: $("tr-device").value, firmware: state.firmware,
      zoom_out: $("tr-device").value.startsWith("zoom") ? $("tr-zoom-out").value : null,
      name: $("tr-name").value.trim() || null, fix: $("tr-fix").value.trim() || null,
      from_guitar: $("tr-from-g").value ? { profile: $("tr-from-g").value, pickup: $("tr-from-p").value || null } : null,
      to_guitar: $("tr-to-g").value ? { profile: $("tr-to-g").value, pickup: $("tr-to-p").value || null } : null });
    make.result = r;
    $("tr-out").append($("make-result"));
    renderResult();
  } catch (e) {
    toast(e.message, true);
  } finally {
    go.disabled = false;
    go.textContent = "Translate";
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
  picturesInit();   // icons, theme picker, drawings: work even if the server can't be reached
  $("amp-probe-go").addEventListener("click", amperoProbe);
  try {
    const meta = await api("/api/meta");
    $("firmware").replaceChildren(...meta.firmwares.map((f) => el("option", { value: f, selected: f === "4.0" }, f)));
    $("device").replaceChildren(...meta.devices.map((d) =>
      el("option", { value: d.id, disabled: !d.ready }, d.ready ? d.name : `${d.name} (${d.note})`)));
    make.guitars = meta.guitars;
    make.devices = meta.devices;
    make.sources = meta.sources || [];
    const dsaved = localStorage.getItem("device");
    if (dsaved && meta.devices.some((d) => d.id === dsaved && d.ready)) $("device").value = dsaved;
    deviceChanged();
    make.claude = meta.claude;
    const saved = localStorage.getItem("guitar");
    $("guitar").replaceChildren(...meta.guitars.map((g) => el("option", { value: g.id, selected: g.id === saved }, g.name)));
    fillPickups();
    $("claude-status").textContent = !meta.claude
      ? "Needs Claude: an API key, or Claude Code installed on the computer running this site. Saved tones work without it."
      : "Claude designs the tone from your words or a YouTube link, then it's built for your guitar. Name songs, artists or how it should feel."
        + (meta.claude_via === "claude-code" ? " Uses Claude Code on this computer (your Claude login, no API credit); takes about a minute." : "");
    $("claude-status").classList.toggle("status-warn", !meta.claude);
    make.tones = (await api("/api/tones")).tones;
    renderToneChips();
    renderTones();
    deviceCards($("dev-cards"), $("device"));
    $("guitar").addEventListener("change", fillPickups);
    make.drawGuitar = guitarPicker($("gtr-pick"), $("guitar"), $("pickup"));
    // Grouped chips (Tone, Feel, Gain, Space, Volume). A click adds the words to the box, so
    // several can be combined: "too clinky, too much reverb".
    const addFix = (words) => {
      const box = $("fix"), now = box.value.trim();
      box.value = !now || now === words ? words : now.toLowerCase().includes(words) ? now : `${now}, ${words}`;
      box.focus();
    };
    const groups = meta.fix_groups || [...new Set(meta.fixes.map((f) => f.group))];
    $("chips").replaceChildren(...groups.map((g) => el("div", { class: "chip-group" },
      el("span", { class: "chip-group-label" }, g),
      el("div", { class: "chip-row" }, meta.fixes.filter((f) => (f.group || "Tone") === g).map((f) =>
        el("button", { type: "button", class: "chip", title: f.what, onclick: () => addFix(f.example) }, f.example))))));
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
    if ($("tempo").value.trim() === "") return render();   // cleared the box: keep the tempo it had
    const v = Number($("tempo").value);
    if (!Number.isFinite(v) || v < 40 || v > 250) { toast("Tempo must be 40–250 BPM.", true); return render(); }
    edit({ bpm: v });
  });
  $("fix-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const text = $("fix").value.trim();
    if (!text) { toast("Type what sounds wrong first, e.g. \"a bit harsh\", or click one of the suggestions.", true); $("fix").focus(); return; }
    edit({ fix: text }, `fix: ${text}`, `Quick fix: ${text}`).then((ok) => { if (ok) $("fix").value = ""; });
  });
  $("undo").addEventListener("click", () => {
    const prev = state.history.pop();
    if (!prev) return;
    state.current = prev.file;
    state.breakdown = prev.breakdown;
    if (prev.flags) state.flags = prev.flags;
    $("log").append(el("li", { class: "muted" }, "Undid the last change."));
    state.unsaved.push("Undid a change.");
    render();
  });
  $("reset").addEventListener("click", async () => {
    if (!confirm("Throw away all your changes and go back to the patch as it was when you opened it? (Undo can still bring them back.)")) return;
    state.history.push({ file: state.current, breakdown: state.breakdown });
    state.current = state.original;
    state.breakdown = await api("/api/describe", { file: state.original, firmware: state.firmware });
    $("log").append(el("li", { class: "muted" }, "Back to the original file."));
    state.unsaved.push("Went back to the original file.");
    render();
  });
  $("download").addEventListener("click", download);

  $("device").addEventListener("change", deviceChanged);
  $("tr-device").replaceChildren(...[...$("device").options].map((o) => o.cloneNode(true)));
  $("tr-zoom-out").replaceChildren(...[...$("zoom-out").options].map((o) => o.cloneNode(true)));
  $("tr-device").value = $("device").value.startsWith("zoom") ? "ampero" : "zoom-g1x-on";
  $("tr-src-dev").replaceChildren(...[...$("device").options].filter((o) => !o.disabled).map((o) => o.cloneNode(true)),
    ...(make.sources || []).map((s) => el("option", { value: s.id }, s.name)));
  const srcSaved = localStorage.getItem("trSource");
  $("tr-src-dev").value = [...$("tr-src-dev").options].some((o) => o.value === srcSaved) ? srcSaved : $("device").value;
  $("tr-src-dev").addEventListener("change", renderSourcePanel);
  deviceCards($("tr-src-cards"), $("tr-src-dev"), { drag: false });
  renderSourcePanel();
  const srcPanel = $("tr-src-panel");
  for (const t of ["dragenter", "dragover"]) srcPanel.addEventListener(t, (ev) => {
    if (hasType(ev, "Files")) { ev.preventDefault(); srcPanel.classList.add("over"); } });
  for (const t of ["dragleave", "drop"]) srcPanel.addEventListener(t, () => srcPanel.classList.remove("over"));
  srcPanel.addEventListener("drop", (ev) => {
    if (!ev.dataTransfer.files.length) return;
    ev.preventDefault();
    ev.stopPropagation();
    transFile(ev.dataTransfer.files[0]);
  });
  transDeviceChanged();
  fillTransGuitars();
  if (make.guitars.length) {
    deviceCards($("tr-dev-cards"), $("tr-device"));
    $("tr-dev-cards").addEventListener("click", () => { trans.keepSame = false; }, true);
    guitarPicker($("tr-from-pick"), $("tr-from-g"), $("tr-from-p"));
    trans.drawTo = guitarPicker($("tr-to-pick"), $("tr-to-g"), $("tr-to-p"));
  }
  // Drag a device card onto a finished patch: the same tone, remade for that device.
  remakeDrop($("make-out"), $("device"), () => Boolean(make.result && !make.result.translated), () => $("make-form").requestSubmit());
  remakeDrop($("tr-out"), $("tr-device"), () => Boolean(trans.source), () => $("tr-form").requestSubmit());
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
  $("ir-dev").replaceChildren(...[...$("device").options].filter((o) => !o.disabled).map((o) => o.cloneNode(true)));
  const irSaved = localStorage.getItem("irDevice");
  $("ir-dev").value = [...$("ir-dev").options].some((o) => o.value === irSaved) ? irSaved : $("device").value;
  $("ir-dev").addEventListener("change", irDeviceChanged);
  deviceCards($("ir-dev-cards"), $("ir-dev"), { drag: false });
  irDeviceChanged();
  $("ir-zip").addEventListener("click", () => saveBlob(new Blob([fromBase64(irs.result.zip)], { type: "application/zip" }), "ampero-irs.zip"));
  $("tr-device").addEventListener("change", transDeviceChanged);
  $("tr-file").addEventListener("change", (ev) => { transFile(ev.target.files[0]); ev.target.value = ""; });
  $("tr-form").addEventListener("submit", translatePatch);
  $("to-translate").addEventListener("click", () => editorToTranslate());
  fillMemories();
  // The pedal can be unplugged at any time: keep the Zoom buttons and status honest.
  ZoomMidi.onChange((on) => {
    $("z-send").disabled = $("z-store").disabled = !on;
    $("z-connect").textContent = on ? "Reconnect" : "Connect pedal";
    if (!on && make.result && make.result.zoom) $("z-status").textContent = "Pedal disconnected. Plug it in and press Connect.";
  });
  if (!ZoomMidi.available()) {
    $("z-connect").disabled = true;
    $("z-connect").title = ZoomMidi.unavailableReason();
  }
  $("z-connect").addEventListener("click", zoomConnect);
  $("z-send").addEventListener("click", () => zoomSend(false));
  $("z-store").addEventListener("click", () => zoomSend(true));
  $("z-json").addEventListener("click", () => saveBlob(new Blob([JSON.stringify({ patch: make.result.zoom, report: make.result.report,
    recipe: make.result.recipe, tempo: (make.result.recipe.tempo || {}).bpm }, null, 1)], { type: "application/json" }), `${safeName(make.result.name)}.zoom.json`));
  $("tone-filter").addEventListener("input", renderTones);
  for (const r of document.querySelectorAll('input[name="src"]')) r.addEventListener("change", setSource);
  $("make-form").addEventListener("submit", makePatch);
  $("r-download").addEventListener("click", () => savePatch(make.result.file, make.result.name));
  $("r-recipe").addEventListener("click", () => saveBlob(
    new Blob([JSON.stringify(make.result.recipe, null, 1)], { type: "application/json" }), `${safeName(make.result.name)}.json`));
  $("pg-download").addEventListener("click", () => savePatch(make.result.pgp, make.result.name, "pgp"));
  $("pg-recipe").addEventListener("click", () => $("r-recipe").click());
  $("r-edit").addEventListener("click", () => openPatch(make.result.file, `${make.result.name}.prst`, make.result.breakdown,
                                                         make.result.saved || null, resultFlags(make.result), resultOrigin(make.result),
                                                         resultGuitar(make.result)));
  const openResult = async (b64, ext) => {
    try {
      const breakdown = await api("/api/describe", { file: b64, firmware: state.firmware });
      openPatch(b64, `${make.result.name}.${ext}`, breakdown, null, resultFlags(make.result), resultOrigin(make.result),
                resultGuitar(make.result));
    } catch (e) {
      toast(e.message, true);
    }
  };
  $("pg-edit").addEventListener("click", () => openResult(make.result.pgp, "pgp"));
  $("z-edit").addEventListener("click", () => openResult(resultFile(make.result), "zoom.json"));
  $("ed-send").addEventListener("click", editorSend);
  for (const id of ["r-save", "z-save", "pg-save"]) $(id).addEventListener("click", saveFromMake);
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
    loadLibrary();
  });
  $("lib-filter").addEventListener("input", () => { renderLibFilters(); renderLibList(); });
  $("lib-guitar").addEventListener("change", () => { renderLibFilters(); renderLibList(); });
  $("lib-sort").addEventListener("change", renderLibList);
  renderStart();
  window.addEventListener("hashchange", route);
  // Reloading or closing the tab mid-edit would lose the changes without a word: let the browser ask.
  window.addEventListener("beforeunload", (ev) => { if (editsAtRisk()) { ev.preventDefault(); ev.returnValue = ""; } });
  route();
}

init();
