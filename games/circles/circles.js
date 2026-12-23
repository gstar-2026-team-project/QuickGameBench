// Circles on the realtime interface: a 768x768 canvas that advances one frame every 1/24 s.
//
// Osu-style, five actions in a fixed order: click, click, a long straight drag, a drag round a right-angled
// corner, and a drag along an S. Circles appear around the screen, each with a ring that shrinks
// onto it, marked CLICK or DRAG. Hit a circle by having the cursor over it and clicking the left mouse button
// any time after it shows, up to 30 frames after the ring meets it. Pressing away from a circle does nothing.
// A slider is a circle with a path, with arrows along it the way to drag: press on its start circle once it
// shows, keep holding, and have the ball on the end circle within 2 beats (3 for the bent drag and the S,
// whose ball follows the path, and goes round the corner only once it has reached it, so cutting straight
// across does not work). The bent drag and the S show their path only a little ahead of the ball, more as it is
// dragged along. A note not hit in time, or a drag let go before the end or strayed from, shows again somewhere
// else, with as long to hit it as before, and its path hidden again. Only one note is on screen at a time: each appears a quarter of a second after the one before it is hit, or after it timed out
// itself, and its ring closes 2 s later (2.75 s for the first, which is bigger). The game ends once all 5 notes
// are hit, or after 30 s. The score is the number of the 5 notes hit, from 0 to 5.
//
// Input is one action per frame, the same shape as framework.Action:
//   { mouse: [x, y] | null, mouse_down: [...], mouse_up: [...], keys_down: [...], keys_up: [...] }
//
//   index.html?mode=step    a driver calls window.realtimeEnv.reset(seed) and .step(action)
//   index.html              a person plays; from a web server the player (../player.js) takes over the page;
//                           opened as a file it runs here directly
(() => {
  "use strict";

  const FPS = 24;
  const SIZE = 768;
  const NOTES = 5;
  const KINDS = ["circle", "circle", "line", "bend", "s"];  // click, click, drag, drag round a corner, drag along an S
  const CURVE = 120;          // the radius of each half of the S
  const BEAT = 18;            // frames per beat: 80 beats per minute at 24 fps
  const APPROACH = 36;        // a circle's ring closes in this many frames (1.5 s)
  const LEAD = 12;            // and starts closing this many frames after the circle shows
  const NEXT = 6;             // a note shows this many frames after the last is hit or times out
  const LATE = 30;            // a press up to this many frames (1.25 s) after the beat still counts
  const LIMIT = FPS * 30;     // the game ends after 30 s, with whatever notes are hit by then
  const RADIUS = 48;
  const AIM = RADIUS + 10;    // how far from the centre the cursor may be
  const FIELD = { x0: 110, y0: 130, x1: SIZE - 110, y1: SIZE - 110 };
  const FOLLOW = 110;         // how far from the ball on a bent path or the S the cursor may stray while sliding
  const AHEAD = RADIUS * 3;   // how far ahead of the farthest its ball has been a bent path or the S shows
  const ARROWS = 36;          // pixels between the arrows along a drag's path
  const BUTTON = "left";
  // Milestones, from easiest to the goal, as in game.json.
  const ORDINALS = ["first", "second", "third", "fourth", "fifth"];  // a note's milestones are named by its number
  const MILESTONES = ["clicked", "first_circle_hit", "second_circle_hit", "third_pressed", "third_dragged", "third_cleared",
    "fourth_pressed", "fourth_dragged", "fourth_cleared", "fifth_pressed", "fifth_dragged", "fifth_end_shown", "fifth_cleared", "all_notes_hit"];      // only clicks count; keys do nothing
  const COLORS = ["#e5687a", "#5fb0e8", "#f2b950", "#7fcf6a"];
  const BG = "#14121c", RING = "#e7eaef", LABEL = "#98a1ae", VALUE = "#e7eaef";

  const GLYPHS = {
    A: "01110100011000111111100011000110001", B: "11110100011000111110100011000111110",
    C: "01110100011000010000100001000101110", D: "11110100011000110001100011000111110",
    E: "11111100001000011110100001000011111", F: "11111100001000011110100001000010000",
    G: "01110100011000010111100011000101111", H: "10001100011000111111100011000110001",
    I: "01110001000010000100001000010001110", J: "00111000100001000010000101001001100",
    K: "10001100101010011000101001001010001", L: "10000100001000010000100001000011111",
    M: "10001110111010110101100011000110001", N: "10001100011100110101100111000110001",
    O: "01110100011000110001100011000101110", P: "11110100011000111110100001000010000",
    Q: "01110100011000110001101011001001101", R: "11110100011000111110101001001010001",
    S: "01111100001000001110000010000111110", T: "11111001000010000100001000010000100",
    U: "10001100011000110001100011000101110", V: "10001100011000110001100010101000100",
    W: "10001100011000110101101011010101010", X: "10001100010101000100010101000110001",
    Y: "10001100010101000100001000010000100", Z: "11111000010001000100010001000011111",
    0: "01110100011001110101110011000101110", 1: "00100011000010000100001000010001110",
    2: "01110100010000100010001000100011111", 3: "11111000100010000010000011000101110",
    4: "00010001100101010010111110001000010", 5: "11111100001111000001000011000101110",
    6: "00110010001000011110100011000101110", 7: "11111000010001000100010000100001000",
    8: "01110100011000101110100011000101110", 9: "01110100011000101111000010001001100",
    ":": "00000011000110000000011000110000000", "/": "00001000010001000100010001000010000",
    ".": "00000000000000000000000000110001100", " ": "00000000000000000000000000000000000",
  };

  // Width in pixels of text drawn at this scale (each glyph is 5 wide plus 1 of spacing).
  const textWidth = (text, scale) => text.length * 6 * scale - scale;
  function drawText(g, text, x, y, scale, color, align = "left") {
    if (align === "center") x -= Math.floor(textWidth(text, scale) / 2);
    g.fillStyle = color;
    for (const ch of text.toUpperCase()) {
      const bits = GLYPHS[ch] || GLYPHS[" "];
      for (let i = 0; i < 35; i++) if (bits[i] === "1") g.fillRect(x + (i % 5) * scale, y + Math.floor(i / 5) * scale, scale, scale);
      x += 6 * scale;
    }
  }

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

  // Blend two #rrggbb colours into an opaque colour, instead of relying on the browser's alpha blending.
  function mix(a, b, t) {
    const c = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
    const [x, y] = [c(a), c(b)];
    return "#" + x.map((v, i) => Math.round(v + (y[i] - v) * t).toString(16).padStart(2, "0")).join("");
  }


  // Whole-pixel discs and rings, drawn as horizontal spans so every browser fills the same pixels.
  function disc(g, cx, cy, r, color) {
    g.fillStyle = color;
    for (let y = -r; y <= r; y++) {
      const w = Math.floor(Math.sqrt(r * r - y * y));
      g.fillRect(cx - w, cy + y, 2 * w + 1, 1);
    }
  }
  function ring(g, cx, cy, r, thickness, color) {
    g.fillStyle = color;
    const inner = r - thickness;
    for (let y = -r; y <= r; y++) {
      const wo = Math.floor(Math.sqrt(r * r - y * y));
      if (Math.abs(y) > inner) { g.fillRect(cx - wo, cy + y, 2 * wo + 1, 1); continue; }
      const wi = Math.floor(Math.sqrt(inner * inner - y * y));
      g.fillRect(cx - wo, cy + y, wo - wi, 1);
      g.fillRect(cx + wi + 1, cy + y, wo - wi, 1);
    }
  }

  // The point a distance s along a drag's path, and the way the path heads there.
  function point(nt, s) {
    if (nt.shape === "s") {
      // Two half circles, the second from where the first ends.
      const i = s < Math.PI * CURVE ? 0 : 1, arc = nt.arcs[i];
      const a = arc.a0 + arc.turn * (Math.min(s, nt.length) - i * Math.PI * CURVE) / CURVE;
      return [arc.cx + CURVE * Math.cos(a), arc.cy + CURVE * Math.sin(a), a + arc.turn * Math.PI / 2];
    }
    for (let i = 1; ; i++) {
      const [ax, ay] = nt.pts[i - 1], [bx, by] = nt.pts[i], len = Math.hypot(bx - ax, by - ay);
      if (s <= len || i === nt.pts.length - 1) {
        const k = Math.min(1, s / len);
        return [ax + (bx - ax) * k, ay + (by - ay) * k, Math.atan2(by - ay, bx - ax)];
      }
      s -= len;
    }
  }

  // How far along a path of straight pieces, no further than upto, its point nearest (x, y) is, and how far away.
  function nearest(pts, x, y, upto) {
    let best = [0, Infinity];
    for (let i = 1, start = 0; i < pts.length && start <= upto; i++) {
      const [ax, ay] = pts[i - 1], [bx, by] = pts[i], len = Math.hypot(bx - ax, by - ay);
      const k = Math.max(0, Math.min(len, upto - start, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / len));
      const d = Math.hypot(ax + (bx - ax) * k / len - x, ay + (by - ay) * k / len - y);
      if (d < best[1]) best = [start + k, d];
      start += len;
    }
    return best;
  }

  const ball = nt => nt.shape === "line"  // where a slider's ball is
    ? (nt.drag ? nt.drag.map(Math.round) : [nt.x, nt.y])
    : point(nt, nt.along).slice(0, 2).map(Math.round);
  const ends = nt => nt.drawn >= nt.length - RADIUS;  // the path shows as far as its end circle, which shows too
  const inField = (x, y) => x >= FIELD.x0 && x <= FIELD.x1 && y >= FIELD.y0 && y <= FIELD.y1;

  class Circles {
    reset(seed) {
      this.rand = mulberry32(seed);
      // The first note is bigger and shows for longer, every time it shows. Every approach ring shrinks at the
      // same speed, so a bigger circle's ring takes longer to close. A note is placed and timed only when it is
      // about to show: the first from the start, each later one when the one before it is hit (see hit), and
      // one not hit in time again, somewhere else (see timeout). Until then show and t, its beat, are infinite.
      this.notes = KINDS.map((shape, i) => ({ n: i + 1, shape, kind: shape === "circle" ? "circle" : "slider",
        color: COLORS[i % COLORS.length], r: i === 0 ? Math.round(RADIUS * 1.5) : RADIUS,
        approach: i === 0 ? Math.round(APPROACH * 1.5) : APPROACH, dur: { line: BEAT * 2, bend: BEAT * 3, s: BEAT * 3 }[shape],
        result: null, at: 0, first: null, show: Infinity, t: Infinity }));
      this.place(this.notes[0], SIZE / 2, SIZE / 2);
      this.schedule(this.notes[0], 0);
      this.end = LIMIT;
      this.frame = 0;
      this.cursor = [SIZE / 2, SIZE / 2];
      this.held = new Set();
      this.taps = [];  // every press, for the ripple drawn at the cursor
      this.flashes = [];  // every hit and time-out, for the word drawn where it happened
      this.score = 0;
      this.done = false;
      this.milestones = Object.fromEntries(MILESTONES.map(id => [id, null]));  // id: the frame it was first reached
    }

    // Put a note somewhere on the field, its start at least 160 px from (x, y): where the note before it ended,
    // or where it was, when it shows again.
    place(note, x, y) {
      const rand = this.rand;
      let nx, ny;
      do {
        if (note.shape === "s") {
          // Two half circles turning opposite ways, their centres on the line from its start to its end, all of
          // it on the field.
          note.length = 2 * Math.PI * CURVE;
          do {
            const angle = rand() * Math.PI * 2, turn = rand() < 0.5 ? 1 : -1;  // from the start to the end, and the first half's turn
            const mx = FIELD.x0 + CURVE + rand() * (FIELD.x1 - FIELD.x0 - 2 * CURVE), my = FIELD.y0 + CURVE + rand() * (FIELD.y1 - FIELD.y0 - 2 * CURVE);
            note.arcs = [-1, 1].map(side => ({ cx: mx + side * CURVE * Math.cos(angle), cy: my + side * CURVE * Math.sin(angle),
              a0: angle + Math.PI, turn: -side * turn }));
          } while (!Array.from({ length: 37 }, (_, k) => point(note, note.length * k / 36)).every(([px, py]) => inField(px, py)));
          [nx, ny] = point(note, 0).slice(0, 2).map(Math.round);
        } else {
          nx = Math.round(FIELD.x0 + rand() * (FIELD.x1 - FIELD.x0));
          ny = Math.round(FIELD.y0 + rand() * (FIELD.y1 - FIELD.y0));
        }
      } while (Math.hypot(nx - x, ny - y) < 160);
      Object.assign(note, { x: nx, y: ny });
      if (note.kind === "circle") return;
      if (note.shape === "line") {
        // A straight track of 300 to 360 px.
        let ex, ey;
        do {
          const angle = rand() * Math.PI * 2, len = 300 + rand() * 60;
          ex = Math.round(nx + Math.cos(angle) * len); ey = Math.round(ny + Math.sin(angle) * len);
        } while (!inField(ex, ey));
        note.pts = [[nx, ny], [ex, ey]];
      } else if (note.shape === "bend") {
        // Two legs of 180 to 240 px, turning a right angle either way. Each is longer than FOLLOW, so a drag
        // straight across from the start to the end strays from the first leg before it reaches the corner.
        let bx, by, ex, ey;
        do {
          const angle = rand() * Math.PI * 2, turn = angle + (rand() < 0.5 ? 1 : -1) * Math.PI / 2;
          const a = 180 + rand() * 60, b = 180 + rand() * 60;
          bx = Math.round(nx + Math.cos(angle) * a); by = Math.round(ny + Math.sin(angle) * a);
          ex = Math.round(bx + Math.cos(turn) * b); ey = Math.round(by + Math.sin(turn) * b);
        } while (!inField(bx, by) || !inField(ex, ey));
        note.pts = [[nx, ny], [bx, by], [ex, ey]];
        note.corner = Math.hypot(bx - nx, by - ny);  // how far along the path the corner is
      }
      if (note.shape === "s") [note.ex, note.ey] = point(note, note.length).slice(0, 2).map(Math.round);
      else {
        [note.ex, note.ey] = note.pts[note.pts.length - 1];
        note.length = note.pts.slice(1).reduce((sum, [px, py], i) => sum + Math.hypot(px - note.pts[i][0], py - note.pts[i][1]), 0);
      }
      // How far along its path it is drawn: all of a straight one, and the bent drag and the S only AHEAD of the
      // farthest their ball has been, from its start circle at first (see step).
      note.drawn = note.shape === "line" ? note.length : AHEAD;
      this.drop(note);
    }

    // The ball on the start circle, for the drag to start with a press.
    drop(note) {
      Object.assign(note, { sliding: false, along: 0, drag: undefined, unlocked: false });
    }

    reach(id) { if (this.milestones[id] === null) this.milestones[id] = this.frame; }

    // Per note, in order: the frame it first appeared (from then a press on it counts), the frame it was hit (for a drag,
    // the press on its start circle that began the drag, kept while the drag goes on), the frames between,
    // and for a drag the frame it was completed. null until then.
    // What the game reports about its play beyond the score and milestones (see ../result.js): the frames from the
    // first note showing to its hit, null until then and if it was missed, and the mean distance in pixels, over the
    // notes pressed while on screen, from each one's first such press to its centre (a drag's start circle), null
    // before any such press, and aimed_notes: the sum over the notes of credit for that first press, 1 within 100 px,
    // 0.75 within 150, 0.5 within 200 and 0.25 within 300, from 0 to 5.
    gameplay() {
      const pressed = this.notes.filter(nt => nt.firstPress !== undefined);
      const distance = pressed.length ? pressed.reduce((sum, nt) => sum + nt.firstPress, 0) / pressed.length : null;
      const credit = d => d <= 100 ? 1 : d <= 150 ? 0.75 : d <= 200 ? 0.5 : d <= 300 ? 0.25 : 0;
      return { first_hit_frames: this.latency()[0].frames, first_press_distance: distance === null ? null : Math.round(distance),
        aimed_notes: pressed.reduce((sum, nt) => sum + credit(nt.firstPress), 0) };
    }

    latency() {
      return this.notes.map(nt => {
        const appeared = nt.first;
        const hit = nt.kind === "slider" ? (nt.sliding || nt.result === "hit" ? nt.from : null) : (nt.result === "hit" ? nt.at : null);
        const out = { note: nt.n, kind: nt.kind === "slider" ? "drag" : "circle", appeared, hit, frames: hit === null || appeared === null ? null : hit - appeared };
        if (nt.kind === "slider") out.completed = nt.result === "hit" ? nt.at : null;
        return out;
      });
    }

    // The note shows from this frame, and its ring closes on its beat, t.
    schedule(note, show) {
      note.show = show;
      note.first ??= show;
      note.t = show + LEAD + note.approach;
    }

    hit(note) {
      note.result = "hit";
      note.at = this.frame;
      this.score++;
      this.reach(`${ORDINALS[note.n - 1]}_${note.kind === "slider" ? "cleared" : "circle_hit"}`);
      if (this.score >= NOTES) this.reach("all_notes_hit");
      const [x, y] = note.kind === "slider" ? ball(note) : [note.x, note.y];
      this.flashes.push({ x, y, f: this.frame, hit: true });
      const next = this.notes[note.n];  // notes are numbered from 1
      if (next) {
        this.place(next, ...(note.kind === "slider" ? [note.ex, note.ey] : [note.x, note.y]));
        this.schedule(next, this.frame + NEXT);
      }
    }

    // A note not hit in time, or a drag let go or strayed from, shows again somewhere else, with as long to hit it as
    // before.
    timeout(note) {
      const [x, y] = note.kind === "slider" ? ball(note) : [note.x, note.y];
      this.flashes.push({ x, y, f: this.frame, hit: false });
      this.place(note, note.x, note.y);
      this.schedule(note, this.frame + NEXT);
    }

    // Apply one frame's action, then judge it against the frame it produces.
    step(action) {
      if (this.done) return;
      if (action.mouse) this.cursor = [action.mouse[0], action.mouse[1]];
      const downs = (action.mouse_down || []).filter(b => b === BUTTON);
      for (const k of downs) this.held.add(k);
      if (downs.length) this.taps.push({ x: this.cursor[0], y: this.cursor[1], f: this.frame + 1 });
      for (const b of action.mouse_up || []) this.held.delete(b);
      this.frame++;
      const f = this.frame;
      if (downs.length) {
        this.reach("clicked");
        const showing = this.notes.find(nt => nt.result === null && f >= nt.show);  // one note is on screen at a time
        if (showing && showing.firstPress === undefined) showing.firstPress = Math.hypot(this.cursor[0] - showing.x, this.cursor[1] - showing.y);
        // A click goes to the earliest showing note under the cursor that is not yet late. A click away from every note does nothing.
        const note = this.notes.find(nt => nt.result === null && !nt.sliding && f >= nt.show && f - nt.t <= LATE &&
          Math.hypot(this.cursor[0] - nt.x, this.cursor[1] - nt.y) <= nt.r + (AIM - RADIUS));
        if (note) {
          if (note.kind === "slider") { note.sliding = true; note.from = f; this.reach(`${ORDINALS[note.n - 1]}_pressed`); }
          else this.hit(note);
        }
      }
      for (const note of this.notes) {
        if (note.result !== null) continue;
        if (note.sliding) {
          // Dragging: the ball follows the cursor while the button is held, along the path for a bent one or
          // the S while the cursor stays near it. Reaching the end in time is a hit, even on the frame the
          // button is released, as a press and its release in one frame still count.
          if (f > note.t + note.dur + LATE) { this.timeout(note); continue; }  // the end circle's window has closed
          const [x, y] = this.cursor;
          let on = true;  // the cursor is near enough the path for the ball to follow it
          if (note.shape === "s") {
            // The ball moves with the cursor round the centre of the half of the S it is on, and on round the
            // second half once it reaches the middle. It moves at most a quarter turn a frame, so a cursor that
            // jumps across a half, or cuts straight through it, leaves the ball behind.
            for (let i = note.along < Math.PI * CURVE ? 0 : 1; i < 2; i++) {
              const arc = note.arcs[i], from = i * Math.PI * CURVE, to = from + Math.PI * CURVE;
              const delta = Math.atan2(y - arc.cy, x - arc.cx) - (arc.a0 + arc.turn * (note.along - from) / CURVE);
              const turned = arc.turn * Math.atan2(Math.sin(delta), Math.cos(delta));  // positive: on towards the end
              if (Math.abs(turned) < Math.PI / 2) note.along = Math.min(to, Math.max(from, note.along + turned * CURVE));
              if (note.along < to) break;
            }
            const [px, py] = point(note, note.along);
            on = Math.hypot(x - px, y - py) <= FOLLOW;
          } else if (note.shape === "bend") {
            // The ball goes to the point of the path nearest the cursor, round the corner only once it has reached it.
            const [s, off] = nearest(note.pts, x, y, note.unlocked ? Infinity : note.corner);
            on = off <= FOLLOW;
            if (on) {
              note.along = s;
              if (s >= note.corner - RADIUS) note.unlocked = true;
            }
          } else note.drag = [x, y];  // a straight drag: carry the ball from the start circle to the end circle, by any path
          note.drawn = Math.max(note.drawn, Math.min(note.length, note.along + AHEAD));  // the path shows as the ball goes along it
          if (note.n === NOTES && ends(note)) this.reach("fifth_end_shown");
          const [bx, by] = ball(note);
          if (Math.hypot(bx - note.x, by - note.y) > RADIUS) this.reach(`${ORDINALS[note.n - 1]}_dragged`);  // out of its start circle
          if (Math.hypot(bx - note.ex, by - note.ey) <= RADIUS) this.hit(note);
          // Let go, or strayed from the path, before the end, as with a click and no drag: it shows again somewhere else.
          else if (!on || this.held.size === 0) this.timeout(note);
        } else if (f > note.t + LATE) this.timeout(note);
      }
      // The game ends half a second after the last note is hit, or when time runs out.
      if (f >= this.end || this.notes.every(nt => nt.result !== null && f - nt.at >= FPS / 2)) this.done = true;
    }

    draw(g) {
      g.fillStyle = BG;
      g.fillRect(0, 0, SIZE, SIZE);
      const f = this.frame;

      // Notes: later ones underneath earlier ones.
      for (let i = this.notes.length - 1; i >= 0; i--) {
        const nt = this.notes[i];
        if (nt.result !== null || f < nt.show) continue;
        if (nt.kind === "slider") {
          // The track, a darker shade of the note's colour, and arrows along it the way to drag, a lighter one.
          const track = mix(nt.color, BG, 0.6), arrow = mix(nt.color, BG, 0.3);
          // The path: dots from the start circle to the end circle, straight, round the corner or along the S,
          // apart so that each is a separate patch of colour. The bent path and the S show only a little ahead of
          // the ball, more as it is dragged along, with the end circle once the path reaches it.
          const whole = ends(nt);
          for (let s = 0; s < nt.drawn; s += 9) {
            const [px, py] = point(nt, s);
            disc(g, Math.round(px), Math.round(py), 2, track);
          }
          for (let s = RADIUS + ARROWS / 2; s <= (whole ? nt.length - RADIUS : nt.drawn); s += ARROWS) {
            const [px, py, heading] = point(nt, s);
            for (const side of [-1, 1]) {
              const a = heading + Math.PI + side * Math.PI / 4;
              for (let j = 0; j <= 12; j += 2) disc(g, Math.round(px + Math.cos(a) * j), Math.round(py + Math.sin(a) * j), 2, arrow);
            }
          }
          if (whole) {
            disc(g, nt.ex, nt.ey, RADIUS, track);  // the end circle to drag the ball to
            ring(g, nt.ex, nt.ey, RADIUS, 3, RING);
          }
          if (nt.sliding) {
            // The ball, where it has been dragged to.
            const [bx, by] = ball(nt);
            disc(g, bx, by, RADIUS, nt.color);
            ring(g, bx, by, RADIUS, 4, RING);
            // A ring round the ball shrinks onto it by the time the drag must be done.
            const dragLeft = Math.max(0, nt.t + nt.dur - f);
            if (dragLeft > 0) ring(g, bx, by, RADIUS + Math.round((RADIUS * 2) * dragLeft / (nt.t + nt.dur - nt.from)) + 3, 3, nt.color);
            continue;
          }
        }
        disc(g, nt.x, nt.y, nt.r, nt.color);
        ring(g, nt.x, nt.y, nt.r, 4, RING);
        const scale = nt.r > RADIUS ? 3 : 2;  // the bigger first circle has bigger writing
        drawText(g, nt.kind === "slider" ? "DRAG" : "CLICK", nt.x, nt.y - Math.floor(7 * scale / 2), scale, BG, "center");
        const left = Math.max(0, nt.t - f), shown = nt.t - nt.show;  // the ring shrinks the whole time the circle shows
        // The ring's inner edge reaches the circle's edge exactly on the beat, so it looks closed when it is.
        const inner = nt.r + Math.round((nt.r * 2) * left / shown);
        if (left > 0) ring(g, nt.x, nt.y, inner + 3, 3, nt.color);
      }
      // Brief feedback where each note was hit, or timed out.
      for (const fl of this.flashes) {
        if (f - fl.f > 8) continue;
        // Feedback colours are not note colours, so a solver reading the frames cannot mistake them for notes.
        drawText(g, fl.hit ? "HIT" : "MISS", fl.x, fl.y - 7, 3, fl.hit ? "#e7eaef" : "#6b7280", "center");
      }

      // A short white ripple wherever a key or button was pressed.
      for (const tap of this.taps) {
        const age = f - tap.f;
        if (age >= 0 && age < 6) ring(g, Math.round(tap.x), Math.round(tap.y), 14 + age * 6, 2, RING);
      }

      // The cursor, drawn by the game so every solver sees it in the frames.
      const [cx, cy] = this.cursor.map(Math.round);
      g.fillStyle = "#ffffff";
      g.fillRect(cx - 12, cy - 1, 25, 3);
      g.fillRect(cx - 1, cy - 12, 3, 25);
      g.fillStyle = BG;
      g.fillRect(cx - 3, cy - 1, 7, 3);
      g.fillRect(cx - 1, cy - 3, 3, 7);
      g.fillStyle = "#ffffff";
      g.fillRect(cx, cy, 1, 1);

      // Heads-up display.
      drawText(g, "SCORE", 24, 20, 2, LABEL);
      drawText(g, `${this.score} / ${NOTES}`, 24, 42, 4, VALUE);
      g.fillStyle = "#2a2f40";
      g.fillRect(24, SIZE - 20, SIZE - 48, 6);
      g.fillStyle = "#6b7280";  // not a note colour, so it cannot be mistaken for a note
      g.fillRect(24, SIZE - 20, Math.round((SIZE - 48) * Math.min(1, f / this.end)), 6);

      if (this.done) {
        g.fillStyle = "#0e0d14";
        g.fillRect(184, 300, 400, 140);
        drawText(g, "FINISHED", SIZE / 2, 330, 4, VALUE, "center");
        drawText(g, `HIT ${this.score} OF ${NOTES}`, SIZE / 2, 392, 3, LABEL, "center");
      }
    }
  }

  const canvas = document.getElementById("screen");
  const g = canvas.getContext("2d");
  const game = new Circles();
  const emptyAction = () => ({ mouse: null, mouse_down: [], mouse_up: [], keys_down: [], keys_up: [] });

  // RGB bytes of a rectangle of the canvas pixels (RGBA), base64-encoded.
  const packRGB = (rgba, x0, y0, w, h) => {
    const rgb = new Uint8Array(w * h * 3);
    for (let y = 0, j = 0; y < h; y++) {
      for (let i = ((y0 + y) * SIZE + x0) * 4, end = i + w * 4; i < end; i += 4, j += 3) { rgb[j] = rgba[i]; rgb[j + 1] = rgba[i + 1]; rgb[j + 2] = rgba[i + 2]; }
    }
    let s = "";
    for (let i = 0; i < rgb.length; i += 0x8000) s += String.fromCharCode.apply(null, rgb.subarray(i, i + 0x8000));
    return btoa(s);
  };
  let previous = null; // pixels as of the last frameDelta() call

  // The contract a driver (framework.browser.BrowserGame) uses in step mode. See games/REQUIREMENTS.md.
  // window.realtimeEnv in step mode, once game.json has loaded, with the result published on done.
  const env = {
    fps: FPS,
    size: SIZE,
    reset(seed = 0) { game.reset(seed); previous = null; game.draw(g); return this.state(); },
    step(action) { game.step({ ...emptyAction(), ...action }); game.draw(g); return this.state(); },
    // The picture changes on almost every frame (shrinking rings), so changed is always true.
    state() { return { frame: game.frame, score: game.score, done: game.done, changed: true, milestones: { ...game.milestones }, latency: game.latency(), gameplay: game.gameplay() }; },
    frameRGB() { return packRGB(g.getImageData(0, 0, SIZE, SIZE).data, 0, 0, SIZE, SIZE); },
    frameDelta() {
      const rgba = g.getImageData(0, 0, SIZE, SIZE).data;
      const now = new Uint32Array(rgba.buffer);
      let x0 = 0, y0 = 0, x1 = SIZE - 1, y1 = SIZE - 1;
      if (previous) {
        x0 = SIZE; y0 = SIZE; x1 = -1; y1 = -1;
        for (let y = 0; y < SIZE; y++) {
          const row = y * SIZE;
          for (let x = 0; x < SIZE; x++) {
            if (now[row + x] !== previous[row + x]) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y0 === SIZE) y0 = y; y1 = y; }
          }
        }
      }
      previous = now;
      if (x1 < 0) return null;
      const w = x1 - x0 + 1, h = y1 - y0 + 1;
      return { x: x0, y: y0, w, h, rgb: packRGB(rgba, x0, y0, w, h) };
    },
  };

  const params = new URLSearchParams(location.search);
  if (params.get("mode") === "step") {
    if (params.get("debug")) window.circles = game; // lets tests read the notes
    // The result's performance comes from performance.js, with game.json, loaded before the first reset (see ../result.js).
    RealtimeResult.load().then(info => {
      window.realtimeEnv = RealtimeResult.publish(env, info);
      window.realtimeEnv.reset(Number(params.get("seed") || 0));
    }, e => console.error(`${e.message}: the game needs its game.json in step mode`));
    return;
  }
  // People play through the player, with the same frames and timing as solvers: it takes over this page.
  if (location.protocol !== "file:") {
    const player = document.createElement("script");
    player.src = "../player.js?gameRev=" + encodeURIComponent(new URL(document.currentScript.src).searchParams.get("v"));
    document.body.append(player);
    return;
  }

  // Opened as a file: play here directly with the page's own 24 fps clock.
  let pending = emptyAction(), started = false;
  window.addEventListener("keydown", e => {
    if (e.repeat) return;
    if (!started || (game.done && e.key === "Enter")) {
      if (e.key === "Enter") { started = true; game.reset(Date.now() % 1e9); pending = emptyAction(); }
      return;
    }
    pending.keys_down.push(e.key);
  });
  window.addEventListener("keyup", e => { if (started) pending.keys_up.push(e.key); });
  const BUTTON_NAMES = ["left", "middle", "right"];
  canvas.addEventListener("pointerdown", e => { if (started) pending.mouse_down.push(BUTTON_NAMES[e.button] || "left"); });
  canvas.addEventListener("pointerup", e => { if (started) pending.mouse_up.push(BUTTON_NAMES[e.button] || "left"); });
  canvas.addEventListener("contextmenu", e => e.preventDefault());
  canvas.addEventListener("pointermove", e => {
    const r = canvas.getBoundingClientRect();
    pending.mouse = [Math.round((e.clientX - r.left) / r.width * SIZE), Math.round((e.clientY - r.top) / r.height * SIZE)];
  });
  game.reset(0);
  game.draw(g);
  g.fillStyle = "#0e0d14"; g.fillRect(184, 300, 400, 120);
  drawText(g, "CIRCLES", SIZE / 2, 326, 4, VALUE, "center");
  drawText(g, "PRESS ENTER TO START", SIZE / 2, 382, 2, LABEL, "center");
  let next = performance.now();
  (function loop(now) {
    requestAnimationFrame(loop);
    if (!started) { next = now; return; }
    let n = 0;
    while (now >= next && n < 4) { game.step(pending); pending = emptyAction(); next += 1000 / FPS; n++; }
    if (now - next > 1000) next = now;
    if (n) game.draw(g);
  })(performance.now());
})();
