# Hardware

Custom boards for this workshop's copy of the app. Each folder holds the KiCad project (and
fabrication files where archived) plus a README; the matching firmware lives under `firmware/`.

| board | folder | firmware |
|---|---|---|
| Gateway Rev 1.2 — ESP32 + 433 MHz outlet control | `gateway-433/` | `firmware/bin_gateway/` |
| RowColDisplay — ESP32 + a TM1637 display for the racks | `rowcol-display/` | `firmware/bin_display/` |
| Seven-segment display for each cabinet | — (off-the-shelf ESP32 + TM1637) | `firmware/bin_display/` |
| LED Controller — Feather RP2040 Scorpio carrier, eight NeoPixel channels | `led-controller/` | — (CircuitPython, shop-specific; not in repo) |

Two LED Controller boards are in service: one drives channels 0–7 for the two cabinets
(containers 1 & 2), the other channels 0–5 for rolling racks 1 & 2 and the bench rack
(containers 3, 4 & 5).
