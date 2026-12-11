# IRs (#17, #18)

## Convert IRs for the Ampero (#17)
The Ampero loads **24-bit / 44.1 kHz mono WAV files, 1024 points long** into User IR slots 1–20. This comes from the Specifications page of the V4.0 and V4.1 manuals. Most IRs you download don't match that, so `convert.py` makes them match.

```
python ir/convert.py "My IR.wav" pack.zip some/folder -o ir/converted [--channel mix|left|right] [--keep-delay] [--normalize peak|none]
```

The website does the same in the **IRs** tab: drop WAV files or a zipped pack, then download the IRs one by one or as a zip.

For each file:
1. **Reads it:** 8/16/24/32-bit PCM or 32/64-bit float, any sample rate, mono or stereo. It uses the standard library only.
2. **Makes it mono:** by default it mixes the channels. If the two channels are clearly different (two mics), the report warns you, and you can keep just the left or the right instead.
3. **Removes the silence before the sound:** a delay at the start wastes points and adds latency. `--keep-delay` turns this off.
4. **Resamples to 44.1 kHz** with a windowed-sinc filter. Checked against an FFT reference, the average difference is within 0.01 dB in every band up to 20 kHz.
5. **Cuts to 1024 points (23.2 ms)** with a 64-point fade. The report says how much of the IR's energy was past the cut. Cab IRs keep nearly all of it. IRs with room sound or a long tail lose some, and anything over 2% is flagged.
6. **Sets the level:** the peak goes to −1 dBFS, so IRs from different packs play at a similar level (`--normalize none` keeps the original level). The file is written as 24-bit PCM.
7. **Names it:** the Ampero stores a User IR's name in 32 bytes, so names are cut to 28 characters plus `.wav`, in plain ASCII. Duplicate names get a number.

Next, load the files with Ampero Editor into free User IR slots, and pick the slot in a patch's CAB block. A slot plays silence until an IR is loaded into it.

Not known yet: whether Ampero Editor 1.3.2 accepts other formats and converts them itself. Converting first is safe either way.

Tests: `python tests/test_ir.py`.

## Suggest IRs for a tone (#18)
`suggest.py` finds IR packs of the cab a tone wants. The list of packs is `sources.json`, written by hand and checked against each maker's page. Each pack records:
- the cabs it contains, tagged with the same family / group / size words as the device catalogs;
- its price;
- its license, quoted from the maker's page where there is one.

```
python ir/suggest.py recipe/examples/strat-u2-chime.json
python ir/suggest.py --cab "UK Green 4x12"            # an Ampero CAB model
python ir/suggest.py --family marshall-plexi --size 4x12
```

**What it looks for.** It starts from the recipe's cab block (gear, family, group, size, speaker). Anything the cab block leaves out is filled in from the amp: the amp's group gives the kind of cab (for example, `crunch-british` → `cab-british`). The amp's family is used too, unless the cab block asks for a different kind of cab.

**How packs are scored.** Each pack scores by its best cab:

| Match | Points |
|---|---|
| Same real cab | 40 |
| Same family | 30 |
| Same maker | 15 |
| Same kind of cab | 15 |
| Same speaker | 12 |
| Same size | 10 |

A pack must match at least the kind of cab, so a size alone never counts. Bass cabs and acoustic bodies are only suggested for bass and acoustic tones.

**Order.** Free packs and paid packs are listed separately, best fit first. When two packs fit equally well, the shareable one comes first, then the free one.

**The list today** (checked 2026-12-11): 21 packs. Free: Origin Effects IR Cab Library (Marshall, Bogner, Fender, Vox, Magnatone), Redwirez's free Marshall 1960, God's Cab (Mesa; no license text found), and a CC0 Freesound pack. Paid: York Audio, 3 Sigma (including acoustic body IRs), OwnHammer, Celestion, ML Sound Lab, Lancaster and Valhallir. None of the well-known free packs allow sharing their files (Origin Effects, Redwirez and Valhallir forbid it in writing), so this project ships no IR files: every suggestion links to the maker's page. A few York, OwnHammer and ML Sound Lab entries were checked from search results of the page, because the sites blocked the checker; their notes say so. Not covered by any pack found: Diezel, and free Orange / ENGL / EVH cabs.

**Licenses** (`license` in sources.json):

| Value | Meaning | What the site does |
|---|---|---|
| `free-to-share` | The maker explicitly allows sharing the files, quoted in `license_quote` | Only these packs may ship their files with this project (`files`) |
| `free` | Free to download and use; sharing not allowed or not mentioned | Links to the maker's page only |
| `paid` | Paid | Links to the maker's page only |
| `unknown` | License not found | Labelled "check before use" |

`validate()` refuses a pack that:
- ships files without being `free-to-share`;
- has a URL that isn't https;
- has no cabs.

**In the website:**
- The Make and Translate results get an **IRs for this tone** card.
- On the Ampero, the card says how to use an IR: convert it in the IRs tab, load it as a User IR, then pick the slot in the CAB block.
- On the Zoom, the card says the pedal can't load IRs, so you need an IR loader pedal after it, with the amp's CAB set to OFF.
- The **IRs** tab has **Find IRs for a cab**: pick any of the Ampero's cabs.

Tests: `python tests/test_ir_suggest.py`.
