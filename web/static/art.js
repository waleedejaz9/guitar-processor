"use strict";
// Patch Lab's own drawings (SVG, no photos or logos): stompboxes by effect type, amps, cabs,
// the three devices, guitars with clickable pickups, and small icons. Every function returns an
// SVG string; Art.el() turns one into an element. They're shaded like product illustrations
// (gradients, chrome, tolex and grille cloth, glossy finishes, glowing LEDs); each drawing gets
// its own id prefix so their gradients never clash. Theme colours come from CSS.

window.Art = (() => {
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const svg = (vb, inner, cls = "", label = "") =>
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${vb}" class="${cls}" ${label ? `role="img" aria-label="${esc(label)}"` : 'aria-hidden="true"'}>${inner}</svg>`;
  const el = (s) => { const t = document.createElement("template"); t.innerHTML = s.trim(); return t.content.firstElementChild; };
  const hash = (s) => [...String(s || "")].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7);

  // --- effect families -------------------------------------------------------------------
  const FAMILY = {
    compressor: "comp", boost: "boost", "noise-gate": "gate", "auto-swell": "comp",
    overdrive: "drive", "bass-drive": "drive", distortion: "dist", fuzz: "fuzz",
    wah: "wah", "envelope-filter": "filter", "auto-wah": "filter", "step-filter": "filter", "lofi-filter": "filter",
    "tape-saturation": "filter", bitcrusher: "synth", "ring-mod": "synth", "acoustic-sim": "acoustic",
    octave: "pitch", "pitch-shift": "pitch", harmonizer: "pitch", detune: "chorus",
    chorus: "chorus", vibrato: "chorus", flanger: "flanger", "flanger-tremolo": "flanger", phaser: "phaser",
    univibe: "phaser", "phaser-pan": "phaser", tremolo: "tremolo", rotary: "rotary",
    amp: "amp", cab: "cab", "acoustic-body": "acoustic", "user-ir": "ir",
    "graphic-eq": "eq", "parametric-eq": "eq", delay: "delay", reverb: "reverb",
    volume: "volume", "fx-loop": "loop", synth: "synth", looper: "loop",
  };
  // Body colour, glyph ink, and the word shown in the tray.
  const LOOK = {
    comp: ["#2f6fd6", "#fff", "Compressor"], boost: ["#e9e4d8", "#222", "Boost"], gate: ["#2e7d4f", "#fff", "Noise gate"],
    drive: ["#3f9b4b", "#fff", "Overdrive"], dist: ["#e8692a", "#fff", "Distortion"], fuzz: ["#8e44ad", "#fff", "Fuzz"],
    wah: ["#2b2b2e", "#ddd", "Wah"], filter: ["#c2367a", "#fff", "Filter"], acoustic: ["#b07a3d", "#fff", "Acoustic"],
    pitch: ["#e0457b", "#fff", "Pitch"], chorus: ["#22a99a", "#fff", "Chorus"], flanger: ["#5a6fd6", "#fff", "Flanger"],
    phaser: ["#f08c1a", "#fff", "Phaser"], tremolo: ["#c9a227", "#222", "Tremolo"], rotary: ["#8d5a3b", "#fff", "Rotary"],
    eq: ["#b8bec6", "#1d1d1f", "EQ"], delay: ["#2c4fbf", "#fff", "Delay"], reverb: ["#5d7a99", "#fff", "Reverb"],
    ir: ["#3b3b40", "#fff", "IR"], loop: ["#6d6d72", "#fff", "FX loop"], synth: ["#7c3aed", "#fff", "Synth"],
    volume: ["#2b2b2e", "#ddd", "Volume"], amp: ["#2b2b2e", "#fff", "Amp"], cab: ["#2b2b2e", "#fff", "Cab"],
    other: ["#7b8088", "#fff", "Effect"],
  };

  // The family of a block from its type, and failing that its role, category or name.
  function family(type, hint = "") {
    if (type && FAMILY[type]) return FAMILY[type];
    const h = String(hint).toLowerCase();
    if (/volume/.test(h)) return "volume";
    if (/fx loop|send|return/.test(h)) return "loop";
    if (/\bir\b|impulse/.test(h)) return "ir";
    if (/wah/.test(h)) return "wah";
    if (/\bamp\b/.test(h)) return "amp";
    if (/\bcab/.test(h)) return "cab";
    if (/eq\b|graphic|parametric/.test(h)) return "eq";
    if (/delay|echo/.test(h)) return "delay";
    if (/reverb|hall|room|plate|spring/.test(h)) return "reverb";
    if (/gate|znr|\bnr\b/.test(h)) return "gate";
    if (/comp/.test(h)) return "comp";
    if (/fuzz/.test(h)) return "fuzz";
    if (/dist|drive|scream|od\b/.test(h)) return "drive";
    if (/chorus|detune/.test(h)) return "chorus";
    if (/flang/.test(h)) return "flanger";
    if (/phas|vibe/.test(h)) return "phaser";
    if (/trem/.test(h)) return "tremolo";
    if (/pitch|octave|harmon|shift/.test(h)) return "pitch";
    if (/synth|ring/.test(h)) return "synth";
    return "other";
  }

  // Glyphs drawn in a 56 x 30 window on the pedal's face.
  const GLYPH = {
    comp: "M2 15 C7 7,11 7,15 15 S23 23,27 15 S35 9,39 15 S47 21,54 15 M2 7 H54 M2 23 H54",
    boost: "M28 27 V5 M19 13 L28 4 L37 13",
    gate: "M2 15 H13 M13 6 V24 M13 15 C16 4,20 4,23 15 S29 26,32 15 S38 4,41 15 M41 6 V24 M41 15 H54",
    drive: "M2 15 C6 15,7 6,12 6 H18 C22 6,24 24,28 24 H34 C38 24,40 6,44 6 H48 C52 6,52 15,54 15",
    dist: "M2 22 V8 H13 V22 H24 V8 H35 V22 H46 V8 H54",
    fuzz: "M2 15 L6 4 L9 26 L13 3 L17 27 L21 4 L25 25 L29 3 L33 27 L37 5 L41 25 L45 4 L49 26 L54 15",
    filter: "M2 26 C16 26,20 4,28 4 S40 26,54 26",
    acoustic: "M28 15 m-11 0 a11 11 0 1 0 22 0 a11 11 0 1 0 -22 0 M28 15 m-6 0 a6 6 0 1 0 12 0 a6 6 0 1 0 -12 0",
    pitch: "M16 26 V6 M10 12 L16 5 L22 12 M40 4 V24 M34 18 L40 25 L46 18",
    chorus: "M2 15 C8 3,14 3,20 15 S32 27,38 15 S50 3,54 9 M2 19 C8 7,14 7,20 19 S32 31,38 19 S50 7,54 13",
    flanger: "M6 27 V3 M14 27 V7 M22 27 V11 M30 27 V15 M38 27 V11 M46 27 V7 M52 27 V3",
    phaser: "M28 15 m-12 0 a12 12 0 1 1 12 12 M28 15 m-6 0 a6 6 0 1 1 6 6",
    tremolo: "M2 15 C4 9,6 9,8 15 S12 21,14 15 M14 15 C17 5,20 5,23 15 S29 25,32 15 M32 15 C34 9,36 9,38 15 S42 21,44 15 M44 15 C47 5,50 5,54 15",
    rotary: "M28 15 m-11 0 a11 11 0 1 1 11 11 M28 26 l-5 -3 M28 26 l-4 4",
    eq: "M8 4 V26 M18 4 V26 M28 4 V26 M38 4 V26 M48 4 V26 M5 18 H11 M15 9 H21 M25 14 H31 M35 7 H41 M45 20 H51",
    delay: "M4 27 V3 M14 27 V9 M24 27 V14 M34 27 V18 M44 27 V21 M52 27 V24",
    reverb: "M6 15 m0 -3 a3 3 0 0 1 0 6 M6 15 m0 -9 a9 9 0 0 1 0 18 M6 15 m0 -15 a15 15 0 0 1 0 30 M30 4 C40 8,46 12,54 15",
    ir: "M2 24 H12 V3 M12 24 C16 18,19 24,23 21 S33 24,54 24",
    loop: "M8 9 H40 a6 6 0 0 1 0 12 H16 M14 5 L8 9 L14 13 M20 25 L16 21 L20 17",
    synth: "M2 24 L14 6 V24 L26 6 V24 L38 6 V24 L50 6 V24",
    other: "M2 15 C9 4,14 4,20 15 S31 26,38 15 S49 4,54 15",
  };

  // --- shading kit ------------------------------------------------------------------------------
  // Every drawing gets its own id prefix, so many drawings can share a page without their
  // gradients clashing.
  let uid = 0;
  const pre = () => `a${++uid}`;
  // Mix a #rrggbb colour towards white (amt > 0) or black (amt < 0).
  const shade = (hex, amt) => {
    const n = parseInt(String(hex).slice(1), 16);
    const t = amt < 0 ? 0 : 255, p = Math.min(1, Math.abs(amt));
    const c = [n >> 16, (n >> 8) & 255, n & 255].map((v) => Math.round(v + (t - v) * p));
    return `#${((1 << 24) + (c[0] << 16) + (c[1] << 8) + c[2]).toString(16).slice(1)}`;
  };
  const stops = (list) => list.map(([o, c, a = 1]) => `<stop offset="${o}" stop-color="${c}"${a === 1 ? "" : ` stop-opacity="${a}"`}/>`).join("");
  const lin = (id, list, [x1, y1, x2, y2] = [0, 0, 0, 1]) =>
    `<linearGradient id="${id}" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}">${stops(list)}</linearGradient>`;
  const rad = (id, list, [cx, cy, r, fx = cx, fy = cy] = [.5, .5, .5]) =>
    `<radialGradient id="${id}" cx="${cx}" cy="${cy}" r="${r}" fx="${fx}" fy="${fy}">${stops(list)}</radialGradient>`;
  const blur = (id, sd) => `<filter id="${id}" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="${sd}"/></filter>`;

  // Shared hardware: chrome, black knobs, rubber, a glow. Use with the same prefix in a drawing.
  const kit = (p) => `
    ${rad(`${p}-chrome`, [[0, "#ffffff"], [.35, "#e4e6ea"], [.7, "#9ea3ab"], [1, "#5d6168"]], [.5, .5, .55, .35, .3])}
    ${lin(`${p}-chromeR`, [[0, "#f4f5f7"], [.45, "#9196a0"], [.55, "#c9ccd2"], [1, "#4f535a"]])}
    ${rad(`${p}-knob`, [[0, "#5b5c61"], [.45, "#222326"], [1, "#09090a"]], [.5, .5, .6, .35, .28])}
    ${lin(`${p}-knobTop`, [[0, "#3f4045"], [1, "#0f0f11"]])}
    ${lin(`${p}-rubber`, [[0, "#5e6167"], [.5, "#46494e"], [1, "#2f3135"]])}
    ${lin(`${p}-shine`, [[0, "#ffffff", .38], [.42, "#ffffff", 0], [.7, "#000000", 0], [1, "#000000", .28]])}
    ${lin(`${p}-side`, [[0, "#ffffff", .16], [.12, "#ffffff", 0], [.88, "#000000", 0], [1, "#000000", .22]], [0, 0, 1, 0])}
    ${blur(`${p}-glow`, 2.2)}${blur(`${p}-soft`, 1.2)}`;

  // A knob seen from above: skirt, cap, pointer and a highlight.
  const knob = (p, x, y, r, deg = 0, colour = null) => {
    const fill = colour ? `url(#${p}-k${colour.slice(1)})` : `url(#${p}-knob)`;
    return `<g transform="translate(${x} ${y})">
      <circle cy="1.4" r="${r + .6}" fill="#000" opacity=".35"/>
      <circle r="${r}" fill="${fill}" stroke="#000" stroke-opacity=".6" stroke-width=".6"/>
      <circle r="${r * .7}" fill="${colour ? "none" : `url(#${p}-knobTop)`}" stroke="#fff" stroke-opacity=".1" stroke-width=".5"/>
      <line transform="rotate(${deg})" y1="${-r * .2}" y2="${-r * .85}" stroke="${colour && shade(colour, 0) > "#999999" ? "#222" : "#fff"}" stroke-width="${Math.max(1, r * .2)}" stroke-linecap="round"/>
      <ellipse cx="${-r * .35}" cy="${-r * .4}" rx="${r * .35}" ry="${r * .2}" fill="#fff" opacity=".18"/></g>`;
  };
  const knobGrad = (p, colour) => rad(`${p}-k${colour.slice(1)}`, [[0, shade(colour, .55)], [.5, colour], [1, shade(colour, -.5)]], [.5, .5, .6, .35, .28]);
  // A chrome footswitch: nut, ring and dome.
  const footswitch = (p, x, y, r) => `<g transform="translate(${x} ${y})">
      <circle cy="1.5" r="${r + 2.4}" fill="#000" opacity=".35"/>
      <polygon points="${Array.from({ length: 6 }, (_, i) => { const a = Math.PI / 3 * i + Math.PI / 6; return `${((r + 2.2) * Math.cos(a)).toFixed(2)},${((r + 2.2) * Math.sin(a)).toFixed(2)}`; }).join(" ")}" fill="url(#${p}-chromeR)" stroke="#3a3d42" stroke-width=".5"/>
      <circle r="${r}" fill="url(#${p}-chrome)" stroke="#4a4e55" stroke-width=".6"/>
      <circle r="${r * .55}" fill="url(#${p}-chromeR)" opacity=".9"/>
      <ellipse cx="${-r * .3}" cy="${-r * .38}" rx="${r * .38}" ry="${r * .2}" fill="#fff" opacity=".55"/></g>`;
  // An LED with a glow when lit.
  const led = (p, x, y, r, colour, lit) => lit
    ? `<circle cx="${x}" cy="${y}" r="${r * 2.4}" fill="${colour}" opacity=".55" filter="url(#${p}-glow)"/>
       <circle cx="${x}" cy="${y}" r="${r}" fill="${shade(colour, .35)}" stroke="${shade(colour, -.4)}" stroke-width=".5"/>
       <circle cx="${x - r * .3}" cy="${y - r * .3}" r="${r * .35}" fill="#fff" opacity=".8"/>`
    : `<circle cx="${x}" cy="${y}" r="${r}" fill="${shade(colour, -.72)}" stroke="#000" stroke-opacity=".5" stroke-width=".5"/>
       <circle cx="${x - r * .3}" cy="${y - r * .3}" r="${r * .3}" fill="#fff" opacity=".2"/>`;
  const screw = (x, y, r = 1.6) => `<circle cx="${x}" cy="${y}" r="${r}" fill="#a9adb3" stroke="#55585e" stroke-width=".4"/>
    <line x1="${x - r * .7}" y1="${y - r * .3}" x2="${x + r * .7}" y2="${y + r * .3}" stroke="#55585e" stroke-width=".5"/>`;
  const flagRing = (flag, w, h) => flag
    ? `<rect x="1" y="1" width="${w - 2}" height="${h - 2}" rx="10" fill="none" stroke="${flag === "near" ? "#e0a21b" : "#e0452f"}" stroke-width="3" stroke-dasharray="6 4"/>` : "";

  // --- the look of the gear a model is based on ------------------------------------------------
  // Generic colours and shapes that call the original to mind (a green overdrive, a tweed amp);
  // never a logo or a name. Checked against the model's name and what it's based on.
  const PEDAL_LOOKS = [
    [/tube ?screamer|ts-?808|\bts-?9\b|ts ?mini|screamood/i, "#3f9b4b", "#fff", "std"],
    [/klon|centaur/i, "#c9a34a", "#2a2111", "std"],
    [/\bds-?1\b|boss dist/i, "#ef7a22", "#1a1a1a", "boss"],
    [/\bsd-?1\b|\bod-?1\b|super ?overdrive/i, "#f2c230", "#1a1a1a", "boss"],
    [/\bbd-?2\b|blues ?driver/i, "#2f62b5", "#fff", "boss"],
    [/\bmt-?2\b|metal zone/i, "#2a2a2c", "#e84a3a", "boss"],
    [/\bcs-?[23]\b|boss comp/i, "#3d77d1", "#fff", "boss"],
    [/\bce-?[12]\b|boss chorus|ce-?5/i, "#62a9dc", "#fff", "boss"],
    [/\bdd-?\d\b|boss delay/i, "#ececee", "#1a1a1a", "boss"],
    [/\bdm-?2\b/i, "#c0392b", "#fff", "boss"],
    [/\btr-?2\b|boss trem/i, "#3d9467", "#fff", "boss"],
    [/\bph-?\d\b|\bbf-?\d\b/i, "#7b4fb0", "#fff", "boss"],
    [/\bns-?2\b|noise suppressor/i, "#f3f3f1", "#1a1a1a", "boss"],
    [/rat\b|proco/i, "#1d1d1f", "#e6e6e6", "std"],
    [/big ?muff|muff/i, "#cfd3d8", "#b32020", "std"],
    [/fuzz ?face/i, "#c0392b", "#fff", "std"],
    [/tone ?bender/i, "#9aa0a8", "#1a1a1a", "std"],
    [/dyna ?comp|mxr dyna/i, "#c8262c", "#fff", "mxr"],
    [/phase ?90|mxr phase/i, "#f08a1c", "#1a1a1a", "mxr"],
    [/carbon ?copy/i, "#25603d", "#fff", "mxr"],
    [/micro ?amp|mxr/i, "#e8e8e6", "#1a1a1a", "mxr"],
    [/ross/i, "#8a8f96", "#fff", "std"],
    [/memory ?man|electric ?mistress|holy ?grail|small ?clone|electro/i, "#d3d7dc", "#1a1a1a", "std"],
    [/uni-?vibe|univibe/i, "#3a2a1e", "#e9d8b0", "std"],
    [/decimator|isp/i, "#1d1d1f", "#e6e6e6", "std"],
    [/echoplex|tape ?echo|space ?echo|re-?201/i, "#2b2b2e", "#e7c27a", "std"],
    [/timeline|big ?sky|blue ?sky|strymon/i, "#9aa6b3", "#1a1a1a", "std"],
    [/leslie|rotary|rotat/i, "#7a4a2a", "#f2e6c9", "std"],
  ];
  const AMP_MODEL_LOOKS = [
    [/bassman|tweed|\bchamp\b|5e3|5f6|deluxe 5e3/i, { tolex: "#d9c38a", panel: "#2a2a2a", grille: "#8f6d3f", knob: "#e9e4d8", pipe: "#6b4a22" }],
    [/twin|deluxe reverb|blackface|super reverb|princeton|vibrolux|fender/i, { tolex: "#19191b", panel: "#141414", grille: "#bfc2c6", knob: "#1c1c1e", pipe: "#cfcfcf" }],
    [/\bac ?30|\bac ?15|\bvox\b|voxy|top ?boost/i, { tolex: "#1b1b1d", panel: "#b67a3c", grille: "#6b4a2e", knob: "#e9e4d8", pipe: "#e8dcc0" }],
    [/marshall|plexi|\bjcm|\bjtm|1959|\b800\b|2203|super lead/i, { tolex: "#1a1a1c", panel: "#c9a55a", grille: "#5a5048", knob: "#1c1c1e", pipe: "#e8dcc0" }],
    [/mesa|rectifier|recto|mark ?(iv|v|ii)|boogie/i, { tolex: "#141416", panel: "#c3c7cc", grille: "#1f1f22", knob: "#1c1c1e", pipe: "#7a7d82" }],
    [/orange/i, { tolex: "#e8741e", panel: "#efe9dc", grille: "#b9a77c", knob: "#1c1c1e", pipe: "#efe9dc" }],
    [/\bjc-?\d+|jazz ?chorus|roland/i, { tolex: "#161618", panel: "#c9ccd1", grille: "#3a3a3e", knob: "#1c1c1e", pipe: "#9a9a9a" }],
    [/hiwatt/i, { tolex: "#141416", panel: "#d5d5d2", grille: "#3d3d40", knob: "#1c1c1e", pipe: "#d5d5d2" }],
    [/5150|evh|peavey/i, { tolex: "#141416", panel: "#26272a", grille: "#26272a", knob: "#d8d8d8", pipe: "#c62828" }],
    [/matchless|dr\.? ?z|two ?rock|dumble/i, { tolex: "#2a2b33", panel: "#e8e1cf", grille: "#9c8a6a", knob: "#e8e1cf", pipe: "#e8e1cf" }],
  ];
  const lookFor = (table, words) => (table.find(([re]) => re.test(words)) || [])[1];
  // A pedal's colour, ink and shape: the model's own look first, then its effect family's.
  function pedalLook(fam, words) {
    const hit = PEDAL_LOOKS.find(([re]) => re.test(words));
    const [body, ink, word] = LOOK[fam] || LOOK.other;
    return hit ? { body: hit[1], ink: hit[2], form: hit[3], word } : { body, ink, form: "std", word };
  }
  // 0..1 along a knob's travel, from the editor's knob (value, min, max, options).
  function frac(k) {
    if (!k) return null;
    if (k.options && k.options.length > 1) return Math.max(0, Math.min(1, Number(k.value) / (k.options.length - 1)));
    const lo = Number(k.min), hi = Number(k.max), v = Number(k.value);
    if (![lo, hi, v].every(Number.isFinite) || hi <= lo) return null;
    return Math.max(0, Math.min(1, (v - lo) / (hi - lo)));
  }
  const angle = (f) => -135 + 270 * f;

  // --- stompboxes ---------------------------------------------------------------------------------
  // knobs: optional list of 0..1 positions, so the drawing shows the patch's real settings.
  function pedal(fam, { on = true, flag = null, title = "", basedOn = "", knobs: real = null } = {}) {
    if (fam === "wah" || fam === "volume") return treadle(fam, { on, flag, title });
    const { body, ink, form, word } = pedalLook(fam, `${title} ${basedOn}`);
    if (form === "boss") return compact(fam, { on, flag, title, body, ink, word, real });
    const p = pre();
    const vals = (real || []).filter((f) => f !== null).slice(0, form === "mxr" ? 3 : 4);
    const n = fam === "eq" ? 0 : vals.length || 3;
    const xs = form === "mxr" ? { 1: [40], 2: [28, 52], 3: [24, 40, 56] }[Math.min(n, 3)] || []
      : { 1: [40], 2: [26, 54], 3: [20, 40, 60], 4: [16, 32, 48, 64] }[n] || [];
    const k = xs.map((x, i) => knob(p, x, 21, n > 3 ? 6 : 7, vals.length ? angle(vals[i]) : -60 + ((hash(title) >> (i * 3)) % 120))).join("");
    const eqSliders = fam === "eq" ? [16, 26, 36, 46, 56, 64].map((x, i) =>
      `<rect x="${x - 1}" y="10" width="2" height="24" rx="1" fill="#000" opacity=".45"/>
       <rect x="${x - 3.2}" y="${real && real[i] != null ? 10 + (1 - real[i]) * 20 : 14 + ((hash(title) >> i) % 14)}" width="6.4" height="4.2" rx="1" fill="url(#${p}-chromeR)" stroke="#333" stroke-width=".4"/>`).join("") : "";
    // MXR-style boxes are narrower: same drawing, slimmer body.
    const [bx, bw] = form === "mxr" ? [12, 56] : [4, 72];
    const [px, pw] = form === "mxr" ? [18, 44] : [12, 56];
    return svg("0 0 80 112", `<defs>${kit(p)}
        ${lin(`${p}-body`, [[0, shade(body, .22)], [.45, body], [1, shade(body, -.28)]])}
        ${lin(`${p}-plate`, [[0, "#000", .32], [1, "#000", .14]])}</defs>
      <rect x="${bx - 3.5}" y="30" width="4" height="12" rx="1" fill="url(#${p}-chromeR)"/><rect x="${bx + bw - .5}" y="30" width="4" height="12" rx="1" fill="url(#${p}-chromeR)"/>
      <rect x="${bx}" y="4.5" width="${bw}" height="106" rx="8" fill="#000" opacity=".3"/>
      <rect x="${bx}" y="3" width="${bw}" height="105" rx="8" fill="url(#${p}-body)"/>
      <rect x="${bx}" y="3" width="${bw}" height="105" rx="8" fill="url(#${p}-side)"/>
      <rect x="${bx + .6}" y="3.6" width="${bw - 1.2}" height="103.8" rx="7.5" fill="none" stroke="#fff" stroke-opacity=".28" stroke-width=".8"/>
      <rect x="${bx}" y="3" width="${bw}" height="105" rx="8" fill="none" stroke="#000" stroke-opacity=".45" stroke-width="1"/>
      ${screw(bx + 5, 8)}${screw(bx + bw - 5, 8)}${screw(bx + 5, 103)}${screw(bx + bw - 5, 103)}
      ${k}${eqSliders}
      ${led(p, 40, 37, 2.6, "#ff3b30", on)}
      <rect x="${px}" y="44" width="${pw}" height="30" rx="4" fill="url(#${p}-plate)"/>
      <rect x="${px}" y="44" width="${pw}" height="30" rx="4" fill="none" stroke="#fff" stroke-opacity=".12" stroke-width=".6"/>
      <path transform="translate(${px} 44) scale(${pw / 56} 1)" d="${GLYPH[fam] || GLYPH.other}" fill="none" stroke="${ink}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" opacity=".92"/>
      <text x="40" y="82.5" font-size="6" font-weight="700" letter-spacing=".6" text-anchor="middle" fill="${ink}" opacity=".85" font-family="system-ui, sans-serif">${esc(word.toUpperCase())}</text>
      ${footswitch(p, 40, 96, 7.5)}
      ${flagRing(flag, 80, 112)}`, "art pedal", title);
  }

  // A compact pedal with a big hinged footplate over the switch (the Boss-style box).
  function compact(fam, { on, flag, title, body, ink, word, real }) {
    const p = pre();
    const vals = (real || []).filter((f) => f !== null).slice(0, 4);
    const n = vals.length || 3;
    const xs = { 1: [40], 2: [26, 54], 3: [20, 40, 60], 4: [16, 32, 48, 64] }[n];
    const k = xs.map((x, i) => knob(p, x, 16, n > 3 ? 5.4 : 6.2, vals.length ? angle(vals[i]) : -60 + ((hash(title) >> (i * 3)) % 120))).join("");
    return svg("0 0 80 112", `<defs>${kit(p)}
        ${lin(`${p}-body`, [[0, shade(body, .22)], [.45, body], [1, shade(body, -.3)]])}
        ${lin(`${p}-plate`, [[0, shade(body, .12)], [.6, shade(body, -.08)], [1, shade(body, -.35)]])}</defs>
      <rect x="4" y="4.5" width="72" height="106" rx="6" fill="#000" opacity=".3"/>
      <rect x="4" y="3" width="72" height="105" rx="6" fill="url(#${p}-body)"/>
      <rect x="4" y="3" width="72" height="105" rx="6" fill="url(#${p}-side)"/>
      <rect x="4" y="3" width="72" height="105" rx="6" fill="none" stroke="#000" stroke-opacity=".45"/>
      <rect x="7" y="5" width="66" height="23" rx="3" fill="#000" opacity=".12"/>
      ${k}
      ${led(p, 64, 32, 2.2, "#ff3b30", on)}
      <text x="9" y="35" font-size="5.6" font-weight="800" letter-spacing=".5" fill="${ink}" opacity=".9" font-family="system-ui, sans-serif">${esc(word.toUpperCase())}</text>
      <rect x="6" y="40" width="68" height="66" rx="5" fill="#000" opacity=".35"/>
      <rect x="6" y="39" width="68" height="66" rx="5" fill="url(#${p}-plate)" stroke="#000" stroke-opacity=".5"/>
      <rect x="7" y="40" width="66" height="2.4" rx="1.2" fill="#fff" opacity=".28"/>
      <rect x="14" y="88" width="52" height="12" rx="3" fill="#1b1b1d"/>
      ${ridges(18, 90, 44, 3, 3.4, "#2c2d31")}
      <path transform="translate(22 50) scale(.64)" d="${GLYPH[fam] || GLYPH.other}" fill="none" stroke="${ink}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" opacity=".55"/>
      ${flagRing(flag, 80, 112)}`, "art pedal", title);
  }

  function treadle(fam, { on = true, flag = null, title = "" } = {}) {
    const p = pre();
    const ridgeLines = Array.from({ length: 9 }, (_, i) => {
      const y = 26 + i * 7.6;
      return `<rect x="21" y="${y}" width="38" height="3.4" rx="1.7" fill="#1d1e21"/><rect x="21" y="${y}" width="38" height="1.2" rx=".6" fill="#fff" opacity=".12"/>`;
    }).join("");
    return svg("0 0 80 112", `<defs>${kit(p)}
        ${lin(`${p}-house`, [[0, "#3a3b3f"], [.5, "#1d1e21"], [1, "#0d0d0f"]], [0, 0, 1, 0])}
        ${lin(`${p}-plate`, [[0, "#55585e"], [.5, "#2e3034"], [1, "#1a1b1e"]])}</defs>
      <path d="M8 110 L13 14 Q14 5 24 5 H56 Q66 5 67 14 L72 110 Z" fill="#000" opacity=".3" transform="translate(0 1.5)"/>
      <path d="M8 108 L13 14 Q14 5 24 5 H56 Q66 5 67 14 L72 108 Z" fill="url(#${p}-house)" stroke="#000" stroke-width="1"/>
      <rect x="9.5" y="16" width="3" height="88" rx="1.5" fill="url(#${p}-chromeR)" transform="rotate(-3 11 60)"/>
      <rect x="67.5" y="16" width="3" height="88" rx="1.5" fill="url(#${p}-chromeR)" transform="rotate(3 69 60)"/>
      <path d="M17 98 L20 20 Q21 12 29 12 H51 Q59 12 60 20 L63 98 Z" fill="url(#${p}-plate)"/>
      ${ridgeLines}
      <path d="M17 98 L20 20 Q21 12 29 12 H51 Q59 12 60 20 L63 98 Z" fill="url(#${p}-shine)" opacity=".7"/>
      ${led(p, 40, 104, 2.4, "#ff3b30", on)}
      <text x="40" y="10" font-size="5.5" font-weight="700" letter-spacing=".8" text-anchor="middle" fill="#c9ccd2" font-family="system-ui, sans-serif">${fam === "wah" ? "WAH" : "VOLUME"}</text>
      ${flagRing(flag, 80, 112)}`, "art pedal", title);
  }

  // --- amps and cabs ---------------------------------------------------------------------------
  const AMP_LOOKS = [
    { tolex: "#d9c38a", panel: "#2a2a2a", grille: "#8f6d3f", knob: "#e9e4d8", pipe: "#6b4a22" },   // tweed-ish
    { tolex: "#1f1f22", panel: "#cfd2d6", grille: "#56585e", knob: "#1c1c1e", pipe: "#cfcfcf" },   // black, silver panel
    { tolex: "#5b3a24", panel: "#e3d4ad", grille: "#a58b5f", knob: "#1c1c1e", pipe: "#e8dcc0" },   // brown
    { tolex: "#efede6", panel: "#1d1d1d", grille: "#5a5a5a", knob: "#e9e9e9", pipe: "#9a9a9a" },   // white
    { tolex: "#6e1717", panel: "#141414", grille: "#2e2e2e", knob: "#e2e2e2", pipe: "#c9c9c9" },   // oxblood
    { tolex: "#1c2a49", panel: "#dcdcdc", grille: "#3d4c6d", knob: "#1c1c1e", pipe: "#d8d8d8" },   // navy
  ];
  const HEAVY = /rect|dual|5150|uber|high|lead|metal|treadplate|solo|brit|plexi|800|jcm|mesa|recto|cali|krank|pv|panama|angel|dirty|evh|bogner|crunch|drive/i;
  const CLEAN = /clean|tweed|deluxe|twin|bass|champ|ac\b|ac-|vox|fawn|blue|jazz|jc|class|princess|sky|boutique|us /i;

  // Tolex and grille-cloth textures, plus the 3D light over a box.
  const ampDefs = (p, look) => `${kit(p)}
    <pattern id="${p}-tol" width="3" height="3" patternUnits="userSpaceOnUse">
      <rect width="3" height="3" fill="${look.tolex}"/><circle cx=".8" cy=".8" r=".55" fill="#000" opacity=".2"/><circle cx="2.2" cy="2.2" r=".45" fill="#fff" opacity=".09"/></pattern>
    <pattern id="${p}-cloth" width="2.4" height="2.4" patternUnits="userSpaceOnUse">
      <rect width="2.4" height="2.4" fill="${look.grille}"/><path d="M0 2.4 L2.4 0" stroke="#fff" stroke-opacity=".16" stroke-width=".5"/>
      <path d="M0 0 L2.4 2.4" stroke="#000" stroke-opacity=".22" stroke-width=".5"/></pattern>
    ${lin(`${p}-inset`, [[0, "#000", .45], [.25, "#000", 0], [1, "#000", .15]])}
    ${lin(`${p}-panel`, [[0, shade(look.panel, .25)], [.5, look.panel], [1, shade(look.panel, -.25)]])}
    ${lin(`${p}-leather`, [[0, "#3b2a1e"], [.5, "#1f150e"], [1, "#0c0806"]])}
    ${knobGrad(p, look.knob)}`;
  const corner = (p, x, y, rot) => `<path transform="translate(${x} ${y}) rotate(${rot})" d="M0 0 H9 Q9 3 6 3 H3 V6 Q3 9 0 9 Z" fill="url(#${p}-chromeR)" stroke="#333" stroke-width=".4"/>`;
  const handle = (p, cx, y) => `<rect x="${cx - 19}" y="${y + 3}" width="6" height="5" rx="1" fill="url(#${p}-chromeR)"/><rect x="${cx + 13}" y="${y + 3}" width="6" height="5" rx="1" fill="url(#${p}-chromeR)"/>
    <rect x="${cx - 15}" y="${y}" width="30" height="6.5" rx="3.2" fill="url(#${p}-leather)" stroke="#000" stroke-width=".5"/>
    <rect x="${cx - 13}" y="${y + 1}" width="26" height="1.2" rx=".6" fill="#fff" opacity=".15"/>`;

  function amp(name = "", { on = true, flag = null, basedOn = "", knobs: real = null } = {}) {
    const words = `${name} ${basedOn}`;
    const heavy = HEAVY.test(words) && !CLEAN.test(words);
    const look = lookFor(AMP_MODEL_LOOKS, words) || AMP_LOOKS[heavy ? [1, 4][hash(name) % 2] : hash(name) % AMP_LOOKS.length];
    const p = pre();
    const ky = heavy ? 37 : 23;
    const vals = (real || []).filter((f) => f !== null).slice(0, 7);
    const knobs = Array.from({ length: 7 }, (_, i) => knob(p, 22 + i * 11, ky, 3.6,
      vals[i] != null ? angle(vals[i]) : -120 + ((hash(name) >> i) % 200), look.knob)).join("");
    const jewel = `<circle cx="108" cy="${ky}" r="3.6" fill="#222" stroke="url(#${p}-chromeR)" stroke-width="1.2"/>${led(p, 108, ky, 2.4, "#ff4d2e", on)}`;
    if (heavy) {
      return svg("0 0 120 112", `<defs>${ampDefs(p, look)}</defs>
        ${handle(p, 60, 12)}
        <rect x="4" y="18" width="112" height="37" rx="5" fill="url(#${p}-tol)"/>
        <rect x="4" y="18" width="112" height="37" rx="5" fill="url(#${p}-shine)"/>
        <rect x="9" y="27" width="102" height="20" rx="2" fill="url(#${p}-panel)" stroke="#000" stroke-opacity=".5" stroke-width=".6"/>
        <rect x="9" y="27" width="102" height="1" fill="#fff" opacity=".35"/>
        ${knobs}${jewel}
        ${corner(p, 4, 18, 0)}${corner(p, 116, 18, 90)}
        <rect x="4" y="58" width="112" height="51" rx="5" fill="url(#${p}-tol)"/>
        <rect x="9" y="62" width="102" height="43" rx="3" fill="url(#${p}-cloth)"/>
        <rect x="9" y="62" width="102" height="43" rx="3" fill="url(#${p}-inset)"/>
        <rect x="9" y="62" width="102" height="43" rx="3" fill="none" stroke="${look.pipe}" stroke-width="1.2"/>
        <rect x="4" y="58" width="112" height="51" rx="5" fill="url(#${p}-shine)" opacity=".6"/>
        ${corner(p, 116, 109, 180)}${corner(p, 4, 109, 270)}
        ${flagRing(flag, 120, 112)}`, "art amp", name);
    }
    return svg("0 0 120 112", `<defs>${ampDefs(p, look)}</defs>
      ${handle(p, 60, 2)}
      <rect x="3" y="8" width="114" height="102" rx="7" fill="#000" opacity=".3"/>
      <rect x="3" y="7" width="114" height="101" rx="7" fill="url(#${p}-tol)"/>
      <rect x="9" y="13" width="102" height="21" rx="2" fill="url(#${p}-panel)" stroke="#000" stroke-opacity=".5" stroke-width=".6"/>
      <rect x="9" y="13" width="102" height="1" fill="#fff" opacity=".35"/>
      ${knobs}${jewel}
      <rect x="11" y="40" width="98" height="62" rx="4" fill="url(#${p}-cloth)"/>
      <rect x="11" y="40" width="98" height="62" rx="4" fill="url(#${p}-inset)"/>
      <rect x="11" y="40" width="98" height="62" rx="4" fill="none" stroke="${look.pipe}" stroke-width="1.3"/>
      <rect x="3" y="7" width="114" height="101" rx="7" fill="url(#${p}-shine)" opacity=".7"/>
      <rect x="3" y="7" width="114" height="101" rx="7" fill="url(#${p}-side)"/>
      ${corner(p, 3, 7, 0)}${corner(p, 117, 7, 90)}${corner(p, 117, 108, 180)}${corner(p, 3, 108, 270)}
      ${flagRing(flag, 120, 112)}`, "art amp", name);
  }

  function cab(name = "", { on = true, flag = null } = {}) {
    const m = String(name).match(/(\d)\s*x\s*(\d+)/i);
    const n = m ? Number(m[1]) : 2;
    const pos = n >= 4 ? [[37, 34], [83, 34], [37, 79], [83, 79]] : n === 2 ? [[34, 57], [86, 57]] : [[60, 57]];
    const r = n >= 4 ? 19 : n === 2 ? 22 : 30;
    const p = pre();
    const look = { tolex: "#1e1e21", grille: "#3a3b40", knob: "#222222", panel: "#222222", pipe: "#bdbdbd" };
    // Speakers show faintly through the cloth.
    const spk = pos.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="${r}" fill="url(#${p}-cone)"/>
      <circle cx="${x}" cy="${y}" r="${r}" fill="none" stroke="#000" stroke-opacity=".35" stroke-width="1.5"/>
      <circle cx="${x}" cy="${y}" r="${r * .3}" fill="#000" opacity=".22"/>`).join("");
    return svg("0 0 120 112", `<defs>${ampDefs(p, look)}
        ${rad(`${p}-cone`, [[0, "#000", .1], [.35, "#000", .32], [.85, "#000", .18], [1, "#000", .3]])}</defs>
      <rect x="3" y="5" width="114" height="105" rx="7" fill="#000" opacity=".3"/>
      <rect x="3" y="4" width="114" height="104" rx="7" fill="url(#${p}-tol)"/>
      <g opacity="${on ? 1 : .6}">
        <rect x="9" y="10" width="102" height="92" rx="4" fill="url(#${p}-cloth)"/>
        ${spk}
        <rect x="9" y="10" width="102" height="92" rx="4" fill="url(#${p}-inset)"/>
        <rect x="9" y="10" width="102" height="92" rx="4" fill="none" stroke="${look.pipe}" stroke-width="1.2"/>
      </g>
      <rect x="3" y="4" width="114" height="104" rx="7" fill="url(#${p}-shine)" opacity=".6"/>
      ${corner(p, 3, 4, 0)}${corner(p, 117, 4, 90)}${corner(p, 117, 108, 180)}${corner(p, 3, 108, 270)}
      ${flagRing(flag, 120, 112)}`, "art cab", name);
  }

  // --- devices (drawn from the real units' layout; no logos) -------------------------------------
  const ridges = (x, y, w, n, gap, col = "#55585e") => Array.from({ length: n }, (_, i) => {
    const inset = Math.abs(i - (n - 1) / 2) * (w / (n * 2.2));
    return `<rect x="${x + inset}" y="${y + i * gap}" width="${w - inset * 2}" height="${gap * .45}" rx="${gap * .22}" fill="${col}"/>
      <rect x="${x + inset + 1}" y="${y + i * gap}" width="${w - inset * 2 - 2}" height="${gap * .12}" rx="${gap * .06}" fill="#fff" opacity=".14"/>`;
  }).join("");
  // A footswitch with a coloured LED ring around it (POD Go, Ampero).
  const ledSwitch = (p, x, y, ring, lit = true) => `<circle cx="${x}" cy="${y}" r="9" fill="#0a0a0b"/>
    ${lit ? `<circle cx="${x}" cy="${y}" r="7.4" fill="none" stroke="${ring}" stroke-width="3.2" opacity=".6" filter="url(#${p}-soft)"/>` : ""}
    <circle cx="${x}" cy="${y}" r="7.4" fill="none" stroke="${lit ? shade(ring, .25) : shade(ring, -.6)}" stroke-width="1.8"/>
    ${footswitch(p, x, y, 4.8)}`;
  const screen = (p, x, y, w, h) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="2" fill="#050607" stroke="#3b3d42" stroke-width=".8"/>`;
  const glass = (x, y, w, h) => `<path d="M${x} ${y} H${x + w * .55} L${x + w * .3} ${y + h} H${x} Z" fill="#fff" opacity=".07"/>`;

  function zoomUnit(p, g1x) {
    const ox = g1x ? 4 : 40;   // the G1 On has no pedal: centre it
    const panel = (x) => `<rect x="${ox + x}" y="10" width="62" height="56" rx="4" fill="url(#${p}-panelTop)" stroke="#0c0c0d"/>
      <rect x="${ox + x + 1}" y="10.6" width="60" height="1" rx=".5" fill="#fff" opacity=".12"/>`;
    const pad = (x) => `<rect x="${ox + x}" y="71" width="62" height="54" rx="5" fill="#000" opacity=".4"/>
      <rect x="${ox + x}" y="70" width="62" height="54" rx="5" fill="url(#${p}-rubber)" stroke="#232528"/>${ridges(ox + x + 8, 82, 46, 6, 6.5, "#36383d")}`;
    const key = (x, y, r) => `<circle cx="${x}" cy="${y + .8}" r="${r}" fill="#000" opacity=".5"/><circle cx="${x}" cy="${y}" r="${r}" fill="url(#${p}-blue)"/>
      <ellipse cx="${x - r * .3}" cy="${y - r * .35}" rx="${r * .45}" ry="${r * .25}" fill="#fff" opacity=".45"/>`;
    return `<defs>${kit(p)}
        ${lin(`${p}-shell`, [[0, "#2b2d31"], [1, "#0e0f11"]])}
        ${lin(`${p}-panelTop`, [[0, "#2e3035"], [1, "#1b1c20"]])}
        ${rad(`${p}-blue`, [[0, "#9ad4ff"], [.5, "#2c8fe0"], [1, "#145189"]], [.5, .5, .6, .35, .3])}
        ${lin(`${p}-lcd`, [[0, "#ffc27a"], [.5, "#ff9a3c"], [1, "#e9761b"]])}</defs>
      <rect x="${ox}" y="9" width="128" height="118" rx="6" fill="#000" opacity=".35"/>
      <rect x="${ox}" y="8" width="128" height="118" rx="6" fill="url(#${p}-shell)"/>
      ${panel(0)}${panel(66)}
      <rect x="${ox + 8}" y="16" width="46" height="30" rx="4" fill="#ff9a3c" opacity=".45" filter="url(#${p}-glow)"/>
      <rect x="${ox + 10}" y="18" width="42" height="26" rx="2" fill="url(#${p}-lcd)" stroke="#3a2410"/>
      <rect x="${ox + 13}" y="21" width="36" height="20" rx="1" fill="none" stroke="#7a4516" stroke-opacity=".6" stroke-width=".8"/>
      <path d="M${ox + 16} 30 h12 M${ox + 16} 35 h8" stroke="#4a2a0e" stroke-width="2.2" stroke-linecap="round"/>
      <circle cx="${ox + 38}" cy="35" r="3" fill="none" stroke="#4a2a0e" stroke-width="1.4"/>
      ${glass(ox + 10, 18, 42, 26)}
      ${key(ox + 12, 56, 4)}${key(ox + 31, 56, 6.5)}${key(ox + 50, 56, 4)}
      <g transform="translate(${ox + 97} 31)">
        <rect x="-15" y="-15" width="30" height="30" rx="3" fill="#0a0b0c"/>
        <path d="M-12 -13 L0 -2 L12 -13 Z M-12 13 L0 2 L12 13 Z M-13 -12 L-2 0 L-13 12 Z M13 -12 L2 0 L13 12 Z" fill="url(#${p}-blue)"/>
        <path d="M-12 -13 L0 -2 L12 -13 Z" fill="#fff" opacity=".18"/>
      </g>
      ${key(ox + 84, 56, 4)}${key(ox + 110, 56, 4)}
      ${pad(0)}${pad(66)}
      ${g1x ? `<rect x="136" y="9" width="60" height="118" rx="6" fill="#000" opacity=".35"/>
        <rect x="136" y="8" width="60" height="118" rx="6" fill="url(#${p}-shell)"/>
        <rect x="140" y="10" width="52" height="66" rx="5" fill="url(#${p}-rubber)" stroke="#232528"/>
        <rect x="140" y="78" width="52" height="46" rx="5" fill="url(#${p}-rubber)" stroke="#232528"/>
        ${ridges(146, 18, 40, 7, 7.5, "#36383d")}${ridges(146, 84, 40, 5, 7.5, "#36383d")}
        <rect x="140" y="10" width="52" height="66" rx="5" fill="url(#${p}-shine)" opacity=".5"/>` : ""}`;
  }

  function device(id, { title = "" } = {}) {
    const p = pre();
    if (id === "zoom" || String(id).startsWith("zoom")) {
      const g1x = !/g1-on|g1on$/.test(id);
      return svg("0 0 200 130", zoomUnit(p, g1x), "art device", title || (g1x ? "Zoom G1X On" : "Zoom G1 On"));
    }
    if (id === "helix") {
      // A big floor unit: wide screen, two rows of six switches with coloured rings and scribble
      // strips, a row of knobs, and a treadle at the right.
      const rings = ["#e84a3a", "#f0a030", "#e6d93a", "#4fd36a", "#3fa9f5", "#9b4fd6"];
      return svg("0 0 200 130", `<defs>${kit(p)}
          ${lin(`${p}-shell`, [[0, "#2c2d31"], [.6, "#17181b"], [1, "#0b0c0e"]])}
          ${lin(`${p}-frame`, [[0, "#eef0f3"], [.3, "#b9bdc3"], [.6, "#dfe2e6"], [1, "#8b8f96"]], [0, 0, 1, 0])}</defs>
        <rect x="2" y="9" width="160" height="118" rx="6" fill="#000" opacity=".35"/>
        <rect x="2" y="8" width="160" height="118" rx="6" fill="url(#${p}-shell)" stroke="#000"/>
        <rect x="3" y="9" width="158" height="1" fill="#fff" opacity=".15"/>
        <rect x="44" y="12" width="76" height="26" rx="3" fill="#3fa9f5" opacity=".22" filter="url(#${p}-glow)"/>
        ${screen(p, 46, 14, 72, 22)}
        ${[0, 1, 2, 3, 4, 5].map((i) => `<rect x="${50 + i * 11}" y="22" width="8" height="6" rx="1" fill="${rings[i]}" opacity=".85"/>`).join("")}
        <path d="M50 25 H116" stroke="#fff" stroke-opacity=".4" stroke-width=".6"/>
        ${glass(46, 14, 72, 22)}
        ${[0, 1, 2, 3, 4, 5].map((i) => knob(p, 22 + i * 24, 46, 3.6, -50 + i * 20)).join("")}
        ${[0, 1].map((r) => [0, 1, 2, 3, 4, 5].map((i) => `<rect x="${12 + i * 25}" y="${58 + r * 34}" width="20" height="5" rx="1" fill="#05070a" stroke="#333"/>
          <rect x="${14 + i * 25}" y="${59.5 + r * 34}" width="10" height="2" fill="#bfe3ff" opacity=".7"/>
          ${ledSwitch(p, 22 + i * 25, 75 + r * 34, rings[(i + r * 3) % 6], (i + r) % 3 !== 2)}`).join("")).join("")}
        <rect x="166" y="9" width="32" height="118" rx="6" fill="#000" opacity=".35"/>
        <rect x="166" y="8" width="32" height="118" rx="6" fill="url(#${p}-frame)" stroke="#6b6e74" stroke-width=".8"/>
        <rect x="170" y="30" width="24" height="90" rx="4" fill="url(#${p}-rubber)"/>
        ${ridges(173, 38, 18, 9, 9, "#202125")}
        <rect x="170" y="30" width="24" height="90" rx="4" fill="url(#${p}-shine)" opacity=".4"/>`, "art device", title || "Line 6 Helix");
    }
    if (id === "podgo") {
      const tiles = ["#6d7178", "#3fae5a", "#d9453b", "#e2862f", "#d8c23a", "#5d8fd6"];
      const rings = ["#e9e9f2", "#e6d93a", "#ec5a3c", "#c9c9de", "#f08a2a", "#9b4fd6", "#4fd36a", "#c9c9de"];
      return svg("0 0 200 130", `<defs>${kit(p)}
          ${lin(`${p}-shell`, [[0, "#2a2b2f"], [.6, "#17181b"], [1, "#0d0e10"]])}
          ${lin(`${p}-frame`, [[0, "#eef0f3"], [.3, "#b9bdc3"], [.6, "#dfe2e6"], [1, "#8b8f96"]], [0, 0, 1, 0])}</defs>
        <rect x="2" y="7" width="156" height="120" rx="7" fill="#000" opacity=".35"/>
        <rect x="2" y="6" width="156" height="120" rx="7" fill="url(#${p}-shell)" stroke="#000"/>
        <rect x="3" y="7" width="154" height="1" rx=".5" fill="#fff" opacity=".15"/>
        <rect x="8" y="11" width="70" height="38" rx="3" fill="#5d8fd6" opacity=".25" filter="url(#${p}-glow)"/>
        ${screen(p, 10, 13, 66, 34)}
        <rect x="13" y="16" width="60" height="7" fill="#1c1d22"/><rect x="15" y="18" width="30" height="3" fill="#fff" opacity=".85"/>
        ${tiles.map((c, i) => `<rect x="${13 + (i % 3) * 20.3}" y="${25 + Math.floor(i / 3) * 10.5}" width="19" height="9.5" rx="1" fill="${c}"/>`).join("")}
        ${glass(10, 13, 66, 34)}
        ${[0, 1, 2, 3, 4].map((i) => knob(p, 14 + i * 14, 56, 4.6, -40 + i * 25)).join("")}
        ${[[88, 18], [104, 18], [88, 34], [104, 34]].map(([x, y]) => `<rect x="${x - 6}" y="${y - 4}" width="12" height="10" rx="2" fill="#000" opacity=".5"/>
          <rect x="${x - 6}" y="${y - 5}" width="12" height="10" rx="2" fill="url(#${p}-rubber)" stroke="#0c0c0e" stroke-width=".6"/>`).join("")}
        ${knob(p, 128, 22, 6, 30)}
        ${[0, 1, 2, 3].map((i) => ledSwitch(p, 22 + i * 37, 80, rings[i])).join("")}
        ${[0, 1, 2, 3].map((i) => ledSwitch(p, 22 + i * 37, 108, rings[4 + i])).join("")}
        <rect x="162" y="7" width="36" height="120" rx="6" fill="#000" opacity=".35"/>
        <rect x="162" y="6" width="36" height="120" rx="6" fill="url(#${p}-frame)" stroke="#6b6e74" stroke-width=".8"/>
        <rect x="166" y="34" width="28" height="86" rx="4" fill="url(#${p}-rubber)"/>
        ${ridges(170, 42, 20, 9, 8.5, "#202125")}
        <rect x="166" y="10" width="28" height="20" rx="3" fill="#0d0e10"/>
        <rect x="166" y="34" width="28" height="86" rx="4" fill="url(#${p}-shine)" opacity=".4"/>`, "art device", title || "Line 6 POD Go");
    }
    // Hotone Ampero MP-100
    return svg("0 0 200 130", `<defs>${kit(p)}
        <pattern id="${p}-brush" width="6" height="1.6" patternUnits="userSpaceOnUse">
          <rect width="6" height="1.6" fill="#2c2d31"/><rect width="6" height=".5" fill="#fff" opacity=".05"/><rect x="2" y="1" width="3" height=".3" fill="#000" opacity=".2"/></pattern>
        <pattern id="${p}-grip" width="4.6" height="4.6" patternUnits="userSpaceOnUse">
          <rect width="4.6" height="4.6" fill="#232427"/><circle cx="2.3" cy="2.3" r="1" fill="#3e3f44"/><circle cx="2" cy="2" r=".4" fill="#fff" opacity=".1"/></pattern>
        ${lin(`${p}-gold`, [[0, "#e7c27a"], [.5, "#b38b4d"], [1, "#7c5a28"]], [0, 0, 1, 0])}
        ${lin(`${p}-lcd`, [[0, "#14161a"], [1, "#050607"]])}</defs>
      <rect x="2" y="24" width="160" height="94" rx="4" fill="#000" opacity=".35"/>
      <rect x="2" y="22" width="160" height="94" rx="4" fill="url(#${p}-brush)" stroke="#0b0b0c"/>
      <rect x="2" y="22" width="160" height="94" rx="4" fill="url(#${p}-shine)" opacity=".7"/>
      ${[[30, 20], [42, 20], [118, 20], [130, 20]].map(([x, y]) => `<rect x="${x}" y="${y - 3}" width="6" height="5" rx="1" fill="url(#${p}-chromeR)"/>`).join("")}
      <rect x="52" y="28" width="60" height="42" rx="4" fill="#9fd8ff" opacity=".18" filter="url(#${p}-glow)"/>
      <rect x="54" y="30" width="56" height="38" rx="3" fill="url(#${p}-lcd)" stroke="#55575c"/>
      ${[0, 1, 2, 3].map((i) => `<rect x="${57 + i * 13}" y="33" width="11.5" height="4" rx=".5" fill="#3a3528"/>`).join("")}
      <rect x="67" y="42" width="30" height="12" rx="1" fill="none" stroke="#f2f2f2" stroke-width="2"/>
      <rect x="57" y="58" width="50" height="6" fill="#26231b"/><rect x="58" y="59" width="12" height="4" fill="#d1a65a"/>
      ${glass(54, 30, 56, 38)}
      ${knob(p, 28, 48, 10, -30)}${knob(p, 136, 48, 10, 40)}
      ${[70, 82, 94].map((x, i) => knob(p, x, 78, 4.4, -60 + i * 50)).join("")}
      ${[22, 60, 98, 136].map((x, i) => ledSwitch(p, x, 100, "#2fd3a0", i !== 3)).join("")}
      <rect x="164" y="24" width="34" height="94" rx="4" fill="#000" opacity=".35"/>
      <rect x="164" y="22" width="34" height="94" rx="4" fill="#1a1b1d" stroke="#000"/>
      <rect x="167" y="27" width="29" height="84" rx="3" fill="url(#${p}-grip)"/>
      <rect x="167" y="27" width="29" height="84" rx="3" fill="url(#${p}-shine)" opacity=".5"/>
      <rect x="161" y="66" width="5" height="26" rx="1" fill="url(#${p}-gold)"/>`, "art device", title || "Hotone Ampero MP-100");
  }

  // --- guitars -----------------------------------------------------------------------------------------
  // Horizontal, body on the left, drawn from the real guitars' proportions (generic headstock, no logos).
  // Pickups carry data-pickup so a click can pick them; the picked ones glow in the theme's accent (CSS).
  const BODY = {
    strat: {
      d: "M40 14 C70 6,95 22,112 20 C130 18,140 6,152 10 C160 13,156 24,146 34 C138 44,142 54,160 57 L160 75 C142 78,136 88,142 98 C148 110,136 121,120 113 C104 105,88 112,64 120 C30 130,4 112,6 84 C7 70,14 66,12 52 C9 30,18 18,40 14 Z",
      guard: "M60 26 C80 24,100 34,114 32 C128 30,136 36,132 46 C128 56,132 60,152 60 L152 72 C134 74,128 80,130 92 C132 104,116 106,100 102 C86 98,70 106,56 104 C44 102,46 88,54 80 C60 72,50 60,52 44 C53 34,54 28,60 26 Z",
      guardFill: "#f7f6f1", screws: [[62, 30], [100, 33], [128, 36], [148, 64], [131, 96], [100, 99], [60, 100], [52, 62]],
      sunburst: true, pickups: { neck: 128, middle: 104, bridge: 80 }, bridge: 52,
    },
    tele: {
      d: "M24 14 L118 14 C140 14,152 20,154 32 C156 42,154 50,160 57 L160 75 C142 78,134 86,132 96 C130 108,120 116,104 116 L30 118 C12 118,6 108,6 92 L6 40 C6 22,12 14,24 14 Z",
      guard: "M94 20 L142 22 C150 24,152 38,152 56 L152 75 C138 77,128 84,124 94 L102 98 C92 82,88 40,94 20 Z",
      guardFill: "#141415", screws: [[98, 25], [138, 26], [148, 50], [148, 70], [126, 90], [104, 93], [96, 60]],
      fill: ["#f6cf74", "#e6aa45", "#c4862a"], pickups: { neck: 134, bridge: 64 }, bridge: 36,
    },
    superstrat: {
      d: "M18 48 C26 34,36 26,50 24 L86 32 C100 26,112 16,128 8 L136 10 L160 50 L160 80 L146 92 L162 120 L150 124 L100 104 L52 116 C34 114,22 104,18 90 Z",
      fill: ["#3c3c43", "#16161a", "#050506"], edge: "#e8e8e8", pickups: { neck: 130, bridge: 82 }, bridge: 56,
    },
  };

  function guitar(g, active = []) {
    const shape = BODY[g.shape] || BODY.strat;
    const kinds = g.pickups || {};
    const p = pre();
    const tele = g.shape === "tele", sup = g.shape === "superstrat";
    const gl = g.look || {};                          // finish, fingerboard, frets, control knobs
    const darkBoard = sup || /laurel|rose|ebony/i.test(gl.board || "");
    const FR = gl.frets || 21;
    const pk = Object.keys(kinds).map((name) => {
      const hum = /humbuck|emg|active|8\d/i.test(kinds[name]);
      const emg = /emg|active/i.test(kinds[name]);
      const x = shape.pickups[name] ?? 104, on = active.includes(name);
      const w = hum ? 17 : 9, h = hum ? 34 : 30;
      const slant = name === "bridge" && !hum ? `rotate(-9 ${x} 66)` : "";
      const cover = hum ? `url(#${p}-hum)` : tele && name === "neck" ? `url(#${p}-chromeR)` : tele ? `url(#${p}-hum)` : `url(#${p}-cream)`;
      const poleFill = tele && name !== "neck" ? "#c9ccd1" : `url(#${p}-chrome)`;
      const poles = emg ? `<rect x="${x - 4}" y="${66 - 7}" width="8" height="14" rx="1.5" fill="#000" opacity=".25"/>`
        : hum ? [-4, 4].map((dx) => Array.from({ length: 6 }, (_, i) => `<circle cx="${x + dx}" cy="${66 - 12.5 + i * 5}" r="1.4" fill="url(#${p}-chrome)"/>`).join("")).join("")
        : tele && name === "neck" ? ""
        : Array.from({ length: 6 }, (_, i) => `<circle cx="${x}" cy="${66 - 12.5 + i * 5}" r="1.35" fill="${poleFill}" stroke="#555" stroke-width=".25"/>`).join("");
      return `<g class="pk${on ? " on" : ""}" data-pickup="${name}" transform="${slant}">
        <rect x="${x - w / 2 - 5}" y="${66 - h / 2 - 5}" width="${w + 10}" height="${h + 10}" rx="5" fill="transparent"/>
        <rect class="pk-glow" x="${x - w / 2 - 2}" y="${66 - h / 2 - 2}" width="${w + 4}" height="${h + 4}" rx="6" filter="url(#${p}-glow)"/>
        <rect class="pk-cover" x="${x - w / 2}" y="${66 - h / 2}" width="${w}" height="${h}" rx="${hum ? 3 : 4.5}" fill="${cover}" stroke="${hum ? "#55555b" : "#6a6a6a"}" stroke-width=".8"/>
        <rect x="${x - w / 2 + 1}" y="${66 - h / 2 + 1}" width="${w * .35}" height="${h - 2}" rx="2" fill="#fff" opacity=".14"/>
        ${poles}<title>${esc(name)}: ${esc(kinds[name])}</title></g>`;
    }).join("");
    const nut = 318;
    const gauges = [1.05, .9, .78, .6, .5, .42];
    const strings = Array.from({ length: 6 }, (_, i) => `<line x1="${shape.bridge}" x2="${nut + 16}" y1="${58.5 + i * 3}" y2="${60.5 + i * 2}" stroke="${i < 3 ? "#c9c3b4" : "#eef0f2"}" stroke-width="${gauges[5 - i]}"/>`).join("");
    // Fret n sits where a real scale puts it: wide near the nut, closer together towards the body.
    const fretX = (n) => nut - (nut - 160) * (1 - Math.pow(2, -n / 12)) / (1 - Math.pow(2, -FR / 12));
    const fretLines = Array.from({ length: FR }, (_, i) => {
      const x = fretX(i + 1).toFixed(2);
      return `<line x1="${x}" x2="${x}" y1="57.4" y2="73.6" stroke="#8d9198" stroke-width="1.1"/><line x1="${x - .3}" x2="${x - .3}" y1="57.6" y2="73.4" stroke="#f1f2f4" stroke-width=".45"/>`;
    }).join("");
    const mid = (n) => (fretX(n) + fretX(n - 1)) / 2;
    const dotFill = darkBoard ? `url(#${p}-pearl)` : "#1b1b1b";
    const dots = [3, 5, 7, 9, 15, 17, 19].map((n) => `<circle cx="${mid(n)}" cy="65.5" r="1.5" fill="${dotFill}"/>`).join("")
      + `<circle cx="${mid(12)}" cy="61.5" r="1.5" fill="${dotFill}"/><circle cx="${mid(12)}" cy="69.5" r="1.5" fill="${dotFill}"/>`;
    const grain = darkBoard ? "" : Array.from({ length: 5 }, (_, i) => `<path d="M160 ${59.5 + i * 3.2} C220 ${58.5 + i * 3.2},260 ${61 + i * 3.2},${nut} ${59.8 + i * 3.2}" stroke="#a8823f" stroke-opacity=".18" stroke-width=".5" fill="none"/>`).join("");
    const head = sup
      ? `<path d="M${nut} 56 L352 40 L358 47 L332 76 L${nut} 76 Z" fill="url(#${p}-body)" stroke="#000"/>
         <path d="M${nut} 56 L352 40 L355 43 L${nut} 60 Z" fill="#fff" opacity=".12"/>`
      : `<path d="M${nut} 57 C328 52,338 46,350 46 C358 46,359 54,352 57 L344 62 C350 66,350 74,342 76 L${nut} 76 Z" fill="url(#${p}-maple)" stroke="#a88c58" stroke-width=".8"/>`;
    const tuners = sup
      ? Array.from({ length: 6 }, (_, i) => `<circle cx="${326 + i * 4.6}" cy="${72 - i * 4.4}" r="1.8" fill="url(#${p}-chrome)" stroke="#444" stroke-width=".3"/>`).join("")
      : Array.from({ length: 6 }, (_, i) => `<circle cx="${322 + i * 5.4}" cy="${56 - (i > 3 ? (i - 3) * 1.6 : 0)}" r="2.3" fill="url(#${p}-chrome)" stroke="#6d7178" stroke-width=".4"/>`).join("");
    const bodyDefs = gl.finish === "3-tone-sunburst"
      ? rad(`${p}-body`, [[0, "#f4c64f"], [.32, "#e8a032"], [.5, "#c4521c"], [.62, "#7a1c0d"], [.8, "#2a0904"], [1, "#0c0302"]], [.42, .5, .62])
      : shape.sunburst
      ? rad(`${p}-body`, [[0, "#f6c75e"], [.38, "#e09a35"], [.58, "#a5501a"], [.8, "#3d1807"], [1, "#120703"]], [.42, .5, .62])
      : lin(`${p}-body`, [[0, shape.fill[0]], [.5, shape.fill[1]], [1, shape.fill[2]]]);
    const knobsAt = tele ? [[36, 103], [52, 102]] : g.shape === "strat" ? (gl.knobs === 2 ? [[68, 92], [80, 100]] : [[66, 90], [74, 100], [86, 98]]) : [[52, 96], [64, 102]];
    const ctrlKnob = ([x, y]) => `<circle cx="${x}" cy="${y + .8}" r="4" fill="#000" opacity=".3"/>
      <circle cx="${x}" cy="${y}" r="3.9" fill="url(#${p}-${tele ? "chrome" : sup ? "knob" : "creamK"})" stroke="${sup ? "#000" : "#888"}" stroke-width=".4"/>`;
    const hardware = tele
      ? `<rect x="30" y="40" width="46" height="52" rx="4" fill="url(#${p}-chromeR)" stroke="#6d7178" stroke-width=".7"/>
         <rect x="31" y="41" width="44" height="3" rx="1.5" fill="#fff" opacity=".5"/>
         ${Array.from({ length: 3 }, (_, i) => `<rect x="36" y="${50 + i * 11}" width="10" height="7" rx="1" fill="url(#${p}-chrome)" stroke="#6d7178" stroke-width=".4"/>`).join("")}
         <rect x="24" y="98" width="52" height="11" rx="5" fill="url(#${p}-chromeR)" stroke="#6d7178" stroke-width=".6" transform="rotate(-4 50 103)"/>`
      : g.shape === "strat"
        ? `<rect x="${shape.bridge - 4}" y="52" width="18" height="28" rx="2" fill="url(#${p}-chromeR)" stroke="#6d7178" stroke-width=".6"/>
           ${Array.from({ length: 6 }, (_, i) => `<rect x="${shape.bridge}" y="${54 + i * 4.3}" width="9" height="2.8" rx=".6" fill="url(#${p}-chrome)"/>`).join("")}
           <path d="M${shape.bridge + 6} 82 L${shape.bridge + 40} 96" stroke="#d6d9dd" stroke-width="2" stroke-linecap="round"/>`
        : `<rect x="${shape.bridge - 4}" y="54" width="14" height="24" rx="2" fill="url(#${p}-hum)" stroke="#888" stroke-width=".6"/>
           ${Array.from({ length: 6 }, (_, i) => `<rect x="${shape.bridge - 1}" y="${56 + i * 3.6}" width="8" height="2" rx=".5" fill="url(#${p}-chrome)"/>`).join("")}`;
    const guardScrews = (shape.screws || []).map(([x, y]) => `<circle cx="${x}" cy="${y}" r="1.1" fill="url(#${p}-chrome)" stroke="#555" stroke-width=".25"/>`).join("");
    return svg("0 0 360 130", `<defs>${kit(p)}${bodyDefs}
        ${lin(`${p}-maple`, [[0, "#f5e2b4"], [.5, "#e7c98a"], [1, "#cfa964"]])}
        ${lin(`${p}-rose`, [[0, "#4a3326"], [.5, "#2b1c13"], [1, "#160d08"]])}
        ${lin(`${p}-laurel`, [[0, "#6a4630"], [.5, "#4a2f1f"], [1, "#2c1a10"]])}
        ${lin(`${p}-cream`, [[0, "#fbfaf4"], [1, "#d9d6c8"]], [0, 0, 1, 0])}
        ${rad(`${p}-creamK`, [[0, "#ffffff"], [.6, "#ecebe2"], [1, "#b8b5a8"]], [.5, .5, .6, .35, .3])}
        ${lin(`${p}-hum`, [[0, "#3a3a3f"], [.5, "#1a1a1d"], [1, "#0b0b0c"]], [0, 0, 1, 0])}
        ${rad(`${p}-pearl`, [[0, "#ffffff"], [.6, "#e4e8ee"], [1, "#b9c2cf"]])}
        ${lin(`${p}-guard`, [[0, "#fff", .14], [.5, "#fff", 0], [1, "#000", .12]])}
        <clipPath id="${p}-clip"><path d="${shape.d}"/></clipPath></defs>
      <ellipse cx="170" cy="122" rx="160" ry="5" fill="#000" opacity=".16" filter="url(#${p}-soft)"/>
      <rect x="156" y="57" width="${nut - 156}" height="17" rx="2" fill="url(#${p}-${darkBoard ? (sup ? "rose" : "laurel") : "maple"})" stroke="${darkBoard ? "#0b0705" : "#9c8558"}" stroke-width=".7"/>
      ${grain}${fretLines}${dots}
      <rect x="156" y="57" width="${nut - 156}" height="3" fill="#fff" opacity=".18"/>
      <rect x="${nut - 1}" y="57" width="2.4" height="17" fill="#f4f1e6" stroke="#cfc9b4" stroke-width=".3"/>
      ${head}${tuners}
      <path d="${shape.d}" fill="url(#${p}-body)"/>
      <g clip-path="url(#${p}-clip)">
        <path d="${shape.d}" fill="url(#${p}-shine)"/>
        <ellipse cx="72" cy="28" rx="70" ry="9" fill="#fff" opacity=".16" transform="rotate(-6 72 28)"/>
        <path d="${shape.d}" fill="none" stroke="#000" stroke-opacity=".35" stroke-width="5"/>
      </g>
      <path d="${shape.d}" fill="none" stroke="${shape.edge || "rgba(0,0,0,.6)"}" stroke-width="${shape.edge ? 2.2 : 1.2}"/>
      ${shape.guard ? `<path d="${shape.guard}" fill="#000" opacity=".25" transform="translate(.6 1)"/>
        <path d="${shape.guard}" fill="${shape.guardFill}" stroke="rgba(0,0,0,.3)" stroke-width=".7"/>
        <path d="${shape.guard}" fill="url(#${p}-guard)"/>${guardScrews}` : ""}
      ${hardware}${knobsAt.map(ctrlKnob).join("")}${pk}${strings}`, "art guitar", g.name);
  }

  // --- small line icons (24 x 24) -------------------------------------------------------------------
  const ICONS = {
    start: "M4 11 L12 4 L20 11 M6 9.5 V20 H18 V9.5 M10 20 v-5 h4 v5",
    make: "M12 3 v4 M12 17 v4 M3 12 h4 M17 12 h4 M6 6 l2.5 2.5 M15.5 15.5 L18 18 M6 18 l2.5-2.5 M15.5 8.5 L18 6",
    open: "M3 7 a2 2 0 0 1 2-2 h4 l2 2 h8 a2 2 0 0 1 2 2 v8 a2 2 0 0 1-2 2 H5 a2 2 0 0 1-2-2 Z",
    translate: "M4 8 h13 l-3-3 M20 16 H7 l3 3",
    irs: "M3 12 h3 l2-7 3 14 3-10 2 5 h5",
    library: "M5 4 v16 M10 4 v16 M15 5 l4 15",
    theme: "M12 3 a9 9 0 1 0 0.01 0 Z M12 3 V21 M12 7.5 h5.5 M12 12 h7.5 M12 16.5 h5.5",
    download: "M12 4 v11 M7 10 l5 5 5-5 M5 20 h14",
    send: "M4 12 L20 4 L14 20 L11 13 Z",
    trash: "M5 7 h14 M9 7 V4 h6 v3 M7 7 l1 13 h8 l1-13",
    drag: "M9 6 h.01 M15 6 h.01 M9 12 h.01 M15 12 h.01 M9 18 h.01 M15 18 h.01",
    guitar: "M14 10 l6-6 M17 4 l3 3 M10 11 a4 4 0 1 0 3 3 l1-1 -3-3 Z",
    link: "M10 14 a4 4 0 0 0 6 0 l3-3 a4 4 0 0 0-6-6 l-1 1 M14 10 a4 4 0 0 0-6 0 l-3 3 a4 4 0 0 0 6 6 l1-1",
  };
  const icon = (name, cls = "icon") => svg("0 0 24 24", `<path d="${ICONS[name] || ""}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>`, cls);

  // --- a block's control panel, big: the knobs turn and the faders slide with the settings ----------
  // ctrls: [{i, name, kind: "rot"|"sel"|"fader", f: 0..1}]. Each control is <g class="fk" data-i>;
  // the page turns .fk-turn (rotate) and slides .fk-slide (translateY) with CSS, so they animate.
  function face(b, ctrls) {
    const fam = family(b.type, `${b.role || ""} ${b.category || ""} ${b.model || ""}`);
    const words = `${b.model || ""} ${b.based_on || ""}`;
    const ampish = fam === "amp" || fam === "cab";
    const aLook = ampish ? (lookFor(AMP_MODEL_LOOKS, words) || { tolex: "#1c1c1f", panel: "#2a2a2e", grille: "#555", knob: "#e9e4d8", pipe: "#bbb" }) : null;
    const pl = ampish ? null : pedalLook(fam, words);
    const p = pre();
    const rots = ctrls.filter((c) => c.kind !== "fader"), fads = ctrls.filter((c) => c.kind === "fader");
    const cols = Math.max(1, Math.min(6, rots.length));
    const rows = Math.ceil(rots.length / cols);
    const cw = 58, ch = 66, fw = 30, fh = 96;
    const W = Math.max(cols * cw, fads.length * fw) + 24;
    const H = 26 + rows * ch + (fads.length ? fh + 8 : 0) + 8;
    const panel = ampish ? aLook.panel : pl.body;
    const ink = ampish ? (parseInt(panel.slice(1), 16) > 0x888888 ? "#1d1d1f" : "#f1ede4") : pl.ink;
    const knobCol = ampish ? aLook.knob : null;
    const label = (s) => esc(String(s).length > 9 ? String(s).slice(0, 8) + "." : s);
    const ticks = (r) => Array.from({ length: 11 }, (_, t) => {
      const a = (angle(t / 10) - 90) * Math.PI / 180;
      return `<line x1="${(Math.cos(a) * (r + 3)).toFixed(2)}" y1="${(Math.sin(a) * (r + 3)).toFixed(2)}" x2="${(Math.cos(a) * (r + (t % 5 ? 5 : 7))).toFixed(2)}" y2="${(Math.sin(a) * (r + (t % 5 ? 5 : 7))).toFixed(2)}" stroke="${ink}" stroke-opacity=".55" stroke-width="${t % 5 ? .8 : 1.3}"/>`;
    }).join("");
    const rot = (c, n) => {
      const x = 12 + (n % cols) * cw + cw / 2, y = 26 + Math.floor(n / cols) * ch + 24, r = 15;
      const fill = knobCol ? `url(#${p}-k${knobCol.slice(1)})` : `url(#${p}-knob)`;
      const ptr = knobCol && parseInt(knobCol.slice(1), 16) > 0x999999 ? "#222" : "#fff";
      const pointer = c.kind === "sel"
        ? `<path d="M0 ${-r - 2} L4 -2 L-4 -2 Z" fill="${fill}" stroke="#000" stroke-opacity=".5" stroke-width=".6"/>`   // a chicken-head selector
        : "";
      return `<g class="fk" data-i="${c.i}" transform="translate(${x} ${y})">
          <circle r="${r + 9}" fill="transparent"/>${ticks(r)}
          <circle cy="2" r="${r + .8}" fill="#000" opacity=".35"/>
          <g class="fk-turn">${pointer}
            <circle r="${r}" fill="${fill}" stroke="#000" stroke-opacity=".6" stroke-width=".7"/>
            ${[...Array(24)].map((_, t) => { const a = t * Math.PI / 12; return `<line x1="${(Math.cos(a) * r * .86).toFixed(2)}" y1="${(Math.sin(a) * r * .86).toFixed(2)}" x2="${(Math.cos(a) * r).toFixed(2)}" y2="${(Math.sin(a) * r).toFixed(2)}" stroke="#000" stroke-opacity=".28" stroke-width=".8"/>`; }).join("")}
            <circle r="${r * .7}" fill="${knobCol ? "none" : `url(#${p}-knobTop)`}" stroke="#fff" stroke-opacity=".12" stroke-width=".6"/>
            <line y1="${-r * .25}" y2="${-r * .9}" stroke="${ptr}" stroke-width="2.4" stroke-linecap="round"/>
          </g>
          <ellipse cx="${-r * .35}" cy="${-r * .45}" rx="${r * .4}" ry="${r * .22}" fill="#fff" opacity=".2" pointer-events="none"/>
        </g>
        <text x="${x}" y="${y + r + 20}" font-size="8.5" font-weight="700" letter-spacing=".4" text-anchor="middle" fill="${ink}" opacity=".85" font-family="system-ui, sans-serif">${label(c.name).toUpperCase()}</text>`;
    };
    const fy = 26 + rows * ch;
    const fx0 = 12 + (W - 24 - fads.length * fw) / 2;
    const fader = (c, n) => {
      const x = fx0 + n * fw + fw / 2;
      return `<g class="fk fader" data-i="${c.i}" transform="translate(${x} ${fy + 8})">
          <rect x="-12" y="-6" width="24" height="${fh - 10}" fill="transparent"/>
          <rect x="-1.6" y="0" width="3.2" height="70" rx="1.6" fill="#000" opacity=".55"/>
          <line x1="-7" x2="7" y1="35" y2="35" stroke="${ink}" stroke-opacity=".4"/>
          <g class="fk-slide"><rect x="-8" y="-4" width="16" height="8" rx="1.6" fill="url(#${p}-chromeR)" stroke="#222" stroke-width=".6"/>
            <line x1="-6" x2="6" y1="0" y2="0" stroke="#222" stroke-width="1"/></g>
        </g>
        <text x="${x}" y="${fy + fh}" font-size="7.5" font-weight="700" text-anchor="middle" fill="${ink}" opacity=".85" font-family="system-ui, sans-serif">${label(c.name.replace(/\s*hz$/i, "").replace(/khz$/i, "k"))}</text>`;
    };
    const bodyFill = ampish ? `url(#${p}-tol)` : `url(#${p}-body)`;
    return svg(`0 0 ${W} ${H}`, `<defs>${ampish ? ampDefs(p, aLook) : kit(p)}
        ${ampish ? "" : lin(`${p}-body`, [[0, shade(panel, .2)], [.5, panel], [1, shade(panel, -.25)]])}
        ${lin(`${p}-pan`, [[0, shade(panel, .22)], [.5, panel], [1, shade(panel, -.22)]])}</defs>
      <rect x="1" y="2" width="${W - 2}" height="${H - 2}" rx="10" fill="#000" opacity=".25"/>
      <rect x="1" y="1" width="${W - 2}" height="${H - 3}" rx="10" fill="${bodyFill}"/>
      ${ampish ? `<rect x="7" y="7" width="${W - 14}" height="${H - 15}" rx="4" fill="url(#${p}-pan)" stroke="#000" stroke-opacity=".5"/>
        <rect x="7" y="7" width="${W - 14}" height="1.2" fill="#fff" opacity=".35"/>` : ""}
      <rect x="1" y="1" width="${W - 2}" height="${H - 3}" rx="10" fill="url(#${p}-shine)" opacity=".55"/>
      <rect x="1" y="1" width="${W - 2}" height="${H - 3}" rx="10" fill="none" stroke="#000" stroke-opacity=".45"/>
      <text x="16" y="21" font-size="10" font-weight="800" letter-spacing=".8" fill="${ink}" opacity=".9" font-family="system-ui, sans-serif">${esc(String(b.model || "").toUpperCase())}</text>
      ${led(p, W - 18, 17, 3, "#ff3b30", b.on !== false)}
      ${rots.map(rot).join("")}${fads.map(fader).join("")}`, "art face", `${b.model || ""} controls`);
  }

  // A block of any device as a picture: amp and cab get their own drawings.
  function block(b, opts = {}) {
    const fam = family(b.type, `${b.role || ""} ${b.category || ""} ${b.model || ""}`);
    const knobs = Array.isArray(b.knobs) && b.knobs.length ? b.knobs.filter((k) => k.editable !== false).map(frac) : null;
    if (fam === "amp") return amp(b.model || "", { ...opts, basedOn: b.based_on || "", knobs });
    if (fam === "cab") return cab(b.model || "", opts);
    return pedal(fam, { ...opts, title: b.model || "", basedOn: b.based_on || "", knobs });
  }

  return { el, svg, family, look: (f) => LOOK[f] || LOOK.other, pedal, amp, cab, device, guitar, icon, block, face, frac, angle, FAMILIES: Object.keys(LOOK) };
})();
