"""Multi-up bin labels for a screw drawer — all on 4 x 6 stock, six sheets per drawer.

A-D  turned 90 degrees counter-clockwise before applying (artwork prints sideways):
     A 1,2,3,4 / 11,12,13,14     C 5,6,7,8 / 15,16,17,18
     B 21,22,23,24 / 31,32,33,34 D 25,26,27,28 / 35,36,37,38
E    turned like A-D, cut down the middle -- reads on the drawer as
     9 10 | 29 30  over  19 20 | 39 40
F    printed upright, cut across the middle -- as installed:
     top half 41,42 / 45,46   bottom half 43,44 / 47,48

Each half is 4 x 3 holding four 2 x 1.5in labels, with a bold cut line between them.

    python scripts/bin_sheets.py --drawer-label "col1 row01" --size all --out /tmp/a.zpl
"""
import argparse
import io
import os
import sys

import barcode
from barcode.writer import ImageWriter
from PIL import Image, ImageDraw, ImageFont

BASE = "/home/eric/sethsparts"
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.chdir(BASE)

import django  # noqa: E402

django.setup()

from inventory.models import Bin  # noqa: E402

DPI = 203
FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


def font(size):
    for path in FONTS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def barcode_pic(code, module_mm=0.2502, height_mm=12.0):
    """Code128 at a whole-dot module width, never resampled.

    At 203 dpi a 0.25mm module is exactly 2 dots. Squeezing the symbol to fit a cap
    resamples it to 1.5 dots and the bars come out unevenly spaced -- a laser wand
    cannot read that. If it does not fit, the layout has to change, not the bars.
    """
    buf = io.BytesIO()
    barcode.get("code128", code, writer=ImageWriter()).write(
        buf, options={"module_width": module_mm, "module_height": height_mm,
                      "write_text": False, "quiet_zone": 2.0, "dpi": DPI})
    buf.seek(0)
    return Image.open(buf).convert("L")


def held_1x5x2(number, code, drawer_label):
    """1.5 x 2in, as it reads after the 4 x 6 sheet is turned."""
    w, h = 304, 406
    img = Image.new("L", (w, h), 255)
    d = ImageDraw.Draw(img)
    d.text((14, 6), str(number), font=font(104), fill=0)
    pic = barcode_pic(code, height_mm=11.0)
    img.paste(pic, ((w - pic.width) // 2, 124))
    d.text((12, h - 62), code, font=font(22), fill=0)
    d.text((12, h - 36), drawer_label, font=font(17), fill=0)
    return img


def label_2x15(number, code, drawer_label):
    """2 x 1.5in for the halves: ordinal left, barcode perpendicular."""
    w, h = 406, 304
    img = Image.new("L", (w, h), 255)
    d = ImageDraw.Draw(img)
    d.text((16, 10), str(number), font=font(110), fill=0)
    pic = barcode_pic(code, height_mm=11.0)
    img.paste(pic, ((w - pic.width) // 2, 132))
    d.text((18, h - 62), code, font=font(24), fill=0)
    d.text((18, h - 36), drawer_label, font=font(20), fill=0)
    return img


def ticks(draw, x, y, w, h, tick=26):
    for (cx, cy, dx, dy) in ((x, y, 1, 1), (x + w, y, -1, 1),
                             (x, y + h, 1, -1), (x + w, y + h, -1, -1)):
        draw.line([cx, cy, cx + dx * tick, cy], fill=0, width=3)
        draw.line([cx, cy, cx, cy + dy * tick], fill=0, width=3)


def sheet_4x6_turned(top_row, bottom_row, render):
    """Printed sideways: right column = top_row, left column = bottom_row."""
    cw, ch = 406, 304
    img = Image.new("L", (2 * cw, 4 * ch), 255)
    draw = ImageDraw.Draw(img)
    for i, n in enumerate(top_row):
        img.paste(render(n).rotate(-90, expand=True), (cw, i * ch))
    for i, n in enumerate(bottom_row):
        img.paste(render(n).rotate(-90, expand=True), (0, i * ch))
    return img


def sheet_4x6_pairs(top_row, bottom_row, render):
    """One 4 x 6 holding two 4 x 3 halves, cut on the bold line between them.

    Same grid and same turn as the A-D sheets -- right column is top_row, left column
    is bottom_row -- so after the 90 degree turn the sheet reads
        9 10 | 29 30
        19 20 | 39 40
    """
    cw, ch = 406, 304
    img = Image.new("L", (2 * cw, 4 * ch), 255)
    draw = ImageDraw.Draw(img)
    for i, n in enumerate(top_row):
        img.paste(render(n).rotate(-90, expand=True), (cw, i * ch))
    for i, n in enumerate(bottom_row):
        img.paste(render(n).rotate(-90, expand=True), (0, i * ch))

    y = 2 * ch
    draw.line([0, y, img.width - 1, y], fill=0, width=6)
    for x in (0, img.width - 1):
        draw.line([x, y - 12, x, y + 12], fill=0, width=6)
    return img


def sheet_4x6_stacked(top_half, bottom_half, render):
    """One 4 x 6 holding two 4 x 3 halves stacked, cut on the bold line at the 3in mark.

    Used for F: printed upright, exactly as the sheet already installed on the drawer.
    """
    cw, ch = 406, 304
    img = Image.new("L", (2 * cw, 4 * ch), 255)
    draw = ImageDraw.Draw(img)
    for half, numbers in ((0, top_half), (1, bottom_half)):
        for i, n in enumerate(numbers):
            r, c = divmod(i, 2)
            img.paste(render(n), (c * cw, (half * 2 + r) * ch))
    y = 2 * ch
    draw.line([0, y, img.width - 1, y], fill=0, width=6)
    for x in (0, img.width - 1):
        draw.line([x, y - 12, x, y + 12], fill=0, width=6)
    return img


def to_zpl(img, pitch):
    bw, bh = img.width, img.height
    mono = img.convert("1")
    px = mono.load()
    bpr = (bw + 7) // 8
    data = bytearray()
    for y in range(bh):
        row = bytearray(bpr)
        for x in range(bw):
            if px[x, y] == 0:
                row[x // 8] |= 0x80 >> (x % 8)
        data.extend(row)
    return "\n".join(["^XA", f"^PW{bw}", f"^LL{pitch}", "^LH0,0", "^MNW",
                      "^FO0,0^GFA,%d,%d,%d,%s^FS" % (len(data), len(data), bpr, data.hex()),
                      "^XZ"])


AB_CD = [
    ([1, 2, 3, 4], [11, 12, 13, 14]),
    ([21, 22, 23, 24], [31, 32, 33, 34]),
    ([5, 6, 7, 8], [15, 16, 17, 18]),
    ([25, 26, 27, 28], [35, 36, 37, 38]),
]
SHEET_E = ([9, 10, 29, 30], [19, 20, 39, 40])
SHEET_F = ([41, 42, 45, 46], [43, 44, 47, 48])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--drawer-label", required=True)
    ap.add_argument("--container", type=int, default=2)
    ap.add_argument("--size", choices=["all", "abcd", "e", "f"], default="all")
    ap.add_argument("--sheet", type=int)
    ap.add_argument("--out", required=True)
    ap.add_argument("--preview", help="also save a PNG of the artwork")
    args = ap.parse_args()

    bins = {b.bin_number: (b.barcode_id or f"B{args.container}D{b.bin_number:02d}")
            for b in Bin.objects.filter(drawer__container__number=args.container,
                                        drawer__label__iexact=args.drawer_label.strip())}
    if not bins:
        raise SystemExit(f'no drawer "{args.drawer_label}" in container {args.container}')

    label = args.drawer_label
    blocks = []

    if args.size in ("all", "abcd"):
        for i, (top, bottom) in enumerate(AB_CD, start=1):
            if args.sheet and args.sheet != i:
                continue
            img = sheet_4x6_turned(top, bottom, lambda n: held_1x5x2(n, bins[n], label))
            blocks.append(to_zpl(img, 1216))

    if args.size in ("all", "e"):
        if not args.sheet or args.sheet == 5:
            img = sheet_4x6_pairs(SHEET_E[0], SHEET_E[1], lambda n: held_1x5x2(n, bins[n], label))
            blocks.append(to_zpl(img, 1216))
            if args.preview:
                img.save(args.preview)
                img.rotate(90, expand=True).save(args.preview.replace(".png", "-turned.png"))

    if args.size in ("all", "f"):
        if not args.sheet or args.sheet == 6:
            img = sheet_4x6_stacked(SHEET_F[0], SHEET_F[1], lambda n: label_2x15(n, bins[n], label))
            blocks.append(to_zpl(img, 1216))
            if args.preview:
                img.save(args.preview)
                img.rotate(90, expand=True).save(args.preview.replace(".png", "-turned.png"))

    if not blocks:
        raise SystemExit("nothing matched that sheet number")
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(blocks))
    print(f"  {args.out}: {len(blocks)} sheet(s), {os.path.getsize(args.out)/1024/1024:.2f} MB")


if __name__ == "__main__":
    main()
