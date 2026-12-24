# LED Controller — rack strip driver

A carrier board for the **Adafruit Feather RP2040 Scorpio**. The Feather sits in its socket,
+5 V arrives on a 2-pin Phoenix terminal, and eight NeoPixel outputs leave on 3-pin Phoenix
pluggable terminal blocks (5 V, data, GND), each channel with its own bulk electrolytic
capacitor.

Two boards are in service in the shop: one drives channels 0–3 (the two rolling racks), the
other channels 4–5 (the bench rack).

## Channels as wired

| Channel | Strip | LEDs |
|---|---|---|
| NEO0 | rack1-left (rolling rack 1) | 50 |
| NEO1 | rack1-right (rolling rack 1) | 50 |
| NEO2 | rack2-left (rolling rack 2) | 50 |
| NEO3 | rack2-right (rolling rack 2) | 50 |
| NEO4 | rack3-left (bench rack) | 23 |
| NEO5 | rack3-right (bench rack) | 23 |
| NEO6 | spare | — |
| NEO7 | spare | — |

## Files

| File | What it is |
|---|---|
| `Scorpio.kicad_pro` / `.kicad_sch` / `.kicad_pcb` | KiCad project — open the `.kicad_pro` to edit |
| `Scorpio-*.gbr`, `*.drl`, `Scorpio-job.gbrjob` | Gerber, drill and job files for Rev 1 (dated 2026-09-21) |
| `gerbers.zip` | The same fabrication files in one archive for the fab's upload page |

The board carries an embedded copy of its custom `Scorpio:Adafruit_Feather_RP2040_Scorpio`
footprint; the footprint library it came from is not in this repository.

## Firmware

The Feather runs CircuitPython (the Feather's `board.NEOPIXEL0`–`NEOPIXEL7` pins are the
eight channels), driven over HTTP by a Pi-side service that the parts app calls on a
locate. That firmware is specific to this shop — it hard-codes how many LEDs each strip
has, the strip spacing and the strip map — so it is not published with the board: flashing
a new Scorpio means setting those values for your own strips. The board itself needs
nothing but the Feather in its socket and 5 V on the terminal.
