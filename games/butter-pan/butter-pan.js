// Butter Pan on the realtime interface: a 768x768 canvas that advances one frame every 1/24 s.
//
// Goal: tilt a round pan so a pat of melting butter slides round it and coats the whole floor within 40 s.
// After the frypan-butter game at x282665.com, with its round pan only. The score is the share of the floor buttered
// so far, in whole percent, rounded down. The episode ends when the whole floor is buttered or after 40 s.
//
// Input is one action per frame, the same shape as framework.Action:
//   { mouse: [x, y] | null, mouse_down: [...], mouse_up: [...], keys_down: [...], keys_up: [...] }
// This game uses the four arrow keys and the left mouse button. The arrows held set the tilt the pan heads for, the
// sum of their directions brought to a length of at most 1. While the left button is held, it sets the tilt in their
// place: as a click, full tilt from the butter towards the point of the floor pressed, like a held arrow, until the
// pointer strays more than 8 px from where it was pressed; from then on, for the rest of the press, as a drag, as in
// the reference game: the pointer's offset from that point over 128 px, brought to a length of at most 1. So a
// click, pressed and released in one frame, gives one frame of full tilt towards its point, as a tapped arrow does.
// The pan's tilt follows it with a lag, and the butter, a single blob of melted butter, slides downhill, slowed by its own drag and stopped by the wall,
// along which it slides on. Every floor cell within 50 px of the line it moved along in a frame is buttered for good.
// A press, of a key or the button, counts on its own frame even if the release comes in the same frame. The pointer
// alone, and the other buttons and keys, do nothing.
//
// The picture is the reference game's: the pan in 3D, seen from the front and above, turning with its tilt so the
// side the butter flows to goes down, with the butter's film on its floor and the pat on its melted pool. The
// simulation stays flat, in the floor's own coordinates: only the drawing turns the pan. Every pixel's colour is
// computed here, with its own anti-aliasing and blends, from + - * / and Math.sqrt alone, so every browser draws the
// same frame.
//
// Two ways to run:
//   index.html?mode=step    a driver calls window.realtimeEnv.reset(seed) and .step(action)
//   index.html              a person plays; from a web server the player (../player.js) takes over the page,
//                           and streams the frames from a server or runs the game in the browser; opened
//                           as a file it runs here directly with its own 24 fps clock (Enter starts, and the arrows
//                           or the mouse tilt)
(() => {
  "use strict";

  const FPS = 24;
  const SIZE = 768;
  const EPISODE_FRAMES = 40 * FPS;  // 40 s, 960 frames
  const CX = 384, CY = 404;         // the pan's centre
  const R = 256;                    // the floor's radius: the reference pan's 0.95 units, so a unit is R / 0.95 px
  const RIM = 282;                  // the pan's outer radius
  const CELL = 4;                   // the floor is buttered in 4x4 cells
  const N = 2 * R / CELL;           // on a 128x128 grid, of which the cells with their centre on the floor count
  const GX = CX - R, GY = CY - R;

  // The butter's motion, after the reference game's constants, in pixels (1 unit = 269.47 px) and seconds.
  const SUBSTEPS = 5;               // it moves in fixed steps of 1/120 s, 5 a frame
  const DT = 1 / 120;
  const GRAVITY = 2156;             // px/s² at full tilt: 8 units/s²
  const DAMP_F = 0.9785663694822792;  // its speed is kept by this each 1/120 s: exp(-DAMP * DT), DAMP = 2.6 /s
  const BOUNCE = 0.05;              // of its speed into the wall, it keeps this much, outward turned inward
  const LIMIT = 253;                // its centre stays within this of the pan's centre: the wall, less 3 px
  const TILT_F = 0.4419648542299529;  // each frame the tilt closes this share of the gap to its target: 1 - exp(-14 / 24)
  const DRAG_FULL = 128;            // a drag this long, in px, asks for full tilt
  const CLICK_SLOP = 8;             // a press is a click until the pointer strays further than this from where it was pressed
  const CLICK_NEAR = 4;             // a click this close to the butter asks for no tilt
  const COAT_R = 50;                // it butters every floor cell whose centre is this close to its path: 0.18 units and a bit
  const START = 40;                 // it starts within this distance of the pan's centre
  const HINT_FRAMES = 2 * FPS;      // 2 s after 99% of the floor is buttered, the bare cells are marked
  const HINT_HALO = 3;              // and the buttered cells within 3 cells of them, so they show from afar
  const ARROWS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
  const KEYS = Object.keys(ARROWS);
  const MILESTONES = ["butter_moved", "wall_reached", "quarter_buttered", "half_buttered", "three_quarters_buttered",
    "ninety_percent_buttered", "ninety_nine_percent_buttered", "pan_buttered"];
  const SHARES = { quarter_buttered: 25, half_buttered: 50, three_quarters_buttered: 75, ninety_percent_buttered: 90,
    ninety_nine_percent_buttered: 99, pan_buttered: 100 };

  // ---- The view ----
  // The pan in 3D, as the reference game shows it: seen from the front and above, the camera looking down at 0.88 rad
  // below level, in an orthographic projection with 1 px on screen to 1 px of floor across the pan. The pan turns with
  // the tilt about its floor's centre, drawn at (OX, OY), so the side the butter flows to goes down. Pan coordinates
  // are (u, h, v): u across to the right and v towards the viewer, in px from the floor's centre, as the simulation's
  // x - 384 and y - 404, and h up from the floor. The simulation stays flat, in floor coordinates: only the drawing
  // turns the pan.
  const OX = 384, OY = 380;
  const SIN_E = 0.7707388788989693;      // sin(0.88), the camera's angle below level (the reference's CAM_ELEV)
  const COS_E = 0.6371511441985802;      // cos(0.88)
  const TILT_TAN = 0.33138940522423466;  // tan(0.32): at full tilt the pan turns 0.32 rad (the reference's TILT_ANGLE)
  const TILT_STEPS = 1024;               // the tilt is drawn to 1/1024
  // The pan's shape, from the reference's proportions in units of 269.47 px (R / 0.95): FLARE 0.1, WALL_H 0.09,
  // LIP 0.035, BASE_K 0.07, BASE_H 0.05, and the handle's HANDLE_L 1, HANDLE_R0 0.05, HANDLE_R1 0.068, HANDLE_FLAT 0.62
  // and HANDLE_RISE 0.2 rad.
  const WALL_R = 281.6, WALL_H = 24.25;   // the wall's top: R * (1 + FLARE), WALL_H high
  const LIP_R = 290.56;                   // the lip's outer edge, at the wall's height: R * (1 + FLARE + LIP)
  const BASE_R = 273.92, BASE_H = -9.43;  // the outside's widest point low down: R * (1 + BASE_K), 0.7 BASE_H below the floor
  const ARM_V = 305.48, ARM_H = 13.34, ARM_L = 269.47, ARM_R0 = 13.47, ARM_R1 = 18.32, ARM_FLAT = 0.62;
  const ARM_SIN = 0.19866933079506122, ARM_COS = 0.9800665778412416;  // sin(0.2) and cos(0.2): the handle rises 0.2 rad
  const LIGHT = (() => { const x = -0.45, y = 0.8, z = 0.4, l = Math.sqrt(x * x + y * y + z * z); return [x / l, y / l, z / l]; })();  // from the upper left, in front
  const HUD_H = 59;  // the bar along the top, which the pan never reaches
  const NP = N + 2;  // the film and glow grids: the floor's 128 x 128 cells with a border of one cell

  // The projection for a tilt (qx, qy), each a multiple of 1/1024: a point (u, h, v) of the pan is drawn at
  //   sx = OX + A u + Hx h,   sy = OY + Bu u + Cv v + Hh h.
  // The pan's roll about the depth axis and pitch about the across axis are atan(qx tan 0.32) and atan(qy tan 0.32),
  // each 0.32 rad at full tilt, with their cosines and sines from Math.sqrt alone.
  function view(qx, qy) {
    const tx = qx * TILT_TAN, ty = qy * TILT_TAN;
    const cc = 1 / Math.sqrt(1 + tx * tx), sc = -tx * cc;  // the roll: the right side goes down as qx goes up
    const ca = 1 / Math.sqrt(1 + ty * ty), sa = ty * ca;   // the pitch: the near side goes down as qy goes up
    const K = SIN_E * sa - COS_E * ca, Cv = SIN_E * ca + COS_E * sa;
    const V = { qx, qy, A: cc, Hx: -sc, Bu: sc * K, Cv, Hh: cc * K };
    // Back from the screen: on the floor's plane u = (sx - OX) iA and v = (sy - OY) iCv + kB (sx - OX), and the plane
    // h px up meets the same line of sight h (dU, dV) away from there.
    V.iA = 1 / V.A; V.iCv = 1 / Cv; V.kB = -V.Bu * V.iA * V.iCv;
    V.dU = -V.Hx * V.iA; V.dV = -(V.Hh * V.iCv + V.kB * V.Hx);
    // The light and the half-way vector between it and the camera, for glints, turned into the pan's coordinates.
    const [Lx, Ly, Lz] = LIGHT;
    V.lu = cc * Lx + ca * sc * Ly + sa * sc * Lz; V.lh = -sc * Lx + ca * cc * Ly + sa * cc * Lz; V.lv = -sa * Ly + ca * Lz;
    const hu = V.lu + sc * Cv, hh = V.lh + cc * Cv, hv = V.lv - K, hl = Math.sqrt(hu * hu + hh * hh + hv * hv);
    V.hu = hu / hl; V.hh = hh / hl; V.hv = hv / hl;
    return V;
  }
  const project = (V, u, h, v) => [OX + V.A * u + V.Hx * h, OY + V.Bu * u + V.Cv * v + V.Hh * h];

  // The span of screen x, on the row whose pixel centres are at yc, inside the circle of radius r round the axis at
  // height h: out = [from, to], and false if the row misses it.
  function span(V, yc, h, r, out) {
    const Y = (yc - OY - V.Hh * h) * V.iCv;
    const aq = V.iA * V.iA + V.kB * V.kB, bq = Y * V.kB, cq = Y * Y - r * r, disc = bq * bq - aq * cq;
    if (disc < 0) { out[0] = 1; out[1] = 0; return false; }
    const sq = Math.sqrt(disc), x0 = OX + V.Hx * h;
    out[0] = x0 + (-bq - sq) / aq; out[1] = x0 + (-bq + sq) / aq;
    return true;
  }
  // How much of a pixel lies inside a circle of radius r, from the distance in screen px of its centre to the circle's
  // drawn edge, where (u, v) is the centre's point on the circle's plane and rr2 = u² + v².
  function cover(V, u, v, rr2, r) {
    const rho = Math.sqrt(rr2), gu = u * V.iA + v * V.kB, gv = v * V.iCv, g = Math.sqrt(gu * gu + gv * gv);
    if (g === 0) return rho < r ? 1 : 0;
    const c = 0.5 - (rho - r) * rho / g;
    return c <= 0 ? 0 : c >= 1 ? 1 : c;
  }
  // The convex hull of screen points, as edges [nx, ny, c, ...] with nx x + ny y + c the distance inside the edge.
  function hullEdges(points) {
    const p = points.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
    const lower = [], upper = [];
    for (const q of p) { while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], q) <= 0) lower.pop(); lower.push(q); }
    for (let i = p.length - 1; i >= 0; i--) { const q = p[i]; while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], q) <= 0) upper.pop(); upper.push(q); }
    const hull = lower.slice(0, -1).concat(upper.slice(0, -1)), edges = [];
    for (let i = 0; i < hull.length; i++) {
      const a = hull[i], b = hull[(i + 1) % hull.length], dx = b[0] - a[0], dy = b[1] - a[1], len = Math.sqrt(dx * dx + dy * dy);
      if (len > 0) edges.push(-dy / len, dx / len, (dy * a[0] - dx * a[1]) / len);
    }
    return edges;
  }
  const hullCover = (edges, x, y) => {
    let d = 1e9;
    for (let e = 0; e < edges.length; e += 3) { const t = edges[e] * x + edges[e + 1] * y + edges[e + 2]; if (t < d) d = t; }
    d += 0.5;
    return d <= 0 ? 0 : d >= 1 ? 1 : d;
  };
  const bboxOf = points => {
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    for (const [x, y] of points) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
    return [Math.max(0, Math.floor(x0) - 1), Math.max(HUD_H, Math.floor(y0) - 1), Math.min(SIZE - 1, Math.ceil(x1) + 1), Math.min(SIZE - 1, Math.ceil(y1) + 1)];
  };

  // ---- Colours ----
  // Colours as the 32-bit words of an RGBA pixel buffer, little-endian, as every browser lays them out.
  const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
  const word = ([r, g, b]) => (0xff000000 | (b << 16) | (g << 8) | r) >>> 0;
  const mix = (a, b, t) => a.map((v, i) => Math.round(v + (b[i] - v) * t));
  const C = Object.fromEntries(Object.entries({
    woodLight: "#c9733c", woodDark: "#a9552a", grain: "#93461f", seam: "#6a3216",
    glassFar: "#1a1b1f", glassNear: "#0b0c0d", glassShine: "#2e3036", glassEdge: "#3a3d44", glassFront: "#050506",
    floorMid: "#4c5058", floorEdge: "#2c2f35", shine: "#8a9099",
    butter: "#f0b232", butterShine: "#ffe7a0",
    hint: "#3df5ff",
    hud: "#21170f", hudEdge: "#4a3424", label: "#c9b08a", value: "#ffe08a",
    card: "#1f1610", cardEdge: "#f0b232", cardText: "#fff2d6",
  }).map(([k, v]) => [k, rgb(v)]));
  const W = Object.fromEntries(Object.entries(C).map(([k, v]) => [k, word(v)]));
  // Our own blend: colour a moved towards b by t, from 0 to 1, each channel rounded.
  function blend(a, b, t) {
    const s = 1 - t;
    const r = ((a & 255) * s + (b & 255) * t + 0.5) | 0;
    const g = (((a >>> 8) & 255) * s + ((b >>> 8) & 255) * t + 0.5) | 0;
    const bl = (((a >>> 16) & 255) * s + ((b >>> 16) & 255) * t + 0.5) | 0;
    return (0xff000000 | (bl << 16) | (g << 8) | r) >>> 0;
  }
  // 64 shades through colour stops, dark to light, and the shade for a brightness from 0 to 1.
  function ramp(stops, n = 64) {
    const cs = stops.map(rgb), out = new Uint32Array(n);
    for (let i = 0; i < n; i++) {
      const t = i / (n - 1) * (cs.length - 1), k = Math.min(cs.length - 2, Math.floor(t));
      out[i] = word(mix(cs[k], cs[k + 1], t - k));
    }
    return out;
  }
  const shade = (pal, b) => pal[b <= 0 ? 0 : b >= 1 ? 63 : (b * 63 + 0.5) | 0];
  const WALL_IN = ramp(["#0b0c0e", "#24272c", "#4b5058", "#7e848e", "#b4b9c1"]);
  const LIP = ramp(["#141518", "#383b42", "#727883", "#c9cdd3", "#f4f5f7"]);
  const WALL_OUT = ramp(["#08090a", "#1c1e22", "#3c4047", "#6a6f78", "#a3a8b0"]);
  const HANDLE = ramp(["#060607", "#121315", "#25272b", "#53565d", "#9a9ea6"]);
  const METAL = ramp(["#15161a", "#33363c", "#5f646d", "#9ca1aa"]);
  const PAT_TOP = ramp(["#f0b440", "#fbcb58", "#ffda70", "#ffeaa8", "#fff6dc"]);
  const PAT_SIDE = ramp(["#9c6612", "#c48724", "#e2a636", "#f1bf58"]);
  const POOL = ramp(["#a46e1a", "#8c5d14", "#6e450a"]);  // the melted pool, from its rim to its middle
  // The floor's steel, darker towards the wall (64 steps of r² / R²) and with a band of reflected light (32 steps),
  // bare and buttered.
  const RADII = 64, SHEENS = 32, RADIAL_K = (RADII - 1) / (R * R), BAND_K = 1 / 72, POOL_A = 0.9;
  // The film's edge: where the distance to the butter's path, interpolated between the grid's nodes, crosses COAT_R,
  // smoothed over 1.2 px of floor.
  const DIST_CAP = 64, FILM_K = 1 / 1.2, FILM_IN = COAT_R - 0.6, FILM_OUT = COAT_R + 0.6;
  const BARE = new Uint32Array(RADII * SHEENS), COAT = new Uint32Array(RADII * SHEENS);
  for (let ri = 0; ri < RADII; ri++) {
    for (let si = 0; si < SHEENS; si++) {
      const band = si / (SHEENS - 1), steel = mix(mix(C.floorMid, C.floorEdge, ri / (RADII - 1)), C.shine, 0.3 * band);
      BARE[ri * SHEENS + si] = word(steel);
      COAT[ri * SHEENS + si] = word(mix(mix(steel, C.butter, 0.64), C.butterShine, 0.35 * band));
    }
  }
  // The hint's glow round a bare cell: 1 at its centre, falling to 0 at 19 px (the reference's HINT_R, 0.07 units),
  // by cells up to 5 away.
  const GLOW_R = 19, GLOW = new Float32Array(11 * 11);
  for (let j = -5; j <= 5; j++) for (let i = -5; i <= 5; i++) GLOW[(j + 5) * 11 + i + 5] = Math.max(0, 1 - Math.sqrt(16 * (i * i + j * j)) / GLOW_R);

  // ---- The counter and the stove, which do not tilt, drawn once ----
  const tri = (v, period) => { const m = ((v % (2 * period)) + 2 * period) % (2 * period); return m < period ? m : 2 * period - m; };
  const clamp01 = t => t <= 0 ? 0 : t >= 1 ? 1 : t;
  const sdRound = (x, y, x0, y0, x1, y1, r) => {
    const qx = Math.abs(x - (x0 + x1) / 2) - ((x1 - x0) / 2 - r), qy = Math.abs(y - (y0 + y1) / 2) - ((y1 - y0) / 2 - r);
    const ox = Math.max(qx, 0), oy = Math.max(qy, 0);
    return Math.sqrt(ox * ox + oy * oy) + Math.min(Math.max(qx, qy), 0) - r;
  };
  const BG = new Uint32Array(SIZE * SIZE);
  {
    const COOK = [36, 172, 732, 744], COOK_R = 18, COOK_T = 7;  // the glass top on screen, its corners, and its front's depth
    const RING_Y = OY + 113.32, RING_R = 210.19, RING_T = 9.43;  // the grate: 0.78 units round, 0.66 below the floor, 0.035 thick
    const IRON = ["#121315", "#2a2b2f", "#4d4f55", "#85878d"].map(rgb);  // the grate's iron, dark to light
    const [GR, SM, GF, GN, GS, GE, FR] = [C.grain, C.seam, C.glassFar, C.glassNear, C.glassShine, C.glassEdge, C.glassFront];
    let r, g, b;  // the colour being made, moved towards (cr, cg, cb) by t
    const to = (c, t) => { r += (c[0] - r) * t; g += (c[1] - g) * t; b += (c[2] - b) * t; };
    for (let y = 0; y < SIZE; y++) {
      const yc = y + 0.5, plank = Math.floor(y / 74), at = yc - plank * 74, tone = ((plank * 7) % 5) / 8;
      const wr = C.woodLight[0] + (C.woodDark[0] - C.woodLight[0]) * tone, wg = C.woodLight[1] + (C.woodDark[1] - C.woodLight[1]) * tone;
      const wb = C.woodLight[2] + (C.woodDark[2] - C.woodLight[2]) * tone, seam = clamp01(1.75 - Math.min(at, 74 - at));
      const glassT = clamp01((yc - COOK[1]) / (COOK[3] - COOK[1]));
      for (let x = 0; x < SIZE; x++) {
        const xc = x + 0.5;
        // The counter: planks running across, seen at a slant, with a soft wavy grain.
        const ph = (yc + tri(xc + plank * 131, 190) / 9) / 11, fr = ph - Math.floor(ph);
        r = wr; g = wg; b = wb;
        to(GR, Math.max(0, 1 - Math.abs(fr - 0.5) * 8) * 0.65);
        to(SM, seam);
        // The stove's glass top, its front below its near edge, and the grate's iron ring on it, mostly under the pan.
        const front = clamp01(0.5 - sdRound(xc, yc - COOK_T, COOK[0], COOK[1], COOK[2], COOK[3], COOK_R));
        const sd = sdRound(xc, yc, COOK[0], COOK[1], COOK[2], COOK[3], COOK_R), top = clamp01(0.5 - sd);
        if (front > 0) to(FR, front);
        if (top > 0) {
          const pr = r, pg = g, pb = b;
          r = GF[0]; g = GF[1]; b = GF[2];
          to(GN, glassT);
          const band = 1 - Math.abs((xc * 0.55 + yc - 640) / 120);
          if (band > 0) to(GS, band * band * 0.55);
          to(GE, clamp01(1.2 - Math.abs(sd + 2)) * 0.8);
          const ex = xc - OX, ey = (yc - RING_Y) / SIN_E, re = Math.sqrt(ex * ex + ey * ey), t = (re - RING_R) / RING_T;
          if (t > -1.4 && t < 1.4) {
            const gx = ex / re, gy = ey / (re * SIN_E), cov = clamp01(0.5 + (RING_T - Math.abs(re - RING_R)) / Math.sqrt(gx * gx + gy * gy));
            const tt = Math.min(1, Math.abs(t)), bright = clamp01(0.15 + 0.55 * Math.sqrt(1 - tt * tt) - 0.2 * t * (ey / re));
            if (cov > 0) {
              const s3 = bright * 3, k = Math.min(2, Math.floor(s3)), f = s3 - k, A = IRON[k], Bc = IRON[k + 1];
              const ir = A[0] + (Bc[0] - A[0]) * f, ig = A[1] + (Bc[1] - A[1]) * f, ib = A[2] + (Bc[2] - A[2]) * f;
              to([ir, ig, ib], cov);
            }
          }
          const qr = r, qg = g, qb = b;
          r = pr; g = pg; b = pb;
          to([qr, qg, qb], top);
        }
        BG[y * SIZE + x] = (0xff000000 | (Math.round(b) << 16) | (Math.round(g) << 8) | Math.round(r)) >>> 0;
      }
    }
  }

  // ---- The pan ----
  const S1 = new Float64Array(2), S2 = new Float64Array(2);
  const sq = (r, m) => (r + m) * (r + m);
  const RF_IN = sq(R, -1.5), RF_OUT = sq(R, 1.5), RT_IN = sq(WALL_R, -1.5), RT_OUT = sq(WALL_R, 1.5);
  const RO_IN = sq(LIP_R, -1.5), RO_OUT = sq(LIP_R, 1.5), RB_IN = sq(BASE_R, -1.5), RB_OUT = sq(BASE_R, 1.5);

  // The pan, row by row over its outline, each pixel from back to front: the outside of its wall, its lip, the inside
  // of its wall and its floor, each blended over the last by how much of the pixel it covers. The floor shows only
  // through the wall's top, so the near rim hides it when the near side is up.
  function drawPan(buf, V, film, glow, look) {
    const iA = V.iA, iCv = V.iCv, kB = V.kB;
    const uT = V.dU * WALL_H, vT = V.dV * WALL_H, uB = V.dU * BASE_H, vB = V.dV * BASE_H;
    const lu = V.lu, lh = V.lh, lv = V.lv, hu = V.hu, hh = V.hh, hv = V.hv;
    const pu = look.px - CX, pv = look.py - CY, pr = look.pr, poolOut = sq(pr, 1.5), poolIn = sq(pr, -1.5);
    const bandC = 70 - 150 * V.qx + 70 * V.qy;  // the floor's band of reflected light slides as the pan tilts

    // The floor at (u, v): its steel, the butter's film, the hint's glow round bare cells and the melted pool.
    const floorCol = (u, v) => {
      let ri = ((u * u + v * v) * RADIAL_K + 0.5) | 0;
      if (ri > RADII - 1) ri = RADII - 1;
      let f = (u - 0.35 * v - bandC) * BAND_K, si = 0;
      if (f < 0) f = -f;
      if (f < 1) { const t = 1 - f; si = (t * t * (3 - 2 * t) * (SHEENS - 1) + 0.5) | 0; }
      const pi = ri * SHEENS + si;
      let gx = (u + 258) * 0.25, gy = (v + 258) * 0.25;  // the film's grid, with the cells' centres on whole numbers
      gx = gx < 0 ? 0 : gx > 128.999 ? 128.999 : gx; gy = gy < 0 ? 0 : gy > 128.999 ? 128.999 : gy;
      const ix = gx | 0, iy = gy | 0, k = iy * NP + ix, fx = gx - ix, fy = gy - iy;
      const d00 = film[k], d10 = film[k + 1], d01 = film[k + NP], d11 = film[k + NP + 1];
      let c;
      if (d00 >= FILM_OUT && d10 >= FILM_OUT && d01 >= FILM_OUT && d11 >= FILM_OUT) c = BARE[pi];
      else if (d00 <= FILM_IN && d10 <= FILM_IN && d01 <= FILM_IN && d11 <= FILM_IN) c = COAT[pi];
      else {
        const top = d00 + (d10 - d00) * fx, bottom = d01 + (d11 - d01) * fx, a = (COAT_R - (top + (bottom - top) * fy)) * FILM_K + 0.5;
        c = a <= 0 ? BARE[pi] : a >= 1 ? COAT[pi] : blend(BARE[pi], COAT[pi], a);
      }
      if (glow) {
        const g00 = glow[k], g10 = glow[k + 1], g01 = glow[k + NP], g11 = glow[k + NP + 1];
        if (g00 + g10 + g01 + g11 > 0) {
          const top = g00 + (g10 - g00) * fx, bottom = g01 + (g11 - g01) * fx, val = (top + (bottom - top) * fy) * 1.6;
          c = blend(c, W.hint, (val > 1 ? 1 : val) * 0.75);
        }
      }
      const du = u - pu, dv = v - pv, d2 = du * du + dv * dv;
      if (d2 < poolOut) {
        const cov = d2 <= poolIn ? 1 : cover(V, du, dv, d2, pr);
        if (cov > 0) { const d = d2 / (pr * pr); c = blend(c, shade(POOL, 1 - d), POOL_A * cov); }
      }
      return c;
    };
    // The inside of the wall, darker down to the floor; t, how far up it is, from where the line of sight crosses
    // the floor's plane and the top's.
    const wallCol = (r0, uL, vL, rL) => {
      const p0 = Math.sqrt(r0), pL = Math.sqrt(rL) || 1, a = p0 - R, b = WALL_R - pL;
      const t = a <= 0 ? 0 : b <= 0 ? 1 : a / (a + b), ru = uL / pL, rv = vL / pL;
      const dot = -0.69 * (ru * lu + rv * lv) + 0.72 * lh, glint = -0.69 * (ru * hu + rv * hv) + 0.72 * hh;
      let bright = (0.2 + 0.8 * (dot > 0 ? dot : 0)) * (0.3 + 0.7 * t);
      if (glint > 0.9) bright += (glint - 0.9) * 4;
      return shade(WALL_IN, bright);
    };
    // The rolled lip, its normal turning from inwards to outwards across it.
    const lipCol = (uL, vL, rL) => {
      const pL = Math.sqrt(rL), t = clamp01((pL - WALL_R) / (LIP_R - WALL_R)), nr = (t - 0.4) * 2.4, inv = 1 / Math.sqrt(1 + nr * nr);
      const ru = uL / pL, rv = vL / pL, dot = (nr * (ru * lu + rv * lv) + lh) * inv, glint = (nr * (ru * hu + rv * hv) + hh) * inv;
      let bright = 0.15 + 0.6 * (dot > 0 ? dot : 0);
      if (glint > 0.85) bright += (glint - 0.85) * 5;
      return shade(LIP, bright);
    };
    // The outside of the wall, facing out and a little down.
    const outerCol = (ub, vb, rB) => {
      const p = Math.sqrt(rB) || 1, ru = ub / p, rv = vb / p;
      const dot = 0.9 * (ru * lu + rv * lv) - 0.43 * lh, glint = 0.9 * (ru * hu + rv * hv) - 0.43 * hh;
      let bright = 0.12 + 0.6 * (dot > 0 ? dot : 0);
      if (glint > 0.9) bright += (glint - 0.9) * 4;
      return shade(WALL_OUT, bright);
    };

    const rows = Math.sqrt(V.Bu * V.Bu + V.Cv * V.Cv);
    const yTop = Math.max(HUD_H, Math.floor(Math.min(OY + V.Hh * WALL_H - LIP_R * rows, OY + V.Hh * BASE_H - BASE_R * rows)) - 2);
    const yBottom = Math.min(SIZE - 1, Math.ceil(Math.max(OY + V.Hh * WALL_H + LIP_R * rows, OY + V.Hh * BASE_H + BASE_R * rows)) + 2);
    for (let y = yTop; y <= yBottom; y++) {
      const yc = y + 0.5;
      let lo = 1e9, hi = -1e9;
      if (span(V, yc, WALL_H, LIP_R + 2, S1)) { lo = S1[0]; hi = S1[1]; }
      if (span(V, yc, BASE_H, BASE_R + 2, S1)) { lo = Math.min(lo, S1[0]); hi = Math.max(hi, S1[1]); }
      if (lo > hi) continue;
      const xa = Math.max(0, Math.floor(lo)), xb = Math.min(SIZE - 1, Math.ceil(hi));
      // Where the floor is surely whole: inside its edge and the wall's top, each by a margin.
      let fx0 = 1, fx1 = 0;
      if (span(V, yc, 0, R - 1.5, S1) && span(V, yc, WALL_H, WALL_R - 1.5, S2)) {
        fx0 = Math.ceil(Math.max(S1[0], S2[0]) - 0.5); fx1 = Math.floor(Math.min(S1[1], S2[1]) - 0.5);
      }
      const X = xa + 0.5 - OX;
      let u = X * iA, v = (yc - OY) * iCv + kB * X;
      for (let x = xa, idx = y * SIZE + xa; x <= xb; x++, idx++, u += iA, v += kB) {
        if (x >= fx0 && x <= fx1) { buf[idx] = floorCol(u, v); continue; }
        const r0 = u * u + v * v, uL = u + uT, vL = v + vT, rL = uL * uL + vL * vL;
        const cF = r0 <= RF_IN ? 1 : r0 >= RF_OUT ? 0 : cover(V, u, v, r0, R);
        const cT = rL <= RT_IN ? 1 : rL >= RT_OUT ? 0 : cover(V, uL, vL, rL, WALL_R);
        const fc = cF < cT ? cF : cT;
        if (fc >= 1) { buf[idx] = floorCol(u, v); continue; }
        const ub = u + uB, vb = v + vB, rB = ub * ub + vb * vb;
        const cO = rL <= RO_IN ? 1 : rL >= RO_OUT ? 0 : cover(V, uL, vL, rL, LIP_R);
        const cB = rB <= RB_IN ? 1 : rB >= RB_OUT ? 0 : cover(V, ub, vb, rB, BASE_R);
        if (cO <= 0 && cB <= 0) continue;
        let c;
        if (cT >= 1) c = wallCol(r0, uL, vL, rL);
        else {
          if (cO >= 1) c = lipCol(uL, vL, rL);
          else {
            c = buf[idx];
            if (cB > 0) c = cB >= 1 ? outerCol(ub, vb, rB) : blend(c, outerCol(ub, vb, rB), cB);
            if (cO > 0) c = blend(c, lipCol(uL, vL, rL), cO);
          }
          if (cT > 0) c = blend(c, wallCol(r0, uL, vL, rL), cT);
        }
        if (fc > 0) c = blend(c, floorCol(u, v), fc);
        buf[idx] = c;
      }
    }
  }

  // The pat: a box on the floor's plane, w x d with corners rounded by rr and h tall, its top face and the sides the
  // camera sees, behind the near rim where that is in front of it.
  const PAT_CORNERS = [[1, 1], [-1, 1], [-1, -1], [1, -1]], PAT_ARC = [[1, 0], [Math.SQRT1_2, Math.SQRT1_2], [0, 1]];
  function drawPat(buf, V, look) {
    if (!(look.w > 0)) return;
    const hw = look.w / 2, hd = look.d / 2, H = look.h, rr = Math.min(look.rr, hw, hd), ex = hw - rr, ey = hd - rr;
    const bu = look.cx - CX, bv = look.cy - CY, iA = V.iA, iCv = V.iCv, kB = V.kB, dU = V.dU, dV = V.dV;
    const points = [];
    for (const [su, sv] of PAT_CORNERS) {
      for (const [cu, cv] of PAT_ARC) {
        const u = bu + su * (ex + cu * rr), v = bv + sv * (ey + cv * rr);
        points.push(project(V, u, 0, v), project(V, u, H, v));
      }
    }
    const edges = hullEdges(points), [x0, y0, x1, y1] = bboxOf(points);
    const sd = (pu, pv) => {  // signed distance to the rounded footprint, in px of floor
      const qx = (pu < 0 ? -pu : pu) - ex, qy = (pv < 0 ? -pv : pv) - ey, ox = qx > 0 ? qx : 0, oy = qy > 0 ? qy : 0, m = qx > qy ? qx : qy;
      return Math.sqrt(ox * ox + oy * oy) + (m < 0 ? m : 0) - rr;
    };
    let gu = 0, gv = 0;  // the footprint's outward normal at a point, set by normal()
    const normal = (pu, pv) => {
      const qx = (pu < 0 ? -pu : pu) - ex, qy = (pv < 0 ? -pv : pv) - ey;
      if (qx > 0 && qy > 0) { const l = Math.sqrt(qx * qx + qy * qy); gu = qx / l; gv = qy / l; } else if (qx > qy) { gu = 1; gv = 0; } else { gu = 0; gv = 1; }
      if (pu < 0) gu = -gu;
      if (pv < 0) gv = -gv;
    };
    const lu = V.lu, lh = V.lh, lv = V.lv, sheenAt = (0.45 * V.qx - 0.3 * V.qy) * hw;
    for (let y = y0; y <= y1; y++) {
      const yc = y + 0.5;
      for (let x = x0; x <= x1; x++) {
        const xc = x + 0.5, hc = hullCover(edges, xc, yc);
        if (hc <= 0) continue;
        const X = xc - OX, u0 = X * iA - bu, v0 = (yc - OY) * iCv + kB * X - bv, tu = u0 + dU * H, tv = v0 + dV * H;
        // The top, with its edge smoothed by its distance on screen.
        const st = sd(tu, tv);
        normal(tu, tv);
        const gx = gu * iA + gv * kB, gy = gv * iCv, tc = clamp01(0.5 - st / Math.sqrt(gx * gx + gy * gy));
        let f = (tu * 0.8 - tv * 0.6 - sheenAt) / (0.3 * hw);
        f = f < 0 ? -f : f;
        const sheen = f < 1 ? (1 - f) * (1 - f) * (1 + 2 * f) * 0.22 : 0;
        const top = shade(PAT_TOP, 0.2 + 0.5 * lh - 0.08 * (tu / hw + tv / hd) + sheen);
        let col = top;
        if (tc < hc) {
          // The side the line of sight meets first: the highest point of it from 0 to H inside the footprint.
          let lo = 0, hi = H;
          if (sd(u0, v0) > 0) {
            let a = 0, b = H;
            for (let i = 0; i < 10; i++) { const m1 = a + (b - a) / 3, m2 = b - (b - a) / 3; if (sd(u0 + dU * m1, v0 + dV * m1) < sd(u0 + dU * m2, v0 + dV * m2)) b = m2; else a = m1; }
            lo = (a + b) / 2;
          }
          for (let i = 0; i < 10; i++) { const m = (lo + hi) / 2; if (sd(u0 + dU * m, v0 + dV * m) <= 0) lo = m; else hi = m; }
          normal(u0 + dU * lo, v0 + dV * lo);
          const dot = gu * lu + gv * lv, side = shade(PAT_SIDE, 0.22 + 0.55 * (dot > 0 ? dot : 0) + 0.25 * (lo / H));
          col = tc > 0 ? blend(side, top, tc / hc) : side;
        }
        // Behind the near rim, where the rim is in front.
        let a = hc;
        const uL = u0 + bu + dU * WALL_H, vL = v0 + bv + dV * WALL_H;
        if (vL > 0) { const rL = uL * uL + vL * vL; a *= rL <= RT_IN ? 1 : rL >= RT_OUT ? 0 : cover(V, uL, vL, rL, WALL_R); }
        if (a > 0) buf[y * SIZE + x] = a >= 1 ? col : blend(buf[y * SIZE + x], col, a);
      }
    }
  }

  // The handle: a bracket under the near lip and a dark tapered bar rising towards the viewer, which swing with the pan.
  const BRACKET = [-21, 21, 3, 19, 284, 306];  // u from, to; h from, to; v from, to
  function drawHandle(buf, V) {
    const uT = V.dU * WALL_H, vT = V.dV * WALL_H;
    const behindLip = (xc, yc) => {  // how much of the pixel the lip and all inside it leave showing
      const X = xc - OX, uL = X * V.iA + uT, vL = (yc - OY) * V.iCv + V.kB * X + vT, rL = uL * uL + vL * vL;
      return 1 - (rL <= RO_IN ? 1 : rL >= RO_OUT ? 0 : cover(V, uL, vL, rL, LIP_R));
    };
    const [bu0, bu1, bh0, bh1, bv0, bv1] = BRACKET, box = [], lid = [];
    for (const u of [bu0, bu1]) for (const v of [bv0, bv1]) { box.push(project(V, u, bh0, v), project(V, u, bh1, v)); lid.push(project(V, u, bh1, v)); }
    const boxEdges = hullEdges(box), lidEdges = hullEdges(lid), [x0, y0, x1, y1] = bboxOf(box);
    const front = shade(METAL, 0.25 + 0.6 * Math.max(0, V.lv)), lidCol = shade(METAL, 0.25 + 0.7 * Math.max(0, V.lh));
    for (let y = y0; y <= y1; y++) {
      for (let x = x0; x <= x1; x++) {
        const xc = x + 0.5, yc = y + 0.5, c = hullCover(boxEdges, xc, yc);
        if (c <= 0) continue;
        const l = hullCover(lidEdges, xc, yc), col = l > 0 ? blend(front, lidCol, l) : front, a = c * behindLip(xc, yc);
        if (a > 0) buf[y * SIZE + x] = blend(buf[y * SIZE + x], col, a);
      }
    }
    // The bar: its axis from P to Q on screen, its half-width at each end the reach of its flattened section across it.
    const [px, py] = project(V, 0, ARM_H, ARM_V), [qx, qy] = project(V, 0, ARM_H + ARM_L * ARM_SIN, ARM_V + ARM_L * ARM_COS);
    const dx = qx - px, dy = qy - py, len2 = dx * dx + dy * dy, len = Math.sqrt(len2), nx = -dy / len, ny = dx / len;
    const half = r => {
      const a = V.A * r * nx + V.Bu * r * ny;  // the section's width, across
      const f = r * ARM_FLAT, b = V.Hx * f * ARM_COS * nx + (V.Hh * f * ARM_COS - V.Cv * f * ARM_SIN) * ny;  // and its height
      return Math.sqrt(a * a + b * b);
    };
    const w0 = half(ARM_R0), w1 = half(ARM_R1);
    const [ax0, ay0, ax1, ay1] = bboxOf([[px + nx * w0, py + ny * w0], [px - nx * w0, py - ny * w0], [qx - w1, qy - w1], [qx + w1, qy + w1]]);
    for (let y = ay0; y <= ay1; y++) {
      for (let x = ax0; x <= ax1; x++) {
        const xc = x + 0.5, yc = y + 0.5, rx = xc - px, ry = yc - py, t = (rx * dx + ry * dy) / len2;
        let e = rx * nx + ry * ny, w, c;
        if (t > 1) {
          const sx = xc - qx, sy = yc - qy;
          w = w1; e = sx * nx + sy * ny; c = clamp01(w1 - Math.sqrt(sx * sx + sy * sy) + 0.5);
        } else {
          w = w0 + (w1 - w0) * (t > 0 ? t : 0);
          c = clamp01(w - (e < 0 ? -e : e) + 0.5);
          if (t < 0) c *= clamp01(0.5 + t * len);
        }
        if (c <= 0) continue;
        const s = e / w, s2 = s * s > 1 ? 1 : s * s, g = (s - 0.42) / 0.2;
        const bright = 0.1 + 0.45 * (1 - s2) + (g * g < 1 ? 0.55 * (1 - g * g) : 0);
        buf[y * SIZE + x] = blend(buf[y * SIZE + x], shade(HANDLE, bright), c);
      }
    }
  }

  // ---- The bar along the top ----
  function rect(buf, x, y, w, h, colour) {
    const x0 = Math.max(0, x), x1 = Math.min(SIZE, x + w), y0 = Math.max(0, y), y1 = Math.min(SIZE, y + h);
    for (let yy = y0; yy < y1; yy++) buf.fill(colour, yy * SIZE + x0, yy * SIZE + x1);
  }
  // Text: the Nunito ExtraBold font baked into pixels, as games/juggle-desk/juggle-desk.js has it (SIL Open Font
  // License), with the sizes and characters this game uses. A glyph is [advance, x and y offsets from the line's top
  // left, width, height, its rows in hex digits, a bit a pixel].
  const FONT = {"18":{"ascent":19,"height":26,"glyphs":{" ":[5,0,0,0,0,""],"0":[11,1,6,10,13,"1e07f0738e18e1ce1ce1ce1ce1ce187387f01e0"],"1":[11,2,6,9,13,"1807c0fc0fc01c01c01c01c01c01c01c0ff8ff8"],"2":[11,1,6,9,13,"3e0ff04780380380700700e01c03807007f87f8"],"3":[11,1,6,9,13,"3e0ff04780380703e03f0038038038c78ff07e0"],"4":[11,1,6,9,13,"0600f00f01f03f0370670c70ff8ff8070070060"],"5":[11,1,6,9,13,"ff0ff0e00e00e00fe0ff0e70038038c70ff07c0"],"6":[11,1,6,10,13,"1f03f8708600e00ef0ff8f38e1ce1c7383f81e0"],"7":[11,1,6,9,13,"ff8ff80380380700700e01e01c0380380700300"],"8":[11,1,6,10,13,"3f07f8f3ce1c7387f07f8e38e1ce1ce387f83f0"],"9":[11,1,6,10,13,"3e07f0e38e38e3ce3c7fc3dc018038438ff03c0"],":":[5,1,10,3,9,"cec000cec"],"A":[14,1,6,12,13,"0600f00f01f01b839831c70c7feffee07c07c03"],"B":[13,1,6,11,13,"ff0ff8e1ce1ce1ce1cff8ffce1ce0ee1effcff8"],"C":[12,1,6,10,13,"0f83fc78c600e00e00e00e00e0060078c3fc0f8"],"D":[14,1,6,12,13,"ff0ffce1ee0ee06e07e07e07e06e0ee1effcff0"],"E":[11,1,6,9,13,"ff8ff8e00e00e00e00ff0ff0e00e00e00ff8ff8"],"F":[10,1,6,8,13,"ffffe0e0e0e0ffffe0e0e0e0c0"],"G":[14,1,6,12,13,"0fc3fe784700e00e00e3ee3fe077077873ff0fc"],"H":[14,1,6,12,13,"c06e07e07e07e07ffffffe07e07e07e07e07c06"],"I":[5,1,6,3,13,"ceeeeeeeeeeec"],"J":[7,0,6,6,13,"181c1c1c1c1c1c1c1c1c1cf8f0"],"K":[12,1,6,10,13,"c0ce1ce38e70ee0fc0fc0fe0ef0e78e3ce1cc0c"],"L":[11,1,6,9,13,"c00e00e00e00e00e00e00e00e00e00e00ff8ff8"],"M":[15,1,6,13,13,"c018e038f078f078f8f8f8f8edb8efb8e738e738e238e038c018"],"N":[13,1,6,11,13,"c06e0ef0ef8ef8efceeeee7ee3ee3ee1ee0ec06"],"O":[15,1,6,13,13,"0f803fe078e07070e030e038e038e038e030707078f03fe00f80"],"P":[12,1,6,10,13,"ff0ff8e1ce1ce1ce1cff8ff0e00e00e00e00c00"],"Q":[15,1,6,13,16,"0f803fe078e07070e030e038e038e038e030707078f03fe00fc000e000700070"],"R":[12,1,6,10,13,"ff0ff8e1ce1ce1ce1cff8ff0e78e38e3ce1cc0c"],"S":[12,1,6,10,13,"1f07f8e18e00e00fe07f81fc01c01cc1cff83f0"],"T":[12,0,6,12,13,"ffffff0e00e00e00e00e00e00e00e00e00e0060"],"U":[13,1,6,11,13,"c06e0ee0ee0ee0ee0ee0ee0ee0ee0e71c7fc1f0"],"V":[13,0,6,13,13,"6010e03870307070386038e018e01dc01dc00f800f8007000700"],"W":[20,1,6,18,13,"c0c0ce0e0ce1e1ce1e1c71f1873f38333383b3b03f3f01e1f01e1e01e0e00c0c0"],"X":[13,1,6,11,13,"c0ce1e71c7b83f01f01e01f03f8738f1ce0ec0c"],"Y":[11,0,6,10,13,"c0ce1c71c7b83f01f00e00e00e00e00e00e00c0"],"Z":[12,1,6,10,13,"ff8ffc0380780700e01e03c0380700f00ffcffc"],"%":[18,1,6,16,13,"38307c70ee60eee0eec0ef9c7fbe3b77077706770e770c3e181c"]}},"44":{"ascent":45,"height":61,"glyphs":{" ":[12,0,0,0,0,""],"A":[33,1,14,31,31,"000380000007e000000fe000001ff000001ff000003ff800003ff800007ffc00007efc00007e7e0000fc7e0000fc7f0001f83f0001f83f8003f01f8003f01f8007f00fc007e00fc00fe00fe00fffffe01ffffff01ffffff03ffffff83ffffff87f0001fc7f0001fc7e0000fefe0000fefc00007efc00007e7800003c"],"B":[31,3,14,26,31,"3fffc007ffff80fffffc0fffffe0ffffff0fe00ff0fe007f8fe003f8fe003f8fe003f8fe003f0fe007f0fe00fe0fffffe0fffff80fffff80fffffe0ffffff0fe007f8fe003f8fe001f8fe001fcfe001fcfe001fcfe003f8fe007f8ffffff8ffffff0fffffe07ffffc03fffe00"],"C":[29,2,14,26,31,"001ff0000fffe003ffff007ffff80fffffc1fffffc3ff01f83fc00707f800007f000007f00000fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe000007f000007f000007f800003fc00303ff01f81fffffc0fffffc07ffff803ffff000fffe0001ff00"],"D":[34,3,14,29,31,"3fff80007ffff000fffffc00ffffff00ffffff80fe00ffc0fe003fc0fe001fe0fe000fe0fe0007f0fe0007f0fe0003f0fe0003f0fe0003f8fe0003f8fe0003f8fe0003f8fe0003f8fe0003f0fe0007f0fe0007f0fe0007f0fe000fe0fe001fe0fe003fc0fe00ffc0ffffff80ffffff00fffffc007ffff0003fff8000"],"E":[26,3,14,21,31,"3ffff87ffff8fffff8fffff8fffff8fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fffff0fffff0fffff0fffff0fffff0fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fffff8fffff8fffff87ffff83ffff8"],"F":[25,3,14,21,31,"3ffff87ffff8fffff8fffff8fffff0fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000ffffe0fffff0fffff0fffff0ffffe0fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe00007c0000380000"],"G":[33,2,14,28,31,"001ff8000ffff003ffffc07ffffe0fffffe1fffffe3ff00fc3fc00187f800007f000007f00000fe00000fe00000fe00ffefe01ffffe01ffffe01ffffe00ffffe0003ffe0003f7f0003f7f0003f7f8003f3fc003f3ff807f1ffffff0ffffff07fffff01ffffe007fffc000ffc0"],"H":[34,3,14,28,31,"380001c7c0003efe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffffffffffffffffffffffffffffffffffffffffffffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffc0003e780001e"],"I":[13,3,14,7,31,"387cfefefefefefefefefefefefefefefefefefefefefefefefefefefefc78"],"J":[16,-1,14,14,31,"00f000f801fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc03f807f87ff8fff0ffe0ffc07e00"],"K":[30,3,14,25,31,"78000f0fc001f8fe003f8fe007f0fe00ff0fe01fe0fe03fc0fe07f80fe0ff00fe1fe00fe3fc00fe7f800feff000fffe000fffc000fffc000fffe000ffff000feff800fe7fc00fe3fe00fe1ff00fe0ff80fe07fc0fe03fe0fe01ff0fe00ff8fe007f8fe003f8fc001f878000f0"],"L":[25,3,14,21,31,"780000fc0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fffff0fffff8fffff8fffff87ffff83ffff0"],"M":[39,3,14,33,31,"7800000e0fc00003f0fe00003f8ff00007f8ff00007f8ff8000ff8ff8000ff8ffc001ff8ffc003ff8ffe003ff8fff007ff8fff007ff8fff80fff8fff80fbf8fefc1fbf8fefc3f3f8fe7e3f3f8fe3f7e3f8fe3f7e3f8fe1ffc3f8fe1ff83f8fe0ff83f8fe0ff03f8fe07f03f8fe03e03f8fe03c03f8fe00003f8fe00003f8fe00003f8fc00003f07800001e0"],"N":[33,3,14,27,31,"780003cfc0007efe000feff000feff000feff800feffc00feffe00fefff00fefff00fefff80fefffc0fefefe0fefe7f0fefe3f8fefe3f8fefe1fcfefe0fefefe07ffefe03ffefe03ffefe01ffefe00ffefe007fefe007fefe003fefe001fefe000fefe000fefc0007e780003c"],"O":[35,2,14,31,31,"001ff00000fffe0003ffff0007ffffc00fffffe01ffffff03ff01ff03fc007f87f8003f87f0003fc7f0001fcfe0001fcfe0000fcfe0000fefe0000fefe0000fefe0000fefe0000fefe0000fcfe0001fc7f0001fc7f0003fc7f8003f83fc007f83ff01ff01fffffe00fffffe007ffffc003ffff0000fffc00001ff000"],"P":[29,3,14,25,31,"3fffc007ffff80fffffc0fffffe0ffffff0fe00ff0fe007f8fe003f8fe003f8fe003f8fe003f8fe003f8fe007f8fe00ff0ffffff0fffffe0fffffc0fffff80ffffc00fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe000007c000007800000"],"Q":[35,2,14,31,39,"001ff00000fffe0003ffff0007ffffc00fffffe01ffffff03ff01ff03fc007f87f8003f87f0003fc7f0001fcfe0001fcfe0000fcfe0000fefe0000fefe0000fefe0000fefe0000fefe0000fcfe0001fc7f0001fc7f0003fc7f8003f83fc007f83ff01ff01fffffe00fffffe007ffffc003ffff0000ffff00001fff8000003fc000001fe000000fe000000ff0000007f0000003f8000003f8000001f0"],"R":[31,3,14,25,31,"3fffc007ffff80fffffc0fffffe0ffffff0fe00ff0fe007f8fe003f8fe003f8fe003f8fe003f8fe003f8fe007f8fe00ff0ffffff0fffffe0fffffc0fffff80ffffe00fe07f00fe03f80fe03fc0fe01fe0fe00fe0fe00ff0fe007f0fe007f8fe003f8fe003f87c001f878000f0"],"S":[28,2,14,25,31,"007fc0003fff8007fffe00fffff01fffff03fffff03fc07f07f800e07f000007f000007f000007f800003fc00003ffe0001fffe000ffff8003fffe0007fff00003ff000007f800003f800003f800003f878003f8ff00ff8ffffff0ffffff07ffffe03ffffc00ffff0000ff800"],"T":[28,0,14,28,31,"7fffffeffffffffffffffffffffffffffff7fffffe001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001f800000f000"],"U":[33,3,14,27,31,"780003cfc0007efe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fe7f001fc7f803fc7fe0ffc3fffff83fffff81fffff007fffe003fff80007fc00"],"V":[32,1,14,30,31,"78000078fc0000fcfc0000fcfe0001fcfe0001fc7f0003f87f0003f83f8003f03f8007f03fc007f01fc00fe01fc00fe00fe01fc00fe01fc007f03f8007f03f8003f83f0003f87f0001fc7e0001fcfe0000fcfc0000fffc0000fffc00007ff800007ff800003ff000003ff000001fe000001fe000000fc00000078000"],"W":[49,2,14,46,31,"780007800070fc000fc000f8fc000fc001fcfe001fc001f8fe001fe001f87f001fe003f87f003fe003f07f003ff003f03f807ff007f03f807ff807e03f807ff80fe01fc0fdf80fe01fc0fdfc0fc00fc0fcfc1fc00fe1f8fc1f800fe1f8fe1f8007e1f07e3f8007f3f07e3f0007f3f03f3f0003f7e03f7f0003ffe03f7e0003ffe01ffe0001ffc01ffc0001ffc01ffc0000ffc00ffc0000ff800ff80000ff800ff800007f0007f800007f0007f000003f0003f000001e0001e000"],"X":[30,2,14,26,31,"7800070fc001f8fe001fcff003f87f007f87f80ff03fc0fe01fe1fe00fe3fc00ff7f8007fff0003fff0001ffe0001ffc0000ff800007f80000ffc0001ffc0003ffe0003fff0007fff800ff3f801fe3fc01fc1fe03fc0ff07f807f8ff007f8fe003fcfe001fcfc000fc7800078"],"Y":[27,1,14,25,31,"7000070fc001f8fc001f8fe003f8ff007f87f80ff07f80fe03fc1fe01fe3fc00fe3f800ff7f0007fff0003ffe0003ffc0001ffc0000ff800007f000007f000007f000007f000007f000007f000007f000007f000007f000007f000007f000007f000007f000003e000003c000"],"Z":[28,2,14,25,31,"7ffffe0ffffff0ffffff0ffffff0ffffff07fffff00001fe00003fc00007f800007f80000ff00001fe00003fc00003fc00007f80000ff00001fe00003fc00003fc00007f80000ff00001fe00001fe00003fc00007f80000ffffff0ffffff8ffffff8ffffff8ffffff87fffff0"]}}};
  const MASKS = {};
  for (const [size, f] of Object.entries(FONT)) {
    MASKS[size] = {};
    for (const [ch, [, , , w, h, bits]] of Object.entries(f.glyphs)) {
      const digits = (w + 3) >> 2, mask = new Uint8Array(w * h);
      for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) mask[j * w + i] = (parseInt(bits[j * digits + (i >> 2)] || "0", 16) >> (3 - (i & 3))) & 1;
      MASKS[size][ch] = mask;
    }
  }
  const glyphOf = (size, ch) => (FONT[size].glyphs[ch] ? ch : " ");
  const textWidth = (str, size) => { let w = 0; for (const ch of str) w += FONT[size].glyphs[glyphOf(size, ch)][0]; return w; };
  function text(buf, str, x, y, size, colour, align = "left") {
    if (align === "center") x -= Math.floor(textWidth(str, size) / 2);
    else if (align === "right") x -= textWidth(str, size);
    for (const ch of str) {
      const key = glyphOf(size, ch), [adv, ox, oy, w, h] = FONT[size].glyphs[key], mask = MASKS[size][key];
      for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) if (mask[j * w + i]) buf[(y + oy + j) * SIZE + x + ox + i] = colour;
      x += adv;
    }
  }
  // On the bar, each figure 12 px after its label: "BUTTERED" from x 32, and "TIME LEFT" before the clock, M:SS
  // (every digit as wide), which ends at x 736.
  const SHARE_X = 32 + textWidth("BUTTERED", 18) + 12, CLOCK_X = 736 - textWidth("0:00", 18) - 12 - textWidth("TIME LEFT", 18);
  // A card in the middle of the pan, with a few words on it.
  function card(buf, words) {
    rect(buf, OX - 230, OY - 70, 460, 140, W.cardEdge);
    rect(buf, OX - 226, OY - 66, 452, 132, W.card);
    text(buf, words, OX, OY - 29, 44, W.cardText, "center");
  }

  // Seeded PRNG so a seed always gives the same start.
  function mulberry32(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // The cells of the floor: those with their centre within R of the pan's centre.
  const floorCell = new Uint8Array(N * N);
  let FLOOR_CELLS = 0;
  for (let j = 0; j < N; j++) {
    for (let i = 0; i < N; i++) {
      const dx = i * CELL + 2 - R, dy = j * CELL + 2 - R;
      if (dx * dx + dy * dy <= R * R) { floorCell[j * N + i] = 1; FLOOR_CELLS++; }
    }
  }

  class ButterPan {
    reset(seed) {
      const rand = mulberry32(seed);
      let ox, oy;
      do { ox = Math.floor(rand() * (2 * START + 1)) - START; oy = Math.floor(rand() * (2 * START + 1)) - START; } while (ox * ox + oy * oy > START * START);
      this.startX = CX + ox; this.startY = CY + oy;  // where the butter started, a whole pixel
      this.x = this.startX; this.y = this.startY;    // the butter's centre, px
      this.vx = 0; this.vy = 0;                      // and its velocity, px/s
      this.tiltX = 0; this.tiltY = 0;                // the pan's tilt, the way the butter flows, of length 0 to 1
      this.targetX = 0; this.targetY = 0;            // the tilt the keys ask for
      this.held = new Set();                         // the arrow keys held after the last frame
      this.active = [];                              // the arrow keys held or pressed on the last frame
      this.pointer = null;                           // the pointer's last known position, [x, y] px
      this.dragging = false;                         // the left button is held, so the drag sets the tilt
      this.dragFrom = null;                          // where the drag began, [x, y] px
      this.clickPoint = null;                        // the point of the floor pressed, [x, y] in the simulation's px, kept from the press
      this.dragActive = false;                       // the pointer has strayed beyond CLICK_SLOP since the press: a drag, not a click
      this.frame = 0;
      this.done = false;
      this.covered = new Uint8Array(N * N);          // 1 for a buttered floor cell, by j * 128 + i
      this.coveredCells = 0;
      this.hintFrom = null;                          // the frame 99% of the floor was buttered
      this.arrowsCount = true;                       // the arrows counted on the last frame: no drag set the tilt
      this._dist = new Float32Array(NP * NP).fill(DIST_CAP); this._traced = 0;  // the butter's path, for the drawing alone
      this._film = new Float32Array(NP * NP); this._filmAt = -1;  // the film's grid, made again as they change
      this._glow = new Float32Array(NP * NP); this._glowAt = -1;  // and the hint's glow
      this.milestones = Object.fromEntries(MILESTONES.map(id => [id, null]));  // id: the frame it was first reached
      this.coat(this.x, this.y, this.x, this.y);    // the butter coats the spot it is set down on
      this.trace(this.x, this.y, this.x, this.y);
    }

    get floorCells() { return FLOOR_CELLS; }
    get score() { return Math.floor(100 * this.coveredCells / FLOOR_CELLS); }
    get hinting() { return this.hintFrom !== null && this.frame - this.hintFrom >= HINT_FRAMES && this.coveredCells < FLOOR_CELLS; }

    // Butter floor cell k (j * 128 + i), if it is not already.
    butterCell(k) {
      if (!floorCell[k] || this.covered[k]) return;
      this.covered[k] = 1;
      this.coveredCells++;
    }

    // Butter every floor cell whose centre is within COAT_R of the segment from (ax, ay) to (bx, by).
    coat(ax, ay, bx, by) {
      const vx = bx - ax, vy = by - ay, len2 = vx * vx + vy * vy;
      const i0 = Math.max(0, Math.floor((Math.min(ax, bx) - COAT_R - GX) / CELL)), i1 = Math.min(N - 1, Math.floor((Math.max(ax, bx) + COAT_R - GX) / CELL));
      const j0 = Math.max(0, Math.floor((Math.min(ay, by) - COAT_R - GY) / CELL)), j1 = Math.min(N - 1, Math.floor((Math.max(ay, by) + COAT_R - GY) / CELL));
      for (let j = j0; j <= j1; j++) {
        const cy = GY + j * CELL + 2;
        for (let i = i0; i <= i1; i++) {
          const k = j * N + i;
          if (!floorCell[k] || this.covered[k]) continue;
          const cx = GX + i * CELL + 2;
          let t = len2 > 0 ? ((cx - ax) * vx + (cy - ay) * vy) / len2 : 0;
          t = t < 0 ? 0 : t > 1 ? 1 : t;
          const ex = ax + t * vx - cx, ey = ay + t * vy - cy;
          if (ex * ex + ey * ey <= COAT_R * COAT_R) this.butterCell(k);
        }
      }
    }

    // The butter's path, for the drawing alone: each node of the film's grid, the cells' centres and a border of one
    // cell round them, keeps its least distance to the path, up to DIST_CAP px, so the film's edge can be drawn as a
    // smooth curve, which the centres of the cells buttered are inside and those of the others outside.
    trace(ax, ay, bx, by) {
      const vx = bx - ax, vy = by - ay, len2 = vx * vx + vy * vy, m = COAT_R + 10, d = this._dist;
      const i0 = Math.max(0, Math.floor((Math.min(ax, bx) - m - GX + 2) / CELL)), i1 = Math.min(NP - 1, Math.ceil((Math.max(ax, bx) + m - GX + 2) / CELL));
      const j0 = Math.max(0, Math.floor((Math.min(ay, by) - m - GY + 2) / CELL)), j1 = Math.min(NP - 1, Math.ceil((Math.max(ay, by) + m - GY + 2) / CELL));
      let changed = false;
      for (let j = j0; j <= j1; j++) {
        const cy = GY - 2 + j * CELL;
        for (let i = i0; i <= i1; i++) {
          const cx = GX - 2 + i * CELL;
          let t = len2 > 0 ? ((cx - ax) * vx + (cy - ay) * vy) / len2 : 0;
          t = t < 0 ? 0 : t > 1 ? 1 : t;
          const ex = ax + t * vx - cx, ey = ay + t * vy - cy, e = Math.sqrt(ex * ex + ey * ey), k = j * NP + i;
          if (e < d[k]) { d[k] = e; changed = true; }
        }
      }
      if (changed) this._traced++;
    }

    // Advance one frame with this frame's action.
    step(action) {
      if (this.done) return;
      // The arrows that count this frame: those held, and those pressed, even if released again within it.
      const down = (action.keys_down || []).filter(k => k in ARROWS);
      for (const k of down) this.held.add(k);
      for (const k of action.keys_up || []) this.held.delete(k);
      this.active = KEYS.filter(k => this.held.has(k) || down.includes(k));
      // A left press starts a drag from where the pointer is, which, while the button is held, sets the tilt in place
      // of the arrows: the pointer's offset from that point, over DRAG_FULL px. As with the arrows, a press counts on
      // its own frame even if the release comes in the same frame, and a release counts from its own frame on.
      if (action.mouse) this.pointer = [action.mouse[0], action.mouse[1]];
      const pressed = (action.mouse_down || []).includes("left");
      if (pressed) { this.dragging = true; this.dragFrom = null; this.dragActive = false; }
      if (this.dragging && !this.dragFrom && this.pointer) {  // at the press, or at the first sight of the pointer after it
        this.dragFrom = this.pointer.slice();
        // The point of the floor drawn under the pixel pressed, at the tilt on screen, kept for the rest of the press.
        this.clickPoint = this.unproject(this.dragFrom[0] + 0.5, this.dragFrom[1] + 0.5);
      }
      let tx = 0, ty = 0;
      if (this.dragging && this.dragFrom) {
        const ox = this.pointer[0] - this.dragFrom[0], oy = this.pointer[1] - this.dragFrom[1];
        if (ox * ox + oy * oy > CLICK_SLOP * CLICK_SLOP) this.dragActive = true;
        if (this.dragActive) { tx = ox / DRAG_FULL; ty = oy / DRAG_FULL; }
        else {
          // A click: full tilt from the butter towards the point pressed.
          const cx = this.clickPoint[0] - this.x, cy = this.clickPoint[1] - this.y, d = Math.sqrt(cx * cx + cy * cy);
          if (d > CLICK_NEAR) { tx = cx / d; ty = cy / d; }
        }
      }
      if ((action.mouse_up || []).includes("left")) { this.dragging = false; this.dragFrom = null; this.clickPoint = null; this.dragActive = false; }
      this.arrowsCount = !this.dragging && !pressed;
      if (!this.dragging && !pressed) {
        tx = 0; ty = 0;
        for (const k of this.active) { tx += ARROWS[k][0]; ty += ARROWS[k][1]; }
      }
      const m = Math.sqrt(tx * tx + ty * ty);
      if (m > 1) { tx /= m; ty /= m; }
      this.targetX = tx; this.targetY = ty;
      // The pan's tilt follows, with a lag.
      this.tiltX += (tx - this.tiltX) * TILT_F;
      this.tiltY += (ty - this.tiltY) * TILT_F;

      // The butter slides downhill, slowed by its drag; at the wall it is put back just inside and loses its speed
      // into the wall, keeping its speed along it.
      const ax = this.x, ay = this.y;
      for (let s = 0; s < SUBSTEPS; s++) {
        this.vx = (this.vx + this.tiltX * GRAVITY * DT) * DAMP_F;
        this.vy = (this.vy + this.tiltY * GRAVITY * DT) * DAMP_F;
        let nx = this.x + this.vx * DT, ny = this.y + this.vy * DT;
        const dx = nx - CX, dy = ny - CY, d2 = dx * dx + dy * dy;
        if (d2 > LIMIT * LIMIT) {
          const d = Math.sqrt(d2), ux = dx / d, uy = dy / d;  // outward
          nx = CX + ux * LIMIT; ny = CY + uy * LIMIT;
          const vn = this.vx * ux + this.vy * uy;
          if (vn > 0) { this.vx -= (1 + BOUNCE) * vn * ux; this.vy -= (1 + BOUNCE) * vn * uy; }
          this.reach("wall_reached");
        }
        this.x = nx; this.y = ny;
      }
      this.coat(ax, ay, this.x, this.y);
      this.trace(ax, ay, this.x, this.y);
      const mx = this.x - this.startX, my = this.y - this.startY;
      if (mx * mx + my * my >= CELL * CELL) this.reach("butter_moved");
      for (const [id, share] of Object.entries(SHARES)) if (this.score >= share) this.reach(id);
      if (this.hintFrom === null && 100 * this.coveredCells >= 99 * FLOOR_CELLS) this.hintFrom = this.frame + 1;
      this.frame++;
      if (this.coveredCells >= FLOOR_CELLS || this.frame >= EPISODE_FRAMES) this.done = true;
    }

    // Reached inside step(), before the frame count goes up: on the frame step produces.
    reach(id) { if (this.milestones[id] === null) this.milestones[id] = this.frame + 1; }

    // The pat of butter and its melted pool, which shrink as the floor is buttered, as in the reference game, where the
    // pat, of `left` its size, is gone when the whole floor is buttered. In the simulation's px: the pool is a disc of
    // radius pr round the butter's centre (px, py), to 1/8 px, and the pat a box w across, d deep and h tall, its
    // corners rounded by rr, standing at (cx, cy): the butter's centre, brought no nearer the wall than half the box's
    // diagonal, to 1/8 px.
    butterLook() {
      const prog = this.coveredCells / FLOOR_CELLS, u = Math.max(0, (prog - 0.05) / 0.95);
      const left = Math.sqrt(Math.max(0, 1 - u)), thin = u * u * (3 - 2 * u), eighth = t => Math.round(t * 8) / 8;
      const look = { px: eighth(this.x), py: eighth(this.y), pr: 48 * (1 - 0.14 * thin), w: 0, d: 0, h: 0, rr: 0, cx: 0, cy: 0 };
      if (this.coveredCells >= FLOOR_CELLS) return look;
      look.w = 80.84 * left; look.d = 56.59 * left; look.h = 32.34 * left * (1 - 0.4 * (1 - left)); look.rr = 8.08 * left;
      const reach = Math.sqrt(look.w * look.w + look.d * look.d) / 2;
      let bx = look.px, by = look.py;
      const dx = bx - CX, dy = by - CY, dist = Math.sqrt(dx * dx + dy * dy), most = R - reach;
      if (dist > most) { bx = CX + dx * most / dist; by = CY + dy * most / dist; }
      look.cx = eighth(bx); look.cy = eighth(by);
      return look;
    }

    // The arrow keys that count, so none while a drag sets the tilt: for debugging, as nothing draws them.
    litKeys() { return this.arrowsCount ? KEYS.filter(k => this.active.includes(k)) : []; }

    // The projection the frame is drawn with, from the tilt to 1/1024. project() takes a point in the simulation's
    // coordinates, px with the floor's centre at (384, 404), and a height above the floor, and gives where it is drawn
    // on screen; unproject() takes a point on screen and gives the point of the floor's plane drawn there. The pixel
    // (x, y) has its centre at (x + 0.5, y + 0.5).
    view() { return view(Math.round(this.tiltX * TILT_STEPS) / TILT_STEPS, Math.round(this.tiltY * TILT_STEPS) / TILT_STEPS); }
    project(u, v, h = 0) { return project(this.view(), u - CX, h, v - CY); }
    unproject(sx, sy) { const V = this.view(), X = sx - OX; return [X * V.iA + CX, (sy - OY) * V.iCv + V.kB * X + CY]; }

    // The film's grid: the distances to the butter's path, where a floor cell's is brought below COAT_R - 0.75 if it
    // is buttered and above COAT_R + 0.75 if not, and all within 6 px of COAT_R, so every cell shows as it is scored,
    // cells buttered by hand included; a node off the floor counts as buttered if a floor cell beside it is, and as
    // bare if not, so the film runs up to the wall exactly where the cells along it are buttered.
    filmGrid() {
      if (this._filmAt === this._traced * 65536 + this.coveredCells) return this._film;
      const f = this._film, d = this._dist;
      for (let j = -1; j <= N; j++) {
        for (let i = -1; i <= N; i++) {
          const P = (j + 1) * NP + i + 1;
          let v = d[P], inside;
          if (i >= 0 && j >= 0 && i < N && j < N && floorCell[j * N + i]) inside = this.covered[j * N + i] === 1;
          else {
            inside = false;
            for (let jj = Math.max(0, j - 1); jj <= Math.min(N - 1, j + 1) && !inside; jj++) {
              for (let ii = Math.max(0, i - 1); ii <= Math.min(N - 1, i + 1); ii++) if (this.covered[jj * N + ii]) { inside = true; break; }
            }
          }
          // Within 6 px of COAT_R, where the edge is drawn, a distance is the path's own; cells buttered by hand, which
          // have none, then show as their cells.
          if (inside) v = v > COAT_R - 0.75 ? COAT_R - 0.75 : v < COAT_R - 6 ? COAT_R - 6 : v;
          else v = v < COAT_R + 0.75 ? COAT_R + 0.75 : v > COAT_R + 6 ? COAT_R + 6 : v;
          f[P] = v;
        }
      }
      this._filmAt = this._traced * 65536 + this.coveredCells;
      return f;
    }

    // The hint's glow on the same grid: round each bare cell, 1 at its centre and nothing 19 px away.
    glowGrid() {
      if (this._glowAt === this.coveredCells) return this._glow;
      const g = this._glow;
      g.fill(0);
      for (let k = 0; k < N * N; k++) {
        if (!floorCell[k] || this.covered[k]) continue;
        const i = k % N, j = Math.floor(k / N);
        for (let dj = -5; dj <= 5; dj++) {
          for (let di = -5; di <= 5; di++) {
            const ii = i + di + 1, jj = j + dj + 1, v = GLOW[(dj + 5) * 11 + di + 5];
            if (ii >= 0 && jj >= 0 && ii < NP && jj < NP && v > g[jj * NP + ii]) g[jj * NP + ii] = v;
          }
        }
      }
      this._glowAt = this.coveredCells;
      return g;
    }

    // Everything the picture depends on; if it is unchanged, so is the frame.
    renderKey() {
      const left = EPISODE_FRAMES - this.frame;
      return JSON.stringify([Math.round(this.tiltX * TILT_STEPS), Math.round(this.tiltY * TILT_STEPS), this.butterLook(), this.coveredCells, this._traced,
        Math.ceil(left / FPS), this.hinting, this.done]);
    }

    draw(buf) {
      const V = this.view(), look = this.butterLook();
      buf.set(BG);
      drawPan(buf, V, this.filmGrid(), this.hinting ? this.glowGrid() : null, look);
      drawPat(buf, V, look);
      drawHandle(buf, V);

      // The bar along the top: the share buttered on the left and the time left on the right, each with its label.
      rect(buf, 0, 0, SIZE, 56, W.hud);
      rect(buf, 0, 56, SIZE, 3, W.hudEdge);
      text(buf, "BUTTERED", 32, 16, 18, W.label);
      text(buf, `${this.score}%`, SHARE_X, 16, 18, W.value);
      const secs = Math.ceil((EPISODE_FRAMES - this.frame) / FPS);
      text(buf, "TIME LEFT", CLOCK_X, 16, 18, W.label);
      text(buf, `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`, 736, 16, 18, W.value, "right");

      if (this.done) card(buf, this.coveredCells >= FLOOR_CELLS ? "PAN BUTTERED" : "TIME UP");
    }
  }

  const canvas = document.getElementById("screen");
  const g = canvas.getContext("2d", { alpha: false });
  const image = g.createImageData(SIZE, SIZE);
  const pixels = new Uint32Array(image.data.buffer);
  const game = new ButterPan();
  const emptyAction = () => ({ mouse: null, mouse_down: [], mouse_up: [], keys_down: [], keys_up: [] });
  const params = new URLSearchParams(location.search);
  const toCanvas = params.get("output") !== "rgb";  // the headless engine reads the pixels and never shows the canvas

  // The contract a driver (for example framework.browser.BrowserGame) uses in step mode.
  // state().changed is false when the frame is identical to the previous one.
  let lastKey = null;
  const redraw = () => {
    const key = game.renderKey(), changed = key !== lastKey;
    if (changed) { game.draw(pixels); lastKey = key; if (toCanvas) g.putImageData(image, 0, 0); }
    return changed;
  };
  // RGB bytes of a rectangle of the frame.
  const rgbOf = (x0, y0, w, h) => {
    const rgba = image.data, out = new Uint8Array(w * h * 3);
    for (let y = 0, j = 0; y < h; y++) {
      for (let i = ((y0 + y) * SIZE + x0) * 4, end = i + w * 4; i < end; i += 4, j += 3) { out[j] = rgba[i]; out[j + 1] = rgba[i + 1]; out[j + 2] = rgba[i + 2]; }
    }
    return out;
  };
  const base64 = bytes => {
    let s = "";
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(s);
  };
  let previous = null;  // the frame as of the last delta
  // Only the rectangle that changed since the last delta, or null.
  const delta = () => {
    let x0 = 0, y0 = 0, x1 = SIZE - 1, y1 = SIZE - 1;
    if (previous) {
      x0 = SIZE; y0 = SIZE; x1 = -1; y1 = -1;
      for (let y = 0; y < SIZE; y++) {
        const row = y * SIZE;
        for (let x = 0; x < SIZE; x++) {
          if (pixels[row + x] !== previous[row + x]) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y0 === SIZE) y0 = y; y1 = y; }
        }
      }
      previous.set(pixels);
    } else previous = pixels.slice();
    if (x1 < 0) return null;
    const w = x1 - x0 + 1, h = y1 - y0 + 1;
    return { x: x0, y: y0, w, h, rgb: rgbOf(x0, y0, w, h) };
  };

  // window.realtimeEnv in step mode, once game.json has loaded, with the result published on done.
  const env = {
    fps: FPS,
    size: SIZE,
    reset(seed = 0) { game.reset(seed); lastKey = null; previous = null; return this.state(redraw()); },
    step(action) { game.step({ ...emptyAction(), ...action }); return this.state(redraw()); },
    state(changed = false) { return { frame: game.frame, score: game.score, done: game.done, changed, milestones: { ...game.milestones } }; },
    // RGB bytes of the whole frame, base64-encoded (768*768*3 bytes).
    frameRGB() { return base64(rgbOf(0, 0, SIZE, SIZE)); },
    // Only the pixels that changed since the last call: {x, y, w, h, rgb} or null, base64 or raw bytes.
    frameDelta() { const d = delta(); return d && { ...d, rgb: base64(d.rgb) }; },
    frameDeltaBytes() { return delta(); },
  };

  if (params.get("mode") === "step") {
    if (params.get("debug")) window.butterPan = game;  // lets tests look inside
    // The result's performance comes from performance.js, with game.json, loaded before the first reset (see ../result.js).
    RealtimeResult.load().then(info => {
      // Run the drawing a few times first, tilted, so the first steps after reset run as fast as the rest.
      game.reset(0);
      for (let i = 0; i < 3; i++) { game.step({ ...emptyAction(), keys_down: i ? [] : ["ArrowRight", "ArrowDown"] }); game.draw(pixels); }
      window.realtimeEnv = RealtimeResult.publish(env, info);
      window.realtimeEnv.reset(Number(params.get("seed") || 0));
    }, e => console.error(`${e.message}: the game needs its game.json in step mode`));
    return;
  }
  // People play through the player, with the same frames and timing as solvers: it takes over this page.
  if (location.protocol !== "file:") {
    const player = document.createElement("script");
    player.src = "../player.js";
    document.body.append(player);
    return;
  }

  // A person plays from a local file: Enter starts, and the arrow keys and the pointer's events are applied at the
  // next 1/24 s tick, and the game advances whether or not anything is held.
  let pending = emptyAction();
  let started = false;
  const down = new Set();
  const start = () => { started = true; game.reset(Number(params.get("seed") || Date.now() % 1e9)); pending = emptyAction(); down.clear(); };
  document.addEventListener("keydown", e => {
    if (e.key === "Enter" && (!started || game.done)) { e.preventDefault(); start(); return; }
    if (!(e.key in ARROWS)) return;
    e.preventDefault();
    if (e.repeat || down.has(e.key)) return;
    down.add(e.key);
    pending.keys_down.push(e.key);
  });
  document.addEventListener("keyup", e => {
    if (!down.delete(e.key)) return;
    pending.keys_up.push(e.key);
  });
  addEventListener("blur", () => { for (const k of down) pending.keys_up.push(k); down.clear(); });
  const toGame = e => {
    const r = canvas.getBoundingClientRect();
    return [Math.round((e.clientX - r.left) / r.width * SIZE), Math.round((e.clientY - r.top) / r.height * SIZE)];
  };
  canvas.addEventListener("pointerdown", e => {
    if (e.button !== 0 || !started) return;
    e.preventDefault();
    canvas.setPointerCapture(e.pointerId);
    pending.mouse = toGame(e);
    pending.mouse_down.push("left");
  });
  canvas.addEventListener("pointermove", e => { if (started) pending.mouse = toGame(e); });
  const release = e => {
    if (e.button !== 0 && e.type !== "pointercancel") return;
    if (!canvas.hasPointerCapture(e.pointerId)) return;
    canvas.releasePointerCapture(e.pointerId);
    pending.mouse = toGame(e);
    pending.mouse_up.push("left");
  };
  canvas.addEventListener("pointerup", release);
  canvas.addEventListener("pointercancel", release);

  game.reset(0);
  redraw();
  card(pixels, "PRESS ENTER");
  g.putImageData(image, 0, 0);

  let next = performance.now();
  function loop(now) {
    requestAnimationFrame(loop);
    if (!started) { next = now; return; }
    // Catch up if the tab fell behind, but never run more than a few frames at once.
    let n = 0;
    while (now >= next && n < 4) {
      game.step(pending);
      pending = emptyAction();
      next += 1000 / FPS;
      n++;
    }
    if (now - next > 1000) next = now;
    if (n) redraw();
  }
  requestAnimationFrame(loop);
})();
