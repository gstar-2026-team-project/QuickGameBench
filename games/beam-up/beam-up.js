// Beam Up on the realtime interface: a 768x768 canvas that advances one frame every 1/24 s.
//
// Goal: fly a UFO over a fenced pasture in rolling country and beam up all 5 sheep, which come in three waves of 1, 2
// and 2, within 45 s. The score is the sheep beamed up. The episode ends once the last one is taken, or after 45 s.
//
// Input is one action per frame, the same shape as framework.Action:
//   { mouse: [x, y] | null, mouse_down: [...], mouse_up: [...], keys_down: [...], keys_up: [...] }
// The arrow keys or WASD fly the UFO across the country, 12 units a frame at full speed, which it reaches in 12 frames
// (0.5 s) and takes as long to stop from, so it carries on as it turns and slows, 140 above the ground under it, over
// the hills and the dips alike. Holding Space shines its beam, on its charge: a
// full charge lasts 36 frames (1.5 s), and once it runs out the beam stays off until it has recharged in full, while
// letting go recharges it, three times as fast as it drains, 12 frames (0.5 s) from empty, so the beam cannot be kept
// on. A press counts on its own frame even if the release comes in the same frame. The mouse and the other keys do
// nothing.
//
// The beam lights a circle of radius 44 on the ground under the UFO, the size of the UFO's shadow, and every sheep whose
// centre is in the circle rises by itself, 1/24 of the way up each frame, until its top reaches the UFO and it is
// taken: a lift takes 24 frames of a full charge's 36. The sheep walk the pasture on headings of their own, turning
// every second or two, and keep walking while the beam lifts them, so the UFO has to be over a sheep as the beam comes
// on and move along with it until it is taken. A sheep out of the circle, or under a beam that goes off, drops back to
// the ground, and the beam picks it up again from the height it has fallen to. The first wave's sheep stands still,
// the second's walk, and the last's bolt as the UFO comes within 110 of them: each runs on, 4 a frame, the way that was
// away from the UFO, until the UFO is 140 away. Sheep keep off the fence: within 60 of it, a walking sheep turns away
// from it and a running one curves away, so a sheep is seldom caught against the fence or in a corner.
//
// The picture is low-poly country seen from above and in front, after the owner's reference picture of a UFO over a
// town, with a green field in place of the streets. It is drawn in Paddle Bounce's way: every pixel's colour is
// computed here, from + - * / and Math.sqrt alone, at twice the size each way and averaged down, so every browser
// draws the same frame. The view is a parallel projection, so the whole country is drawn once, with its depth, a
// little larger than the frame, and the view scrolls over it by whole pixels as the UFO flies, a little behind it.
// Each frame redraws only the rectangles round the sheep and the UFO.
//
// Two ways to run:
//   index.html?mode=step    a driver calls window.realtimeEnv.reset(seed) and .step(action)
//   index.html              a person plays; from a web server the player (../player.js) takes over the page,
//                           and streams the frames from a server or runs the game in the browser; opened
//                           as a file it runs here directly with its own 24 fps clock (Enter starts)
(() => {
  "use strict";

  const FPS = 24;
  const SIZE = 768;
  const EPISODE_FRAMES = 45 * FPS;      // 45 s, 1080 frames

  // ---- The pasture, the sheep and the UFO, in world units: x to the right, y up, z towards the camera ----
  const FENCE = 300;                    // the fence runs round the square from -FENCE to FENCE in x and z
  const SHEEP_BOUND = 276;              // a sheep's centre stays inside this square
  const UFO_BOUND = 290;                // and the UFO's point on the ground inside this one
  const SPEED = 12, ACC = 1;            // the UFO's top speed, a frame, and how much its speed changes a frame
  const HEIGHT = 140;                   // the UFO's underside, above the ground under it, over the hills and the dips alike
  const R = 44;                         // the beam's circle on the ground, and the UFO's shadow
  // Space held shines the beam on its charge, BEAM_FRAMES frames when full, one a frame; let go, or empty, it recharges
  // REFILL a frame, and once empty it stays off until it is full again.
  const BEAM_FRAMES = 36, REFILL = 3;
  const SHEEP_H = 44;                   // a sheep is taken once its top, this far above its feet, reaches the UFO
  const LIFT = 24;                      // frames the beam takes to lift a sheep from the ground to the UFO
  const RISE = (HEIGHT - SHEEP_H) / LIFT;
  const GRAVITY = 0.75;                 // a sheep let go falls faster by this much each frame
  const APART = 44;                     // sheep on the ground closer than this are pushed apart, half each
  const SPAWN = 250, AWAY = 170;        // a wave's sheep appear inside this square, this far from the UFO
  const SPACING = 90;                   // and this far from each other
  const WAVE_PAUSE = 12;                // frames between a wave's last sheep taken and the next wave
  const UFO_START = [0, 170];
  const UFO_MIDDLE = 6;                 // the UFO's middle, above its underside
  // The waves: how many sheep, how fast they walk, the frames between their turns, the chance at each turn that a
  // sheep on the ground stops to graze until the next, and whether they run from the UFO. The first wave's sheep stands
  // still, and the last wave's bolt once the UFO's point on the ground comes within FLEE of them: each runs straight
  // on, RUN a frame, the way that was away from the UFO, until the UFO is CALM away.
  const WAVES = [
    { n: 1, speed: 0, turn: [40, 72], graze: 0, flee: false },
    { n: 2, speed: 2.25, turn: [30, 54], graze: 0.1, flee: false },
    { n: 2, speed: 2.25, turn: [26, 46], graze: 0, flee: true },
  ];
  const FLEE = 110, CALM = 140, RUN = 4;
  // Sheep keep off the fence: within WARY of the edge of their square, a running sheep turns its way by up to SWERVE a
  // frame, the more the nearer the edge, and a walking one turns its heading a step, 22.5°, each frame it heads out.
  const WARY = 60, SWERVE = 0.4;
  // How far a sheep at p, along one way across the pasture, is into the strip by the fence, from 0 to 1, with the sign
  // that points back into the pasture.
  const wary = p => (p > SHEEP_BOUND - WARY ? -(p - SHEEP_BOUND + WARY) / WARY : p < WARY - SHEEP_BOUND ? (WARY - SHEEP_BOUND - p) / WARY : 0);
  const TOTAL = WAVES.reduce((a, w) => a + w.n, 0);
  const MILESTONES = ["first_lift", "first_sheep", "three_sheep", "all_sheep"];
  const MOVE_KEYS = {
    ArrowLeft: [-1, 0], a: [-1, 0], A: [-1, 0], ArrowRight: [1, 0], d: [1, 0], D: [1, 0],
    ArrowUp: [0, -1], w: [0, -1], W: [0, -1], ArrowDown: [0, 1], s: [0, 1], S: [0, 1],
  };
  const BEAM_KEY = " ";
  const GAME_KEYS = new Set([...Object.keys(MOVE_KEYS), BEAM_KEY]);

  // Sixteen headings, 22.5° apart, from +x towards +z: the cosines written out, so no machine computes them differently.
  const Q = [1, 0.9238795325112867, 0.7071067811865476, 0.3826834323650898, 0];
  const cos16 = k => { k = ((k % 16) + 16) % 16; return k <= 4 ? Q[k] : k <= 8 ? -Q[8 - k] : k <= 12 ? -Q[k - 8] : Q[16 - k]; };
  const sin16 = k => cos16(k - 4);
  // The nearest of the 16 headings to a direction.
  function headingOf(x, z) {
    let best = 0, most = -Infinity;
    for (let k = 0; k < 16; k++) { const d = cos16(k) * x + sin16(k) * z; if (d > most) { most = d; best = k; } }
    return best;
  }

  // ---- The ground ----
  // Rolling country: hills, each [x, z, height, radius], a hill's height falling off with the square of the distance d
  // from its middle as (1 - d² / r²)², summed at the points of a grid every GRID units, and the ground between them
  // flat triangles, two to a square, split along the diagonal from its far left corner to its near right one. The same
  // in every game: low hills in the pasture, a dip in its middle, and higher ones behind it and to the sides.
  const HILLS = [
    [-150, -120, 36, 170], [160, 90, 30, 150], [-190, 190, 24, 120], [190, -180, 28, 130], [10, 40, -14, 110],
    [-300, -470, 95, 230], [110, -560, 120, 260], [400, -430, 80, 190],
    [-420, -150, 55, 160], [-430, 160, 40, 150], [430, 0, 50, 170], [420, 260, 35, 140], [0, 430, 30, 200],
  ];
  const GRID = 20, GX = -400, GZ = -900, NX = 41, NZ = 73;  // the grid's far left corner, and its points across and down
  const HEIGHTS = new Float64Array(NX * NZ);
  for (let j = 0; j < NZ; j++) for (let i = 0; i < NX; i++) {
    const x = GX + i * GRID, z = GZ + j * GRID;
    let h = 0;
    for (const [hx, hz, a, r] of HILLS) {
      const t = ((x - hx) * (x - hx) + (z - hz) * (z - hz)) / (r * r);
      if (t < 1) h += a * (1 - t) * (1 - t);
    }
    HEIGHTS[j * NX + i] = h;
  }
  // The ground's height at (x, z).
  function ground(x, z) {
    let fx = (x - GX) / GRID, fz = (z - GZ) / GRID;
    const i = Math.min(NX - 2, Math.max(0, Math.floor(fx))), j = Math.min(NZ - 2, Math.max(0, Math.floor(fz)));
    fx -= i; fz -= j;
    const k = j * NX + i, h00 = HEIGHTS[k], h10 = HEIGHTS[k + 1], h01 = HEIGHTS[k + NX], h11 = HEIGHTS[k + NX + 1];
    return fx + fz <= 1 ? h00 + (h10 - h00) * fx + (h01 - h00) * fz : h11 + (h01 - h11) * (1 - fx) + (h10 - h11) * (1 - fz);
  }

  // Seeded PRNG so a seed always gives the same sheep.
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
  const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
  const clamp01 = t => (t <= 0 ? 0 : t >= 1 ? 1 : t);

  // ---- The rules ----
  class BeamUp {
    reset(seed) {
      this.rand = mulberry32(seed);
      this.frame = 0;
      this.done = false;
      this.ufo = { x: UFO_START[0], z: UFO_START[1], vx: 0, vz: 0 };   // its point on the ground, and its speed across it
      this.held = new Set();                         // the game's keys held after the last frame
      this.beam = false;                             // the beam shines this frame
      this.charge = BEAM_FRAMES;                     // the beam's charge, in frames of shining
      this.empty = false;                            // it ran out, and has not yet recharged in full
      this.taken = 0;                                // sheep beamed up: the score
      this.lifts = 0;                                // times the beam lifted a sheep off the ground
      this.drops = 0;                                // times a lifted sheep fell back to the ground
      this.beams = 0;                                // times the beam was fired
      this.emptyBeams = 0;                           // and of those, the times it took no sheep
      this.beamTook = false;                         // the beam now shining has taken a sheep
      this.keyPresses = 0;
      this.flash = -99;                              // the frame a sheep was last taken
      this.nextWave = null;                          // the frame the next wave comes, while waiting for it
      this.milestones = Object.fromEntries(MILESTONES.map(id => [id, null]));
      this.spawn(0);
    }

    get score() { return this.taken; }
    get gameplay() {
      return { taken: this.taken, lifts: this.lifts, drops: this.drops, beams: this.beams, empty_beams: this.emptyBeams,
        key_presses: this.keyPresses, raw_score: this.taken };
    }
    // Reached inside step(), after the frame count goes up: on the frame step produces.
    reach(id) { if (this.milestones[id] === null) this.milestones[id] = this.frame; }

    // A wave's sheep, on the ground inside SPAWN, at least AWAY from the UFO's point on the ground and SPACING apart.
    spawn(w) {
      const wave = WAVES[w], u = this.ufo;
      this.wave = w;
      this.sheep = [];
      while (this.sheep.length < wave.n) {
        const x = -SPAWN + Math.floor(this.rand() * (2 * SPAWN + 1)), z = -SPAWN + Math.floor(this.rand() * (2 * SPAWN + 1));
        if ((x - u.x) * (x - u.x) + (z - u.z) * (z - u.z) < AWAY * AWAY) continue;
        if (this.sheep.some(o => (o.x - x) * (o.x - x) + (o.z - z) * (o.z - z) < SPACING * SPACING)) continue;
        const heading = Math.floor(this.rand() * 16);
        // The first wave's sheep are there from the start, and each later wave's grow in over 8 frames.
        this.sheep.push({ x, z, h: 0, vh: 0, heading, moving: wave.speed > 0, running: false, rx: 0, rz: 0, turnAt: this.frame + this.turnGap(wave), taken: null,
          born: w ? this.frame : -8, fx: cos16(heading), fz: sin16(heading), walked: 0 });
      }
    }
    turnGap(wave) { return wave.turn[0] + Math.floor(this.rand() * (wave.turn[1] - wave.turn[0] + 1)); }

    // Advance one frame with this frame's action.
    step(action) {
      if (this.done) return;
      this.frame++;
      const down = (action.keys_down || []).filter(k => GAME_KEYS.has(k));
      this.keyPresses += down.length;
      for (const k of down) this.held.add(k);
      const active = new Set([...this.held, ...down]);
      for (const k of action.keys_up || []) this.held.delete(k);

      // The UFO heads the way of the keys held, at SPEED, its speed changing by at most ACC a frame.
      let kx = 0, kz = 0;
      for (const [k, [dx, dz]] of Object.entries(MOVE_KEYS)) if (active.has(k)) { kx += dx; kz += dz; }
      kx = clamp(kx, -1, 1); kz = clamp(kz, -1, 1);
      const u = this.ufo;
      let tx = 0, tz = 0;
      if (kx || kz) { const m = Math.sqrt(kx * kx + kz * kz); tx = kx / m * SPEED; tz = kz / m * SPEED; }
      let dx = tx - u.vx, dz = tz - u.vz;
      const dm = Math.sqrt(dx * dx + dz * dz);
      if (dm > ACC) { dx *= ACC / dm; dz *= ACC / dm; }
      u.vx += dx; u.vz += dz;
      u.x += u.vx; u.z += u.vz;
      if (u.x < -UFO_BOUND || u.x > UFO_BOUND) { u.x = clamp(u.x, -UFO_BOUND, UFO_BOUND); u.vx = 0; }
      if (u.z < -UFO_BOUND || u.z > UFO_BOUND) { u.z = clamp(u.z, -UFO_BOUND, UFO_BOUND); u.vz = 0; }
      // Space held shines the beam while it has charge, draining it; otherwise it recharges, and once it ran out, it
      // stays off until it is full again.
      if (this.empty && this.charge === BEAM_FRAMES) this.empty = false;
      const shining = active.has(BEAM_KEY) && !this.empty && this.charge > 0;
      if (shining && !this.beam) { this.beams++; this.beamTook = false; }
      if (!shining && this.beam && !this.beamTook) this.emptyBeams++;
      this.beam = shining;
      if (shining) { this.charge--; if (this.charge === 0) this.empty = true; }
      else this.charge = Math.min(BEAM_FRAMES, this.charge + REFILL);

      const wave = WAVES[this.wave];
      for (const s of this.sheep) {
        if (s.taken !== null) continue;
        // The last wave's sheep bolt as the UFO comes near, the way that is away from it, and run on, on the ground or
        // in the air, curving away from the fence, until the UFO is CALM away; then they walk on that way.
        const ex = s.x - u.x, ez = s.z - u.z, ed = Math.sqrt(ex * ex + ez * ez);
        if (wave.flee && !s.running && ed < FLEE) {
          s.running = true;
          if (ed > 0) { s.rx = ex / ed; s.rz = ez / ed; } else { s.rx = cos16(s.heading); s.rz = sin16(s.heading); }
        } else if (s.running && ed >= CALM) s.running = false;
        if (s.running) {
          const ax = wary(s.x), az = wary(s.z);
          if (ax || az) {
            const rx = s.rx + ax * SWERVE, rz = s.rz + az * SWERVE, l = Math.sqrt(rx * rx + rz * rz);
            if (l > 0) { s.rx = rx / l; s.rz = rz / l; }
          }
          if ((s.x + s.rx * RUN > SHEEP_BOUND && s.rx > 0) || (s.x + s.rx * RUN < -SHEEP_BOUND && s.rx < 0)) s.rx = -s.rx;
          if ((s.z + s.rz * RUN > SHEEP_BOUND && s.rz > 0) || (s.z + s.rz * RUN < -SHEEP_BOUND && s.rz < 0)) s.rz = -s.rz;
          s.x = clamp(s.x + s.rx * RUN, -SHEEP_BOUND, SHEEP_BOUND);
          s.z = clamp(s.z + s.rz * RUN, -SHEEP_BOUND, SHEEP_BOUND);
          s.heading = headingOf(s.rx, s.rz);
          s.moving = true;
          s.walked += RUN;
        }
        // At each turn a sheep picks a new heading, 22.5° to 90° either way, or, on the ground, may stop to graze.
        if (!s.running && wave.speed > 0 && this.frame >= s.turnAt) {
          s.turnAt = this.frame + this.turnGap(wave);
          if (s.h === 0 && this.rand() < wave.graze) s.moving = false;
          else {
            const d = 1 + Math.floor(this.rand() * 4);
            s.heading = (s.heading + (this.rand() < 0.5 ? d : 16 - d)) % 16;
            s.moving = true;
          }
        }
        // It walks on, on the ground or in the air, turning a step a frame away from the fence while it heads out
        // within WARY of it, and back off the fence should it reach it.
        if (!s.running && s.moving) {
          const ax = wary(s.x), az = wary(s.z);
          if ((ax || az) && cos16(s.heading) * ax + sin16(s.heading) * az < 0) {
            const l = (s.heading + 15) % 16, r = (s.heading + 1) % 16;
            s.heading = cos16(l) * ax + sin16(l) * az > cos16(r) * ax + sin16(r) * az ? l : r;
          }
          if ((s.x + cos16(s.heading) * wave.speed > SHEEP_BOUND && cos16(s.heading) > 0) ||
              (s.x + cos16(s.heading) * wave.speed < -SHEEP_BOUND && cos16(s.heading) < 0)) s.heading = (24 - s.heading) % 16;
          if ((s.z + sin16(s.heading) * wave.speed > SHEEP_BOUND && sin16(s.heading) > 0) ||
              (s.z + sin16(s.heading) * wave.speed < -SHEEP_BOUND && sin16(s.heading) < 0)) s.heading = (16 - s.heading) % 16;
          s.x = clamp(s.x + cos16(s.heading) * wave.speed, -SHEEP_BOUND, SHEEP_BOUND);
          s.z = clamp(s.z + sin16(s.heading) * wave.speed, -SHEEP_BOUND, SHEEP_BOUND);
          s.walked += wave.speed;
        }
        // The beam lifts it while its centre is in the circle, and it walks on, until its top reaches the UFO; out of
        // the circle, or once the beam stops, it falls.
        const bx = s.x - u.x, bz = s.z - u.z;
        if (this.beam && bx * bx + bz * bz <= R * R) {
          if (s.h === 0) { this.lifts++; this.reach("first_lift"); }
          s.moving = wave.speed > 0;
          s.vh = 0;
          s.h += RISE;
          if (s.h + SHEEP_H >= HEIGHT) this.take(s);
        } else if (s.h > 0) {
          s.vh -= GRAVITY;
          s.h += s.vh;
          if (s.h <= 0) { s.h = 0; s.vh = 0; this.drops++; }
        }
      }
      // Sheep on the ground that come too close are pushed apart, half each.
      const grounded = this.sheep.filter(s => s.taken === null && s.h === 0);
      for (let i = 0; i < grounded.length; i++) for (let j = i + 1; j < grounded.length; j++) {
        const a = grounded[i], b = grounded[j], ex = b.x - a.x, ez = b.z - a.z, dd = ex * ex + ez * ez;
        if (dd >= APART * APART) continue;
        const d = Math.sqrt(dd), push = (APART - d) / 2, [ox, oz] = d === 0 ? [push, 0] : [ex / d * push, ez / d * push];
        a.x = clamp(a.x - ox, -SHEEP_BOUND, SHEEP_BOUND); a.z = clamp(a.z - oz, -SHEEP_BOUND, SHEEP_BOUND);
        b.x = clamp(b.x + ox, -SHEEP_BOUND, SHEEP_BOUND); b.z = clamp(b.z + oz, -SHEEP_BOUND, SHEEP_BOUND);
      }
      // Which way each sheep faces, for the picture: turning towards the way it goes over a few frames.
      for (const s of this.sheep) {
        if (s.taken !== null || !s.moving) continue;
        const gx = s.running ? s.rx : cos16(s.heading), gz = s.running ? s.rz : sin16(s.heading);
        const fx = s.fx + (gx - s.fx) * 0.35, fz = s.fz + (gz - s.fz) * 0.35, l = Math.sqrt(fx * fx + fz * fz);
        if (l > 0.01) { s.fx = fx / l; s.fz = fz / l; }
      }

      if (this.nextWave === null && this.sheep.every(s => s.taken !== null)) {
        if (this.wave === WAVES.length - 1) this.done = true;
        else this.nextWave = this.frame + WAVE_PAUSE;
      }
      if (this.nextWave !== null && this.frame >= this.nextWave) { this.nextWave = null; this.spawn(this.wave + 1); }
      if (this.frame >= EPISODE_FRAMES) this.done = true;
    }

    take(s) {
      s.taken = this.frame;
      this.taken++;
      this.beamTook = true;
      this.flash = this.frame;
      this.reach("first_sheep");
      if (this.taken >= 3) this.reach("three_sheep");
      if (this.taken >= TOTAL) this.reach("all_sheep");
    }
  }

  // ---- The camera ----
  // A parallel projection looking down at about 32° (sine 0.53), S px to a unit. With the view unscrolled, the
  // point (0, 0, 0) is drawn at (CX, CY) in the frame. The view scrolls with the UFO, a little behind it: by
  // round(x KX) px across and round(z KY) down for the UFO over (x, z), at most OX and OY, and the whole pasture, every
  // sheep and the UFO with its circle on the ground stay in view wherever it is.
  const SIN_P = 0.53, COS_P = Math.sqrt(1 - SIN_P * SIN_P), S = 1.15, CX = 384, CY = 484;
  const OX = 20, OY = 20, KX = OX / UFO_BOUND, KY = OY / UFO_BOUND;
  const scrollX = x => clamp(Math.round(x * KX), -OX, OX), scrollY = z => clamp(Math.round(z * KY), -OY, OY);
  // The picture of the whole country is the frame and the scroll each way, W1 by H1 px, drawn at twice the size each
  // way, W2 by H2: the sample at (i, j) sits at (i + 0.5, j + 0.5) / 2 in it, and the frame scrolled by (sx, sy) shows
  // its pixels from (OX + sx, OY + sy).
  const W1 = SIZE + 2 * OX, H1 = SIZE + 2 * OY, W2 = 2 * W1, H2 = 2 * H1;
  const S2 = 2 * S, CX2 = 2 * (CX + OX), CY2 = 2 * (CY + OY);
  // A point's place in the 2x picture, and how near it is to the camera along its view, written into P.
  const P = [0, 0, 0];
  function project(x, y, z) {
    P[0] = CX2 + S2 * x; P[1] = CY2 - S2 * (y * COS_P - z * SIN_P); P[2] = y * SIN_P + z * COS_P;
    return P;
  }

  // ---- Colours ----
  // Colours as the 32-bit words of an RGBA pixel buffer, little-endian, as every browser lays them out.
  const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
  const word = (r, g, b) => (0xff000000 | (b << 16) | (g << 8) | r) >>> 0;
  const toWord = c => word(c[0], c[1], c[2]);
  // Our own blend: colour a moved towards b by t, from 0 to 1, each channel rounded.
  function blend(a, b, t) {
    const s = 1 - t;
    const r = ((a & 255) * s + (b & 255) * t + 0.5) | 0;
    const g = (((a >>> 8) & 255) * s + ((b >>> 8) & 255) * t + 0.5) | 0;
    const bl = (((a >>> 16) & 255) * s + ((b >>> 16) & 255) * t + 0.5) | 0;
    return (0xff000000 | (bl << 16) | (g << 8) | r) >>> 0;
  }
  // A colour darkened by k, from 0 (as it is) to 1 (black).
  function darken(a, k) {
    const s = 1 - k;
    return word(((a & 255) * s + 0.5) | 0, (((a >>> 8) & 255) * s + 0.5) | 0, (((a >>> 16) & 255) * s + 0.5) | 0);
  }
  const C = Object.fromEntries(Object.entries({
    stripeA: "#6ab046", stripeB: "#5ea33e", meadow: "#7fb454", meadowDark: "#6c9f45", meadowLight: "#8cbf5c",
    post: "#7a5232", rail: "#9a6a3e", trunk: "#6e4a2d", leafA: "#3f8c3a", leafB: "#4d9e3f", leafC: "#357a33",
    wool: "#f2efe6", woolLight: "#f8f6ef", woolDark: "#e6e1d4", face: "#3d3431", hoof: "#2c2624", ear: "#4a3e3a",
    hull: "#7aa0d8", hullDark: "#4d6a98", rim: "#3e4a66", dome: "#e0453c", domeTop: "#f07a5a",
    lamp: "#ffd24a", lampDim: "#8a6a2a", emitterOn: "#fff0a0", emitterOff: "#39404f",
    beam: "#ffec7a", glow: "#fff3a0",
    hud: "#1a2420", hudEdge: "#33463c", label: "#a9c4a0", value: "#ffe08a", pip: "#f2efe6", socket: "#2a3a31", socketRim: "#3d5246",
    card: "#16201b", cardEdge: "#ffd24a", cardText: "#fff6dc",
  }).map(([k, v]) => [k, rgb(v)]));
  const Wd = Object.fromEntries(Object.entries(C).map(([k, v]) => [k, toWord(v)]));
  // The light, from the upper left and in front, and the half-way vector between it and the view, for shine.
  const L = (() => { const x = -0.45, y = 0.8, z = 0.4, l = Math.sqrt(x * x + y * y + z * z); return [x / l, y / l, z / l]; })();
  const HV = (() => { const x = L[0], y = L[1] + SIN_P, z = L[2] + COS_P, l = Math.sqrt(x * x + y * y + z * z); return [x / l, y / l, z / l]; })();
  // A face's colour, lit by L: ambient light, the light on it, and for shiny faces a highlight. The ground's faces are
  // lit as if their slopes were RELIEF times as steep, so its gentle hills show.
  const RELIEF = 3;
  function lit(c, nx, ny, nz, shine, relief) {
    if (relief) { const l = Math.sqrt(nx * nx * RELIEF * RELIEF + ny * ny + nz * nz * RELIEF * RELIEF); nx = nx * RELIEF / l; ny /= l; nz = nz * RELIEF / l; }
    const d = nx * L[0] + ny * L[1] + nz * L[2], k = 0.62 + 0.48 * (d > 0 ? d : 0);
    let sp = 0;
    if (shine) {
      let h = nx * HV[0] + ny * HV[1] + nz * HV[2];
      h = h > 0 ? h * h : 0; h *= h; h *= h; h *= h;  // h^16
      sp = shine * h;
    }
    return word(clamp((c[0] * k + sp + 0.5) | 0, 0, 255), clamp((c[1] * k + sp + 0.5) | 0, 0, 255), clamp((c[2] * k + sp + 0.5) | 0, 0, 255));
  }

  // ---- The 2x picture ----
  // The country alone, drawn once, and the picture as drawn now: each sample's colour and how near it is, and, for
  // the country, whether the sample is ground, which shadows fall on.
  const col2 = new Uint32Array(W2 * H2), dep2 = new Float32Array(W2 * H2);
  const bgCol2 = new Uint32Array(W2 * H2), bgDep2 = new Float32Array(W2 * H2), isGround = new Uint8Array(W2 * H2);
  let groundFlag = -1;  // while the country is drawn, 1 for the ground's triangles and 0 for the rest; -1 after
  // The box round what was drawn since box.reset(), in 2x pixels: [x0, y0, x1, y1), for the rectangles to redraw.
  const box = { x0: W2, y0: H2, x1: 0, y1: 0,
    reset() { this.x0 = W2; this.y0 = H2; this.x1 = 0; this.y1 = 0; },
    add(x0, y0, x1, y1) { if (x0 < this.x0) this.x0 = x0; if (y0 < this.y0) this.y0 = y0; if (x1 > this.x1) this.x1 = x1; if (y1 > this.y1) this.y1 = y1; },
  };

  // A triangle, its corners in 2x pixels with how near they are, filled where it is nearer than what is there, sampled
  // at the samples' centres.
  function fillTri(ax, ay, az, bx, by, bz, cx, cy, cz, colour) {
    let area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
    if (area === 0) return;
    if (area < 0) { let t = bx; bx = cx; cx = t; t = by; by = cy; cy = t; t = bz; bz = cz; cz = t; area = -area; }
    const x0 = Math.max(0, Math.floor(Math.min(ax, bx, cx))), x1 = Math.min(W2 - 1, Math.ceil(Math.max(ax, bx, cx)));
    const y0 = Math.max(0, Math.floor(Math.min(ay, by, cy))), y1 = Math.min(H2 - 1, Math.ceil(Math.max(ay, by, cy)));
    if (x0 > x1 || y0 > y1) return;
    box.add(x0, y0, x1 + 1, y1 + 1);
    const inv = 1 / area, d0 = by - cy, d1 = cy - ay, d2 = ay - by;
    for (let y = y0; y <= y1; y++) {
      const py = y + 0.5, px = x0 + 0.5;
      let e0 = (cx - bx) * (py - by) - (cy - by) * (px - bx);
      let e1 = (ax - cx) * (py - cy) - (ay - cy) * (px - cx);
      let e2 = (bx - ax) * (py - ay) - (by - ay) * (px - ax);
      for (let x = x0, i = y * W2 + x0; x <= x1; x++, i++, e0 += d0, e1 += d1, e2 += d2) {
        if (e0 < 0 || e1 < 0 || e2 < 0) continue;
        const z = (e0 * az + e1 * bz + e2 * cz) * inv;
        if (z > dep2[i]) { dep2[i] = z; col2[i] = colour; if (groundFlag >= 0) isGround[i] = groundFlag; }
      }
    }
  }

  // ---- Meshes ----
  // A mesh is a list of triangles, each [x0, y0, z0, x1, y1, z1, x2, y2, z2, material], turned so that its corners run
  // round its outward side; a part's triangles are turned outward from the part's centre.
  function outward(tris, cx, cy, cz) {
    for (const t of tris) {
      const ux = t[3] - t[0], uy = t[4] - t[1], uz = t[5] - t[2], vx = t[6] - t[0], vy = t[7] - t[1], vz = t[8] - t[2];
      const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
      if (nx * (t[0] - cx) + ny * (t[1] - cy) + nz * (t[2] - cz) < 0) {
        for (let k = 0; k < 3; k++) { const a = t[3 + k]; t[3 + k] = t[6 + k]; t[6 + k] = a; }
      }
    }
    return tris;
  }
  const quad = (a, b, c, d, m) => [[...a, ...b, ...c, m], [...a, ...c, ...d, m]];
  // A box from its centre and size.
  function cuboid(cx, cy, cz, sx, sy, sz, m) {
    const x0 = cx - sx / 2, x1 = cx + sx / 2, y0 = cy - sy / 2, y1 = cy + sy / 2, z0 = cz - sz / 2, z1 = cz + sz / 2;
    const v = (i) => [i & 1 ? x1 : x0, i & 2 ? y1 : y0, i & 4 ? z1 : z0];
    const faces = [[0, 1, 3, 2], [4, 5, 7, 6], [0, 1, 5, 4], [2, 3, 7, 6], [0, 2, 6, 4], [1, 3, 7, 5]];
    return outward(faces.flatMap(([a, b, c, d]) => quad(v(a), v(b), v(c), v(d), m)), cx, cy, cz);
  }
  // A bar `w` wide and `t` thick from p to q, two points [x, y, z] apart along x or along z, its ends level: a rail.
  function bar(p, q, w, t, m) {
    const alongX = p[0] !== q[0], sx = alongX ? 0 : w / 2, sz = alongX ? w / 2 : 0;
    const at = (o, a, b) => [o[0] + a * sx, o[1] + b * t / 2, o[2] + a * sz];
    const [p0, p1, p2, p3] = [at(p, -1, -1), at(p, 1, -1), at(p, 1, 1), at(p, -1, 1)];
    const [q0, q1, q2, q3] = [at(q, -1, -1), at(q, 1, -1), at(q, 1, 1), at(q, -1, 1)];
    const tris = [...quad(p0, p1, q1, q0, m), ...quad(p3, p2, q2, q3, m), ...quad(p0, p3, q3, q0, m), ...quad(p1, p2, q2, q1, m),
      ...quad(p0, p1, p2, p3, m), ...quad(q0, q1, q2, q3, m)];
    return outward(tris, (p[0] + q[0]) / 2, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2);
  }
  // A faceted ball: an icosahedron, split once or not, its corners pushed out to the ellipsoid of radii (rx, ry, rz),
  // each by its own bump from `bumps`, so wool and leaves look tufted.
  const ICO = (() => {
    const g = (1 + Math.sqrt(5)) / 2;
    const v = [[-1, g, 0], [1, g, 0], [-1, -g, 0], [1, -g, 0], [0, -1, g], [0, 1, g], [0, -1, -g], [0, 1, -g], [g, 0, -1], [g, 0, 1], [-g, 0, -1], [-g, 0, 1]];
    const f = [[0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11], [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8],
      [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9], [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1]];
    const unit = p => { const l = Math.sqrt(p[0] * p[0] + p[1] * p[1] + p[2] * p[2]); return [p[0] / l, p[1] / l, p[2] / l]; };
    const once = [];
    for (const [a, b, c] of f) {
      const A = unit(v[a]), B = unit(v[b]), Cc = unit(v[c]);
      const ab = unit(A.map((x, i) => (x + B[i]) / 2)), bc = unit(B.map((x, i) => (x + Cc[i]) / 2)), ca = unit(Cc.map((x, i) => (x + A[i]) / 2));
      once.push([A, ab, ca], [ab, B, bc], [ca, bc, Cc], [ab, bc, ca]);
    }
    return { 0: f.map(([a, b, c]) => [unit(v[a]), unit(v[b]), unit(v[c])]), 1: once };
  })();
  function ball(cx, cy, cz, rx, ry, rz, split, m, bumps = 0, salt = 1) {
    const bump = p => {
      if (!bumps) return 1;
      // The same bump for the same corner, from its place.
      let s = Math.imul(Math.round(p[0] * 1000) + 7919 * salt, 73856093) ^ Math.imul(Math.round(p[1] * 1000), 19349663) ^ Math.imul(Math.round(p[2] * 1000), 83492791);
      s = Math.imul(s ^ (s >>> 13), 1274126177);
      return 1 + bumps * ((((s ^ (s >>> 16)) >>> 0) % 1000) / 500 - 1);
    };
    const tris = ICO[split].map(tri => {
      const out = [];
      for (const p of tri) { const k = bump(p); out.push(cx + p[0] * rx * k, cy + p[1] * ry * k, cz + p[2] * rz * k); }
      out.push(typeof m === "function" ? m() : m);
      return out;
    });
    return outward(tris, cx, cy, cz);
  }
  // A solid of revolution about the y axis, from a profile of [r, y] from bottom to top, in 16 sides, each ring of
  // faces between two points of the profile with its own material: mats[k] for the faces between points k and k + 1,
  // or a function of the side, for lamps.
  function lathe(profile, mats, cy = 0) {
    const tris = [];
    for (let k = 0; k + 1 < profile.length; k++) {
      const [r0, y0] = profile[k], [r1, y1] = profile[k + 1];
      for (let s = 0; s < 16; s++) {
        const m = typeof mats[k] === "function" ? mats[k](s) : mats[k];
        const a = [r0 * cos16(s), y0, r0 * sin16(s)], b = [r0 * cos16(s + 1), y0, r0 * sin16(s + 1)];
        const c = [r1 * cos16(s + 1), y1, r1 * sin16(s + 1)], d = [r1 * cos16(s), y1, r1 * sin16(s)];
        if (r0 > 0) tris.push([...a, ...b, ...c, m]);
        if (r1 > 0) tris.push([...a, ...c, ...d, m]);
      }
    }
    return outward(tris, 0, cy, 0);
  }

  // A mesh drawn into the 2x picture: each corner turned by the 3x3 matrix M (row-major, or none), scaled by sc and
  // moved by (tx, ty, tz), each face facing the camera lit and filled. paint(material) gives a face's colour and shine.
  const SHADE = [null, 0, false];
  function drawMesh(tris, M, sc, tx, ty, tz, paint) {
    const w = [0, 0, 0, 0, 0, 0, 0, 0, 0], s = [0, 0, 0, 0, 0, 0, 0, 0, 0];
    for (const t of tris) {
      for (let k = 0; k < 9; k += 3) {
        let x = t[k] * sc, y = t[k + 1] * sc, z = t[k + 2] * sc;
        if (M) { const a = x, b = y, c = z; x = M[0] * a + M[1] * b + M[2] * c; y = M[3] * a + M[4] * b + M[5] * c; z = M[6] * a + M[7] * b + M[8] * c; }
        w[k] = x + tx; w[k + 1] = y + ty; w[k + 2] = z + tz;
      }
      const ux = w[3] - w[0], uy = w[4] - w[1], uz = w[5] - w[2], vx = w[6] - w[0], vy = w[7] - w[1], vz = w[8] - w[2];
      let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
      // Facing away from the camera, which looks along (0, -SIN_P, -COS_P): hidden.
      if (ny * SIN_P + nz * COS_P <= 0) continue;
      const nl = Math.sqrt(nx * nx + ny * ny + nz * nz);
      nx /= nl; ny /= nl; nz /= nl;
      for (let k = 0; k < 9; k += 3) { project(w[k], w[k + 1], w[k + 2]); s[k] = P[0]; s[k + 1] = P[1]; s[k + 2] = P[2]; }
      paint(t[9]);
      fillTri(s[0], s[1], s[2], s[3], s[4], s[5], s[6], s[7], s[8], lit(SHADE[0], nx, ny, nz, SHADE[1], SHADE[2]));
    }
  }
  // A turn about the y axis that sends x to (fx, 0, fz), for a sheep facing that way.
  const facingTurn = (fx, fz) => [fx, 0, -fz, 0, 1, 0, fz, 0, fx];
  // A turn by angle θ about the unit axis k, with τ = tan(θ/2) (Cayley's form, as in Paddle Bounce):
  //   I + 2 / (1 + τ²) (τ K + τ² K²),   K the cross product with k,
  // from + - * / alone.
  function turnBy(k, tau) {
    const [x, y, z] = k, f = 2 / (1 + tau * tau), K = [0, -z, y, z, 0, -x, -y, x, 0];
    const K2 = [x * x - 1, x * y, x * z, x * y, y * y - 1, y * z, x * z, y * z, z * z - 1];
    return K.map((v, i) => (i % 4 === 0 ? 1 : 0) + f * (tau * v + tau * tau * K2[i]));
  }

  // ---- On the ground ----
  // A round patch of ground at (cx, cz), radius r with a soft edge `soft` wide, each sample of ground in it changed by
  // paint(colour, share of the sample inside, distance from the middle). Only the ground is changed, found from the
  // country's own picture, and each sample's point on the ground is worked out from its place and how near it is.
  function onGround(cx, cz, r, soft, paint) {
    const reach = r + soft / 2;
    let lo = Infinity, hi = -Infinity;
    for (const [dx, dz] of [[0, 0], [-1, -1], [1, -1], [-1, 1], [1, 1], [0, -1], [0, 1], [-1, 0], [1, 0]]) {
      const h = ground(cx + dx * reach, cz + dz * reach);
      if (h < lo) lo = h;
      if (h > hi) hi = h;
    }
    const x0 = Math.max(0, Math.floor(CX2 + S2 * (cx - reach))), x1 = Math.min(W2 - 1, Math.ceil(CX2 + S2 * (cx + reach)));
    const y0 = Math.max(0, Math.floor(project(cx, hi + 8, cz - reach)[1])), y1 = Math.min(H2 - 1, Math.ceil(project(cx, lo - 8, cz + reach)[1]));
    if (x0 > x1 || y0 > y1) return;
    box.add(x0, y0, x1 + 1, y1 + 1);
    for (let y = y0; y <= y1; y++) {
      const a = (CY2 - (y + 0.5)) / S2;  // y COS_P - z SIN_P, for every point drawn on this row
      for (let x = x0, i = y * W2 + x0; x <= x1; x++, i++) {
        if (!isGround[i]) continue;
        const z = dep2[i] * COS_P - a * SIN_P, gx = (x + 0.5 - CX2) / S2 - cx, gz = z - cz;
        const d = Math.sqrt(gx * gx + gz * gz), cover = clamp01((reach - d) / soft);
        if (cover > 0) col2[i] = paint(col2[i], cover, d);
      }
    }
  }

  // ---- The country, which never moves, drawn once ----
  // The ground's triangles: in the pasture, mown stripes 60 wide across it; outside it, meadow in three greens, a
  // triangle at a time.
  function country() {
    const tris = [];
    const spot = (i, j, k) => { let h = Math.imul(i, 374761393) ^ Math.imul(j, 668265263) ^ Math.imul(k, 2246822519); h = Math.imul(h ^ (h >>> 13), 1274126177); return ((h ^ (h >>> 16)) >>> 0) % 7; };
    for (let j = 0; j + 1 < NZ; j++) for (let i = 0; i + 1 < NX; i++) {
      const x0 = GX + i * GRID, z0 = GZ + j * GRID, x1 = x0 + GRID, z1 = z0 + GRID, k = j * NX + i;
      const a = [x0, HEIGHTS[k], z0], b = [x1, HEIGHTS[k + 1], z0], c = [x0, HEIGHTS[k + NX], z1], d = [x1, HEIGHTS[k + NX + 1], z1];
      const inside = x0 >= -FENCE && x1 <= FENCE && z0 >= -FENCE && z1 <= FENCE;
      for (const [t, half] of [[[a, c, b], 0], [[b, c, d], 1]]) {
        const m = inside ? (Math.floor((z0 + FENCE) / 60) % 2 ? C.stripeB : C.stripeA)
          : [C.meadow, C.meadow, C.meadow, C.meadowDark, C.meadowDark, C.meadowLight, C.meadow][spot(i, j, half)];
        tris.push([...t[0], ...t[1], ...t[2], m]);
      }
    }
    return tris;
  }
  // Trees round the pasture: [x, z, size].
  const TREES = [
    [-280, -380, 1.1], [-200, -430, 0.95], [-90, -400, 1.05], [20, -450, 1.2], [130, -390, 0.9], [230, -440, 1.1], [300, -370, 1],
    [-330, -470, 1.2], [-20, -520, 1], [180, -520, 1.15], [320, -510, 1],
    [-322, -220, 0.9], [-325, -60, 1], [-320, 120, 0.95], [322, -150, 1], [325, 40, 0.9], [320, 200, 1.05],
  ];
  const leaf = (() => { let n = 0; return () => [C.leafA, C.leafB, C.leafC][(n = (n * 7 + 3) % 11) % 3]; })();
  function farm() {
    const tris = [];
    // The fence round the pasture: posts every 50 standing on the ground, and two rails from post to post.
    const posts = [];
    for (let k = -FENCE; k <= FENCE; k += 50) posts.push([k, -FENCE], [k, FENCE], [-FENCE, k], [FENCE, k]);
    const seen = new Set();
    for (const [x, z] of posts) {
      if (seen.has(x + "," + z)) continue;
      seen.add(x + "," + z);
      tris.push(...cuboid(x, ground(x, z) + 11, z, 5, 26, 5, C.post));
    }
    for (const y of [10, 19]) {
      for (let k = -FENCE; k < FENCE; k += 50) {
        for (const [p, q] of [[[k, -FENCE], [k + 50, -FENCE]], [[k, FENCE], [k + 50, FENCE]], [[-FENCE, k], [-FENCE, k + 50]], [[FENCE, k], [FENCE, k + 50]]]) {
          tris.push(...bar([p[0], ground(p[0], p[1]) + y, p[1]], [q[0], ground(q[0], q[1]) + y, q[1]], 2.5, 3, C.rail));
        }
      }
    }
    // The trees: a trunk and a crown of leaves, two balls for the bigger ones.
    for (const [x, z, s] of TREES) {
      const g = ground(x, z);
      tris.push(...cuboid(x, g + 12 * s - 3, z, 8 * s, 24 * s + 6, 8 * s, C.trunk));
      tris.push(...ball(x, g + 40 * s, z, 24 * s, 21 * s, 24 * s, 1, leaf, 0.08, Math.round(x + z)));
      if (s >= 1) tris.push(...ball(x + 10 * s, g + 56 * s, z - 4 * s, 15 * s, 14 * s, 15 * s, 0, leaf, 0.06, Math.round(x - z)));
    }
    return tris;
  }
  const paintPlain = c => { SHADE[0] = c; SHADE[1] = 0; SHADE[2] = false; };
  const paintGround = c => { SHADE[0] = c; SHADE[1] = 0; SHADE[2] = true; };
  {
    dep2.fill(-1e9);
    groundFlag = 1;
    drawMesh(country(), null, 1, 0, 0, 0, paintGround);
    // The trees' shadows, straight below their crowns, as every shadow here is.
    for (const [x, z, s] of TREES) onGround(x, z, 26 * s, 14, (c, cover) => darken(c, 0.32 * cover));
    groundFlag = 0;
    drawMesh(farm(), null, 1, 0, 0, 0, paintPlain);
    groundFlag = -1;
    bgCol2.set(col2);
    bgDep2.set(dep2);
  }

  // ---- The sheep and the UFO ----
  // A sheep facing +x, its feet on the grass at the origin: a tufted ball of wool, a dark face with ears, and four legs,
  // which are drawn apart so they can step.
  // The wool's faces take three shades in turn, so its tufts show.
  const tufts = (() => { let n = 0; return () => ["wool", "woolLight", "woolDark"][(n = (n + 1) % 3)]; })();
  const SHEEP_BODY = [
    ...ball(0, 18, 0, 16, 11.5, 12, 1, tufts, 0.07, 3),
    ...ball(-15, 21, 0, 4, 4, 4, 0, tufts, 0.05, 5),
    ...ball(16.5, 22, 0, 7, 6.2, 5.6, 0, "face", 0, 0),
    ...cuboid(14.5, 26.5, 6, 2.6, 2, 4, "ear"), ...cuboid(14.5, 26.5, -6, 2.6, 2, 4, "ear"),
  ];
  const SHEEP_LEG = cuboid(0, 5.5, 0, 3.4, 11, 3.4, "hoof");
  const LEGS = [[8, 5.5], [8, -5.5], [-8, 5.5], [-8, -5.5]];
  const paintSheep = m => { SHADE[0] = C[m]; SHADE[1] = 0; SHADE[2] = false; };
  // The UFO, as in the reference: a blue metal saucer with a ring of lamps round its rim, a red dome on top and the
  // beam's emitter underneath, its middle UFO_MIDDLE above its underside.
  const UFO = lathe([[0, -6], [15, -6], [27, -3.5], [41, 0], [42, 3], [41, 5.5], [32, 8], [20, 10.5], [17.5, 10.5], [15, 16], [9.5, 20], [0, 22]],
    ["emitter", "hullDark", "hullDark", s => ["lamp", s], s => ["lamp", s], "hull", "hull", "hull", "dome", "dome", "domeTop"], 5);
  function paintUfo(game) {
    const f = game.frame, flash = f - game.flash < 8;
    return m => {
      SHADE[1] = 0; SHADE[2] = false;
      if (Array.isArray(m)) {
        // The lamps run round the rim, one in four lit, a step every 2 frames.
        SHADE[0] = (m[1] + (f >> 1)) % 4 === 0 || flash ? C.lamp : (m[1] % 2 ? C.rim : C.lampDim);
      } else if (m === "emitter") SHADE[0] = game.beam || flash ? C.emitterOn : C.emitterOff;
      else { SHADE[0] = C[m]; if (m === "hull" || m === "dome" || m === "domeTop") SHADE[1] = 40; }
    };
  }

  // A triangle wave from 0 to 1 and back, `period` long.
  const tri01 = (v, period) => { const m = ((v % (2 * period)) + 2 * period) % (2 * period); return m < period ? m / period : 2 - m / period; };

  function drawSheep(game, s) {
    const grow = clamp01((game.frame - s.born + 1) / 8), sc = 1.5 * (0.35 + 0.65 * grow);
    const M = facingTurn(s.fx, s.fz), lifted = s.h > 0, y = ground(s.x, s.z) + s.h;
    // Walking, the legs step in pairs as it goes, and running, the further; lifted, they kick, faster.
    const phase = lifted ? tri01(game.frame, 3) : tri01(s.walked, s.running ? 9 : 7);
    const swing = (s.moving || lifted ? (lifted || s.running ? 4.5 : 3.2) : 0) * (2 * phase - 1);
    const bob = !lifted && s.moving ? 0.8 * tri01(s.walked, 3.5) : 0;
    drawMesh(SHEEP_BODY, M, sc, s.x, y + bob, s.z, paintSheep);
    for (let k = 0; k < 4; k++) {
      const [lx, lz] = LEGS[k], sw = k === 0 || k === 3 ? swing : -swing;
      const x = (lx + sw) * sc, z = lz * sc;
      drawMesh(SHEEP_LEG, M, sc, s.x + x * s.fx - z * s.fz, y, s.z + x * s.fz + z * s.fx, paintSheep);
    }
  }

  // The beam: a cone of yellow light from the UFO's underside down to its circle on the ground, its sides brighter and
  // its top brighter still, laid over whatever is behind it or in it.
  const BEAM = Wd.beam;
  function drawBeam(u, floor) {
    const top = project(u.x, floor + HEIGHT, u.z), mx = top[0], ty = top[1], tn = top[2];
    const bot = project(u.x, floor, u.z), by = bot[1], bn = bot[2];
    const wt = S2 * 15, wb = S2 * R, eb = S2 * R * SIN_P;  // the circle on the ground is drawn eb tall, half across
    const y0 = Math.max(0, Math.floor(ty)), y1 = Math.min(H2 - 1, Math.ceil(by + eb));
    for (let y = y0; y <= y1; y++) {
      const py = y + 0.5, t = clamp01((py - ty) / (by - ty));
      const hw = py > by ? wb * Math.sqrt(Math.max(0, 1 - ((py - by) / eb) * ((py - by) / eb))) : wt + (wb - wt) * t;
      if (hw <= 0) continue;
      // Along the beam, its front, nearer the camera than its middle by its radius there.
      const front = tn + (bn - tn) * t + (15 + (R - 15) * t) * COS_P;
      const x0 = Math.max(0, Math.floor(mx - hw)), x1 = Math.min(W2 - 1, Math.ceil(mx + hw));
      box.add(x0, y, x1 + 1, y + 1);
      for (let x = x0, i = y * W2 + x0; x <= x1; x++, i++) {
        const q = Math.abs(x + 0.5 - mx) / hw;
        if (q >= 1 || dep2[i] > front) continue;
        const q2 = q * q, edge = q2 * q2 * q2;
        col2[i] = blend(col2[i], BEAM, 0.2 + 0.18 * (1 - t) + 0.3 * edge);
      }
    }
  }

  function drawScene(game, rects) {
    const u = game.ufo, live = game.sheep.filter(s => s.taken === null), floor = ground(u.x, u.z);
    // Each sheep's shadow, straight below it, which marks where it is over the ground as the beam lifts it: lighter and
    // softer the higher it is.
    for (const s of live) {
      box.reset();
      const k = clamp01(1 - s.h / 260);
      onGround(s.x, s.z, 21, 6 + s.h * 0.08, (c, cover) => darken(c, 0.36 * k * cover));
      rects.push([box.x0, box.y0, box.x1, box.y1]);
    }
    // The UFO's shadow, the size of the circle the beam lights; with the beam shining, the circle glows instead.
    box.reset();
    if (game.beam) onGround(u.x, u.z, R, 3, (c, cover, d) => blend(c, Wd.glow, cover * (0.38 + 0.4 * clamp01((d - R + 7) / 5))));
    else onGround(u.x, u.z, R, 6, (c, cover) => darken(c, 0.24 * cover));
    rects.push([box.x0, box.y0, box.x1, box.y1]);
    // The sheep from the back to the front, which the depth test does not need but keeps the order fixed.
    for (const s of live.slice().sort((a, b) => a.z - b.z)) { box.reset(); drawSheep(game, s); rects.push([box.x0, box.y0, box.x1, box.y1]); }
    box.reset();
    if (game.beam) drawBeam(u, floor);
    // The UFO leans the way it flies, by up to about 9°.
    const sp = Math.sqrt(u.vx * u.vx + u.vz * u.vz);
    const M = sp > 0.01 ? turnBy([u.vz / sp, 0, -u.vx / sp], 0.08 * sp / SPEED) : null;
    drawMesh(UFO, M, 1, u.x, floor + HEIGHT + UFO_MIDDLE, u.z, paintUfo(game));
    rects.push([box.x0, box.y0, box.x1, box.y1]);
  }

  // ---- The frame ----
  const canvas = document.getElementById("screen");
  const g = canvas.getContext("2d", { alpha: false });
  const image = g.createImageData(SIZE, SIZE);
  const pixels = new Uint32Array(image.data.buffer);
  const HUD_H = 52;
  // A rectangle of the 2x picture [x0, x1) by [y0, y1), averaged down into the frame scrolled by (sx, sy), where it
  // shows, below the bar; true if any pixel changed.
  function downsample(x0, y0, x1, y1, sx, sy) {
    const ox = OX + sx, oy = OY + sy;
    const bx0 = Math.max(x0 >> 1, ox), bx1 = Math.min((x1 + 1) >> 1, ox + SIZE);
    const by0 = Math.max(y0 >> 1, oy + HUD_H), by1 = Math.min((y1 + 1) >> 1, oy + SIZE);
    let changed = false;
    for (let by = by0; by < by1; by++) {
      for (let bx = bx0, i = 2 * by * W2 + 2 * bx0, o = (by - oy) * SIZE + bx0 - ox; bx < bx1; bx++, i += 2, o++) {
        const a = col2[i], b = col2[i + 1], c = col2[i + W2], d = col2[i + W2 + 1];
        const r = ((a & 255) + (b & 255) + (c & 255) + (d & 255) + 2) >> 2;
        const gg = (((a >>> 8) & 255) + ((b >>> 8) & 255) + ((c >>> 8) & 255) + ((d >>> 8) & 255) + 2) >> 2;
        const bl = (((a >>> 16) & 255) + ((b >>> 16) & 255) + ((c >>> 16) & 255) + ((d >>> 16) & 255) + 2) >> 2;
        const v = (0xff000000 | (bl << 16) | (gg << 8) | r) >>> 0;
        if (pixels[o] !== v) { pixels[o] = v; changed = true; }
      }
    }
    return changed;
  }
  // The rectangles of the 2x picture drawn over last frame, put back as the country alone.
  function restore(rects) {
    for (const [x0, y0, x1, y1] of rects) {
      for (let y = y0; y < y1; y++) {
        const a = y * W2 + x0, b = y * W2 + x1;
        col2.set(bgCol2.subarray(a, b), a);
        dep2.set(bgDep2.subarray(a, b), a);
      }
    }
  }
  // The country alone, averaged down once, W1 by H1, which the frame shows a window of as the view scrolls.
  const BG1 = new Uint32Array(W1 * H1);
  {
    for (let by = 0; by < H1; by++) {
      for (let bx = 0, i = 2 * by * W2; bx < W1; bx++, i += 2) {
        const a = col2[i], b = col2[i + 1], c = col2[i + W2], d = col2[i + W2 + 1];
        const r = ((a & 255) + (b & 255) + (c & 255) + (d & 255) + 2) >> 2;
        const gg = (((a >>> 8) & 255) + ((b >>> 8) & 255) + ((c >>> 8) & 255) + ((d >>> 8) & 255) + 2) >> 2;
        const bl = (((a >>> 16) & 255) + ((b >>> 16) & 255) + ((c >>> 16) & 255) + ((d >>> 16) & 255) + 2) >> 2;
        BG1[by * W1 + bx] = (0xff000000 | (bl << 16) | (gg << 8) | r) >>> 0;
      }
    }
  }

  // ---- The bar along the top, the gauge and the card ----
  function rect(buf, x, y, w, h, colour) {
    const x0 = Math.max(0, x), x1 = Math.min(SIZE, x + w), y0 = Math.max(0, y), y1 = Math.min(SIZE, y + h);
    for (let yy = y0; yy < y1; yy++) buf.fill(colour, yy * SIZE + x0, yy * SIZE + x1);
  }
  // Text: the Nunito ExtraBold font baked into pixels, as games/sheepdog/sheepdog.js has it (SIL Open Font License),
  // with the sizes and characters this game uses. A glyph is [advance, x and y offsets from the line's top left,
  // width, height, its rows in hex digits, a bit a pixel].
  const FONT = {"18":{"ascent":19,"height":26,"glyphs":{" ":[5,0,0,0,0,""],"0":[11,1,6,10,13,"1e07f0738e18e1ce1ce1ce1ce1ce187387f01e0"],"1":[11,2,6,9,13,"1807c0fc0fc01c01c01c01c01c01c01c0ff8ff8"],"2":[11,1,6,9,13,"3e0ff04780380380700700e01c03807007f87f8"],"3":[11,1,6,9,13,"3e0ff04780380703e03f0038038038c78ff07e0"],"4":[11,1,6,9,13,"0600f00f01f03f0370670c70ff8ff8070070060"],"5":[11,1,6,9,13,"ff0ff0e00e00e00fe0ff0e70038038c70ff07c0"],"6":[11,1,6,10,13,"1f03f8708600e00ef0ff8f38e1ce1c7383f81e0"],"7":[11,1,6,9,13,"ff8ff80380380700700e01e01c0380380700300"],"8":[11,1,6,10,13,"3f07f8f3ce1c7387f07f8e38e1ce1ce387f83f0"],"9":[11,1,6,10,13,"3e07f0e38e38e3ce3c7fc3dc018038438ff03c0"],":":[5,1,10,3,9,"cec000cec"],"A":[14,1,6,12,13,"0600f00f01f01b839831c70c7feffee07c07c03"],"B":[13,1,6,11,13,"ff0ff8e1ce1ce1ce1cff8ffce1ce0ee1effcff8"],"C":[12,1,6,10,13,"0f83fc78c600e00e00e00e00e0060078c3fc0f8"],"D":[14,1,6,12,13,"ff0ffce1ee0ee06e07e07e07e06e0ee1effcff0"],"E":[11,1,6,9,13,"ff8ff8e00e00e00e00ff0ff0e00e00e00ff8ff8"],"F":[10,1,6,8,13,"ffffe0e0e0e0ffffe0e0e0e0c0"],"G":[14,1,6,12,13,"0fc3fe784700e00e00e3ee3fe077077873ff0fc"],"H":[14,1,6,12,13,"c06e07e07e07e07ffffffe07e07e07e07e07c06"],"I":[5,1,6,3,13,"ceeeeeeeeeeec"],"J":[7,0,6,6,13,"181c1c1c1c1c1c1c1c1c1cf8f0"],"K":[12,1,6,10,13,"c0ce1ce38e70ee0fc0fc0fe0ef0e78e3ce1cc0c"],"L":[11,1,6,9,13,"c00e00e00e00e00e00e00e00e00e00e00ff8ff8"],"M":[15,1,6,13,13,"c018e038f078f078f8f8f8f8edb8efb8e738e738e238e038c018"],"N":[13,1,6,11,13,"c06e0ef0ef8ef8efceeeee7ee3ee3ee1ee0ec06"],"O":[15,1,6,13,13,"0f803fe078e07070e030e038e038e038e030707078f03fe00f80"],"P":[12,1,6,10,13,"ff0ff8e1ce1ce1ce1cff8ff0e00e00e00e00c00"],"Q":[15,1,6,13,16,"0f803fe078e07070e030e038e038e038e030707078f03fe00fc000e000700070"],"R":[12,1,6,10,13,"ff0ff8e1ce1ce1ce1cff8ff0e78e38e3ce1cc0c"],"S":[12,1,6,10,13,"1f07f8e18e00e00fe07f81fc01c01cc1cff83f0"],"T":[12,0,6,12,13,"ffffff0e00e00e00e00e00e00e00e00e00e0060"],"U":[13,1,6,11,13,"c06e0ee0ee0ee0ee0ee0ee0ee0ee0e71c7fc1f0"],"V":[13,0,6,13,13,"6010e03870307070386038e018e01dc01dc00f800f8007000700"],"W":[20,1,6,18,13,"c0c0ce0e0ce1e1ce1e1c71f1873f38333383b3b03f3f01e1f01e1e01e0e00c0c0"],"X":[13,1,6,11,13,"c0ce1e71c7b83f01f01e01f03f8738f1ce0ec0c"],"Y":[11,0,6,10,13,"c0ce1c71c7b83f01f00e00e00e00e00e00e00c0"],"Z":[12,1,6,10,13,"ff8ffc0380780700e01e03c0380700f00ffcffc"]}},"44":{"ascent":45,"height":61,"glyphs":{" ":[12,0,0,0,0,""],"A":[33,1,14,31,31,"000380000007e000000fe000001ff000001ff000003ff800003ff800007ffc00007efc00007e7e0000fc7e0000fc7f0001f83f0001f83f8003f01f8003f01f8007f00fc007e00fc00fe00fe00fffffe01ffffff01ffffff03ffffff83ffffff87f0001fc7f0001fc7e0000fefe0000fefc00007efc00007e7800003c"],"B":[31,3,14,26,31,"3fffc007ffff80fffffc0fffffe0ffffff0fe00ff0fe007f8fe003f8fe003f8fe003f8fe003f0fe007f0fe00fe0fffffe0fffff80fffff80fffffe0ffffff0fe007f8fe003f8fe001f8fe001fcfe001fcfe001fcfe003f8fe007f8ffffff8ffffff0fffffe07ffffc03fffe00"],"C":[29,2,14,26,31,"001ff0000fffe003ffff007ffff80fffffc1fffffc3ff01f83fc00707f800007f000007f00000fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe000007f000007f000007f800003fc00303ff01f81fffffc0fffffc07ffff803ffff000fffe0001ff00"],"D":[34,3,14,29,31,"3fff80007ffff000fffffc00ffffff00ffffff80fe00ffc0fe003fc0fe001fe0fe000fe0fe0007f0fe0007f0fe0003f0fe0003f0fe0003f8fe0003f8fe0003f8fe0003f8fe0003f8fe0003f0fe0007f0fe0007f0fe0007f0fe000fe0fe001fe0fe003fc0fe00ffc0ffffff80ffffff00fffffc007ffff0003fff8000"],"E":[26,3,14,21,31,"3ffff87ffff8fffff8fffff8fffff8fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fffff0fffff0fffff0fffff0fffff0fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fffff8fffff8fffff87ffff83ffff8"],"F":[25,3,14,21,31,"3ffff87ffff8fffff8fffff8fffff0fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000ffffe0fffff0fffff0fffff0ffffe0fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe00007c0000380000"],"G":[33,2,14,28,31,"001ff8000ffff003ffffc07ffffe0fffffe1fffffe3ff00fc3fc00187f800007f000007f00000fe00000fe00000fe00ffefe01ffffe01ffffe01ffffe00ffffe0003ffe0003f7f0003f7f0003f7f8003f3fc003f3ff807f1ffffff0ffffff07fffff01ffffe007fffc000ffc0"],"H":[34,3,14,28,31,"380001c7c0003efe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffffffffffffffffffffffffffffffffffffffffffffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffc0003e780001e"],"I":[13,3,14,7,31,"387cfefefefefefefefefefefefefefefefefefefefefefefefefefefefc78"],"J":[16,-1,14,14,31,"00f000f801fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc03f807f87ff8fff0ffe0ffc07e00"],"K":[30,3,14,25,31,"78000f0fc001f8fe003f8fe007f0fe00ff0fe01fe0fe03fc0fe07f80fe0ff00fe1fe00fe3fc00fe7f800feff000fffe000fffc000fffc000fffe000ffff000feff800fe7fc00fe3fe00fe1ff00fe0ff80fe07fc0fe03fe0fe01ff0fe00ff8fe007f8fe003f8fc001f878000f0"],"L":[25,3,14,21,31,"780000fc0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fffff0fffff8fffff8fffff87ffff83ffff0"],"M":[39,3,14,33,31,"7800000e0fc00003f0fe00003f8ff00007f8ff00007f8ff8000ff8ff8000ff8ffc001ff8ffc003ff8ffe003ff8fff007ff8fff007ff8fff80fff8fff80fbf8fefc1fbf8fefc3f3f8fe7e3f3f8fe3f7e3f8fe3f7e3f8fe1ffc3f8fe1ff83f8fe0ff83f8fe0ff03f8fe07f03f8fe03e03f8fe03c03f8fe00003f8fe00003f8fe00003f8fc00003f07800001e0"],"N":[33,3,14,27,31,"780003cfc0007efe000feff000feff000feff800feffc00feffe00fefff00fefff00fefff80fefffc0fefefe0fefe7f0fefe3f8fefe3f8fefe1fcfefe0fefefe07ffefe03ffefe03ffefe01ffefe00ffefe007fefe007fefe003fefe001fefe000fefe000fefc0007e780003c"],"O":[35,2,14,31,31,"001ff00000fffe0003ffff0007ffffc00fffffe01ffffff03ff01ff03fc007f87f8003f87f0003fc7f0001fcfe0001fcfe0000fcfe0000fefe0000fefe0000fefe0000fefe0000fefe0000fcfe0001fc7f0001fc7f0003fc7f8003f83fc007f83ff01ff01fffffe00fffffe007ffffc003ffff0000fffc00001ff000"],"P":[29,3,14,25,31,"3fffc007ffff80fffffc0fffffe0ffffff0fe00ff0fe007f8fe003f8fe003f8fe003f8fe003f8fe003f8fe007f8fe00ff0ffffff0fffffe0fffffc0fffff80ffffc00fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe000007c000007800000"],"Q":[35,2,14,31,39,"001ff00000fffe0003ffff0007ffffc00fffffe01ffffff03ff01ff03fc007f87f8003f87f0003fc7f0001fcfe0001fcfe0000fcfe0000fefe0000fefe0000fefe0000fefe0000fefe0000fcfe0001fc7f0001fc7f0003fc7f8003f83fc007f83ff01ff01fffffe00fffffe007ffffc003ffff0000ffff00001fff8000003fc000001fe000000fe000000ff0000007f0000003f8000003f8000001f0"],"R":[31,3,14,25,31,"3fffc007ffff80fffffc0fffffe0ffffff0fe00ff0fe007f8fe003f8fe003f8fe003f8fe003f8fe003f8fe007f8fe00ff0ffffff0fffffe0fffffc0fffff80ffffe00fe07f00fe03f80fe03fc0fe01fe0fe00fe0fe00ff0fe007f0fe007f8fe003f8fe003f87c001f878000f0"],"S":[28,2,14,25,31,"007fc0003fff8007fffe00fffff01fffff03fffff03fc07f07f800e07f000007f000007f000007f800003fc00003ffe0001fffe000ffff8003fffe0007fff00003ff000007f800003f800003f800003f878003f8ff00ff8ffffff0ffffff07ffffe03ffffc00ffff0000ff800"],"T":[28,0,14,28,31,"7fffffeffffffffffffffffffffffffffff7fffffe001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001f800000f000"],"U":[33,3,14,27,31,"780003cfc0007efe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fe7f001fc7f803fc7fe0ffc3fffff83fffff81fffff007fffe003fff80007fc00"],"V":[32,1,14,30,31,"78000078fc0000fcfc0000fcfe0001fcfe0001fc7f0003f87f0003f83f8003f03f8007f03fc007f01fc00fe01fc00fe00fe01fc00fe01fc007f03f8007f03f8003f83f0003f87f0001fc7e0001fcfe0000fcfc0000fffc0000fffc00007ff800007ff800003ff000003ff000001fe000001fe000000fc00000078000"],"W":[49,2,14,46,31,"780007800070fc000fc000f8fc000fc001fcfe001fc001f8fe001fe001f87f001fe003f87f003fe003f07f003ff003f03f807ff007f03f807ff807e03f807ff80fe01fc0fdf80fe01fc0fdfc0fc00fc0fcfc1fc00fe1f8fc1f800fe1f8fe1f8007e1f07e3f8007f3f07e3f0007f3f03f3f0003f7e03f7f0003ffe03f7e0003ffe01ffe0001ffc01ffc0001ffc01ffc0000ffc00ffc0000ff800ff80000ff800ff800007f0007f800007f0007f000003f0003f000001e0001e000"],"X":[30,2,14,26,31,"7800070fc001f8fe001fcff003f87f007f87f80ff03fc0fe01fe1fe00fe3fc00ff7f8007fff0003fff0001ffe0001ffc0000ff800007f80000ffc0001ffc0003ffe0003fff0007fff800ff3f801fe3fc01fc1fe03fc0ff07f807f8ff007f8fe003fcfe001fcfc000fc7800078"],"Y":[27,1,14,25,31,"7000070fc001f8fc001f8fe003f8ff007f87f80ff07f80fe03fc1fe01fe3fc00fe3f800ff7f0007fff0003ffe0003ffc0001ffc0000ff800007f000007f000007f000007f000007f000007f000007f000007f000007f000007f000007f000007f000007f000003e000003c000"],"Z":[28,2,14,25,31,"7ffffe0ffffff0ffffff0ffffff0ffffff07fffff00001fe00003fc00007f800007f80000ff00001fe00003fc00003fc00007f80000ff00001fe00003fc00003fc00007f80000ff00001fe00001fe00003fc00007f80000ffffff0ffffff8ffffff8ffffff8ffffff87fffff0"]}}};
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
  // A small disc, anti-aliased, for the bar's sheep.
  function dot(buf, cx, cy, r, colour) {
    for (let y = Math.floor(cy - r - 1); y <= Math.ceil(cy + r + 1); y++) {
      for (let x = Math.floor(cx - r - 1); x <= Math.ceil(cx + r + 1); x++) {
        const dx = x + 0.5 - cx, dy = y + 0.5 - cy, c = clamp01(r + 0.5 - Math.sqrt(dx * dx + dy * dy));
        if (c > 0) buf[y * SIZE + x] = blend(buf[y * SIZE + x], colour, c);
      }
    }
  }
  // On the bar's left, the 5 sheep in their waves: a white sheep, its dark head to the side, once beamed up, and a dark
  // socket until then. On its right, the time left, M:SS, after "TIME LEFT".
  const CLOCK_X = 744 - textWidth("0:00", 18) - 12 - textWidth("TIME LEFT", 18);
  const hud = new Uint32Array(SIZE * HUD_H);
  function drawHud(game) {
    rect(hud, 0, 0, SIZE, HUD_H - 3, Wd.hud);
    rect(hud, 0, HUD_H - 3, SIZE, 3, Wd.hudEdge);
    let x = 34, n = 0;
    for (const w of WAVES) {
      for (let k = 0; k < w.n; k++, n++, x += 26) {
        if (n < game.taken) { dot(hud, x - 2, 25, 9, Wd.pip); dot(hud, x + 8, 22, 5, Wd.face); }
        else { dot(hud, x, 24, 10, Wd.socketRim); dot(hud, x, 24, 8, Wd.socket); }
      }
      x += 14;
    }
    const secs = Math.ceil((EPISODE_FRAMES - game.frame) / FPS);
    text(hud, "TIME LEFT", CLOCK_X, 13, 18, Wd.label);
    text(hud, `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`, 744, 13, 18, Wd.value, "right");
    let changed = false;
    for (let i = 0; i < hud.length; i++) if (pixels[i] !== hud[i]) { pixels[i] = hud[i]; changed = true; }
    return changed;
  }
  // The gauge in the top right corner, over the country beyond the pasture: the beam's charge, a bar that drains while
  // the beam shines and fills again as it recharges: pale while the beam shines, yellow while it can, and dark yellow
  // while it is recharging from empty.
  const GAUGE = { x0: 738, x1: 762, y0: 58, y1: 190, top: 66, foot: 182 };
  const gauge = new Uint32Array((GAUGE.x1 - GAUGE.x0) * (GAUGE.y1 - GAUGE.y0));
  function drawGauge(game) {
    const w = GAUGE.x1 - GAUGE.x0, at = (x, y) => (y - GAUGE.y0) * w + x - GAUGE.x0;
    const fill = (x0, y0, x1, y1, c) => { for (let y = y0; y < y1; y++) gauge.fill(c, at(x0, y), at(x1, y)); };
    fill(GAUGE.x0, GAUGE.y0, GAUGE.x1, GAUGE.y1, Wd.hudEdge);
    fill(GAUGE.x0 + 2, GAUGE.y0 + 2, GAUGE.x1 - 2, GAUGE.y1 - 2, Wd.hud);
    const level = GAUGE.foot - Math.round(game.charge * (GAUGE.foot - GAUGE.top) / BEAM_FRAMES);
    fill(745, GAUGE.top, 755, level, Wd.socket);
    fill(745, level, 755, GAUGE.foot, game.beam ? Wd.glow : game.empty ? Wd.lampDim : Wd.lamp);
    let changed = false;
    for (let yy = GAUGE.y0; yy < GAUGE.y1; yy++) {
      for (let x = GAUGE.x0, o = yy * SIZE + GAUGE.x0, i = at(GAUGE.x0, yy); x < GAUGE.x1; x++, o++, i++) {
        if (pixels[o] !== gauge[i]) { pixels[o] = gauge[i]; changed = true; }
      }
    }
    return changed;
  }
  function card(words) {
    rect(pixels, CX - 250, 330, 500, 120, Wd.cardEdge);
    rect(pixels, CX - 246, 334, 492, 112, Wd.card);
    text(pixels, words, CX, 360, 44, Wd.cardText, "center");
  }

  // ---- Drawing a frame ----
  let drawn = [];     // the rectangles of the 2x picture drawn over last frame, [x0, y0, x1, y1)
  let shown = null;   // how far the frame was scrolled, [sx, sy]
  // The frame for the game as it is: the country put back where the sheep and the UFO were, they drawn again, and the
  // view scrolled after the UFO. Scrolled, the frame is the country's window, with the rectangles drawn over averaged
  // down onto it; not, just the rectangles that may have changed. True if any pixel of the frame changed.
  function draw(game, fresh) {
    if (fresh) { col2.set(bgCol2); dep2.set(bgDep2); drawn = []; shown = null; }
    else restore(drawn);
    const rects = [];
    drawScene(game, rects);
    const now = rects.filter(([x0, y0, x1, y1]) => x1 > x0 && y1 > y0);
    const sx = scrollX(game.ufo.x), sy = scrollY(game.ufo.z);
    let changed = false;
    if (!shown || shown[0] !== sx || shown[1] !== sy) {
      for (let y = HUD_H; y < SIZE; y++) { const a = (OY + sy + y) * W1 + OX + sx; pixels.set(BG1.subarray(a, a + SIZE), y * SIZE); }
      for (const [x0, y0, x1, y1] of now) downsample(x0, y0, x1, y1, sx, sy);
      shown = [sx, sy];
      changed = true;
    } else {
      for (const [x0, y0, x1, y1] of [...drawn, ...now]) if (downsample(x0, y0, x1, y1, sx, sy)) changed = true;
    }
    drawn = now;
    if (drawHud(game)) changed = true;
    if (drawGauge(game)) changed = true;
    if (game.done) { card(game.taken >= TOTAL ? "ALL SHEEP TAKEN" : "TIME UP"); changed = true; }
    return changed;
  }

  // ---- The step-mode contract ----
  const game = new BeamUp();
  const emptyAction = () => ({ mouse: null, mouse_down: [], mouse_up: [], keys_down: [], keys_up: [] });
  const params = new URLSearchParams(location.search);
  const toCanvas = params.get("output") !== "rgb";  // the headless engine reads the pixels and never shows the canvas
  const present = () => { if (toCanvas) g.putImageData(image, 0, 0); };
  // RGB bytes of a rectangle of the frame.
  const rgbOf = (x0, y0, w, h) => {
    const rgba = image.data, out = new Uint8Array(w * h * 3);
    for (let y = 0, j = 0; y < h; y++) {
      for (let i = ((y0 + y) * SIZE + x0) * 4, end = i + w * 4; i < end; i += 4, j += 3) { out[j] = rgba[i]; out[j + 1] = rgba[i + 1]; out[j + 2] = rgba[i + 2]; }
    }
    return out;
  };
  const base64 = bytes => {
    if (bytes.toBase64) return bytes.toBase64();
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
        const row = y * SIZE, end = row + SIZE;
        let i = row;
        while (i < end && pixels[i] === previous[i]) i++;
        if (i === end) continue;
        let k = end - 1;
        while (pixels[k] === previous[k]) k--;
        if (i - row < x0) x0 = i - row;
        if (k - row > x1) x1 = k - row;
        if (y0 === SIZE) y0 = y;
        y1 = y;
      }
      previous.set(pixels);
    } else previous = pixels.slice();
    if (x1 < 0) return null;
    const w = x1 - x0 + 1, h = y1 - y0 + 1;
    return { x: x0, y: y0, w, h, rgb: rgbOf(x0, y0, w, h) };
  };

  // window.realtimeEnv in step mode, once game.json has loaded, with the result published on done.
  let changed = true;
  const env = {
    fps: FPS,
    size: SIZE,
    reset(seed = 0) { game.reset(seed); previous = null; changed = draw(game, true); present(); return this.state(); },
    step(action) {
      if (game.done) { changed = false; return this.state(); }
      game.step({ ...emptyAction(), ...action });
      changed = draw(game, false);
      present();
      return this.state();
    },
    state() {
      return { frame: game.frame, score: game.score, done: game.done, changed, milestones: { ...game.milestones }, gameplay: game.gameplay };
    },
    // RGB bytes of the whole frame, base64-encoded (768*768*3 bytes).
    frameRGB() { return base64(rgbOf(0, 0, SIZE, SIZE)); },
    // Only the pixels that changed since the last call: {x, y, w, h, rgb} or null, base64 or raw bytes.
    frameDelta() { const d = delta(); return d && { ...d, rgb: base64(d.rgb) }; },
    frameDeltaBytes() { return delta(); },
  };

  if (params.get("mode") === "step") {
    if (params.get("debug")) window.beamUp = { game, draw, project, ground, scrollX, scrollY };  // lets tests look inside
    // The result's performance comes from performance.js, with game.json, loaded before the first reset (see ../result.js).
    RealtimeResult.load().then(info => {
      // Run the drawing a few times first, the beam fired, so the first steps after reset run as fast as the rest.
      game.reset(0);
      draw(game, true);
      for (let i = 0; i < 4; i++) { game.step({ ...emptyAction(), keys_down: i % 2 ? [" "] : ["ArrowUp"], keys_up: [" ", "ArrowUp"] }); draw(game, false); }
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

  // A person plays from a local file: Enter starts, and the keys are applied at the next 1/24 s tick, and the game
  // advances whether or not anything is held.
  let pending = emptyAction();
  let started = false;
  const down = new Set();
  const start = () => { started = true; game.reset(Number(params.get("seed") || 5)); draw(game, true); pending = emptyAction(); down.clear(); };
  document.addEventListener("keydown", e => {
    if (e.key === "Enter" && (!started || game.done)) { e.preventDefault(); start(); return; }
    if (!GAME_KEYS.has(e.key)) return;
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

  game.reset(5);
  draw(game, true);
  card("PRESS ENTER");
  present();

  let next = performance.now();
  function loop(now) {
    requestAnimationFrame(loop);
    if (!started) { next = now; return; }
    // Catch up if the tab fell behind, but never run more than a few frames at once.
    let n = 0;
    while (now >= next && n < 4) {
      if (!game.done) { game.step(pending); draw(game, false); }
      pending = emptyAction();
      next += 1000 / FPS;
      n++;
    }
    if (now - next > 1000) next = now;
    if (n) present();
  }
  requestAnimationFrame(loop);
})();
