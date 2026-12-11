# Ampero (MP-100) patch support

- `prst.py`: reads and writes `.prst` patch files. Run `python ampero/prst.py <file.prst> [4.0|4.1]` to print a patch with model and knob names. The default is firmware 4.0.
- `check.py`: checks patches before import. Run `python ampero/check.py [--firmware 4.0] [-v] files...`. It flags models the firmware doesn't have, knob values out of range, unmapped model numbers, a broken chain, a bad User IR slot and odd tempos. `-v` also lists info lines (tentative mappings, IR names). Exit code 1 if any file has errors.
- `write.py`: turns a tone recipe (`recipe/`) into a patch. Run `python ampero/write.py recipe.json [-o out.prst] [--firmware 4.0] [--pickup neck] [--allow-tentative] [--json report.json]`. It adapts the recipe to the guitar, picks a model per block (exact gear, then family, group, gain, voicing), sets the knobs, orders the chain, runs the checker and prints a report: what was matched, what was given up and why, and what to set by hand. It writes only models whose stored number is known. Numbers marked tentative are skipped unless `--allow-tentative` is given, since a wrong number loads a different model.
- `retempo.py`: re-times an existing patch for a song. Run `python ampero/retempo.py patch.prst --bpm 72 [--bpm 128 ...]`. It sets the patch tempo and moves each delay that sits on a note value (within 4%) to the same note value at the new tempo. Sync-on delays already follow the tempo; times that match no note value are left alone and reported. With several BPMs it writes one copy per tempo and adds " @72" to the names.
- `templates/base.prst`: the patch the writer fills in. It is the user's CLA-CLEAN-01, a 0x26 file known to load on firmware 4.0. Unknown regions (CTRL assignments, patch volume) come from it unchanged.
- `catalog/ampero.json`: every model and parameter from the V4.1 manual's effect list (FX 83, AMP 76, NR 3, CAB 71, EQ 7, DLY 21, RVB 10), with the real gear each model is based on. The 13 models that firmware 4.1 added are tagged `"added_in": "4.1"`; `load_catalog("4.0")` drops them:
  - FX drives: Blues Butter, Magic T, Prince of Drive, Behemoth M, Basshammer 1/2
  - Amps: Brown King Clean/Drive, Silver Master, Tang A30 Clean/Drive, Dumbell Drive
  - Delay: Ambience

  Each sits at the end of its category in the manual. That fits the firmware appending them, and it supports the 4.0→4.1 change list, which came from a ChatGPT summary of Hotone's release notes and was not checked against Hotone directly.

## Gear tags
Each catalog model has a `tags` object using the device-neutral vocabulary in `gear/taxonomy.json`: type, family, group, gain (0-4), voicing, instrument. Run `python gear/validate.py` after editing tags.

Where the tags come from:
- **From the manual:** type, and family for every model where the manual names the real product.
- **Judgment calls:** gain, voicing, group, and `likely_gear`, set from general knowledge of the real gear. `likely_gear` marks a real product the manual describes but doesn't name (e.g. "3-knob blue blues overdrive" → Boss BD-2). Never show it to users as fact.

## File format
Layout notes are in the docstring at the top of `prst.py`. A decode followed by an encode gives back the identical file. No checksum was found.

## Model numbers: status
The stored model number is **not** the position in the manual. Each module splits its numbers into blocks, one per category, and **each FX slot has its own layout**: #0 is Comprosso in FX1, Green Drive in FX2 and Aozora Chorus in FX3. `catalog/ids.json` holds every rule with its confidence and the sample patches behind it; `prst.py` uses it.

Worked out from 17 patches in `samples/` and about 60 public patches from guitarpatches.com (analysed locally, not stored in the repo):
- **Confirmed:** FX1 compressors/boosts, FX2 drives, FX3 modulation, NR, EQ, DLY, RVB, factory cabs (0-based manual order), User IR slot N = cab #144+N.
- **Likely:** AMP Drive block starts at #48, HiGain at #98. Clean amps: #0 Tweed Lux, #3 Voxy 30HW Norm, #6 Jazz Clean, #9 Superstar, #10 Glacian (the only clean amp with 6 knobs ending in an on/off Bright), #11 Dr. 38, #12 Pendragon, #14 Hot Kitty (patch named after the Bad Cat it models), #15 Soloist 100. Acoustic block at #192; FX1 wahs at #32, modulation at #128; FX2 compressors at #48.
- **Tentative:** clean #1 Baseman Norm, #2 Black Twin (manual position), #7 Emperor, #13 Pendragon+, #16–17 Black Deluxe/+; Bass block at #160 (#163 has 3 knobs, #164 has 5). Clean amps run with gaps: +0 up to #3, +1 at #6–7, +2 from #9.
- **Unknown:** Superb Dual Clean (#4 or #5). Also unknown: AMP #96 (gap after the 28 Drive amps), FX2 #137 and #146 (past the end of modulation), and cab knob order.

File versions (byte 0x0C): `0x11` and `0x26` store 5 cab knobs; `0x30`, `0x40`, `0x41` and `0x43` store 7. Most mappings come from 0x26 files. In newer files at least one knob is stored differently (Force Drive Mode = 50 in a 0x40 file), and 0x43 files disagree with the catalog even on active blocks. Squeezer stores 6 knobs in 0x26 files and 7 (Blend) in newer ones, although the V4.0 manual lists Blend; so 0x26 is an older format that firmware 4.0 still loads, and which format Editor 1.3.2 saves is not yet known. `ids.json` lists such models under `older_format_knobs`. Disabled blocks often keep values from a previously selected model, so a knob-count mismatch there means little.

Delay Sync: with Sync on, the Time field holds k × 398 rather than milliseconds, probably an index into the 11 Tap Divide note values; see `delay_sync` in `ids.json`. Until that is confirmed, generated patches use Sync off and an exact time in ms.

Footswitch and pedal (likely; worked out from about 70 patches, see the `prst.py` docstring):
- CTRL targets are 9 on/off bytes at 0x4A, one per module.
- The volume-pedal range is at 0x54.
- Eight 7-byte expression targets start at 0x57: EXP 1 targets 1-4, then EXP 2 targets 1-4. Each holds module, model, parameter, min, max and curve.

The writer sets these from the recipe's `controls`. CTRL can only switch modules, so a recipe switch that moves a knob is listed to set by hand. Still unknown:
- the CTRL function setting (Module/Tap is the default);
- the pedal's starting mode (volume or expression);
- Tap Divide.

Open questions: the patch globals at 0x50 (volume 100 at 0x55?), the 8 control assignments, three 4-byte entries after the tempo (quick-access knob targets?), and the flag byte paired with each chain position. Tempo is the first byte of the tail at 0x1B8 (120, 100, 106, 80, 123 BPM seen).
