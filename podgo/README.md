# Line 6 POD Go (#22)

Tone recipe → POD Go preset (`.pgp`), and `.pgp` → recipe for translation to other devices.

```
python podgo/write.py recipe/examples/strat-u2-chime.json -o strat.pgp [--pickup neck] [--device podgo-wireless]
python podgo/read.py preset.pgp                              # the recipe read back from a preset
python recipe/translate.py preset.pgp --to ampero | zoom-g1x-on | podgo
python recipe/translate.py patch.prst --to podgo
```

Import the `.pgp` with POD Go Edit (firmware 2.50 or newer): pick a preset slot, Import (or drag the file onto the preset list), then save.

## Files

- `pgp.py`: the file format: load (tolerates trailing commas), dump (tab-indented, as POD Go Edit writes), describe, rebuild snapshots, block roles.
- `write.py`: recipe → `.pgp`, with a report of every choice and compromise.
- `read.py`: `.pgp` → recipe (the inverse of the writer's value conversions).
- `catalog/build_catalog.py` → `catalog/podgo.json`: 436 models with "based on" from the owner's manual and gear tags from `catalog/tags.json`. The 16 synths and Volume/Pan are left out.
- `catalog/source/podgo-edit-2.50.json`: POD Go Edit's model list (parameters, ranges, defaults, DSP loads).
- `templates/new-preset-2.50.pgp`: POD Go Edit's factory "New Preset".

## How a recipe becomes a preset

The preset keeps POD Go's **stock layout**, which every POD Go accepts. The six built-in blocks stay: Volume (EXP 2, toe switch), Wah (EXP 1), FX Loop (off), Amp, Cab and the Preset EQ. Four free blocks are added on top.

- **amp:** goes in the Amp block. **cab:** goes in the Cab block, using the v2.00 cabs with a mic, or in an IR block (`Index` = IR slot) when the recipe names an IR.
- **Wah:** the recipe's first wah takes the Wah block. **Preset EQ:** the first EQ after the amp takes it, as a Parametric or a 10 Band Graphic.
- **Noise gate:** goes to the input's gate, so it doesn't cost a block.
- **Free blocks:** everything else, up to four. The least important blocks are left out first. Effects before the amp go in front of the FX Loop; the rest go after the cab, in recipe order.
- **Model choice:** the shared `score()` (gear, family, group, gain, voicing, size). Ties go to:
  - current models over legacy ones;
  - plain models over specialty ones (Harmony Delay, Glitch, swells…);
  - the model with knobs for more of the recipe's settings.
  When the source is a POD Go preset, the same model is kept (`prefer`).
- **Units:** knobs 0–1, levels in dB, times in seconds, frequencies in Hz, all as POD Go Edit's catalog gives them. Delays get a fixed time worked out from the BPM, with TempoSync off; the global tempo is set too.
- **Footswitches:** each switch control in the recipe gets FS1, FS2…; every other free effect gets the next switch, up to FS6. A pedal move goes on EXP 1 when the recipe has no wah; otherwise it is listed as a by-hand step.
- **Snapshots:** snapshot 1 holds the preset's state. POD Go rebuilds the others on import.
- **DSP:** the sum of POD Go Edit's per-model loads is a rough check. Above about 80 you get a warning; the fullest stock presets we've seen total about 79.

## Not verified on hardware yet

Nothing here has been loaded on a real POD Go yet. These parts come from reading real presets and the manual, not from a test:

- **Device id:** 2162695 (POD Go) or 2162696 (Wireless). Which is which is not confirmed.
- **Cab mic index order:** taken from the manual's table order.
- **IR block:** written with `Index` and no `@uuid`. POD Go Edit may relink by slot or ask.
- **Tempo-sync note values:** the table isn't decoded, so delays use a fixed time instead.
- **Footswitch parameter controllers:** not written; only on/off switching and EXP 1/2 are.
- **Layout:** the factory demo presets use all ten slots without Volume/Wah. The writer still keeps the stock layout to be safe.

To check: import one generated preset in POD Go Edit and confirm the blocks, knob values and footswitches look right.

## Sources

- POD Go 2.50 Owner's Manual (Line 6): model "based on" tables and the block layout.
- github.com/fargraph/pod-go-presets (MIT, see `catalog/source/LICENSE-fargraph-pod-go-presets.md`): POD Go Edit's model catalog, the factory template, and the test fixtures in `tests/fixtures/podgo/`.
- github.com/Ultchad/open-podgoedit (MIT): notes on the file format.
- Some other public preset collections were read to learn the format; none of their files are included here.
