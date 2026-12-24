"""Render one Bench Rack box label (2.25 x 1.25in, 457 x 254 dots) and emit raw ZPL."""
import argparse
import io
import os
from pathlib import Path

import barcode
from barcode.writer import ImageWriter
from PIL import Image, ImageDraw, ImageFont

W, H = 457, 254


def font(size):
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


def render(ordinal: int) -> Image.Image:
    row = (ordinal - 1) // 7 + 1
    box = (ordinal - 1) % 7 + 1
    code = f"B5D{ordinal:02d}-01"

    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    d.text((16, 4), f"{ordinal:02d}", font=font(88), fill=0)
    d.text((150, 40), f"row{row:02d} box{box:02d}", font=font(28), fill=0)

    buf = io.BytesIO()
    # 3 dots per module (0.3753 mm at 203 dpi): wide enough for a handheld wand, and the
    # narrowest bar must stay an exact number of dots or the scanner miscounts modules.
    barcode.get("code128", code, writer=ImageWriter()).write(
        buf, options={"module_width": 0.3753, "module_height": 12, "write_text": False,
                      "quiet_zone": 2.0, "dpi": 203})
    buf.seek(0)
    pic = Image.open(buf).convert("L")
    if pic.width > W - 32:
        pic = pic.resize((W - 32, int(pic.height * (W - 32) / pic.width)), Image.NEAREST)
    img.paste(pic, (16, 104))
    d.text((16, 104 + pic.height + 4), code, font=font(26), fill=0)
    return img


def to_zpl(img: Image.Image) -> bytes:
    """^GFA takes 1-bit rows padded to whole bytes, sent as hex pairs."""
    mono = img.convert("1")
    width_bytes = (W + 7) // 8
    rows = []
    for y in range(H):
        row_bits = 0
        for x in range(W):
            if mono.getpixel((x, y)) == 0:  # black
                row_bits |= 1 << (7 - (x % 8))
            if x % 8 == 7:
                rows.append(row_bits)
                row_bits = 0
        if W % 8:
            rows.append(row_bits)
    data = bytes(rows)
    # ^GFA,total_bytes,total_bytes,bytes_per_row,data -- the count appears twice and the third
    # field is the row stride, not the row count.
    header = (f"^XA\n^PW{W}\n^LL{H}\n^MNW\n^LH0,0\n^FO0,0\n"
              f"^GFA,{len(data)},{len(data)},{width_bytes},{data.hex().upper()}^FS\n^XZ\n")
    return header.encode("ascii")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", help="an ordinal (5) or a range (2-7)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    if "-" in args.spec:
        first, last = (int(part) for part in args.spec.split("-", 1))
    else:
        first = last = int(args.spec)
    ordinals = list(range(first, last + 1))

    payload = b"".join(to_zpl(render(n)) for n in ordinals)
    out = args.out or (f"/tmp/box{ordinals[0]:02d}.zpl" if len(ordinals) == 1
                       else f"/tmp/box{ordinals[0]:02d}-{ordinals[-1]:02d}.zpl")
    Path(out).write_bytes(payload)   # binary: no text encoding to state
    print(f"  wrote {out}: {len(ordinals)} label(s) {ordinals[0]}-{ordinals[-1]}, "
          f"{os.path.getsize(out)} bytes")
