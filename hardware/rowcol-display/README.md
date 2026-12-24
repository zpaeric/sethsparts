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

No fabrication files are archived here yet; export them from the project when the board is
next revised.

## Relationship to the firmware

The display firmware is `firmware/bin_display/` (TM1637 `CLK` on GPIO 25, `DIO` on GPIO 26 for the
single-display cabinet units), which speaks the ESP-NOW protocol described in
`firmware/README.md`. This board carries two displays; check the schematic for how the second
TM1637 is wired before flashing it.
