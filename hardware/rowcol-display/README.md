# RowColDisplay — rack readout board

A carrier board for the rolling racks: an ESP32 30-pin module and **two TM1637 four-digit
seven-segment displays**, one for the row and one for the column (or drawer ordinal and bin),
powered from +5 V.

Sibling of the gateway board (`hardware/gateway-433/`): the gateway sends the location over
ESP-NOW, this board shows it. It is *not* the trailer readout — that one uses four WS2812 LEDs
and is a different board.

## Files

| File | What it is |
|---|---|
| `RowColDisplay.kicad_pro` / `.kicad_sch` / `.kicad_pcb` | KiCad project — open the `.kicad_pro` to edit |
| `RowColDisplay-*.gbr`, `*.drl`, `-job.gbrjob` | Gerber, drill and job files for Rev 1.2 (dated 2026-11-08) |
| `gerbers.zip` | The same fabrication files in one archive for the fab's upload page |
| `RowColDisplay-v1_1.pdf` | Plot of the earlier Rev 1.1 schematic, kept for reference |

## Display options

Two module sizes, the same chip. Both are four-digit displays driven by a TM1637 over
the same two wires, so the wiring and the firmware are identical — only the footprint
on the board changes:

| module | size | notes |
|---|---|---|
| standard | 50 × 20 mm | four digits, colon in the centre |
| small | 30 × 14 mm | four digits, colon in the centre |

## Relationship to the firmware

The display firmware is `firmware/bin_display/` (TM1637 `CLK` on GPIO 25, `DIO` on GPIO 26 for the
single-display cabinet units), which speaks the ESP-NOW protocol described in
`firmware/README.md`. This board carries two displays; check the schematic for how the second
TM1637 is wired before flashing it.
