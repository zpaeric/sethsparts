"""Render a handle label as a bitmap and emit ZPL that prints it at exact size.

The GX420d here is loaded with 1in-wide stock and a 4in label pitch, so the raster must be
203 dots across x 812 dots along the feed. Building the label as a normal 4x1 landscape
image and rotating it into that frame removes every ambiguity about page orientation.
"""
import io
import sys

from PIL import Image, ImageDraw, ImageFont
import barcode
from barcode.writer import ImageWriter

DPI = 203
SHORT = int(1 * DPI)   # 203 dots across the media
LONG = int(4 * DPI)    # 812 dots along the feed

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def font(size):
    for path in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def landscape(ordinal, where, code):
    """The label as the eye sees it: 4in across, 1in tall, white background."""
    img = Image.new("L", (LONG, SHORT), 255)
    draw = ImageDraw.Draw(img)

    draw.text((14, 4), ordinal, font=font(120), fill=0)
    draw.text((20, 150), where, font=font(30), fill=0)

    # Code128, rendered at a module width that fits the remaining space
    buf = io.BytesIO()
    bar = barcode.get("code128", code, writer=ImageWriter())
    # no text inside the barcode image: it is drawn separately so it cannot sit on the bars
    bar.write(buf, options={"module_width": 0.33, "module_height": 11.0, "write_text": False,
                            "quiet_zone": 2.0, "dpi": DPI})
    buf.seek(0)
    pic = Image.open(buf).convert("L")
    target_h = 108
    ratio = target_h / pic.height
    pic = pic.resize((int(pic.width * ratio), target_h), Image.LANCZOS)
    if pic.width > 400:
        ratio = 400 / pic.width
        pic = pic.resize((400, int(pic.height * ratio)), Image.LANCZOS)
    # 0.22in clear of the right edge: the stock is a shade under 4in and the outer
    # few dots fall past it, which clipped the last bars of the barcode
    bar_x = 812 - pic.width - 46
    img.paste(pic, (bar_x, 22))
    # code text centred under the bars, clear of them
    label_font = font(28)
    tw = draw.textlength(code, font=label_font)
    draw.text((bar_x + (pic.width - tw) / 2, 140), code, font=label_font, fill=0)
    return img


def to_zpl(img, bw=SHORT, bh=LONG):
    """Pack a 1-bit image into ^GFA; 1 bit = a printed (black) dot."""
    mono = img.convert("1")
    pixels = mono.load()
    bytes_per_row = (bw + 7) // 8
    data = bytearray()
    for y in range(bh):
        row = bytearray(bytes_per_row)
        for x in range(bw):
            if pixels[x, y] == 0:                      # 0 in mode "1" is black
                row[x // 8] |= 0x80 >> (x % 8)
        data.extend(row)
    hexed = data.hex()
    return "\n".join([
        "^XA",
        f"^PW{bw}",
        f"^LL{bh}",
        "^LH0,0",
        "^FO0,0^GFA,%d,%d,%d,%s^FS" % (len(data), len(data), bytes_per_row, hexed),
        "^XZ",
    ])


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    ordinal, where, code = (args + ["01", "col1 row01", "B2D1"])[:3]
    clockwise = "--ccw" not in sys.argv

    img = landscape(ordinal, where, code)
    if "--landscape" in sys.argv:
        # 4in across the head x 1in of feed: the ordinary way round for this stock
        zpl = to_zpl(img, bw=LONG, bh=SHORT)
    else:
        turned = img.rotate(-90 if clockwise else 90, expand=True)
        zpl = to_zpl(turned, bw=SHORT, bh=LONG)
    path = f"/tmp/handle_{code}.zpl"
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(zpl)
    print(f"  {path}: {len(zpl)} bytes, raster {SHORT}x{LONG} dots, "
          f"{'clockwise' if clockwise else 'anticlockwise'} rotation")
