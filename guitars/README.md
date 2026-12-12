# Guitar profiles

Recipes are written for a **reference pickup**: a medium-output passive humbucker. `profiles.json` describes how each guitar's pickup positions differ from it, and `profile.py` adapts a recipe to the guitar it names.

```
python guitars/profile.py recipe/examples/jackson-nu-metal-dynamic.json [pickup] [-o adapted.json]
```

## Per pickup position
- `output_db`: how much hotter (+) or weaker (−) than the reference. Drive and amp `gain` move by `gain_points_per_db` (2 knob points per dB) in the opposite direction.
- `eq`: corrective EQ moves. They're merged into the recipe's EQ block, or a `guitar-eq` block is added after the cab.
- `noise`: low / medium / high. Gate thresholds move by −10 / 0 / +10. A gate is added for high-noise pickups into an amp with gain 2 or more.
- `voicing`: the pickup's character, in taxonomy words. The generator (#8) can use it when choosing an amp.

The adapted recipe gets `adapted_for` (profile, pickup and the list of changes), so it can't be adapted twice by mistake. The change list is written for users, e.g. "amp gain 40 -> 28: the bridge pickup (EMG 81, active) is 6 dB hotter than the reference pickup".

## Moving a tone to another guitar (#21)
`move()` takes a recipe whose settings are right for one guitar and pickup (or for the `reference` humbucker) and moves it to another:
- **Gain:** drive and amp gain shift by the difference in output.
- **EQ:** the first pickup's EQ moves are taken off and the new one's are put on.
- **Gate:** gate thresholds follow the difference in noise. A gate is added for noisy single-coils into gain.
- **Pickup:** a position the new guitar doesn't have becomes the closest one.

It also returns notes on what settings can't do, for example a Tele's single-coil twang on EMGs, or a single-coil's looser feel on a high-gain tone.

```
python guitars/profile.py recipe.json --move squier-tele-affinity:bridge jackson-ke3-emg
```

On the website it's the **Guitar** section of the Translate tab. It works on its own (same device, other guitar) or together with a device change.

## Profiles
| id | Guitar | Positions |
|---|---|---|
| `squier-tele-affinity` | Squier Affinity Telecaster, ceramic single-coils | neck, neck+bridge, bridge |
| `strat-mex-pickups` | Stratocaster with Mexican-Strat pickups (assumed Player-series Alnico 5) | 5 positions |
| `jackson-ke3-emg` | Jackson MIJ KE3 Pro, EMG 81 bridge / EMG 85 neck | neck, neck+bridge, bridge |
| `squier-affinity-strat-jr-hss` | Squier Affinity Stratocaster Junior HSS (24" scale), ceramic humbucker bridge + 2 ceramic single-coils | 5 positions |

**The numbers are starting estimates** from the pickup types, not measurements. Tune them by ear: the quick fixes (#13) will adjust these values from feedback like "too harsh on the Tele bridge".

To add a guitar: copy a profile, set `output_db` relative to a medium passive humbucker (vintage single-coils ≈ −4 to −6, hot passive humbuckers ≈ +2 to +3, active ≈ +5 to +6), and add EQ moves only for problems you can hear.
