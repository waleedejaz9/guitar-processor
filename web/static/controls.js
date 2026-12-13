// Footswitch and pedal editor (#38): this patch's CTRL targets, expression-pedal targets and
// volume-pedal range (the Ampero keeps all of these per patch), plus "My footswitch setup": the
// player's GLOBAL footswitch and EXP 2/FS settings, remembered in this browser. Those are global on
// the device, so the site only uses them to warn and to show the one-time setup.
"use strict";

const RIG_KEY = "patchlab.rig";
const FS_FUNCS = ["Tap Tempo", "EXP1 on/off", "Tuner", "Looper Menu", "Loop Rec/Play", "Loop Stop", "Drum On/Off",
                  "Drum Menu", "Patch+", "Patch-", "Bank+", "Bank-", "None"];
const CURVE_OPTS = [["line", "Even"], ["exp", "Slow start"], ["log", "Fast start"]];
const JACK_MODES = [["dual", "Dual footswitch (FS5 + FS6)"], ["single", "Single footswitch (FS5)"],
                    ["exp", "Expression pedal (EXP 2)"], ["none", "Nothing plugged in"]];

function rig() {
  const def = { jack: "dual", fs5: "Tap Tempo", fs6: "EXP1 on/off", ctrlGlobal: true };
  try { return { ...def, ...JSON.parse(localStorage.getItem(RIG_KEY) || "{}") }; } catch { return def; }
}
function saveRig(r) { localStorage.setItem(RIG_KEY, JSON.stringify(r)); }

// A working copy of this patch's controls, edited on the page and saved in one go.
// dirty: the player changed it and hasn't saved; then other edits to the patch keep the draft.
const ctlDraft = { key: null, origin: null, dirty: false, ctrl: [], exp: [], volume: { min: 0, max: 100, curve: "line" } };

function ctlFromBreakdown(b) {
  const c = b.controls;
  const knobIndex = (slot, name) => {
    const blk = b.blocks.find((x) => x.slot === slot);
    const k = blk && blk.knobs.find((x) => x.name === name && x.pedal);
    return k ? k.index : null;
  };
  ctlDraft.ctrl = c.ctrl.map((x) => x.slot);
  ctlDraft.exp = c.exp.map((e) => ({ pedal: e.pedal, slot: e.slot, knob: knobIndex(e.slot, e.knob), min: e.min, max: e.max,
                                      curve: e.curve })).filter((e) => e.knob !== null);
  ctlDraft.volume = { ...c.volume };
  ctlDraft.key = state.current;
  ctlDraft.origin = state.original;
  ctlDraft.dirty = false;
}

// The patch changed under unsaved picks (a knob turned, a block swapped): keep the picks that still fit.
function ctlKeepDraft(b) {
  const live = (slot) => b.blocks.find((x) => x.slot === slot && x.model && !x.empty);
  const before = ctlDraft.ctrl.length + ctlDraft.exp.length;
  ctlDraft.ctrl = ctlDraft.ctrl.filter(live);
  ctlDraft.exp = ctlDraft.exp.filter((t) => { const k = live(t.slot) && live(t.slot).knobs.find((x) => x.index === t.knob); return k && k.pedal; });
  const lost = before - ctlDraft.ctrl.length - ctlDraft.exp.length;
  if (lost) toast(`${lost} of your unsaved footswitch/pedal picks no longer fit the changed blocks and were dropped.`);
  ctlDraft.key = state.current;
}

// A new pedal target starts where the knob is now, so pressing the pedal back to the heel changes nothing.
function ctlRange(blk, k) {
  if (/wah|position|range|pitch/i.test(k.name)) return { min: 0, max: 100 };
  const v = Math.max(0, Math.min(100, Math.round(Number(k.value) || 0)));
  return v >= 90 ? { min: 60, max: v } : { min: v, max: Math.min(100, Math.max(v + 40, 60)) };
}

function renderControlsEditor(b) {
  const box = $("ctl-edit");
  if (b.device !== "ampero") { box.replaceChildren(); $("rig").hidden = true; return; }
  $("rig").hidden = false;
  if (ctlDraft.key !== state.current) {
    if (ctlDraft.dirty && ctlDraft.origin === state.original) ctlKeepDraft(b);
    else ctlFromBreakdown(b);
  }
  const unsaved = el("p", { class: "ctl-unsaved small", hidden: !ctlDraft.dirty, role: "status" },
    "Unsaved picks: press \"Save footswitch and pedal\" to put them in the patch.");
  const touch = () => { ctlDraft.dirty = true; unsaved.hidden = false; };
  const r = rig();
  const usable = b.blocks.filter((x) => x.model && !x.empty);
  const pedalBlocks = usable.filter((x) => x.knobs.some((k) => k.pedal));

  // CTRL: one toggle per block.
  const ctrlRow = el("div", { class: "ctl-slots", role: "group", "aria-label": "Blocks the CTRL footswitch switches" },
    ...usable.map((x) => el("button", {
      type: "button", class: "ctl-slot", "aria-pressed": String(ctlDraft.ctrl.includes(x.slot)),
      title: `${x.slot}: ${x.model}${x.on ? "" : " (off at load)"}`,
      onclick: () => {
        ctlDraft.ctrl = ctlDraft.ctrl.includes(x.slot) ? ctlDraft.ctrl.filter((s) => s !== x.slot) : [...ctlDraft.ctrl, x.slot];
        ctlDraft.dirty = true;
        renderControlsEditor(b);
      },
    }, el("b", {}, x.slot), el("span", {}, x.model))));

  const pedalSection = (pedal) => {
    const rows = ctlDraft.exp.filter((e) => e.pedal === pedal);
    const list = el("div", { class: "ctl-targets" }, ...rows.map((t) => {
      const blk = b.blocks.find((x) => x.slot === t.slot);
      const knobs = blk ? blk.knobs.filter((k) => k.pedal) : [];
      // Heel above toe is allowed (the knob goes down as the pedal goes forward): say so, in place,
      // so tabbing from Heel to Toe isn't broken by a redraw.
      const rev = el("span", { class: "ctl-rev small", hidden: !(t.min > t.max) }, "reversed: the knob goes down as you push");
      const num = (key, label) => el("label", { class: "ctl-num" }, label, el("input", {
        type: "number", min: 0, max: 100, value: t[key], "aria-label": `${label} for ${t.slot}`,
        onchange: (ev) => {
          t[key] = Math.max(0, Math.min(100, Number(ev.target.value) || 0));
          ev.target.value = t[key];
          touch();
          rev.hidden = !(t.min > t.max);
        },
      }));
      return el("div", { class: "ctl-target" },
        el("select", { "aria-label": "Block", onchange: (ev) => {
          t.slot = ev.target.value;
          const nb = b.blocks.find((x) => x.slot === t.slot);
          const nk = nb.knobs.find((k) => /mix|wah|position|range/i.test(k.name) && k.pedal) || nb.knobs.find((k) => k.pedal);
          t.knob = nk ? nk.index : 0;
          if (nk) Object.assign(t, ctlRange(nb, nk));
          ctlDraft.dirty = true;
          renderControlsEditor(b);
        } }, ...pedalBlocks.map((x) => el("option", { value: x.slot, selected: x.slot === t.slot }, `${x.slot} ${x.model}`))),
        el("select", { "aria-label": "Knob", onchange: (ev) => {
          t.knob = Number(ev.target.value);
          const nk = knobs.find((k) => k.index === t.knob);
          if (nk) Object.assign(t, ctlRange(blk, nk));
          ctlDraft.dirty = true;
          renderControlsEditor(b);
        } },
          ...knobs.map((k) => el("option", { value: k.index, selected: k.index === t.knob }, k.name))),
        num("min", "Heel"), num("max", "Toe"),
        el("select", { "aria-label": "Curve", title: "How the knob follows the pedal", onchange: (ev) => { t.curve = ev.target.value; touch(); } },
          ...CURVE_OPTS.map(([c, txt]) => el("option", { value: c, selected: c === t.curve }, txt))),
        el("button", { type: "button", class: "ctl-x", "aria-label": "Remove this target", title: "Remove",
          onclick: () => { ctlDraft.exp = ctlDraft.exp.filter((e) => e !== t); ctlDraft.dirty = true; renderControlsEditor(b); } }, "×"), rev);
    }));
    const add = el("button", { type: "button", class: "ctl-add", disabled: rows.length >= 4 || !pedalBlocks.length,
      onclick: () => {
        // Delay and reverb mix first (the usual pedal job), then wah/filter FX, then the rest.
        const rank = (x) => ({ DLY: 0, RVB: 1, FX1: 2, FX2: 2, FX3: 2 }[x.slot] ?? 3);
        const free = pedalBlocks.filter((x) => !ctlDraft.exp.some((e) => e.pedal === pedal && e.slot === x.slot));
        const blk = (free.length ? free : pedalBlocks).slice().sort((a, c) => rank(a) - rank(c))[0];
        const k = blk.knobs.find((x) => /mix|wah|position|range/i.test(x.name) && x.pedal) || blk.knobs.find((x) => x.pedal);
        ctlDraft.exp.push({ pedal, slot: blk.slot, knob: k.index, ...ctlRange(blk, k), curve: "line" });
        ctlDraft.dirty = true;
        renderControlsEditor(b);
      } }, rows.length >= 4 ? "4 targets is the most" : "+ Add a knob for the pedal");
    return [list, add];
  };

  const vol = ctlDraft.volume;
  const volNum = (key, label) => el("label", { class: "ctl-num" }, label, el("input", {
    type: "number", min: 0, max: 100, value: vol[key], onchange: (ev) => { vol[key] = Math.max(0, Math.min(100, Number(ev.target.value) || 0)); touch(); } }));

  const hints = [];
  const exp1 = ctlDraft.exp.some((e) => e.pedal === 1);
  const hasExpSwitch = (r.jack === "dual" && (r.fs5 === "EXP1 on/off" || r.fs6 === "EXP1 on/off")) || (r.jack === "single" && r.fs5 === "EXP1 on/off");
  if (hasExpSwitch && !exp1) hints.push("Your EXP1 on/off footswitch does nothing in this patch: give the pedal a knob to move.");
  if (r.jack === "exp" && !ctlDraft.exp.some((e) => e.pedal === 2)) hints.push("Your external pedal (EXP 2) does nothing in this patch: give it a knob to move.");
  if (!ctlDraft.ctrl.length) hints.push("CTRL does nothing in this patch (no block picked).");
  const offCtrl = ctlDraft.ctrl.map((s) => b.blocks.find((x) => x.slot === s)).filter((x) => x && !x.on);
  if (offCtrl.length) hints.push(`Off at load, CTRL brings in: ${offCtrl.map((x) => x.model).join(", ")}.`);
  if (!r.ctrlGlobal) hints.push("Your GLOBAL footswitch setting overrides this: set FS4 TAP (CTRL) to \"CTRL\" on the Ampero, or these CTRL picks won't be used.");

  box.replaceChildren(
    el("h3", {}, "CTRL footswitch ", el("span", { class: "muted small" }, "this patch only")),
    el("p", { class: "muted small" }, "Pick the blocks CTRL switches on and off. Saved in this patch, so other patches keep their own CTRL jobs."),
    ctrlRow,
    el("h3", {}, "Expression pedal (EXP 1, built in)"),
    el("p", { class: "muted small" }, "Up to 4 knobs; heel and toe are the knob values at each end. Click the pedal's toe (or your EXP1 on/off switch) to make it an expression pedal."),
    ...pedalSection(1),
    ...(r.jack === "exp" ? [el("h3", {}, "External pedal (EXP 2)"), ...pedalSection(2)] : []),
    el("details", { class: "ctl-vol" }, el("summary", {}, "Volume pedal range (when EXP 1 is off)"),
      el("div", { class: "ctl-target" }, volNum("min", "Heel"), volNum("max", "Toe"),
        el("select", { "aria-label": "Curve", title: "How the volume follows the pedal", onchange: (ev) => { vol.curve = ev.target.value; touch(); } },
          ...CURVE_OPTS.map(([c, txt]) => el("option", { value: c, selected: c === vol.curve }, txt))))),
    hints.length ? el("ul", { class: "ctl-hints" }, ...hints.map((h) => el("li", {}, h))) : "",
    el("div", { class: "ctl-actions" },
      el("button", { type: "button", class: "primary", onclick: async () => {
        const body = { controls: {
          ctrl: ctlDraft.ctrl, exp: ctlDraft.exp.map(({ pedal, slot, knob, min, max, curve }) => ({ pedal, slot, knob, min, max, curve })),
          volume: ctlDraft.volume } };
        ctlDraft.dirty = false;           // saved: the patch's own controls take over again
        if (!(await edit(body, "Footswitch and pedal", "Footswitch and pedal"))) { ctlDraft.dirty = true; renderControlsEditor(state.breakdown); }
      } }, "Save footswitch and pedal"),
      el("button", { type: "button", onclick: () => { ctlFromBreakdown(b); renderControlsEditor(b); } }, "Undo my picks")),
    unsaved);
  renderMyRig();
}

// "My footswitch setup": what the player's GLOBAL settings are, and the one-time steps to set them.
function renderMyRig() {
  const r = rig();
  const sel = (key, opts) => el("select", { onchange: (ev) => { r[key] = ev.target.value; saveRig(r); renderControlsEditor(state.breakdown); } },
    ...opts.map(([v, t]) => el("option", { value: v, selected: v === r[key] }, t)));
  const fsOpts = FS_FUNCS.map((f) => [f, f]);
  const steps = [
    `GLOBAL → EXP 2/FS → MODE: ${r.jack === "dual" ? "Dual FS" : r.jack === "single" ? "Single FS" : r.jack === "exp" ? "EXP" : "(anything)"}`,
    ...(r.jack === "dual" || r.jack === "single" ? [`GLOBAL → EXP 2/FS → FS5 TAP: ${r.fs5}`] : []),
    ...(r.jack === "dual" ? [`GLOBAL → EXP 2/FS → FS6 TAP: ${r.fs6}`] : []),
    "GLOBAL → Footswitch → FS4 TAP: CTRL (\"CTRL function depending on patch settings\"). Not FX1/FX2… ON/OFF: those switch the same slot in every patch.",
    "In each patch: CTRL → CTRL Settings → Function: Module/Tap (the default), then SAVE.",
  ];
  $("rig-body").replaceChildren(
    el("p", { class: "muted small" }, "These live in the Ampero's GLOBAL menu and work the same in every patch. Tell the site what you use; it's remembered in this browser."),
    el("div", { class: "rig-grid" },
      el("label", {}, "EXP 2/FS jack", sel("jack", JACK_MODES)),
      ...(r.jack === "dual" || r.jack === "single" ? [el("label", {}, "External switch FS5", sel("fs5", fsOpts))] : []),
      ...(r.jack === "dual" ? [el("label", {}, "External switch FS6", sel("fs6", fsOpts))] : []),
      el("label", { class: "check" }, el("input", { type: "checkbox", checked: r.ctrlGlobal,
        onchange: (ev) => { r.ctrlGlobal = ev.target.checked; saveRig(r); renderControlsEditor(state.breakdown); } }),
        " My CTRL footswitch is set to \"CTRL\" in GLOBAL → Footswitch")),
    el("h4", {}, "Set once on the Ampero"),
    el("ol", { class: "steps small" }, ...steps.map((s) => el("li", {}, s))));
}
