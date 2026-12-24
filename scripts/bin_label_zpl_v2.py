"""Bin labels as ZPL, matching the app's sheet layout.

The sheet's portrait label is: number on top, barcode running vertically beneath it, code at
the bottom, on a 1.5 x 2in canvas. The stock feeds 2in wide x 1.5in long, so that canvas is
built at 305 x 406 dots and turned into the 406 x 305 page.

The eight labels beside the handle (41-48) are laid out landscape: number left, barcode
horizontal, code underneath — built directly at 406 x 305.

    python scripts/bin_label_zpl_v2.py --drawer 44 --from 1 --to 2 --out /tmp/bins.zpl
"""
import argparse
import io
import os
import sys

import barcode
from barcode.writer import ImageWriter
from PIL import Image, ImageDraw, ImageFont

DPI = 203
PAGE_W, PAGE_H = int(2 * DPI), int(1.5 * DPI)            # 406 x 305, as the stock feeds
PORTRAIT_W, PORTRAIT_H = int(1.5 * DPI), int(2 * DPI)    # 305 x 406, before turning

FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


def font(size):
    for path in FONTS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _barcode_pic(code, target_h, max_w):
    buf = io.BytesIO()
    barcode.get("code128", code, writer=ImageWriter()).write(
        buf, options={"module_width": 0.24, "module_height": 9, "write_text": False,
                      "quiet_zone": 2.0, "dpi": DPI})
    buf.seek(0)
    pic = Image.open(buf).convert("L")
    pic = pic.resize((int(pic.width * target_h / pic.height), target_h), Image.LANCZOS)
    if pic.width > max_w:
        pic = pic.resize((max_w, int(pic.height * max_w / pic.width)), Image.LANCZOS)
    return pic


def portrait_label(number, code, drawer_label):
    """Number / vertical barcode / code, stacked — 1.5 x 2in, then turned for the page."""
    img = Image.new("L", (PORTRAIT_W, PORTRAIT_H), 255)
    d = ImageDraw.Draw(img)

    d.text((PORTRAIT_W // 2, 14), str(number), font=font(140), fill=0, anchor="ma")

    pic = _barcode_pic(code, 230, PORTRAIT_W - 40).rotate(90, expand=True)
    img.paste(pic, ((PORTRAIT_W - pic.width) // 2, 190))

    d.text((PORTRAIT_W // 2, PORTRAIT_H - 64), code, font=font(28), fill=0, anchor="ma")
    d.text((PORTRAIT_W // 2, PORTRAIT_H - 32), drawer_label, font=font(22), fill=0, anchor="ma")

    return img.rotate(-90, expand=True)      # into the 406 x 305 page


def landscape_label(number, code, drawer_label):
    """Number / horizontal barcode, side by side — 2 x 1.5in, used beside the handle."""
    img = Image.new("L", (PAGE_W, PAGE_H), 255)
    d = ImageDraw.Draw(img)

    d.text((18, 12), str(number), font=font(140), fill=0)
    pic = _barcode_pic(code, 130, PAGE_W - 200)
    img.paste(pic, (195, 26))
    d.text((195, 168), code, font=font(26), fill=0)
    d.text((20, PAGE_H - 44), drawer_label, font=font(22), fill=0)
    return img


def to_zpl(img, bw, bh, pitch):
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
    return "\n".join([
        "^XA", f"^PW{bw}", f"^LL{pitch}", "^LH0,0", "^MNW",
        "^FO0,0^GFA,%d,%d,%d,%s^FS" % (len(data), len(data), bpr, data.hex()),
        "^XZ",
    ])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--drawer", type=int, default=44)
    ap.add_argument("--from", dest="start", type=int, default=1)
    ap.add_argument("--to", dest="end", type=int, default=48)
    ap.add_argument("--pitch", type=int, default=300, help="label length in dots (1.478in)")
    ap.add_argument("--out", default="/tmp/bin_labels.zpl")
    args = ap.parse_args()

    sys.path.insert(0, "/home/eric/sethsparts")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.chdir("/home/eric/sethsparts")
    import django
    django.setup()
    from inventory.models import Bin

    bins = Bin.objects.filter(drawer_id=args.drawer).order_by("bin_number")
    bins = bins.filter(bin_number__gte=args.start, bin_number__lte=args.end)

    blocks = []
    for b in bins:
        code = b.barcode_id or f"B{b.drawer.container.number}D{b.bin_number:02d}"
        if b.bin_number <= 40:
            img = portrait_label(b.bin_number, code, b.drawer.label)
        else:
            img = landscape_label(b.bin_number, code, b.drawer.label)
        blocks.append(to_zpl(img, PAGE_W, PAGE_H, args.pitch))

    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(blocks))
    print(f"  {args.out}: {len(blocks)} labels, {os.path.getsize(args.out)/1024:.0f} KB, "
          f"{PAGE_W}x{PAGE_H} dots, pitch {args.pitch}")


if __name__ == "__main__":
    main()
