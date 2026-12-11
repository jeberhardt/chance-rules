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
    or if it got clearly *brighter*. A white die on coloured felt passes
    the first test; a die brighter than the felt passes the second.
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


class Viewpoint:
    """Where the camera is above the tray, worked out from the tapped corners.

    The corners are tapped on the tray's rim, so the tray view is the camera
    picture projected onto the rim's plane. The felt lies `floor_px` below
    that. Seen from a camera off to one side, anything below the rim shows up
    pulled toward the point under the camera, the more the deeper it is: the
    felt looks smaller and shifted, and a die's top face (closer to the rim
    than its foot) lands further out than its foot, with its sides showing in
    between. Knowing the camera's position, we can predict a die's outline
    anywhere in the tray, and find where it stands on the felt and where its
    top face is.

    Positions on the felt are kept in tray px (0..S across the tray's inner
    side, as if seen from straight above); see() turns them into tray-view px.

    Recomputed each time the corners are tapped, so a case lid that sits at a
    slightly different angle only needs the corners tapped again.
    """

    def __init__(self, nadir=None, height_px=None, floor_px=0.0):
        self.nadir = nadir            # point under the camera, tray px (may lie outside the tray)
        self.height_px = height_px    # camera height above the rim, tray px
        self.floor_px = floor_px      # felt's depth below the rim, tray px

    @classmethod
    def from_corners(cls, corners, frame_size, tray_mm, S, hfov_deg=66.0, floor_mm=0.0):
        """hfov_deg: the lens's horizontal field of view across the whole picture
        (66 for the Camera Module 3 standard lens using the full sensor).
        floor_mm: how far the felt lies below the rim where the corners were tapped."""
        try:
            w, h = frame_size
            f = (w / 2) / math.tan(math.radians(hfov_deg) / 2)
            K = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1]], np.float64)
            obj = np.float64([[0, 0, 0], [tray_mm, 0, 0], [tray_mm, tray_mm, 0], [0, tray_mm, 0]])
            ok, rvec, tvec = cv2.solvePnP(obj, np.float64(corners), K, None, flags=cv2.SOLVEPNP_IPPE)
            if not ok:
                return cls()
            R, _ = cv2.Rodrigues(rvec)
            cx, cy, cz = (-R.T @ tvec).ravel()   # x right, y down the tray, z down into the tray
            if -cz < tray_mm * 0.5:             # nonsense (e.g. made-up corners): treat as straight above
                return cls()
            px = S / tray_mm
            return cls((cx * px, cy * px), -cz * px, floor_mm * px)
        except Exception as e:
            print("couldn't work out the camera position:", e)
            return cls()

    @property
    def known(self):
        return self.nadir is not None

    def scale(self, depth_px):
        """How big something depth_px below the rim looks, relative to at the rim."""
        if not self.known:
            return 1.0
        return self.height_px / (self.height_px + depth_px)

    def see(self, p, depth_px):
        """Where a point at p on the tray (seen from straight above), depth_px
        below the rim, shows up in the tray view."""
        if not self.known:
            return tuple(p)
        k, n = self.scale(depth_px), self.nadir
        return (n[0] + k * (p[0] - n[0]), n[1] + k * (p[1] - n[1]))

    def _depths(self, die_px):
        return self.floor_px, max(0.0, self.floor_px - die_px)   # foot, top face

    def foot_from_middle(self, m, die_px):
        """The middle of the die's outline lies about halfway between where its
        foot and its top face show up; undo that to find where it stands."""
        if not self.known:
            return tuple(m)
        foot_d, top_d = self._depths(die_px)
        k, n = (self.scale(foot_d) + self.scale(top_d)) / 2, self.nadir
        return (n[0] + (m[0] - n[0]) / k, n[1] + (m[1] - n[1]) / k)

    def outline(self, foot, lean, die_px):
        """The die's expected outline in the tray view: its foot and its top, and
        the sides between."""
        foot_d, top_d = self._depths(die_px)
        sq = cv2.boxPoints((tuple(foot), (die_px, die_px), lean))
        pts = [self.see(p, foot_d) for p in sq] + [self.see(p, top_d) for p in sq]
        return cv2.convexHull(np.float32(pts))

    def top_face(self, foot, die_px):
        """(x, y, side) of the die's top face in the tray view."""
        top_d = self._depths(die_px)[1]
        x, y = self.see(foot, top_d)
        return x, y, die_px * self.scale(top_d)

    def foot_seen(self, foot, die_px):
        """Where the die's foot shows up in the tray view."""
        return self.see(foot, self._depths(die_px)[0])


def _overlap(contour, outline):
    """Intersection over union of a found shape and an expected outline."""
    pts = np.vstack([contour.reshape(-1, 2), outline.reshape(-1, 2)])
    x0, y0 = np.floor(pts.min(0)).astype(int) - 1
    x1, y1 = np.ceil(pts.max(0)).astype(int) + 2
    a = np.zeros((y1 - y0, x1 - x0), np.uint8)
    b = a.copy()
    cv2.drawContours(a, [contour - [x0, y0]], -1, 1, cv2.FILLED)
    cv2.fillConvexPoly(b, np.int32(np.round(outline.reshape(-1, 2) - [x0, y0])), 1)
    inter = np.count_nonzero(a & b)
    return inter / max(1, np.count_nonzero(a | b))


def _best_lean(contour, foot, die_px, view, first_guess):
    """The lean whose expected outline matches the found shape best:
    1° steps, then 0.25° around the best."""
    def score(t):
        return _overlap(contour, view.outline(foot, t, die_px))
    best = max(np.arange(-45.0, 45.0, 1.0), key=score)
    best = max(np.arange(best - 1.0, best + 1.01, 0.25), key=score)
    if score(first_guess) > score(best):
        best = first_guess
    return ((best + 45.0) % 90.0) - 45.0, score(best)


def find_dice(tray, background, die_px, ab_thresh=18, l_thresh=35, view=None):
    """Returns (dice, rejects, mask). dice: [{x, y, side, lean, top}] in tray px:
    x, y is where the die stands on the felt (that decides the cell), top is
    (x, y, side) of its top face, which is what the face reader looks at.
    rejects are things that changed but aren't die-shaped (a hand, a shadow
    joined to the die, a die only partly seen), each with the reason, so the
    caller knows the tray isn't settled and can say why.
    Sizes and shapes are judged against how a die should look at that spot,
    seen from the camera's position (view)."""
    view = view or Viewpoint()
    mask = die_mask(tray, background, ab_thresh, l_thresh)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    dice, rejects = [], []
    min_area = (0.35 * die_px) ** 2
    for c in contours:
        area = cv2.contourArea(c)
        if area < min_area:
            continue  # specks
        rect = cv2.minAreaRect(c)
        (rx, ry), (w, h), _ = rect
        m = cv2.moments(c)
        middle = (m["m10"] / m["m00"], m["m01"] / m["m00"]) if m["m00"] else (rx, ry)
        foot = view.foot_from_middle(middle, die_px)
        lo, hi = 0.25 * die_px, tray.shape[0] - 0.25 * die_px
        if not (lo <= foot[0] <= hi and lo <= foot[1] <= hi):
            continue  # not standing on the felt (light on the rim or walls): can't be a die
        lean0 = lean_angle(cv2.boxPoints(rect))
        expect = view.outline(foot, lean0, die_px)
        e_rect = cv2.minAreaRect(expect)
        (_, _), (ew, eh), _ = e_rect
        hull_area = cv2.contourArea(cv2.convexHull(c))
        size = math.sqrt(hull_area / max(1.0, cv2.contourArea(expect)))
        aspect = (max(w, h) / max(1.0, min(w, h))) / (max(ew, eh) / max(1.0, min(ew, eh)))
        fill = area / max(1.0, hull_area)
        overlap = None
        if size < 0.7:
            why = "too small"
        elif size > 1.35:
            why = "too big"
        elif aspect >= 1.3:
            why = "not square"
        elif fill <= 0.8:
            why = "not solid"
        else:
            lean, overlap = _best_lean(c, foot, die_px, view, lean0)
            if overlap < 0.7:
                why = "not square"
            else:
                tx, ty, ts = view.top_face(foot, die_px)
                fx, fy = view.foot_seen(foot, die_px)
                dice.append({"x": float(foot[0]), "y": float(foot[1]), "side": float(die_px),
                             "seen": (float(fx), float(fy)),
                             "lean": float(lean), "top": (float(tx), float(ty), float(ts)),
                             "outline": view.outline(foot, lean, die_px).reshape(-1, 2).tolist()})
                continue
        rejects.append({"x": float(rx), "y": float(ry), "box": cv2.boxPoints(rect).tolist(),
                        "why": why, "size": size, "aspect": aspect, "fill": fill})
    return dice, rejects, mask


def explain(rejects, die_px):
    """One sentence on why the first not-a-die shape was turned down."""
    r = rejects[0]
    n = f" ({len(rejects)} shapes)" if len(rejects) > 1 else ""
    if r["why"] == "too small":
        return (f"Found a shape {r['size']:.1f}× the expected die size{n}. If it's the die, only part of it "
                "counts as die: lower Colour change and Brightening, or check Die side and Tray inner side, mm.")
    if r["why"] == "too big":
        return (f"Found a shape {r['size']:.1f}× the expected die size{n}. A shadow or glare may be joined to it: "
                "raise Colour change and Brightening. Or check Die side and Tray inner side, mm, and the corners.")
    if r["why"] == "not square":
        return (f"Found a shape {r['aspect']:.1f}× longer than wide{n}. Something is touching the die, "
                "or a shadow is joined to it: raise Colour change and Brightening.")
    return (f"Found a die-sized shape with holes (only {r['fill']:.0%} solid){n}. Dark bands or glare aren't "
            "counting as die: lower Colour change and Brightening.")


def crop_die(tray, d, fill=0.95):
    """The die cut out and turned square, CROP x CROP, die filling `fill` of it.
    OpenCV's positive rotation is anticlockwise on screen, so rotating by the
    (clockwise) lean undoes it."""
    x, y, side = d.get("top") or (d["x"], d["y"], d["side"])   # the top face, where the stickers are
    scale = CROP * fill / side
    M = cv2.getRotationMatrix2D((x, y), d["lean"], scale)
    M[0, 2] += CROP / 2 - x
    M[1, 2] += CROP / 2 - y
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



# ---- tile dice: white quarter-circle bands on dark blue, as in chance_rules.html

_OPR = 1.54344                     # dice-tiles-design.js: OPR


def _level(k, size):
    """dice-tiles-design.js levelRadius: band n runs from level 2n-2 to 2n-1."""
    return size * (1 - (1 / _OPR) ** (k / _OPR))


def tile_face(slots, size):
    """A tile face as a size x size grey image, band corner bottom-left (turn 1):
    white (240) bands in the given band slots (1 = the quarter disc in the
    corner, 6 = the outermost), dark (45) elsewhere. Gold dots are left out."""
    big = size * 4
    yy, xx = np.mgrid[0:big, 0:big].astype(np.float32) + 0.5
    r = np.hypot(xx, yy - big)
    img = np.full((big, big), 45, np.uint8)
    for b in slots:
        lo = 0.0 if b == 1 else _level(2 * b - 2, big)
        img[(r >= lo) & (r < _level(2 * b - 1, big))] = 240
    return cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)


# Every face a tile die can show: n bands counted out from the corner, or in
# from the far side (chance_rules.html's reverse bands). A single far-side
# band is too thin to see, so it isn't tried.
_TILE_FACES = sorted({tuple(range(1, v + 1)) for v in range(1, 7)} |
                     {tuple(range(7 - v, 7)) for v in range(2, 7)})
_TILE_TEMPLATES = {}


def _tile_templates(t):
    if t not in _TILE_TEMPLATES:
        _TILE_TEMPLATES[t] = [[np.ascontiguousarray(np.rot90(tile_face(f, t), -k)) for k in range(4)]
                              for f in _TILE_FACES]
    return _TILE_TEMPLATES[t]


def band_corner(crop, sizes=(0.80, 0.86, 0.92)):
    """Which corner a tile die's white bands curve around, for a squared-up
    die. Slides every tile face, turned all four ways, over the crop (at a
    few sizes, so a crop a bit off-centre still matches) and takes the turn
    that matches best. It needs no face, so it works before the face reader
    is trained. Returns (turn index 0..3 as in CORNERS, score, margin over
    the next best turn). About 30 ms on a Pi 5."""
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    best = np.full(4, -1.0)
    for f in sizes:
        for face in _tile_templates(int(round(crop.shape[0] * f))):
            for k, tpl in enumerate(face):
                best[k] = max(best[k], float(cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED).max()))
    k = int(np.argmax(best))
    return k, float(best[k]), float(best[k] - np.sort(best)[-2])


# ---- keeping the tapped corners on the tray when the camera moves -----------------
ALIGN_SCALE = 0.25      # the alignment works on a quarter-size grey picture


def _grey(frame, scale):
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    g = cv2.resize(g, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(g, (5, 5), 0).astype(np.float32)


def align_mask(corners, shape, scale, grow=0.35, floor=0.75):
    """What the alignment compares: a ring of the tray's walls, rim and the case
    around them. The far background (the room, people beside the table) is
    left out, and so is the middle of the floor, where hands and dice go and
    which, being plain, says little about where the camera is."""
    c = np.float32(corners) * scale
    mid = c.mean(axis=0)
    m = np.zeros(shape[:2], np.uint8)
    cv2.fillConvexPoly(m, np.int32(np.round((c - mid) * (1 + grow) + mid)), 255)
    cv2.fillConvexPoly(m, np.int32(np.round((c - mid) * floor + mid)), 0)
    return m


def _scaled(M, scale):
    """A homography between small pictures, as one between full-size pictures."""
    D = np.diag([scale, scale, 1.0])
    return np.linalg.inv(D) @ M @ D


def _features_guess(r, c, mask):
    """Rough homography ref -> cur from matched ORB features, for a big move
    (the lid shut and opened again). None when there's too little to match."""
    orb = cv2.ORB_create(1500)
    k1, d1 = orb.detectAndCompute(r.astype(np.uint8), mask)
    k2, d2 = orb.detectAndCompute(c.astype(np.uint8), None)
    if d1 is None or d2 is None or len(k1) < 12 or len(k2) < 12:
        return None
    m = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(d1, d2)
    if len(m) < 12:
        return None
    a = np.float32([k1[x.queryIdx].pt for x in m])
    b = np.float32([k2[x.trainIdx].pt for x in m])
    M, inl = cv2.findHomography(a, b, cv2.RANSAC, 3.0)
    if M is None or inl.sum() < 12:
        return None
    return M


def _ecc(r, c, mask, M):
    """Refine M by matching brightness patterns (ECC). Affine, not a full
    perspective fit: on a mostly plain tray the extra freedom drifts."""
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6)
    try:
        cc, A = cv2.findTransformECC(r, c, np.float32(M[:2] / M[2, 2]), cv2.MOTION_AFFINE, crit, mask, 5)
    except cv2.error:            # didn't converge
        return 0.0, None
    return float(cc), np.vstack([A, [0, 0, 1]]).astype(np.float64)


MIN_CONTRAST = 0.4      # the picture must keep this share of the reference's contrast


def find_move(ref, cur, corners, guess=None, scale=ALIGN_SCALE):
    """How the camera picture moved since ref: (H, score), with H mapping a point
    in ref to the same spot in cur (full-size pixels) and score how well they
    match, 1.0 perfect. Copes with a change of light; a dark or covered
    picture (lid shut, hand over the lens) gives (None, 0.0).
    guess: the last H found, tried first."""
    r, c = _grey(ref, scale), _grey(cur, scale)
    mask = align_mask(corners, r.shape, scale)
    if c.std() < MIN_CONTRAST * r[mask > 0].std():
        return None, 0.0
    best = (0.0, None)
    starts = [np.eye(3)] if guess is None else [_scaled(guess, 1 / scale), np.eye(3)]
    for M in starts + ["features"]:
        if isinstance(M, str):               # a big move: start from matched features
            M = _features_guess(r, c, mask)
            if M is None:
                break
        score, M = _ecc(r, c, mask, M)
        if M is not None and score > best[0]:
            best = (score, M)
        if best[0] > 0.98:                   # an ECC false fit scores lower than this
            break
    score, M = best
    if M is None:
        return None, 0.0
    last = np.eye(3) if guess is None else guess
    if max(map(math.dist, move_corners(corners, _scaled(M, scale)), move_corners(corners, last))) < 1.0:
        return last, score                    # no change since the last check: skip the fine pass
    # finish on a picture twice as big, for the last pixel or two
    fine = scale * 2
    r2, c2 = _grey(ref, fine), _grey(cur, fine)
    s2, M2 = _ecc(r2, c2, align_mask(corners, r2.shape, fine), _scaled(_scaled(M, scale), 1 / fine))
    if M2 is not None and s2 >= score - 0.01:
        return _scaled(M2, fine), s2
    return _scaled(M, scale), score


def move_corners(corners, H):
    return cv2.perspectiveTransform(np.float32(corners)[None], H)[0].tolist()
