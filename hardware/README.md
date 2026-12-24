# Hardware

Custom boards for this workshop's copy of the app. Each folder holds the KiCad project (and
fabrication files where archived) plus a README; the matching firmware lives under `firmware/`.

| board | folder | firmware |
|---|---|---|
| Gateway Rev 1.2 — ESP32 + 433 MHz outlet control | `gateway-433/` | `firmware/bin_gateway/` |
| RowColDisplay — ESP32 + two TM1637 displays for the racks | `rowcol-display/` | `firmware/bin_display/` |
| Seven-segment display for each cabinet | — (off-the-shelf ESP32 + TM1637) | `firmware/bin_display/` |

The LED controller is a pair of off-the-shelf Adafruit Feather RP2040 Scorpio boards running
CircuitPython; its code is `led-controller/scorpio-firmware/code.py`.

Not in this repo: the trailer-backup boards (including its four-WS2812 readout) — a different
project that happens to share the folder.
