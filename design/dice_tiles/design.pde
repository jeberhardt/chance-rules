// Copyright 2026 Stephen (sspboyd). See LICENSE.md.

// design: the numbers behind the tiles
//
// Sizes, colours and timing. Nothing here draws anything or depends on the
// window, so this is the part to port to another language. The only
// Processing features used are plain maths: pow(), sin(), min(), lerp(),
// constrain(), HALF_PI and the `color` type.

// ---------------------------------------------------------------------------
// Settings
// ---------------------------------------------------------------------------

int MAX_BANDS = 6;  // most bands (and gaps with gold) a tile can have

// The ratio and its inverse. These set how quickly the bands get thinner.
// 1.54344 lines up the bands of neighbouring tiles (see "Why 1.54344"
// below). It must stay above 1, as at 1 the bands have no width.
float OPR = 1.54344;
float i_OPR = 1 / OPR;

// Why 1.54344: the plastic ratio
//
// Level k is a distance of 1 - q^k from the band corner, as a fraction of
// the tile, where q = OPR^(-1/OPR) (see scaling_fact()). Band 2 runs from
// level 2 to level 3.
//
// Two neighbouring tiles can have their band corners at opposite ends of
// the edge they share. A distance d measured from one end is 1 - d from the
// other, so band 2 meets band 2 across the edge when its own two edges add
// up to the whole tile. It is then centred on the edge:
//
//     (1 - q^2) + (1 - q^3) = 1,   so   q^2 + q^3 = 1
//
// Writing q = 1/rho and multiplying by rho^3 gives rho + 1 = rho^3. The one
// real solution of that is the plastic ratio. Both tiles need to show at
// least two bands for there to be anything to line up.
//
// Cardano's formula solves x^3 = p*x + r, for the case where it has one real
// solution:
//
//     x = cbrt(r/2 + sqrt(d)) + cbrt(r/2 - sqrt(d)),  d = r^2/4 - p^3/27
//
// Here p = r = 1, so d = 1/4 - 1/27 = 23/108. As sqrt(23/108) is
// sqrt(69)/18, the plastic ratio is:
//
//     rho = cbrt((9 + sqrt(69)) / 18) + cbrt((9 - sqrt(69)) / 18)
//         = 1.324718 (approximately)
//
// q = 1/rho means OPR^(1/OPR) = rho, or OPR = rho^OPR. Starting at rho and
// applying x = rho^x over and over settles on OPR = 1.54344 (rounded).

color BACKGROUND_COLOUR = #003153;  // deep Prussian blue (cyanotype)
color BAND_COLOUR = #FFFFFF;  // white

// Imitation gold leaf colour for the gold accents.
// Each tile picks one shade at random between these two; all gold in that
// tile shares it. The midpoint is roughly #D4AF37 (metallic gold). Move the
// ends apart for more variation.
color GOLD_LEAF_DARK = #C8A22E;  // slightly deeper, more orange
color GOLD_LEAF_LIGHT = #E0BC45;  // slightly paler, brassier

// Load-in animation. After the tile's own random delay, its bands swing a
// quarter turn into the cell, pinned at the band corner. Band 1 starts first
// and the others follow in order, with their start times spaced along a
// smoothstep curve. The gold just outside a band moves with it. Only the
// part inside the cell is drawn.
int SPIN_MS = 700;  // how long one band takes to swing in
int STAGGER_MS = 40;  // average time between one band starting and the next
int MAX_DELAY_MS = 1500;  // each tile waits a random 0 to this to start


// ---------------------------------------------------------------------------
// Band sizes
// ---------------------------------------------------------------------------
//
// Every tile is measured from its bottom-left corner, which is where the
// bands curve out from. The sizes come in "levels": level k is a distance of
// level_radius(k, size) from that corner. Levels alternate between band
// edges and gap edges:
//
//   band 1   from the corner out to level 1   (the thickest band)
//   gap 1    from level 1 to level 2
//   band 2   from level 2 to level 3
//   gap 2    from level 3 to level 4
//   ...
//   band n   from level 2n-2 to level 2n-1
//   gap n    from level 2n-1 to level 2n      (gold sits here)


// Distance of level `level` from the tile's corner, for a tile `size` pixels
// across.
float level_radius(int level, float size) {
    return size * scaling_fact(level);
}


// Size of level `lvl` as a fraction of the tile: 0 at level 0, approaching 1
// as the level goes up. Each level closes the remaining distance to the tile
// edge by the same proportion, so the bands get steadily thinner.
float scaling_fact(int lvl) {
    float scl_fact = 1 - pow(i_OPR, lvl * i_OPR);
    return scl_fact;
}


// ---------------------------------------------------------------------------
// Gold circles
// ---------------------------------------------------------------------------

// Gold circles in a gap: six in gap 1 (nearest the band corner), one fewer in
// each gap after it, down to one in gap 6.
int gold_circle_count(int gap) {
    return MAX_BANDS + 1 - gap;
}


// Angle of gold circle `circle` (counting from 0) in a gap that holds
// circle_count of them. The quarter turn is split into that many equal slices
// and one circle sits in the middle of each. Measured round the band corner:
// -HALF_PI is straight up (the tile's left edge) and 0 is straight right (the
// bottom edge).
float gold_circle_angle(int circle, int circle_count) {
    return -HALF_PI + (circle + 0.5) * HALF_PI / circle_count;
}


// Diameter of the gold circles in a gap: the gap's width times i_OPR^N, where
// N is the smallest whole number, from 1 up, that stops the circles touching
// each other. N = 1 already leaves a little space before the bands on either
// side (N = 0 would touch them), so the circles always stay inside the gap.
// Not touching each other also keeps the end circles inside the tile, as
// they are half a slice from its edges.
float gold_circle_diameter(float gap_width, float gap_middle,
                           int circle_count) {
    // Straight-line distance between the centres of two neighbouring
    // circles, one slice apart.
    float slice = HALF_PI / circle_count;
    float spacing = 2 * gap_middle * sin(slice / 2);

    float diameter = gap_width * i_OPR;
    // The i_OPR check stops this looping forever if OPR is set to 1 or less.
    while (diameter >= spacing && i_OPR < 1) {
        diameter *= i_OPR;
    }
    return diameter;
}


// ---------------------------------------------------------------------------
// Timing
// ---------------------------------------------------------------------------

// Time between a tile's first and last bands starting, in ms.
float stagger_duration(int num_bands) {
    return (num_bands - 1) * STAGGER_MS;
}


// How long a tile's whole swing takes, in ms: one band's swing, plus the
// wait before its last band starts.
float swing_duration(int num_bands) {
    return SPIN_MS + stagger_duration(num_bands);
}


// How long band `band` waits after the tile starts before it moves, in ms.
// The waits follow a smoothstep curve from 0 for band 1 to
// stagger_duration() for the last band. With 4 or more bands, the first and
// last few start closer together and the middle ones further apart. With 3
// or fewer the curve leaves them evenly spaced.
float band_delay(int band, int num_bands) {
    if (num_bands == 1) {
        return 0;
    }
    float position = (band - 1) / (float) (num_bands - 1);  // 0 to 1
    return stagger_duration(num_bands) * smooth_step(position);
}


// Smoothstep: an S-shaped curve that starts slowly, speeds up in the middle
// and slows down again at the end. t and the result both run from 0 to 1.
float smooth_step(float t) {
    return t * t * (3 - 2*t);
}


// How far through its swing a band is, `elapsed` ms after its tile started:
// 0 = not started, 1 = finished.
float band_progress(float elapsed, int band, int num_bands) {
    float band_elapsed = elapsed - band_delay(band, num_bands);
    return constrain(band_elapsed / SPIN_MS, 0, 1);
}


// Swing angle of one band coming in, from a quarter turn clockwise (outside
// the cell) to 0 (resting in place), so it sweeps up and to the left.
float arriving_angle(float elapsed, int band, int num_bands) {
    float progress = band_progress(elapsed, band, num_bands);
    return HALF_PI * (1 - ease_out(progress));
}


// Swing angles of every band in a tile coming in.
float[] arriving_angles(float elapsed, int num_bands) {
    float[] angles = new float[num_bands];
    for (int band = 1; band <= num_bands; band++) {
        angles[band - 1] = arriving_angle(elapsed, band, num_bands);
    }
    return angles;
}


// Swing angles of every band in a tile going out. elapsed is ms since the
// click; elapsed_at_click is how long the tile had already been swinging in
// when it was clicked.
// A band carries on with its own arrival until its turn to leave, then turns
// from wherever it has got to until it is a quarter turn past its resting
// place.
float[] leaving_angles(float elapsed, float elapsed_at_click,
                       int num_bands) {
    float[] angles = new float[num_bands];
    for (int band = 1; band <= num_bands; band++) {
        float progress = band_progress(elapsed, band, num_bands);
        float time_before_leaving = min(elapsed,
                                        band_delay(band, num_bands));
        float start_angle = arriving_angle(
            elapsed_at_click + time_before_leaving, band, num_bands);
        angles[band - 1] = lerp(start_angle, -HALF_PI,
                                ease_out(progress));
    }
    return angles;
}


// Ease-out: fast at first, slowing down towards the end.
// progress and the result both run from 0 to 1.
float ease_out(float progress) {
    return 1 - pow(1 - progress, 3);
}
