"""Tests for the dice camera system: the dicecam software, the Pi camera and
the PiTFT screen.

Run on the Pi, from this folder:
    python3 -m pytest test_dicecam.py -v                  everything that can run here
    python3 -m pytest test_dicecam.py -v -m "not hardware"  software only (any machine)
    python3 -m pytest test_dicecam.py -v -m camera          just the camera
    python3 -m pytest test_dicecam.py -v -m tft             just the screen
    DICECAM_LOOK=1 python3 -m pytest test_dicecam.py -m tft -s   also asks you to look at the screen

Three groups:
  dicecam   the software (vision, tracker, throw decision, face reader, web
            server), tested with sim.py's fake photos and an in-process server
            on a spare port. Never writes to data/.
  camera    the real camera. While the dicecam service runs it owns the
            camera, so these go through the running server (DICECAM_URL,
            default http://localhost:8181). With the service stopped they
            open the camera directly instead.
  tft       the Adafruit PiTFT 3.5" (HX8357D) framebuffer used by pitft_qr.py.
            The screen's picture is saved first and put back afterwards.

Hardware tests skip themselves, with the reason, when the hardware or the
server isn't there.
"""
import json
import math
import os
import random
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import cv2
import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import model                     # noqa: E402
import pitft_qr                  # noqa: E402
import server                    # noqa: E402
import vision                    # noqa: E402
from sim import SimCamera        # noqa: E402

LIVE = os.environ.get("DICECAM_URL", "http://localhost:8181").rstrip("/")
LOOK = os.environ.get("DICECAM_LOOK") == "1"


# ---- helpers ------------------------------------------------------------------------
def http_get(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, dict(r.headers), r.read()


def live_json(path):
    return json.loads(http_get(LIVE + path)[2])


def live_image(view):
    body = http_get(f"{LIVE}/frame.jpg?view={view}")[2]
    img = cv2.imdecode(np.frombuffer(body, np.uint8), cv2.IMREAD_COLOR)
    assert img is not None, f"/frame.jpg?view={view} isn't a JPEG"
    return img


def live_server_up():
    try:
        http_get(LIVE + "/api/state", timeout=2)
        return True
    except (urllib.error.URLError, OSError):
        return False


def service_active():
    if not shutil.which("systemctl"):
        return False
    r = subprocess.run(["systemctl", "is-active", "dicecam"], capture_output=True, text=True)
    return r.stdout.strip() == "active"


def lean_diff(a, b):
    """Difference between two leans, which repeat every 90 degrees."""
    d = (a - b) % 90
    return min(d, 90 - d)


def sim_die(face=3, turn=0, lean=12.0, x=300.0, y=200.0, seed=1):
    """One sim die on the felt: (tray with die, empty tray, truth, die_px)."""
    random.seed(seed)
    np.random.seed(seed)
    cam = SimCamera(size=(1280, 960), tray_px=600)
    cam.truth = [{"face": face, "turn": turn, "lean": lean, "x": x, "y": y}]
    return cam.tray_image(True), cam.tray_image(False), cam.truth[0], cam.die_px


def tile_crop(slots, k, size=vision.CROP):
    """A squared-up tile die crop: a white rim round a tile face turned k quarters clockwise."""
    face = np.ascontiguousarray(np.rot90(vision.tile_face(slots, int(size * 0.86)), -k))
    g = np.full((size, size), 235, np.uint8)
    o = (size - face.shape[0]) // 2
    g[o:o + face.shape[0], o:o + face.shape[0]] = face
    return cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)


# =====================================================================================
# DICECAM: the software
# =====================================================================================
@pytest.mark.dicecam
class TestGeometry:
    def test_homography_maps_tapped_corners_to_tray_corners(self):
        corners = [[110, 95], [905, 120], [880, 870], [95, 840]]
        H = vision.homography(corners, 600)
        out = cv2.perspectiveTransform(np.float32(corners)[None], H)[0]
        assert np.allclose(out, [[0, 0], [600, 0], [600, 600], [0, 600]], atol=1e-3)

    def test_focus_window_covers_tray_and_rim_in_sensor_pixels(self):
        """2304x1296 is the whole 4608x2592 sensor binned 2x2: the window doubles,
        grows 10% each side for the rim, and stays inside the sensor."""
        corners = [[700, 200], [1500, 200], [1500, 1000], [700, 1000]]
        assert server.af_window(corners, (2304, 1296), (0, 0, 4608, 2592)) == (1240, 240, 1920, 1920)
        x, y, w, h = server.af_window([[0, 0], [2304, 0], [2304, 1296], [0, 1296]], (2304, 1296), (16, 8, 4576, 2576))
        assert (x, y, x + w, y + h) == (16, 8, 16 + 4576, 8 + 2576)

    @pytest.mark.parametrize("deg,expect", [(0, 0), (10, 10), (44, 44), (46, -44), (90, 0), (-30, -30), (135, -45)])
    def test_lean_angle_folds_into_plus_minus_45(self, deg, expect):
        box = cv2.boxPoints(((50, 50), (20, 20), deg))
        assert lean_diff(vision.lean_angle(box), expect) < 0.5

    def test_viewpoint_from_real_config_is_sane(self):
        """The camera height and position worked out from the saved corners
        should be physically plausible (it hangs above the tray, not beside it)."""
        cfg = server.load_config()
        if not cfg.get("corners"):
            pytest.skip("corners not tapped yet")
        S = int(cfg["tray_px"])
        v = vision.Viewpoint.from_corners(cfg["corners"], cfg["camera_size"], cfg["tray_mm"], S,
                                          cfg.get("lens_hfov_deg", 66), cfg.get("floor_depth_mm", 0.0))
        assert v.known
        mm = cfg["tray_mm"] / S
        assert 80 < v.height_px * mm < 600, "camera height off: check corners, tray_mm and lens_hfov_deg"
        assert -S < v.nadir[0] < 2 * S and -S < v.nadir[1] < 2 * S, "camera isn't over the tray"


@pytest.mark.dicecam
class TestFindDice:
    @pytest.mark.parametrize("lean", [-40, -15, 0, 7, 30])
    @pytest.mark.parametrize("x,y", [(80, 90), (300, 300), (520, 480)])
    def test_finds_one_die_where_it_is(self, x, y, lean):
        tray, empty, truth, die_px = sim_die(lean=lean, x=x, y=y)
        dice, rejects, _ = vision.find_dice(tray, empty, die_px)
        assert rejects == []
        assert len(dice) == 1
        d = dice[0]
        assert math.dist((d["x"], d["y"]), (x, y)) < 0.15 * die_px
        assert lean_diff(d["lean"], lean) < 3

    def test_empty_tray_finds_nothing(self):
        _, empty, _, die_px = sim_die()
        dice, rejects, mask = vision.find_dice(empty, empty.copy(), die_px)
        assert dice == [] and rejects == [] and mask.max() == 0

    def test_shadow_alone_is_ignored(self):
        _, empty, _, die_px = sim_die()
        shaded = empty.copy()
        cv2.circle(shaded, (300, 300), 60, (0, 0, 0), -1)
        shaded = cv2.addWeighted(empty, 0.55, shaded, 0.45, 0)   # darker, same colour
        dice, rejects, _ = vision.find_dice(shaded, empty, die_px)
        assert dice == [] and rejects == []

    def test_hand_sized_shape_is_rejected_with_a_reason(self):
        _, empty, _, die_px = sim_die()
        hand = empty.copy()
        cv2.ellipse(hand, (300, 300), (150, 60), 20, 0, 360, (150, 170, 210), -1)
        dice, rejects, _ = vision.find_dice(hand, empty, die_px)
        assert dice == []
        assert rejects and rejects[0]["why"] in ("too big", "not square")
        assert vision.explain(rejects, die_px)

    def test_whole_pipeline_through_the_camera_slant(self):
        """Camera frame -> homography -> tray view -> die found where it was put."""
        random.seed(4)
        np.random.seed(4)
        cam = SimCamera(size=(1280, 960), tray_px=600)
        cam.truth = [{"face": 5, "turn": 2, "lean": -20.0, "x": 420.0, "y": 150.0}]
        H = vision.homography(cam.corners, 600)
        tray = vision.warp(cam.frame(True), H, 600)
        empty = vision.warp(cam.frame(False), H, 600)
        dice, _, _ = vision.find_dice(tray, empty, cam.die_px)
        assert len(dice) == 1
        assert math.dist((dice[0]["x"], dice[0]["y"]), (420, 150)) < 0.25 * cam.die_px

    def test_crop_is_square_and_sized_for_the_model(self):
        tray, empty, _, die_px = sim_die()
        d = vision.find_dice(tray, empty, die_px)[0][0]
        crop = vision.crop_die(tray, d)
        assert crop.shape == (vision.CROP, vision.CROP, 3)
        assert crop.mean() > 150      # mostly white die, not felt


@pytest.mark.dicecam
class TestBandCorner:
    @pytest.mark.parametrize("k", range(4))
    @pytest.mark.parametrize("slots", [(1,), (1, 2, 3), (1, 2, 3, 4, 5, 6), (4, 5, 6)])
    def test_reads_the_corner_the_bands_curve_around(self, slots, k):
        got, score, margin = vision.band_corner(tile_crop(slots, k))
        assert got == k, f"bands from {vision.CORNERS[k]}, read {vision.CORNERS[got]}"
        assert margin > 0.05

    def test_corner_names_match_the_grid_turn_numbering(self):
        assert vision.CORNERS == ("bottom-left", "top-left", "top-right", "bottom-right")


@pytest.mark.dicecam
class TestTracker:
    S, SETTLE = 600, 0.8
    DIE = [{"x": 300.0, "y": 300.0}]

    def feed(self, t, dice, times, blobs=0, start=0.0, step=0.125):
        states = []
        for i in range(times):
            states.append(t.update(dice, blobs, start + i * step, self.S, self.SETTLE)[0])
        return states

    def test_still_die_settles_then_is_ready(self):
        t = server.Tracker()
        states = self.feed(t, self.DIE, 10)
        assert states[0] == "moving"
        assert "settling" in states
        assert states[-1] == "ready"

    def test_reported_throw_is_not_sent_again(self):
        t = server.Tracker()
        self.feed(t, self.DIE, 10)
        t.mark_reported(self.DIE)
        assert self.feed(t, self.DIE, 10, start=2.0)[-1] == "done"

    def test_picking_up_the_die_rearms(self):
        t = server.Tracker()
        self.feed(t, self.DIE, 10)
        t.mark_reported(self.DIE)
        assert self.feed(t, [], 1, start=2.0) == ["empty"]
        assert self.feed(t, self.DIE, 12, start=3.0)[-1] == "ready"

    def test_moving_die_never_ready(self):
        t = server.Tracker()
        for i in range(20):
            state, _ = t.update([{"x": 100.0 + 20 * i, "y": 300.0}], 0, i * 0.125, self.S, self.SETTLE)
            assert state != "ready"

    def test_other_shapes_in_tray_block_reading(self):
        t = server.Tracker()
        assert "ready" not in self.feed(t, self.DIE, 20, blobs=1)

    def test_window_is_capped(self):
        t = server.Tracker()
        self.feed(t, self.DIE, 100)
        assert len(t.window) <= server.Tracker.WINDOW_MAX


class _Reader:
    ready = True
    info = {}


@pytest.mark.dicecam
class TestDecide:
    def app(self, **cfg):
        c = {**server.DEFAULTS, "white_turn": "random", "grid": 4, "tray_px": 600, **cfg}
        a = server.DiceCam.__new__(server.DiceCam)      # skip __init__: no files, no camera
        a.cfg, a.reader = c, _Reader()
        return a

    def window(self, x, y, label="white-4", p=0.9, lean=5.0, n=5):
        return [[{"x": x, "y": y, "label": label, "p": p, "lean": lean}] for _ in range(n)]

    @pytest.mark.parametrize("x,y,row,col", [(10, 10, 1, 1), (590, 10, 1, 4), (10, 590, 4, 1),
                                             (590, 590, 4, 4), (160, 310, 3, 2)])
    def test_cell_from_position(self, x, y, row, col):
        r, problem = self.app().decide(self.window(x, y))
        assert problem is None
        w = r["white"]
        assert (w["row"], w["col"]) == (row, col)
        assert w["cell"] == (row - 1) * 4 + col
        assert w["face"] == 4

    def test_low_confidence_is_refused(self):
        r, problem = self.app(min_conf=0.6).decide(self.window(300, 300, p=0.4))
        assert r is None and "Not sure" in problem

    def test_two_dice_refused(self):
        w = [[{"x": 100, "y": 100, "label": "white-1", "p": 0.9, "lean": 0},
              {"x": 400, "y": 400, "label": "white-2", "p": 0.9, "lean": 0}]] * 4
        r, problem = self.app().decide(w)
        assert r is None and "one die" in problem

    def test_vote_beats_one_bad_frame(self):
        w = self.window(300, 300, "white-2", 0.9, n=6)
        w[2] = [{"x": 300, "y": 300, "label": "white-5", "p": 0.95, "lean": 5.0}]
        assert self.app().decide(w)[0]["white"]["face"] == 2

    def test_bands_mode_reads_corner_from_crop(self):
        w = self.window(300, 300)
        for f in w:
            f[0]["crop"] = tile_crop((1, 2, 3, 4), 2)
        r, problem = self.app(white_turn="bands").decide(w)
        assert problem is None
        assert r["white"]["corner"] == "top-right" and r["white"]["turn"] == 3


@pytest.mark.dicecam
class TestFaceReader:
    def samples(self):
        n = model.load_samples(server.SAMPLES)
        if not n:
            pytest.skip("no training photos in data/samples")
        return n

    def test_every_face_has_enough_photos(self):
        counts = {lab: len(v) for lab, v in self.samples().items()}
        low = {lab: counts.get(lab, 0) for lab in model.LABELS if counts.get(lab, 0) < 10}
        assert not low, f"faces with fewer than 10 photos (setup shows these red): {low}"

    def test_saved_model_loads_and_reads_its_own_photos(self):
        r = model.FaceReader(os.path.join(server.DATA, "model.pkl"))
        if not r.ready:
            pytest.skip("no trained model yet")
        right = total = 0
        for lab, crops in self.samples().items():
            for c in crops:
                right += r.predict(c)[0] == lab
                total += 1
        assert right / total > 0.95, f"saved model gets {right}/{total} of its training photos"

    @pytest.mark.slow
    def test_retrained_model_holds_back_accuracy(self, tmp_path):
        """Trains a fresh model in a temp file (data/model.pkl is untouched)."""
        self.samples()
        out = model.FaceReader(str(tmp_path / "m.pkl")).train(server.SAMPLES)
        assert out["ok"], out
        assert out["accuracy"] is None or out["accuracy"] >= 0.85, \
            f"held-back accuracy {out['accuracy']:.0%}: add photos of the faces it confuses"


@pytest.mark.dicecam
class TestSanityGrid:
    CELL = {"row": 1, "col": 1, "bands": 3, "turns": 2, "gold": [200, 160, 40]}

    def test_good_grid(self):
        doc = server.clean_grid({"columns": 6, "rows": 6, "cells": [self.CELL, {**self.CELL, "col": 2}]})
        assert doc["_type"] == "tileGrid" and len(doc["cells"]) == 2
        assert all(c["_key"] for c in doc["cells"])

    @pytest.mark.parametrize("bad", [
        {"columns": 0, "rows": 6, "cells": []},
        {"columns": 6, "rows": 6, "cells": []},
        {"columns": 6, "rows": 6, "cells": [{"row": 7, "col": 1, "bands": 3, "turns": 0, "gold": [0, 0, 0]}]},
        {"columns": 6, "rows": 6, "cells": [{"row": 1, "col": 1, "bands": 7, "turns": 0, "gold": [0, 0, 0]}]},
        {"columns": 6, "rows": 6, "cells": [{"row": 1, "col": 1, "bands": 3, "turns": 4, "gold": [0, 0, 0]}]},
        {"columns": 6, "rows": 6, "cells": [{"row": 1, "col": 1, "bands": 3, "turns": 0, "gold": [0, 0, 300]}]},
        {"columns": 6, "rows": 6, "cells": [CELL, CELL]},
    ])
    def test_bad_grids_refused(self, bad):
        with pytest.raises((ValueError, KeyError)):
            server.clean_grid(bad)


@pytest.mark.dicecam
class TestSanitySnapshot:
    UPDATE = {"row": 1, "col": 1, "bands": 3, "turns": 2, "gold": [200, 160, 40], "outside": True}

    def test_repeats_kept_in_order_and_empty_cells_noted(self):
        updates = [self.UPDATE, {**self.UPDATE, "col": 2}, {**self.UPDATE, "bands": 5}]
        doc = server.clean_snapshot({"columns": 4, "rows": 4, "updates": updates,
                                     "empty": [{"row": 4, "col": 4}]})
        assert doc["_type"] == "tileSnapshot"
        assert [(u["col"], u["bands"]) for u in doc["updates"]] == [(1, 3), (2, 3), (1, 5)]
        assert [(c["row"], c["col"]) for c in doc["empty"]] == [(4, 4)]
        assert len({u["_key"] for u in doc["updates"]}) == 3

    def test_only_the_last_16_updates_are_kept(self):
        updates = [{**self.UPDATE, "bands": 1 + i % 6} for i in range(20)]
        doc = server.clean_snapshot({"columns": 4, "rows": 4, "updates": updates})
        assert len(doc["updates"]) == server.SNAPSHOT_UPDATES
        assert doc["updates"][0]["bands"] == 1 + 4 % 6

    def test_short_id_and_site_url(self, monkeypatch):
        calls = []
        def fake_call(path, body=None, params=None):
            calls.append(body)
            if len(calls) == 1:
                raise server.SanityError("Sanity said 409: Document already exists")
            return {}
        monkeypatch.setattr(server, "sanity_call", fake_call)
        sid = server.save_snapshot({"columns": 2, "rows": 2, "updates": [self.UPDATE]})
        assert len(calls) == 2 and len(sid) == server.SNAPSHOT_ID_LEN and sid.isalnum()
        assert calls[1]["mutations"][0]["create"]["_id"] == sid

    def test_tft_shows_the_newest_link(self, monkeypatch):
        drawn = []
        def slow_show(url):
            time.sleep(0.2)
            drawn.append(url)
        monkeypatch.setattr(pitft_qr, "show", slow_show)
        tft = server.TftQr()
        for i in range(4):                 # faster than the screen draws
            tft.show(f"http://x/?{i}")
        deadline = time.time() + 3
        while (not drawn or drawn[-1] != "http://x/?3") and time.time() < deadline:
            time.sleep(0.05)
        assert drawn[-1] == "http://x/?3" and len(drawn) <= 2

    def test_tft_without_a_screen_carries_on(self, monkeypatch, capsys):
        def no_screen(url):
            raise SystemExit("No framebuffer matching 'hx8357'")
        monkeypatch.setattr(pitft_qr, "show", no_screen)
        tft = server.TftQr()
        tft.show("http://x/?a")
        tft.show("http://x/?b")
        time.sleep(0.3)
        assert capsys.readouterr().err.count("Can't show") == 1

    @pytest.mark.parametrize("bad", [
        {"columns": 4, "rows": 4, "updates": []},
        {"columns": 4, "rows": 4, "updates": [{**UPDATE, "row": 5}]},
        {"columns": 4, "rows": 4, "updates": [{**UPDATE, "bands": 0}]},
        {"columns": 4, "rows": 4, "updates": [UPDATE], "empty": [{"row": 1, "col": 1}]},
        {"columns": 4, "rows": 4, "updates": [UPDATE], "empty": [{"row": 0, "col": 1}]},
    ])
    def test_bad_snapshots_refused(self, bad):
        with pytest.raises((ValueError, KeyError)):
            server.clean_snapshot(bad)


@pytest.mark.dicecam
def test_button_press_sends_clear_to_the_pages():
    gpiozero = pytest.importorskip("gpiozero")
    from gpiozero.pins.mock import MockFactory
    old = gpiozero.Device.pin_factory
    gpiozero.Device.pin_factory = MockFactory()
    try:
        bus = server.Broadcaster()
        q = bus.add()
        button = server.watch_button(17, bus)
        pin = gpiozero.Device.pin_factory.pin(17)
        pin.drive_low()                          # pressed: the pin goes to GND
        msg = q.get(timeout=2).decode()
        assert msg.startswith("event: button\n") and '"action": "clear"' in msg
        pin.drive_high()
        button.close()
    finally:
        gpiozero.Device.pin_factory = old


@pytest.mark.dicecam
def test_sticker_sheet_is_valid_svg():
    import xml.etree.ElementTree as ET
    root = ET.fromstring(server.stickers_svg(dict(server.DEFAULTS)))
    assert root.tag.endswith("svg") and root.get("width").endswith("mm")


# ---- following the tray when the camera is nudged or the lid tilted -----------------
TRAY = [[400, 180], [1060, 200], [1080, 860], [380, 840]]      # TL, TR, BR, BL in tray_scene


def tray_scene(seed=0):
    """A light grey tray with white walls in a black platform, as the camera sees it."""
    rng = np.random.default_rng(seed)
    img = np.clip(rng.normal(28, 6, (960, 1280, 3)), 0, 255).astype(np.uint8)       # textured black
    cv2.fillConvexPoly(img, np.int32(TRAY), (236, 238, 240))                          # walls and rim
    c = np.float32(TRAY)
    floor = (c - c.mean(axis=0)) * 0.86 + c.mean(axis=0)
    cv2.fillConvexPoly(img, np.int32(floor), (196, 198, 200))                         # the floor
    cv2.rectangle(img, (600, 400), (690, 490), (120, 40, 20), -1)                     # a blue die
    img = cv2.GaussianBlur(img, (3, 3), 0)
    return cv2.add(img, rng.integers(0, 4, img.shape, dtype=np.uint8))


def nudged(frame, dx, dy, deg):
    """The picture as a camera moved by (dx, dy) px and turned deg would see it,
    and the move as a homography."""
    h, w = frame.shape[:2]
    T = np.vstack([cv2.getRotationMatrix2D((w / 2, h / 2), deg, 1.0), [0, 0, 1]])
    T[0, 2] += dx
    T[1, 2] += dy
    return cv2.warpPerspective(frame, T, (w, h), borderMode=cv2.BORDER_REPLICATE), T


def moved(corners, T):
    return cv2.perspectiveTransform(np.float32(corners)[None], T)[0].tolist()


def off_by(a, b):
    return max(math.dist(p, q) for p, q in zip(a, b))


TAPPED = [[x + dx, y + dy] for (x, y), (dx, dy) in zip(TRAY, [(6, -5), (-4, 7), (5, 4), (-7, -3)])]


@pytest.fixture
def follower(tmp_path, monkeypatch):
    """A DiceCam with only what check_alignment needs, writing to tmp_path, not data/.
    Its corners are tapped a few px off the tray."""
    monkeypatch.setattr(server, "DATA", str(tmp_path))
    monkeypatch.setattr(server, "CONFIG", str(tmp_path / "config.json"))
    app = server.DiceCam.__new__(server.DiceCam)
    app.cfg = dict(server.DEFAULTS, camera_size=[1280, 960], corners=[list(p) for p in TAPPED])
    app.src, app.lock, app.background = None, threading.Lock(), None
    app.candidate, app.lost, app.why_lost, app.moved_at = None, 0, "", 0.0
    app.focused_at = app.cfg["corners"]
    app.refocused = 0
    app.refocus = lambda: setattr(app, "refocused", app.refocused + 1)
    app.tracker = server.Tracker()
    app._set_homography()
    return app


@pytest.mark.dicecam
class TestFollowCamera:
    def test_finds_the_tray_outline(self):
        found, why = vision.find_tray(tray_scene(), TAPPED)
        assert why is None and off_by(found, TRAY) < 1.0

    def test_keeps_the_tapped_corner_numbering(self):
        """Whichever corner was tapped as top-left stays top-left (the tray may
        be set down any way round)."""
        turned = TAPPED[1:] + TAPPED[:1]                 # tapped starting from the top-right
        found, _ = vision.find_tray(tray_scene(), turned)
        assert off_by(found, TRAY[1:] + TRAY[:1]) < 1.0

    @pytest.mark.parametrize("dx,dy,deg", [(9, -6, 0.7), (60, 35, 3), (-150, 50, -5), (100, -90, 8)])
    def test_follows_the_camera_however_far_it_moves(self, dx, dy, deg):
        cur, T = nudged(tray_scene(), dx, dy, deg)
        found, why = vision.find_tray(cur, TAPPED)
        assert why is None and off_by(found, moved(TRAY, T)) < 1.0

    def test_lid_shut_is_no_tray(self):
        dark = (tray_scene() * 0.04).astype(np.uint8)
        assert vision.find_tray(dark, TAPPED)[0] is None

    def test_tray_past_the_edge_of_the_picture_is_no_tray(self):
        cur, _ = nudged(tray_scene(), 0, 300, 0)
        assert vision.find_tray(cur, TAPPED) == (None, "the bright patch runs off the picture")

    @pytest.mark.parametrize("colour", [(120, 150, 200), (25, 25, 30)])     # a bare hand, a dark sleeve
    def test_an_arm_over_the_rim_is_ignored_or_harmless(self, colour):
        """Either it's refused, or the rest of the rim still gives the right corners."""
        img = tray_scene()
        cv2.line(img, (1250, 420), (900, 470), colour, 110)
        found, why = vision.find_tray(img, TAPPED)
        assert found is None or off_by(found, TRAY) < 1.5

    def test_corners_snap_to_the_tray_once_seen_twice(self, follower):
        assert follower.check_alignment(tray_scene()) == "unsure"
        assert follower.cfg["corners"] == TAPPED
        assert follower.check_alignment(tray_scene(1)) == "moved"
        assert off_by(follower.cfg["corners"], TRAY) < 1.0
        assert json.load(open(server.CONFIG))["corners"] == follower.cfg["corners"]
        assert follower.check_alignment(tray_scene(2)) == "still"

    def empty_photo_fits(self, app, frame):
        S = app.S
        inner = slice(S // 10, -S // 10)
        return cv2.absdiff(vision.warp(frame, app.H, S), app.background)[inner, inner].mean() < 2

    def test_snapping_from_tapped_corners_re_squares_the_empty_tray_photo(self, follower):
        follower.background = vision.warp(tray_scene(), follower.H, follower.S)   # taken with tapped corners
        follower.check_alignment(tray_scene())
        assert follower.check_alignment(tray_scene()) == "moved" and follower.cfg["corners_found"]
        assert self.empty_photo_fits(follower, tray_scene())

    def test_moved_camera_moves_the_corners_and_the_empty_tray_photo_still_fits(self, follower):
        follower.check_alignment(tray_scene())
        follower.check_alignment(tray_scene())                       # on the tray now
        follower.background = vision.warp(tray_scene(), follower.H, follower.S)
        cur, T = nudged(tray_scene(), 30, -20, 1.5)
        follower.check_alignment(cur)
        assert follower.check_alignment(cur) == "moved"
        assert off_by(follower.cfg["corners"], moved(TRAY, T)) < 1.0
        assert follower.refocused == 1                               # 30 px is worth refocusing for
        assert self.empty_photo_fits(follower, cur)

    def test_tapping_snaps_to_the_tray_straight_away(self, follower):
        follower.raw = tray_scene()
        follower.calibrate([list(p) for p in TAPPED])
        assert off_by(follower.cfg["corners"], TRAY) < 1.0 and follower.cfg["corners_found"]

    def test_tapping_somewhere_else_keeps_the_taps(self, follower):
        follower.raw = tray_scene()
        taps = [[x + 80, y + 60] for x, y in TRAY]
        follower.calibrate(taps)
        assert follower.cfg["corners"] == taps and not follower.cfg["corners_found"]

    def test_lid_shut_stops_reading_and_keeps_the_corners(self, follower):
        follower.check_alignment(tray_scene())
        follower.check_alignment(tray_scene())
        before = follower.cfg["corners"]
        dark = (tray_scene() * 0.02).astype(np.uint8)
        results = [follower.check_alignment(dark) for _ in range(server.ALIGN_LOST_AFTER)]
        assert results[-1] == "lost" and set(results[:-1]) <= {"unsure"}
        assert follower.why_lost and follower.cfg["corners"] == before
        cur, _ = nudged(tray_scene(), -12, 8, -0.5)                 # lid opened, a little off
        follower.check_alignment(cur)
        assert follower.lost == 0
        assert follower.check_alignment(cur) == "moved"


# ---- the web server, in-process on a spare port, with fake photos ---------------------
@pytest.fixture(scope="module")
def web():
    cfg = dict(server.DEFAULTS, camera_size=[1280, 960])
    src = server.SimSource(cfg)
    bus = server.Broadcaster()
    app = server.DiceCam.__new__(server.DiceCam)
    # the parts of __init__ that don't touch data/
    app.cfg, app.src, app.bus = cfg, src, bus
    app.reader = model.FaceReader("/nonexistent/model.pkl")
    app.lock = threading.Lock()
    app.raw, app.tray, app.mask, app.dice, app.rejects = src.read(), None, None, [], []
    app.background, app.tracker, app.throws, app.pending = None, server.Tracker(), 0, {}
    app.recent = server.deque(maxlen=server.RECENT_THROWS)
    app.status = {"state": "test", "message": ""}
    app._set_homography()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(app, bus))
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", app, bus
    srv.shutdown()


@pytest.mark.dicecam
class TestWebServer:
    @pytest.mark.parametrize("path", ["/", "/setup", "/log", "/api/state", "/api/throws", "/stickers.svg",
                                      "/p5.min.js", "/frame.jpg?view=raw"])
    def test_pages_served(self, web, path):
        assert http_get(web[0] + path)[0] == 200

    @pytest.mark.parametrize("path", ["/dicecam/data/sanity.json", "/dicecam/data/config.json",
                                      "/dicecam/server.py", "/.git/config", "/.env",
                                      "/../../etc/passwd", "/%2e%2e/%2e%2e/etc/passwd", "/nothing-here.html"])
    def test_private_files_not_served(self, web, path):
        with pytest.raises(urllib.error.HTTPError) as e:
            http_get(web[0] + path)
        assert e.value.code == 404

    def test_raw_frame_is_camera_sized(self, web):
        body = http_get(web[0] + "/frame.jpg?view=raw")[2]
        img = cv2.imdecode(np.frombuffer(body, np.uint8), cv2.IMREAD_COLOR)
        assert img.shape[:2] == (960, 1280)

    def test_throw_reaches_events_and_log(self, web):
        url, app, _ = web
        got = []

        def listen():
            with urllib.request.urlopen(url + "/events", timeout=5) as r:
                assert r.headers["Access-Control-Allow-Origin"] == "*"
                ev = None
                for line in r:
                    line = line.decode().strip()
                    if line.startswith("event:"):
                        ev = line[6:].strip()
                    elif line.startswith("data:") and ev == "throw":
                        got.append(json.loads(line[5:]))
                        return

        th = threading.Thread(target=listen, daemon=True)
        th.start()
        time.sleep(0.5)
        app.report_throw({"white": {"face": 6, "row": 2, "col": 3}})
        th.join(5)
        assert got and got[0]["white"]["face"] == 6 and got[0]["n"] >= 1
        assert live_json_from(url, "/api/throws")["throws"][0]["white"]["face"] == 6

    def test_log_keeps_only_the_last_16(self, web):
        url, app, _ = web
        for i in range(40):
            app.report_throw({"white": {"face": 1 + i % 6}})
        assert len(live_json_from(url, "/api/throws")["throws"]) == server.RECENT_THROWS

    def test_bad_post_gets_an_error_not_a_crash(self, web):
        req = urllib.request.Request(web[0] + "/api/calibrate", data=b'{"corners": [1]}', method="POST")
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        assert e.value.code == 400
        assert http_get(web[0] + "/api/state")[0] == 200     # still up


def live_json_from(base, path):
    return json.loads(http_get(base + path)[2])


# =====================================================================================
# CAMERA: the real Camera Module 3
# =====================================================================================
needs_live = pytest.mark.skipif(not live_server_up(), reason=f"no dicecam server at {LIVE} (set DICECAM_URL)")


@pytest.mark.hardware
@pytest.mark.camera
def test_camera_is_detected():
    if not shutil.which("rpicam-hello"):
        pytest.skip("rpicam-hello not installed: not a Pi?")
    out = subprocess.run(["rpicam-hello", "--list-cameras"], capture_output=True, text=True, timeout=20).stdout
    assert "imx708" in out, f"Camera Module 3 (imx708) not found. Check the ribbon cable.\n{out}"
    assert "_wide" not in out or server.load_config().get("lens_hfov_deg", 66) > 90, \
        "wide lens fitted but lens_hfov_deg is set for the standard lens"


@pytest.mark.hardware
@pytest.mark.camera
@pytest.mark.skipif(service_active(), reason="dicecam service owns the camera; the live tests check it instead")
def test_camera_opens_directly():
    """With the service stopped: open the camera the way the server does and take a picture."""
    pytest.importorskip("picamera2")
    cfg = dict(server.load_config(), lock_exposure=False)
    cam = server.PiCamera(cfg)
    try:
        f = cam.read()
        w, h = cfg["camera_size"]
        assert f.shape == (h, w, 3)
        assert 15 < f.mean() < 240, f"picture is {'black' if f.mean() < 15 else 'blown out'}"
    finally:
        cam.cam.stop()
        cam.cam.close()


@pytest.mark.hardware
@pytest.mark.camera
@needs_live
class TestLiveCamera:
    def test_server_has_a_working_camera(self):
        s = live_json("/api/state")["status"]
        assert s["state"] not in ("error", "starting"), s["message"]

    def test_set_up_is_complete(self):
        d = live_json("/api/state")
        assert d["config"].get("corners"), "tap the tray corners in /setup"
        assert d["status"]["state"] not in ("calibrate", "background"), d["status"]["message"]
        assert d["status"]["trained"], "face reader not trained: see /setup"

    def test_raw_picture_is_full_size_and_exposed(self):
        cfg = live_json("/api/state")["config"]
        img = live_image("raw")
        w, h = cfg["camera_size"]
        assert img.shape[:2] == (h, w)
        assert 15 < img.mean() < 240, f"mean brightness {img.mean():.0f}: lens cap, light off, or overexposed"

    def test_no_glare_on_the_tray(self):
        tray = live_image("tray")
        m = tray.shape[0] // 10              # the felt only: glare on the rim doesn't matter
        blown = (tray[m:-m, m:-m].max(axis=2) >= 250).mean()
        assert blown < 0.01, f"{blown:.1%} of the tray is blown out: glare, soften or move the light"

    def test_camera_is_not_frozen(self):
        """Frames keep coming: two pictures a second apart aren't byte-identical
        (sensor noise alone changes them). Catches a hung camera the watchdog missed."""
        a = live_image("raw")
        time.sleep(1.0)
        b = live_image("raw")
        assert np.abs(a.astype(np.int16) - b).mean() > 0.05

    def test_picture_is_not_badly_blurred(self):
        """Coarse: the whole picture (tray rim, edges) has some sharp detail.
        Plain felt has almost none, so the tray view alone can't be judged."""
        g = cv2.cvtColor(live_image("raw"), cv2.COLOR_BGR2GRAY)
        sharp = cv2.Laplacian(g, cv2.CV_64F).var()
        assert sharp > 15, f"picture looks blurred (sharpness {sharp:.0f}): refocus or clean the lens"

    def test_empty_tray_still_matches_background_photo(self):
        """When nothing is in the tray, almost nothing should count as die.
        If this fails the light or the camera has moved: photograph the empty tray again."""
        s = live_json("/api/state")["status"]
        if s["dice"]:
            pytest.skip("a die is in the tray")
        m = cv2.cvtColor(live_image("mask"), cv2.COLOR_BGR2GRAY)
        frac = (m > 127).mean()
        assert frac < 0.02, (f"{frac:.0%} of the empty tray differs from the background photo "
                             f"(status: {s['message']})")

    def test_events_stream_sends_status(self):
        with urllib.request.urlopen(LIVE + "/events", timeout=5) as r:
            first = r.readline().decode()
        assert first.startswith("event: status")


# =====================================================================================
# TFT: the PiTFT 3.5" screen
# =====================================================================================
def tft_number():
    try:
        with open("/proc/fb") as f:
            for line in f:
                num, name = line.split(maxsplit=1)
                if "hx8357" in name.lower():
                    return int(num)
    except FileNotFoundError:
        pass
    return None


TFT = tft_number()
needs_tft = pytest.mark.skipif(TFT is None, reason="no hx8357 framebuffer in /proc/fb (PiTFT driver not loaded)")


def decode_qr(img):
    data, _, _ = cv2.QRCodeDetector().detectAndDecode(np.asarray(img.convert("RGB"))[..., ::-1].copy())
    return data


@pytest.mark.tft
class TestQrDrawing:
    """pitft_qr.py's drawing, without the screen."""
    URL = "http://chance.local:8181/tiles?replay=abc123def456"

    @pytest.mark.parametrize("rotate", [0, 90, 180, 270])
    def test_qr_scans_at_every_turn(self, rotate):
        args = type("A", (), dict(data=self.URL, rotate=rotate, shift_x=pitft_qr.OFFSET_X,
                                  shift_y=pitft_qr.OFFSET_Y, size=pitft_qr.SIZE))()
        img = pitft_qr.draw_rotated(args, 480, 320, "black", "white")
        assert img.size == (480, 320)
        assert decode_qr(img) == self.URL

    def test_qr_stays_on_screen_with_big_shift(self):
        img = pitft_qr.render(self.URL, 320, 480, dx=500, dy=-500, size=284)
        assert decode_qr(img) == self.URL

    def test_rgb565_packing(self):
        from PIL import Image
        img = Image.new("RGB", (4, 1))
        img.putdata([(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)])
        b = pitft_qr.to_fb_bytes(img, 16, 8)
        px = np.frombuffer(b, "<u2")
        assert list(px) == [0xF800, 0x07E0, 0x001F, 0xFFFF]

    def test_stride_padding(self):
        from PIL import Image
        b = pitft_qr.to_fb_bytes(Image.new("RGB", (3, 2), "white"), 16, 10)
        assert len(b) == 20 and b[6:10] == b"\0\0\0\0"


@pytest.fixture
def tft_saved():
    """Saves what the screen shows and puts it back afterwards."""
    path = f"/dev/fb{TFT}"
    if not os.access(path, os.R_OK | os.W_OK):
        pytest.skip(f"can't read and write {path}: add this user to the 'video' group")
    w, h, bpp, stride = pitft_qr.fb_info(TFT)
    with open(path, "rb") as f:
        before = f.read(stride * h)
    yield path, w, h, bpp, stride
    with open(path, "r+b") as f:
        f.write(before)


@pytest.mark.hardware
@pytest.mark.tft
@needs_tft
class TestTftScreen:
    def test_framebuffer_geometry(self):
        w, h, bpp, stride = pitft_qr.fb_info(TFT)
        assert {w, h} == {480, 320}, f"PiTFT 3.5\" should be 480x320, driver says {w}x{h}"
        assert bpp == 16 and stride >= w * 2

    def test_write_and_read_back(self, tft_saved):
        path, w, h, bpp, stride = tft_saved
        from PIL import Image
        img = Image.new("RGB", (w, h))
        bars = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255), (0, 0, 0), (255, 255, 0)]
        for i, c in enumerate(bars):
            img.paste(c, (i * w // len(bars), 0, (i + 1) * w // len(bars), h))
        data = pitft_qr.to_fb_bytes(img, bpp, stride)
        with open(path, "r+b") as f:
            f.write(data)
        with open(path, "rb") as f:
            back = f.read(len(data))
        assert back == data, "framebuffer didn't keep what was written"
        if LOOK:
            ans = input("\nThe TFT should show red, green, blue, white, black, yellow bars "
                        "left to right. Correct? [y/n] ")
            assert ans.strip().lower().startswith("y"), "colours or order wrong on the screen"

    def test_pitft_qr_script_draws(self, tft_saved):
        url = "https://example.com/tiles?replay=test"
        r = subprocess.run([sys.executable, os.path.join(HERE, "pitft_qr.py"), url],
                           capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, r.stderr
        assert f"/dev/fb{TFT}" in r.stdout
        if LOOK:
            ans = input("\nScan the QR code on the TFT with a phone. Does it open "
                        f"{url}? [y/n] ")
            assert ans.strip().lower().startswith("y")

    def test_clear(self, tft_saved):
        path, w, h, bpp, stride = tft_saved
        r = subprocess.run([sys.executable, os.path.join(HERE, "pitft_qr.py"), "--clear"],
                           capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, r.stderr
        with open(path, "rb") as f:
            buf = np.frombuffer(f.read(stride * h), np.uint8).reshape(h, stride)[:, :w * 2]
        assert buf.max() == 0
