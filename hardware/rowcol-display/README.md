# RowColDisplay — rack readout board

A carrier board for the rolling racks: an ESP32 30-pin module and a **TM1637 four-digit
seven-segment display** showing the located drawer, powered from +5 V.

Sibling of the gateway board (`hardware/gateway-433/`): the gateway sends the location over
ESP-NOW, this board shows it.

## Files

| File | What it is |
|---|---|
| `RowColDisplay.kicad_pro` / `.kicad_sch` / `.kicad_pcb` | KiCad project — open the `.kicad_pro` to edit |
| `RowColDisplay-*.gbr`, `*.drl`, `-job.gbrjob` | Gerber, drill and job files for Rev 1.2 (dated 2026-11-08) |
| `gerbers.zip` | The same fabrication files in one archive for the fab's upload page |
| `RowColDisplay-v1_1.pdf` | Plot of the earlier Rev 1.1 schematic, kept for reference |

## Display options

One display position, two module sizes. The board carries headers for both, so either module
can be fitted — standard or small — and either way it is the same TM1637 chip. The pin order
differs slightly between the two modules, but the footprint accounts for it and routes each
pad to the right signal and power lines — so the firmware is the same for both:

| module | size | notes |
|---|---|---|
| standard | 50 × 20 mm | four digits, colon in the centre |
| small | 30 × 14 mm | four digits, colon in the centre |

## Relationship to the firmware

The display firmware is `firmware/bin_display/` (TM1637 `CLK` on GPIO 25, `DIO` on GPIO 26),
which speaks the ESP-NOW protocol described in `firmware/README.md`. One display per board, so
it runs unmodified — `MY_GROUP` is the only thing to set.
