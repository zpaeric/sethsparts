# This fork

This is **Eric's fork of Seth's Parts** — the same inventory app, running in a different
workshop with its own hardware. Upstream is [`sethmills/sethsparts`](https://github.com/sethmills/sethsparts);
everything not listed below is unchanged from it, and the upstream README still applies.

The fork exists because the two workshops have different hardware and different working
habits: this shop has a screw cabinet and three rolling/bench racks with LED strips and
seven-segment displays, while upstream was written around LED-only cabinets. The changes here
are additions on top of upstream's design, not a rewrite.

## What changed from upstream

### Bin display (ESP-NOW gateway + seven-segment readouts)

A locate now also shows a two-digit drawer number on a small seven-segment display at each
cabinet. New in `inventory/views/lights.py` and `config/settings.py`:

- `BIN_DISPLAY_URL` / `BIN_DISPLAY_KEY` in the environment; empty means no display, exactly like
  the LED controller setting.
- `push_bin_display()` posts `(group, drawer, bin)` to an ESP32 gateway on the LAN, which
  unicasts over ESP-NOW to one receiver per cabinet by MAC address (no broadcast).
- The display is pushed **before** the LED requests, so the number lands immediately while the
  strip animation is still being sent.
- Drawer-level locates send bin `0`, which blanks the right-hand pair rather than guessing.

The gateway and display sketches are in `firmware/` here, with their wiring diagrams; the
gateway board (Rev 1.2 gerbers) is in `hardware/gateway-433/`. The gateway sketch is published
with placeholder WiFi credentials — set yours locally and never commit the real password.

### LED controller and strips

- A second Scorpio board drives the rolling racks and the bench rack, so the strip map has a
  `board` as well as a `channel`.
- The theatre demo can be driven by a **segment map** (the app sends drawer segments to the
  controller), so it marches drawer to drawer instead of pixel to pixel — a pixel chase aliases
  on the cabinets, whose rows are unevenly spaced.
- The controller blanks the boards before a locate, but only for the **first** strip of a
  locate; the second strip of the same drawer must not wipe the first.
- The row/column readout is only sent when a drawer has **more than one bin** — on a one-bin
  box it would light a single stray red LED.

### Labels (raw ZPL, printed straight to a Zebra)

New scripts in `scripts/`, all generating bitmaps and emitting raw ZPL rather than printing
through a browser:

- `build_handle_labels.py`, `zpl_label_bitmap.py` — 1 × 4 in drawer-handle labels.
- `bin_labels.py`, `bin_label_zpl.py`, `bin_label_zpl_v2.py` — 2 × 1.5 in bin labels.
- `bin_sheets.py` — the 4 × 6 in multi-up sheets that become six sheets per drawer.
- `bench_box_label.py` — 2.25 × 1.25 in labels for the bench-rack boxes.
- `electronics_reclass.py` — reclassifies Electronics parts into part-type categories by keyword.

Barcodes use whole-dot module widths; resampling makes a scanner read `B8` as `B1`.

### Search

- `build_search_query()` now splits the query into words and **requires every word** to match
  somewhere in the part, in any order. It previously matched the query as one phrase, so
  "m3 pan" only found a name containing that exact run.
- A **narrow these results** box (`within=`) on the results page adds words to the same search
  without retyping it.
- `find_similar_parts()` ("did you mean") now accepts alphanumeric tokens, so part numbers
  produce suggestions too.

### Bins and stock

- Adding stock to a bin now **requires a quantity** (it used to save a row with no count).
- The Contents table on a bin page has an editable quantity and a **Copy →** button that adds
  the part to another bin of the same drawer as a **zero-quantity "also occupies"** row.
- A stock row can be assigned to a bin's front/back divider after the fact (the add form had
  the choice, existing rows did not).

### Reports and navigation

- **Statistics → Bins by contents** — which bins hold mostly one category.
- **Statistics → Free space** — empty bins per container and drawer.
- The browse page lists the containers first; the flat table of all drawers is a collapsible
  section at the bottom.

### Deployment note

The checks in `docs/` refer to `sethsparts.com` and a local port 3200. This fork runs on a
Raspberry Pi 4 with `gunicorn --bind 0.0.0.0:3200`, a Cloudflare Tunnel whose ingress origin is
`http://127.0.0.1:3200` (not `localhost` — that resolves to IPv6 first and the app binds IPv4
only), and a user-level `cloudflared` service pinned to `--edge-ip-version 4 --protocol http2`.

## Syncing with upstream

```sh
git fetch upstream
git merge upstream/main        # or: git rebase upstream/main
```

Tests: `./venv/bin/python manage.py test inventory.tests.<module>` — a targeted run of the
modules touched above takes under a minute; the full suite is long.
