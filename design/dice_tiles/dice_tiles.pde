// Copyright 2026 Stephen (sspboyd). See LICENSE.md.

// dice_tiles
//
// Fills the canvas with a grid of square tiles. Each tile has up to six
// white bands curving out from one corner, with sizes set by a ratio (OPR),
// plus imitation gold leaf accents in the gaps between them. Every
// tile gets a random rotation and a random number of bands, and each new
// grid swings into place tile by tile.
//
// Keys:  r          new grid
//        s          save a PNG to the output/ folder
//        UP / DOWN  one more / one fewer column (also makes a new grid)
// Mouse: click a cell to give just that tile new random values
//
// Coding style follows Python's PEP 8 where Java allows it: snake_case for
// variables and our own functions, UPPER_CASE for settings, 4-space indents
// and lines of at most 79 characters. Processing's own functions (draw(),
// keyPressed(), noStroke() ...) keep their camelCase names.
//
// Tabs:  dice_tiles  the window, the grid, keys and mouse (this file)
//        design      sizes, colours and timing, with no drawing
//        render      drawing tiles with Processing

import java.awt.Graphics2D;
import java.awt.GraphicsDevice;
import java.awt.GraphicsEnvironment;
import java.awt.RenderingHints;
import java.text.SimpleDateFormat;
import java.util.Date;


// ---------------------------------------------------------------------------
// Settings
// ---------------------------------------------------------------------------

// Number of tile columns; rows are worked out to fill the height.
int GRID = 6;


// ---------------------------------------------------------------------------
// State of the current grid
// ---------------------------------------------------------------------------

// Grid layout, worked out in new_grid().
int tile_size;  // width and height of one tile, in whole pixels
int rows;  // number of tile rows
int offset_x;  // where the grid starts, so it is centred on the canvas
int offset_y;

// Random values for each cell, picked once per grid in new_grid() rather
// than every frame, so a tile keeps its rotation, band count and gold while
// it animates. Cell number = row * GRID + column.
int[] tile_turns;  // quarter turns, 0 to 3
int[] tile_bands;  // bands shown, 1 to 6
color[] tile_golds;  // gold shade
float[] tile_delays;  // ms after the grid starts before the tile swings in

// The tile a cell showed before it was clicked. It swings out of the cell
// while the new tile swings in, and is forgotten once the swap finishes.
boolean[] has_old_tile;
int[] old_turns;
int[] old_bands;
color[] old_golds;
float[] old_elapsed;  // ms the old tile had been swinging when clicked

int grid_start_time;  // millis() when the current grid's animation began
boolean save_when_done;  // true when s was pressed during the animation


// ---------------------------------------------------------------------------
// Processing set-up
// ---------------------------------------------------------------------------

void settings() {
    size(1350, 1350);
    pixelDensity(window_density());
    // smooth() must be in settings() when the sketch has a settings().
    smooth(2);
}


// Processing only, not part of the design.
// Pixel density for the window: 2 on a Retina screen, 1 on a standard
// one, for the screen the window opens on.
//
// Processing's displayDensity() can't be used here. For a window it returns
// 2 whenever *any* connected screen is Retina, so on a standard screen the
// sketch would draw at 2x and Processing would shrink each frame to fit by
// keeping every other pixel. That throws away the smooth edges and leaves
// the curves and gold circles stepped.
//
// The window opens on the screen chosen in Processing's Preferences ("Run
// sketches on display"), which sketchDisplay() reports, or on the main
// screen if none is chosen. Dragging the window to another screen after it
// opens doesn't change the density; re-run the sketch on that screen.
int window_density() {
    int screen_number = sketchDisplay();  // -1 when no screen was chosen
    if (screen_number > 0) {
        return displayDensity(screen_number);
    }

    GraphicsDevice main_screen = GraphicsEnvironment
        .getLocalGraphicsEnvironment().getDefaultScreenDevice();
    double scale = main_screen.getDefaultConfiguration()
        .getDefaultTransform().getScaleX();
    if (scale >= 2) {
        return 2;
    }
    return 1;
}


void setup() {
    new_grid();
}


// ---------------------------------------------------------------------------
// Building and drawing the grid
// ---------------------------------------------------------------------------

// Picks fresh random values for every cell and starts the load-in
// animation. draw() then runs every frame until all tiles have settled, and
// stops itself.
void new_grid() {
    // Square tiles with a whole-pixel size and offset, so every tile edge
    // lands exactly on a pixel boundary. If an edge falls part-way through a
    // pixel, the two tiles each half-cover that pixel and the background
    // shows through as a faint line where band meets band.
    // tile_size is rounded up and rows are added until the height is
    // covered, so the grid always fills the canvas edge to edge. The overhang
    // (a few pixels at the sides, up to part of a tile at the top and bottom)
    // is split evenly and cropped off.
    tile_size = ceil(width / (float) GRID);
    rows = ceil(height / (float) tile_size);
    offset_x = (width - tile_size * GRID) / 2;
    offset_y = (height - tile_size * rows) / 2;

    int cell_count = rows * GRID;
    tile_turns = new int[cell_count];
    tile_bands = new int[cell_count];
    tile_golds = new color[cell_count];
    tile_delays = new float[cell_count];

    has_old_tile = new boolean[cell_count];  // all false: nothing to swap
    old_turns = new int[cell_count];
    old_bands = new int[cell_count];
    old_golds = new color[cell_count];
    old_elapsed = new float[cell_count];

    for (int cell = 0; cell < cell_count; cell++) {
        randomise_tile(cell);
        tile_delays[cell] = random(MAX_DELAY_MS);
    }

    grid_start_time = millis();
    loop();  // start calling draw() every frame
}


// Gives one cell a new random rotation, gold shade and band count.
void randomise_tile(int cell) {
    tile_turns[cell] = int(random(4));  // 0, 1, 2 or 3 quarter turns
    tile_golds[cell] = lerpColor(GOLD_LEAF_DARK, GOLD_LEAF_LIGHT,
                                 random(1));
    tile_bands[cell] = int(random(1, MAX_BANDS + 1));  // 1 to 6 bands
}


// Draws the whole grid, with each tile at its current point in the load-in
// animation.
void draw() {
    // Processing only, not part of the design.
    // Stop Java2D nudging stroke positions to the pixel grid ("stroke
    // normalisation"). Otherwise the stroked bands end about half a pixel
    // short of the tile edge, leaving a faint line where they meet a
    // neighbouring tile's band.
    Graphics2D java2d = (Graphics2D) g.getNative();
    java2d.setRenderingHint(RenderingHints.KEY_STROKE_CONTROL,
                            RenderingHints.VALUE_STROKE_PURE);

    background(BACKGROUND_COLOUR);

    float time_since_start = millis() - grid_start_time;
    boolean all_tiles_settled = true;

    for (int row = 0; row < rows; row++) {
        for (int column = 0; column < GRID; column++) {
            int cell = row * GRID + column;

            // How long ago this tile started swinging, in ms. Negative
            // until its delay is over.
            float elapsed = time_since_start - tile_delays[cell];

            if (elapsed >= swing_duration(old_bands[cell])) {
                has_old_tile[cell] = false;  // the old tile has left
            }
            boolean swinging = elapsed < swing_duration(tile_bands[cell])
                               || has_old_tile[cell];
            if (swinging) {
                all_tiles_settled = false;
            }
            if (elapsed <= 0 && !has_old_tile[cell]) {
                continue;  // not started yet, so the cell stays empty
            }

            int cell_x = offset_x + column * tile_size;
            int cell_y = offset_y + row * tile_size;

            // While tiles are swinging, only draw the parts inside this
            // cell. Settled tiles are drawn without clipping, exactly as
            // before the animation existed.
            if (swinging) {
                clip(cell_x, cell_y, tile_size, tile_size);
            }

            // The old tile of a clicked cell keeps turning the same way
            // (counter-clockwise) until every band has left the cell.
            if (has_old_tile[cell]) {
                float[] old_angles = leaving_angles(elapsed,
                                                    old_elapsed[cell],
                                                    old_bands[cell]);
                draw_tile_in_cell(cell_x, cell_y, old_turns[cell],
                                  old_bands[cell], old_golds[cell],
                                  old_angles);
            }

            float[] new_angles = arriving_angles(elapsed, tile_bands[cell]);
            draw_tile_in_cell(cell_x, cell_y, tile_turns[cell],
                              tile_bands[cell], tile_golds[cell],
                              new_angles);

            if (swinging) {
                noClip();
            }
        }
    }

    if (all_tiles_settled) {
        noLoop();  // nothing moves until the next new grid
        if (save_when_done) {
            save_when_done = false;
            save_image();
        }
    }
}


// ---------------------------------------------------------------------------
// Keys and saving
// ---------------------------------------------------------------------------

// r: new grid with new random values, animated in
// s: save the image as a PNG in the sketch's output/ folder. Pressed during
//    the animation, the save waits until every tile has settled.
// UP / DOWN: columns +1 / -1 (minimum 1); this also makes a new animated
//    grid
void keyPressed() {
    if (key == 'r' || key == 'R') {
        new_grid();

    } else if (key == 's' || key == 'S') {
        boolean animating = isLooping();
        if (animating) {
            save_when_done = true;  // draw() saves once the animation ends
        } else {
            save_image();
        }

    } else if (key == CODED && keyCode == UP) {
        GRID++;
        new_grid();

    } else if (key == CODED && keyCode == DOWN) {
        if (GRID > 1) {
            GRID--;
            new_grid();
        }
    }
}


// Click a cell to give just that tile new random values. The new tile swings
// in straight away, the same way tiles do when a new grid starts, while the
// old tile keeps turning and swings out of the cell.
void mousePressed() {
    // Which cell was clicked. The grid covers the whole canvas, so the check
    // below is only a safeguard.
    int column = floor((mouseX - offset_x) / (float) tile_size);
    int row = floor((mouseY - offset_y) / (float) tile_size);

    boolean inside_grid = column >= 0 && column < GRID
                          && row >= 0 && row < rows;
    if (!inside_grid) {
        return;
    }

    int cell = row * GRID + column;
    swap_tile(cell, millis() - grid_start_time);
    loop();  // make sure draw() runs until the swap finishes
}


// Replaces the tile in a cell with a new random one, starting at
// start_time (ms after the grid started). The tile being replaced becomes
// the old tile and swings out as the new one swings in.
// Four things here are intended, not bugs:
// - Clicking again mid-swap drops the old tile at once. The tile that was
//   arriving becomes the old one.
// - The old and new tiles can overlap, as they may pivot on different
//   corners of the cell.
// - Clicking a cell twice at the same millisecond leaves no old tile, so the
//   cell goes blank and then the new tile arrives.
// - When the old and new tiles have the same turns, a faint line can show
//   where their first bands meet.
void swap_tile(int cell, float start_time) {
    // How far the current tile is into its own swing right now, so that one
    // clicked part-way through swinging in carries on from where it was.
    float elapsed = start_time - tile_delays[cell];

    // A tile that hasn't started swinging in isn't showing yet, so there
    // is nothing to swing out.
    has_old_tile[cell] = elapsed > 0;
    old_turns[cell] = tile_turns[cell];
    old_bands[cell] = tile_bands[cell];
    old_golds[cell] = tile_golds[cell];
    old_elapsed[cell] = elapsed;

    randomise_tile(cell);

    // Start the new tile's swing now: its delay becomes the time since the
    // grid started, so draw() sees its swing begin at 0.
    tile_delays[cell] = start_time;
}


// Saves the current frame, with a timestamp in the name so nothing is
// overwritten.
void save_image() {
    SimpleDateFormat stamp_format =
        new SimpleDateFormat("yyyyMMdd-HHmmss-SSS");
    String timestamp = stamp_format.format(new Date());

    String file_name = "output/dice_tiles-" + timestamp + ".png";

    save(file_name);
    println("Saved " + file_name);
}
