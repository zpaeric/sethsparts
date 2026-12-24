# Gateway Rev 1.2 — ESP32 + 433 MHz outlet control

The board that sits between the app and everything else in the shop: an ESP32 with a 433 MHz
transmitter and the switching for the 5 V supplies behind the displays.

- **Revision:** V1_2 (fabrication files dated 2026-11-30). V1_0 is superseded.
- **MCU:** ESP32 module, USB for power/programming.
- **RF:** 433 MHz OOK transmitter on **GPIO 25**, supplied from 5 V (VIN), 17.3 cm wire antenna.
  An optional AHCT125 (or NPN) level shifter is documented in `schematic-gateway-433.svg` and
  `schematic-tx-levelshift-ahct125.svg` in `firmware/schematics/`.
- **Outlets:** two switched outlets (the 60 A supply and its companion) driven by the learned
  433 codes; the gateway switches them on for a locate and off after three idle hours.
- **Status:** `GET /status` on the gateway reports receivers, last locate, and whether the outlets
  are on. Rail sensing is not fitted (GPIO 34 is left free for it).

## Files

| File | What it is |
|---|---|
| `*.gbr`, `*.drl`, `*.gbrjob` | Gerber, drill and job files exactly as sent to fabrication |
| `gerbers.zip` | The same files in one archive for the fab's upload page |

KiCad source files (`.kicad_pro`, `.kicad_sch`, `.kicad_pcb`) are not in this folder yet — the
revision was archived as gerbers only. Add them here when the project is next opened.

## Firmware

`firmware/bin_gateway/bin_gateway.ino`. Pin numbers, the receivers table (MAC → group), and the
HTTP endpoints are documented in `firmware/README.md`.
