// Line styles for the bands, adapted from generative-art/shared/line-styles.js
// (clean · marker · sketchy · wavy).
//
// The originals draw one fixed-width p5 line between two points. Here a band
// is a centreline of any shape (a straight chord or a quarter arc) with a
// width that follows the band width, so every size is the original scaled by
// w / 5 (5 px was the original clean width). Drawing goes straight to a 2D
// canvas context, so it works on the grid, the face key and the tray dice.

const LINE_STYLES = ['clean', 'marker', 'sketchy', 'wavy'];
let lineStyle = 'clean';

function rgba(hex, a) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}

// Smooth 1D noise in [0, 1]; uses p5's noise() when it is there.
function lsNoise(x, y) {
  if (typeof noise === 'function') return noise(x, y);
  const s = Math.sin(x * 12.9898 + y * 78.233) * 43758.5453;
  return s - Math.floor(s);
}

// path(t) → { x, y, nx, ny }: the point at t ∈ [0, 1] along the centreline
// and the unit normal there. The path should run edge to edge of the tile;
// the caller's clip trims anything outside.
function strokePath(ctx, path, n, off = 0) {
  ctx.beginPath();
  for (let i = 0; i <= n; i++) {
    const q = path(i / n);
    const x = q.x + q.nx * off, y = q.y + q.ny * off;
    if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y);
  }
  ctx.stroke();
}

// taper = [t0, t1]: the part of the path inside the tile (wavy wobbles only there).
function drawBand(ctx, path, w, color, style = lineStyle, seed = 0, taper = [0, 1]) {
  const N = 48;
  ctx.save();
  ctx.lineJoin = 'round';
  switch (style) {

    case 'marker': {
      // Felt-tip marker: round caps, a wide translucent base with a
      // narrower, more opaque pass on top.
      ctx.lineCap = 'round';
      ctx.strokeStyle = rgba(color, 160 / 255); ctx.lineWidth = w * 1.1;
      strokePath(ctx, path, N);
      ctx.strokeStyle = rgba(color, 220 / 255); ctx.lineWidth = w * 0.62;
      strokePath(ctx, path, N);
      break;
    }

    case 'sketchy': {
      // Hand-drawn: three thin passes offset across the band.
      ctx.lineCap = 'round';
      const offsets = [-0.24, 0.08, 0.32];
      const alphas  = [110, 190, 90];
      const weights = [0.3, 0.4, 0.2];
      for (let i = 0; i < 3; i++) {
        ctx.strokeStyle = rgba(color, alphas[i] / 255);
        ctx.lineWidth = w * weights[i];
        strokePath(ctx, path, N, w * offsets[i]);
      }
      break;
    }

    case 'wavy': {
      // Thick noise-deviated path. The wobble tapers to nothing at the tile
      // edges, so a band still meets its neighbour in the next tile. Seeded
      // per band so redraws are stable.
      const amp = w * 0.7, [t0, t1] = taper;
      const wavy = t => {
        const q = path(t);
        const u = (t - t0) / (t1 - t0);
        const env = u > 0 && u < 1 ? Math.sin(u * Math.PI) : 0;
        const d = (lsNoise(seed + u * 3, seed * 0.37) - 0.5) * 2 * amp * env;
        return { x: q.x + q.nx * d, y: q.y + q.ny * d, nx: q.nx, ny: q.ny };
      };
      ctx.lineCap = 'round';
      ctx.strokeStyle = color; ctx.lineWidth = w;
      strokePath(ctx, wavy, N * 2);
      break;
    }

    default: { // 'clean'
      ctx.lineCap = 'butt';
      ctx.strokeStyle = color; ctx.lineWidth = w;
      strokePath(ctx, path, N);
    }
  }
  ctx.restore();
}

// A straight band at y = yc in a frame where the tile is a diamond
// |x| + |y| ≤ E (the tile turned 45°). Its chord runs from edge to edge;
// it overshoots by a band width so the ends land outside the clip.
function straightBand(ctx, yc, E, w, color, seed) {
  const L = Math.max(0, E - Math.abs(yc)), M = L + w;
  const t0 = (M - L) / (2 * M);
  drawBand(ctx, t => ({ x: -M + 2 * M * t, y: yc, nx: 0, ny: 1 }), w, color, lineStyle, seed, [t0, 1 - t0]);
}

// A quarter-arc band of radius R around the tile corner (cx, cy) of a tile
// at (0, 0)–(s, s), from one edge at that corner to the other.
function arcBand(ctx, cx, cy, s, R, w, color, seed) {
  const a0 = cx === 0 ? 0 : Math.PI;                 // along the top/bottom edge, into the tile
  const a1 = cy === 0 ? Math.PI / 2 : -Math.PI / 2;  // along the side edge, into the tile
  const da = Math.atan2(Math.sin(a1 - a0), Math.cos(a1 - a0));
  drawBand(ctx, t => {
    const a = a0 + da * t, ca = Math.cos(a), sa = Math.sin(a);
    return { x: cx + R * ca, y: cy + R * sa, nx: ca, ny: sa };
  }, w, color, lineStyle, seed);
}
