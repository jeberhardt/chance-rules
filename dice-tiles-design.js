// Based on dice_tiles by Stephen (sspboyd). Ported to JavaScript from
// design/dice_tiles/design.pde. See design/dice_tiles/LICENSE.md.
//
// The numbers behind the tiles: sizes, colours and timing. Nothing here
// draws anything or needs p5.js, so it can be tested in Node:
//   const D = require('./dice-tiles-design.js');
(function (root) {
  'use strict';

  const HALF_PI = Math.PI / 2;

  const MAX_BANDS = 6;  // most bands (and gaps with gold) a tile can have

  // The ratio and its inverse. 1.54344 lines up band 2 of neighbouring tiles
  // across their shared edge (the plastic ratio; see SPEC.md section 4).
  const OPR = 1.54344;
  const I_OPR = 1 / OPR;

  const BACKGROUND_COLOUR = '#003153';  // deep Prussian blue (cyanotype)
  const BAND_COLOUR = '#FFFFFF';
  const GOLD_LEAF_DARK = '#C8A22E';
  const GOLD_LEAF_LIGHT = '#E0BC45';

  const SPIN_MS = 700;       // how long one band takes to swing in
  const STAGGER_MS = 40;     // average time between one band starting and the next
  const MAX_DELAY_MS = 1500; // each tile waits a random 0 to this to start

  // ---- band sizes --------------------------------------------------------
  // Level k is a distance of levelRadius(k, size) from the band corner.
  // Band n runs from level 2n-2 to 2n-1; gap n from 2n-1 to 2n.

  function scalingFact(level) {
    return 1 - Math.pow(I_OPR, level * I_OPR);
  }

  function levelRadius(level, size) {
    return size * scalingFact(level);
  }

  // ---- gold circles ------------------------------------------------------

  // One circle in gap 1 (next to the corner), one more in each gap out, so
  // the outermost gap (6) has six: 6 down to 1 from outer to inner. This is
  // the reverse of design.pde and SPEC.md, which put six in gap 1.
  function goldCircleCount(gap) {
    return gap;
  }

  // -HALF_PI is straight up (the tile's left edge), 0 straight right.
  function goldCircleAngle(circle, circleCount) {
    return -HALF_PI + (circle + 0.5) * HALF_PI / circleCount;
  }

  // The gap's width times I_OPR^N, for the smallest N >= 1 that stops the
  // circles touching each other.
  function goldCircleDiameter(gapWidth, gapMiddle, circleCount) {
    const slice = HALF_PI / circleCount;
    const spacing = 2 * gapMiddle * Math.sin(slice / 2);
    let diameter = gapWidth * I_OPR;
    while (diameter >= spacing && I_OPR < 1) diameter *= I_OPR;
    return diameter;
  }

  // Everything needed to draw the gold in one gap of a tile `size` across.
  function goldGap(gap, size) {
    const start = levelRadius(2 * gap - 1, size);
    const end = levelRadius(2 * gap, size);
    const middle = (start + end) / 2;
    const count = goldCircleCount(gap);
    const diameter = goldCircleDiameter(end - start, middle, count);
    const angles = [];
    for (let i = 0; i < count; i++) angles.push(goldCircleAngle(i, count));
    return { middle, diameter, angles };
  }

  // ---- colour ------------------------------------------------------------

  function hexToRgb(hex) {
    const n = parseInt(hex.slice(1), 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }

  // Mix the two gold ends by t (0 to 1), per RGB channel, rounded halves up.
  function goldShade(t) {
    const a = hexToRgb(GOLD_LEAF_DARK), b = hexToRgb(GOLD_LEAF_LIGHT);
    return a.map((v, i) => Math.floor(v + (b[i] - v) * t + 0.5));
  }

  // ---- grid layout -------------------------------------------------------

  // Whole-pixel tiles and offsets, so tile edges land on pixel boundaries.
  // Offsets are truncated towards zero (they are zero or negative); `| 0`
  // also turns -0 into 0.
  function gridLayout(width, height, columns) {
    const tileSize = Math.ceil(width / columns);
    const rows = Math.ceil(height / tileSize);
    const offsetX = Math.trunc((width - tileSize * columns) / 2) | 0;
    const offsetY = Math.trunc((height - tileSize * rows) / 2) | 0;
    return { tileSize, rows, offsetX, offsetY };
  }

  // ---- timing ------------------------------------------------------------

  function staggerDuration(numBands) {
    return (numBands - 1) * STAGGER_MS;
  }

  function swingDuration(numBands) {
    return SPIN_MS + staggerDuration(numBands);
  }

  function smoothStep(t) {
    return t * t * (3 - 2 * t);
  }

  function easeOut(p) {
    return 1 - Math.pow(1 - p, 3);
  }

  function bandDelay(band, numBands) {
    if (numBands === 1) return 0;
    return staggerDuration(numBands) * smoothStep((band - 1) / (numBands - 1));
  }

  function bandProgress(elapsed, band, numBands) {
    const t = (elapsed - bandDelay(band, numBands)) / SPIN_MS;
    return Math.min(1, Math.max(0, t));
  }

  // From a quarter turn clockwise (outside the cell) to 0 (resting).
  function arrivingAngle(elapsed, band, numBands) {
    return HALF_PI * (1 - easeOut(bandProgress(elapsed, band, numBands)));
  }

  function arrivingAngles(elapsed, numBands) {
    const angles = [];
    for (let band = 1; band <= numBands; band++) {
      angles.push(arrivingAngle(elapsed, band, numBands));
    }
    return angles;
  }

  // elapsed is ms since the click; elapsedAtClick is how far the old tile
  // had got into its own arrival. Each band carries on arriving until its
  // turn to leave, then turns on to -HALF_PI.
  function leavingAngles(elapsed, elapsedAtClick, numBands) {
    const angles = [];
    for (let band = 1; band <= numBands; band++) {
      const progress = bandProgress(elapsed, band, numBands);
      const wait = Math.min(elapsed, bandDelay(band, numBands));
      const start = arrivingAngle(elapsedAtClick + wait, band, numBands);
      angles.push(start + (-HALF_PI - start) * easeOut(progress));
    }
    return angles;
  }

  const api = {
    HALF_PI, MAX_BANDS, OPR, I_OPR,
    BACKGROUND_COLOUR, BAND_COLOUR, GOLD_LEAF_DARK, GOLD_LEAF_LIGHT,
    SPIN_MS, STAGGER_MS, MAX_DELAY_MS,
    scalingFact, levelRadius,
    goldCircleCount, goldCircleAngle, goldCircleDiameter, goldGap,
    hexToRgb, goldShade, gridLayout,
    staggerDuration, swingDuration, smoothStep, easeOut,
    bandDelay, bandProgress, arrivingAngle, arrivingAngles, leavingAngles,
  };

  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.DiceTiles = api;
})(typeof window !== 'undefined' ? window : this);
