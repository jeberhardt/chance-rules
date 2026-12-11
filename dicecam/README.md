# Dice camera for the Dice Grid

A Pi camera looks straight down at a real dice tray. When the die stops
moving, a Raspberry Pi 5 reads it and the grid changes the cell under it,
exactly like the on-screen tray does. Everything runs on the Pi, offline.

```
 Pi camera ──► server.py on the Pi 5 ──► grid page in Chromium (kiosk)
               finds the die            http://localhost:8181/#kiosk
               waits until it's still
               reads them (ML)          setup page: http://localhost:8181/setup
```

`server.py` is the project's one server. Besides the camera grid (`/`) and
setup (`/setup`), it serves every page in the project folder by its file name,
such as `http://localhost:8181/chance_rules.html`. If the camera can't be
opened, the pages are still served and `/setup` says what went wrong.

This README uses port **8181**, the port this Pi's dice camera runs on.
`server.py` on its own uses 8000; `--port 8181` sets it.

`/log` lists the last 16 throws, newest first, and adds new ones as they land.
The server keeps only those 16 (`/api/throws` gives them as JSON), so the list
never grows.

Pages get each throw from the `/events` stream (Server-Sent Events). The camera
grid (`/`) and `chance_rules.html` both listen to it. `chance_rules.html` swings
the tile under the die to the die's face and band corner, picking the cell from
where the die lies on its own columns × rows.

A page served from another server can read `/events` too, using the full
address: `new EventSource('http://<pi>:8181/events')`. Any origin is allowed by
default. To allow only some, set `events_origins` in `data/config.json` to a
list such as `["http://studio.local:3000"]`. A page served over HTTPS (such as
the Vercel deploy) can't connect to the Pi's plain `http://` address, because
browsers block that. It has to use the HTTPS address of the ngrok tunnel (see
below) instead. With the tunnel, anyone on the internet can read the stream, and
the default lets any website's page read it too.

## What it reads

One **white** die with band stickers.

| What the camera reads | What it sets |
|---|---|
| where it lies | which cell |
| its face (1–6) | the number of bands |
| which corner the bands start from | turn |
| how far it lies off square | tilt |

Light or dark isn't read from a die. Landing on a cell that already has bands
swaps it between light and dark; an empty cell takes the opposite colour to the
last cell a throw changed.

How it works:
- **Finding the die:** it compares each picture with a photo of the empty tray. The die changes the felt's *colour* (or makes it brighter); a shadow only makes it darker, so shadows are ignored.
- **Lean (tilt):** from the die's outline, accurate to about half a degree.
- **Face:** a small machine-learning model (HOG shape features plus a support-vector machine, from scikit-learn) that you train on photos of *your* die in *your* light. Every photo is also used turned and mirrored, so 15 or so photos per face is plenty. Training takes a few seconds on the Pi.
- **Corner:** once it knows the face, it matches the four turned versions of that band face against the die's picture.
- **When to read:** only after the die has stayed still for 0.8 s, and only once per throw. Pick the die up and it's ready for the next one.

## You need

- Raspberry Pi 5 running Raspberry Pi OS (Bookworm or later), with a screen
- Camera Module 3, **standard** lens (`rpicam-hello --list-cameras` shows `imx708`), with a Pi 5 camera cable. Mount it **straight above** the tray, about 20 cm up, so the tray fills most of the picture.
- A tray with flat, evenly coloured felt. Green, like the on-screen tray, works best.
- One **white** die with the band stickers
- Even light from above, without hard glare on the die

## Files

```
dicecam/
  server.py         camera, settle detection, web server, setup API
  vision.py         finding the die, squaring it up, reading the band corner
  model.py          the face classifier (train / predict)
  sim.py            fake camera photos for testing (--sim)
  install.sh        installs the packages and a service that starts at boot
  pitft_qr.py       draws a QR code on the PiTFT screen
  pitft-qr.service  shows the QR code at boot (install.sh --qr)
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
python3 server.py --port 8181           # Pi camera
python3 server.py --port 8181 --usb 0   # a USB webcam
python3 server.py --port 8181 --sim     # fake photos, to try the pages without a camera
```

If you run your servers with **dicectl**, use `./install.sh --no-service` and
set dicectl's HTTP command to `python3 server.py --port 8181` in this folder, so
the two don't both try to use port 8181.

### Reaching it from the internet (ngrok)

ngrok can serve port 8181 at a fixed address that stays the same after every
restart. Install ngrok and sign it in (`ngrok config add-authtoken <token>`),
claim your free static domain at
[dashboard.ngrok.com/domains](https://dashboard.ngrok.com/domains), then:

```bash
./install.sh --ngrok <your-domain>.ngrok-free.app 8181
```

The `8181` at the end is the port to tunnel to. Without it, the tunnel goes to
the port the installed dicecam service uses (its `--port`, else 8000). That installs
`dicecam-ngrok.service`, which starts the tunnel at boot and
restarts it if it drops. Logs: `journalctl -u dicecam-ngrok -f`.
To have the QR codes point there too, set `"share_base":
"https://<your-domain>.ngrok-free.app/tiles"` in `data/sanity.json`.

### A QR code on the PiTFT at boot

```bash
./install.sh --qr                    # http://chance-rules.eberhardt.ca
./install.sh --qr https://example.com # or another address
```

That installs `pitft-qr.service` as a user service (no `sudo` needed, as long
as lingering is on: `loginctl show-user $USER -p Linger`), which runs `pitft_qr.py` at every boot to
show the code on the Adafruit PiTFT 3.5". If the screen's driver isn't ready
yet, it tries again every 2 seconds. Logs: `journalctl --user -u pitft-qr`. To turn
it off: `systemctl --user disable pitft-qr`, then `python3 pitft_qr.py --clear`.

## First-time setup (about 15 minutes, plus throwing)

Open **http://localhost:8181/setup** on the Pi. A phone or laptop on the same
Wi-Fi works too, at `http://<pi-name>.local:8181/setup`.

1. **Tap the corners.** Tap the tray's four inner corners in order: top-left, top-right, bottom-right, bottom-left. Top-left becomes row 1, column 1. You only need to do this once: if the camera is nudged or the lid is shut and opened again, the server finds the tray again and moves the corners with it (see below).
2. **Photograph the empty tray.** Take the die out first. Redo this if the light or the camera moves.
3. **Check "What counts as the die".** The die should show as a solid white square and nothing else. If shadows or felt show up, raise *Colour change* and *Brightening* in Settings. If parts of the die are missing, lower them. Set *Die side, mm* to your die.
4. **Stickers.** Open the sticker sheet from setup step 5, print it at 100% on sticker paper, and put one on each face of the die, any way round. Do this before taking training photos.
5. **Teach it your die.** Throw, *Capture die*, check the label, *Save label*. Repeat until every face has about 15 photos (the table turns red below 10), then press *Train*. It reports how many held-back photos it got right. After the first training it guesses the labels for you, so the rest goes quickly.

Then open **http://localhost:8181/** in Chromium once (not in kiosk mode) and
calibrate the screen with a bank card. That setting is saved in this browser.
After that, **http://localhost:8181/#kiosk** shows just the grid. To open it
full-screen: `chromium-browser --kiosk http://localhost:8181/#kiosk`

## Saving tile grids to Sanity

The Pi also serves the dice tiles page at **http://localhost:8181/tiles**
(`chance_rules_ratio.html` and `dice-tiles-design.js` from the folder above
this one, so copy those next to `dicecam/` on the Pi). There, **Save to
Sanity**, or **S** in full screen, saves the grid and the order its tiles
were filled in, and shows a QR code. The QR code links to
`http://<pi-name>.local:8181/tiles?replay=<id>`, which builds the grid again
in that order with square tiles, so a phone on the same Wi-Fi can open it.

The Sanity write token stays on the Pi, in `data/sanity.json`:

```json
{ "project_id": "uvy7nvrt", "dataset": "production", "token": "<write token>" }
```

Add `"share_base": "https://…/tiles"` to make the QR code point somewhere
else, such as a hosted copy of the page. The environment variables
`SANITY_PROJECT_ID`, `SANITY_DATASET` and `SANITY_TOKEN` override the file.
Saving needs the Pi to be online.

## Settings worth knowing

| Setting | Default | What it does |
|---|---|---|
| Tray inner side, mm | 127.3 | Size of the real tray, used to know how big a die should look |
| Die side, mm | 16 | Size of the real die (also sets the sticker size) |
| Still for, s | 0.8 | How long the die must be still before it's read |
| Min. confidence | 0.6 | Below this it says "Not sure about…" instead of guessing |
| Die corner | read from band sticker | Set to *random* to use a plain pip die |

**The button.** A push button with one leg on GPIO17 (physical pin 11) and the other on GND
empties the grid on `chance_rules.html`: the tiles swing out and each throw
then fills in the tile it lands on. (*New grid* or R fills it with random tiles again.) Set `"button_pin"`
in `data/config.json` to another GPIO number, or to `null` for no button, and restart.
`python3 button_test.py` checks the wiring on its own (stop the server first: only one
program can watch the pin).

Settings are saved in `data/config.json`, labelled photos in `data/samples/`,
and the trained model in `data/model.pkl`. Back up `data/` and you keep everything.

## If the camera moves

The tray is light and sits in a black platform, so the server can find it on its
own. Once a second it looks for the bright four-sided outline and puts the
corners on it. Tapping the corners tells it which corner is top-left, and gives
it somewhere to start. When you tap, the corners snap to the tray's outline
straight away.

If the camera is nudged or the lid is tilted, the corners follow the tray once
two looks in a row agree. The empty-tray photo still fits, because it's stored
squared up to the corners. After a move of more than 10 px it also refocuses.
The pages show *Camera moved: found the tray again* for a few seconds, and the
server log says `camera moved … px: tray corners followed it`.

If the tray can't be found for 2 seconds, it stops reading throws and says
*Can't see the tray*, with the reason. That happens when the lid is shut,
something is over the rim, or the tray is partly out of the picture. It carries
on when the tray is back in view, wherever the tray now is.

## When something's off

- **"Something is moving in the tray…" won't go away.** Something that isn't die-shaped differs from the empty-tray photo: a hand, something else in the tray, or the light has changed. Photograph the empty tray again, or press *Re-measure exposure* first.
- **"Not sure about white-3 (45%)".** Add more photos of that face and train again.
- **"Can't tell which corner…".** Glare on the sticker. Soften or move the light, or use matte sticker paper.
- **Picture looks soft.** The camera focuses on the tray when it starts and each time you tap the corners, then holds that focus. Tap the corners again to refocus, or set `"lens_position"` in `data/config.json` to fix the focus by hand (dioptres: 100 ÷ distance in cm, e.g. 3.5 for 29 cm) and restart. The server log says where it focused.
- **"Can't see the tray".** The light tray's outline isn't in view: the lid is shut, something is over the rim, the tray is partly out of the picture, or something else light lies next to it on the platform. The message says which. Clear the view, or move the camera so the whole tray shows.
- **Wrong cell.** Redo the corners. Make sure the corner you tap first is the one that matches row 1, column 1.
