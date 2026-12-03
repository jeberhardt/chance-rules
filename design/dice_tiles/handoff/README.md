# dice_tiles handoff

By Stephen (sspboyd). dice_tiles is an animated tile design: a grid of square
tiles, each with one to six white bands curving out from a corner and gold
circles between them. This package describes it so that it can be rebuilt in
any language with any graphics library.

## Contents

| File | What it is |
|---|---|
| `handoff/FIRST_PROMPT.md` | A first prompt for a coding agent such as Claude Code |
| `handoff/dice_tiles_explainer.pdf` | Illustrated overview |
| `handoff/SPEC.md` | The design, independent of language. Build from this. |
| `handoff/test_values.json` | Expected numbers for checking a port |
| `handoff/reference/*.svg` | Expected images, as vector graphics |
| `design.pde` | Reference code: sizes, colours and timing. No drawing. |
| `render.pde` | Reference code: drawing a tile with Processing |
| `dice_tiles.pde` | Reference code: the grid, animation loop and input |
| `tools/` | Rebuilds the test values, images and PDF |

The `.pde` files are Processing 4 (Java). To run them, open `dice_tiles.pde`
in Processing from a folder named `dice_tiles`. You don't need Processing to
use the rest.

## Suggested order for a port

1. Sizes and gold circles (SPEC 3). Check `levels_0_to_12` and
   `gold_circles`.
2. Draw one still tile (SPEC 3 and 8). Compare with `tile_1.svg` to
   `tile_6.svg`.
3. Grid layout (SPEC 6). Check `grids`, then compare `scene_settled.svg`.
4. Animation (SPEC 7). Check `timing`, `arriving` and `leaving`, then compare
   `scene_load.svg`, `scene_swap.svg` and `scene_second_click.svg`.
5. Input (SPEC 9).

## Checking numbers

`test_values.json` gives a tolerance for each kind of value. The sketch uses
32-bit floats, so a port using 64-bit numbers differs slightly in the last
digits. Values under `grids`, and all counts, must match exactly. In
`gold_circles`, `middle` is the distance from the band corner to the circles'
centres.

The `scene` entry lists the tiles, delays and clicks behind the four scene
images, with the time of each frame. All times count from when the grid
started. Every tile, including the clicked-in ones, uses the one `gold` shade.
Set those values directly instead of using random ones.

The images show shapes and positions. Anti-aliasing will differ between
graphics libraries, so compare by eye or by geometry, not pixel by pixel.
Render them 600 pixels wide or a whole multiple of that: other sizes can show
faint lines between tiles that aren't in the design.

## Licence and credit

You're welcome to use and build on this, with credit: "Based on dice_tiles by
Stephen (sspboyd)". See `LICENSE.md`.
