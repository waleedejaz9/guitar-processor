# Patch Lab (website)

Run it locally:
```
python web/server.py            # then open http://127.0.0.1:8000
python web/server.py --port 8080 --host 0.0.0.0   # reachable from other devices on your network
python web/server.py --db D:/backup/library.db    # library file somewhere else (default data/library.db)
```
It needs only Python's standard library; nothing to install.

Three views: **Make a patch** (#14), **Open a patch** (#15) and **Library** (#16).

## Make a patch (#14)
1. **Gear:** pick the device (Ampero, Zoom G1X On, Zoom G1 On or Line 6 POD Go), the firmware at the top right, your guitar and a pickup. "Whatever suits the tone" uses the tone's own pickup. If your guitar doesn't have that position, the closest one is used, for example a Strat middle+bridge tone on the Tele uses neck+bridge.
2. **Tone:** start from a saved tone (`recipe/library/**` and `recipe/examples/`, with a filter), or describe it in words. Words go to Claude (`recipe/generate.py`) and need an API key with credits; without them the page says so and saved tones still work.
3. **Extras:** a patch name, the song tempo, and an "Adjust" quick fix applied before writing.

The result shows the summary, each block with the model chosen and why (plus any compromise), what was adjusted for your guitar, CTRL and pedal assignments, and what to set by hand. From there you can:
- download the `.prst`;
- download the recipe (`.json`, the device-neutral version);
- open the patch straight in the editor below to tweak it.

For a **Zoom G1X On / G1 On**:
- the result card has a "Send it to the pedal" section instead of a file;
- connect the pedal by USB, then **Send to pedal** (it plays at once) or **Load there** (it switches to the memory you pick first);
- to keep the patch, press the pedal's store button;
- "The pedal feeds" sets the amp's OUT (LINE for headphones, a PA or a full-range speaker);
- the name is cut to 10 characters.

This needs Chrome or Edge, because they have Web MIDI, and permission to use MIDI devices with SysEx. See `zoom/README.md`.

For a **Line 6 POD Go** (#22):
- the result card has **Download preset (.pgp)**: import it with POD Go Edit (firmware 2.50 or newer), then save;
- the preset keeps POD Go's stock layout (Volume, Wah, FX Loop, Amp, Cab, Preset EQ) plus up to four effects, with footswitches FS1… on the effects;
- a rough DSP total is shown; the name is cut to 16 characters. See `podgo/README.md`.

The guitar and device choices are remembered in the browser.

## Open a patch: upload → breakdown → tweak → download (#15)
Drop an Ampero `.prst`, a POD Go `.pgp` or a Zoom `.zoom.json` on the page (Zoom and POD Go are covered below) and you get:
- **What this patch is:** one paragraph covering the amp and its gain character, the effects that are on, what's off at load and what CTRL brings in, and the tempo. Below it are the file format and the patch checker's findings.
- **Signal chain:** the blocks in signal order. Each card has an on/off switch, the model, the gear it's based on (only when the manufacturer names it), a sentence about what it does, and its knobs in the units the device shows (0–100, ms, dB, Off/On...).
- **Footswitch and pedal:** what CTRL toggles, and what the built-in pedal or EXP 2 moves.

You can change:
- the name and the tempo (delays set to a note value follow the tempo);
- any knob whose storage is known;
- whether a block is on or off;
- a block's model, from the models whose number is confirmed (knobs reset to defaults, and a pedal assignment to the old model is removed);
- the sound, with a quick fix ("a bit harsh", "too much reverb").

Every change is listed. Things the file can't hold yet (cab mic and cuts, patch volume) go under "do these by hand". Undo and "Back to original" work at any point. Download saves the current version as `<name>.prst`. The uploaded file itself is never changed.

What's read-only, and why:
- **Cab knobs:** their order isn't decoded yet, so they're shown raw.
- **Knobs whose stored range is only partly known:** for example, some pitch and EQ-frequency knobs.
- **A synced delay's Time:** it holds a note-value code. Turn Sync off to get a time in ms. The note is a best guess until it's confirmed on the device.
- **Blocks whose model number is unknown, or whose knob count doesn't fit the model:** the number may be mapped wrong.

### Zoom and POD Go patches in the editor
The editor works out the device from the file and offers only that device's own models. No Ampero models appear for a Zoom or POD Go patch.
- **Zoom G1 On / G1X On (`.zoom.json`):** the pedal has no patch file of its own; it's edited over USB MIDI. `.zoom.json` is this site's file: the patch plus the guitar it was made for. You get five slots, FX1 to FX5. An empty slot can take any effect the site can send, and "(none)" removes one. Names are up to 10 characters. The patch stores no tempo, so delays are set in ms. "Send to pedal" plays the edited patch on a connected pedal, and Download saves `.zoom.json`.
- **Line 6 POD Go (`.pgp`):** Blocks 1 to 10 in signal order. Stock blocks (volume, wah, FX loop, amp, cab, preset EQ) swap only within their own kind. The four free blocks take any effect, and only free blocks can be removed. Footswitch (FS1–FS6, toe switch) and snapshot assignments are kept. Download saves `.pgp` for POD Go Edit.
- The Ampero firmware picker only matters to Ampero patches, so it's hidden for the others. Saving to the library is Ampero-only for now.

Made or translated patches open straight in the editor ("Open in editor" on each device's card).

### Highlighted blocks: what the device doesn't have
When a patch is made or translated, a block that isn't what the tone asked for is highlighted. This shows up in "What was chosen" and in the editor's block cards and chain:
- **amber, "same kind":** the device has no such model, so a different model of the same kind of effect stands in (another compressor, its own graphic EQ);
- **red, "stand-in":** the device has nothing of that kind, so a related effect stands in (an auto-wah for a filter);
- **red, "left out":** nothing could go in, and the reason is given (no such effect, or no free block left).

For a translation the original model is named ("stands in for the Comparoma 4"). Picking a model by hand clears the highlight on that block.

## Library (#16)
- **Save:** "Save to library" from a new patch (the recipe is kept with it) or from the editor. Saving again from the editor adds a **new version**, with the change list as its note. Every version is kept and can be downloaded or opened in the editor.
- **Find:** search by title, guitar or description.
- **Share:** tick "Share with a link" to get a link. Anyone with the link can see the versions, download them, open them in the editor, rate the patch (1–5 stars and a note) and save a copy into their own library. Untick to make it private again; the link then stops working. Copies stay with whoever saved them.
- **Who you are:** there are no accounts yet. Each browser makes a private random **player key**, and the library belongs to that key; the server stores only its SHA-256. "Use this library on another device" copies the key to another browser. If the key is lost, the library can't be reached, so copy it somewhere safe. Your **name** is what friends see.
- **Storage:** one SQLite file, `data/library.db` (or `--db path`). Back it up by copying the file while the server is stopped.

## Translate (#20)
Moves a patch to another device, with a "What you're missing" report.
1. **The patch:** choose an Ampero `.prst` (it is read with the firmware chosen at the top right), a POD Go `.pgp` exported from POD Go Edit, or a `.zoom.json` saved from this site. You can also press **Read from Zoom pedal** to read the patch playing on a connected G1 On / G1X On. A patch open in the editor has a **Translate…** button too.
2. **Translate to:** Ampero, Zoom G1X On, Zoom G1 On or POD Go, plus an optional name. POD Go to POD Go keeps the same models.
   An optional **quick fix** ("a bit harsh", "too much reverb"…) tweaks the translated patch; the original file is never changed.
3. **Guitar (optional, #21):**
   - **Made on:** the guitar and pickup the patch was set up for. If you leave it unknown, a medium passive humbucker is assumed. A `.zoom.json` saved from this site fills it in.
   - **Play it on:** move the patch to that guitar. Gain, EQ and gate are re-corrected, and the report says what the new pickups can't reproduce. Choose the same device to change only the guitar.

The result is the usual patch card for the target device: download the `.prst`, or send to the pedal. It also has a **What you're missing** card:
- each part of the original next to what the target got, rated as the same gear, the same family, the same kind of effect, a stand-in, or missing;
- an overall model-match score;
- gear that would close the gap (for example "a Dunlop CryBaby pedal in front of the Zoom G1X On", or an IR loader for a User IR);
- the footswitch and pedal moves that don't carry over.

Without a guitar choice, settings stay as they were for the guitar the patch was made on. Off blocks that nothing turns on are left out. See `recipe/translate.py`.

## IRs (#17, #18)
Drop cab IRs (WAV files or a zipped pack) and get files the Ampero loads: 24-bit / 44.1 kHz / mono / 1024 points. Each file lists what changed and warns about tails cut off or two-mic stereo files. Download the IRs one by one or as a zip, then load them into User IR slots with Ampero Editor. See `ir/README.md`.

**Find IRs for a cab** (#18): pick one of the Ampero's cabs and get IR packs of that cab, free ones first, linked to the maker's page. Make and Translate results also show an **IRs for this tone** card. API: `GET /api/ir/cabs`, `POST /api/ir/suggest {cab}` or `{family, group, size}`; make and translate results carry `irs: {want, words, free, paid, how}`.

This route takes up to 24 MB of files per request; every other route keeps the 256 KB limit.

### Sharing with friends: where the site runs
A share link only works for people who can reach your server:
- **Same Wi-Fi:** run `python web/server.py --host 0.0.0.0`, open the site on your laptop's network address (e.g. `http://192.168.1.20:8000`), and share from there so the links carry that address.
- **Anywhere:** host it on a small server (any VPS works; it's one Python process and one file) behind HTTPS. Until there are real accounts, keep it to people you know: anyone who can reach it can create a library.

## Pictures, themes and the pedalboard (#26-#29)
Everything is drawn by the site itself (`static/art.js`, SVG): a stompbox for each kind of effect, amps (combo or head), cabs (1, 2 or 4 speakers), the three devices and the guitars. They're shaded like product illustrations (gradients, chrome footswitches and knobs, tolex and grille cloth, glossy finishes, glowing LEDs) but stay interactive and follow the theme. No photos or logos are used, since manufacturers' pictures are copyrighted.
- **Themes:** Auto (follows the system), Light, Dark, Stage and Tweed, from the header. The choice is kept in the browser.
- **Make a patch:** click a device card, a guitar card, and a pickup. You can click the pickup in the picture, click a position on the switch, or drag the switch lever. The **Auto** toggle leaves it to the tone (in Translate: "Not sure" for the original guitar, "Same as before" for the new one); with Auto on, no switch position is shown as picked. Drag a device card onto a finished patch to remake the same tone for that device.
- **Editor pedalboard:** the chain as pedals.
  - Drag a pedal to move it; ◀ ▶ (or Alt+arrow keys) do the same without dragging.
  - Click a pedal's footswitch to switch it on or off, and click the pedal to jump to its knobs.
  - Drag an effect from the tray into an empty slot, or onto a pedal to replace it; clicking a tray effect adds it to the first free slot.
  - Drag a pedal to Remove (Delete key too). Blocks a device can't remove (the Ampero's nine, POD Go's stock blocks) are switched off instead.
  - Reordering works on all three devices. On the POD Go, footswitches and pedal assignments follow their block.
- **Browser:** beside the board (like Guitar Rig's), every model the device has, grouped by the categories in its manual and listed in signal-chain order, with a search box. Click a model to add it (a free slot first, else it replaces that kind of effect, after asking), or drag it onto a pedal. Models already in the patch are marked "in use". The tray groups its effect families the same way (Dynamics, Drive, Filter & wah, Amp & cab, Modulation, Pitch & synth, Delay & reverb, EQ & utility).
- **Editor header:** the device the patch is for, where it came from (a saved tone, a translation, a library version or a file), and **Convert it for another pedal**: one click translates the patch for another device, e.g. a friend's.
- **Results:** the made patch as a chain of pedals. A translation shows **before → after**: the original chain above, the new one below, with a line from each part to what plays it now (green same gear or family, amber same kind, red stand-in). Parts left out are crossed out.

Security: the server sends a strict Content-Security-Policy (only the site's own scripts and styles), no-referrer, no framing. Unexpected server errors come back as a plain 500 rather than a dropped connection.

## Start page and saved tones
- **Start** (the home page) lists everyday jobs, each opening the right tool already set up: get a song's tone, start from a ready tone, play a friend's patch on my pedal, move a patch to another guitar, fix a patch that sounds wrong, fit delays to a tempo, put a tone on a Zoom pedal, share a tone, find IRs.
- **Saved tones** (Make a patch) are small picture tiles with role chips (Ambient, Heavy, Lead, Rhythm) and a search; the full description shows only for the picked tone.
- **Translate, step 1** asks which processor the patch is on now. The Zoom can be read straight off the pedal; for the Ampero and POD Go the panel walks through exporting the file from their editor apps, and a file can be dropped on it.

## IRs per device
The IRs page asks which device you have. The Ampero gets its exact format converted here. The POD Go needs no conversion: POD Go Edit trims imported IRs to 1,024 samples itself (POD Go manual), so the page shows its steps. The Zoom G1 On / G1X On can't load IRs: use an IR loader after it with the amp's CAB set to OFF.

## UI QA
`.claude/agents/ui-qa.md` is a Claude Code agent that screenshots every page and flow (`node tests/ui/screenshot.mjs <url> <out.png> [width] [js] [waitMs] [theme]`, headless Chrome), reviews them as a player would use them and reports fixes; asked to, it applies them and re-checks.

## Layout
- `patch_api.py` — read and tweak an Ampero patch: `describe(bytes)`, `apply(bytes, edits)`, `meta()`.
- `device_edit.py` — the same for Zoom (`.zoom.json`) and POD Go (`.pgp`) patches; `detect(bytes)` picks the device, and `/api/describe` and `/api/apply` route by it.
- `make_api.py` — make: `library()`, `guitars()`, `make(spec)`, `translate(body)` (#20), and `zoom_plan(body)` / `zoom_decode(body)` for the Zoom MIDI messages.
- `ir_api.py` — IR conversion (`/api/ir/convert`, using `ir/convert.py`).
- `library.py` — the library store (SQLite): patches, versions, ratings, sharing.
- `library_api.py` — library routes (`/api/library/...`); the player key comes from the `X-Player-Key` header.
- `server.py` — a thin HTTP layer: `GET /api/meta`, `GET /api/tones`, `POST /api/make`, `POST /api/translate`, `POST /api/ir/convert`, `POST /api/zoom/sysex`, `POST /api/zoom/decode`, `POST /api/describe`, `POST /api/apply`, `/api/library/...`. Patches travel as base64 and the server keeps no state.
- `static/` — the page (no build step, no libraries). `static/zoom-midi.js` finds the Zoom pedal and sends the messages the server builds; `art.js` draws every picture; `pictures.js` runs the device and guitar pickers, the pedalboard and the result boards; `theme.js` sets the theme before the page paints.

Tests: `python tests/test_web.py`, `python tests/test_device_edit.py`, `python tests/test_frontend.py` (needs Node.js), `python tests/test_library.py`, `python tests/test_zoom.py`, `python tests/test_translate.py`, `python tests/test_ir.py`.

## Quick-fix banner and the "before" picture

- **Quick fix banner:** a quick fix (in the editor, on Make or on Translate) pops a banner at the side listing every change, knob by knob, old → new (▲/▼). In the editor the changed blocks light up, and a click on a line jumps to that block. A banner stays while the pointer is on it and fades after 20 s; the editor's Changes list and Undo still have everything.
- **Before → after:** the "before" row of a translation is the original patch exactly as its device shows it: every block, including ones that aren't carried over (a POD Go's volume pedal, wah, FX loop), with its real knob positions. `/api/translate` returns it as `source_dial`; each carried-over block names its `part`, which is how the lines are drawn. A Helix file has no picture of its own, so it's drawn from what was read.

## Hands-on gear (#35)

- **Panels that move.** Each block in the editor shows its own control panel (`Art.face`): knobs turn and EQ faders slide as the sliders change, with a little spring. Drag a knob or fader up or down to change it (Shift for fine moves); the slider, number and patch follow. The slider stays for keyboard and screen-reader use.
- **Looks from the original gear.** Pedals and amps take generic colours and shapes from what a model is based on: a green Tube Screamer-style box, Boss-style compact pedals with a footplate, slim MXR-style boxes, tweed, blackface, Vox, Marshall, Mesa and Orange-style amps. No logos or names, and no photos: product photos belong to their makers, and the page's CSP allows no outside images.
- **Real knob positions.** Board pedals, result boards and the settings card draw each knob where the patch has it.
- **Every device gets a "Get it on the …" card.** Only the Zoom accepts a patch straight from the browser (USB MIDI). The Ampero (Ampero Editor) and POD Go (POD Go Edit) cards give the three import steps.
- **Settings, slot by slot.** `/api/make` and `/api/translate` return `dial`: every block with its knobs, the same shape for each device. The result shows it with a drawing and a small dial per setting, to check after loading or to dial in by hand.
- **Browser pictures.** Each model has its drawing beside its name, drawn when its group opens.

## Helix presets (#36)

Translate step 1 has a **Line 6 Helix / HX** card: export a preset from HX Edit or Helix Native (.hlx) and drop it in. The site reads Helix presets but can't write them: it puts the tone on the Ampero, Zoom or POD Go. `podgo/helix.py` lays the preset out as one POD Go chain (DSP 1 then DSP 2, each amp followed by the cab its `@cab` names, parallel path B after path A) and `podgo/read.py` reads it; the model ids and units are the POD Go's. Helix models the POD Go catalog lacks are listed as unread and counted in "What you're missing". Opening a .hlx in the editor says to use Translate. `/api/meta` lists read-only `sources`; `/api/translate` takes `{"source": {"hlx": base64}}`.

Line 6 doesn't publish the format: the layout was taken from a community dump of Helix presets and MatchPatch's notes, and the test preset (`tests/fixtures/helix/test-crunch.hlx`) is hand-made. A real exported preset is the next check.

## Ampero MIDI check

The Ampero card has a "Look for the Ampero" check (`web/static/midi-probe.js`): the first step towards a Send button like the Zoom's. Hotone doesn't publish how Ampero Editor loads patches, so first we find out whether a browser can reach the unit at all. The check lists every MIDI port the browser sees. If one is named like the Ampero, it sends that port only the standard Universal Identity Request (`F0 7E 7F 06 01 F7`, which changes nothing) and records any answer for 1.5 s. "Copy the report" gives the result as text. If the Ampero shows up, the next step is a USB capture (USBPcap + Wireshark) of Ampero Editor importing a known .prst.

## Footswitch and pedal editor (Ampero)

The editor's "Footswitch and pedal" card sets the patch's own controls. The Ampero keeps these per patch, so a CTRL job added to one patch never reaches another.
- CTRL: toggle the blocks the CTRL footswitch switches.
- EXP 1: up to 4 knobs (and EXP 2 when the jack is set to a pedal), each with heel and toe values and a curve.
- Volume range: the built-in pedal's range when EXP 1 is off.

`POST /api/patch` takes `{"controls": {"ctrl": [...], "exp": [...], "volume": {...}}}` (web/patch_api.py `_set_controls`).

"My footswitch setup" records the player's GLOBAL layout in localStorage and lists the one-time steps:
- the EXP 2/FS mode and FS5/FS6 jobs;
- FS4 TAP set to CTRL, not to a "FX1..RVB ON/OFF" global, which switches the same slot in every patch.

That layout drives the editor's hints. For example, "your EXP1 on/off switch does nothing in this patch".

Not written: the CTRL Function setting (Module/Tap, Tap Tempo, EXP1 on/off). Its place in the .prst isn't decoded yet, so set it on the device.

## "Changed for your guitar" banner

When a saved tone is made on a different guitar from the one it was written for, `make()` returns `guitar_compare`: `{from, to, changes, why}`.
- Both versions are adapted with `guitars/profile.py adapt` and every setting that differs is listed, e.g. "amp gain 36 -> 56" or "eq 3 kHz +0 dB -> -2.5 dB".
- `why` gives the reasons: the output difference between the pickups, each pickup's EQ note, and their noise.

The page sends `compare_guitar` (the previous make's guitar) when the same tone is remade on another guitar, so the banner shows that step instead.

Translate with "Play it on" shows the same banner from the guitar move's changes and notes.

## Find more free IRs online

The "Find more free IRs online" button sits under the IR packs, both on a made patch and on the IRs tab. It starts a background search, `ir/online.py`:
- Claude uses web search and web fetch to find packs that are free on the maker's own page, and drops anything paid or without a link.
- The page polls `GET /api/ir/online?job=`; the player can keep using the site meanwhile.
- Results are cached for 30 days in data/ir_found.json and are marked "not hand-checked".
- Only the cab is sent, nothing about the player.
- It needs a Claude API key with credits; without one the button explains why it can't search.
