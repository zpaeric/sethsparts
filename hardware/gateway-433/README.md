# Gateway Rev 1.2 — ESP32 + 433 MHz outlet control

The board that sits between the app and everything else in the shop: an ESP32 with a 433 MHz
transmitter and the switching for the 5 V supplies behind the displays.

- **Revision:** V1_2 (fabrication files dated 2026-11-30). V1_0 is superseded.
- **MCU:** ESP32 module, USB for power/programming.
- **RF:** 433 MHz OOK transmitter on **GPIO 25**, supplied from 5 V (VIN), 17.3 cm wire antenna.
  The ESP32 is a 3.3 V part and the transmitter wants 5 V data, so a **level shifter is
  required** — the AHCT125 is not optional. (An NPN stage is documented as an alternative:
  `firmware/schematics/schematic-tx-levelshift-npn.svg`.) Wiring diagrams:
  `schematic-gateway-433.svg`, `schematic-gateway-ahct1g125.svg`,
  `schematic-tx-levelshift-ahct125.svg` in `firmware/schematics/`.
- **Outlets:** two switched outlets driven by the learned 433 codes — the 60 A supply and its
  15 A companion (the 60 A is likely to be changed to a 15 A as well). The gateway switches
  them on for a locate and off after three idle hours.
- **Status:** `GET /status` on the gateway reports receivers, last locate, and whether the outlets
  are on. Rail sensing is not fitted (GPIO 34 is left free for it).

## Files

| File | What it is |
|---|---|
| `*.gbr`, `*.drl`, `*.gbrjob` | Gerber, drill and job files exactly as sent to fabrication |
| `gerbers.zip` | The same files in one archive for the fab's upload page |

| `BIN_Gateway_ESP32_433Mhz.kicad_pro` / `.kicad_sch` / `.kicad_pcb` | KiCad project — open the `.kicad_pro` to edit the schematic and board |

The schematic embeds its custom `esp32_30pin_revised` symbol and the board embeds its footprints, so it opens on a machine with stock KiCad libraries.

## Firmware

`firmware/bin_gateway/bin_gateway.ino`. Pin numbers, the receivers table (MAC → group), and the
HTTP endpoints are documented in `firmware/README.md`.
