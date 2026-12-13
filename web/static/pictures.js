"use strict";
// Pictures on the page (#26-#29): device cards, the guitar and pickup picker, the pedalboard
// editor (drag to reorder, drag in from the tray, drag to the bin) and the result boards
// (before -> after for translations). Every drag has a click or keyboard alternative, so touch
// screens and keyboards can do the same things.
// Uses app.js helpers ($, el, toast, state, edit, render, focusBlock, make) at call time.

const DRAG = { slot: "text/x-slot", fam: "text/x-fam", model: "text/x-model", device: "text/x-device", guitar: "text/x-guitar" };
const hasType = (ev, t) => [...(ev.dataTransfer?.types || [])].includes(t);
// A drawing inside a button or card that already says what it is: hidden from screen readers.
const deco = (s) => { const e = Art.el(s); e.removeAttribute("role"); e.removeAttribute("aria-label"); e.setAttribute("aria-hidden", "true");
  for (const t of e.querySelectorAll("title")) t.remove(); return e; };
const nice = (p) => p.split("+").map((w) => w[0].toUpperCase() + w.slice(1)).join(" + ");
const shortGuitar = (name) => name.replace(/\s*\(.*\)$/, "").replace(/ with .*$/, "").replace(/^(Squier|Jackson MIJ) /, "");

function fillIcons(root = document) {
  for (const n of root.querySelectorAll("[data-icon]:empty")) n.append(Art.el(Art.icon(n.dataset.icon)));
}

// --- device cards: click one, or drag it onto a finished patch to remake the tone there ----------
function deviceCards(root, select, { drag = true } = {}) {
  const choose = (v) => {
    if (select.value === v) return;
    select.value = v;
    select.dispatchEvent(new Event("change"));
  };
  function draw() {
    root.replaceChildren(...[...select.options].map((o) => {
      const card = el("button", {
        type: "button", class: "dev-card", "aria-pressed": String(o.value === select.value), disabled: o.disabled,
        draggable: o.disabled || !drag ? null : "true",
        title: o.disabled ? o.textContent : drag ? `${o.textContent}: click to pick, or drag onto a finished patch` : o.textContent,
        onclick: () => choose(o.value),
      });
      card.append(deco(Art.device(o.value, { title: o.textContent })), el("span", {}, o.textContent));
      card.addEventListener("dragstart", (ev) => { ev.dataTransfer.setData(DRAG.device, o.value); ev.dataTransfer.effectAllowed = "copy"; });
      return card;
    }));
  }
  select.addEventListener("change", draw);
  draw();
  return draw;
}

// A finished patch accepts a device card: the same tone, remade for that device.
function remakeDrop(target, select, canRemake, submit) {
  target.addEventListener("dragover", (ev) => {
    if (hasType(ev, DRAG.device) && canRemake()) { ev.preventDefault(); target.classList.add("over"); }
  });
  target.addEventListener("dragleave", () => target.classList.remove("over"));
  target.addEventListener("drop", (ev) => {
    target.classList.remove("over");
    const v = ev.dataTransfer.getData(DRAG.device);
    if (!v || !canRemake()) return;
    ev.preventDefault();
    ev.stopPropagation();
    select.value = v;
    select.dispatchEvent(new Event("change"));
    submit();
  });
}

// --- guitar and pickup picker ---------------------------------------------------------------------
// Drives two existing <select>s (guitar, pickup), so the rest of the page keeps working with them.
function guitarPicker(root, gSel, pSel) {
  const thumbs = el("div", { class: "gtr-thumbs", role: "group", "aria-label": "Guitars" });
  const stage = el("div", { class: "gtr-stage", "aria-live": "polite" });
  root.replaceChildren(thumbs, stage);
  const pickG = (id) => {
    if (gSel.value === id) return;
    pSel.dataset.autoPicked = "";
    gSel.value = id;
    gSel.dispatchEvent(new Event("change"));
  };
  const pickP = (v) => {
    pSel.dataset.autoPicked = "";
    if (pSel.value !== v) {
      pSel.value = v;
      pSel.dispatchEvent(new Event("change"));
    }
    draw();
  };

  function draw() {
    thumbs.replaceChildren(...[...gSel.options].map((o) => {
      const g = make.guitars.find((x) => x.id === o.value);
      const t = el("button", { type: "button", class: "gtr-thumb", "aria-pressed": String(o.value === gSel.value), draggable: "true",
                               title: `${o.textContent}: click, or drag it onto the stage`, onclick: () => pickG(o.value) });
      t.append(g ? deco(Art.guitar(g)) : el("div", { class: "none-art", "aria-hidden": "true" }, "?"), el("span", {}, g ? shortGuitar(g.name) : o.textContent));
      t.addEventListener("dragstart", (ev) => { ev.dataTransfer.setData(DRAG.guitar, o.value || "-"); ev.dataTransfer.effectAllowed = "copy"; });
      return t;
    }));
    const g = make.guitars.find((x) => x.id === gSel.value);
    if (!g) {
      stage.replaceChildren(el("div", { class: "empty-note" }, gSel.selectedOptions[0]?.textContent || "Pick a guitar",
        el("br"), el("span", { class: "small" }, "Drag a guitar here or click one above.")));
      return;
    }
    const positions = [...pSel.options].map((o) => o.value).filter(Boolean);
    const auto = [...pSel.options].find((o) => !o.value);
    const cur = pSel.value;
    // Auto, after a patch was made: show which position the tone chose.
    const picked = !cur && positions.includes(pSel.dataset.autoPicked || "") ? pSel.dataset.autoPicked : "";
    const art = Art.el(Art.guitar(g, (cur || picked).split("+").filter(Boolean)));
    if (picked) art.classList.add("auto-picked");
    for (const pk of art.querySelectorAll(".pk")) {
      pk.addEventListener("click", () => {
        const p = pk.dataset.pickup;
        if (positions.includes(p)) pickP(p);
        else toast(`The ${p} pickup on its own isn't a switch position on this guitar.`, true);
      });
    }
    stage.replaceChildren(el("div", { class: "gtr-name" }, g.name), art,
      pickupSwitch(positions, cur, auto, g.default_pickup, pickP, picked),
      el("div", { class: "pick-note" }, cur ? `${nice(cur)}: ${cur.split("+").map((p) => g.pickups[p]).filter(Boolean).join(" + ")}`
        : picked ? `Auto picked ${nice(picked)} for this tone. Click a position to choose another.`
        : auto ? (auto.dataset.hint || auto.textContent) : ""));
  }

  stage.addEventListener("dragover", (ev) => { if (hasType(ev, DRAG.guitar)) { ev.preventDefault(); stage.classList.add("over"); } });
  stage.addEventListener("dragleave", () => stage.classList.remove("over"));
  stage.addEventListener("drop", (ev) => {
    stage.classList.remove("over");
    const v = ev.dataTransfer.getData(DRAG.guitar);
    if (!v) return;
    ev.preventDefault();
    pickG(v === "-" ? "" : v);
  });
  gSel.addEventListener("change", draw);
  pSel.addEventListener("change", draw);
  draw();
  return draw;
}

// A pickup selector switch: notches you click, and a lever you drag (or move with the arrow keys).
function pickupSwitch(positions, cur, auto, fallback, pick, picked = "") {
  const wrap = el("div", { class: "pswitch" });
  if (!positions.length) return wrap;
  const track = el("div", { class: "track" }, el("div", { class: "rail" }));
  const n = positions.length;
  const left = (i) => (n === 1 ? 50 : 6 + (i * 88) / (n - 1));
  positions.forEach((p, i) => {
    // Five-way switches: short names for the in-between positions, so the labels don't collide.
    const SHORT = { bridge: "Br", middle: "Mid", neck: "Nk" };
    const label = n >= 4 && p.includes("+") ? p.split("+").map((w) => SHORT[w] || w).join(" + ") : nice(p);
    const notch = el("button", { type: "button", class: "notch" + (p === cur ? " on" : p === picked ? " auto-on" : ""),
                                 title: p === picked ? `${nice(p)} (auto picked)` : nice(p), "aria-label": nice(p),
                                 onclick: () => pick(p) }, label);
    notch.style.left = `${left(i)}%`;
    track.append(notch);
  });
  let idx = Math.max(0, positions.indexOf(cur || fallback));
  // Auto: the lever is a dashed ghost, so no real position looks chosen.
  const lever = el("div", { class: "lever" + (cur ? "" : " ghost"), role: "slider", tabindex: "0", "aria-label": "Pickup selector",
                            "aria-valuemin": "0", "aria-valuemax": String(n - 1), "aria-valuenow": String(idx),
                            "aria-valuetext": cur ? nice(cur) : "auto" }, cur ? "" : "auto");
  lever.style.left = `${left(idx)}%`;
  if (!cur) wrap.classList.add("is-auto");
  lever.addEventListener("keydown", (ev) => {
    const d = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[ev.key];
    if (!d) return;
    ev.preventDefault();
    idx = Math.min(n - 1, Math.max(0, idx + d));
    pick(positions[idx]);
  });
  lever.addEventListener("pointerdown", (ev) => {
    ev.preventDefault();
    lever.setPointerCapture(ev.pointerId);
    lever.classList.add("dragging");
    const box = track.getBoundingClientRect();
    const at = (x) => Math.min(100, Math.max(0, ((x - box.left) / box.width) * 100));
    const move = (e) => { lever.style.left = `${at(e.clientX)}%`; };
    const up = (e) => {
      lever.removeEventListener("pointermove", move);
      lever.classList.remove("dragging");
      const pct = at(e.clientX);
      let best = 0;
      positions.forEach((_, i) => { if (Math.abs(left(i) - pct) < Math.abs(left(best) - pct)) best = i; });
      lever.style.left = `${left(best)}%`;
      pick(positions[best]);
    };
    lever.addEventListener("pointermove", move);
    lever.addEventListener("pointerup", up, { once: true });
    lever.addEventListener("pointercancel", up, { once: true });
  });
  track.append(lever);
  wrap.append(track);
  if (auto) {
    // A real toggle: on = auto, off = a definite position (the guitar's usual one to start with).
    wrap.append(el("button", { type: "button", class: "auto", role: "switch", "aria-checked": String(!cur),
                               title: auto.dataset.hint || auto.textContent,
                               onclick: () => pick(cur ? "" : positions[Math.max(0, positions.indexOf(fallback))]) },
      el("span", { class: "auto-box", "aria-hidden": "true" }), auto.textContent));
  }
  return wrap;
}

// --- the pedalboard editor (#27) ---------------------------------------------------------------------------
const boardUI = { dragSlot: null };

function blockFamily(blk) {
  return Art.family(blk.type, `${blk.role || ""} ${blk.category || ""} ${blk.model || ""}`);
}
function modelFamily(m) {
  return Art.family(m.type, `${m.category || ""} ${m.name}`);
}

// The blocks whose order can change, in signal order: every block on the Ampero and POD Go,
// the used slots on the Zoom (an empty Zoom slot is only "the end of the chain").
function orderable() {
  const b = state.breakdown;
  return b.blocks.filter((x) => b.device !== "zoom" || !x.empty).map((x) => x.slot);
}

function slotNameAt(i) {
  const d = state.breakdown.device;
  return d === "zoom" ? `FX${i + 1}` : d === "podgo" ? `Block ${i + 1}` : null;
}

async function sendOrder(seq) {
  const before = orderable();
  if (seq.join() === before.join()) return;
  const flags = state.flags;
  const ok = await edit({ order: seq }, "Moved a block");
  if (!ok || state.breakdown.device === "ampero") return;
  // Zoom and POD Go name slots by position: the highlight follows its block to the new name.
  const moved = {};
  seq.forEach((old, i) => { if (flags[old]) moved[slotNameAt(i)] = flags[old]; });
  state.flags = moved;
  render();
}

function moveBy(slot, delta) {
  const seq = orderable();
  const i = seq.indexOf(slot), j = i + delta;
  if (i < 0 || j < 0 || j >= seq.length) return;
  [seq[i], seq[j]] = [seq[j], seq[i]];
  sendOrder(seq);
}

function moveTo(slot, target, after) {
  const seq = orderable().filter((s) => s !== slot);
  let k = seq.indexOf(target);
  if (k < 0) k = seq.length; else if (after) k += 1;
  seq.splice(k, 0, slot);
  sendOrder(seq);
}

// Put an effect family into a block: the first model of that family the block offers.
function addFamily(fam, slot = null) {
  const b = state.breakdown;
  const fits = (blk) => blk.models.filter((m) => m.name !== "(none)" && modelFamily(m) === fam);
  let blk = slot ? b.blocks.find((x) => x.slot === slot) : b.blocks.find((x) => x.empty && fits(x).length);
  if (!blk) {
    const any = b.blocks.some((x) => fits(x).length);
    return toast(any ? "No free slot left: drop it onto a pedal to replace that one, or remove a pedal first."
                     : `The ${b.device_name} has no ${Art.look(fam)[2].toLowerCase()} effect.`, true);
  }
  const options = fits(blk);
  if (!options.length) return toast(`${blk.slot} can't take a ${Art.look(fam)[2].toLowerCase()} on the ${b.device_name}.`, true);
  swapModel(blk, options[0].name);
}

// Put a model in a slot. Replacing one of the same kind keeps the knobs both share (gain, EQ,
// level...) so the tone isn't thrown away; Undo takes the whole swap back in one step.
const knobKey = (n) => {
  const k = String(n).toLowerCase().replace(/[^a-z]/g, "");
  const c = ["gain", "drive", "bass", "mid", "treb", "pres", "level", "vol", "tone", "master", "mix", "time", "feedback", "decay", "rate", "depth"]
    .find((x) => k.startsWith(x));
  return c === "drive" ? "gain" : c || k;
};

async function swapModel(blk, name) {
  const before = blk.empty ? null : { model: blk.model, fam: blockFamily(blk), knobs: blk.knobs };
  const start = state.history.length;
  if (!await edit({ slots: { [blk.slot]: { model: name } } }, before ? `Swapped ${before.model} for ${name}` : `Added ${name}`)) return;
  delete state.flags[blk.slot];   // after the edit, so Undo brings the old highlight back too
  render();
  let kept = 0;
  const now = state.breakdown.blocks.find((x) => x.slot === blk.slot);
  if (before && now && blockFamily(now) === before.fam) {
    const knobs = {};
    for (const k of now.knobs) {
      if (!k.editable || k.options || typeof k.value !== "number") continue;
      const old = before.knobs.find((o) => knobKey(o.name) === knobKey(k.name) && !o.options && typeof o.value === "number"
                                       && o.min === k.min && o.max === k.max);
      if (old && old.value !== k.value) knobs[k.index] = old.value;
    }
    kept = Object.keys(knobs).length;
    if (kept && await edit({ slots: { [blk.slot]: { knobs } } }, "Kept the old settings")) {
      if (state.history.length === start + 2) state.history.splice(start + 1, 1);   // one Undo for the whole swap
    }
  }
  const msg = before ? `Swapped ${before.model} for ${name}${kept ? `, keeping ${kept} matching knob${kept > 1 ? "s" : ""}` : ""}.`
    : `Added ${name} in ${blk.slot}.`;
  toast(msg, false, { label: "Undo", run: () => $("undo").click() });
}

// One exact model, from the browser: into the given slot, else a free slot that offers it, else the
// slot that already holds that kind of effect (after asking).
function addModel(name, slot = null) {
  const b = state.breakdown;
  const offers = (blk) => blk.models.some((m) => m.name === name);
  const fam = modelFamily(b.blocks.flatMap((x) => x.models).find((m) => m.name === name) || { name });
  const blk = slot ? b.blocks.find((x) => x.slot === slot && offers(x))
    : b.blocks.find((x) => x.empty && offers(x)) || b.blocks.find((x) => !x.empty && offers(x) && blockFamily(x) === fam)
      || b.blocks.find((x) => offers(x));
  if (!blk) return toast(slot ? `${slot} can't take ${name} on the ${b.device_name}.` : `No slot on the ${b.device_name} takes ${name}.`, true);
  if (blk.model === name) return toast(`${blk.slot} is already ${name}.`);
  swapModel(blk, name);
}

function removeSlot(slot) {
  const blk = state.breakdown.blocks.find((x) => x.slot === slot);
  if (!blk || blk.empty) return;
  if (blk.models.some((m) => m.name === "(none)")) {
    delete state.flags[slot];
    edit({ slots: { [slot]: { model: "(none)" } } }, `Removed ${blk.model}`)
      .then((ok) => ok && toast(`Removed ${blk.model} from ${blk.slot}.`, false, { label: "Undo", run: () => $("undo").click() }));
  } else if (blk.on) {
    toast(`${blk.slot} can't be removed on the ${state.breakdown.device_name}: switched it off instead.`);
    edit({ slots: { [slot]: { on: false } } });
  } else {
    toast(`${blk.slot} is part of the ${state.breakdown.device_name}'s fixed layout and is already off.`);
  }
}

function clearDropMarks() {
  for (const n of document.querySelectorAll(".drop-before, .drop-after, .drop-on")) n.classList.remove("drop-before", "drop-after", "drop-on");
}

function boardPedal(blk) {
  const flag = blk.empty ? null : state.flags[blk.slot];
  const fam = blockFamily(blk);
  const movable = !blk.empty || state.breakdown.device === "podgo";
  const cls = ["pedal-card", fam === "amp" || fam === "cab" ? "wide" : "", blk.on || blk.empty ? "" : "off",
               blk.empty ? "empty-slot" : "", flag ? `flag-${flag.level}` : ""].filter(Boolean).join(" ");
  const card = el("div", { class: cls, "data-slot": blk.slot, draggable: movable ? "true" : null, tabindex: "0", role: "listitem",
                           "aria-label": `${blk.slot}: ${blk.model || "empty"}${blk.empty ? "" : blk.on ? ", on" : ", off"}. Alt+arrow keys move it.`,
                           title: blk.empty ? "Empty: drag an effect here from the tray" : `${blk.model}${blk.based_on ? ` (${blk.based_on})` : ""}. Drag to move, click to see its knobs.` });
  if (blk.empty) card.append(el("div", { class: "ghost-pedal" }, "Drop an effect here"));
  else card.append(Art.el(Art.block(blk, { on: blk.on, flag: flag?.level })));
  card.append(el("div", { class: "pname" }, blk.model || "Empty"), el("div", { class: "pslot" }, blk.slot));
  if (!blk.empty) {
    card.append(el("button", { type: "button", class: "fsw", "aria-label": `Switch ${blk.slot} ${blk.on ? "off" : "on"}`,
                               title: blk.on ? "Footswitch: switch off" : "Footswitch: switch on",
                               onclick: (ev) => { ev.stopPropagation(); edit({ slots: { [blk.slot]: { on: !blk.on } } }); } }));
  }
  if (movable && !blk.empty) {
    card.append(el("div", { class: "moves" },
      el("button", { type: "button", "aria-label": `Move ${blk.slot} earlier`, title: "Earlier in the chain", onclick: (ev) => { ev.stopPropagation(); moveBy(blk.slot, -1); } }, "◀"),
      el("button", { type: "button", "aria-label": `Move ${blk.slot} later`, title: "Later in the chain", onclick: (ev) => { ev.stopPropagation(); moveBy(blk.slot, 1); } }, "▶")));
  }
  card.addEventListener("click", () => { if (!blk.empty) focusBlock(blk.slot); });
  card.addEventListener("keydown", (ev) => {
    if (ev.target !== card) return;
    if (ev.key === "Enter" && !blk.empty) focusBlock(blk.slot);
    else if (ev.altKey && (ev.key === "ArrowLeft" || ev.key === "ArrowRight") && movable) { ev.preventDefault(); moveBy(blk.slot, ev.key === "ArrowLeft" ? -1 : 1); }
    else if ((ev.key === "Delete" || ev.key === "Backspace") && !blk.empty) removeSlot(blk.slot);
  });
  card.addEventListener("dragstart", (ev) => {
    if (!movable) return ev.preventDefault();
    boardUI.dragSlot = blk.slot;
    ev.dataTransfer.setData(DRAG.slot, blk.slot);
    ev.dataTransfer.effectAllowed = "move";
    card.classList.add("dragging");
  });
  card.addEventListener("dragend", () => { card.classList.remove("dragging"); boardUI.dragSlot = null; clearDropMarks(); });
  card.addEventListener("dragover", (ev) => {
    if (hasType(ev, DRAG.fam) || hasType(ev, DRAG.model)) {
      ev.preventDefault();
      clearDropMarks();
      card.classList.add("drop-on");
    } else if (hasType(ev, DRAG.slot) && boardUI.dragSlot !== blk.slot) {
      ev.preventDefault();
      clearDropMarks();
      const r = card.getBoundingClientRect();
      card.classList.add(ev.clientX > r.left + r.width / 2 ? "drop-after" : "drop-before");
    }
  });
  card.addEventListener("drop", (ev) => {
    ev.stopPropagation();
    const after = card.classList.contains("drop-after");
    clearDropMarks();
    const fam = ev.dataTransfer.getData(DRAG.fam);
    const model = ev.dataTransfer.getData(DRAG.model);
    const slot = ev.dataTransfer.getData(DRAG.slot);
    if (model) { ev.preventDefault(); addModel(model, blk.slot); }
    else if (fam) { ev.preventDefault(); addFamily(fam, blk.slot); }
    else if (slot && slot !== blk.slot) {
      ev.preventDefault();
      if (blk.empty && state.breakdown.device === "zoom") moveTo(slot, null, true);   // an empty Zoom slot: to the end
      else moveTo(slot, blk.slot, after);
    }
  });
  return card;
}

function renderBoard() {
  const b = state.breakdown;
  $("board").replaceChildren(...b.blocks.map(boardPedal));
  $("board").setAttribute("role", "list");
  const touch = matchMedia("(pointer: coarse)").matches;   // phones and tablets: dragging doesn't work there
  $("board-hint").textContent = touch
    ? "· tap a pedal for its knobs, ◀ ▶ to move it, its footswitch to switch it on/off; tap an effect in the tray or browser to add it"
    : b.device === "ampero"
      ? "· drag to reorder, click a footswitch to switch on/off, drag an effect from the tray or browser onto a block to swap it"
      : "· drag to reorder, click a footswitch to switch on/off, drag effects in from the tray or browser, drag a pedal to Remove";
  renderTray();
}

// Effect families in the order a rig runs them (and Guitar Rig's browser lists them).
const FAMILY_GROUPS = [
  ["Dynamics", ["comp", "gate"]],
  ["Drive", ["boost", "drive", "dist", "fuzz"]],
  ["Filter & wah", ["wah", "filter", "acoustic"]],
  ["Amp & cab", ["amp", "cab", "ir"]],
  ["Modulation", ["chorus", "flanger", "phaser", "tremolo", "rotary"]],
  ["Pitch & synth", ["pitch", "synth"]],
  ["Delay & reverb", ["delay", "reverb"]],
  ["EQ & utility", ["eq", "volume", "loop"]],
];
const famRank = (f) => { const i = FAMILY_GROUPS.findIndex(([, fs]) => fs.includes(f)); return i < 0 ? 99 : i; };

function renderTray() {
  const b = state.breakdown;
  const fams = new Set();
  for (const blk of b.blocks) {
    if (b.device !== "ampero" && !blk.empty && !blk.models.some((m) => m.name === "(none)")) continue;   // fixed blocks: swap in their own card
    for (const m of blk.models) if (m.name !== "(none)") fams.add(modelFamily(m));
  }
  const groups = FAMILY_GROUPS.map(([label, fs]) => [label, fs.filter((f) => fams.has(f))]).filter(([, fs]) => fs.length);
  $("tray").replaceChildren(...(groups.length ? groups.map(([label, fs]) => el("div", { class: "tray-group", role: "group", "aria-label": label },
    el("div", { class: "tray-label" }, label),
    el("div", { class: "tray-items" }, ...fs.map((f) => {
      const [, , word] = Art.look(f);
      const t = el("button", { type: "button", class: "tray-item", draggable: "true", title: `${word}: drag onto the board (or click to add it to a free slot)`,
                               onclick: () => addFamily(f) });
      t.append(deco(f === "amp" ? Art.amp("Amp") : f === "cab" ? Art.cab("2x12") : Art.pedal(f, { title: word })), el("span", {}, word));
      t.addEventListener("dragstart", (ev) => { ev.dataTransfer.setData(DRAG.fam, f); ev.dataTransfer.effectAllowed = "copy"; });
      return t;
    }))))
    : [el("span", { class: "tray-empty" }, "No effects to add on this device.")]));
  renderBrowser();
}

// The browser (like Guitar Rig's): every model the device has, grouped by the categories in its
// manual, in signal-chain order. Click one to add it, or drag it onto a pedal or the board.
const browserUI = { q: "", open: new Set() };
const catArt = (models) => {
  const f = models.map((m) => m.fam).sort((x, y) => models.filter((m) => m.fam === y).length - models.filter((m) => m.fam === x).length)[0];
  return f === "amp" ? Art.amp("Amp") : f === "cab" ? Art.cab("1x12") : Art.pedal(f);
};
const dot = (fam) => { const d = el("span", { class: "browser-dot" }); d.style.background = Art.look(fam)[0]; return d; };

// A model's picture for the Browser, kept: the list is redrawn on every keystroke in its search.
const thumbCache = new Map();
function thumbArt(m) {
  if (!thumbCache.has(m.name)) {
    thumbCache.set(m.name, Art.block({ type: m.type, category: m.category, model: m.name, based_on: m.based_on }).replace(/role="img" aria-label="[^"]*"/, 'aria-hidden="true"'));
  }
  return thumbCache.get(m.name);
}

function renderBrowser() {
  const b = state.breakdown, box = $("browser");
  if (!box) return;
  const seen = new Map();
  for (const blk of b.blocks) for (const m of blk.models) {
    if (m.name === "(none)" || m.category === "Remove" || seen.has(m.name)) continue;
    seen.set(m.name, { ...m, slotHint: blk.slot, fam: modelFamily(m) });
  }
  const famWord = (f) => Art.look(f)[2];
  const catOf = (m) => {
    let cat = m.category || famWord(m.fam);
    if (cat.length <= 2) cat = cat.toUpperCase();   // "Eq", "Ir" as the files spell them
    if (m.fam === "amp" && !/amp/i.test(cat)) cat = `${cat} amps`;
    if (m.fam === "cab" && !/cab/i.test(cat)) cat = `${cat} cabs`;
    return cat;
  };
  // Grouped like the tray (and Guitar Rig): by kind of effect, in signal-chain order; inside a
  // group, the device manual's own categories as sub-headings.
  const groups = FAMILY_GROUPS.map(([label, fs]) => [label, [...seen.values()].filter((m) => fs.includes(m.fam))]);
  const rest = [...seen.values()].filter((m) => famRank(m.fam) === 99);
  if (rest.length) groups.push(["Other", rest]);
  const q = browserUI.q.trim().toLowerCase();
  const inUse = new Set(b.blocks.filter((x) => !x.empty).map((x) => x.model));
  const list = el("div", { class: "browser-list" });
  let shown = 0;
  for (const [label, models] of groups) {
    const hits = models.filter((m) => !q || `${m.name} ${catOf(m)} ${famWord(m.fam)} ${m.based_on || ""} ${label}`.toLowerCase().includes(q));
    if (!hits.length) continue;
    shown += hits.length;
    const det = el("details", { class: "browser-cat", open: q || browserUI.open.has(label) ? true : null });
    det.addEventListener("toggle", () => { if (!q) det.open ? browserUI.open.add(label) : browserUI.open.delete(label); });
    det.append(el("summary", {}, el("span", { class: "browser-cat-art" }, Art.el(catArt(hits))),
      el("span", { class: "browser-cat-name" }, label), el("span", { class: "browser-n" }, String(hits.length))));
    const cats = [...new Set(hits.map(catOf))];
    for (const cat of cats) {
      if (cats.length > 1) det.append(el("div", { class: "browser-sub" }, cat));
      for (const m of hits.filter((x) => catOf(x) === cat)) {
        const based = m.based_on && m.based_on !== "Line 6 Original" ? m.based_on : "";
        const item = el("button", { type: "button", class: "browser-item" + (inUse.has(m.name) ? " in-use" : ""), draggable: "true",
          title: `${m.name}${based ? `, based on ${based}` : ""} (${cat}): click to add, or drag onto a pedal to swap it`, onclick: () => addModel(m.name) },
          el("span", { class: `browser-thumb${m.fam === "amp" || m.fam === "cab" ? " wide" : ""}`, "data-model": m.name }), el("span", { class: "browser-text" }, el("span", {}, m.name), based ? el("span", { class: "browser-based" }, based) : ""),
          inUse.has(m.name) ? el("span", { class: "browser-tag" }, "in use") : "");
        item.addEventListener("dragstart", (ev) => { ev.dataTransfer.setData(DRAG.model, m.name); ev.dataTransfer.effectAllowed = "copy"; });
        det.append(item);
      }
    }
    // Pictures only for groups that are open: drawing all of a device's models is slow.
    const draw = () => {
      for (const t of det.querySelectorAll(".browser-thumb:empty")) {
        const m = seen.get(t.dataset.model);
        t.append(Art.el(thumbArt(m)));
      }
    };
    if (det.open) draw();
    det.addEventListener("toggle", () => { if (det.open) draw(); });
    list.append(det);
  }
  const search = el("input", { class: "filter", type: "search", placeholder: "Search models…", value: browserUI.q, "aria-label": "Search the device's models" });
  search.addEventListener("input", () => {
    browserUI.q = search.value;
    const pos = search.selectionStart;
    renderBrowser();
    const again = $("browser").querySelector("input");
    again.focus();
    again.setSelectionRange(pos, pos);
  });
  box.replaceChildren(
    el("div", { class: "browser-head" }, el("strong", {}, "Browser"), el("span", { class: "muted small" }, ` · ${seen.size} models on the ${b.device_name}`)),
    search, shown ? list : el("p", { class: "muted small" }, "No model matches."));
}

function boardInit() {
  const board = $("board"), bin = $("bin");
  board.addEventListener("dragover", (ev) => { if (hasType(ev, DRAG.fam) || hasType(ev, DRAG.model) || hasType(ev, DRAG.slot)) ev.preventDefault(); });
  board.addEventListener("drop", (ev) => {
    clearDropMarks();
    const fam = ev.dataTransfer.getData(DRAG.fam), slot = ev.dataTransfer.getData(DRAG.slot), model = ev.dataTransfer.getData(DRAG.model);
    if (model) { ev.preventDefault(); addModel(model); }
    else if (fam) { ev.preventDefault(); addFamily(fam); }
    else if (slot) { ev.preventDefault(); moveTo(slot, null, true); }   // dropped past the last pedal: to the end
  });
  bin.addEventListener("dragover", (ev) => { if (hasType(ev, DRAG.slot)) { ev.preventDefault(); bin.classList.add("over"); } });
  bin.addEventListener("dragleave", () => bin.classList.remove("over"));
  bin.addEventListener("drop", (ev) => {
    bin.classList.remove("over");
    const slot = ev.dataTransfer.getData(DRAG.slot);
    if (slot) { ev.preventDefault(); removeSlot(slot); }
  });
}

// --- result boards (#29): what was made, and for translations what it was before --------------------------
const LINK_COLOURS = { same: "#2e9e5b", close: "#2e9e5b", near: "#d99a1e", other: "#d2452f" };

function miniPedal(b, extra = "") {
  const fam = Art.family(b.type, b.model || "");
  const card = el("div", { class: `pedal-card${fam === "amp" || fam === "cab" ? " wide" : ""}${b.on === false ? " off" : ""}${extra}`,
                           "data-part": b.part || "", title: [b.model, b.based_on].filter(Boolean).join(": ") });
  card.append(Art.el(Art.block({ type: b.type, role: b.role, category: b.category, model: b.model, based_on: b.based_on, knobs: b.knobs },
                              { on: b.on !== false, flag: b.flag })),
    el("div", { class: "pname" }, b.model || "?"), el("div", { class: "pslot" }, b.slot || (b.type || "").replace(/-/g, " ")));
  return card;
}

// A small dial for a setting: a track from 7 to 5 o'clock, lit up to the value, and a pointer.
function miniDial(k) {
  const f = Art.frac(k);
  const NS = "http://www.w3.org/2000/svg";
  const wrap = el("span", { class: "mdial", title: `${k.name}: ${k.display}` });
  if (f !== null) {
    const arc = (a0, a1, r) => {
      const pt = (a) => [12 + r * Math.sin(a * Math.PI / 180), 12 - r * Math.cos(a * Math.PI / 180)];
      const [x0, y0] = pt(a0), [x1, y1] = pt(a1);
      return `M${x0.toFixed(2)} ${y0.toFixed(2)} A${r} ${r} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
    };
    const s = document.createElementNS(NS, "svg");
    s.setAttribute("viewBox", "0 0 24 24");
    s.setAttribute("aria-hidden", "true");
    const add = (tag, attrs) => { const n = document.createElementNS(NS, tag); for (const [a, v] of Object.entries(attrs)) n.setAttribute(a, v); s.append(n); return n; };
    add("path", { d: arc(-135, 135, 10), class: "mdial-track" });
    if (f > 0.005) add("path", { d: arc(-135, Art.angle(f), 10), class: "mdial-val" });
    add("circle", { cx: 12, cy: 12, r: 6.5, class: "mdial-cap" });
    add("line", { x1: 12, y1: 12, x2: 12, y2: 6.6, class: "mdial-ptr", transform: `rotate(${Art.angle(f).toFixed(1)} 12 12)` });
    wrap.append(s);
  }
  wrap.append(el("span", { class: "mdial-text" }, el("span", { class: "mdial-name" }, k.name), el("b", {}, k.display)));
  return wrap;
}

// The settings of every block, the same for every device: drawing, slot, model, and dials.
function renderDial(r, dev) {
  const rows = r.dial || [];
  $("dial-card").hidden = !rows.length;
  $("dial-head").textContent = `Settings on the ${dev}, slot by slot`;
  $("dial").replaceChildren(...rows.map((b) => el("li", { class: `dial-row${b.on ? "" : " off"}` },
    el("div", { class: `dial-art${["amp", "cab"].includes(Art.family(b.type, `${b.role || ""} ${b.model}`)) ? " wide" : ""}` },
      Art.el(Art.block({ type: b.type, role: b.role, category: b.category, model: b.model, based_on: b.based_on, knobs: b.knobs }, { on: b.on }))),
    el("div", { class: "dial-what" },
      el("span", { class: "pick" }, b.slot),
      el("b", {}, b.model), b.on ? "" : el("span", { class: "tag" }, "off at load"),
      b.based_on && !/line 6 original/i.test(b.based_on) ? el("div", { class: "based" }, b.based_on) : ""),
    el("div", { class: "dial-knobs" }, b.knobs.length ? b.knobs.map(miniDial) : el("span", { class: "muted small" }, "No settings to dial.")))));
}

function renderResultBoard(r) {
  const dev = (make.devices.find((d) => d.id === (r.device || "ampero")) || {}).name || "";
  // The drawings show the patch's real knob positions (from the slot-by-slot settings).
  const knobsOf = (b) => ((r.dial || []).find((d) => d.slot === b.slot && d.model === b.model) || {}).knobs;
  const after = r.report.blocks.map((b) => miniPedal({ ...b, flag: b.flag, knobs: knobsOf(b) },
    b.flag ? ` flag-${b.flag}` : ""));
  $("r-after").replaceChildren(...after);
  $("r-after").classList.toggle("dense", after.length > 8);
  const tr = Boolean(r.translated && r.missing);
  $("r-before-wrap").hidden = !tr;
  $("r-after-label").hidden = !tr;
  $("r-links").replaceChildren();
  if (!tr) {
    $("r-board-head").textContent = `The signal chain on the ${dev}`;
    $("r-board-note").textContent = r.report.blocks.some((b) => b.flag) ? "Dashed outlines: no exact match on this device (see What was chosen)." : "";
    return;
  }
  const srcDev = ([...make.devices, ...(make.sources || [])].find((d) => d.id === r.source.device) || {}).name || "the original";
  $("r-board-head").textContent = "Before → after";
  $("r-before-label").textContent = `Before: ${srcDev} '${r.source.name}'`;
  $("r-after-label").textContent = `After: ${dev}`;
  // "Before" is the original patch exactly as its device shows it: every block, real knob positions.
  // (A Helix file has no picture of its own: then it's drawn from what was read.)
  const level = Object.fromEntries(r.missing.rows.map((x) => [x.part, x.level]));
  const before = (r.source_dial || []).length
    ? r.source_dial.map((b) => miniPedal(b, level[b.part] === "lost" ? " lost flag-lost" : b.part ? "" : " untranslated"))
    : r.missing.rows.map((x) => miniPedal(
      { part: x.part, type: x.type, model: x.from, based_on: x.from_based_on, slot: (x.type || "").replace(/-/g, " ") },
      x.level === "lost" ? " lost flag-lost" : ""));
  for (const c of before) if (c.classList.contains("untranslated")) c.title += " (not part of the tone: nothing to carry over)";
  $("r-before").replaceChildren(...before);
  $("r-before").classList.toggle("dense", before.length > 8);
  const lost = r.missing.rows.filter((x) => x.level === "lost").length;
  const alone = (r.source_dial || []).filter((b) => !b.part).map((b) => b.model);
  // The legend names only the colours actually drawn.
  const used = new Set(r.missing.rows.map((x) => x.level));
  const keys = [(used.has("same") || used.has("close")) && "green is the same gear or family", used.has("near") && "amber the same kind",
                used.has("other") && "red a stand-in"].filter(Boolean);
  $("r-board-note").textContent = (keys.length ? `Lines join each part to what plays it now: ${keys.join(", ")}.` : "")
    + (lost ? ` Crossed out: ${lost} part${lost > 1 ? "s" : ""} left out.` : "")
    + (alone.length ? ` No line: ${alone.join(", ")} (off or the device's own, nothing to carry over).` : "");
  requestAnimationFrame(() => drawLinks(r));
}

function drawLinks(r) {
  const svgEl = $("r-links"), card = $("r-board-card");
  if (!r || card.offsetParent === null) return;
  const box = card.getBoundingClientRect();
  svgEl.setAttribute("viewBox", `0 0 ${box.width} ${box.height}`);
  const NS = "http://www.w3.org/2000/svg";
  const lines = [];
  for (const row of r.missing.rows) {
    if (row.level === "lost") continue;
    const a = $("r-before").querySelector(`[data-part="${CSS.escape(row.part)}"]`);
    const b = $("r-after").querySelector(`[data-part="${CSS.escape(row.part)}"]`);
    if (!a || !b) continue;
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    const x1 = ra.left + ra.width / 2 - box.left, y1 = ra.bottom - box.top - 2;
    const x2 = rb.left + rb.width / 2 - box.left, y2 = rb.top - box.top + 2;
    const p = document.createElementNS(NS, "path");
    const my = (y1 + y2) / 2;
    p.setAttribute("d", `M${x1} ${y1} C${x1} ${my},${x2} ${my},${x2} ${y2}`);
    p.setAttribute("fill", "none");
    p.setAttribute("stroke", LINK_COLOURS[row.level] || "#888");
    p.setAttribute("stroke-width", "2.5");
    p.setAttribute("stroke-linecap", "round");
    if (row.level === "near" || row.level === "other") p.setAttribute("stroke-dasharray", "6 5");
    p.setAttribute("opacity", ".85");
    lines.push(p);
  }
  svgEl.replaceChildren(...lines);
}

// Redraw the lines when the layout changes (window resize, panel moved between tabs).
const linkWatch = new ResizeObserver(() => { if (make.result && make.result.translated) drawLinks(make.result); });

function picturesInit() {
  fillIcons();
  $("theme").value = (() => { try { return localStorage.getItem("theme") || "auto"; } catch { return "auto"; } })();
  $("theme").addEventListener("change", (ev) => {
    try { localStorage.setItem("theme", ev.target.value); } catch { /* not kept, still applied */ }
    window.applyTheme(ev.target.value);
  });
  document.querySelector("[data-art=brand]").append(Art.el(Art.pedal("drive", { title: "" })));
  $("drop-art").replaceChildren(...["ampero", "podgo", "zoom-g1x-on"].map((d) => Art.el(Art.device(d))));
  $("ir-drop-art").replaceChildren(Art.el(Art.cab("4x12")));
  boardInit();
  linkWatch.observe($("r-board-card"));
}
