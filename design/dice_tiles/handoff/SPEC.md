# dice_tiles specification

By Stephen (sspboyd). Licensed under CC BY 4.0; see `LICENSE.md`.

If this document and the code disagree, the code (`design.pde`, `render.pde`,
`dice_tiles.pde`) is right.

## 1. Terms and coordinates

- **Canvas:** x runs right, y runs **down**. Positive angles turn
  **clockwise** as seen on screen. Angles are in radians.
- **Cell:** a square place in the grid. **Tile:** what is shown in a cell.
- **s:** width and height of a tile.
- **Band corner:** the tile corner all its bands curve out from. With no
  turns it is the **bottom-left** corner.
- **Band:** a white quarter-ring. **Gap:** the space just outside a band.
  Bands and gaps are numbered from 1, starting at the band corner.
- **Turns:** clockwise quarter turns of the whole tile about the cell's
  centre. 0, 1, 2, 3 put the band corner at bottom-left, top-left, top-right,
  bottom-right.

In sections 3 and 7, positions are measured from the band corner, before any
turns. The tile then covers x from 0 to s and y from -s to 0.

## 2. Constants

| Name | Value | Meaning |
|---|---|---|
| MAX_BANDS | 6 | Most bands in a tile |
| OPR | 1.54344 | The ratio behind every size |
| i_OPR | 1 / OPR | |
| SPIN_MS | 700 | Time one band takes to swing in or out |
| STAGGER_MS | 40 | Average time between one band starting and the next |
| MAX_DELAY_MS | 1500 | Longest wait before a tile starts, on a new grid |
| BACKGROUND_COLOUR | #003153 | Prussian blue |
| BAND_COLOUR | #FFFFFF | White |
| GOLD_LEAF_DARK | #C8A22E | One end of the gold range |
| GOLD_LEAF_LIGHT | #E0BC45 | The other end |

## 3. Geometry of a tile

### Levels

    level(k) = 1 - i_OPR ^ (k * i_OPR)        fraction of s
    radius(k) = s * level(k)

level(0) is 0. Levels approach 1 but never reach it.

### Bands

Band n is the quarter-ring between radius(2n - 2) and radius(2n - 1), centred
on the band corner, from angle -pi/2 (straight up, the tile's left edge) to 0
(straight right, its bottom edge). Band 1 starts at radius 0, so it is a
filled quarter-disc. The ends are flat, on the tile's edges.

A tile with b bands shows bands 1 to b.

### Gaps and gold circles

Gap n runs from radius(2n - 1) to radius(2n). A tile with b bands has gold in
gaps 1 to b, so even a one-band tile has gold.

    width  = radius(2n) - radius(2n - 1)
    middle = (radius(2n - 1) + radius(2n)) / 2
    count  = MAX_BANDS + 1 - n                6 in gap 1, down to 1 in gap 6

    for i = 0 to count - 1:
        angle = -pi/2 + (i + 0.5) * (pi/2) / count
        centre = (middle * cos(angle), middle * sin(angle))

Diameter: the width times i_OPR^N, where N is the smallest whole number, from
1 up, that keeps the circles from touching:

    spacing  = 2 * middle * sin((pi/2) / count / 2)
    diameter = width * i_OPR
    while diameter >= spacing and i_OPR < 1:
        diameter = diameter * i_OPR

With this OPR, N is 2 in gap 1 and 1 in the others. The i_OPR check only stops
the loop running forever if OPR is changed to 1 or less.

## 4. Why OPR is 1.54344

Let q = i_OPR ^ i_OPR = OPR^(-1/OPR). Then level(k) = 1 - q^k.

Neighbouring tiles can have their band corners at opposite ends of the edge
they share. A distance d from one end is 1 - d from the other, so band 2 meets
band 2 when its two edges add up to the whole edge:

    (1 - q^2) + (1 - q^3) = 1,  so  q^2 + q^3 = 1

With q = 1/rho this is rho^3 = rho + 1. Its one real solution is the plastic
ratio:

    rho = cbrt((9 + sqrt(69)) / 18) + cbrt((9 - sqrt(69)) / 18) = 1.324718...

Two numbers satisfy x^(1/x) = rho: about 1.543443 and about 6.835. They give
the same levels but different gold. OPR is the smaller one. The design uses
1.54344, so band 2 is centred on the tile's edge to within rounding:
level(2) + level(3) = 0.999998 (see `reference/alignment.svg`). Changing OPR
breaks this alignment.

## 5. Random values

Each tile gets these when it is created. All are independent and uniform.
Continuous ranges include their lower end but not their upper end.

| Value | Range |
|---|---|
| turns | 0, 1, 2 or 3 |
| bands | 1, 2, 3, 4, 5 or 6 |
| gold | t from 0 to 1; mix GOLD_LEAF_DARK to GOLD_LEAF_LIGHT by t, per RGB channel |
| delay | 0 to MAX_DELAY_MS; new grid only (a clicked tile starts at once) |

All the gold in a tile is one shade. Round each mixed channel to the nearest
whole number, halves up. Values stay fixed for the tile's life.

## 6. Grid layout

Columns are chosen (6 by default, minimum 1). For a canvas W by H:

    tile_size = ceil(W / columns)
    rows      = ceil(H / tile_size)
    offset_x  = trunc((W - tile_size * columns) / 2)
    offset_y  = trunc((H - tile_size * rows) / 2)

trunc rounds **towards zero** (offsets are zero or negative). In JavaScript,
`Math.trunc(-0.5)` gives -0, which some strict tests treat as different
from 0. The cell at
(row, column) has its top-left at
(offset_x + column * tile_size, offset_y + row * tile_size). The grid covers
the canvas, and the overhang is cropped.

tile_size and the offsets are whole pixels on purpose: an edge part-way
through a pixel shows as a faint line between tiles. They are whole pixels of
the sketch's canvas, drawn at a whole-number screen scale (1 or 2). At a
fractional scale such as 1.25 or 1.5, whole canvas pixels don't land on screen
pixels, so faint lines may return. The sketch doesn't handle that case.

The sketch's window never changes size. What to do when a canvas is resized
is for the host to decide.

## 7. Animation

Everything depends on one number per cell, in ms (a leaving tile also needs
`elapsed_at_click`, below):

    elapsed = (time since the grid started) - (the tile's delay)

Use one clock for frames and for clicks. With two clocks, a frame can appear
to come before the click that started a swap.

### Easing

    ease_out(p)    = 1 - (1 - p)^3
    smooth_step(t) = t * t * (3 - 2t)

### When each band moves

In a tile with b bands:

    stagger_duration = (b - 1) * STAGGER_MS
    swing_duration   = SPIN_MS + stagger_duration
    delay(n)         = stagger_duration * smooth_step((n - 1) / (b - 1))
                       (0 when b = 1)
    progress(n)      = clamp((elapsed - delay(n)) / SPIN_MS, 0, 1)

Band 1 moves first. The gold in gap n moves with band n.

### Arriving

Band n is rotated about the band corner by

    arriving(elapsed, n) = (pi/2) * (1 - ease_out(progress(n)))

It starts a quarter turn clockwise, outside the cell, and turns
counter-clockwise to rest at 0.

### Leaving

When a tile is clicked it leaves, while its replacement arrives in the same
cell. `elapsed` is now the time since the click (the new tile's elapsed), and
`elapsed_at_click` is how far the old tile had got into its own arrival:

    wait  = min(elapsed, delay(n))
    start = arriving(elapsed_at_click + wait, n)
    angle = start + (-pi/2 - start) * ease_out(progress(n))

delay and progress use the **old** tile's band count. Each band carries on
arriving until its turn to leave, then turns counter-clockwise to -pi/2,
outside the cell.

### State of a cell

- The old tile is dropped when elapsed >= swing_duration(old bands).
- A cell is **swinging** while elapsed < swing_duration(new bands), or while
  it still has an old tile.
- If elapsed <= 0 and there is no old tile, the cell is empty (background).
- The grid is **settled** when no cell is swinging. Nothing needs redrawing
  after that until the next input.

## 8. Drawing

1. Fill the canvas with BACKGROUND_COLOUR.
2. For each cell, row by row:
   1. If it is swinging, clip to the cell. If not, don't clip.
   2. Draw the old tile, if there is one, then the new tile over it.
3. For each tile: move to the cell's centre, rotate by turns * pi/2, then move
   by (-s/2, +s/2) to the band corner.
   1. Draw each band, rotated about the band corner by its angle.
   2. Then draw each gap's gold, rotated by the same angle as its band.

To avoid faint seams:

- Never paint gaps. They are the background showing through. The old tile
  therefore shows through the new one's gaps during a swap.
- Don't outline shapes. The sketch draws band 1 as a filled quarter-disc and
  the others as thick arcs with flat (butt) ends. Filled rings work too.
- Turn off any snapping of strokes to whole pixels.
- On high-density screens, draw at the screen's real resolution.

## 9. Input

| Action | Sketch's control | Effect |
|---|---|---|
| New grid | `r` | New random tiles, all animated in. Tiles and swaps in progress are dropped; a waiting save is not (see Save). |
| Columns | UP / DOWN | One more or fewer, then a new grid. DOWN at one column does nothing. |
| Swap a tile | Click a cell | See below |
| Save | `s` | Save the image. If the grid hasn't settled, wait until it has. A new grid or swap started meanwhile extends the wait, and the saved image shows its result. |

A click acts when the button is pressed, not when it is released.

Clicked cell: column = floor((x - offset_x) / tile_size), row likewise with
y. The grid covers the canvas, so every point on the canvas is in a
cell.

Swapping, at time `now` since the grid started:

1. elapsed_at_click = now - the tile's delay.
2. If that is above 0, the current tile becomes the old tile. If not, it was
   never visible, so there is no old tile. Either way, any old tile the cell
   already had is dropped.
3. Give the cell new random turns, bands and gold.
4. Set the new tile's delay to `now`, so its elapsed starts at 0.

## 10. Intended behaviour

These are correct and part of the design. Don't treat them as bugs.

- **Clicking again mid-swap.** A cell remembers one old tile. Clicking a cell
  that is still swapping drops the tile on its way out at once, and the tile
  that was arriving becomes the old tile. See
  `reference/scene_second_click.svg` (the centre cell).
- **Overlapping tiles.** During a swap, the old and new tiles may pivot on
  different corners of the cell, so their bands can overlap. See
  `reference/scene_swap.svg`.
- **Clicking twice at the same instant.** If a cell is clicked twice at the
  same time value, the second click's elapsed_at_click is 0, so there is no
  old tile. Everything that was in the cell is dropped at once, the cell goes
  blank, and the newest tile arrives.
- **A faint line in some swaps.** When the old and new tiles have the same
  turns, their first bands can lie edge to edge while they move.
  Anti-aliasing may then show a thin line between them until the swap ends.
  See the centre cell of `reference/scene_swap.svg`.

## 11. What must match, and what is free

**Must match:** constants, geometry, colours, distributions, grid rules,
timing, drawing order, clipping, and the behaviour in sections 9 and 10.

**Free:** canvas size and what happens on resize, default column count, which controls trigger each
action, image format and file names, random number generator, clock, frame
rate, and how shapes are drawn.

## 12. Easy mistakes when porting

- Painting the gaps. They are the background, and the old tile shows through
  them during a swap.
- Outlining shapes, which leaves seams. Band ends are flat.
- Rounding grid offsets with floor. They use truncation towards zero.
- Clipping settled tiles, or not clipping moving ones.
- Swinging bands about the tile's centre. Turns use the cell's centre; swings
  use the band corner.
- Mixing up y-up and y-down angle directions.
- Using the new tile's band count for the old tile's timing.
- Giving a swapped tile a random delay. It starts at once.
- Using different clocks for frames and clicks.
- Moving by a fixed step per frame. Angles depend only on elapsed time.
