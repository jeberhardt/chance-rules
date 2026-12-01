"""Finding and measuring dice in the tray image.

Everything here works on the *tray view*: the camera picture warped so the
tray's inner square fills an S x S image, top-left = grid row 1, col 1.
Angles use screen convention (y down): a positive angle is a clockwise lean,
the same convention as the grid page's canvas.
"""
import math

import cv2
import numpy as np

CROP = 64  # side of the square die crop fed to the classifier

# Corner order after de-rotating a die: matches the grid's TURN numbering
# (turn 1 = bottom-left, 2 = top-left, 3 = top-right, 4 = bottom-right).
CORNERS = ("bottom-left", "top-left", "top-right", "bottom-right")


def homography(corners, S):
    """corners: tray's inner corners in the camera frame, in the order
    top-left, top-right, bottom-right, bottom-left."""
    src = np.float32(corners)
    dst = np.float32([[0, 0], [S, 0], [S, S], [0, S]])
    return cv2.getPerspectiveTransform(src, dst)


def warp(frame, H, S):
    return cv2.warpPerspective(frame, H, (S, S), flags=cv2.INTER_LINEAR)


def die_mask(tray, background, ab_thresh, l_thresh):
    """Pixels that belong to a die.

    Shadows only make the felt darker and keep its colour, so they are ignored:
    a pixel counts if its *colour* (Lab a, b) moved away from the empty tray's,
    or if it got clearly *brighter*. White and grey dice on coloured felt pass
    the first test; dice brighter than the felt pass the second.
    """
    a = cv2.cvtColor(cv2.GaussianBlur(tray, (5, 5), 0), cv2.COLOR_BGR2LAB).astype(np.int16)
    b = cv2.cvtColor(cv2.GaussianBlur(background, (5, 5), 0), cv2.COLOR_BGR2LAB).astype(np.int16)
    d_ab = np.abs(a[..., 1] - b[..., 1]) + np.abs(a[..., 2] - b[..., 2])
    d_l = a[..., 0] - b[..., 0]
    mask = ((d_ab > ab_thresh) | (d_l > l_thresh)).astype(np.uint8) * 255
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, k)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k, iterations=2)
    return mask


def lean_angle(box):
    """Angle of a square's edge, folded into [-45, 45): how far it sits off square."""
    (x0, y0), (x1, y1) = box[0], box[1]
    a = math.degrees(math.atan2(y1 - y0, x1 - x0))
    return ((a + 45.0) % 90.0) - 45.0


def find_dice(tray, background, die_px, ab_thresh=18, l_thresh=35):
    """Returns (dice, blobs, mask). dice: [{x, y, side, lean}] in tray px.
    blobs counts things that changed but aren't die-shaped (a hand, two
    dice touching), so the caller knows the tray isn't settled."""
    mask = die_mask(tray, background, ab_thresh, l_thresh)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    dice, blobs = [], 0
    min_area = (0.35 * die_px) ** 2
    for c in contours:
        area = cv2.contourArea(c)
        if area < min_area:
            continue  # specks
        rect = cv2.minAreaRect(c)
        (cx, cy), (w, h), _ = rect
        side = (w + h) / 2
        square = max(w, h) / max(1.0, min(w, h)) < 1.3
        solid = area / max(1.0, w * h) > 0.78
        sized = 0.7 * die_px <= side <= 1.35 * die_px
        if not (square and solid and sized):
            blobs += 1
            continue
        dice.append({"x": float(cx), "y": float(cy), "side": float(side),
                     "lean": lean_angle(cv2.boxPoints(rect))})
    return dice, blobs, mask


def crop_die(tray, d, fill=0.95):
    """The die cut out and turned square, CROP x CROP, die filling `fill` of it.
    OpenCV's positive rotation is anticlockwise on screen, so rotating by the
    (clockwise) lean undoes it."""
    scale = CROP * fill / d["side"]
    M = cv2.getRotationMatrix2D((d["x"], d["y"]), d["lean"], scale)
    M[0, 2] += CROP / 2 - d["x"]
    M[1, 2] += CROP / 2 - d["y"]
    return cv2.warpAffine(tray, M, (CROP, CROP), flags=cv2.INTER_AREA,
                          borderMode=cv2.BORDER_REPLICATE)


def band_face(v, size, ratio=0.5):
    """The band face for value v as a size x size grey image (paper 236, ink 27),
    drawn exactly like the grid page's drawBandFace / drawTile with turn 1:
    bands on the diagonal, stacked from the bottom-left corner."""
    s = float(size)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) + 0.5
    x, y = xx - s / 2, yy - s / 2
    v_ = (y - x) / math.sqrt(2)          # distance along the stacking diagonal
    D, P = s / math.sqrt(2), s * math.sqrt(2) / 6
    W = P * ratio
    img = np.full((size, size), 236, np.uint8)
    for i in range(v):
        img[(v_ >= D - i * P - W) & (v_ < D - i * P)] = 27
    return img


_TEMPLATES = {}


def _templates(face, t):
    key = (face, t)
    if key not in _TEMPLATES:
        base = band_face(face, t)
        # turn k+1: start corner moved k quarter turns clockwise (BL, TL, TR, BR)
        _TEMPLATES[key] = [np.ascontiguousarray(np.rot90(base, -k)) for k in range(4)]
    return _TEMPLATES[key]


def band_turn(crop, face, sizes=(0.66, 0.72, 0.78, 0.84)):
    """Which corner the bands start from, for a squared-up die whose face is
    known. Slides the four turned versions of that band face over the crop
    (at a few sticker sizes, so a sticker a bit off-centre or a bit small still
    matches). Returns (turn index 0..3 as in CORNERS, score, margin)."""
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    g = cv2.normalize(g, None, 0, 255, cv2.NORM_MINMAX)
    best = np.full(4, -1.0)
    for f in sizes:
        t = int(round(CROP * f))
        for k, tpl in enumerate(_templates(face, t)):
            r = cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED)
            best[k] = max(best[k], float(r.max()))
    k = int(np.argmax(best))
    margin = float(best[k] - np.sort(best)[-2])
    return k, float(best[k]), margin
