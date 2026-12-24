"""Write ZPL for a drawer's bin labels, in the layout that passed on the printer.

Big ordinal at the left, barcode perpendicular to it (bars horizontal, stacked down) at full
height, code and drawer label bottom-left. 2 x 1.5in = 406 x 305 dots; ^MNW makes the printer
find each gap; pitch 300 keeps 48 labels from creeping.

    python scripts/bin_labels.py --drawer-label "col1 row08" --from 1 --to 48 --out /tmp/b.zpl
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
from bin_label_zpl_v2 import PAGE_H, PAGE_W, to_zpl  # noqa: E402

FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


def font(size):
    for path in FONTS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def label(number, code, drawer_label):
    img = Image.new("L", (PAGE_W, PAGE_H), 255)
    d = ImageDraw.Draw(img)

    d.text((16, 40), str(number), font=font(170), fill=0)

    buf = io.BytesIO()
    # 2 dots per module at 203 dpi = 0.2502mm; do not resize afterwards, or the bars stop
    # being an exact number of dots wide and a scanner can read 8 as 1
    barcode.get("code128", code, writer=ImageWriter()).write(
        buf, options={"module_width": 0.2502, "module_height": 10, "write_text": False,
                      "quiet_zone": 2.0, "dpi": 203})
    buf.seek(0)
    pic = Image.open(buf).convert("L")
    # scale to a fixed box and centre it: max 150 dots across, 265 tall, leaving 20 dots
    # (0.1in) top and bottom so nothing sits on the die-cut edge
    pic = pic.rotate(90, expand=True)          # bars horizontal, stacked down the label
    # scale only in whole-number steps: 1:1 where it fits, otherwise a straight nearest
    # resize that keeps bar edges on dot boundaries
    if pic.height > PAGE_H - 30:
        step = (PAGE_H - 30) / pic.height
        pic = pic.resize((max(1, int(pic.width * step)), PAGE_H - 30), Image.NEAREST)
    top = (PAGE_H - pic.height) // 2
    img.paste(pic, (PAGE_W - pic.width - 24, top))
    print(f"    barcode block {pic.width}x{pic.height} at y={top}, "
          f"bottom edge {top + pic.height} of {PAGE_H}")

    d.text((22, PAGE_H - 54), code, font=font(26), fill=0)
    d.text((22, PAGE_H - 26), drawer_label, font=font(22), fill=0)
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--drawer-label", required=True, help='e.g. "col1 row08"')
    ap.add_argument("--container", type=int, default=2)
    ap.add_argument("--from", dest="start", type=int, default=1)
    ap.add_argument("--to", dest="end", type=int, default=48)
    ap.add_argument("--pitch", type=int, default=300)
    ap.add_argument("--out", default="/tmp/bin_labels.zpl")
    args = ap.parse_args()

    bins = Bin.objects.filter(
        drawer__container__number=args.container,
        drawer__label__iexact=args.drawer_label.strip(),
    ).select_related("drawer").order_by("bin_number")
    if not bins.exists():
        raise SystemExit(f'no drawer "{args.drawer_label}" in container {args.container}')

    bins = bins.filter(bin_number__gte=args.start, bin_number__lte=args.end)

    blocks, codes = [], []
    for b in bins:
        code = b.barcode_id or f"B{args.container}D{b.bin_number:02d}"
        codes.append(code)
        blocks.append(to_zpl(label(b.bin_number, code, b.drawer.label), PAGE_W, PAGE_H, args.pitch))

    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(blocks))
    print(f"  {args.drawer_label}: {len(blocks)} labels ({codes[0]} .. {codes[-1]}), "
          f"{os.path.getsize(args.out)/1024/1024:.2f} MB, pitch {args.pitch}")


if __name__ == "__main__":
    main()
