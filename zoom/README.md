# Zoom G1 On / G1X On (#19)

The G1 On and G1X On have no patch file you can import. The website sends the patch to the pedal over USB MIDI instead, from Chrome or Edge, using Web MIDI. Both pedals use the same patch format. The G1X On adds an expression pedal and 5 PEDAL effects.

## How a patch gets to the pedal
1. **Make a patch** on the website with the device set to *Zoom G1X On* or *Zoom G1 On*. `zoom/write.py` turns the tone recipe into a 5-effect patch in the pedal's own display values. It sends a report with it: the models chosen, what was left out, and what to set by hand.
2. **Connect pedal.** The browser asks once for permission to use MIDI devices, with SysEx. The page reads the pedal's identity (model and firmware).
3. **Send to pedal** puts the patch in the pedal's edit buffer, and the pedal plays it at once.
   - **Load there** first switches the pedal to the memory you pick (A0–J9), then sends the patch.
   - In both cases, nothing is stored until you **press the pedal's store button**. Switching patches before that drops it.

Close Zoom's own editor (Guitar Lab / Effect Manager) and ToneLib first. On Windows, only one program at a time can use the pedal's MIDI port.

## Files
- `catalog/g1xon.json`: the 80 effects (75, plus 5 PEDAL effects on the G1X On) with their knobs in pedal order. It is built from Zoom's effect list PDF by `catalog/build_catalog.py`. Hand tags are in `catalog/tags.json`.
- `catalog/ids.json`: the effect IDs the patch format uses, the cab order of the amps' CAB knob, and what is still unverified.
- `write.py`: recipe → patch, with the report (`python zoom/write.py recipe.json --pickup neck --json out.json`).
- `sysex.py`: patch ↔ bytes, and the message plan the website sends (`python zoom/sysex.py out.json` prints the message; `--decode "<hex>"` reads a dump).

## The protocol (not published by Zoom)
| Message | What it does |
|---|---|
| `F0 7E 7F 06 01 F7` | Identity request. The reply carries maker `52`, model `63` (G1 On) or `64` (G1X On), and the firmware as text. |
| `F0 52 00 <model> 50 F7` | Editor mode on. The pedal only takes patch dumps in this mode. |
| `F0 52 00 <model> 28 <128 bytes> F7` | Load the edit buffer. The pedal plays the patch at once and doesn't store it. |
| `F0 52 00 <model> 29 F7` | Ask for the edit buffer. The reply is `28` + 128 bytes. |
| `C0 nn` | Program Change: switch to memory nn (0–99). |

**Never sent:**
- `42`: erases a patch.
- `40` / `41`: delete an effect and save.
- `51`: editor mode off. It reloads the stored patch, so the patch you sent is lost.
- `08` writes: an untested way to write straight to a memory.

`sysex.frame()` refuses `40`, `41`, `42` and `08`.

**Patch layout.** The 128 bytes are 7-bit packed. In each group of 8, the first byte holds the high bits of the other 7, and bit 6 belongs to the first data byte. Unpacked, a patch is 112 bytes:
- **Bytes 0–89: five 18-byte effect slots.** Each slot is read as one little-endian integer:

  | Bits | Field |
  |---|---|
  | 0 | on/off |
  | 1–29 | effect ID |
  | 30–41 | P1 |
  | 43–54 | P2 |
  | 56–67 | P3 |
  | 69–76 | P4 |
  | 77–84 | P5 |
  | 85–92 | P6 |
  | 93–100 | P7 |
  | 101–108 | P8 |
  | 129–135 | P9 |

  - Amps keep CAB at bits 105–109, plus a "cab set" flag at bit 127.
  - Values are stored as (display value − the bottom of the range). Lists store the position in the list.
- **Byte 90, bits 5–7:** the number of effects.
- **Bits 728–734:** the patch level.
- **Bytes 101–110:** the name (10 ASCII characters).

## Sources and how sure we are
- **Effect IDs** come from the SysExTones/g1on effect table (tested on a G1 On). They match the MS-50G IDs in thammer/zoom-explorer.
- **Bit layout and messages** come from SysExTones/g1on and the zoomfx project (MatheusCalango/zoomfx), which was tested on a G1X On running firmware 1.21. Both projects are AGPL; nothing of theirs is copied here, only the facts about the format.
- **Checks in `tests/test_zoom.py`:**
  - a patch that a real G1X On (firmware 1.21) accepted and sent back decodes correctly and re-encodes byte for byte;
  - CAB values match two G1X On factory patches.
- **Still unverified** (listed in `catalog/ids.json`):
  - the ParaEQ frequency index;
  - the 160 Comp Ratio scale;
  - CAB OFF;
  - two knobs that are missing from Zoom's list: Tremolo Wave and CarbonDly Sync. Both are left at 0.
- **PEDAL effects** (PedalVx, PedalCry, WAH100, PDL Pitch, PDL MnPit): their IDs aren't known, so the writer never sends them. When one would suit a block better, the report tells you to swap it in on the pedal.

### To confirm on a real pedal
1. Send a patch, then use Zoom's editor or the pedal screen to check that every knob shows what the report says, especially ParaEQ, 160 Comp and an amp with CAB set.
2. Read the edit buffer back (`29`) with a PEDAL effect selected on the pedal, to learn those effect IDs.
3. Check whether Program Change and the edit buffer still work after the pedal has been idle for a while. Some pedals stop answering until they are replugged.
4. Footswitch and expression-pedal assignments aren't written yet. The report lists them as steps to do by hand.
