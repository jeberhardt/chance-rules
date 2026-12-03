# Copyright 2026 Stephen (sspboyd). See LICENSE.md.
"""Builds handoff/dice_tiles_explainer.pdf.

Numbers come from handoff/test_values.json and pictures from
handoff/reference/, so run make_handoff_data.sh first if the design changes.
Needs Google Chrome. Standard library only.

    python3 tools/build_explainer.py "1 December 2026"
"""
import json
import pathlib
import subprocess
import sys
import tempfile

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
HANDOFF = pathlib.Path(__file__).resolve().parent.parent / "handoff"
REFERENCE = (HANDOFF / "reference").as_uri()
DATE = sys.argv[1]

DATA = json.loads((HANDOFF / "test_values.json").read_text())
C = DATA["constants"]
LEVELS = DATA["levels_0_to_12"]
GOLD = DATA["gold_circles"]
Q = 1 - LEVELS[1]


def pct(value, places=1):
    return f"{value * 100:.{places}f}%"


def picture(name, css="width:100%"):
    return f'<img src="{REFERENCE}/{name}.svg" style="{css}">'


def captioned(name, caption):
    return (f"<figure>{picture(name)}"
            f"<figcaption>{caption}</figcaption></figure>")


def level_figure():
    size, left, top = 430, 44, 10
    base = top + size
    parts = [
        f'<image href="{REFERENCE}/tile_6.svg" x="{left}" y="{top}" '
        f'width="{size}" height="{size}"/>']
    for k in range(1, 13):
        r = LEVELS[k] * size
        if k % 2 == 1:
            colour, text_y = "#e0563b", base + 14
        else:
            colour, text_y = "#4f86bd", base + 28
        parts.append(
            f'<line x1="{left + r:.2f}" y1="{base}" x2="{left + r:.2f}" '
            f'y2="{text_y - 9}" stroke="{colour}"/>'
            f'<text x="{left + r:.2f}" y="{text_y}" font-size="9.5" '
            f'text-anchor="middle" fill="{colour}">{k}</text>')
    parts.append(
        f'<circle cx="{left}" cy="{base}" r="4" fill="#e0563b"/>'
        f'<text x="{left - 8}" y="{base + 4}" font-size="10" '
        f'text-anchor="end">corner</text>'
        f'<text x="{left}" y="{base + 46}" font-size="10">Levels 1 to 12 '
        f'along the bottom edge. Odd: outer edge of a band. Even: outer edge '
        f'of a gap.</text>')
    return (f'<svg width="520" height="{size + 62}" '
            f'xmlns="http://www.w3.org/2000/svg">{"".join(parts)}</svg>')


def level_rows():
    rows = []
    for k, value in enumerate(LEVELS):
        if k == 0:
            marks = "band corner"
        elif k % 2 == 1:
            marks = f"outer edge of band {(k + 1) // 2}"
        else:
            marks = f"outer edge of gap {k // 2}"
        rows.append(f"<tr><td>{k}</td><td>{value:.4f}</td>"
                    f"<td>{marks}</td></tr>")
    return "".join(rows)


def gold_rows():
    rows = []
    for g in GOLD:
        n = g["gap"]
        band = LEVELS[2 * n - 1] - LEVELS[2 * n - 2]
        gap = LEVELS[2 * n] - LEVELS[2 * n - 1]
        rows.append(
            f"<tr><td>{n}</td><td>{pct(band)}</td><td>{pct(gap)}</td>"
            f"<td>{pct(g['middle'])}</td><td>{g['circles']}</td>"
            f"<td>{g['N']}</td><td>{pct(g['diameter'], 2)}</td></tr>")
    return "".join(rows)


def timing_rows():
    rows = []
    for t in DATA["timing"]:
        delays = ", ".join(f"{d:.0f}" for d in t["band_delays"])
        rows.append(f"<tr><td>{t['bands']}</td><td>{delays}</td>"
                    f"<td>{t['swing_duration']:.0f}</td></tr>")
    return "".join(rows)


def six_tiles():
    parts = []
    for n in range(1, 7):
        caption = f"{n} bands"
        if n == 1:
            caption = "1 band"
        parts.append(captioned(f"tile_{n}", caption))
    return "".join(parts)


FRAMES = DATA["scene"]["frames"]

HTML = f"""<!doctype html>
<html lang="en-GB"><head><meta charset="utf-8">
<title>dice_tiles — how the design works</title>
<style>
@page {{ size: Letter; margin: 16mm; }}
body {{ font: 10.5pt/1.42 "Helvetica Neue", Helvetica, Arial, sans-serif;
        color: #1d1d1f; margin: 0; }}
h1, h2 {{ font-family: Rockwell, "Roboto Slab", serif; font-weight: bold; }}
h1 {{ font-size: 24pt; margin: 0 0 1mm; }}
h2 {{ font-size: 13.5pt; margin: 6mm 0 2mm; break-after: avoid; }}
h3 {{ font-size: 10.5pt; margin: 4mm 0 1mm; break-after: avoid; }}
p, ul, ol {{ margin: 0 0 2.5mm; }}
.byline {{ font-family: Rockwell, "Roboto Slab", serif; font-size: 11pt;
           color: #555; margin: 0 0 4mm; }}
.break {{ break-before: page; margin-top: 0; }}
.grid {{ display: grid; gap: 4mm; margin: 3mm 0; }}
.three {{ grid-template-columns: repeat(3, 1fr); }}
.four {{ grid-template-columns: repeat(4, 1fr); }}
figure {{ margin: 0; break-inside: avoid; }}
figure img {{ display: block; }}
figcaption {{ font-size: 9pt; margin-top: 1mm; }}
table {{ border-collapse: collapse; width: 100%; font-size: 9pt;
         margin: 2mm 0 3mm; }}
th, td {{ border-bottom: 0.5pt solid #ccc; padding: 0.9mm 1.6mm;
          text-align: left; vertical-align: top; }}
th {{ background: #f2f2f2; }}
tr, .note, pre {{ break-inside: avoid; }}
pre {{ font: 8.8pt/1.4 Menlo, monospace; background: #f4f5f7;
       padding: 2mm 3mm; margin: 2mm 0 3mm; white-space: pre-wrap; }}
code {{ font: 9pt Menlo, monospace; }}
.note {{ background: #f6f3ea; border-left: 2.5pt solid #c8a22e;
         padding: 2mm 3mm; margin: 3mm 0; }}
.row {{ display: flex; gap: 8mm; align-items: flex-start; }}
</style></head><body>

<h1>dice_tiles — how the design works</h1>
<p class="byline">Stephen (sspboyd) · {DATE}</p>

<p>dice_tiles is an animated tile design. A grid of square tiles fills a
canvas. Each tile has one to six white bands curving out from one corner, with
gold circles in the gaps, on Prussian blue. Each tile is turned and filled at
random. New tiles swing into place band by band, and clicking a tile replaces
it.</p>

<div class="note"><b>If you are a developer or coding agent new to this
project:</b> this document is the overview. Build from
<code>handoff/SPEC.md</code>, the full specification. Check your numbers
against <code>handoff/test_values.json</code> and your pictures against
<code>handoff/reference/*.svg</code>. If documents disagree, the order of
authority is: the code (<code>design.pde</code>, <code>render.pde</code>,
<code>dice_tiles.pde</code>), then SPEC.md, then this PDF. The code is
Processing 4 (Java), but nothing in the design needs Processing.</div>

<div class="grid three">{six_tiles()}</div>
<p>The six tiles, unturned: the band corner is at the bottom left. Gold is
shown in the middle shade.</p>
<p>Please credit: <b>Based on dice_tiles by Stephen (sspboyd)</b>. See
<code>LICENSE.md</code>. This document is licensed under CC BY 4.0.</p>

<h2 class="break">1. The whole design in one page</h2>
<ol>
<li><b>Grid.</b> Canvas size and column count give a whole-pixel tile size,
row count and offsets. The grid covers the canvas and the overhang is
cropped.</li>
<li><b>Random values.</b> Each tile gets turns (0 to 3 clockwise quarter
turns), bands (1 to 6), one gold shade and, on a new grid, a start delay (0 to
{C['MAX_DELAY_MS']} ms).</li>
<li><b>Sizes.</b> One number, OPR = {C['OPR']}, sets every band, gap and gold
circle.</li>
<li><b>Time.</b> Each cell's elapsed time gives every band an angle about the
band corner. At rest all angles are 0.</li>
<li><b>Drawing.</b> Fill the background, then draw each tile's bands and then
its gold. Clip to the cell only while it is moving.</li>
<li><b>Input.</b> New grid, more or fewer columns, swap one tile, save.</li>
</ol>

<h3>Conventions</h3>
<p>x runs right and y runs <b>down</b>. Positive angles are <b>clockwise</b>
on screen. Bands and gaps count from 1 at the band corner. With 0, 1, 2 or 3
turns the band corner is bottom-left, top-left, top-right or bottom-right. At
rest and unturned, a band runs from -pi/2 (straight up) to 0 (straight
right).</p>

<h3>Constants</h3>
<table><tr><th>Name</th><th>Value</th><th>Meaning</th></tr>
<tr><td>OPR</td><td>{C['OPR']}</td><td>The ratio behind every size</td></tr>
<tr><td>i_OPR</td><td>1 / OPR</td><td>About {1 / C['OPR']:.4f}</td></tr>
<tr><td>MAX_BANDS</td><td>{C['MAX_BANDS']}</td><td>Most bands in a
tile</td></tr>
<tr><td>SPIN_MS</td><td>{C['SPIN_MS']}</td><td>Time one band takes to swing in
or out</td></tr>
<tr><td>STAGGER_MS</td><td>{C['STAGGER_MS']}</td><td>Average time between one
band starting and the next</td></tr>
<tr><td>MAX_DELAY_MS</td><td>{C['MAX_DELAY_MS']}</td><td>Longest start delay
on a new grid</td></tr>
<tr><td>BACKGROUND_COLOUR</td><td>{C['BACKGROUND_COLOUR']}</td>
<td>Prussian blue</td></tr>
<tr><td>BAND_COLOUR</td><td>{C['BAND_COLOUR']}</td><td>White</td></tr>
<tr><td>GOLD_LEAF_DARK / LIGHT</td><td>{C['GOLD_LEAF_DARK']} /
{C['GOLD_LEAF_LIGHT']}</td><td>Ends of the gold range</td></tr></table>

<h3>Files</h3>
<table><tr><th>File</th><th>What it holds</th></tr>
<tr><td><code>design.pde</code></td><td>Sizes, colours and timing. No drawing.
Port this first.</td></tr>
<tr><td><code>render.pde</code></td><td>Draws one tile.</td></tr>
<tr><td><code>dice_tiles.pde</code></td><td>Grid, state, animation loop and
input.</td></tr>
<tr><td><code>handoff/SPEC.md</code></td><td>The design, independent of
language.</td></tr>
<tr><td><code>handoff/test_values.json</code></td><td>Expected numbers, with
tolerances.</td></tr>
<tr><td><code>handoff/reference/</code></td><td>Expected pictures.</td></tr>
</table>

<h2 class="break">2. Sizes</h2>
<p>A <b>level</b> is a distance from the band corner, as a fraction of the
tile's width. Each level keeps {pct(Q)} of the distance left to the tile's
edge, so levels approach 1 without reaching it.</p>
<pre>level(k)  = 1 - i_OPR ^ (k * i_OPR)
          = 1 - q ^ k           where q = OPR ^ (-1 / OPR) = {Q:.4f}

band n    from level(2n - 2) to level(2n - 1)
gap n     from level(2n - 1) to level(2n)</pre>
<p>Each gap is {Q:.3f} times the width of the band inside it, and each band is
{Q * Q:.3f} times the width of the band before it. A tile with b bands shows
bands 1 to b, with gold in gaps 1 to b.</p>
{level_figure()}

<h2 class="break">3. Why OPR is {C['OPR']}</h2>
<div class="row"><div>{picture("alignment", "width:44mm;display:block")}</div>
<div><p>Neighbouring tiles can have their band corners at opposite ends of the
edge they share. A distance d from one end is 1 - d from the other, so band 2
meets band 2 when its two edges add up to the whole edge:</p>
<pre>(1 - q^2) + (1 - q^3) = 1
q^2 + q^3 = 1
with q = 1 / rho:   rho^3 = rho + 1</pre>
<p>The one real solution is the <b>plastic ratio</b>, given by Cardano's
formula:</p>
<pre>rho = cbrt((9 + sqrt(69)) / 18)
    + cbrt((9 - sqrt(69)) / 18)
    = 1.324718...</pre>
<p>OPR is the smaller of the two numbers for which
<code>OPR ^ (1 / OPR) = rho</code>, rounded to {C['OPR']}. Band 2 then
runs from {pct(LEVELS[2])} to {pct(LEVELS[3])} of the edge, centred on 50%.
Both tiles need at least two bands. <b>Changing OPR breaks this
alignment.</b></p></div></div>

<h2>4. Levels and gold circles</h2>
<table><tr><th>Level k</th><th>Distance (fraction of tile)</th>
<th>Marks</th></tr>{level_rows()}</table>

<h3 class="break">Gold circles in gap n</h3>
<pre>width    = level(2n) - level(2n - 1)
middle   = (level(2n - 1) + level(2n)) / 2
count    = 7 - n
angle(i) = -pi/2 + (i + 0.5) * (pi/2) / count       i = 0 to count - 1
centre   = (middle * cos(angle), middle * sin(angle))

spacing  = 2 * middle * sin((pi/2) / count / 2)
diameter = width * i_OPR
while diameter &gt;= spacing and i_OPR &lt; 1:
    diameter = diameter * i_OPR</pre>
<p>So the diameter is width * i_OPR ^ N, with N the smallest whole number from
1 up that stops the circles touching.</p>
<table><tr><th>n</th><th>Band width</th><th>Gap width</th>
<th>Circle radius from corner</th><th>Circles</th><th>N</th>
<th>Diameter</th></tr>{gold_rows()}</table>

<h2>5. Grid</h2>
<pre>tile_size = ceil(W / columns)
rows      = ceil(H / tile_size)
offset_x  = trunc((W - tile_size * columns) / 2)    towards zero
offset_y  = trunc((H - tile_size * rows) / 2)       towards zero</pre>
<p>Tile size and offsets are whole pixels so that no seam shows between
tiles.</p>

<h2 class="break">6. Animation</h2>
<p>Everything follows from <code>elapsed</code>: the time since the grid
started, minus the tile's delay. Band 1 moves first. The gold in gap n moves
with band n.</p>
<pre>ease_out(p)    = 1 - (1 - p)^3
smooth_step(t) = t * t * (3 - 2t)

delay(n)    = (b - 1) * STAGGER_MS * smooth_step((n - 1) / (b - 1))
              0 when b = 1
progress(n) = clamp((elapsed - delay(n)) / SPIN_MS, 0, 1)

arriving angle = (pi/2) * (1 - ease_out(progress(n)))

leaving, after a click:
  start = arriving angle at (elapsed_at_click + min(elapsed, delay(n)))
  angle = start + (-pi/2 - start) * ease_out(progress(n))</pre>
<p>Bands arrive by turning counter-clockwise from +pi/2 to 0 about the band
corner, and leave by turning on to &#8209;pi/2.</p>
<table><tr><th>Bands</th><th>Start of each band (ms)</th>
<th>Whole swing (ms)</th></tr>{timing_rows()}</table>
<div class="grid four">
{captioned("scene_load", f"Loading, {FRAMES['scene_load']} ms")}
{captioned("scene_settled", f"Settled, {FRAMES['scene_settled']} ms")}
{captioned("scene_swap", f"Three tiles swapping, {FRAMES['scene_swap']} ms")}
{captioned("scene_second_click", f"Centre clicked again, {FRAMES['scene_second_click']} ms")}
</div>

<h2 class="break">7. Drawing and input</h2>
<h3>Drawing order</h3>
<ol><li>Fill the canvas with the background.</li>
<li>For each cell, row by row: clip to it only if it is swinging. Draw the old
tile, if any, then the new tile over it.</li>
<li>For each tile: all bands first, then all gold.</li></ol>
<h3>Input</h3>
<table><tr><th>Action</th><th>In the sketch</th><th>Effect</th></tr>
<tr><td>New grid</td><td>r</td><td>All new tiles, animated in. Tiles and
swaps in progress are dropped.</td></tr>
<tr><td>Columns</td><td>UP / DOWN</td><td>One more or fewer, then a new grid. DOWN
at one column does nothing.</td></tr>
<tr><td>Swap</td><td>Click</td><td>The old tile leaves while a new one
arrives, with no delay.</td></tr>
<tr><td>Save</td><td>s</td><td>Save the image, once everything has
settled. A new grid doesn't cancel a waiting save.</td></tr></table>

<div class="note"><b>Intended behaviour. Don't “fix” these.</b>
<ul><li>Clicking a cell again mid-swap drops the tile on its way out at once.
The tile that was arriving becomes the one leaving.</li>
<li>Old and new tiles may overlap mid-swap, because they can pivot on
different corners of the cell.</li>
<li>Clicking a cell twice at the same instant blanks it, and then the newest
tile arrives.</li>
<li>When old and new tiles have the same turns, a faint line can show between
their first bands during a swap.</li></ul></div>

<h3>Easy mistakes when porting</h3>
<ul>
<li>Painting the gaps. They are the background, and the old tile shows through
them during a swap.</li>
<li>Outlining shapes, which leaves seams. Band ends are flat.</li>
<li>Rounding grid offsets with floor. They use truncation towards
zero.</li>
<li>Clipping settled tiles, or not clipping moving ones.</li>
<li>Rotating a swing about the tile's centre. Turns use the centre; swings use
the band corner.</li>
<li>Mixing up y-up and y-down angle directions.</li>
<li>Using the new tile's band count for the old tile's timing.</li>
<li>Giving a swapped tile a random delay. It starts at once.</li>
<li>Using different clocks for frames and clicks.</li>
<li>Using one time-step per frame. Angles depend only on elapsed time.</li>
</ul>

<h3>What is free to choose</h3>
<p>Canvas size, what happens on resize, default columns, controls, image format, random generator,
clock, frame rate and how shapes are drawn. Everything else must match.</p>

<h3>Suggested order</h3>
<p>Sizes and gold circles, one still tile, grid, animation, then input. Check
each against <code>test_values.json</code> and the reference pictures before
moving on. Use <code>handoff/FIRST_PROMPT.md</code> to start a coding agent.
</p>
</body></html>
"""


def main():
    with tempfile.TemporaryDirectory() as folder:
        page = pathlib.Path(folder) / "explainer.html"
        page.write_text(HTML)
        subprocess.run(
            [CHROME, "--headless=new", "--disable-gpu",
             "--no-pdf-header-footer", f"--user-data-dir={folder}/profile",
             "--allow-file-access-from-files",
             f"--print-to-pdf={HANDOFF}/dice_tiles_explainer.pdf",
             page.as_uri()],
            check=True, capture_output=True)


main()
