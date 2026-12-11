#!/usr/bin/env python3
"""
Show a QR code full-screen on the Adafruit PiTFT 3.5" (HX8357D) framebuffer.

Usage:
  python3 pitft_qr.py "https://example.com"
  python3 pitft_qr.py "hello" --preview qr.png     # save a PNG instead (no screen needed)
  python3 pitft_qr.py "hello" --rotate 0          # no turn (default is 90 degrees)
  python3 pitft_qr.py "hello" --shift-x 0 --shift-y 0  # dead centre
  python3 pitft_qr.py --clear                       # blank the screen

Needs: sudo apt install python3-qrcode python3-pil python3-numpy
Your user must be in the 'video' group to write /dev/fbN (the default Pi user is).
"""
import argparse
import fcntl
import struct
import sys

import numpy as np
import qrcode
from PIL import Image

FBIOGET_VSCREENINFO = 0x4600

# Default nudge away from dead centre, in pixels, as seen in the upright
# picture (+x is right, +y is down).
# Override with --shift-x / --shift-y.
OFFSET_X = 5
OFFSET_Y = 93

# Default width and height of the code, border included, in pixels.
# Override with --size; --size 0 picks the biggest whole-pixel size that fits.
SIZE = 284


def find_fb(hint):
    """Return the framebuffer number whose name contains `hint` (see /proc/fb)."""
    with open("/proc/fb") as f:
        for line in f:
            num, name = line.split(maxsplit=1)
            if hint in name.lower():
                return int(num)
    sys.exit(f"No framebuffer matching '{hint}' in /proc/fb. Is the PiTFT driver loaded?")


def fb_info(n):
    """Visible width, height, bits per pixel and bytes per row of /dev/fbN."""
    with open(f"/dev/fb{n}", "rb") as f:
        raw = fcntl.ioctl(f, FBIOGET_VSCREENINFO, bytes(160))
    xres, yres, _, _, _, _, bpp = struct.unpack_from("7I", raw)
    with open(f"/sys/class/graphics/fb{n}/stride") as f:
        stride = int(f.read())
    return xres, yres, bpp, stride


def render(data, w, h, fg="black", bg="white", dx=0, dy=0, size=0):
    """Draw the QR code `size` pixels square (0 = as large as fits), centred,
    then nudged by (dx, dy)."""
    img = Image.new("RGB", (w, h), bg)

    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                       box_size=1, border=2)
    qr.add_data(data)
    qr.make(fit=True)
    q = qr.make_image(fill_color=fg, back_color=bg).convert("RGB")

    modules = q.size[0]
    if size > 0:
        # Fixed size, so the code looks the same whatever the data. Squares may
        # be a pixel uneven; it never gets bigger than the screen.
        side = min(size, w, h)
    else:
        # Whole-pixel scaling keeps every module the same size, which scans
        # better. Leave room for the offset so the code can move the full amount.
        room = min(w - 2 * abs(dx), h - 2 * abs(dy))
        side = modules * max(1, room // modules)
    if modules > side:
        print("Warning: too much data to fit cleanly; shorten it.", file=sys.stderr)
    q = q.resize((side, side), Image.NEAREST)

    # Apply the offset, but keep the whole code (border included) on screen.
    left = min(max(0, (w - side) // 2 + dx), w - side)
    top = min(max(0, (h - side) // 2 + dy), h - side)
    img.paste(q, (left, top))
    return img


def to_fb_bytes(img, bpp, stride):
    a = np.asarray(img.convert("RGB"), dtype=np.uint16)
    h, w, _ = a.shape
    if bpp == 16:  # RGB565, little-endian
        px = ((a[..., 0] >> 3) << 11) | ((a[..., 1] >> 2) << 5) | (a[..., 2] >> 3)
        rows = px.astype("<u2").view(np.uint8).reshape(h, w * 2)
    elif bpp == 32:  # BGRA
        b = np.asarray(img.convert("RGBA"), dtype=np.uint8)[..., [2, 1, 0, 3]]
        rows = np.ascontiguousarray(b).reshape(h, w * 4)
    else:
        sys.exit(f"Unsupported {bpp} bits per pixel")
    buf = np.zeros((h, stride), dtype=np.uint8)
    buf[:, :rows.shape[1]] = rows
    return buf.tobytes()


def draw_rotated(args, w, h, fg, bg):
    """Render for the turned orientation, then rotate back to the screen's size."""
    # The shift is in the picture's own directions, i.e. as you see it when
    # --rotate turns the picture upright for the way the screen is held.
    dx, dy = args.shift_x, args.shift_y
    if args.rotate in (90, 270):
        img = render(args.data, h, w, fg, bg, dx, dy, args.size)
    else:
        img = render(args.data, w, h, fg, bg, dx, dy, args.size)
    # PIL rotates counter-clockwise, so negate for clockwise.
    return img.rotate(-args.rotate, expand=True) if args.rotate else img


def show(data, name="hx8357", rotate=90, shift_x=OFFSET_X, shift_y=OFFSET_Y, size=SIZE):
    """Draw a QR code for `data` on the PiTFT, as `pitft_qr.py <data>` does
    with its defaults. For server.py, which shows each save's link here.
    Raises OSError (or SystemExit, from find_fb) when there's no screen."""
    n = find_fb(name)
    w, h, bpp, stride = fb_info(n)
    args = argparse.Namespace(data=data, rotate=rotate, shift_x=shift_x, shift_y=shift_y, size=size)
    img = draw_rotated(args, w, h, "black", "white")
    with open(f"/dev/fb{n}", "r+b") as f:
        f.write(to_fb_bytes(img, bpp, stride))


def main():
    p = argparse.ArgumentParser(description="Show a QR code on the PiTFT.")
    p.add_argument("data", nargs="?", help="Text or URL to encode")
    p.add_argument("--fb", type=int, help="Framebuffer number (default: auto-detect)")
    p.add_argument("--name", default="hx8357", help="Name to look for in /proc/fb")
    p.add_argument("--invert", action="store_true", help="White code on black")
    p.add_argument("--shift-x", type=int, default=OFFSET_X, metavar="PX",
                   help=f"Move the code right by PX pixels; negative moves left (default: {OFFSET_X})")
    p.add_argument("--shift-y", type=int, default=OFFSET_Y, metavar="PX",
                   help=f"Move the code down by PX pixels; negative moves up (default: {OFFSET_Y})")
    p.add_argument("--size", type=int, default=SIZE, metavar="PX",
                   help=f"Width and height of the code in pixels; 0 = biggest that fits (default: {SIZE})")
    p.add_argument("--rotate", type=int, choices=[0, 90, 180, 270], default=90,
                   help="Turn the picture clockwise by this many degrees (default: 90)")
    p.add_argument("--clear", action="store_true", help="Blank the screen and exit")
    p.add_argument("--preview", metavar="PNG", help="Save a 480x320 PNG instead of drawing")
    args = p.parse_args()

    if not args.data and not args.clear:
        p.error("give the text or URL to encode, or --clear")

    fg, bg = ("white", "black") if args.invert else ("black", "white")

    if args.preview:
        draw_rotated(args, 480, 320, fg, bg).save(args.preview)
        print(f"Saved {args.preview}")
        return

    n = args.fb if args.fb is not None else find_fb(args.name)
    w, h, bpp, stride = fb_info(n)

    if args.clear:
        img = Image.new("RGB", (w, h), "black")
    else:
        img = draw_rotated(args, w, h, fg, bg)

    with open(f"/dev/fb{n}", "r+b") as f:
        f.write(to_fb_bytes(img, bpp, stride))
    print(f"Drew on /dev/fb{n} ({w}x{h}, {bpp}-bit)")


if __name__ == "__main__":
    main()
