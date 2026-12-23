// Paddle Bounce on the realtime interface: a 768x768 canvas that advances one frame every 1/24 s.
//
// Goal: bounce a ping pong ball on a paddle 5 times in a row within 45 s. The score is the most bounces in a row so
// far, up to 5. The episode ends when the ball has bounced 5 times in a row or after 45 s.
//
// Input is one action per frame, the same shape as framework.Action:
//   { mouse: [x, y] | null, mouse_down: [...], mouse_up: [...], keys_down: [...], keys_up: [...] }
// This game uses the pointer and the four arrow keys. The pointer holds the paddle by the middle of its handle, so
// the paddle's face heads for the point 146 px up and to the left of where the pointer was last moved to, and each
// arrow held moves that point 25 px a frame its way, the sum of their directions brought to a length of at most 1. The paddle follows with a lag, closing half the gap a frame, at most 64 px. A press counts on its own frame
// even if the release comes in the same frame. The buttons and the other keys do nothing.
//
// The ball drops onto the table from 1000 px above, spinning. Each time it comes down onto the paddle's face it
// bounces up again, as a table tennis ball does, to 77% of the height it fell from, and heads for a new spot 130 to
// 230 px away, picked by the seed, so the paddle has to be moved under it each time. Nothing pushes it up, so each
// bounce is lower and quicker than the last: 770 px, 593, 457 and 352 from a new ball. When it comes down beside the paddle it falls to the table, the count starts
// again from 0, and a new ball is dropped 1.25 s later, at least 200 px from the paddle. Its flight is worked out exactly, from its launch,
// so it lands just where it was sent.
//
// The picture is after the Miniclip paddle game the owner gave: the paddle seen from straight above, its handle
// towards the lower right, and the ball growing as it rises towards the camera, its shadow marking the spot below
// it. Here the paddle is held over a table tennis table on a wooden floor, drawn in Butter Pan's way: every pixel's
// colour is computed here, with its own anti-aliasing and blends, from + - * / and Math.sqrt alone, so every browser
// draws the same frame.
//
// Two ways to run:
//   index.html?mode=step    a driver calls window.realtimeEnv.reset(seed) and .step(action)
//   index.html              a person plays; from a web server the player (../player.js) takes over the page,
//                           and streams the frames from a server or runs the game in the browser; opened
//                           as a file it runs here directly with its own 24 fps clock (Enter starts, and the pointer
//                           or the arrows move the paddle)
(() => {
  "use strict";

  const FPS = 24;
  const SIZE = 768;
  const EPISODE_FRAMES = 45 * FPS;  // 45 s, 1080 frames
  const GOAL = 5;                   // bounces in a row

  // ---- The view ----
  // A camera straight above the middle of the play area, Z_CAM px above the paddle's face. A point (x, y) at height h
  // above the face is drawn at (CX + (x - CX) s, CY + (y - CY) s), where s = Z_CAM / (Z_CAM - h): on the face's own
  // plane, h = 0, the scene is drawn 1 px to 1 px, so the pointer's position is the point of the face's plane under it.
  const CX = 384, CY = 414;
  const Z_CAM = 2200;
  const TABLE_H = -60;                    // the table's top, 60 px below the paddle's face
  const TABLE_S = Z_CAM / (Z_CAM - TABLE_H);  // the table's scale on screen, 0.973
  const HUD_H = 59;                       // the bar along the top

  // ---- The ball and the paddle ----
  const GRAVITY = 2400;                   // px/s²
  const BALL_R = 22;                      // the ball's radius, px
  // Off the face it keeps BOUNCE of its speed, so it rises to BOUNCE² = 77% of the height it fell from: the ITTF's
  // rules ask a table for "a uniform bounce of about 23cm when a standard ball is dropped on to it from a height of
  // 30cm".
  const BOUNCE = Math.sqrt(0.77);
  const SERVE_H = 1000;                   // a new ball appears this high
  const SERVE_HOLD = 12;                  // and hangs there 0.5 s before it drops
  const MISS_FRAMES = 30;                 // a missed ball is taken away 1.25 s after it passes the face
  const TABLE_BOUNCE = 0.3;               // off the table it keeps this much of its speed up
  const TABLE_SLIDE = 0.8;                // and this much of its speed along
  const REST = 120;                       // a bounce off the table slower than this, px/s, and it rolls
  // The racket, in px from its blade's centre: the blade, 2 BLADE_W across, BLADE_TOP long above its centre and
  // BLADE_BOTTOM towards the handle; the ball bounces when its centre comes down on it.
  const BLADE_W = 84, BLADE_TOP = 96, BLADE_BOTTOM = 88;
  const RIM = 4;                          // the rubber stops this far inside the blade's edge
  const THROAT = 18;                      // and the blade flares into the handle over this far
  const HANDLE_DX = 0.6, HANDLE_DY = 0.8;  // the handle points to the lower right
  const HANDLE_FROM = 60, HANDLE_TO = 204;  // from under the blade to its end, along the handle, px from the blade's centre
  const HANDLE_W0 = 13, HANDLE_W1 = 17;   // its half-width at the neck and at the end
  const GRIP = 146;                       // the pointer holds the handle this far along it, at its middle
  const FOLLOW = 0.5;                     // each frame the paddle closes half the gap to where it heads
  const MAX_STEP = 64;                    // but moves at most this far, px
  const KEY_STEP = 25;                    // each frame an arrow held moves where it heads this far, 600 px/s
  const AREA = [70, 120, 698, 730];       // the paddle's centre stays in this box: x0, y0, x1, y1
  const LAND = [170, 210, 598, 610];      // every ball comes down in this box
  const SERVE_BOX = [224, 264, 544, 564];  // and a new one in this one, so even 1000 px up it is drawn on the table
  const SERVE_AWAY = 200;                 // at least this far from the paddle's centre
  const HOP_MIN = 130, HOP_MAX = 230;     // a bounce sends the ball this far along
  const START = [384, 560];               // where the paddle starts
  const ARROWS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
  const KEYS = Object.keys(ARROWS);
  // Spin, τ a frame (Cayley's tan(θ/2), below), and what it does to the ball's flight.
  const SPIN_DROP_MIN = 0.4, SPIN_DROP_MAX = 0.5;  // a new ball is dropped spinning fast: 44° to 53° a frame
  const DRIFT_MIN = 80, DRIFT_MAX = 150;  // which makes it drift this far sideways as it drops, the faster the further
  const SPIN_MIN = 0.25, SPIN_MAX = 0.4;  // each bounce sets it spinning at 28° to 44° a frame
  const SIDESPIN_LEAN = 0.45;             // about an axis mostly upright, leaning this much
  const CURVE = 700;                      // which curves its flight sideways: px/s² for τ = 1 about an upright axis
  const KICK = 1.5;                       // and a spin about a level axis kicks it off the face, against a way at random 1
  const SPIN_TABLE = 0.6;                 // and each bounce off the table keeps this much of its spin
  const MILESTONES = ["first_bounce", "two_in_a_row", "three_in_a_row", "four_in_a_row", "five_in_a_row"];

  // ---- Colours ----
  // Colours as the 32-bit words of an RGBA pixel buffer, little-endian, as every browser lays them out.
  const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
  const word = ([r, g, b]) => (0xff000000 | (b << 16) | (g << 8) | r) >>> 0;
  const mix = (a, b, t) => a.map((v, i) => Math.round(v + (b[i] - v) * t));
  const C = Object.fromEntries(Object.entries({
    woodLight: "#c9733c", woodDark: "#a9552a", grain: "#93461f", seam: "#6a3216",
    tableTop: "#1d4f8c", tableDeep: "#163f73", tableShine: "#3a74b8", tableEdge: "#0d2747", line: "#f2f4f6",
    net: "#14171c", tape: "#f4f6f8", post: "#2b2f36",
    shadow: "#000000",
    hud: "#21170f", hudEdge: "#4a3424", label: "#c9b08a", value: "#ffe08a",
    card: "#1f1610", cardEdge: "#ff8a1f", cardText: "#fff2d6",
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
  const BALL = ramp(["#5a1e00", "#a8400a", "#e8701a", "#ff9638", "#ffbd70"]);
  const RUBBER = ramp(["#4a080d", "#7e1017", "#b31a23", "#d63038", "#ef6a68"]);
  // The wood is never so dark as to look like the ball's orange in shadow: its darkest is a light brown.
  const BLADE = ramp(["#8a5a2a", "#b98447", "#dcaa66", "#f2cf94"]);
  const HANDLE = ramp(["#7a4c22", "#a06a30", "#c99456", "#e9c48a", "#f8e2b8"]);
  // The light, from the upper left and in front, in screen terms: x right, y down, z towards the camera, and the
  // half-way vector between it and the camera, for the ball's glint.
  const L = (() => { const x = -0.5, y = -0.6, z = 0.62, l = Math.sqrt(x * x + y * y + z * z); return [x / l, y / l, z / l]; })();
  const HV = (() => { const x = L[0], y = L[1], z = L[2] + 1, l = Math.sqrt(x * x + y * y + z * z); return [x / l, y / l, z / l]; })();

  const clamp01 = t => t <= 0 ? 0 : t >= 1 ? 1 : t;
  const smooth = t => { const u = clamp01(t); return u * u * (3 - 2 * u); };
  const tri = (v, period) => { const m = ((v % (2 * period)) + 2 * period) % (2 * period); return m < period ? m : 2 * period - m; };
  const sdRound = (x, y, x0, y0, x1, y1, r) => {
    const qx = Math.abs(x - (x0 + x1) / 2) - ((x1 - x0) / 2 - r), qy = Math.abs(y - (y0 + y1) / 2) - ((y1 - y0) / 2 - r);
    const ox = Math.max(qx, 0), oy = Math.max(qy, 0);
    return Math.sqrt(ox * ox + oy * oy) + Math.min(Math.max(qx, qy), 0) - r;
  };

  // ---- The floor and the table, which never move, drawn once ----
  // The table's top on screen, its corners rounded, the white lines along its sides and down its middle, and the net
  // across its far end, just under the bar.
  const TABLE = [42, 40, 726, 800], TABLE_R = 6, SIDE_LINE = 8, MID_LINE = 3, NET_Y = 92, NET_W = 10;
  const BG = new Uint32Array(SIZE * SIZE);
  {
    let r, g, b;  // the colour being made, moved towards (cr, cg, cb) by t
    const to = (c, t) => { r += (c[0] - r) * t; g += (c[1] - g) * t; b += (c[2] - b) * t; };
    for (let y = 0; y < SIZE; y++) {
      const yc = y + 0.5, plank = Math.floor(y / 74), at = yc - plank * 74, tone = ((plank * 7) % 5) / 8;
      const wr = C.woodLight[0] + (C.woodDark[0] - C.woodLight[0]) * tone, wg = C.woodLight[1] + (C.woodDark[1] - C.woodLight[1]) * tone;
      const wb = C.woodLight[2] + (C.woodDark[2] - C.woodLight[2]) * tone, seam = clamp01(1.75 - Math.min(at, 74 - at));
      for (let x = 0; x < SIZE; x++) {
        const xc = x + 0.5;
        // The floor: planks running across, with a soft wavy grain, as Butter Pan's counter.
        const ph = (yc + tri(xc + plank * 131, 190) / 9) / 11, fr = ph - Math.floor(ph);
        r = wr; g = wg; b = wb;
        to(C.grain, Math.max(0, 1 - Math.abs(fr - 0.5) * 8) * 0.65);
        to(C.seam, seam);
        // The table's shadow on the floor, down and to the right of it.
        const sdShadow = sdRound(xc - 9, yc - 12, TABLE[0], TABLE[1], TABLE[2], TABLE[3], TABLE_R);
        to(C.shadow, 0.45 * smooth((6 - sdShadow) / 14));
        // The table's top: blue, deeper towards the player, with a broad band of reflected light, a dark edge and its
        // white lines.
        const sd = sdRound(xc, yc, TABLE[0], TABLE[1], TABLE[2], TABLE[3], TABLE_R), top = clamp01(0.5 - sd);
        if (top > 0) {
          const pr = r, pg = g, pb = b;
          r = C.tableTop[0]; g = C.tableTop[1]; b = C.tableTop[2];
          to(C.tableDeep, clamp01((yc - 200) / 600));
          const band = 1 - Math.abs((xc * 0.7 - yc * 0.45 - 60) / 170);
          if (band > 0) to(C.tableShine, band * band * 0.35);
          const lx = Math.min(clamp01(xc - TABLE[0] - 4) * clamp01(TABLE[0] + 4 + SIDE_LINE - xc) +
            clamp01(xc - (TABLE[2] - 4 - SIDE_LINE)) * clamp01(TABLE[2] - 4 - xc), 1);
          const mid = clamp01(MID_LINE / 2 + 0.5 - Math.abs(xc - CX));
          to(C.line, Math.max(lx, mid * clamp01(yc - NET_Y - NET_W / 2)) * 0.92);
          to(C.tableEdge, clamp01(1.5 + sd) * 0.9);
          // The net: a dark band of mesh with a white tape along its top, and a post at each side.
          const net = clamp01(NET_W / 2 + 0.5 - Math.abs(yc - NET_Y));
          if (net > 0) {
            const mesh = (tri(xc, 3) < 1 || tri(yc, 3) < 1) ? 0.95 : 0.6;
            to(C.net, net * mesh);
            to(C.tape, clamp01(2.5 - Math.abs(yc - (NET_Y - NET_W / 2 + 2))) * net);
          }
          const qr = r, qg = g, qb = b;
          r = pr; g = pg; b = pb;
          to([qr, qg, qb], top);
        }
        for (const px of [TABLE[0] - 8, TABLE[2] + 8]) {
          const post = clamp01(0.5 - sdRound(xc, yc, px - 9, NET_Y - 9, px + 9, NET_Y + 9, 4));
          if (post > 0) to(C.post, post);
        }
        BG[y * SIZE + x] = (0xff000000 | (Math.round(b) << 16) | (Math.round(g) << 8) | Math.round(r)) >>> 0;
      }
    }
  }

  // ---- The paddle ----
  // A table tennis racket: the blade an egg-shaped oval, 2 BLADE_W across and longer than it is wide, broader towards
  // its top than towards the handle, with the red rubber cut RIM inside its edge, and the wooden handle running on from
  // it along (HANDLE_DX, HANDLE_DY), joined to it by a flared throat. racket(u, v) measures a point offset (u, v) from the
  // blade's centre, into SHAPE, in px: blade, its distance outside the blade; rubber, outside the rubber; wood,
  // outside the wood, the blade and the handle with the throat between them; along, its place along the handle's
  // axis; and across, its place across the handle, from -1 to 1 at the handle's sides.
  const SHAPE = { blade: 0, rubber: 0, wood: 0, along: 0, across: 0 };
  function racket(u, v) {
    const a = u * HANDLE_DX + v * HANDLE_DY, c = -u * HANDLE_DY + v * HANDLE_DX, ac = c < 0 ? -c : c;
    // The oval: how far out the point is in the oval's own measure, f, 1 on its edge, over how steeply f rises there.
    const ra = a < 0 ? BLADE_TOP : BLADE_BOTTOM, ka = a / ra, kc = c / BLADE_W, f = Math.sqrt(ka * ka + kc * kc);
    const ga = ka / ra, gc = kc / BLADE_W, g = Math.sqrt(ga * ga + gc * gc);
    const blade = g > 0 ? (f - 1) * f / g : -BLADE_W;
    // The handle: a bar widening from HANDLE_W0 to HANDLE_W1 towards its rounded end.
    const t = clamp01((a - HANDLE_FROM) / (HANDLE_TO - HANDLE_FROM)), w = HANDLE_W0 + (HANDLE_W1 - HANDLE_W0) * t;
    let handle;
    if (a > HANDLE_TO) { const da = a - HANDLE_TO; handle = Math.sqrt(da * da + ac * ac) - w; } else handle = Math.max(ac - w, HANDLE_FROM - a);
    // The throat: the two joined smoothly over THROAT px (a polynomial smooth minimum).
    const m = clamp01(0.5 + 0.5 * (handle - blade) / THROAT);
    SHAPE.blade = blade; SHAPE.rubber = blade + RIM;
    SHAPE.wood = handle + (blade - handle) * m - THROAT * m * (1 - m);
    SHAPE.along = a; SHAPE.across = c / w;
    return SHAPE;
  }
  // How far the paddle reaches from the blade's centre: the blade all round, and the handle's end to the lower right.
  const REACH = BLADE_TOP + 2, REACH_X = HANDLE_TO * HANDLE_DX + HANDLE_W1 + 2, REACH_Y = HANDLE_TO * HANDLE_DY + HANDLE_W1 + 2;

  // The paddle's soft shadow on the table, a little down and to the right, under everything else.
  function drawPaddleShadow(buf, px, py) {
    const ox = px + 7 * TABLE_S, oy = py + 9 * TABLE_S;
    const x0 = Math.max(0, Math.floor(ox - REACH - 18)), x1 = Math.min(SIZE - 1, Math.ceil(ox + REACH_X + 18));
    const y0 = Math.max(HUD_H, Math.floor(oy - REACH - 18)), y1 = Math.min(SIZE - 1, Math.ceil(oy + REACH_Y + 18));
    for (let y = y0; y <= y1; y++) {
      const v = y + 0.5 - oy;
      for (let x = x0; x <= x1; x++) {
        const d = racket(x + 0.5 - ox, v).wood;
        if (d < 16) buf[y * SIZE + x] = blend(buf[y * SIZE + x], W.shadow, 0.42 * smooth((16 - d) / 22));
      }
    }
  }

  // The wood, the blade's edge, its throat and the handle, and over it the red rubber, each blended over the last by
  // how much of the pixel it covers. The blade's edge is lit where it faces the light, and the handle, round across,
  // along its upper left side, with a grain along it. The rubber has a fine pimpled grain, a sheen from the upper left
  // and a darker cut edge.
  function drawPaddle(buf, px, py) {
    const x0 = Math.max(0, Math.floor(px - REACH)), x1 = Math.min(SIZE - 1, Math.ceil(px + REACH_X));
    const y0 = Math.max(HUD_H, Math.floor(py - REACH)), y1 = Math.min(SIZE - 1, Math.ceil(py + REACH_Y));
    for (let y = y0; y <= y1; y++) {
      const v = y + 0.5 - py;
      for (let x = x0; x <= x1; x++) {
        const u = x + 0.5 - px, k = y * SIZE + x, sh = racket(u, v);
        const wc = clamp01(0.5 - sh.wood);
        if (wc <= 0) continue;
        const rr = Math.sqrt(u * u + v * v), ring = rr > 0 ? (u * L[0] + v * L[1]) / rr : 0;
        const q = sh.across < -1 ? -1 : sh.across > 1 ? 1 : sh.across, nz = Math.sqrt(1 - q * q);
        const round = q * (HANDLE_DX * L[1] - HANDLE_DY * L[0]) + nz * L[2], grain = tri(q * 6 + tri(sh.along * 0.4, 3) * 0.4, 1) * 0.07;
        const onHandle = smooth((sh.along - BLADE_BOTTOM + 4) / 26);
        const wood = blend(shade(BLADE, 0.5 + 0.35 * ring), shade(HANDLE, 0.05 + 0.75 * round - grain), onHandle);
        buf[k] = blend(buf[k], wood, wc);
        const rc = clamp01(0.5 - sh.rubber);
        if (rc > 0) {
          const dots = (tri(u + 100, 3) - 1.5) * (tri(v + 100, 3) - 1.5) * 0.018;
          let f = (u * 0.6 + v * 0.8 + 38) / 46;
          f = f < 0 ? -f : f;
          const sheen = f < 1 ? (1 - f) * (1 - f) * (1 + 2 * f) * 0.12 : 0, out = rr / BLADE_TOP;
          const lit = 0.52 - 0.14 * (u * 0.5 + v * 0.6) / BLADE_W - 0.12 * out * out + sheen + dots - 0.1 * clamp01((sh.rubber + 3) / 3);
          buf[k] = blend(buf[k], shade(RUBBER, lit), rc);
        }
      }
    }
  }

  // ---- The ball ----
  // The ball's shadow, straight below it, on the paddle if it is over it and on the table if not: wider and fainter the
  // higher the ball. Each pixel is shaded only where its surface is: those on the paddle when onFace, the others if not.
  function drawBallShadow(buf, ball, px, py, onFace) {
    const above = onFace ? ball.h : ball.h - TABLE_H, s = onFace ? 1 : TABLE_S;
    const sx = CX + (ball.x - CX) * s, sy = CY + (ball.y - CY) * s;
    const radius = BALL_R * s * (1 + above / 900), soft = 2 + above / 70, dark = 0.55 / (1 + above / 600);
    const reach = radius + soft;
    const x0 = Math.max(0, Math.floor(sx - reach)), x1 = Math.min(SIZE - 1, Math.ceil(sx + reach));
    const y0 = Math.max(HUD_H, Math.floor(sy - reach)), y1 = Math.min(SIZE - 1, Math.ceil(sy + reach));
    for (let y = y0; y <= y1; y++) {
      const yc = y + 0.5, dy = yc - sy, fv = yc - py;
      for (let x = x0; x <= x1; x++) {
        const xc = x + 0.5, dx = xc - sx, d = Math.sqrt(dx * dx + dy * dy);
        if (d >= reach) continue;
        const face = clamp01(0.5 - racket(xc - px, fv).wood), where = onFace ? face : 1 - face;
        if (where <= 0) continue;
        const a = dark * smooth((reach - d) / (2 * soft)) * where;
        buf[y * SIZE + x] = blend(buf[y * SIZE + x], W.shadow, a);
      }
    }
  }

  // The ball, a sphere lit from the upper left with a glint, drawn larger the nearer it is to the camera, with its
  // markings turned by its spin, so the spin shows whichever way its axis lies: a printed band round it, a logo, a
  // ring round a dot, at each end of its x axis, and a dot at each end of its y axis. Each pixel's point of the
  // surface is taken into the ball's own frame, by the transpose of its turn rot (row by row, the ball's own axes in
  // the scene's), where the band is within BAND of its equator, round its z axis. The markings are a deeper orange,
  // so the ball stays the one saturated orange in the picture.
  const BAND = 0.08, RING_IN = 0.94, RING_OUT = 0.962, DOT = 0.985, SPOT = 0.975;
  const PRINT = word(rgb("#b8400c")), LOGO = word(rgb("#a83a0a"));
  function drawBall(buf, ball, rot) {
    const s = Z_CAM / (Z_CAM - ball.h), sx = CX + (ball.x - CX) * s, sy = CY + (ball.y - CY) * s, r = BALL_R * s;
    const x0 = Math.max(0, Math.floor(sx - r - 1)), x1 = Math.min(SIZE - 1, Math.ceil(sx + r + 1));
    const y0 = Math.max(HUD_H, Math.floor(sy - r - 1)), y1 = Math.min(SIZE - 1, Math.ceil(sy + r + 1));
    for (let y = y0; y <= y1; y++) {
      const dy = y + 0.5 - sy, ny = dy / r;
      for (let x = x0; x <= x1; x++) {
        const dx = x + 0.5 - sx, d = Math.sqrt(dx * dx + dy * dy), c = clamp01(r + 0.5 - d);
        if (c <= 0) continue;
        const nx = dx / r, nz = Math.sqrt(clamp01(1 - nx * nx - ny * ny));
        const lambert = nx * L[0] + ny * L[1] + nz * L[2];
        let h = nx * HV[0] + ny * HV[1] + nz * HV[2];
        h = h > 0 ? h : 0;
        let glint = h * h;
        glint *= glint; glint *= glint; glint *= glint; glint *= glint;  // h^32
        let col = shade(BALL, 0.16 + 0.78 * (lambert > 0 ? lambert : 0) + 0.06 * nz);
        // The markings, their edges smoothed over about a pixel of the drawn ball.
        let bx = rot[0] * nx + rot[1] * ny + rot[2] * nz, by = rot[3] * nx + rot[4] * ny + rot[5] * nz;
        const bz = rot[6] * nx + rot[7] * ny + rot[8] * nz;
        bx = bx < 0 ? -bx : bx; by = by < 0 ? -by : by;
        const band = clamp01((BAND - (bz < 0 ? -bz : bz)) * r + 0.5);
        const logo = Math.max(clamp01((bx - DOT) * r * 3 + 0.5), clamp01(Math.min(bx - RING_IN, RING_OUT - bx) * r * 3 + 0.5),
          clamp01((by - SPOT) * r * 3 + 0.5));
        if (band > 0) col = blend(col, PRINT, 0.6 * band);
        if (logo > 0) col = blend(col, LOGO, 0.75 * logo);
        buf[y * SIZE + x] = blend(buf[y * SIZE + x], blend(col, 0xffffffff, glint * 0.85), c);
      }
    }
  }

  // ---- Turning the ball ----
  // A turn is a 3x3 matrix, row-major. A turn by angle θ about the unit axis k is, with τ = tan(θ/2) (Cayley's form),
  //   I + 2 / (1 + τ²) (τ K + τ² K²),   K the cross product with k,
  // from + - * / alone, so every browser turns the ball alike. The angle is never needed, only τ.
  function turnBy(k, tau) {
    const [x, y, z] = k, f = 2 / (1 + tau * tau), K = [0, -z, y, z, 0, -x, -y, x, 0];
    const K2 = [x * x - 1, x * y, x * z, x * y, y * y - 1, y * z, x * z, y * z, z * z - 1];
    return K.map((v, i) => (i % 4 === 0 ? 1 : 0) + f * (tau * v + tau * tau * K2[i]));
  }
  const times = (a, b) => [0, 1, 2, 3, 4, 5, 6, 7, 8].map(i => {
    const row = i - i % 3, col = i % 3;
    return a[row] * b[col] + a[row + 1] * b[col + 3] + a[row + 2] * b[col + 6];
  });
  // Brought back to a true turn, its rows of length 1 and square to each other, as rounding drifts it.
  function squared(m) {
    const unit = v => { const l = Math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]); return [v[0] / l, v[1] / l, v[2] / l]; };
    const a = unit(m.slice(0, 3)), bRaw = m.slice(3, 6), d = a[0] * bRaw[0] + a[1] * bRaw[1] + a[2] * bRaw[2];
    const b = unit([bRaw[0] - d * a[0], bRaw[1] - d * a[1], bRaw[2] - d * a[2]]);
    return [...a, ...b, a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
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
  // On the bar, "TIME LEFT" 12 px before the clock, M:SS (every digit as wide), which ends at x 736.
  const CLOCK_X = 736 - textWidth("0:00", 18) - 12 - textWidth("TIME LEFT", 18);
  // And on its left, from x 32, the bounces in a row as GOAL small balls: one lit, a ball like the one in play, for
  // each bounce, and the rest dark sockets in the bar.
  const PIP_R = 12, PIP_GAP = 8, PIP_Y = 28;
  const SOCKET = ramp(["#140d08", "#1a120c", "#3a291b", "#5a4330"]);
  function drawPips(buf, lit) {
    for (let i = 0; i < GOAL; i++) {
      const cx = 32 + PIP_R + i * (2 * PIP_R + PIP_GAP);
      for (let y = PIP_Y - PIP_R - 1; y <= PIP_Y + PIP_R + 1; y++) {
        const ny = (y + 0.5 - PIP_Y) / PIP_R;
        for (let x = cx - PIP_R - 1; x <= cx + PIP_R + 1; x++) {
          const nx = (x + 0.5 - cx) / PIP_R, d = Math.sqrt(nx * nx + ny * ny), c = clamp01((1 - d) * PIP_R + 0.5);
          if (c <= 0) continue;
          const nz = Math.sqrt(clamp01(1 - nx * nx - ny * ny)), lambert = nx * L[0] + ny * L[1] + nz * L[2];
          let col;
          if (i < lit) {
            let h = nx * HV[0] + ny * HV[1] + nz * HV[2];
            h = h > 0 ? h : 0;
            let glint = h * h;
            glint *= glint; glint *= glint; glint *= glint; glint *= glint;  // h^32
            col = blend(shade(BALL, 0.16 + 0.78 * (lambert > 0 ? lambert : 0) + 0.06 * nz), 0xffffffff, glint * 0.85);
          } else {
            // A socket: hollow, so lit on its lower right and in shadow on its upper left, with a lighter rim.
            col = shade(SOCKET, 0.35 - 0.3 * lambert + 0.45 * clamp01((d - 0.82) * 6));
          }
          buf[y * SIZE + x] = blend(buf[y * SIZE + x], col, c);
        }
      }
    }
  }
  // A card in the middle of the table, with a few words on it.
  function card(buf, words) {
    rect(buf, CX - 230, CY - 70, 460, 140, W.cardEdge);
    rect(buf, CX - 226, CY - 66, 452, 132, W.card);
    text(buf, words, CX, CY - 29, 44, W.cardText, "center");
  }

  // Seeded PRNG so a seed always gives the same balls.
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
  const inBox = (x, y, box) => x >= box[0] && x <= box[2] && y >= box[1] && y <= box[3];

  class PaddleBounce {
    reset(seed) {
      this.rand = mulberry32(seed);
      this.px = START[0]; this.py = START[1];        // the paddle's centre, px
      this.tx = START[0]; this.ty = START[1];        // where it heads
      this.held = new Set();                         // the arrow keys held after the last frame
      this.frame = 0;
      this.done = false;
      this.streak = 0;                               // bounces in a row now
      this.best = 0;                                 // the most in a row so far: the score
      this.bounces = 0;                              // every bounce
      this.milestones = Object.fromEntries(MILESTONES.map(id => [id, null]));  // id: the frame it was first reached
      this.rot = squared(turnBy(this.axis(), 0.3 + this.rand() * 1.2));  // the ball's turn, its own axes in the scene's
      this.serve();
    }

    get score() { return this.best; }

    // A new ball, hung SERVE_HOLD frames over a spot in SERVE_BOX, spinning fast about a level axis, so that as it
    // drops it drifts sideways, as a spinning ball does in the air, the faster it spins the further: DRIFT_MIN to
    // DRIFT_MAX px. It comes down at least SERVE_AWAY from the paddle's centre.
    serve() {
      const fall = Math.sqrt(2 * SERVE_H / GRAVITY);
      let x, y, way, tau, tilt;
      for (let tries = 0; tries < 100; tries++) {
        x = SERVE_BOX[0] + Math.floor(this.rand() * (SERVE_BOX[2] - SERVE_BOX[0] + 1));
        y = SERVE_BOX[1] + Math.floor(this.rand() * (SERVE_BOX[3] - SERVE_BOX[1] + 1));
        way = this.level(); tau = SPIN_DROP_MIN + this.rand() * (SPIN_DROP_MAX - SPIN_DROP_MIN); tilt = this.rand() * 0.5 - 0.25;
        const drift = this.driftFor(tau), lx = x + way[0] * drift, ly = y + way[1] * drift, dx = lx - this.px, dy = ly - this.py;
        if (inBox(lx, ly, LAND) && dx * dx + dy * dy >= SERVE_AWAY * SERVE_AWAY) break;
        if (tries === 99) {
          // Should none do, the corner of the box farthest from the paddle, drifting further away from it.
          x = this.px < CX ? SERVE_BOX[2] : SERVE_BOX[0]; y = this.py < (SERVE_BOX[1] + SERVE_BOX[3]) / 2 ? SERVE_BOX[3] : SERVE_BOX[1];
          const ox = x - this.px, oy = y - this.py, ol = Math.sqrt(ox * ox + oy * oy) || 1;
          way = [ox / ol, oy / ol];
        }
      }
      // The spin's axis is level, square to the drift: the push of the air on a spinning ball, along the axis crossed
      // with its velocity, straight down, is then the way it drifts.
      const push = 2 * this.driftFor(tau) / (fall * fall);
      this.phase = "hold";                           // hold, flight (coming down to the face) or missed (falling to the table)
      this.holdUntil = this.frame + SERVE_HOLD;
      this.launch(this.holdUntil / FPS, x, y, SERVE_H, 0, 0, 0, way[0] * push, way[1] * push);
      this.missedAt = null;
      this.spin([way[1], -way[0], tilt], tau);
    }
    driftFor(tau) { return DRIFT_MIN + (tau - SPIN_DROP_MIN) / (SPIN_DROP_MAX - SPIN_DROP_MIN) * (DRIFT_MAX - DRIFT_MIN); }

    // The ball flies from (x, y, h) at time t0, in s, with velocity (vx, vy, vh) and, from the air's push on its spin,
    // a steady sideways acceleration (ax, ay): its flight is worked out from there. Once its bounces off the table are
    // under REST, it rolls on the table.
    launch(t0, x, y, h, vx, vy, vh, ax = 0, ay = 0, resting = false) { this.ball0 = { t0, x, y, h, vx, vy, vh, ax, ay, resting }; }
    ballAt(t) {
      const b = this.ball0, dt = t - b.t0;
      if (this.phase === "hold") return { x: b.x, y: b.y, h: b.h };
      const x = b.x + b.vx * dt + b.ax * dt * dt / 2, y = b.y + b.vy * dt + b.ay * dt * dt / 2;
      return { x, y, h: b.resting ? TABLE_H : b.h + b.vh * dt - GRAVITY * dt * dt / 2 };
    }
    // When, after its launch, the ball comes down to height h, in s since the episode began.
    downTo(h) { const b = this.ball0, a = b.h - h; return b.t0 + (b.vh + Math.sqrt(b.vh * b.vh + 2 * GRAVITY * a)) / GRAVITY; }

    // Where a bounce off the paddle sends the ball, HOP_MIN to HOP_MAX from (x, y), inside LAND: the way its spin
    // kicks it, as the face grips its underside, and a way picked by the seed. The kick is along (ky, -kx) of the
    // spin's axis, its level part: a ball spun about a level axis kicks hard, one spun about an upright axis hardly.
    hop(x, y) {
      const k = this.spinAxis, kick = KICK * this.spinTau / SPIN_DROP_MAX;
      for (let tries = 0; tries < 60; tries++) {
        const r = this.level(), d = HOP_MIN + this.rand() * (HOP_MAX - HOP_MIN);
        const ux = kick * k[1] + r[0], uy = -kick * k[0] + r[1], l = Math.sqrt(ux * ux + uy * uy);
        if (l < 0.2) continue;
        const nx = x + ux / l * d, ny = y + uy / l * d;
        if (inBox(nx, ny, LAND)) return [nx, ny];
      }
      // Should no spot be found, towards the middle of the box.
      const mx = (LAND[0] + LAND[2]) / 2 - x, my = (LAND[1] + LAND[3]) / 2 - y, l = Math.sqrt(mx * mx + my * my) || 1;
      return [x + mx / l * HOP_MIN, y + my / l * HOP_MIN];
    }
    // A level direction picked by the seed, of length 1.
    level() {
      for (;;) {
        const x = this.rand() * 2 - 1, y = this.rand() * 2 - 1, l2 = x * x + y * y;
        if (l2 > 0.04 && l2 <= 1) { const l = Math.sqrt(l2); return [x / l, y / l]; }
      }
    }

    // A direction picked by the seed, of length 1.
    axis() {
      for (;;) {
        const x = this.rand() * 2 - 1, y = this.rand() * 2 - 1, z = this.rand() * 2 - 1, l2 = x * x + y * y + z * z;
        if (l2 > 0.04 && l2 <= 1) { const l = Math.sqrt(l2); return [x / l, y / l, z / l]; }
      }
    }
    // Set the ball spinning about an axis, by τ a frame: each frame its turn is followed by that one, so its rows,
    // its axes, are each turned, which is the turn's matrix times the spin's transpose, the spin by -τ.
    spin(axis, tau) {
      const l = Math.sqrt(axis[0] * axis[0] + axis[1] * axis[1] + axis[2] * axis[2]);
      this.spinAxis = [axis[0] / l, axis[1] / l, axis[2] / l]; this.spinTau = tau;
      this.spinStep = turnBy(this.spinAxis, -tau);
    }

    // Advance one frame with this frame's action.
    step(action) {
      if (this.done) return;
      // Where the paddle heads: its face up and to the left of the pointer, which holds its handle, then each arrow
      // held, or pressed even if released again within the frame.
      if (action.mouse) { this.tx = action.mouse[0] - GRIP * HANDLE_DX; this.ty = action.mouse[1] - GRIP * HANDLE_DY; }
      const down = (action.keys_down || []).filter(k => k in ARROWS);
      for (const k of down) this.held.add(k);
      const active = KEYS.filter(k => this.held.has(k) || down.includes(k));
      for (const k of action.keys_up || []) this.held.delete(k);
      let kx = 0, ky = 0;
      for (const k of active) { kx += ARROWS[k][0]; ky += ARROWS[k][1]; }
      const km = Math.sqrt(kx * kx + ky * ky);
      if (km > 1) { kx /= km; ky /= km; }
      this.tx += kx * KEY_STEP; this.ty += ky * KEY_STEP;
      this.tx = Math.min(AREA[2], Math.max(AREA[0], this.tx)); this.ty = Math.min(AREA[3], Math.max(AREA[1], this.ty));
      // The paddle follows, with a lag.
      let mx = (this.tx - this.px) * FOLLOW, my = (this.ty - this.py) * FOLLOW;
      const m = Math.sqrt(mx * mx + my * my);
      if (m > MAX_STEP) { mx *= MAX_STEP / m; my *= MAX_STEP / m; }
      this.px += mx; this.py += my;

      // The ball: each time it comes down to the face during this frame, it bounces if the face is under it, and
      // falls to the table if not; on the table it bounces lower and lower.
      this.frame++;
      const now = this.frame / FPS;
      if (this.phase === "hold" && this.frame >= this.holdUntil) this.phase = "flight";
      for (let events = 0; events < 8; events++) {
        if (this.phase === "flight") {
          const t = this.downTo(0);
          if (t > now) break;
          const at = this.ballAt(t), dx = at.x - this.px, dy = at.y - this.py;
          if (racket(dx, dy).blade <= 0) {
            this.streak++; this.bounces++;
            if (this.streak > this.best) this.best = this.streak;
            this.reach(MILESTONES[Math.min(this.streak, GOAL) - 1]);
            const [nx, ny] = this.hop(at.x, at.y);
            const up = -(this.ball0.vh - GRAVITY * (t - this.ball0.t0)) * BOUNCE, flight = 2 * up / GRAVITY;
            // It leaves the face with sidespin, about an axis mostly upright, which way round picked by the seed, so
            // the air pushes it to one side of the way it heads, along the axis crossed with its velocity: a steady
            // push, square to that way, which curves its flight. It is launched so that it still lands on its spot.
            const lean = this.level(), round = this.rand() < 0.5 ? -1 : 1, tau = SPIN_MIN + this.rand() * (SPIN_MAX - SPIN_MIN);
            this.spin([SIDESPIN_LEAN * lean[0], SIDESPIN_LEAN * lean[1], round], tau);
            const hx = nx - at.x, hy = ny - at.y, hl = Math.sqrt(hx * hx + hy * hy), curve = CURVE * tau * this.spinAxis[2];
            const ax = -hy / hl * curve, ay = hx / hl * curve;
            this.launch(t, at.x, at.y, 0, hx / flight - ax * flight / 2, hy / flight - ay * flight / 2, up, ax, ay);
            if (this.streak >= GOAL) { this.done = true; break; }
          } else {
            this.phase = "missed"; this.missedAt = this.frame; this.streak = 0;
          }
        } else if (this.phase === "missed" && !this.ball0.resting) {
          const t = this.downTo(TABLE_H);
          if (t > now) break;
          const at = this.ballAt(t), b = this.ball0, dt = t - b.t0, up = -(b.vh - GRAVITY * dt) * TABLE_BOUNCE;
          this.launch(t, at.x, at.y, TABLE_H, (b.vx + b.ax * dt) * TABLE_SLIDE, (b.vy + b.ay * dt) * TABLE_SLIDE, up < REST ? 0 : up, 0, 0, up < REST);
          this.spin(this.spinAxis, this.spinTau * SPIN_TABLE);
        } else break;
      }
      this.rot = squared(times(this.rot, this.spinStep));
      if (!this.done && this.phase === "missed" && this.frame - this.missedAt >= MISS_FRAMES) this.serve();
      if (this.frame >= EPISODE_FRAMES) this.done = true;
    }

    // Reached inside step(), after the frame count goes up: on the frame step produces.
    reach(id) { if (this.milestones[id] === null) this.milestones[id] = this.frame; }

    // The ball now, to 1/8 px.
    ballNow() {
      const b = this.ballAt(this.frame / FPS), eighth = t => Math.round(t * 8) / 8;
      return { x: eighth(b.x), y: eighth(b.y), h: eighth(b.h) };
    }

    // The ball's turn, as it is drawn: to 1/4096.
    turnNow() { return this.rot.map(v => Math.round(v * 4096) / 4096); }

    // Everything the picture depends on; if it is unchanged, so is the frame.
    renderKey() {
      const eighth = t => Math.round(t * 8);
      return JSON.stringify([eighth(this.px), eighth(this.py), this.ballNow(), this.turnNow(), this.phase, this.streak,
        Math.ceil((EPISODE_FRAMES - this.frame) / FPS), this.done, this.best >= GOAL]);
    }

    draw(buf) {
      const px = Math.round(this.px * 8) / 8, py = Math.round(this.py * 8) / 8, ball = this.ballNow(), rot = this.turnNow();
      buf.set(BG);
      drawPaddleShadow(buf, px, py);
      // A ball below the face, having missed it, is under the paddle; one above it, over it.
      if (ball.h < 0) { drawBallShadow(buf, ball, px, py, false); drawBall(buf, ball, rot); }
      else drawBallShadow(buf, ball, px, py, false);
      drawPaddle(buf, px, py);
      if (ball.h >= 0) drawBallShadow(buf, ball, px, py, true);
      if (ball.h >= 0) drawBall(buf, ball, rot);

      // The bar along the top: the bounces in a row on the left, as balls, and the time left on the right, with its label.
      rect(buf, 0, 0, SIZE, 56, W.hud);
      rect(buf, 0, 56, SIZE, 3, W.hudEdge);
      drawPips(buf, this.streak);
      const secs = Math.ceil((EPISODE_FRAMES - this.frame) / FPS);
      text(buf, "TIME LEFT", CLOCK_X, 16, 18, W.label);
      text(buf, `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`, 736, 16, 18, W.value, "right");

      if (this.done) card(buf, this.best >= GOAL ? "FIVE IN A ROW" : "TIME UP");
    }
  }

  const canvas = document.getElementById("screen");
  const g = canvas.getContext("2d", { alpha: false });
  const image = g.createImageData(SIZE, SIZE);
  const pixels = new Uint32Array(image.data.buffer);
  const game = new PaddleBounce();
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
    if (params.get("debug")) window.paddleBounce = game;  // lets tests look inside
    // The result's performance comes from performance.js, with game.json, loaded before the first reset (see ../result.js).
    RealtimeResult.load().then(info => {
      // Run the drawing a few times first, the ball high and low, so the first steps after reset run as fast as the rest.
      game.reset(0);
      for (let i = 0; i < 3; i++) { game.step({ ...emptyAction(), mouse: [300 + 40 * i, 500] }); game.draw(pixels); }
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

  // A person plays from a local file: Enter starts, and the pointer's moves and the arrow keys are applied at the next
  // 1/24 s tick, and the game advances whether or not anything is held.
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
  canvas.addEventListener("pointermove", e => { if (started) pending.mouse = toGame(e); });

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
