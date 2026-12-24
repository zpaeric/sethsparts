# ESP32 firmware (bin display system)

Two Arduino sketches make the "where is it" display work: a **gateway** on the LAN that the app
talks to, and a **display** at each cabinet that shows the two digit location. They talk to each
other over ESP-NOW, addressed by MAC (no broadcast).

```
app (Locate)  →  gateway (ESP32, HTTP :80)  ──ESP-NOW──▶  display 1..5 (ESP32 + TM1637)
                          │
                          └─ 433 MHz TX → smart outlets → 5 V supply for the displays
```

## `bin_gateway/`

- Board: ESP32 (e.g. DevKit V1), Arduino core `esp32:esp32` 3.3.x.
- WiFi: joins `WIFI_SSID` / `WIFI_PASS` (set at the top of the sketch — the published copy carries
  placeholders; fill in yours locally and never commit the real password), static address
  `192.168.88.27` (edit `STATIC_IP` for your network), channel 6.
- 433 MHz transmitter: data on **GPIO 25**, VCC from 5 V (VIN), 17.3 cm wire antenna.
  Uses the `rc-switch` library (install "rc-switch" by sui77, tested with 2.6.4).
- HTTP: `GET /bin?group=&drawer=&bin=` sets the display, `GET /status` returns JSON
  (receivers, last locate, outlet state), `GET /power?on=1|0` switches the outlets,
  `GET /activity` resets the three-hour idle timer.
- Receivers are a `RECEIVERS[]` table of `{MAC, group}` — one group per cabinet. Add a line
  there to add a display; the group number is what the app sends as `group`.
- A locate that arrives while the outlets are off switches them on, waits, then sends. The
  reply is sent before the radio work, so the app never waits on the 433 burst. Displays that
  were still booting are retried for 15 s and also get the current locate when they announce
  themselves.

## `bin_display/`

- Board: ESP32 (e.g. DevKit V1) + a 4 digit TM1637 seven-segment display.
- Wiring: display `VCC → 3V3`, `GND`, `CLK → GPIO 25`, `DIO → GPIO 26`.
- `WIFI_CHANNEL` must be 6 (same as the gateway); `MY_GROUP` matches the group in the
  gateway's `RECEIVERS[]`.
- Shows the drawer on the left pair and the bin on the right pair; a drawer locate sends bin 0
  which blanks the right pair. Holds the value until a new one arrives or five minutes pass.

## Building

```sh
arduino-cli core install esp32:esp32
arduino-cli lib install rc-switch
arduino-cli compile --fqbn esp32:esp32:esp32 bin_gateway
arduino-cli upload  --fqbn esp32:esp32:esp32 -p /dev/cu.usbserial-XXXX bin_gateway
```

Each sketch prints its build stamp and its MAC on serial at 115 200 baud — the MAC is what goes
into the other side's table.

## Schematics

`schematics/` holds the wiring diagrams: the gateway with its 433 transmitter and (optional)
AHCT125 level shifter, the RC receiver divider, the display wiring, and the rail-sense / power
node alternatives. `schematic-gateway-433.svg` is the one that matches `bin_gateway.ino`.
