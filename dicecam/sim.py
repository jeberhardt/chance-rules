"""Fake camera photos of the tray, for testing without a Pi camera.

`python3 server.py --sim` uses this in place of the camera. Each "throw" puts a
white die with a band sticker and a grey pip die at random spots and angles,
with the camera looking down at a slight slant, a lamp-like gradient, soft
shadows and sensor noise.
"""
import math
import random
import time

import cv2
import numpy as np

from vision import band_face

FELT = (58, 67, 34)          # BGR, the tray page's #22433A
PIPS = {1: [(0, 0)], 2: [(-1, -1), (1, 1)], 3: [(-1, -1), (0, 0), (1, 1)],
        4: [(-1, -1), (1, -1), (-1, 1), (1, 1)], 5: [(-1, -1), (1, -1), (0, 0), (-1, 1), (1, 1)],
        6: [(-1, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (1, 1)]}


def die_patch(kind, face, turn, px):
    """Top view of a die, axis-aligned, px x px BGR plus alpha."""
    img = np.zeros((px, px, 3), np.uint8)
    a = np.zeros((px, px), np.uint8)
    r = int(px * 0.18)
    body = (238, 240, 242) if kind == "white" else (153, 143, 138)
    cv2.rectangle(a, (r, 0), (px - 1 - r, px - 1), 255, -1)
    cv2.rectangle(a, (0, r), (px - 1, px - 1 - r), 255, -1)
    for cx, cy in [(r, r), (px - 1 - r, r), (r, px - 1 - r), (px - 1 - r, px - 1 - r)]:
        cv2.circle(a, (cx, cy), r, 255, -1)
    img[:] = body
    if kind == "white":
        s = int(px * 0.8)
        f = band_face(face, s)
        f = np.ascontiguousarray(np.rot90(f, -turn))           # turn quarter steps clockwise
        o = (px - s) // 2 + random.randint(-2, 2)
        img[o:o + s, o:o + s] = cv2.cvtColor(f, cv2.COLOR_GRAY2BGR)
    else:
        for x, y in PIPS[face]:
            cv2.circle(img, (int(px / 2 + x * px * 0.27), int(px / 2 + y * px * 0.27)),
                       int(px * 0.09), (250, 250, 250), -1, cv2.LINE_AA)
    return img, a


class SimCamera:
    """Behaves like the real camera: read() returns a BGR frame."""

    def __init__(self, size=(1280, 960), tray_px=760, die_frac=16 / 127, empty_first=True):
        self.W, self.H = size
        self.T = tray_px
        self.die_px = int(tray_px * die_frac)
        rng = np.random.default_rng(3)
        j = lambda: rng.uniform(-25, 25)
        cx, cy, h = self.W / 2, self.H / 2, tray_px / 2
        # tray corners in the camera frame (TL, TR, BR, BL): a slight slant
        self.corners = [[cx - h + j() + 30, cy - h + j()], [cx + h + j() - 30, cy - h + j()],
                        [cx + h + j() + 10, cy + h + j()], [cx - h + j() - 10, cy + h + j()]]
        self.truth = None
        self.empty = empty_first
        self.next_at = time.time() + 4
        self.throw()

    def throw(self):
        T, p = self.T, self.die_px
        while True:
            pos = [(random.uniform(p, T - p), random.uniform(p, T - p)) for _ in range(2)]
            if math.dist(*pos) > p * 1.8:
                break
        self.truth = []
        for (x, y), kind in zip(pos, ("white", "grey")):
            self.truth.append({"kind": kind, "face": random.randint(1, 6), "turn": random.randint(0, 3),
                               "lean": random.uniform(-44, 44), "x": x, "y": y})

    def tray_image(self, with_dice=True):
        T, p = self.T, self.die_px
        img = np.full((T, T, 3), FELT, np.uint8)
        if not with_dice:
            return img
        for d in self.truth:
            body, alpha = die_patch(d["kind"], d["face"], d["turn"], p)
            big = int(p * 1.6)
            canvas = np.zeros((big, big, 3), np.uint8)
            am = np.zeros((big, big), np.uint8)
            o = (big - p) // 2
            canvas[o:o + p, o:o + p] = body
            am[o:o + p, o:o + p] = alpha
            M = cv2.getRotationMatrix2D((big / 2, big / 2), -d["lean"], 1.0)  # clockwise lean
            canvas = cv2.warpAffine(canvas, M, (big, big), flags=cv2.INTER_LINEAR)
            am = cv2.warpAffine(am, M, (big, big), flags=cv2.INTER_LINEAR)
            x0, y0 = int(d["x"] - big / 2), int(d["y"] - big / 2)
            # soft shadow, down-right
            sh = cv2.GaussianBlur(am, (0, 0), p * 0.08).astype(np.float32) / 255 * 0.55
            sx, sy = x0 + int(p * 0.12), y0 + int(p * 0.14)
            self._blend(img, np.zeros_like(canvas), sh, sx, sy)
            self._blend(img, canvas, am.astype(np.float32) / 255, x0, y0)
        return img

    @staticmethod
    def _blend(img, src, a, x0, y0):
        T = img.shape[0]
        h, w = a.shape
        xa, ya, xb, yb = max(0, x0), max(0, y0), min(T, x0 + w), min(T, y0 + h)
        if xa >= xb or ya >= yb:
            return
        s = src[ya - y0:yb - y0, xa - x0:xb - x0].astype(np.float32)
        al = a[ya - y0:yb - y0, xa - x0:xb - x0][..., None]
        roi = img[ya:yb, xa:xb].astype(np.float32)
        img[ya:yb, xa:xb] = (roi * (1 - al) + s * al).astype(np.uint8)

    def frame(self, with_dice=True):
        tray = self.tray_image(with_dice)
        src = np.float32([[0, 0], [self.T, 0], [self.T, self.T], [0, self.T]])
        M = cv2.getPerspectiveTransform(src, np.float32(self.corners))
        out = np.full((self.H, self.W, 3), (40, 40, 44), np.uint8)
        out = cv2.warpPerspective(tray, M, (self.W, self.H), dst=out, borderMode=cv2.BORDER_TRANSPARENT)
        # lamp gradient + noise + a little blur
        yy, xx = np.mgrid[0:self.H, 0:self.W].astype(np.float32)
        g = 0.85 + 0.25 * (1 - ((xx - self.W * 0.35) ** 2 + (yy - self.H * 0.3) ** 2) / (self.W ** 2))
        out = out.astype(np.float32) * g[..., None]
        out += np.random.normal(0, 3, out.shape)
        out = cv2.GaussianBlur(np.clip(out, 0, 255).astype(np.uint8), (3, 3), 0)
        return out

    def read(self):
        now = time.time()
        if now > self.next_at:          # a new throw every 6 s; empty for the first few s
            self.empty = False
            self.throw()
            self.next_at = now + 6
        time.sleep(0.08)
        return self.frame(not self.empty)
