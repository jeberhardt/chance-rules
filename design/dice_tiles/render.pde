// Copyright 2026 Stephen (sspboyd). See LICENSE.md.

// render: drawing tiles with Processing
//
// Turns the numbers from design.pde into shapes.
//
// Only the bands are drawn; the gaps are the background showing through.
// This avoids painting one colour over another, which left fringes and
// seams.


// Draws one tile in the cell whose top-left corner is (cell_x, cell_y),
// turned its quarter turns about the cell's centre. band_angles holds each
// band's swing about the tile's band corner: 0 = resting in place, positive
// = clockwise. Band 1 is at index 0.
void draw_tile_in_cell(int cell_x, int cell_y, int turns, int num_bands,
                       color gold, float[] band_angles) {
    float half_tile = tile_size / 2.0;

    pushMatrix();

    // Move to the centre of the cell and turn the tile its quarter turns.
    translate(cell_x + half_tile, cell_y + half_tile);
    rotate(HALF_PI * turns);

    // The swing pivots on the band corner (the bottom-left corner before
    // the quarter turns above), so make that corner the origin.
    translate(-half_tile, half_tile);

    draw_tile(tile_size, num_bands, gold, band_angles);

    popMatrix();
}


// Draws one tile with its bottom-left corner at the origin. Each band, and
// the gold in the gap just outside it, is rotated about that corner by the
// band's angle in band_angles. All the gold is drawn after all the bands.
void draw_tile(float size, int num_bands, color gold,
               float[] band_angles) {
    for (int band = 1; band <= num_bands; band++) {
        pushMatrix();
        rotate(band_angles[band - 1]);
        draw_band(size, band);
        popMatrix();
    }

    for (int gap = 1; gap <= num_bands; gap++) {
        pushMatrix();
        rotate(band_angles[gap - 1]);
        draw_gold_circles(size, gap, gold);
        popMatrix();
    }
}


// One curved band. arc() draws only the quarter inside the tile, so a
// settled band doesn't spill into neighbouring tiles.
void draw_band(float size, int band) {
    if (band == 1) {
        // A filled quarter-circle in the corner.
        noStroke();
        fill(BAND_COLOUR);
        float band1_diameter = 2 * level_radius(1, size);
        arc(0, 0, band1_diameter, band1_diameter, -HALF_PI, 0);
        return;
    }

    // Bands 2 and up: one thick stroke along the middle of the band. SQUARE
    // caps end the stroke flat on the tile edges.
    float inner_radius = level_radius(2*band - 2, size);
    float outer_radius = level_radius(2*band - 1, size);
    // Twice the middle radius, as arc() takes a diameter.
    float middle_diameter = inner_radius + outer_radius;

    noFill();
    stroke(BAND_COLOUR);
    strokeCap(SQUARE);
    strokeWeight(outer_radius - inner_radius);
    arc(0, 0, middle_diameter, middle_diameter, -HALF_PI, 0);
}


// Gold circles along the middle of one gap. The counts, angles and sizes come
// from design.pde.
void draw_gold_circles(float size, int gap, color gold) {
    float gap_start = level_radius(2*gap - 1, size);
    float gap_end = level_radius(2*gap, size);
    float gap_middle = (gap_start + gap_end) / 2;
    int circle_count = gold_circle_count(gap);
    float diameter = gold_circle_diameter(gap_end - gap_start, gap_middle,
                                          circle_count);

    noStroke();
    fill(gold);
    for (int circle = 0; circle < circle_count; circle++) {
        float angle = gold_circle_angle(circle, circle_count);
        float circle_x = gap_middle * cos(angle);
        float circle_y = gap_middle * sin(angle);
        ellipse(circle_x, circle_y, diameter, diameter);
    }
}
