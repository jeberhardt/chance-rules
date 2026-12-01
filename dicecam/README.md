# Dice camera for the Dice Grid

A Pi camera looks straight down at a real dice tray. When the dice stop
moving, a Raspberry Pi 5 reads them and the grid changes the cell under the
white die, exactly like the on-screen tray does. Everything runs on the Pi,
offline.

```
 Pi camera ──► server.py on the Pi 5 ──► grid page in Chromium (kiosk)
               finds the dice           http://localhost:8000/#kiosk
               waits until they're still
               reads them (ML)          setup page: http://localhost:8000/setup
```

## What it reads

| Die | What the camera reads | What it sets |
|---|---|---|
| **White** (with band stickers) | where it lies, its face (1–6), which corner the bands start from, how far it lies off square | which cell; the number of bands; turn; tilt |
| **Grey** (normal pip die) | its number | light (1–3) or dark (4–6) |

How it works:
- **Finding the dice:** it compares each picture with a photo of the empty tray. A die changes the felt's *colour* (or makes it brighter); a shadow only makes it darker, so shadows are ignored.
- **Lean (tilt):** from the die's outline, accurate to about half a degree.
- **Face:** a small machine-learning model (HOG shape features plus a support-vector machine, from scikit-learn) that you train on photos of *your* dice in *your* light. Every photo is also used turned and mirrored, so 15 or so photos per face is plenty. Training takes a few seconds on the Pi.
- **Corner:** once it knows the face, it matches the four turned versions of that band face against the die's picture.
- **When to read:** only after the dice have stayed still for 0.8 s, and only once per throw. Pick the dice up and it's ready for the next one.

## You need

- Raspberry Pi 5 running Raspberry Pi OS (Bookworm or later), with a screen
- Camera Module 3, **standard** lens (`rpicam-hello --list-cameras` shows `imx708`), with a Pi 5 camera cable. Mount it **straight above** the tray, about 20 cm up, so the tray fills most of the picture.
- A tray with flat, evenly coloured felt. Green, like the on-screen tray, works best.
- One **white** die with the band stickers, and one **grey** pip die
- Even light from above, without hard glare on the dice

## Files

```
dicecam/
  server.py         camera, settle detection, web server, setup API
  vision.py         finding dice, squaring them up, reading the band corner
  model.py          the face classifier (train / predict)
  sim.py            fake camera photos for testing (--sim)
  install.sh        installs the packages and a service that starts at boot
  dicecam.service   the service (install.sh fills in the folder and user)
  static/
    index.html      the grid page
    setup.html      calibration and training
    p5.min.js       p5.js, used by the grid page (works offline)
  data/             created on first run: settings, training photos, model
```

## Install

Copy this folder to the Pi, e.g. from your computer:

```bash
scp -r dicecam pi@<pi-name>.local:~/
```

Then on the Pi:

```bash
cd ~/dicecam
./install.sh              # packages + start at boot
./install.sh --no-service # packages only
```

To run it by hand instead (stop the service first with `sudo systemctl stop dicecam`):

```bash
python3 server.py           # Pi camera
python3 server.py --usb 0   # a USB webcam
python3 server.py --sim     # fake photos, to try the pages without a camera
```

If you run your servers with **dicectl**, use `./install.sh --no-service` and
set dicectl's HTTP command to `python3 server.py` in this folder, so the two
don't both try to use port 8000.

## First-time setup (about 15 minutes, plus throwing)

Open **http://localhost:8000/setup** on the Pi. A phone or laptop on the same
Wi-Fi works too, at `http://<pi-name>.local:8000/setup`.

1. **Tap the corners.** Tap the tray's four inner corners in order: top-left, top-right, bottom-right, bottom-left. Top-left becomes row 1, column 1.
2. **Photograph the empty tray.** Take the dice out first. Redo this if the light or the camera moves.
3. **Check "What counts as dice".** The dice should show as solid white squares and nothing else. If shadows or felt show up, raise *Colour change* and *Brightening* in Settings. If parts of the dice are missing, lower them. Set *Die side, mm* to your dice.
4. **Stickers.** Open the sticker sheet from setup step 5, print it at 100% on sticker paper, and put one on each face of the white die, any way round. Do this before taking training photos.
5. **Teach it your dice.** Throw, *Capture dice*, check the labels, *Save labels*. Repeat until every face of both dice has about 15 photos (the table turns red below 10), then press *Train*. It reports how many held-back photos it got right. After the first training it guesses the labels for you, so the rest goes quickly.

Then open **http://localhost:8000/** in Chromium once (not in kiosk mode) and
calibrate the screen with a bank card. That setting is saved in this browser.
After that, **http://localhost:8000/#kiosk** shows just the grid. To open it
full-screen: `chromium-browser --kiosk http://localhost:8000/#kiosk`

## Settings worth knowing

| Setting | Default | What it does |
|---|---|---|
| Tray inner side, mm | 127.3 | Size of the real tray, used to know how big a die should look |
| Die side, mm | 16 | Size of the real dice (also sets the sticker size) |
| Still for, s | 0.8 | How long the dice must be still before they're read |
| Min. confidence | 0.6 | Below this it says "Not sure about…" instead of guessing |
| White die corner | read from band sticker | Set to *random* to use a plain pip die for white |
| Wait for the grey die | on | Off: a throw with only the white die keeps the cell's colour |

Settings are saved in `data/config.json`, labelled photos in `data/samples/`,
and the trained model in `data/model.pkl`. Back up `data/` and you keep everything.

## When something's off

- **"Something is moving in the tray…" won't go away.** Something that isn't die-shaped differs from the empty-tray photo: two dice touching, a hand, or the light has changed. Photograph the empty tray again, or press *Re-measure exposure* first.
- **"Not sure about white-3 (45%)".** Add more photos of that face and train again.
- **"Can't tell which corner…".** Glare on the sticker. Soften or move the light, or use matte sticker paper.
- **Wrong cell.** Redo the corners. Make sure the corner you tap first is the one that matches row 1, column 1.
