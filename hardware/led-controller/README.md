# LED Controller — rack strip driver

A carrier board for the **Adafruit Feather RP2040 Scorpio**. The Feather sits in its socket,
+5 V arrives on a 2-pin Phoenix terminal, and eight NeoPixel outputs leave on 3-pin Phoenix
pluggable terminal blocks (5 V, data, GND), each channel with its own bulk electrolytic
capacitor.

Two boards are in service in the shop: one drives eight channels for the two cabinets
(containers 1 and 2), the other drives six channels for rolling racks 1 and 2 and the
bench rack (containers 3, 4 and 5).

## Channels as wired

| Board | Channel | Strip | Serves |
|---|---|---|---|
| cabinets | NEO0 | string0 | container 1 — Cabinets |
| cabinets | NEO1 | string1 | container 1 — Cabinets |
| cabinets | NEO2 | string2 | container 1 — Cabinets |
| cabinets | NEO3 | string3 | container 1 — Cabinets |
| cabinets | NEO4 | string4 | container 1 — Cabinets |
| cabinets | NEO5 | string5 | container 2 — Cabinets — Screws |
| cabinets | NEO6 | string6 | container 2 — Cabinets — Screws |
| cabinets | NEO7 | string7 | container 2 — Cabinets — Screws |
| racks | NEO0 | rack1-left | container 3 — rolling rack 1 |
| racks | NEO1 | rack1-right | container 3 — rolling rack 1 |
| racks | NEO2 | rack2-left | container 4 — rolling rack 2 |
| racks | NEO3 | rack2-right | container 4 — rolling rack 2 |
| racks | NEO4 | rack3-left | container 5 — bench rack |
| racks | NEO5 | rack3-right | container 5 — bench rack |

Channels NEO6 and NEO7 of the racks board are unused.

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
