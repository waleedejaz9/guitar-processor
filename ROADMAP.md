# Roadmap

Legend: ✅ done · 🔨 in progress · ⏳ waiting on input · ⬜ not started

Devices in order: **Hotone Ampero MP-100** → **Zoom G1X On** → Line 6 POD Go.

## Build order
Item numbers stay fixed; this is the order they get built in.

1. **First working patch:** #7 ✅ → #6 ✅ → #4 ✅ → #9 ✅ → #3 (finish when calibration data arrives). Milestone: import a generated patch and play it.
2. **Assistant:** #8 ⏳ → #11 ✅ → #13 ✅ → #12 ✅ → #10 ✅. Milestone: "worship pack for my Tele" → patches usable live.
3. **Website:** #15 ✅ → #14 ✅ → #16 ✅.
4. **Friends' gear:** #19 Zoom G1X On → #20 → #21 → #17–18 → #22 POD Go.
5. **Audio:** #23 → #24.

## Phase 1: Ampero core
| # | Feature | Status |
|---|---|---|
| 1 | Read and write `.prst` patch files (`ampero/prst.py`) | ✅ |
| 2 | Model and knob catalog for firmware 4.0 / 4.1 (`ampero/catalog/ampero.json`) | ✅ |
| 3 | Finish decoding: model numbering (mostly done, `ampero/catalog/ids.json`), User IR names ✅, tempo ✅; clean amps mostly placed, acoustic #192+, bass #160+ (tentative); left: Black Twin/Baseman/Emperor confirmation, which file format Editor 1.3.2 saves, cab knob order, CTRL function and pedal start mode, patch volume, newer format versions (0x30–0x43) | 🔨 |
| 4 | Patch checker: knob ranges, models missing on a firmware, format version, before import (`ampero/check.py`) | ✅ |
| 5 | Gear tags on every model: real gear, family, gain level, voicing. Feeds tone choices and cross-device translation (`gear/taxonomy.json`, `gear/validate.py`) | ✅ |

## Phase 2: Patch generator
| # | Feature | Status |
|---|---|---|
| 6 | Guitar profiles (Squier Tele, Strat with Mexican pickups, Jackson with EMG 81/85): input level and EQ correction per pickup (`guitars/`) | ✅ |
| 7 | Tone recipe format: describes a tone without tying it to one device (`recipe/`) | ✅ |
| 8 | Plain-language request → tone recipe (Claude API, `recipe/generate.py`). Built and tested offline; first live run waits on API credits | ⏳ |
| 9 | Tone recipe → Ampero `.prst` with a choices report (`ampero/write.py`; sample output in `patches/`). Not written yet: cab mic/cuts, patch volume, CTRL/EXP (#3, #12) | ✅ |
| 10 | Patch packs (e.g. worship pack: ambient clean, dotted-8th delay, shimmer, rhythm clean) — `recipe/pack.py`, `packs/tele-worship.json`, recipes in `recipe/library/` | ✅ |
| 11 | Delay times set from a song's tempo (BPM): `--bpm` on recipes and patches, `ampero/retempo.py` for finished patches, tap-to-measure. Exact ms with Sync off; Sync's note-value encoding to confirm on the device (#3) | ✅ |
| 12 | Footswitch setups: solo boost on CTRL, swells on the expression pedal. CTRL targets, EXP 1/2 targets (range, curve) and volume-pedal range decoded and written; to confirm on the device. Not decoded: CTRL function, pedal start mode | ✅ |
| 13 | Quick fixes: "too harsh", "too boomy", "too much gain" → adjusted patch, new version (`recipe/fix.py`, 18 fixes, works on recipes and `.prst`) | ✅ |

## Phase 3: Website
| # | Feature | Status |
|---|---|---|
| 14 | Pick device, firmware and guitar, describe the tone → download the patch ("Make a patch" in `web/`; saved tones work now, described tones need #8 credits) | ✅ |
| 15 | Upload a patch → plain-English breakdown → tweak → download (`web/`, run `python web/server.py`) | ✅ |
| 16 | Library: save, version and rate patches, share with friends (`web/library.py`; SQLite, share links, browser player key; real accounts and hosting still to decide) | ✅ |

## Phase 4: IRs
| # | Feature | Status |
|---|---|---|
| 17 | Convert IRs to the format Ampero accepts (sample rate and length) (`ir/convert.py`, IRs tab: any WAV/zip → 24-bit / 44.1 kHz / mono / 1024 points) | ✅ |
| 18 | Suggest IRs: include free ones where the license allows, link to paid ones (`ir/suggest.py`, `ir/sources.json`: 21 checked packs; none may be shared, so all are links) | ✅ |

## Phase 5: Other devices and translation
| # | Feature | Status |
|---|---|---|
| 19 | **Zoom G1X On** support: patches sent over USB MIDI from the browser (`zoom/`; G1 On too; encoder checked against a patch a real G1X On accepted; a few knob encodings and the PEDAL effects still need a real pedal, see `zoom/README.md`) | ✅ |
| 20 | Translate a patch to another device, with a "what you're missing" report (closest amp/cab, gear that would close the gap) (`recipe/translate.py`, Translate tab; Ampero ↔ Zoom G1X On / G1 On, including a patch read from the pedal) | ✅ |
| 21 | Translate a patch to another guitar (e.g. Tele patch → EMG Jackson) (`guitars/profile.py` move(); Translate tab "Guitar" section, with or without a device change) | ✅ |
| 22 | Line 6 POD Go support (`.pgp` files) | ✅ |

## Phase 6: Audio
| # | Feature | Status |
|---|---|---|
| 23 | Song link (YouTube / Instagram reel) → tone. Step 1: the link's title and channel (oEmbed, no download) → Claude designs the tone → patch (needs #8 credits). Step 2: a clip you record or own → analysed for gain, EQ, reverb and delay. Downloading audio from YouTube or Instagram breaks their terms, so it isn't done | ⬜ |
| 24 | Automatic matching: record the Ampero over USB audio, compare with a target tone, adjust the EQ | ⬜ |

## Phase 7: Pictorial site
| # | Feature | Status |
|---|---|---|
| 25 | Zoom MIDI connection edge cases: unplugged mid-way, port held by Zoom Guitar Lab, silent pedal, other Zoom models, double clicks, overlapping sends, insecure (http LAN) page; page explains why only the Zoom can be read off the pedal | ✅ |
| 26 | Pictures everywhere: drawn icons for every effect type, amp, cab, device and guitar (`web/static/art.js`, the site's own SVG art; manufacturers' photos are copyrighted), colour themes (Auto, Light, Dark, Stage, Tweed) | ✅ |
| 27 | Pictorial signal chain: pedalboard in the editor with drag and drop to reorder (all three devices), add from the tray, drag to Remove; footswitches on the pictures; stand-ins outlined (`web/static/pictures.js`, `order` edit in `patch_api.py` / `device_edit.py`) | ✅ |
| 28 | Pick device, guitar and pickup by picture: device cards, guitar cards (click or drag onto the stage), clickable pickups and a pickup switch with a draggable lever | ✅ |
| 29 | Translate before → after: both chains as pictures with lines between matching parts (green same gear or family, amber same kind, red stand-in), left-out parts crossed out | ✅ |
| 31 | Realistic drawings: product-illustration shading for every pedal, amp, cab, device and guitar (gradients, chrome, tolex, grille cloth, gloss, glowing LEDs), still interactive and themed | ✅ |
| 32 | Easier for every player: Start page of use cases; saved tones as tiles with role chips; editor header names the device and the patch's origin; convert a patch for another pedal from the editor; Translate asks which processor the patch is on; Auto pickup toggle | ✅ |
| 33 | Guitar Rig-style browser: every model on the device beside the board, grouped by the manual's categories, search, click or drag to add; tray grouped by family | ✅ |
| 35 | Hands-on gear: every block in the editor drawn as its own panel whose knobs turn and faders slide with the settings (drag them too); pedals and amps coloured after the gear each model is based on (no logos); model pictures in the browser; "Get it on the pedal" steps and a slot-by-slot settings card with dials for every device; live rig on Start, patch cables, stomp press | ✅ |
| 34 | UI QA agent (`.claude/agents/ui-qa.md` + `tests/ui/screenshot.mjs`): screenshots every flow, reports and applies usability fixes | ✅ |
| 36 | Helix import: Line 6 Helix / HX Stomp / Helix Native presets (.hlx) as a Translate source (podgo/helix.py lays them out the POD Go way: both DSPs, amp + its cab, parallel paths in series, both footswitch/pedal layouts); Helix-only models reported as unread | ✅ |
| 37 | Guitar Rig 6 import (.ngrr): waits on sample presets from the user (format unpublished) | ⬜ |
| 30 | Friends' tone swaps: share link with a picture card, "borrow this tone" onto your device and guitar in one click, tone requests | ⬜ |

