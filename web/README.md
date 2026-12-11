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
Drop an Ampero `.prst` on the page and you get:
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

## Layout
- `patch_api.py` — read and tweak: `describe(bytes)`, `apply(bytes, edits)`, `meta()`.
- `make_api.py` — make: `library()`, `guitars()`, `make(spec)`, `translate(body)` (#20), and `zoom_plan(body)` / `zoom_decode(body)` for the Zoom MIDI messages.
- `ir_api.py` — IR conversion (`/api/ir/convert`, using `ir/convert.py`).
- `library.py` — the library store (SQLite): patches, versions, ratings, sharing.
- `library_api.py` — library routes (`/api/library/...`); the player key comes from the `X-Player-Key` header.
- `server.py` — a thin HTTP layer: `GET /api/meta`, `GET /api/tones`, `POST /api/make`, `POST /api/translate`, `POST /api/ir/convert`, `POST /api/zoom/sysex`, `POST /api/zoom/decode`, `POST /api/describe`, `POST /api/apply`, `/api/library/...`. Patches travel as base64 and the server keeps no state.
- `static/` — the page (no build step, no libraries). `static/zoom-midi.js` finds the Zoom pedal and sends the messages the server builds.

Tests: `python tests/test_web.py`, `python tests/test_library.py`, `python tests/test_zoom.py`, `python tests/test_translate.py`, `python tests/test_ir.py`.
