"""Reclassify the Electronics category into the finer buckets, with a review sheet.

Run with --apply to write; without it, only reports and writes /tmp/electronics_reclass.csv.
"""
import csv
import os
import re
import sys

sys.path.insert(0, "/home/eric/sethsparts")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django  # noqa: E402

django.setup()
from inventory.models import Category, Part  # noqa: E402

# Order matters: the first rule that matches wins, so specific things (battery, motor,
# prototype PCB) come before generic ones (module/board), and part types (capacitor,
# resistor) before the connector/board catch-alls.
RULES = [
    # displays first: an OLED panel's name often also says "LED"
    ("Display", r"oled|\blcd\b|\btft\b|display|\bscreen\b|e-?ink|epaper|\b7-seg"),
    ("Battery", r"batter|18650|li-?ion|lipo|\b9v\b|\ba23\b|\bcr2032\b|coin cell|battery holder|battery clip|battery tab"),
    ("Prototyping PCB", r"prototype pcb|proto ?board|perf ?board|strip ?board|\bpcb\b"),
    ("Solenoid", r"solenoid"),
    ("Motor & driver", r"\bmotors?\b|stepper|servo|actuator|a4988|drv\d|l298|motor driver"),
    ("Capacitor", r"capacitor|\buf\b|\bnf\b|\bpf\b"),
    ("Resistor", r"resistor|\bohms?\b|kohm|\b\d+(\.\d+)?k\b|\b\d+(\.\d+)?r\b"),
    ("Microcontroller", r"arduino|\bmcu\b|itsybitsy|feather|teensy|raspberry pi pico|\bnano\b|\bmega\b|m5 ?stack"),
    ("IC", r"\bic\b|op ?amp|74hc|74ls|cd40|ne555|\blm\d|attiny|atmega|ch340|ams1117"),
    ("Diode", r"diode|1n4\d|1n5\d|schottky|zener|rectifier"),
    ("Transistor", r"transistor|2n\d|bc\d|mosfet|irf\d"),
    ("LED", r"\bled\b|neopixel|ws2812|\brgb\b|led star|led ring|led strip"),
    ("Switch & relay", r"switch|relay|button|tactile|toggle|circuit breaker|\bbreaker\b"),
    ("Sensor", r"sensor|thermistor|\bimu\b|accelerometer|gyro|hall effect"),
    ("Inductor", r"inductor|\bcoil\b|choke|ferrite bead"),
    ("Crystal", r"crystal|resonator|oscillator"),
    ("Connector", r"connector|header|\bjack\b|\bplug\b|socket|jst|dupont|terminal|banana|rca|\busb|\bhdmi\b|\bdip\b"),
    ("Power supply", r"power supply|\bpsu\b|adapter|wall wart|converter|\bbuck\b|\bboost\b"),
    ("Wire & cable", r"\bwire\b|cable|\bcord\b|\blead\b"),
    ("Module & board", r"module|\bboards?\b|breakout|devkit|esp32|esp8266|stm32|rp2040|eibot|ftdi"),
    ("Hardware (small)", r"screw|standoff|spacer|\bnut\b|washer|\bpin\b"),
]


def classify(name):
    low = (name or "").lower()
    for label, pattern in RULES:
        if re.search(pattern, low):
            return label
    return "Electronics"          # no confident bucket: leave it where it is


parts = list(Part.objects.filter(category__name="Electronics").select_related("category"))
plan = [(p, classify(p.name)) for p in parts]

counts = {}
for _, label in plan:
    counts[label] = counts.get(label, 0) + 1

print(f"  Electronics parts: {len(plan)}")
for label in sorted(counts, key=lambda k: -counts[k]):
    print(f"    {counts[label]:4}  {label}")

with open("/tmp/electronics_reclass.csv", "w", newline="", encoding="utf-8") as fh:
    writer = csv.writer(fh)
    writer.writerow(["part", "from", "to"])
    for part, label in sorted(plan, key=lambda pair: (pair[1], pair[0].name)):
        writer.writerow([part.name, part.category.name if part.category else "", label])
print("  review sheet: /tmp/electronics_reclass.csv")

if "--apply" in sys.argv:
    made = 0
    for label in counts:
        if label == "Electronics":
            continue
        _, created = Category.objects.get_or_create(name=label)
        made += 1 if created else 0
    by_name = {c.name: c for c in Category.objects.all()}
    changed = 0
    for part, label in plan:
        if label == "Electronics":
            continue
        part.category = by_name[label]
        part.save(update_fields=["category"])
        changed += 1
    print(f"  applied: {changed} parts reclassified, {made} new categories")
else:
    print("  (dry run — add --apply to write)")
