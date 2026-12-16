#!/usr/bin/env python3
"""Convert an XWD root-window dump to PNG using Pillow (with a raw fallback)."""
import struct, sys
from PIL import Image


def convert(src, dst, crop=None):
    try:
        im = Image.open(src)
        im.load()
    except Exception:
        with open(src, "rb") as f:
            data = f.read()
        # XWDFileHeader is big-endian; 100 bytes in X11R7 (header_size may vary)
        fields = struct.unpack(">25I", data[:100])
        header_size = fields[0]
        pixmap_format, pixmap_depth, width, height = fields[2], fields[3], fields[4], fields[5]
        bpp, bpl, ncolors = fields[11], fields[12], fields[19]
        off = header_size + ncolors * 12
        pixels = data[off:off + bpl * height]
        # 24-bit ZPixmap is stored as packed BGR (3 bytes/pixel), 32-bit as BGRX.
        bytes_pp = max(1, bpp // 8)
        rawmode = {3: "BGR", 4: "BGRX"}.get(bytes_pp, "BGRX")
        img = Image.frombuffer("RGB", (width, height), pixels, "raw", rawmode, bpl, 1)
        im = img
    if crop:
        im = im.crop(tuple(crop))
    im.save(dst)
    return im.size


if __name__ == "__main__":
    crop = None
    if len(sys.argv) > 3 and "," in sys.argv[3]:
        crop = [int(x) for x in sys.argv[3].split(",")]
    print(convert(sys.argv[1], sys.argv[2], crop))
