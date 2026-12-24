"""Render bin labels as ZPL bitmaps for the 2 x 1.5in stock.

    python scripts/bin_label_zpl.py --drawer 44 --from 1 --to 48 --out /tmp/bins_44.zpl

2 x 1.5in at 203 dpi is 406 x 305 dots. ^PW/^LL declare that exactly and ^MNW makes the
printer find each gap, so nothing depends on a browser's page handling.
"""
import argparse
import io
import os
import sys

import barcode
from barcode.writer import ImageWriter
from PIL import Image, ImageDraw, ImageFont

DPI = 203
W, H = int(2 * DPI), int(1.5 * DPI)     # 406 x 305 dots

FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


def font(size):
    for path in FONTS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def bin_label(number, code, drawer_label):
    """One 2 x 1.5in label: number, barcode, code, drawer it belongs to."""
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)

    d.text((18, 14), str(number), font=font(150), fill=0)
    d.text((20, H - 58), drawer_label, font=font(24), fill=0)
    d.text((20, H - 92), code, font=font(26), fill=0)

    buf = io.BytesIO()
    barcode.get("code128", code, writer=ImageWriter()).write(
        buf, options={"module_width": 0.24, "module_height": 9, "write_text": False,
                      "quiet_zone": 2.0, "dpi": DPI})
    buf.seek(0)
    pic = Image.open(buf).convert("L")
    target_h = 150
    pic = pic.resize((int(pic.width * target_h / pic.height), target_h), Image.LANCZOS)
    max_w = 210
    if pic.width > max_w:
        pic = pic.resize((max_w, int(pic.height * max_w / pic.width)), Image.LANCZOS)
    img.paste(pic, (W - pic.width - 22, 40))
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
    ap.add_argument("--drawer", type=int, default=44, help="Drawer pk")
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
        blocks.append(to_zpl(bin_label(b.bin_number, code, b.drawer.label), W, H, args.pitch))

    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(blocks))
    print(f"  {args.out}: {len(blocks)} labels, {os.path.getsize(args.out)/1024:.0f} KB, "
          f"{W}x{H} dots, pitch {args.pitch}")


if __name__ == "__main__":
    main()
