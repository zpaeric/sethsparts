"""Write handle-label ZPL for a range of drawers.

    python scripts/build_handle_labels.py --from 1 --to 23 --out /tmp/handles_1_23.zpl

Each label is an 812 x 203 dot bitmap (4in across the head, 1in of feed) with ^MNW so the
printer stops at each gap and ^LL matching the stock's true pitch. The GX420d eats these
as raw ZPL; the browser path cannot produce them reliably.
"""
import argparse
import os
import sys

BASE = "/home/eric/sethsparts"
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.chdir(BASE)

import django  # noqa: E402

django.setup()

from inventory.models import Container  # noqa: E402
from zpl_label_bitmap import LONG, landscape, to_zpl  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", type=int, default=2)
    parser.add_argument("--from", dest="start", type=int, default=1)
    parser.add_argument("--to", dest="end", type=int, default=46)
    parser.add_argument("--pitch", type=int, default=200, help="label length in dots (0.985in)")
    parser.add_argument("--out", default="/tmp/handles.zpl")
    args = parser.parse_args()

    container = Container.objects.get(number=args.container)
    drawers = list(container.drawers.order_by("label"))
    if args.end > len(drawers):
        raise SystemExit(f"container #{args.container} has {len(drawers)} drawers")

    blocks = []
    for ordinal, drawer in enumerate(drawers, start=1):
        if not (args.start <= ordinal <= args.end):
            continue
        code = drawer.barcode_id or f"B{container.number}D{ordinal}"
        img = landscape(f"{ordinal:02d}", drawer.label, code)
        block = to_zpl(img, bw=LONG, bh=args.pitch).replace("^LH0,0", "^LH0,0\n^MNW")
        blocks.append(block)

    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(blocks))

    first = drawers[args.start - 1]
    last = drawers[args.end - 1]
    print(f"  {args.out}: {len(blocks)} labels "
          f"({args.start:02d} {first.label} .. {args.end:02d} {last.label}), "
          f"{os.path.getsize(args.out)/1024/1024:.2f} MB, pitch {args.pitch} dots")


if __name__ == "__main__":
    main()
