# Tone recipes

A tone recipe is a device-neutral description of one guitar tone (one patch), stored as JSON. Every feature reads or writes recipes:

```
request ("worship clean for my Tele") ──► recipe ──► Ampero .prst
YouTube link ─────────────────────────► recipe ──► Zoom G1X On patch
existing patch ──(decode)─────────────► recipe ──► another device (+ "what you're missing" report)
"too harsh" ──────────────────────────► recipe edit ──► new patch version
```

- `schema.json`: the format (JSON Schema 2020-12). The website can validate with any JSON Schema library.
- `validate.py`: `python recipe/validate.py [file ...]` checks the schema and tone-specific rules. No third-party packages needed.
- `examples/`: one recipe per guitar (Tele worship ambient clean, Strat U2 chime, Jackson nu-metal).

## How a recipe describes a tone
- **`chain`**: blocks in signal order. Each block has:
  - `type`: from `gear/taxonomy.json`
  - `match`: what model to look for. Device writers try the exact `gear` first, then `family`, then `group`, then the nearest `gain`/`voicing`.
  - `settings`: knob values in common units:
    - knobs 0–100 (50 = noon)
    - delay as `time_ms`, or as a note value `division` (`1/8.` = dotted eighth, `1/8t` = triplet) that follows `tempo`
    - EQ `bands` in Hz and dB
    - cuts in Hz
  - `importance`: `core` / `supporting` / `optional`. This drives the translation report: losing a `core` block is worth warning about; an `optional` one isn't.
  - `why`: one line on what the block does, shown to the user.
- **`controls`**: footswitch (`switch`) or expression pedal (`pedal`) actions on blocks, e.g. CTRL toggles the boost, or the pedal moves the reverb mix from 25 to 60.
- **`guitar`**: profile id and pickup. **Settings are written for a reference pickup** (medium-output passive humbucker); `guitars/profile.py` adapts them to the named guitar and pickup before a device writer runs, and records what it changed in `adapted_for`. The same recipe can therefore be moved between guitars.
- **`intent`**: styles, role, reference artists/songs and how the tone should react to picking. Used to explain the patch and to adjust it later.

## Rules the validator enforces
- **Errors:**
  - the schema (ranges, allowed values, unknown fields)
  - unknown effect types or voicing words
  - an amp group used on a cab, or the reverse
  - duplicate block ids
  - controls pointing at missing blocks
  - a note-value delay without a recipe tempo
- **Warnings:**
  - families no device catalog uses yet
  - settings unusual for the block's type
  - blocks in an unusual order (e.g. reverb before the amp), since that can be deliberate

`delay_ms(division, bpm)` in `validate.py` converts note values to milliseconds (e.g. `1/8.` at 120 BPM = 375 ms).

## Generating a recipe from a request
`python recipe/generate.py "U2 chime for my Strat, 128 bpm" [--guitar strat-mex-pickups] [--pickup bridge] [--prst]`

It asks Claude (Opus 5.5) for a recipe in this schema, using structured output. Then it runs `validate.py` on the result and sends any errors back for a fix, at most twice. With `--prst` it also writes the Ampero patch and its report. Output goes to `recipe/generated/` unless `-o` is given.

The system prompt holds the taxonomy, the guitar profiles, the Ampero model list for the chosen firmware and the example recipes. It is identical on every call, so it is cached. It costs about 8k input tokens the first time and much less on repeat calls within a few minutes. The request uses server-side refusal fallbacks (`fallbacks: "default"`): if a request is declined on safety grounds, the API retries it on another model in the same call.

Credentials: `ANTHROPIC_API_KEY` from the environment, or the git-ignored `.env` in the project root, or an `ant auth login` profile. Install the SDK with `pip install -r requirements.txt`.

Tests without the API: `python tests/test_generate.py`.

## Song tempo
- `python recipe/tempo.py recipe.json --bpm 72` sets a recipe's tempo. Delays given as a note value (`division`) follow it. A delay given in ms that matches a note value at the old tempo (within 4%) becomes that note value; other times are left alone.
- `python recipe/tempo.py --tap` measures BPM: press Enter on the beat. Taps more than 15% off the typical gap are ignored.
- `--bpm` on `ampero/write.py` and `recipe/generate.py` does the same before the patch is written. To re-time a finished `.prst`, use `ampero/retempo.py`.

## Quick fixes
`python recipe/fix.py <recipe.json | patch.prst> "a bit harsh and boomy"` saves the next version (`-v2`, `-v3`, ...) and never changes the original. `--list` shows what it understands:
- harsh, fizzy, dark/dull, boomy, muddy, thin, honky, scooped/lost in the mix;
- too much / not enough gain, reverb and delay;
- noisy, squashed, too loud / too quiet.

"Slightly" or "a bit" halves the moves; "very" or "way too" makes them 1.5×. If a complaint asks for both directions of the same thing, both fixes are dropped.

Each fix moves device-neutral settings: amp knobs, the tone of the drives that are on, an EQ band, cab cuts, reverb/delay mix, gate threshold, patch level. Two rules:
- Drives that are off (e.g. a solo boost) are left alone.
- If there is no EQ, an EQ block is added after the cab.

A recipe records each fix in `history` and its name gets " v2". On a `.prst`, knobs are moved directly. If the EQ slot is free it becomes a Graphic EQ; if it holds a different EQ model, the EQ moves are listed to do by hand. Cab cuts and patch volume are also listed to do by hand, because they aren't decoded yet; level changes go to the amp's master instead. The rules are kept offline in `fix.py`; free-form complaints can go through Claude later (#8).

## Patch packs
`python recipe/pack.py packs/tele-worship.json [--bpm 72]` writes a set of patches for one guitar into `patches/packs/<pack>/`: numbered `.prst` files in bank order, the final recipe for each, and `pack.txt`, which says where each patch goes (bank and footswitch; 3 patches per bank), what CTRL and the pedal do, and what to set by hand.

A pack file names the guitar, an optional tempo and start bank, and its patches. Each patch is a stored recipe (`"recipe": "recipe/library/..."`) or a request for Claude (`"request": "..."`, needs API credits). It can also give a device name (16 characters max), a pickup, quick fixes to apply (`"fixes": ["a bit harsh"]`) and a note on what it's for.

The pack checks for:
- two patches with the same name on the device;
- checker errors and blocks that didn't fit;
- delays on different tempos (give the pack a `bpm`);
- output levels far apart.

Patch volume isn't written yet, so match levels by ear after importing.

`recipe/library/` holds ready recipes, written for the reference humbucker like every recipe; the pack adapts them to its guitar. `worship/` has rhythm clean, dotted-eighth lead, shimmer swells, crunch build and gospel/jazz clean. `rock/` has a Linkin Park-style nu-metal rhythm and a big pop-rock chorus rhythm in the style of Benson Boone's 'Beautiful Things', and Pro Singing Lead: a juicy, clear studio-style solo tone (Soldano-style lead, boosted, compressed, fizz rolled off). `friends/` has patches read from friends' devices (a Line 6 Firehawk and a Zoom G1X On): Chaye Solo, Tender Surrender and Friend Ambient; each recipe's notes say what was in the photos and what was guessed.

## Translate a patch to another device (#20)
`python recipe/translate.py patch.prst --to zoom-g1x-on` (or `--to ampero` for a `.zoom.json`). It reads the patch back into a recipe, builds it on the other device, and prints the "what you're missing" report. See the docstring in `translate.py`.
