#!/usr/bin/env python3
"""Dice camera for the Dice Grid, running on a Raspberry Pi 5.

A Pi camera looks straight down at the real dice tray. This program:
  1. warps the camera picture so the tray fills a square (tap its corners once),
  2. finds the die against a photo of the empty tray,
  3. waits until it has stopped moving,
  4. reads its face with a classifier trained on your own die, and its band
     corner and lean from its picture,
  5. tells the grid page, which changes that one cell.

It is the project's one server. It serves:
    http://localhost:8000/                  the camera grid (kiosk: /#kiosk)
    http://localhost:8000/setup             calibrate + train
    http://localhost:8000/log               the last 16 throws, as they come in
    http://localhost:8000/tiles             the dice tiles (√2), from ../chance_rules_ratio.html
    http://localhost:8000/chance_rules.html and every other page in the project
                                            folder, by its file name
and saves tile grids to Sanity for the tiles page (see SANITY below), so the
write token stays on the Pi and never reaches a browser.
If the camera can't be opened, the pages are still served and /setup says why.
Run:   python3 server.py            (Pi camera)
       python3 server.py --usb 0    (a USB webcam instead)
       python3 server.py --sim      (fake photos, for trying it anywhere)
"""
import argparse
import base64
import json
import math
import mimetypes
import os
import queue
import random
import socket
import sys
import threading
import time
import traceback
import uuid
from collections import Counter, deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse, parse_qs, quote, urlencode
from urllib.request import Request, urlopen

import cv2
import numpy as np

import vision
from model import LABELS, FaceReader

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
STATIC = os.path.join(HERE, "static")
ROOT = os.path.dirname(HERE)          # the project folder: its pages are served too
ROOT_FILES = {"/tiles": "chance_rules_ratio.html", "/chance_rules_ratio.html": "chance_rules_ratio.html",
              "/dice-tiles-design.js": "dice-tiles-design.js"}
SAMPLES = os.path.join(DATA, "samples")
CONFIG = os.path.join(DATA, "config.json")
SANITY_FILE = os.path.join(DATA, "sanity.json")   # holds the write token: never served
RECENT_THROWS = 16                    # throws kept for /log; older ones are dropped

DEFAULTS = {
    "corners": None,        # tray's inner corners in the camera picture: TL, TR, BR, BL
                            # (follow_camera keeps them on the tray when the camera moves)
    "corners_found": False, # the corners are on the tray's found outline, not just as tapped
    "tray_px": 600,         # side of the squared-up tray image the vision works on
    "tray_mm": 127.3,       # inner side of the real tray (6 cells of 21.2 mm)
    "die_mm": 16,           # side of the real die
    "ab_thresh": 18,        # colour change that counts as "die", 0-255 Lab units
    "l_thresh": 35,         # brightening that counts as "die"
    "settle_s": 0.8,        # the die must stay still this long before it's read
    "min_conf": 0.6,        # classifier confidence needed to accept a reading
    "white_turn": "bands",  # "bands": read the corner the white bands curve around; "random"
    "lock_exposure": True,
    "camera_size": [2304, 1296],   # picture the server works on
    "sensor_mode": [2304, 1296],   # imx708 mode that sees the whole sensor (1536x864 is a centre crop)
    "fps": 8,
    "lens_hfov_deg": 66,           # Camera Module 3 standard lens, whole sensor (wide lens: 102)
    "floor_depth_mm": 0.0,         # how far the felt lies below where the corners were tapped (the rim)
    "lens_position": None,         # Camera Module 3 focus in dioptres (1/m), e.g. 3.5; None: autofocus on the tray
    "button_pin": 17,              # GPIO (BCM) of the button that clears the grid; None: no button
    "grid": 4,                     # the tray's floor is read as grid x grid cells; row 1, col 1 is top-left
    # pages served from elsewhere that may read /events: "*" for any, or a list
    # such as ["http://studio.local:3000"]
    "events_origins": "*",
}


def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG) as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        pass
    return cfg


def save_config(cfg):
    os.makedirs(DATA, exist_ok=True)
    with open(CONFIG, "w") as f:
        json.dump(cfg, f, indent=2)


# ---- cameras ------------------------------------------------------------------
def af_window(corners, size, crop, margin=0.1):
    """The tray's bounding box, grown by margin on each side so the rim is in it,
    in the sensor coordinates (ScalerCrop) that AfWindows wants."""
    (cx, cy, cw, ch), (w, h) = crop, size
    xs, ys = [p[0] for p in corners], [p[1] for p in corners]
    mx, my = (max(xs) - min(xs)) * margin, (max(ys) - min(ys)) * margin
    x0, x1 = max(0, min(xs) - mx), min(w, max(xs) + mx)
    y0, y1 = max(0, min(ys) - my), min(h, max(ys) + my)
    sx, sy = cw / w, ch / h
    return (int(cx + x0 * sx), int(cy + y0 * sy), int((x1 - x0) * sx), int((y1 - y0) * sy))


class PiCamera:
    def __init__(self, cfg):
        from picamera2 import Picamera2
        self.cam = Picamera2()
        w, h = cfg["camera_size"]
        # "RGB888" in picamera2 is BGR byte order, which is what OpenCV wants
        raw = {"size": tuple(cfg["sensor_mode"])} if cfg.get("sensor_mode") else None
        # run the sensor only as fast as the vision loop reads it (the default is 30 fps)
        frame_us = int(1_000_000 / max(1, cfg["fps"]))
        self.cam.configure(self.cam.create_video_configuration(main={"size": (w, h), "format": "RGB888"}, raw=raw,
                                                               controls={"FrameDurationLimits": (frame_us, frame_us)}))
        self.cfg = cfg
        self.cam.start()
        time.sleep(1.5)
        self.focus()
        if cfg["lock_exposure"]:
            self.lock()

    def focus(self):
        """Focus on the tray, then hold the lens there so it can't wander off.
        Autofocus over the whole picture can settle on the table or the dark
        surround; the tray's own box (with its rim for contrast) is what matters.
        Camera Module 3 only: other cameras have no focus controls."""
        from libcamera import controls
        if "AfMode" not in self.cam.camera_controls:
            return
        if self.cfg.get("lens_position") is not None:
            self.cam.set_controls({"AfMode": controls.AfModeEnum.Manual,
                                   "LensPosition": float(self.cfg["lens_position"])})
            print(f"focus fixed at {self.cfg['lens_position']} dioptres (lens_position)", flush=True)
            return
        ctl = {"AfMode": controls.AfModeEnum.Auto, "AfRange": controls.AfRangeEnum.Normal}
        if self.cfg.get("corners"):
            crop = self.cam.capture_metadata()["ScalerCrop"]
            ctl.update(AfMetering=controls.AfMeteringEnum.Windows,
                       AfWindows=[af_window(self.cfg["corners"], self.cfg["camera_size"], crop)])
        else:
            ctl.update(AfMetering=controls.AfMeteringEnum.Auto)
        self.cam.set_controls(ctl)
        time.sleep(0.2)
        ok = self.cam.autofocus_cycle()
        pos = self.cam.capture_metadata().get("LensPosition")
        if pos is not None:
            self.cam.set_controls({"AfMode": controls.AfModeEnum.Manual, "LensPosition": pos})
        print(f"autofocus {'locked' if ok else 'FAILED, kept'} at {pos:.2f} dioptres"
              f" ({100 / pos:.0f} cm)" if pos else "autofocus: no lens position reported", flush=True)

    def lock(self):
        """Freeze exposure and colour so the empty-tray photo stays comparable."""
        try:
            self.cam.set_controls({"AeEnable": True, "AwbEnable": True})
            time.sleep(1.5)
            md = self.cam.capture_metadata()
            self.cam.set_controls({"AeEnable": False, "AwbEnable": False,
                                   "ExposureTime": md["ExposureTime"], "AnalogueGain": md["AnalogueGain"],
                                   "ColourGains": md["ColourGains"]})
        except Exception as e:
            print("exposure lock not available:", e)

    def read(self):
        return self.cam.capture_array()


class UsbCamera:
    def __init__(self, cfg, index):
        self.cap = cv2.VideoCapture(index)
        w, h = cfg["camera_size"]
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)

    def lock(self):
        pass

    def read(self):
        ok, f = self.cap.read()
        if not ok:
            time.sleep(0.2)
            raise RuntimeError("no picture from the USB camera")
        return f


class SimSource:
    def __init__(self, cfg):
        from sim import SimCamera
        self.sim = SimCamera(size=tuple(cfg["camera_size"]))
        if not cfg.get("corners"):
            cfg["corners"] = self.sim.corners       # pretend calibration was done

    def lock(self):
        pass

    def empty_tray(self):
        return self.sim.frame(False)

    def read(self):
        return self.sim.read()


# ---- events to the pages (Server-Sent Events) -----------------------------------
class NoCamera:
    """Stands in when the camera can't be opened, so the pages are still served."""

    def __init__(self, error):
        self.error = error

    def read(self):
        time.sleep(1)
        raise RuntimeError(f"{self.error} (fix it, then restart the server)")

    def lock(self):
        raise RuntimeError(self.error)


class Broadcaster:
    def __init__(self):
        self.clients = set()
        self.lock = threading.Lock()

    def add(self):
        q = queue.Queue(maxsize=50)
        with self.lock:
            self.clients.add(q)
        return q

    def remove(self, q):
        with self.lock:
            self.clients.discard(q)

    def send(self, event, data):
        msg = f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()
        with self.lock:
            for q in list(self.clients):
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    pass


# ---- deciding when a throw has landed -------------------------------------------
class Tracker:
    """A throw is read once the die has held still for settle_s. After that
    nothing is sent again until the tray clearly changes (die picked up, moved
    or taken out), so leaving the die on the table doesn't repeat the throw."""

    WINDOW_MAX = 12               # still frames kept for voting: the latest 1.5 s at 8 fps

    def __init__(self):
        self.prev = None
        self.still_since = 0.0
        self.window = []          # frames seen while still
        self.armed = True
        self.reported = None

    @staticmethod
    def _matches(a, b, tol):
        return len(a) == len(b) and all(min(math.dist((d["x"], d["y"]), (e["x"], e["y"])) for e in b) < tol for d in a)

    def update(self, dice, blobs, now, S, settle_s):
        """Returns (state, window) where state is empty / moving / settling / ready / done."""
        still = blobs == 0 and self.prev is not None and self._matches(dice, self.prev, 0.012 * S)
        if not still:
            self.still_since = now
            self.window = []
        self.prev = dice
        if not dice and blobs == 0:
            self.armed = True
            self.reported = None
            return "empty", None
        if not self.armed and self.reported is not None and not self._matches(dice, self.reported, 0.05 * S):
            self.armed = True
        if not still:
            return "moving", None
        self.window.append(dice)
        del self.window[:-self.WINDOW_MAX]   # a die left still must not make each frame's work grow
        if not self.armed:
            return "done", None
        if now - self.still_since < settle_s or len(self.window) < 3:
            return "settling", None
        return "ready", self.window

    def mark_reported(self, dice):
        self.armed = False
        self.reported = dice


# ---- the vision loop -----------------------------------------------------------
ALIGN_EVERY_S = 1.0         # how often to look for the tray
ALIGN_LOST_AFTER = 2        # looks in a row that can't find it before reading stops
ALIGN_MIN_SHIFT_PX = 1.5    # smaller moves of the corners are ignored
ALIGN_AGREE_PX = 2.0        # two looks agree on a move if their corners are this close
SNAP_PX = 40.0              # a tapped corner this close to the found one is taken as it
MOVED_NOTE_S = 4.0          # how long the pages say "Camera moved"
REFOCUS_SHIFT_PX = 10.0     # a bigger move than this refocuses the lens


def _shift(a, b):
    """The farthest any of the four corners moved."""
    return max(math.dist(p, q) for p, q in zip(a, b))


class DiceCam:
    def __init__(self, cfg, source, bus):
        self.cfg = cfg
        self.src = source
        self.bus = bus
        self.reader = FaceReader(os.path.join(DATA, "model.pkl"))
        self.lock = threading.Lock()
        self.raw = self.tray = self.mask = None
        self.dice = []
        self.rejects = []
        self.background = None
        self.H = None
        self.tracker = Tracker()
        self.status = {"state": "starting", "message": "Starting the camera…", "dice": []}
        self.throws = 0
        self.recent = deque(maxlen=RECENT_THROWS)   # the latest throws, oldest first, for /log
        self.pending = {}         # captured crops waiting for a label
        self.candidate = None     # corners found once, applied when found again
        self.lost = 0             # looks in a row that couldn't find the tray
        self.why_lost = ""
        self.moved_at = 0.0       # when the corners last followed the tray
        self.focused_at = cfg.get("corners")   # where the lens last focused (PiCamera does at start)
        bg = os.path.join(DATA, "background.png")
        if os.path.exists(bg):
            self.background = cv2.imread(bg)
        self._set_homography()
        if self.background is None and self.H is not None and hasattr(source, "empty_tray"):
            self.background = vision.warp(source.empty_tray(), self.H, self.S)   # --sim only

    # geometry
    @property
    def S(self):
        return int(self.cfg["tray_px"])

    @property
    def die_px(self):
        return self.cfg["die_mm"] / self.cfg["tray_mm"] * self.S

    def _set_homography(self):
        c = self.cfg.get("corners")
        self.H = vision.homography(c, self.S) if c else None
        self.view = (vision.Viewpoint.from_corners(c, self.cfg["camera_size"], self.cfg["tray_mm"], self.S,
                                                   self.cfg.get("lens_hfov_deg", 66), self.cfg.get("floor_depth_mm", 0.0))
                     if c and not isinstance(getattr(self, "src", None), SimSource) else vision.Viewpoint())
        if self.view.known:
            mm = self.cfg["tray_mm"] / self.S
            print(f"camera is {self.view.height_px * mm:.0f} mm above the rim, over "
                  f"({self.view.nadir[0] * mm:.0f}, {self.view.nadir[1] * mm:.0f}) mm from the tray's top-left corner")
        if self.background is not None and self.background.shape[0] != self.S:
            self.background = None

    def calibrate(self, corners):
        """Tapped corners, snapped to the tray's outline when it's found near them."""
        with self.lock:
            frame = self.raw
        found = vision.find_tray(frame, corners)[0] if frame is not None else None
        snap = found is not None and _shift(found, corners) < SNAP_PX
        self.cfg["corners"] = [[round(x, 2), round(y, 2)] for x, y in found] if snap else corners
        self.cfg["corners_found"] = snap
        self.candidate, self.lost = None, 0
        save_config(self.cfg)
        self._set_homography()
        self.background = None
        self.refocus()

    def refocus(self):
        """Aim the focus at the tray where it is now."""
        if hasattr(self.src, "focus"):
            self.src.focus()
        self.focused_at = self.cfg.get("corners")

    # ---- keeping the corners on the tray when the camera is nudged or the lid
    # tilted: each look finds the light tray in the black platform and puts the
    # corners on its outline. Tapped corners say which corner is which, and stay
    # put whenever the tray can't be found.
    def check_alignment(self, frame):
        """One look. Moves the corners when two looks in a row agree on where
        the tray is (one could catch the camera mid-move). Returns what it did:
        "still", "moved", "unsure" or "lost"."""
        found, why = vision.find_tray(frame, self.cfg["corners"])
        if found is None:
            self.lost += 1
            self.candidate = None
            if self.lost == ALIGN_LOST_AFTER:
                self.why_lost = why
                print(f"can't see the tray: {why}", flush=True)
            return "lost" if self.lost >= ALIGN_LOST_AFTER else "unsure"
        if self.lost >= ALIGN_LOST_AFTER:
            print("tray in view again", flush=True)
        self.lost = 0
        if _shift(found, self.cfg["corners"]) < ALIGN_MIN_SHIFT_PX:
            self.candidate = None
            return "still"
        if self.candidate is None or _shift(found, self.candidate) > ALIGN_AGREE_PX:
            self.candidate = found
            return "unsure"
        moved = _shift(found, self.cfg["corners"])
        self.candidate = None
        old_H = self.H
        self.cfg["corners"] = [[round(x, 2), round(y, 2)] for x, y in found]
        snapping = not self.cfg.get("corners_found")
        self.cfg["corners_found"] = True
        save_config(self.cfg)
        self._set_homography()
        if snapping:
            # from tapped corners onto the tray's outline: the same picture, other
            # points, so the empty-tray photo must be re-squared to match. (After a
            # camera move the corners stay on the same points and it still fits.)
            self._carry_background(old_H)
        self.tracker = Tracker()
        self.moved_at = time.time()
        print(f"camera moved {moved:.1f} px: tray corners followed it", flush=True)
        if self.focused_at is None or _shift(found, self.focused_at) > REFOCUS_SHIFT_PX:
            self.refocus()
        return "moved"

    def _carry_background(self, old_H):
        """Re-square the empty-tray photo for corners moved to other points
        on the same picture, so it needn't be taken again."""
        bg = self.background
        if bg is None or old_H is None or self.H is None:
            return
        M = old_H @ np.linalg.inv(self.H)            # new tray view -> old tray view
        self.background = cv2.warpPerspective(bg, M, (self.S, self.S), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                              borderMode=cv2.BORDER_REPLICATE)
        os.makedirs(DATA, exist_ok=True)
        cv2.imwrite(os.path.join(DATA, "background.png"), self.background)

    def follow_camera(self):
        """Background thread: look for the tray every ALIGN_EVERY_S."""
        while True:
            time.sleep(ALIGN_EVERY_S)
            with self.lock:
                frame = self.raw
            if frame is None or self.H is None:
                continue
            try:
                self.check_alignment(frame)
            except Exception:
                traceback.print_exc()

    def capture_background(self):
        """Median of a few frames of the empty tray."""
        frames, last = [], None
        deadline = time.time() + 5
        while len(frames) < 7 and time.time() < deadline:
            with self.lock:
                f = self.raw
            if f is not None and f is not last:     # a new frame from the camera loop
                frames.append(vision.warp(f, self.H, self.S))
                last = f
            time.sleep(0.05)
        if not frames:
            raise RuntimeError("no pictures from the camera")
        self.background = np.median(np.stack(frames), axis=0).astype(np.uint8)
        os.makedirs(DATA, exist_ok=True)
        cv2.imwrite(os.path.join(DATA, "background.png"), self.background)
        self.tracker = Tracker()

    # reading one die
    def read_die(self, tray, d):
        crop = vision.crop_die(tray, d)
        d["crop"] = crop
        if self.reader.ready:
            d["label"], d["p"] = self.reader.predict(crop)
        else:
            d["label"], d["p"] = None, 0.0
        return d

    def run(self):
        period = 1.0 / max(1, self.cfg["fps"])
        last_status = 0
        self.last_frame = time.time()
        while True:
            t0 = time.time()
            try:
                frame = self.src.read()
            except Exception as e:
                self._status("error", f"Camera: {e}")
                time.sleep(1)
                continue
            self.last_frame = time.time()
            with self.lock:
                self.raw = frame
            # read once: /setup can clear these from another thread mid-frame
            H, background = self.H, self.background
            if H is None:
                self._status("calibrate", "Open /setup and tap the tray's four corners.")
            elif self.lost >= ALIGN_LOST_AFTER:
                self.tracker = Tracker()
                self._status("lost", f"Can't see the tray ({self.why_lost}). Is something over it, or the lid "
                                     "shut? It carries on when the tray is back in view.")
            elif background is None:
                with self.lock:
                    self.tray = vision.warp(frame, H, self.S)
                self._status("background", "Empty the tray, then press “Photograph empty tray” in /setup.")
            else:
                try:
                    self.step(frame, t0, H, background)
                except Exception as e:      # one bad frame must not stop the camera
                    traceback.print_exc()
                    self._status("error", f"Vision: {e}")
                if time.time() - self.moved_at < MOVED_NOTE_S:
                    self.status["message"] = "Camera moved: found the tray again. " + self.status["message"]
            if time.time() - last_status > 0.3:
                self.bus.send("status", self.public_status())
                last_status = time.time()
            time.sleep(max(0.0, period - (time.time() - t0)))

    def step(self, frame, now, H, background):
        S = self.S
        tray = vision.warp(frame, H, S)
        dice, rejects, mask = vision.find_dice(tray, background, self.die_px,
                                               self.cfg["ab_thresh"], self.cfg["l_thresh"], self.view)
        for d in dice:
            self.read_die(tray, d)
        with self.lock:
            self.tray, self.mask, self.dice, self.rejects = tray, mask, dice, rejects
        state, window = self.tracker.update(dice, len(rejects), now, S, self.cfg["settle_s"])
        msgs = {"empty": "Tray empty. Throw the die!",
                "moving": vision.explain(rejects, self.die_px) if rejects else "Die moving…",
                "settling": "Die settling…",
                "done": "Read. Pick the die up to throw again."}
        if state != "ready":
            self._status(state, msgs[state])
            return
        if not self.reader.ready:
            self._status("train", "Die found, but the face reader isn't trained yet. See /setup.")
            return
        result, problem = self.decide(window)
        if problem:
            self._status("unsure", problem)
            return
        self.tracker.mark_reported(dice)
        self.report_throw(result)
        w = result["white"]
        self._status("done", f"Throw {self.throws}: face {w['face']}, row {w['row']} col {w['col']}, "
                             f"angle {w['angle']:.0f}° (bands from {w['corner']}, lean {w['lean']:+.1f}°)")

    def decide(self, window):
        """Votes over the still frames, then builds the throw for the page."""
        last = window[-1]
        if len(last) != 1:
            return None, f"Expected one die, see {len(last)}."
        d = last[0]
        votes = Counter()
        for frame in window:
            for e in frame:
                votes[e["label"]] += e["p"]
        label, _ = votes.most_common(1)[0]
        ps = [e["p"] for f in window for e in f if e["label"] == label]
        p = float(np.mean(ps)) if ps else 0.0
        if p < self.cfg["min_conf"]:
            return None, f"Not sure about {label} ({p:.0%}). Add more training photos of that face."
        face = int(label.split("-")[1])
        if self.cfg["white_turn"] == "bands":
            corners = Counter()                  # each still frame votes for a band corner
            for frame in window:
                for e in frame:
                    if "corner_vote" not in e:      # each frame's die is matched once, not on every retry
                        k, _, margin = vision.band_corner(e["crop"])
                        e["corner_vote"] = (k, margin)
                    k, margin = e["corner_vote"]
                    corners[k] += margin
            if not corners or max(corners.values()) / len(window) < 0.1:
                return None, "Can't tell which corner the white bands curve around (glare?)."
            k = corners.most_common(1)[0][0]
        else:
            k = random.randrange(4)
        lean = float(np.median([e["lean"] for f in window for e in f]))
        S, n = self.S, int(self.cfg.get("grid", 4))
        x, y = d["x"] / S, d["y"] / S            # where it stands on the felt, 0..1 across the tray
        col, row = (min(n - 1, max(0, int(v * n))) for v in (x, y))
        return {"white": {"face": face, "turn": k + 1, "corner": vision.CORNERS[k], "lean": lean,
                          "angle": (k * 90 + lean) % 360,
                          "row": row + 1, "col": col + 1, "cell": row * n + col + 1, "grid": n,
                          "x": x, "y": y, "conf": p}}, None

    def report_throw(self, result):
        """Numbers and times the throw, keeps it for /log and sends it to the pages."""
        with self.lock:
            self.throws += 1
            result["n"] = self.throws
            result["time"] = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            self.recent.append(result)
        self.bus.send("throw", result)

    def recent_throws(self):
        """The kept throws, newest first."""
        with self.lock:
            return list(reversed(self.recent))

    def _status(self, state, message):
        self.status = {"state": state, "message": message}

    def public_status(self):
        S = self.S
        with self.lock:
            dice = [{"x": d["x"] / S, "y": d["y"] / S, "lean": d["lean"], "label": d.get("label"),
                     "p": d.get("p", 0)} for d in self.dice]
        return {**self.status, "dice": dice, "throws": self.throws,
                "trained": self.reader.info if self.reader.ready else None}

    # pictures for the setup page
    def jpeg(self, view):
        with self.lock:
            raw, tray, mask, dice, rejects = self.raw, self.tray, self.mask, list(self.dice), list(self.rejects)
        if view == "raw" and raw is not None:
            img = raw.copy()
            c = self.cfg.get("corners")
            if c:
                pts = np.int32(c)
                cv2.polylines(img, [pts], True, (46, 87, 228), 2)
                for i, p in enumerate(pts):
                    cv2.putText(img, "TL TR BR BL".split()[i], tuple(int(v) for v in p + [6, -6]),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (46, 87, 228), 2)
        elif view == "mask" and mask is not None:
            img = mask
        elif tray is not None:
            img = tray.copy()
            S = self.S
            v = self.view                # cells are on the felt, which may lie below the rim
            on_felt = lambda x, y: tuple(int(round(c)) for c in v.see((x, y), v.floor_px))
            n = int(self.cfg.get("grid", 4))
            for i in range(n + 1):
                p = i * S / n
                cv2.line(img, on_felt(p, 0), on_felt(p, S), (255, 255, 255), 1)
                cv2.line(img, on_felt(0, p), on_felt(S, p), (255, 255, 255), 1)
            for r in rejects:          # shapes that aren't taken for a die, and why
                cv2.polylines(img, [np.int32(r["box"])], True, (0, 165, 255), 2)
                cv2.putText(img, r["why"], (int(r["x"]) - 30, int(r["y"])), cv2.FONT_HERSHEY_SIMPLEX,
                            0.45, (0, 165, 255), 2)
            for d in dice:
                if d.get("outline"):    # the outline it expected, sides included
                    cv2.polylines(img, [np.int32(d["outline"])], True, (0, 200, 255), 1)
                tx, ty, ts = d.get("top") or (d["x"], d["y"], d["side"])
                box = cv2.boxPoints(((tx, ty), (ts, ts), d["lean"]))    # the top face, which is read
                cv2.polylines(img, [np.int32(box)], True, (46, 87, 228), 2)
                fx, fy = d.get("seen") or (d["x"], d["y"])
                cv2.circle(img, (int(fx), int(fy)), 3, (46, 87, 228), -1)   # where it stands
                if d.get("label"):
                    cv2.putText(img, f"{d['label']} {d['p']:.0%}", (int(tx - ts / 2), int(ty - ts * 0.65)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 2)
        else:
            img = np.full((240, 320, 3), 40, np.uint8)
        return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()

    # training helpers
    def why_no_die(self):
        """Why the last picture has no die in it, for the setup page."""
        if self.H is None:
            return "Tap the tray's corners first (step 1)."
        if self.background is None:
            return "Photograph the empty tray first (step 2). Dice are only looked for after that."
        with self.lock:
            rejects = list(self.rejects)
        if rejects:
            return vision.explain(rejects, self.die_px)
        return ("Nothing in the tray differs enough from the empty-tray photo. Lower Colour change and "
                "Brightening, or photograph the empty tray again if the light has changed.")

    def capture_for_labels(self):
        with self.lock:
            dice = list(self.dice)
        items = []
        self.pending = {}
        for d in dice:
            i = uuid.uuid4().hex[:10]
            self.pending[i] = d["crop"]
            big = cv2.resize(d["crop"], (128, 128), interpolation=cv2.INTER_NEAREST)
            b64 = base64.b64encode(cv2.imencode(".png", big)[1]).decode()
            items.append({"id": i, "img": "data:image/png;base64," + b64, "guess": d.get("label"), "p": d.get("p", 0)})
        return items

    def save_labels(self, items):
        n = 0
        for it in items:
            crop, lab = self.pending.get(it["id"]), it.get("label")
            if crop is None or lab not in LABELS:
                continue
            d = os.path.join(SAMPLES, lab)
            os.makedirs(d, exist_ok=True)
            cv2.imwrite(os.path.join(d, f"{time.strftime('%Y%m%d-%H%M%S')}-{it['id']}.png"), crop)
            n += 1
        self.pending = {}
        return n

    def sample_counts(self):
        return {lab: len([f for f in os.listdir(os.path.join(SAMPLES, lab)) if f.endswith(".png")])
                if os.path.isdir(os.path.join(SAMPLES, lab)) else 0 for lab in LABELS}


# ---- printable band stickers for the die -----------------------------------------
def stickers_svg(cfg, ratio=0.5):
    """Two sets of the six band faces at sticker size (80% of the die face),
    the same drawing as the grid page's die. Print at 100%."""
    s = cfg["die_mm"] * 0.8
    gap, cols = 6.0, 6
    W = max(cols * (s + gap) + gap, 130.0)   # room for the heading
    Hh = 2 * (s + gap + 5) + gap + 12
    parts = []
    D, P = s / math.sqrt(2), s * math.sqrt(2) / 6
    Wb = P * ratio
    for row in range(2):
        for v in range(1, 7):
            x = gap + (v - 1) * (s + gap)
            y = gap + 12 + row * (s + gap + 5)
            cx, cy = x + s / 2, y + s / 2
            rects = "".join(f'<rect x="{-s:.3f}" y="{D - i * P - Wb:.3f}" width="{2 * s:.3f}" height="{Wb:.3f}"/>'
                            for i in range(v))
            parts.append(
                f'<clipPath id="c{row}{v}"><rect x="{x:.3f}" y="{y:.3f}" width="{s:.3f}" height="{s:.3f}"/></clipPath>'
                f'<rect x="{x:.3f}" y="{y:.3f}" width="{s:.3f}" height="{s:.3f}" fill="#fff"/>'
                f'<g clip-path="url(#c{row}{v})"><g transform="translate({cx:.3f} {cy:.3f}) rotate(45)" fill="#000">{rects}</g></g>'
                f'<rect x="{x:.3f}" y="{y:.3f}" width="{s:.3f}" height="{s:.3f}" fill="none" stroke="#bbb" stroke-width="0.1"/>'
                f'<text x="{cx:.3f}" y="{y + s + 3.2:.3f}" font-size="2.6" text-anchor="middle" fill="#777" font-family="sans-serif">{v}</text>')
    head = (f'<text x="{gap}" y="7" font-size="3.2" font-family="sans-serif" fill="#333">Die band stickers · '
            f'{s:.1f} mm · print at 100% · stick one per face, any way round</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.1f}mm" height="{Hh:.1f}mm" '
            f'viewBox="0 0 {W:.2f} {Hh:.2f}">{head}{"".join(parts)}</svg>')


# ---- HTTP -----------------------------------------------------------------------
# ---- SANITY ---------------------------------------------------------------
# Tile grids from the tiles page live in Sanity as "tileGrid" documents. The
# cells are in the order they were filled: the order the tiles started to
# swing in, a clicked tile counting from its click (so a tile filled more
# than once is kept at its last fill). Times between fills aren't kept.
#   { _type: "tileGrid", savedAt, columns, rows,
#     cells: [{ row, col, bands, turns, gold: [r, g, b] }] }   row/col from 1
# Settings come from SANITY_PROJECT_ID, SANITY_DATASET and SANITY_TOKEN, or
# from data/sanity.json: {"project_id": ..., "dataset": ..., "token": ...}.
# Saving returns a link to replay the grid, for the QR code. A phone can't
# open "localhost", so the link uses the Pi's own name on the network
# (http://<hostname>.local:8000/tiles?replay=<id>) unless data/sanity.json
# sets "share_base" (e.g. a page hosted elsewhere): <share_base>?replay=<id>.
SANITY_API = "v2025-02-19"
MAX_CELLS = 24                        # the tiles page's limit on rows and columns


class SanityError(Exception):
    pass


def sanity_settings():
    s = {}
    try:
        with open(SANITY_FILE) as f:
            s = json.load(f)
    except FileNotFoundError:
        pass
    s = {"project_id": os.environ.get("SANITY_PROJECT_ID", s.get("project_id")),
         "dataset": os.environ.get("SANITY_DATASET", s.get("dataset", "production")),
         "token": os.environ.get("SANITY_TOKEN", s.get("token"))}
    if not s["project_id"] or not s["token"]:
        raise SanityError("Saving isn't set up: put project_id and token in data/sanity.json.")
    return s


def sanity_call(path, body=None, params=None):
    s = sanity_settings()
    url = f"https://{s['project_id']}.api.sanity.io/{SANITY_API}/data/{path}/{quote(s['dataset'])}"
    if params:
        url += "?" + urlencode(params)
    req = Request(url, data=None if body is None else json.dumps(body).encode(),
                  headers={"Authorization": f"Bearer {s['token']}", "Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=15) as resp:
            return json.loads(resp.read())
    except HTTPError as e:
        try:
            err = json.loads(e.read()).get("error", {})
            msg = err.get("description") or err.get("message") or str(err)
        except Exception:
            msg = e.reason
        raise SanityError(f"Sanity said {e.code}: {msg}")
    except URLError as e:
        raise SanityError(f"Can't reach Sanity (is the Pi online?): {e.reason}")


def clean_grid(b):
    """Check a grid sent by the tiles page and turn it into a Sanity document."""
    columns, rows = int(b["columns"]), int(b["rows"])
    if not (1 <= columns <= MAX_CELLS and 1 <= rows <= MAX_CELLS):
        raise ValueError("grid size out of range")
    cells, seen = [], set()
    for c in b["cells"]:
        row, col = int(c["row"]), int(c["col"])
        if not (1 <= row <= rows and 1 <= col <= columns) or (row, col) in seen:
            raise ValueError("bad or repeated cell")
        seen.add((row, col))
        bands, turns = int(c["bands"]), int(c["turns"])
        gold = [int(v) for v in c["gold"]]
        if not (1 <= bands <= 6 and 0 <= turns <= 3 and len(gold) == 3 and all(0 <= v <= 255 for v in gold)):
            raise ValueError("bands must be 1-6, turns 0-3, gold three values 0-255")
        cells.append({"_key": uuid.uuid4().hex[:12], "_type": "cell", "row": row, "col": col,
                      "bands": bands, "turns": turns, "gold": gold})
    if not cells:
        raise ValueError("the grid is empty")
    return {"_type": "tileGrid", "savedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "columns": columns, "rows": rows, "cells": cells}


def save_grid(b):
    r = sanity_call("mutate", {"mutations": [{"create": clean_grid(b)}]}, {"returnIds": "true"})
    return r["results"][0]["id"]


def share_url(gid, port):
    try:
        with open(SANITY_FILE) as f:
            base = json.load(f).get("share_base")
    except (FileNotFoundError, ValueError):
        base = None
    if not base:
        host = socket.gethostname().split(".")[0]
        base = f"http://{host}.local:{port}/tiles"
    return f"{base}?replay={quote(gid)}"


def list_grids():
    q = '*[_type == "tileGrid"] | order(savedAt desc)[0...50]{"id": _id, savedAt, columns, rows, "count": count(cells)}'
    return sanity_call("query", params={"query": q})["result"]


def get_grid(gid):
    q = ('*[_type == "tileGrid" && _id == $id][0]'
         '{"id": _id, savedAt, columns, rows, cells[]{row, col, bands, turns, gold}}')
    return sanity_call("query", params={"query": q, "$id": json.dumps(gid)})["result"]


# ---- snapshots: chance_rules.html's auto-save ------------------------------
# chance_rules.html saves after every change to a cell: the last 16 changes,
# oldest first (a cell changed twice is in it twice), and which cells were
# empty at the time (they have no change listed). The public site
# (index.html) replays it from http://chance-rules.eberhardt.ca/?<id>.
#   { _id: <5 letters/digits>, _type: "tileSnapshot", savedAt, columns, rows,
#     updates: [{ row, col, bands, turns, gold: [r, g, b], outside }],
#     empty: [{ row, col }] }                                  row/col from 1
# outside: the bands count in from the far side (a 1 is the outermost band).
# The server shows each save's link as a QR code on the PiTFT (TftQr).
# The id is random and as short as it can be, to keep the QR code small;
# Sanity refuses an id that is taken, and then another is tried.
SNAPSHOT_UPDATES = 16
SNAPSHOT_ID_LEN = 5                   # 62^5: about 900 million ids
SNAPSHOT_ID_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
SITE_URL = "http://chance-rules.eberhardt.ca/"   # data/sanity.json "site_url" overrides


def clean_snapshot(b):
    """Check a snapshot sent by chance_rules.html and turn it into a Sanity
    document (without its _id)."""
    columns, rows = int(b["columns"]), int(b["rows"])
    if not (1 <= columns <= MAX_CELLS and 1 <= rows <= MAX_CELLS):
        raise ValueError("grid size out of range")

    def place(c):
        row, col = int(c["row"]), int(c["col"])
        if not (1 <= row <= rows and 1 <= col <= columns):
            raise ValueError("cell outside the grid")
        return row, col

    empty = set()
    for c in b.get("empty", []):
        empty.add(place(c))
    updates = []
    for c in b.get("updates", [])[-SNAPSHOT_UPDATES:]:
        row, col = place(c)
        if (row, col) in empty:
            raise ValueError("a cell can't be both changed and empty")
        bands, turns = int(c["bands"]), int(c["turns"])
        gold = [int(v) for v in c["gold"]]
        if not (1 <= bands <= 6 and 0 <= turns <= 3 and len(gold) == 3 and all(0 <= v <= 255 for v in gold)):
            raise ValueError("bands must be 1-6, turns 0-3, gold three values 0-255")
        updates.append({"_key": uuid.uuid4().hex[:12], "_type": "update", "row": row, "col": col,
                        "bands": bands, "turns": turns, "gold": gold, "outside": bool(c.get("outside"))})
    if not updates:
        raise ValueError("nothing to save: no cell has changed")
    return {"_type": "tileSnapshot", "savedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "columns": columns, "rows": rows, "updates": updates,
            "empty": [{"_key": f"{r}-{c}", "_type": "cell", "row": r, "col": c} for r, c in sorted(empty)]}


def save_snapshot(b):
    doc = clean_snapshot(b)
    for _ in range(5):
        sid = "".join(random.SystemRandom().choice(SNAPSHOT_ID_CHARS) for _ in range(SNAPSHOT_ID_LEN))
        try:
            sanity_call("mutate", {"mutations": [{"create": {**doc, "_id": sid}}]})
            return sid
        except SanityError as e:
            if "409" not in str(e):           # 409: that id is taken, try another
                raise
    raise SanityError("No free id found for the snapshot.")


class TftQr:
    """Shows each save's link as a QR code on the PiTFT (pitft_qr.py), in a
    thread of its own so the save answers at once. Saves that come faster
    than the screen draws skip to the newest. With no screen (or no qrcode
    module) it says so once in the log and carries on."""

    def __init__(self):
        self.cv = threading.Condition()
        self.url = None
        self.warned = False
        threading.Thread(target=self._run, daemon=True).start()

    def show(self, url):
        with self.cv:
            self.url = url
            self.cv.notify()

    def _run(self):
        while True:
            with self.cv:
                while self.url is None:
                    self.cv.wait()
                url, self.url = self.url, None
            try:
                import pitft_qr
                pitft_qr.show(url)
                self.warned = False
            except (Exception, SystemExit) as e:   # find_fb exits when there's no screen
                if not self.warned:
                    print(f"Can't show the save's QR code on the PiTFT: {e}", file=sys.stderr, flush=True)
                    self.warned = True


tft_qr = None                         # made on the first save


def show_on_tft(url):
    global tft_qr
    if tft_qr is None:
        tft_qr = TftQr()
    tft_qr.show(url)


def snapshot_url(sid):
    try:
        with open(SANITY_FILE) as f:
            base = json.load(f).get("site_url")
    except (FileNotFoundError, ValueError):
        base = None
    return f"{base or SITE_URL}?{sid}"


def make_handler(app, bus):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype):
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass                      # the page went away mid-picture

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self):
            u = urlparse(self.path)
            if u.path == "/":
                return self._file("index.html")
            if u.path in ("/setup", "/setup.html"):
                return self._file("setup.html")
            if u.path in ("/log", "/log.html"):
                return self._file("log.html")
            if u.path == "/api/throws":
                return self._json({"throws": app.recent_throws(), "keep": RECENT_THROWS})
            if u.path in ROOT_FILES:
                name = ROOT_FILES[u.path]
                try:
                    with open(os.path.join(ROOT, name), "rb") as f:
                        body = f.read()
                except FileNotFoundError:
                    return self._send(404, f"{name} not found: copy it next to the dicecam folder.".encode(), "text/plain")
                ctype = "application/javascript" if name.endswith(".js") else "text/html; charset=utf-8"
                return self._send(200, body, ctype)
            if u.path == "/frame.jpg":
                view = parse_qs(u.query).get("view", ["tray"])[0]
                return self._send(200, app.jpeg(view), "image/jpeg")
            if u.path == "/stickers.svg":
                return self._send(200, stickers_svg(app.cfg).encode(), "image/svg+xml")
            if u.path == "/api/state":
                return self._json({"status": app.public_status(), "config": app.cfg,
                                   "counts": app.sample_counts(), "labels": LABELS})
            if u.path == "/events":
                return self._events()
            if u.path == "/api/grids":
                try:
                    return self._json({"ok": True, "grids": list_grids()})
                except SanityError as e:
                    return self._json({"ok": False, "error": str(e)}, 502)
            if u.path.startswith("/api/grids/"):
                try:
                    g = get_grid(u.path[len("/api/grids/"):])
                except SanityError as e:
                    return self._json({"ok": False, "error": str(e)}, 502)
                return self._json({"ok": True, "grid": g}) if g else self._json({"ok": False, "error": "No such grid."}, 404)
            if u.path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            if u.path == "/p5.min.js":
                with open(os.path.join(STATIC, "p5.min.js"), "rb") as f:
                    return self._send(200, f.read(), "application/javascript")
            self._project_file(u.path)

        def _project_file(self, url_path):
            """Any other file in the project folder, by its path. Hidden files and
            the dicecam folder (its settings, photos and model) are not served."""
            parts = [p for p in url_path.split("/") if p]
            path = os.path.realpath(os.path.join(ROOT, *parts))
            if (not parts or any(p.startswith(".") for p in parts) or parts[0] == "dicecam"
                    or os.path.commonpath([path, ROOT]) != ROOT or not os.path.isfile(path)):
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype == "application/javascript":
                ctype += "; charset=utf-8"
            with open(path, "rb") as f:
                self._send(200, f.read(), ctype)

        def _file(self, name):
            with open(os.path.join(STATIC, name), "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")

        def _allow_origin(self):
            """CORS for /events: lets a page served from another origin read the stream."""
            allowed = app.cfg.get("events_origins", "*")
            if allowed == "*":
                self.send_header("Access-Control-Allow-Origin", "*")
                return
            if isinstance(allowed, str):     # one origin given on its own
                allowed = [allowed]
            origin = self.headers.get("Origin")
            if origin and origin in allowed:
                self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")

        def _events(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self._allow_origin()
            self.end_headers()
            q = bus.add()
            try:
                self.wfile.write(f"event: status\ndata: {json.dumps(app.public_status())}\n\n".encode())
                self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=15)
                    except queue.Empty:
                        msg = b": keep-alive\n\n"
                    self.wfile.write(msg)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                bus.remove(q)

        def do_POST(self):
            u = urlparse(self.path)
            try:
                b = self._body()
                if u.path == "/api/calibrate":
                    c = b["corners"]
                    assert len(c) == 4
                    app.calibrate([[float(x), float(y)] for x, y in c])
                    return self._json({"ok": True})
                if u.path == "/api/background":
                    if app.H is None:
                        return self._json({"ok": False, "error": "Tap the corners first."})
                    app.capture_background()
                    return self._json({"ok": True})
                if u.path == "/api/capture":
                    items = app.capture_for_labels()
                    return self._json({"items": items, "why": None if items else app.why_no_die()})
                if u.path == "/api/label":
                    return self._json({"saved": app.save_labels(b.get("items", [])), "counts": app.sample_counts()})
                if u.path == "/api/grids":
                    try:
                        gid = save_grid(b)
                        return self._json({"ok": True, "id": gid, "url": share_url(gid, self.server.server_address[1])})
                    except SanityError as e:
                        return self._json({"ok": False, "error": str(e)}, 502)
                if u.path == "/api/snapshots":
                    try:
                        sid = save_snapshot(b)
                        url = snapshot_url(sid)
                        show_on_tft(url)              # the PiTFT by the tray shows the link
                        return self._json({"ok": True, "id": sid, "url": url})
                    except SanityError as e:
                        return self._json({"ok": False, "error": str(e)}, 502)
                if u.path == "/api/train":
                    return self._json(app.reader.train(SAMPLES))
                if u.path == "/api/relock":
                    app.src.lock()
                    return self._json({"ok": True})
                if u.path == "/api/config":
                    for k, v in b.items():
                        if k in DEFAULTS and k not in ("corners",):
                            app.cfg[k] = type(DEFAULTS[k])(v) if DEFAULTS[k] is not None else v
                    save_config(app.cfg)
                    app._set_homography()
                    if "lens_position" in b and hasattr(app.src, "focus"):
                        app.src.focus()
                    return self._json({"ok": True, "config": app.cfg})
            except Exception as e:
                return self._json({"ok": False, "error": str(e)}, 400)
            self._send(404, b"not found", "text/plain")

    return H


def watch_button(pin, bus):
    """The button (one leg on the GPIO pin, the other on GND) clears the grid:
    each press sends a "button" event, and chance_rules.html empties its grid
    for the throws to fill.
    No button or no GPIO (not a Pi, gpiozero missing): carries on without it."""
    try:
        from gpiozero import Button
        button = Button(pin, pull_up=True, bounce_time=0.05)
    except Exception as e:
        print(f"no button on GPIO{pin}: {e}", flush=True)
        return None

    def pressed():
        print("button pressed: clearing the grid", flush=True)
        bus.send("button", {"action": "clear", "time": datetime.now(timezone.utc).isoformat(timespec="milliseconds")})

    button.when_pressed = pressed
    print(f"button on GPIO{pin} clears the grid", flush=True)
    return button


CAMERA_STALL_S = 10     # no frame for this long: the camera has hung


def watchdog(app):
    """The Pi camera can hang ("Camera frontend has timed out"), and then
    capture_array() never returns. Exit with an error so systemd starts the
    server again, which reopens the camera."""
    while True:
        time.sleep(2)
        stalled = time.time() - getattr(app, "last_frame", time.time())
        if stalled > CAMERA_STALL_S:
            print(f"No camera frame for {stalled:.0f} s: exiting so the service restarts the camera.", flush=True)
            os._exit(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0 lets a phone on your Wi-Fi open /setup too")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--sim", action="store_true", help="fake camera photos")
    g.add_argument("--usb", type=int, metavar="N", help="USB webcam number")
    a = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True)     # log lines reach the journal when they happen

    cfg = load_config()
    try:
        if a.sim:
            src = SimSource(cfg)
        elif a.usb is not None:
            src = UsbCamera(cfg, a.usb)
        else:
            src = PiCamera(cfg)
    except Exception as e:          # keep serving the pages without a camera
        traceback.print_exc()
        src = NoCamera(str(e))
    bus = Broadcaster()
    app = DiceCam(cfg, src, bus)
    threading.Thread(target=app.run, daemon=True).start()
    if isinstance(src, PiCamera):
        threading.Thread(target=watchdog, args=(app,), daemon=True).start()
    if isinstance(src, (PiCamera, UsbCamera)):
        threading.Thread(target=app.follow_camera, daemon=True).start()
    if cfg.get("button_pin") is not None and not a.sim:
        app.button = watch_button(int(cfg["button_pin"]), bus)   # kept: gpiozero stops watching if it's dropped
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(app, bus))
    srv.daemon_threads = True
    print(f"Dice camera on http://localhost:{a.port}/  (setup: /setup; project pages by file name, "
          f"e.g. /chance_rules.html)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
