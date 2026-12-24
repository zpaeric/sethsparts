"""Seth's Parts LED "find the part" firmware for the Feather RP2040 Scorpio.

Listens on the USB "data" serial channel (see boot.py) for newline-delimited JSON
commands from the Pi's led-controller service and drives the matching NeoPXL8
channel/index range.

Three independent modes, mutually exclusive (starting one cancels the others):
- "locate" animations, one per channel: breathe for a few seconds, then (if a
  bin row/column 1-4 was given) hold a static position readout for ~12s --
  `row` LEDs lit immediately left of the segment's center, `column` LEDs lit
  immediately right of center, each LED its own distinct rainbow hue so
  they're easy to count individually behind the diffuser -- then repeat, for
  a total duration -- auto-clears when it expires.
- "room_light": fills every channel solid, stays on until explicitly turned off
  (no auto-clear) -- for using the cabinets as ambient room lighting.
- "demo": a light show across every channel, purely for fun/show-off value.
  An on/off toggle like room_light, not a timed run -- stays on until explicitly
  turned off. `mode` picks the pattern:
    "comet"   (default) one bright comet with a fading tail sweeps the channels
              in turn, serpentine, its color cycling as it travels
    "wave"    one continuous rainbow across the whole cabinet, each strip
              phase-shifted so the bands run diagonally instead of in lockstep
    "theater" the classic chase -- one pixel in every three lit, marching
    "twinkle" a slow starfield, pixels fading up and down at random

A persistent global brightness (0-1) and default color apply whenever a command
doesn't specify its own color.

STRAND_LENGTH is a placeholder max-pixels-per-channel -- raise or lower it once
the real per-cabinet strip lengths are known (it just needs to be >= the longest
strip actually wired to any one channel). Patterns below paint all STRAND_LENGTH
pixels per channel; writes past the end of a physically shorter strip are simply
ignored by the strip.
"""
import json
import math
import random
import time

import board
import usb_cdc
from adafruit_neopxl8 import NeoPxl8

NUM_STRANDS = 8
STRAND_LENGTH = 100

# Locate animation timing (seconds).
BREATHE_DURATION = 3.6  # one breathe pulse
BREATHE_CYCLES = 3  # how many pulses before the row/column position readout
BREATHE_SEGMENT = BREATHE_DURATION * BREATHE_CYCLES
POSITION_HOLD = 12.0  # how long the row/column readout stays lit -- static, easy to count
PAUSE = 0.4
DEFAULT_LOCATE_DURATION_MS = 30000

# Demo mode timing.
DEMO_CHANNEL_TRAVEL_TIME = 1.8  # seconds for the comet to sweep one full strip
DEMO_COMET_TAIL = 12  # pixels of fading tail behind the comet's bright head
DEMO_HUE_SPEED = 60  # degrees/sec the comet's own color cycles while it travels

# Rainbow wave: the whole cabinet as one canvas. Each LED's hue depends on its
# position along its strip, minus a term that advances with time (the wave moving),
# plus a fixed per-channel offset so the strips are deliberately out of step.
WAVE_HUE_PER_LED = 4.0  # degrees of hue per LED along a strip
WAVE_SPEED = 45.0  # degrees/sec the wave travels
WAVE_CHANNEL_PHASE = 45.0  # degrees added per channel (8 channels = a full turn)

# Theatre chase: the classic "one pixel in three, marching".
THEATER_SPACING = 3  # light one pixel in every N
THEATER_STEPS_PER_SEC = 12.0  # how fast the lit pixels march
THEATER_CHANNEL_PHASE = 2  # steps of offset per channel, so strips aren't in lockstep
THEATER_HUE_PER_LED = 6.0  # hue gradient along the strip
THEATER_HUE_SPEED = 20.0  # degrees/sec the colors drift

# Twinkle: a slow starfield.
TWINKLE_FADE = 0.7  # seconds for a pixel to fade up, and again to fade back down
TWINKLE_TARGET = 14  # how many pixels may be twinkling at once on one strip
TWINKLE_SPAWN_PER_FRAME = 0.05  # chance per frame of lighting another one (~2.5/sec)
TWINKLE_HUE_SPREAD = 70  # degrees of hue variation between twinkling pixels
TWINKLE_SATURATION = 0.45  # not fully saturated -- softer, star-like

pixels = NeoPxl8(
    board.NEOPIXEL0, NUM_STRANDS * STRAND_LENGTH, num_strands=NUM_STRANDS, auto_write=False
)
pixels.fill(0)
pixels.show()

serial = usb_cdc.data

# Global, persistent settings (survive across commands until changed or reset).
brightness = 1.0
default_color = (255, 255, 255)

# Mode state -- exactly one of these is "active" at a time.
locate_animations = {}  # channel -> dict, see start_locate()
room_light = None  # None, or {"color": (r,g,b)}
demo = None  # None, or {"start": t, "mode": str, "sparkles": {channel: [...]}}

DEMO_MODES = ("comet", "wave", "theater", "twinkle")

buf = b""


def _rgb_int(color, scale=1.0):
    r, g, b = color
    r = max(0, min(255, int(r * scale)))
    g = max(0, min(255, int(g * scale)))
    b = max(0, min(255, int(b * scale)))
    return (r << 16) | (g << 8) | b


def clear_channel(channel):
    base = channel * STRAND_LENGTH
    for i in range(STRAND_LENGTH):
        pixels[base + i] = 0


def clear_all():
    pixels.fill(0)


def stop_all_modes():
    global room_light, demo
    locate_animations.clear()
    room_light = None
    demo = None
    clear_all()
    pixels.show()


def start_locate(channel, start, count, color, row, col, duration_ms):
    locate_animations[channel] = {
        "base": channel * STRAND_LENGTH,
        "start": start,
        "count": count,
        "color": color,
        "row": row,  # None, or 1-4
        "col": col,  # None, or 1-4
        "cycle_start": time.monotonic(),
        "end": time.monotonic() + duration_ms / 1000,
    }


def pattern_length(anim):
    if anim["row"] or anim["col"]:
        return BREATHE_SEGMENT + POSITION_HOLD + PAUSE
    return BREATHE_SEGMENT + PAUSE


def _position_indices(count, row, col):
    """`row` LEDs immediately left of the segment's center, `col` LEDs immediately
    right of it -- e.g. bin 13 (row 4, column 1) shows 4 LEDs left of center, 1 LED
    right; bin 7 (row 2, column 3) shows 2 LEDs left, 3 right. Works for both even-
    and odd-length segments (9 or 10 LEDs, per cabinet)."""
    left_count = row if row else 0
    right_count = col if col else 0

    if count % 2 == 0:
        left_start, right_start = count // 2 - 1, count // 2
    else:
        # Odd-length segments have one true center pixel -- fold it into the left
        # (row) group instead of leaving it dark, so row/column stay one contiguous
        # block with no gap at the boundary (a dark center pixel reads as a skipped LED).
        left_start, right_start = count // 2, count // 2 + 1

    indices = []
    for i in range(left_count):
        idx = left_start - i
        if idx >= 0:
            indices.append(idx)
    for i in range(right_count):
        idx = right_start + i
        if idx < count:
            indices.append(idx)
    return indices


def render_locate(anim, now):
    elapsed = (now - anim["cycle_start"]) % pattern_length(anim)
    base, start, count, color = anim["base"], anim["start"], anim["count"], anim["color"]

    if elapsed < BREATHE_SEGMENT:
        # Smooth 0->1->0 breathe, repeated BREATHE_CYCLES times before the position readout.
        phase = elapsed % BREATHE_DURATION
        level = (1 - math.cos(2 * math.pi * phase / BREATHE_DURATION)) / 2
        rgb = _rgb_int(color, level * brightness)
        for i in range(count):
            pixels[base + start + i] = rgb
        return

    t = elapsed - BREATHE_SEGMENT
    if (anim["row"] or anim["col"]) and t < POSITION_HOLD:
        # Each lit LED gets its own distinct hue (not just anim's locate color) --
        # a same-color blob is hard to count behind a frosted diffuser, but evenly
        # spaced rainbow hues make each individual LED easy to pick out.
        ordered = _position_indices(count, anim["row"], anim["col"])
        n = len(ordered)
        lit_colors = {idx: _hsv_to_rgb_int(i * 360 / n, 1.0, brightness) for i, idx in enumerate(ordered)}
        for i in range(count):
            pixels[base + start + i] = lit_colors.get(i, 0)
        return

    # Pause segment (all off) between cycles.
    for i in range(count):
        pixels[base + start + i] = 0


def render_demo(now):
    """A single bright comet with a fading tail sweeps down channel 0, then back up
    channel 1, then down channel 2, etc. (serpentine) -- one strip lit at a time,
    not all of them at once. Its color slowly cycles as it travels."""
    t = now - demo["start"]
    cycle_len = NUM_STRANDS * DEMO_CHANNEL_TRAVEL_TIME
    t_in_cycle = t % cycle_len
    channel = int(t_in_cycle // DEMO_CHANNEL_TRAVEL_TIME)
    frac = (t_in_cycle % DEMO_CHANNEL_TRAVEL_TIME) / DEMO_CHANNEL_TRAVEL_TIME

    forward = (channel % 2 == 0)
    head = frac * (STRAND_LENGTH - 1) if forward else (1 - frac) * (STRAND_LENGTH - 1)
    hue = (t * DEMO_HUE_SPEED) % 360

    pixels.fill(0)
    base = channel * STRAND_LENGTH
    for offset in range(-DEMO_COMET_TAIL, 1):
        i = int(head) + (offset if forward else -offset)
        if 0 <= i < STRAND_LENGTH:
            level = 1.0 - (-offset / DEMO_COMET_TAIL)
            pixels[base + i] = _hsv_to_rgb_int(hue, 1.0, brightness * level)


def render_wave(now):
    """The whole cabinet as one canvas: a rainbow running along every strip at once,
    with each channel offset by WAVE_CHANNEL_PHASE degrees so the bands run diagonally
    down the cabinet rather than all eight strips showing the same colors in lockstep.

    Every pixel is written each frame, so no clearing is needed."""
    t = now - demo["start"]
    for channel in range(NUM_STRANDS):
        base = channel * STRAND_LENGTH
        channel_hue = channel * WAVE_CHANNEL_PHASE
        for i in range(STRAND_LENGTH):
            hue = (i * WAVE_HUE_PER_LED + channel_hue - t * WAVE_SPEED) % 360
            pixels[base + i] = _hsv_to_rgb_int(hue, 1.0, brightness)


def render_theater(now):
    """The classic chase: one pixel lit in every THEATER_SPACING, marching along each
    strip, with a hue gradient along the strip whose colors slowly drift. The lit
    pixels march *up* the strip as the offset grows."""
    t = now - demo["start"]
    offset = int(t * THEATER_STEPS_PER_SEC)
    hue_shift = t * THEATER_HUE_SPEED

    pixels.fill(0)
    for channel in range(NUM_STRANDS):
        base = channel * STRAND_LENGTH
        step = offset + channel * THEATER_CHANNEL_PHASE
        for i in range(STRAND_LENGTH):
            if (i + step) % THEATER_SPACING == 0:
                hue = (i * THEATER_HUE_PER_LED + hue_shift) % 360
                pixels[base + i] = _hsv_to_rgb_int(hue, 1.0, brightness)


def render_twinkle(now):
    """A slow starfield. Each strip keeps a small set of pixels fading up and then
    down again over TWINKLE_FADE seconds, with new ones appearing at random, so the
    cabinet looks like a scattering of slow stars rather than anything rhythmic.

    Sparkle state lives in the demo dict so it survives across frames but is thrown
    away when the pattern is switched off."""
    sparkles = demo.setdefault("sparkles", {})
    pixels.fill(0)
    for channel in range(NUM_STRANDS):
        active = sparkles.setdefault(channel, [])
        if len(active) < TWINKLE_TARGET and random.random() < TWINKLE_SPAWN_PER_FRAME:
            active.append({"i": random.randrange(STRAND_LENGTH), "start": now})

        kept = []
        for s in active:
            age = now - s["start"]
            if age >= TWINKLE_FADE * 2:
                continue  # faded out -- retire it
            level = age / TWINKLE_FADE
            if level > 1:
                level = 2 - level  # fade back down
            level = max(0.0, min(1.0, level))
            hue = (s["i"] * 7 + TWINKLE_HUE_SPREAD) % 360
            pixels[channel * STRAND_LENGTH + s["i"]] = _hsv_to_rgb_int(
                hue, TWINKLE_SATURATION, brightness * level
            )
            kept.append(s)
        sparkles[channel] = kept


def _hsv_to_rgb_int(h, s, v):
    h = h / 60.0
    i = int(h) % 6
    f = h - int(h)
    p = v * (1 - s)
    q = v * (1 - s * f)
    t = v * (1 - s * (1 - f))
    r, g, b = [
        (v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q),
    ][i]
    return (int(r * 255) << 16) | (int(g * 255) << 8) | int(b * 255)


def handle(msg):
    global room_light, demo, brightness, default_color

    cmd = msg.get("cmd")

    if cmd == "ping":
        return {"ok": True, "pong": True}

    if cmd == "set_defaults":
        if "brightness" in msg:
            b = msg["brightness"]
            if not isinstance(b, (int, float)) or not (0 <= b <= 1):
                return {"ok": False, "error": "brightness must be 0-1"}
            brightness = float(b)
        if "color" in msg:
            c = msg["color"]
            if not (isinstance(c, list) and len(c) == 3):
                return {"ok": False, "error": "color must be [r,g,b]"}
            default_color = tuple(c)
        return {"ok": True, "brightness": brightness, "color": list(default_color)}

    if cmd == "clear":
        channel = msg.get("channel")
        if channel == "all":
            stop_all_modes()
            return {"ok": True}
        if not isinstance(channel, int) or not (0 <= channel < NUM_STRANDS):
            return {"ok": False, "error": "bad channel"}
        clear_channel(channel)
        pixels.show()
        locate_animations.pop(channel, None)
        return {"ok": True}

    if cmd == "locate":
        channel = msg.get("channel")
        start = msg.get("start", 0)
        count = msg.get("count", 1)
        color = tuple(msg.get("color", default_color))
        duration_ms = msg.get("duration_ms", DEFAULT_LOCATE_DURATION_MS)
        row = msg.get("row")
        col = msg.get("col")

        if not isinstance(channel, int) or not (0 <= channel < NUM_STRANDS):
            return {"ok": False, "error": "bad channel"}
        if not isinstance(start, int) or not isinstance(count, int) or start < 0 or count < 1:
            return {"ok": False, "error": "bad start/count"}
        if start + count > STRAND_LENGTH:
            return {"ok": False, "error": "start/count exceeds STRAND_LENGTH -- raise it in code.py"}
        if row is not None and (not isinstance(row, int) or not (1 <= row <= 4)):
            return {"ok": False, "error": "row must be 1-4"}
        if col is not None and (not isinstance(col, int) or not (1 <= col <= 4)):
            return {"ok": False, "error": "col must be 1-4"}

        # Locate is exclusive with room_light/demo, but multiple channels can
        # locate at once (e.g. a drawer's left+right segments).
        room_light = None
        demo = None
        start_locate(channel, start, count, color, row, col, duration_ms)
        return {"ok": True}

    if cmd == "room_light":
        on = msg.get("on", True)
        locate_animations.clear()
        demo = None
        if on:
            color = tuple(msg.get("color", default_color))
            room_light = {"color": color}
            for ch in range(NUM_STRANDS):
                base = ch * STRAND_LENGTH
                rgb = _rgb_int(color, brightness)
                for i in range(STRAND_LENGTH):
                    pixels[base + i] = rgb
            pixels.show()
        else:
            room_light = None
            clear_all()
            pixels.show()
        return {"ok": True}

    if cmd == "demo":
        on = msg.get("on", True)
        mode = msg.get("mode", "comet")
        if mode not in DEMO_MODES:
            return {"ok": False, "error": "mode must be one of: " + ", ".join(DEMO_MODES)}
        locate_animations.clear()
        room_light = None
        if on:
            demo = {"start": time.monotonic(), "mode": mode}
        else:
            demo = None
            clear_all()
            pixels.show()
        return {"ok": True, "mode": mode}

    return {"ok": False, "error": "unknown cmd"}


while True:
    n = serial.in_waiting
    if n:
        buf += serial.read(n)
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
                reply = handle(msg)
            except ValueError:
                reply = {"ok": False, "error": "bad json"}
            serial.write((json.dumps(reply) + "\n").encode("utf-8"))

    now = time.monotonic()
    dirty = False

    if demo is not None:
        mode = demo.get("mode", "comet")
        if mode == "wave":
            render_wave(now)
        elif mode == "theater":
            render_theater(now)
        elif mode == "twinkle":
            render_twinkle(now)
        else:
            render_demo(now)
        dirty = True

    expired = [ch for ch, anim in locate_animations.items() if now >= anim["end"]]
    for ch in expired:
        clear_channel(ch)
        del locate_animations[ch]
        dirty = True
    for anim in locate_animations.values():
        render_locate(anim, now)
        dirty = True

    if dirty:
        pixels.show()

    time.sleep(0.02)
