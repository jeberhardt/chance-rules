// Copyright 2026 Stephen (sspboyd). See LICENSE.md.

// handoff_generator
//
// Writes handoff/test_values.json and handoff/reference/*.svg from the
// sketch's own code. Run it with tools/make_handoff_data.sh, which puts this
// tab next to copies of the sketch's tabs with their settings(), setup(),
// draw(), keyPressed() and mousePressed() renamed.

import processing.svg.*;

String OUT = "@OUT@";

int fake_clock;  // stands in for millis(), so every frame is repeatable

// The fixed 3x3 scene. Cell number = row * 3 + column.
int[] SCENE_TURNS = {0, 1, 2, 3, 0, 2, 1, 3, 2};
int[] SCENE_BANDS = {6, 3, 5, 1, 4, 6, 2, 5, 3};
int[] SCENE_DELAYS = {0, 100, 200, 300, 400, 500, 600, 700, 800};
int[] SCENE_CLICKS = {0, 4, 8};  // cells clicked at CLICK_1
int[] CLICK_1_TURNS = {2, 0, 3};
int[] CLICK_1_BANDS = {5, 6, 2};
int CLICK_1 = 5000;
int CLICK_2 = 5300;  // cell 4 is clicked again
int CLICK_2_TURNS = 1;
int CLICK_2_BANDS = 5;


public int millis() {
    return fake_clock;
}


void settings() {
    size(600, 600);
    pixelDensity(1);
}


void setup() {
    write_values();
    write_tiles();
    write_scene();
    exit();
}


void draw() {
}


// ---------------------------------------------------------------------------
// JSON
// ---------------------------------------------------------------------------

String list(float[] values) {
    return "[" + join(str(values), ", ") + "]";
}


String list(int[] values) {
    return "[" + join(str(values), ", ") + "]";
}


// Joins lines into a JSON array, one item per line.
String block(StringList items) {
    return "[\n    " + items.join(",\n    ") + "\n  ]";
}


void write_values() {
    StringList parts = new StringList();

    parts.append("\"about\": \"Generated from the dice_tiles sketch. Sizes"
        + " are fractions of the tile, angles are radians, times are ms."
        + " See SPEC.md.\"");
    parts.append("\"tolerance\": {\"sizes\": 0.00001, \"angles\": 0.0001,"
        + " \"times\": 0.001, \"grids_and_counts\": 0}");
    parts.append("\"constants\": {\"MAX_BANDS\": " + MAX_BANDS
        + ", \"OPR\": " + OPR + ", \"SPIN_MS\": " + SPIN_MS
        + ", \"STAGGER_MS\": " + STAGGER_MS
        + ", \"MAX_DELAY_MS\": " + MAX_DELAY_MS
        + ", \"BACKGROUND_COLOUR\": \"#" + hex(BACKGROUND_COLOUR, 6)
        + "\", \"BAND_COLOUR\": \"#" + hex(BAND_COLOUR, 6)
        + "\", \"GOLD_LEAF_DARK\": \"#" + hex(GOLD_LEAF_DARK, 6)
        + "\", \"GOLD_LEAF_LIGHT\": \"#" + hex(GOLD_LEAF_LIGHT, 6) + "\"}");

    StringList items = new StringList();
    for (int k = 0; k <= 2 * MAX_BANDS; k++) {
        items.append(str(scaling_fact(k)));
    }
    parts.append("\"levels_0_to_12\": [" + items.join(", ") + "]");

    items = new StringList();
    for (int gap = 1; gap <= MAX_BANDS; gap++) {
        float start = level_radius(2*gap - 1, 1);
        float end = level_radius(2*gap, 1);
        int count = gold_circle_count(gap);
        float diameter = gold_circle_diameter(end - start, (start + end) / 2,
                                              count);
        float[] angles = new float[count];
        for (int circle = 0; circle < count; circle++) {
            angles[circle] = gold_circle_angle(circle, count);
        }
        int n = round(log(diameter / (end - start)) / log(i_OPR));
        items.append("{\"gap\": " + gap + ", \"circles\": " + count
            + ", \"middle\": " + (start + end) / 2
            + ", \"diameter\": " + diameter + ", \"N\": " + n
            + ", \"angles\": " + list(angles) + "}");
    }
    parts.append("\"gold_circles\": " + block(items));

    items = new StringList();
    for (int bands = 1; bands <= MAX_BANDS; bands++) {
        float[] delays = new float[bands];
        for (int band = 1; band <= bands; band++) {
            delays[band - 1] = band_delay(band, bands);
        }
        items.append("{\"bands\": " + bands
            + ", \"swing_duration\": " + swing_duration(bands)
            + ", \"band_delays\": " + list(delays) + "}");
    }
    parts.append("\"timing\": " + block(items));

    items = new StringList();
    int[] times = {0, 50, 150, 400, 700, 800, 900};
    int[] counts = {1, 3, 6};
    for (int bands : counts) {
        for (int time : times) {
            items.append("{\"bands\": " + bands + ", \"elapsed\": " + time
                + ", \"angles\": " + list(arriving_angles(time, bands))
                + "}");
        }
    }
    parts.append("\"arriving\": " + block(items));

    items = new StringList();
    int[] at_click = {100, 350, 5000};  // the first two are mid-arrival
    for (int click : at_click) {
        for (int bands : counts) {
            for (int time : times) {
                items.append("{\"bands\": " + bands
                    + ", \"elapsed_at_click\": " + click
                    + ", \"elapsed\": " + time + ", \"angles\": "
                    + list(leaving_angles(time, click, bands)) + "}");
            }
        }
    }
    parts.append("\"leaving\": " + block(items));

    items = new StringList();
    int[][] canvases = {{1350, 1350, 6}, {1080, 1920, 5}, {1000, 700, 7},
                        {600, 600, 3}, {800, 600, 1}};
    for (int[] canvas : canvases) {
        width = canvas[0];
        height = canvas[1];
        GRID = canvas[2];
        new_grid();
        items.append("{\"width\": " + width + ", \"height\": " + height
            + ", \"columns\": " + GRID + ", \"tile_size\": " + tile_size
            + ", \"rows\": " + rows + ", \"offset_x\": " + offset_x
            + ", \"offset_y\": " + offset_y + "}");
    }
    width = 600;
    height = 600;
    parts.append("\"grids\": " + block(items));

    parts.append("\"scene\": {\"canvas\": 600, \"columns\": 3, \"gold\": \"#"
        + hex(scene_gold(), 6) + "\",\n    \"turns\": " + list(SCENE_TURNS)
        + ",\n    \"bands\": " + list(SCENE_BANDS)
        + ",\n    \"delays\": " + list(SCENE_DELAYS)
        + ",\n    \"click_1\": {\"time\": " + CLICK_1 + ", \"cells\": "
        + list(SCENE_CLICKS) + ", \"new_turns\": " + list(CLICK_1_TURNS)
        + ", \"new_bands\": " + list(CLICK_1_BANDS)
        + "},\n    \"click_2\": {\"time\": " + CLICK_2
        + ", \"cells\": [4], \"new_turns\": [" + CLICK_2_TURNS
        + "], \"new_bands\": [" + CLICK_2_BANDS
        + "]},\n    \"frames\": {\"scene_load\": 900, \"scene_settled\":"
        + " 4000, \"scene_swap\": 5250, \"scene_second_click\": 5400}}");

    String[] lines = {"{\n  " + parts.join(",\n  ") + "\n}"};
    saveStrings(OUT + "/test_values.json", lines);
}


// ---------------------------------------------------------------------------
// Reference images
// ---------------------------------------------------------------------------

color scene_gold() {
    return lerpColor(GOLD_LEAF_DARK, GOLD_LEAF_LIGHT, 0.5);
}


void begin_svg(String name, int w, int h) {
    beginRecord(createGraphics(w, h, SVG,
                               OUT + "/reference/" + name + ".svg"));
}


void write_tiles() {
    tile_size = 600;
    for (int bands = 1; bands <= MAX_BANDS; bands++) {
        begin_svg("tile_" + bands, 600, 600);
        background_rect(600, 600);
        draw_tile_in_cell(0, 0, 0, bands, scene_gold(), new float[bands]);
        endRecord();
    }

    begin_svg("alignment", 600, 1200);
    background_rect(600, 1200);
    draw_tile_in_cell(0, 0, 0, 4, scene_gold(), new float[4]);
    draw_tile_in_cell(0, 600, 2, 4, scene_gold(), new float[4]);
    endRecord();
}


void background_rect(int w, int h) {
    noStroke();
    fill(BACKGROUND_COLOUR);
    rect(0, 0, w, h);
}


void write_scene() {
    fake_clock = 0;
    GRID = 3;
    new_grid();
    for (int cell = 0; cell < 9; cell++) {
        set_tile(cell, SCENE_TURNS[cell], SCENE_BANDS[cell]);
        tile_delays[cell] = SCENE_DELAYS[cell];
    }
    frame_at(900, "scene_load");
    frame_at(4000, "scene_settled");

    fake_clock = CLICK_1;
    for (int i = 0; i < SCENE_CLICKS.length; i++) {
        swap_tile(SCENE_CLICKS[i], CLICK_1);
        set_tile(SCENE_CLICKS[i], CLICK_1_TURNS[i], CLICK_1_BANDS[i]);
    }
    frame_at(5250, "scene_swap");

    fake_clock = CLICK_2;
    swap_tile(4, CLICK_2);
    set_tile(4, CLICK_2_TURNS, CLICK_2_BANDS);
    frame_at(5400, "scene_second_click");
}


void set_tile(int cell, int turns, int bands) {
    tile_turns[cell] = turns;
    tile_bands[cell] = bands;
    tile_golds[cell] = scene_gold();
}


void frame_at(int time, String name) {
    fake_clock = time;
    begin_svg(name, 600, 600);
    sketch_draw();
    endRecord();
}
