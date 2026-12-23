// Sinking Floor on the realtime interface: a seeded survival game on a 768x768 canvas that advances one frame every 1/24 s.
//
// A miner stands on a 9x9 floor of stone tiles over lava. Five waves of four patterns each mark tiles, which crack two
// seconds later, glow for one second and fall, then rise again a few seconds later. A fallen miner comes back on
// solid stone a second later and the wave starts again: a fall never ends the game. The score is the waves survived.
// The episode ends once all five are survived, or after 60 s. Everything is whole frames and whole pixels, so every
// machine computes the same run.
//
// Input is one action per frame, the same shape as framework.Action:
//   { mouse: [x, y] | null, mouse_down: [...], mouse_up: [...], keys_down: [...], keys_up: [...] }
// The arrow keys or WASD move the miner one tile. A held key keeps walking, and quick taps queue.
//
// Two ways to run:
//   index.html?mode=step    a driver calls window.realtimeEnv.reset(seed) and .step(action)
//   index.html              a person plays; from a web server the player (../player.js) takes over the page,
//                           and streams the frames from a server or runs the game in the browser; opened
//                           as a file it runs here directly with its own 24 fps clock
(() => {
  "use strict";
  const SIZE = 768, FPS = 24, HUD = 72, MAX_FRAMES = 60 * FPS;
  const N = 9, TILE = 72, BX = 60, BY = 96;          // the board: 9x9 tiles of 72 pixels
  const MOVE = 4;                                      // frames per one-tile move
  const WARN = 24;                                     // a cracked tile falls one second later
  const FALL = 8, RISE = 6;                            // falling and rising animation frames
  const DEAD = 24;                                     // a fall takes one second before the respawn
  const PROTECT = 36;                                  // after a respawn, no new cracks next to the player
  const MIN_SAFE = 14;                                 // a pattern never leaves fewer solid tiles than this
  const QUEUE_CAP = 4;                                 // taps waiting for the current move to end
  const SLACK = 8;                                     // a pattern leaves the player this many frames to react
  // The waves, each four patterns marked SPACING frames apart, from easy to hard. A chase marks the miner's tile,
  // "chase+" also each of its 4 neighbours with a chance of one half, and "chase3" its 3 by 3 block.
  const PLAN = [
    ["chase", "row", "chase", "col"],
    ["row", "chase+", "col", "chase+"],
    ["ring", "chase+", "ring", "chase+"],
    ["cross", "chase+", "cross", "chase3"],
    ["ring", "chase3", "cross", "checker"],
  ];
  const SPACING = 36, FIRST = 24, BREAK = 24;         // the first mark, and the pause after a wave is survived
  const PREVIEW = 48;                                  // a pattern is shown 2 s before it cracks
  const SOLID = 0, CRACK = 1, FALLING = 2, GONE = 3, RISING = 4;
  const DIRS = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1], w: [-1, 0], s: [1, 0], a: [0, -1], d: [0, 1] };
  // Milestones, in game.json's order: a move, a dodge, the first wave, three waves, and all five, the goal.
  // A milestone is reached on the frame step produces.
  const MILESTONES = ["moved", "dodged", "wave_1", "wave_3", "all_waves"];
  const WAVE_MILESTONES = { 1: "wave_1", 3: "wave_3", 5: "all_waves" };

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
  const idx = (r, c) => r * N + c;

  // ---------- the rules ----------
  class SinkingFloor {
    reset(seed) {
      this.random = mulberry32(seed);
      this.frame = 0;
      this.done = false;
      this.state = new Array(N * N).fill(SOLID);
      this.timer = new Array(N * N).fill(0);
      this.p = { r: 4, c: 4, fr: 4, fc: 4, move: 0, len: MOVE, face: 1 };
      this.order = [];            // held direction keys, most recent last
      this.queue = [];            // taps waiting for the current move to end, oldest first
      this.falls = 0;
      this.dead = 0;
      this.protect = { until: 0, r: 4, c: 4 };
      this.wave = 0;              // the waves survived, and the index of the one being played
      this.next = 0;              // the wave's next pattern
      this.nextEvent = FIRST;     // the frame of the next preview; it cracks PREVIEW frames later
      this.waveEnd = Infinity;    // the frame the wave is survived: its last pattern's tiles have fallen
      this.pending = [];          // previewed patterns, oldest first: { at, kind, tiles }
      this.milestones = Object.fromEntries(MILESTONES.map((id) => [id, null]));  // id: the frame it was first reached
    }

    // The raw score: the waves survived. performance.js turns it into a performance.
    get score() { return this.wave; }

    // Inside step(), after the frame count goes up: a milestone is reached on the frame step produces.
    reach(id) { if (this.milestones[id] === null) this.milestones[id] = this.frame; }

    // Tiles that a previewed pattern will crack.
    get marked() {
      const m = new Array(N * N).fill(0);
      for (const pat of this.pending) for (const i of pat.tiles) m[i] = 1;
      return m;
    }

    pick(n) { return Math.floor(this.random() * n); }

    // ---------- crack patterns ----------
    // Mark the wave's next pattern, 2 s before it cracks.
    generate() {
      const p = this.p, tiles = [];
      const add = (r, c) => { if (r >= 0 && r < N && c >= 0 && c < N) tiles.push(idx(r, c)); };
      const kind = PLAN[this.wave][this.next++];
      if (kind === "chase" || kind === "chase+" || kind === "chase3") {
        add(p.r, p.c);
        if (kind === "chase3") { for (let dr = -1; dr <= 1; dr++) for (let dc = -1; dc <= 1; dc++) add(p.r + dr, p.c + dc); }
        else if (kind === "chase+") for (const [dr, dc] of [[-1, 0], [1, 0], [0, -1], [0, 1]]) if (this.random() < 0.5) add(p.r + dr, p.c + dc);
      } else if (kind === "row" || kind === "col") {
        const k = this.pick(N);
        for (let i = 0; i < N; i++) kind === "row" ? add(k, i) : add(i, k);
      } else if (kind === "ring") {
        const d = 1 + this.pick(4);
        for (let r = 0; r < N; r++) for (let c = 0; c < N; c++) if (Math.max(Math.abs(r - 4), Math.abs(c - 4)) === d) add(r, c);
      } else if (kind === "cross") {
        for (let i = 0; i < N; i++) { add(p.r, i); add(i, p.c); }
      } else if (kind === "checker") {
        const parity = this.pick(2);
        for (let r = 0; r < N; r++) for (let c = 0; c < N; c++) if ((r + c) % 2 === parity) add(r, c);
      }
      // What is marked is what cracks, so the miner never sees a trap that is not one: if the marks would leave it no
      // tile to stand on that no pattern marks, within the time before they crack, drop the new marks nearest it, its
      // own tile last. A chase that loses the miner's own tile is dropped whole, so no stray marks are left.
      const pat = { at: this.frame + PREVIEW, kind, tiles: [...new Set(tiles)] };
      this.pending.push(pat);
      const pi = idx(p.r, p.c), away = (i) => (i === pi ? 0 : 1 + Math.abs(Math.floor(i / N) - p.r) + Math.abs(i % N - p.c));
      pat.tiles.sort((a, b) => (b === pi) - (a === pi) || away(b) - away(a) || a - b);
      while (pat.tiles.length && !this.hasEscape(PREVIEW - SLACK - p.move, true)) pat.tiles.pop();
      if (kind.startsWith("chase") && !pat.tiles.includes(pi)) pat.tiles = [];
      pat.tiles.sort((a, b) => a - b);
      if (this.next === PLAN[this.wave].length) { this.nextEvent = Infinity; this.waveEnd = pat.at + WARN + FALL; }
      else this.nextEvent = this.frame + SPACING;
    }

    // Crack a previewed pattern's tiles that are still solid, keeping the board from emptying and sparing a fresh respawn.
    apply(pat) {
      const p = this.p, protecting = this.frame < this.protect.until;
      let safe = this.state.filter((s) => s === SOLID).length;
      const fresh = [], pi = idx(p.r, p.c), fair = this.dead === 0 && this.standable(pi);
      for (const i of pat.tiles) {
        if (this.state[i] !== SOLID || safe <= MIN_SAFE) continue;
        const r = Math.floor(i / N), c = i % N;
        if (protecting && Math.abs(r - this.protect.r) + Math.abs(c - this.protect.c) <= 1) continue;
        this.state[i] = CRACK;
        this.timer[i] = WARN;
        fresh.push(i);
        safe--;
      }
      // Fairness: a safe tile must stay reachable within the warning time. If a pattern would take every
      // way out, give back the cracked tiles nearest the miner (its own tile last) until one is left.
      if (fair && !this.hasEscape(WARN - SLACK - p.move, false)) {
        const away = (i) => Math.abs(Math.floor(i / N) - p.r) + Math.abs(i % N - p.c);
        fresh.sort((a, b) => (a === pi) - (b === pi) || away(a) - away(b) || a - b);
        for (const i of fresh) {
          this.state[i] = SOLID; this.timer[i] = 0;
          if (this.hasEscape(WARN - SLACK - p.move, false)) break;
        }
      }
    }

    standable(i) { return this.state[i] === SOLID || this.state[i] === RISING; }

    // Can the miner, from where it is, walk over tiles that have not fallen to a tile that is not cracked, and with
    // `unmarked` that no pattern marks, within `budget` frames? The caller takes a finishing move and SLACK frames
    // for the player to react off the time it has.
    hasEscape(budget, unmarked) {
      const p = this.p, marked = unmarked ? this.marked : null;
      const dist = new Array(N * N).fill(-1), spent = new Array(N * N).fill(0);
      dist[idx(p.r, p.c)] = 0;
      const queue = [idx(p.r, p.c)];
      for (let head = 0; head < queue.length; head++) {
        const i = queue[head];
        if (this.standable(i) && !(marked && marked[i])) return true;
        const t = spent[i] + MOVE;
        if (t > budget) continue;
        const r = Math.floor(i / N), c = i % N;
        for (const [dr, dc] of [[-1, 0], [1, 0], [0, -1], [0, 1]]) {
          const rr = r + dr, cc = c + dc, j = idx(rr, cc);
          if (rr < 0 || rr >= N || cc < 0 || cc >= N || dist[j] >= 0) continue;
          if (this.state[j] === FALLING || this.state[j] === GONE) continue;
          dist[j] = dist[i] + 1;
          spent[j] = t;
          queue.push(j);
        }
      }
      return false;
    }

    // The respawn tile: solid, as far as possible from holes and cracks, then nearest the centre.
    respawnTile() {
      let best = -1, bestKey = -1;
      for (let i = 0; i < N * N; i++) {
        if (this.state[i] !== SOLID) continue;
        const r = Math.floor(i / N), c = i % N;
        let near = 3;
        for (let j = 0; j < N * N; j++) if (this.state[j] !== SOLID) near = Math.min(near, Math.abs(Math.floor(j / N) - r) + Math.abs(j % N - c));
        const key = near * 100 - (Math.abs(r - 4) + Math.abs(c - 4));
        if (key > bestKey) { bestKey = key; best = i; }
      }
      return best < 0 ? idx(4, 4) : best;
    }

    step(action = {}) {
      if (this.done) return;
      this.frame++;
      for (const k of action.keys_down || []) {
        if (!DIRS[k]) continue;
        if (this.queue.length < QUEUE_CAP) this.queue.push(k);   // a press counts even if released in the same step
        this.order = this.order.filter((x) => x !== k).concat(k);
      }
      for (const k of action.keys_up || []) this.order = this.order.filter((x) => x !== k);

      // Tiles: crack -> fall -> gone -> rise -> solid.
      const t = this.frame / MAX_FRAMES;
      for (let i = 0; i < N * N; i++) {
        if (this.state[i] === SOLID || --this.timer[i] > 0) continue;
        if (this.state[i] === CRACK) { this.state[i] = FALLING; this.timer[i] = FALL; }
        else if (this.state[i] === FALLING) { this.state[i] = GONE; this.timer[i] = 150 - Math.floor(50 * t); }
        else if (this.state[i] === GONE) { this.state[i] = RISING; this.timer[i] = RISE; }
        else this.state[i] = SOLID;
      }
      while (this.pending.length && this.frame >= this.pending[0].at) this.apply(this.pending.shift());
      const p = this.p;
      if (this.dead) {
        if (--this.dead === 0) {
          const i = this.respawnTile();
          Object.assign(p, { r: Math.floor(i / N), c: i % N, move: 0, len: MOVE });
          p.fr = p.r; p.fc = p.c;
          this.protect = { until: this.frame + PROTECT, r: p.r, c: p.c };
          this.queue = [];
        }
      } else {
        if (p.move > 0) p.move--;
        if (p.move === 0) {
          const s = this.state[idx(p.r, p.c)];
          if (s === FALLING || s === GONE) {
            // A fall: the wave starts again once the miner is back and its safe moment is over.
            this.falls++;
            this.dead = DEAD;
            this.queue = [];
            this.pending = [];
            this.next = 0;
            this.waveEnd = Infinity;
            this.nextEvent = this.frame + DEAD + PROTECT;
          } else {
            // The oldest queued tap goes first, then the held key. A tap into the board edge is dropped.
            while (!p.move) {
              const key = this.queue.shift() || (this.order.length ? this.order[this.order.length - 1] : null);
              if (!key) break;
              const [dr, dc] = DIRS[key];
              if (dc) p.face = dc;
              const r = p.r + dr, c = p.c + dc;
              if (r >= 0 && r < N && c >= 0 && c < N) {
                const from = idx(p.r, p.c);
                this.reach("moved");
                if (this.state[from] === CRACK || this.marked[from]) this.reach("dodged");
                p.fr = p.r; p.fc = p.c; p.r = r; p.c = c;
                p.len = MOVE; p.move = MOVE;
              }
              else if (!this.queue.length) break;
            }
          }
        }
      }
      // A wave is survived once its last pattern's tiles have fallen with the miner still standing.
      if (!this.dead && this.frame >= this.waveEnd) {
        this.wave++;
        if (WAVE_MILESTONES[this.wave]) this.reach(WAVE_MILESTONES[this.wave]);
        this.waveEnd = Infinity;
        this.next = 0;
        if (this.wave === PLAN.length) this.done = true;
        else this.nextEvent = this.frame + BREAK;
      }
      if (!this.done && this.frame >= this.nextEvent) this.generate();
      if (this.frame >= MAX_FRAMES) this.done = true;
    }

    // The state, for checks only. Solvers get frames.
    snapshot() {
      return { frame: this.frame, player: { ...this.p }, dead: this.dead, falls: this.falls,
        state: [...this.state], timer: [...this.timer], marked: this.marked,
        pending: this.pending.map((pat) => ({ at: pat.at, kind: pat.kind, tiles: [...pat.tiles] })),
        wave: this.wave, next: this.next, waveEnd: this.waveEnd, score: this.score, done: this.done };
    }
  }

  // A simple stylized volcanic chamber, drawn with opaque whole-pixel shapes.
  const canvas = document.querySelector("canvas");
  const screen = canvas.getContext("2d", { alpha: false });
  // The scene is drawn into a pixel buffer and shown once per frame. Drawkit fills tens of thousands of
  // one-row rectangles a frame, which is slow on a canvas and fast on a Uint32Array. `g` stands in for the
  // canvas context with just the calls this game makes, and fills exactly the pixels the canvas would.
  const frameImage = new ImageData(SIZE, SIZE), framePixels = frameImage.data, frameWords = new Uint32Array(framePixels.buffer);
  const g = (() => {
    const colours = new Map();
    const WHOLE = [0, 0, SIZE, SIZE];
    let word = 0xff000000, clip = null, pending = null;
    const parse = (c) => {
      let w = colours.get(c);
      if (w === undefined) {
        if (!/^#[0-9a-f]{6}$/i.test(c)) throw new Error("drawkit colour must be #rrggbb: " + c);
        const n = parseInt(c.slice(1), 16);
        w = (0xff000000 | ((n & 0xff) << 16) | (n & 0xff00) | ((n >> 16) & 0xff)) >>> 0;
        colours.set(c, w);
      }
      return w;
    };
    return {
      set fillStyle(c) { word = parse(c); },
      fillRect(x, y, w, h) {
        if (w < 0) { x += w; w = -w; }
        if (h < 0) { y += h; h = -h; }
        let x0 = x, y0 = y, x1 = x + w, y1 = y + h;
        if (!Number.isInteger(x0) || !Number.isInteger(y0) || !Number.isInteger(x1) || !Number.isInteger(y1)) throw new Error("fillRect needs whole pixels");
        const c = clip || WHOLE;
        if (x0 < c[0]) x0 = c[0];
        if (y0 < c[1]) y0 = c[1];
        if (x1 > c[2]) x1 = c[2];
        if (y1 > c[3]) y1 = c[3];
        if (x1 <= x0) return;
        // Short runs, most of a frame's, are quicker written one by one than through fill().
        if (x1 - x0 < 24) { for (let row = y0; row < y1; row++) for (let i = row * SIZE + x0, end = row * SIZE + x1; i < end; i++) frameWords[i] = word; }
        else for (let row = y0; row < y1; row++) frameWords.fill(word, row * SIZE + x0, row * SIZE + x1);
      },
      save() {}, beginPath() { pending = null; },
      rect(x, y, w, h) { pending = [x, y, x + w, y + h]; },
      clip() { clip = pending; },
      restore() { clip = null; },
    };
  })();
  // The headless engine reads the pixel buffer itself (output=rgb), so only people's pages copy it to the canvas.
  const pageParams = new URLSearchParams(location.search);
  const drawToCanvas = pageParams.get("mode") !== "step" || pageParams.get("output") !== "rgb";
  const present = () => { if (drawToCanvas) screen.putImageData(frameImage, 0, 0); };
// ---- drawkit begin (generated by tools/drawkit/sync.py) ----
// Generated by tools/drawkit/bake_font.py from Nunito ExtraBold (SIL Open Font License). Do not edit.
const FONT = {"14":{"ascent":15,"height":20,"glyphs":{" ":[4,0,0,0,0,""],"!":[4,1,5,2,10,"cccccc80cc"],"\"":[7,1,5,5,4,"d8d8d898"],"#":[8,1,5,7,10,"2424fe6c4848fcfcd890"],"$":[9,1,4,7,12,"183e7ec0e0fc7e0606fe7c18"],"%":[14,1,5,12,10,"718f98db0da0fee7df0db19b19f30e"],"&":[11,1,5,9,10,"3c07e06607e03d87d8cf8c70ff87d8"],"'":[4,1,5,2,4,"ccc8"],"(":[5,1,5,3,12,"266ccccccc66"],")":[6,1,5,3,12,"8cc6666666cc"],"*":[8,1,5,6,4,"7878fc78"],"+":[9,1,8,7,7,"18187cfe181818"],",":[4,1,13,2,3,"cc4"],"-":[7,1,10,5,2,"70f8"],".":[4,1,13,2,2,"cc"],"/":[5,0,5,5,11,"1810303020606040c0c080"],"0":[8,1,5,7,10,"387cc6c6c6c6c6c67c38"],"1":[8,1,5,7,10,"30f0f03030303030fefe"],"2":[8,1,5,6,10,"f8fc0c0c1c383060fcfc"],"3":[8,0,5,7,10,"7c7e06063c1e0606fe7c"],"4":[8,1,5,7,10,"0c1c1c3c6c4cfefe0c0c"],"5":[8,1,5,7,10,"fcfcc0d0fcce0606fc78"],"6":[8,1,5,7,10,"3e7e60c8fce6e6e67e3c"],"7":[8,1,5,7,10,"fe7e0e0c1c1838307060"],"8":[8,1,5,7,10,"7cfec6c67c7ec6c6fe7c"],"9":[8,1,5,7,10,"387cc6c6e67e2606fc78"],":":[4,1,8,2,7,"cc000cc"],";":[4,1,8,2,8,"cc000cc4"],"<":[9,1,8,7,6,"0e3ce0e03c0e"],"=":[9,1,9,7,4,"fe7c7cfe"],">":[8,1,8,6,6,"c0781c1c78c0"],"?":[7,0,5,6,10,"78fc0c0c181010003030"],"@":[14,1,5,12,13,"0f83fc606c6b8f998998999b9fecee6003f81f0"],"A":[11,1,5,9,10,"1801c03c0360660630ff0ff8c18818"],"B":[10,1,5,8,10,"feffc3c3fefec3c3fffe"],"C":[10,1,5,8,10,"1e7f60c0c0c0c0607f1e"],"D":[11,1,5,9,10,"fc0ff0c38c18c18c18c18c38ff0fc0"],"E":[9,1,5,7,10,"fefcc0c0fcfcc0c0fcfe"],"F":[8,1,5,7,10,"fefcc0c0fcfcc0c0c0c0"],"G":[11,1,5,9,10,"1f07f0600c00c70c78c186187f81f0"],"H":[11,1,5,9,10,"c18c18c18c18ff8ff8c18c18c18c18"],"I":[4,1,5,2,10,"cccccccccc"],"J":[5,0,5,4,10,"33333333fe"],"K":[10,1,5,8,10,"c3c6cedcf8f8dccec7c3"],"L":[8,1,5,7,10,"c0c0c0c0c0c0c0c0fcfe"],"M":[12,1,5,10,10,"c0ce0ce1cf3cf3cdecceccccc0cc0c"],"N":[11,1,5,9,10,"c18e18f18f98d98cd8c78c78c38c18"],"O":[12,1,5,10,10,"1e07f8618c0cc0cc0cc0c6187f81e0"],"P":[10,1,5,8,10,"feffc3c3fffec0c0c0c0"],"Q":[12,1,5,10,13,"1e07f8618c0cc0cc0cc0c6187f81f0038018008"],"R":[10,1,5,8,10,"feffc3c3fffecec7c7c3"],"S":[10,1,5,8,10,"3c7ec0e0fc3f0703fe7c"],"T":[9,0,5,9,10,"ff87f0180180180180180180180180"],"U":[10,1,5,8,10,"c3c3c3c3c3c3c3c37e3c"],"V":[10,0,5,10,10,"c0ce0c6187183303301f01e00e00c0"],"W":[16,1,5,14,10,"830cc30cc78ce79865986cd83cf038f038601060"],"X":[10,1,5,8,10,"c3c76e7c38387c66c7c3"],"Y":[9,0,5,8,10,"c3e7663c3c1818181818"],"Z":[10,1,5,8,10,"fe7f0e0c18383060feff"],"[":[5,1,5,4,13,"fecccccccccef"],"\\":[5,0,5,5,11,"c0c0406060203030101818"],"]":[6,1,5,3,13,"ee666666666ee"],"^":[8,1,6,6,7,"303878684cc484"],"_":[7,0,14,7,2,"7cfe"],"`":[5,2,4,2,3,"88c"],"a":[9,1,8,7,7,"7c7e1efec6fe76"],"b":[9,1,5,7,10,"c0c0c0dcfec6c6c6fedc"],"c":[7,1,8,6,7,"387cc0c0c07c38"],"d":[9,1,5,7,10,"06060676fec6c6c6fe76"],"e":[9,1,8,7,7,"387cfefec07e3c"],"f":[5,0,5,5,10,"387860f8f06060606060"],"g":[9,1,8,7,10,"767ec6c6c6fe7606fe78"],"h":[9,1,5,7,10,"c0c0c0dcfec6c6c6c6c6"],"i":[4,1,5,2,10,"c00ccccccc"],"j":[4,0,5,3,13,"60066666666ec"],"k":[8,1,5,6,10,"c0c0c0ccdcf8f8f8ccc4"],"l":[5,1,5,4,10,"ccccccccf7"],"m":[12,1,8,10,7,"d98ffcccccccccccccccc"],"n":[9,1,8,7,7,"dcfec6c6c6c6c6"],"o":[9,1,8,7,7,"387ec6c6c67e38"],"p":[9,1,8,7,10,"dcfec6c6c6fedcc0c0c0"],"q":[9,1,8,7,10,"76fec6c6c6fe76060606"],"r":[6,1,8,5,7,"d8f8c0c0c0c0c0"],"s":[8,1,8,6,7,"78fcc0780cfc78"],"t":[7,0,6,6,9,"6060fc786060607c3c"],"u":[9,1,8,7,7,"c6c6c6c6c6fe76"],"v":[7,0,8,7,7,"c2e6666c3c3818"],"w":[12,1,8,10,7,"8c4cc4decdec738738310"],"x":[8,1,8,6,7,"ccfc783078eccc"],"y":[7,0,8,7,10,"c2e6666c3c3838383030"],"z":[8,1,8,6,7,"fc7c183060f8fc"],"{":[7,1,5,5,13,"387060606060c0e06060607038"],"|":[4,1,5,2,13,"ccccccccccccc"],"}":[6,1,5,4,13,"ce666637666ee"],"~":[8,1,9,6,3,"40fc9c"]}},"18":{"ascent":19,"height":26,"glyphs":{" ":[5,0,0,0,0,""],"!":[5,1,6,3,13,"ceeeeccc40cec"],"\"":[9,1,6,7,6,"cceeeececc44"],"#":[11,1,6,9,13,"110110330ff87f0330260660ff8ff8660440440"],"$":[11,1,4,10,17,"0c01c03f07f8e18e00e00fe07f81f803c01cc38ff87e01c00c0"],"%":[18,1,6,16,13,"38307c70ee60eee0eec0ef9c7fbe3b77077706770e770c3e181c"],"&":[13,1,6,11,13,"1e03f07387383f03e63c67f6e7ee3ce3e7fe3e6"],"'":[5,1,6,3,6,"ceecc4"],"(":[7,2,6,4,16,"3376eeeeeeee6773"],")":[7,1,6,4,16,"8cee667777766ecc"],"*":[9,1,6,7,6,"6c38fefe386c"],"+":[11,1,9,9,9,"0c00c00c0ff8ff80c00c00c00c0"],",":[5,1,16,3,5,"cee44"],"-":[8,1,13,6,2,"fcfc"],".":[5,1,16,3,3,"cec"],"/":[6,0,5,6,15,"0c0c1c181818303030606060c0c0c0"],"0":[11,1,6,10,13,"1e07f0738e18e1ce1ce1ce1ce1ce187387f01e0"],"1":[11,2,6,9,13,"1807c0fc0fc01c01c01c01c01c01c01c0ff8ff8"],"2":[11,1,6,9,13,"3e0ff04780380380700700e01c03807007f87f8"],"3":[11,1,6,9,13,"3e0ff04780380703e03f0038038038c78ff07e0"],"4":[11,1,6,9,13,"0600f00f01f03f0370670c70ff8ff8070070060"],"5":[11,1,6,9,13,"ff0ff0e00e00e00fe0ff0e70038038c70ff07c0"],"6":[11,1,6,10,13,"1f03f8708600e00ef0ff8f38e1ce1c7383f81e0"],"7":[11,1,6,9,13,"ff8ff80380380700700e01e01c0380380700300"],"8":[11,1,6,10,13,"3f07f8f3ce1c7387f07f8e38e1ce1ce387f83f0"],"9":[11,1,6,10,13,"3e07f0e38e38e3ce3c7fc3dc018038438ff03c0"],":":[5,1,10,3,9,"cec000cec"],";":[5,1,10,3,11,"cec000cee44"],"<":[11,1,10,9,8,"0381f07c0e00f003e00f8038"],"=":[11,1,11,9,6,"ff8ff8000000ff8ff8"],">":[11,1,10,9,8,"e00f801f00780783e0f80c00"],"?":[9,1,6,8,13,"7cfec7070e0e1c181000383838"],"@":[18,1,6,16,16,"07e01ff83c1c700663b6c7f3ce73cc33cc63cc66cffe679c700038381ff007e0"],"A":[14,1,6,12,13,"0600f00f01f01b839831c70c7feffee07c07c03"],"B":[13,1,6,11,13,"ff0ff8e1ce1ce1ce1cff8ffce1ce0ee1effcff8"],"C":[12,1,6,10,13,"0f83fc78c600e00e00e00e00e0060078c3fc0f8"],"D":[14,1,6,12,13,"ff0ffce1ee0ee06e07e07e07e06e0ee1effcff0"],"E":[11,1,6,9,13,"ff8ff8e00e00e00e00ff0ff0e00e00e00ff8ff8"],"F":[10,1,6,8,13,"ffffe0e0e0e0ffffe0e0e0e0c0"],"G":[14,1,6,12,13,"0fc3fe784700e00e00e3ee3fe077077873ff0fc"],"H":[14,1,6,12,13,"c06e07e07e07e07ffffffe07e07e07e07e07c06"],"I":[5,1,6,3,13,"ceeeeeeeeeeec"],"J":[7,0,6,6,13,"181c1c1c1c1c1c1c1c1c1cf8f0"],"K":[12,1,6,10,13,"c0ce1ce38e70ee0fc0fc0fe0ef0e78e3ce1cc0c"],"L":[11,1,6,9,13,"c00e00e00e00e00e00e00e00e00e00e00ff8ff8"],"M":[15,1,6,13,13,"c018e038f078f078f8f8f8f8edb8efb8e738e738e238e038c018"],"N":[13,1,6,11,13,"c06e0ef0ef8ef8efceeeee7ee3ee3ee1ee0ec06"],"O":[15,1,6,13,13,"0f803fe078e07070e030e038e038e038e030707078f03fe00f80"],"P":[12,1,6,10,13,"ff0ff8e1ce1ce1ce1cff8ff0e00e00e00e00c00"],"Q":[15,1,6,13,16,"0f803fe078e07070e030e038e038e038e030707078f03fe00fc000e000700070"],"R":[12,1,6,10,13,"ff0ff8e1ce1ce1ce1cff8ff0e78e38e3ce1cc0c"],"S":[12,1,6,10,13,"1f07f8e18e00e00fe07f81fc01c01cc1cff83f0"],"T":[12,0,6,12,13,"ffffff0e00e00e00e00e00e00e00e00e00e0060"],"U":[13,1,6,11,13,"c06e0ee0ee0ee0ee0ee0ee0ee0ee0e71c7fc1f0"],"V":[13,0,6,13,13,"6010e03870307070386038e018e01dc01dc00f800f8007000700"],"W":[20,1,6,18,13,"c0c0ce0e0ce1e1ce1e1c71f1873f38333383b3b03f3f01e1f01e1e01e0e00c0c0"],"X":[13,1,6,11,13,"c0ce1e71c7b83f01f01e01f03f8738f1ce0ec0c"],"Y":[11,0,6,10,13,"c0ce1c71c7b83f01f00e00e00e00e00e00e00c0"],"Z":[12,1,6,10,13,"ff8ffc0380780700e01e03c0380700f00ffcffc"],"[":[7,2,6,5,16,"f8f8e0e0e0e0e0e0e0e0e0e0e0e0f8f8"],"\\":[6,0,5,6,15,"c0c0c06060603030301818181c0c0c"],"]":[7,0,6,5,16,"f0f8383838383838383838383838f8f0"],"^":[11,1,8,9,9,"1801c03c0360360630630c30c18"],"_":[11,1,19,9,2,"ff8ff8"],"`":[7,2,5,3,4,"cc66"],"a":[11,1,10,9,9,"3e07f04380387f8e38e78ff87b0"],"b":[11,1,6,9,13,"c00e00e00e00ee0ff0e38e38e38e38e38ff0ce0"],"c":[9,1,10,8,9,"3e7ff0e0e0e0f07f3e"],"d":[11,1,6,9,13,"0180380380383b87f8e38e38e38e38e387f8398"],"e":[11,1,10,9,9,"3e07f0f38e38ff8e00f107f81f0"],"f":[7,0,6,7,13,"0e1e3838fefe38383838383830"],"g":[12,1,10,10,12,"3d87fcf3ce1ce1ce1cf3c7fc3dc4387f83f0"],"h":[11,1,6,9,13,"c00e00e00e00ee0ff0e38e38e38e38e38e38c30"],"i":[5,1,6,3,13,"ce40ceeeeeeec"],"j":[5,-1,6,5,16,"3038100030383838383838383838f0e0"],"k":[10,1,6,8,13,"c0e0e0e0e3e7eefcfcfceee7c3"],"l":[7,1,6,5,13,"c0e0e0e0e0e0e0e0e0e0e0f878"],"m":[15,1,10,13,9,"ce70fff8e7b8e718e718e718e718e718c318"],"n":[11,1,10,9,9,"ce0ff0e38e38e38e38e38e38c30"],"o":[11,1,10,10,9,"3e07f8f38e1ce1ce1cf387f83e0"],"p":[11,1,10,9,12,"ce0ff0e38e38e38e38e38ff0ee0e00e00c00"],"q":[11,1,10,9,12,"3987f8e38e38e38e38e387f83b8038038018"],"r":[8,1,10,6,9,"ccfcf0e0e0e0e0e0c0"],"s":[9,1,10,8,9,"3effe2e07e0f87fe7c"],"t":[8,0,7,7,12,"303838fefe38383838383e1e"],"u":[11,1,10,9,9,"c30e38e38e38e38e38e78ff87b0"],"v":[10,0,10,9,9,"618e187387303703e01e01e00c0"],"w":[16,1,10,14,9,"c30cc71ce79ce7986fb87df03cf038f01860"],"x":[10,1,10,8,9,"c3e77e3c3c3c7ee7c3"],"y":[10,1,10,9,12,"c30e38e706707603e03c03c0380380300300"],"z":[9,1,10,7,9,"fefe0e1c387060fefe"],"{":[9,1,6,7,16,"1e3e3838383838f0f038383838383e1e"],"|":[5,1,6,3,16,"ceeeeeeeeeeeeeec"],"}":[8,1,6,6,16,"f0f838383838381c1c3838383838f8f0"],"~":[11,1,12,9,3,"790ff80f0"]}},"24":{"ascent":25,"height":34,"glyphs":{" ":[7,0,0,0,0,""],"!":[6,1,8,4,17,"6fffff77766606ff6"],"\"":[12,1,8,9,8,"638f38f38f38f38738638610"],"#":[14,1,8,12,17,"0c60c61c61ceffffff38c39c39c31c7feffffff738638630630"],"$":[15,1,5,13,23,"0600070007000fc03ff07ff0f020f000f000fc007fc07ff01ff001f800780078c078fff0ffe03f80070007000600"],"%":[23,1,8,21,17,"3e03007f0700ff0f00e38e00e39c00e39c00e3b9c0ff3bf07f77f03eef3800ee3801ce3801ce38038e380787f00707f00603e0"],"&":[18,1,8,15,17,"0f803fc03fe078e078e03dc01fcc1f0e3f8e7fdcf3fcf1fcf0f8f0fc7ffe3fde1f86"],"'":[6,1,8,4,8,"6ffff766"],"(":[9,2,8,5,21,"183838787070f0f0f0f0f0f0f0f0f0707078383818"],")":[9,1,8,6,21,"60e07070787838383c3c3c3c3c383878787870f0e0"],"*":[12,1,8,10,8,"3303f01e0ffcffc1e0370330"],"+":[14,1,12,12,12,"0700700700707feffffff070070070070060"],",":[6,1,21,4,7,"6ef7664"],"-":[10,1,17,8,3,"7effff"],".":[6,1,21,4,4,"6ff6"],"/":[8,0,8,8,19,"0707070e0e0e1c1c1c383838707070e0e0e0c0"],"0":[14,1,8,13,17,"0f803fc07fe078f07070f070f078f078f078f078f070f07070f078f07fe03fc00f80"],"1":[14,2,8,11,17,"0601f07f0ff0ff04f00f00f00f00f00f00f00f00f07fcffeffe"],"2":[14,1,8,12,17,"1f87fcffe61e00f00f00e01e03e07c0f81f03e07c07ff7ff7ff"],"3":[14,1,8,12,17,"1f87fcffe40f00f00e01e1fc1fc1fe00f00f00fc0fffeffc3f8"],"4":[14,1,8,13,17,"00c001e003e007e00fe00fe01de03de039e071e0e1e0fff8fff8fff001e001e000c0"],"5":[14,1,8,13,17,"7fe07ff07fe07800780078007fc07fe07ff070f000780078007060f0fff07fe01f80"],"6":[14,1,8,13,17,"07c01ff03ff078007000f000f3c0ffe0fff0f8f0f078f078707878f03ff01fe00f80"],"7":[14,1,8,12,17,"ffffff7ff00f01e01e03c03c0780780f00f01e01e03c03c0380"],"8":[14,1,8,13,17,"1fc03fe07ff0f8f0f078707078f03fe03fe07ff0f078f078f078f0787ff07ff01fc0"],"9":[14,1,8,13,17,"1f003fc07fe0f0f0f0f0f0f0f0f0f9f87ff83f780c70007000f041e0ffe0ffc03f00"],":":[6,1,13,4,12,"6ff600006ff6"],";":[6,1,13,4,15,"6ff600006ef7664"],"<":[14,1,13,12,11,"00f03f1fc7e0f80f007e01f807e01f002"],"=":[14,1,14,12,8,"7feffffff0000007feffffff"],">":[14,1,13,12,11,"f00fc03f807e01f00f07e1f87e0f80c00"],"?":[11,0,8,11,17,"3f0ffcffcc1e01e01c03c0780f00e00c00400000c01e01e00c0"],"@":[22,1,8,20,22,"01fc007ff00fffc1e01c3800e70f6761fe763fe3c38e3c70e3c70e3c70e3c70e7c79e6e3f7e61e3870000380003e0780fff007fe000f00"],"A":[18,1,8,17,17,"0180003c0007e0007e0007f000e7000e7001c3801c3803c3c03ffc07ffe07ffe0f00f0e0070e0078c0030"],"B":[17,2,8,14,17,"7fe0fff0fff8f07cf03cf038f078fff0fff0fff8f03cf03cf03cf03cfff8fff87fe0"],"C":[16,1,8,14,17,"07f01ffc3ffc7c087800f000f000f000f000f000f000f00078007c083ffc1ffc07f0"],"D":[19,2,8,16,17,"7fc0fff0fffcf03cf01ef01ef00ef00ff00ff00ff00ef01ef01ef03cfff8fff07fc0"],"E":[15,2,8,12,17,"7fffffffef00f00f00f00ffeffeffef00f00f00f00ffefff7ff"],"F":[14,2,8,11,17,"7feffeffef00f00f00f00ffeffeffcf00f00f00f00f00f00600"],"G":[18,1,8,15,17,"07f01ffc3ffe7c0c7800f000f000f07cf0fef0fef01ef01e781e7c1e3ffe1ffe07f8"],"H":[19,2,8,15,17,"600cf01ef01ef01ef01ef01ef01efffefffefffef01ef01ef01ef01ef01ef01e600c"],"I":[7,2,8,4,17,"6fffffffffffffff6"],"J":[9,0,8,8,17,"060f0f0f0f0f0f0f0f0f0f0f0f0e7efcf8"],"K":[17,2,8,14,17,"6018f078f0f8f1f0f1e0f3c0f780ff00ff00ff80f7c0f3e0f1f0f0f8f07cf03c601c"],"L":[15,2,8,12,17,"600f00f00f00f00f00f00f00f00f00f00f00f00f00ffefff7ff"],"M":[21,2,8,18,17,"60018f003cf007cf807cfc0fcfc0fcfe1fcfe3fcf73bcf77bcf3f3cf3e3cf1e3cf1c3cf003cf003c60018"],"N":[18,2,8,15,17,"600cf01ef81ef81efc1efe1eff1ef79ef39ef3def1fef0fef07ef07ef03ef01e600c"],"O":[19,1,8,17,17,"07e001ff803ffc07c1e0780f0f00f0f0070f0078f0078f0078f0070f00f0780f07c1e03ffc01ff8007e00"],"P":[16,2,8,14,17,"7fe0fff0fff8f078f03cf03cf03cf078fff8fff0ffc0f000f000f000f000f0006000"],"Q":[19,1,8,17,22,"07e001ff803ffc07c1e0780f0f00f0f0070f0078f0078f0078f0070f00f0780f07c1e03ffc01ff8007f80003c0001e0001e0000e000040"],"R":[17,2,8,14,17,"7fe0fff0fff8f078f03cf03cf078fff8fff0ffe0f1e0f0f0f0f0f078f078f03c6018"],"S":[15,1,8,13,17,"0fc03ff07ff0f030f000f000f800ffc07fe01ff001f800780078c078fff0ffe03f80"],"T":[15,0,8,15,17,"fffefffe7ffc03c003c003c003c003c003c003c003c003c003c003c003c003c00180"],"U":[18,2,8,15,17,"600cf01ef01ef01ef01ef01ef01ef01ef01ef01ef01ef01cf03c783c7ff83ff00fc0"],"V":[17,0,8,17,17,"60038f00787807878070380f03c0e03c1e01e1e01e3c00f3c00f78007f8007f0003f0003e0001e0001c00"],"W":[27,1,8,25,17,"e01c030f01c078f03e078703e070783e0f0787f0f038770e03c771e03ce79c01ce39c01fe3bc01fc1f800fc1f800fc1f800780f000780f000300600"],"X":[17,1,8,15,17,"600c701c783c3c783ef81ff00fe007c007c007c00fe01ef03c787c7c783cf01e600c"],"Y":[16,1,8,14,17,"e01cf03cf07c78783cf03de01fe00fc00f8007800780078007800780078007800300"],"Z":[16,1,8,14,17,"fff8fff87ff8007800f001e003e003c007800f001f001e003c0078007ff87ffc7ffc"],"[":[9,2,8,6,22,"fcfcfcf0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0fcfcfc"],"\\":[8,0,8,8,19,"e0e0e07070703838381c1c1c0c0e0e06070703"],"]":[10,1,8,7,22,"fcfe7e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e7efefc"],"^":[14,2,10,11,12,"0c01e01e03f03b033871861ce1ce0cc0ec06"],"_":[13,1,24,11,3,"7fcffeffe"],"`":[9,3,6,4,6,"8cee73"],"a":[13,1,13,11,12,"1f07fc7fe01e01e3fe7fef1ef1effe7fe3cc"],"b":[14,1,8,13,17,"6000f000f000f000f000f7c0ffe0fff0f0f0f070f078f078f070f0f0fff0ffe067c0"],"c":[12,1,13,10,12,"0f83fc7fcf80f00f00f00f00f807fc3fc0f8"],"d":[15,1,8,13,17,"003000780078007800781e783ff87ff8f0f8f078f078f078f078f0f87ff83ff81e30"],"e":[14,1,13,12,12,"0f83fc7fe78ff07fffffff007807ff3fe0fc"],"f":[11,1,8,10,17,"0781fc1f03c03c0ff8ff8ff03c03c03c03c03c03c03c03c0180"],"g":[15,1,13,13,17,"1e303ff87ff8f0f8f078f078f078f078f8f87ff83ff81e78007000f07ff07fe01f80"],"h":[14,1,8,12,17,"600f00f00f00f00f7cffeffef0ff0ff0ff0ff0ff0ff0ff0f606"],"i":[6,1,8,4,17,"6f6006ffffffffff6"],"j":[6,-1,8,6,22,"183c180000183c3c3c3c3c3c3c3c3c3c3c3c3cfcf8f0"],"k":[13,1,8,11,17,"600f00f00f00f00f0ef1ef3cf78ff0fe0ff0ff8f7cf3cf1e60e"],"l":[8,1,8,6,17,"60f0f0f0f0f0f0f0f0f0f0f0f0f0fc7c3c"],"m":[21,1,13,18,12,"678f0ffdfcffffcf1f3cf1e1cf1e1cf1e1cf1e1cf1e1cf1e1cf1e1c60c1c"],"n":[14,1,13,12,12,"67cffeffef0ff0ff0ff0ff0ff0ff0ff0f606"],"o":[14,1,13,13,12,"0f803fe07ff0f0f0f070f078f078f07070f07ff03fe00f80"],"p":[14,1,13,13,17,"67c0ffe0fff0f0f0f070f078f078f070f0f0fff0ffe0f7c0f000f000f000f0006000"],"q":[15,1,13,13,17,"1e303ff87ff8f0f8f078f078f078f078f0f87ff83ff81e7800780078007800780030"],"r":[10,1,13,8,12,"67fffff8f0f0f0f0f0f0f060"],"s":[12,0,13,11,12,"0f83fe7fe7807803f81fc01e41effe7fc3f0"],"t":[10,0,10,10,15,"1c03c03c0ffcffc7f83c03c03c03c03c03c01fc1fc078"],"u":[14,1,13,12,12,"606f0ff0ff0ff0ff0ff0ff0ff1ffff7ff3e6"],"v":[13,1,13,11,12,"c06e0ee0ef1e71c7bc3b83f83f01f01e00e0"],"w":[21,1,13,19,12,"c0e0ee0e0ee1e1ef1f1c71f1c7bfbc3bbb83f3f83f1f01f1f01e1e00e0e0"],"x":[13,1,13,11,12,"e0ef1e7bc7fc3f81f01f03f87fc7bcf1ee0e"],"y":[13,1,13,11,17,"e06e0ef0ef1e71c79c7bc3f83f81f01f01e01e01e03c03c0180"],"z":[12,1,13,10,12,"ffcffc7fc0780700e01c03c07807fcffc7fc"],"{":[10,1,8,8,22,"1f1f3f3c3c3c3c3c3c38f8f0f83c3c3c3c3c3c3f3f1f"],"|":[7,2,8,4,22,"6ffffffffffffffffffff6"],"}":[11,1,8,9,22,"f80fc07e01e01e01e01e01e01e01e00f80f81f81e01e01e01e01e01e07e0fc0f80"],"~":[14,2,16,11,4,"784ffeffc878"]}},"32":{"ascent":33,"height":45,"glyphs":{" ":[9,0,0,0,0,""],"!":[8,1,10,6,23,"387c7c7c7c7c7c787878787878783830000078fcfcfc78"],"\"":[15,2,10,12,10,"70ef1ff9ff1ff1ff1ef1ef1ef0e60c"],"#":[19,1,10,17,23,"03060038e0070e0070e0071e07fff07fff87fff80e1c00e3c00e3801e3801e3801c380fffe0ffff0ffff03c700387003870038f0038e0030600"],"$":[19,1,7,17,30,"01e0001e0001e0007f801fff03fff07fff87c070f8000f8000f8000fe000ffc007ffc03ffe01fff007ff8003f8000f8000f8000f8701f0ffff0fffe07ffc00ff0001e0001e0001e0000c00"],"%":[30,1,10,28,24,"0f001803fc03c07fe03c07fe0780f1f0f80f0f0f00f0f1e00f0f1e00f0f3c00f9f7cf07fe7bfc7fef7fe3fcf7fe1f1ef9f001ef0f003cf0f007cf0f0078f0f00f0f9f00f07fe01e07fe01e03fc01c01f00080000"],"&":[24,2,10,20,23,"03f000ff801ffc01ffe03e1e03e1e03e1e03f3c01ffc00ff860ff0f1fe0f3ff0e7cf9ef87def83fef81fcf80fcfc0fc7fffe7ffff1ffcf07e07"],"'":[8,2,10,5,10,"70f0f8f0f0f0f0f0f060"],"(":[12,3,10,7,29,"0c1e1e3e3c3c7c7c78f8f8f8f8f8f8f8f8f8f8f8787c7c7c3c3e1e1e0c"],")":[12,2,10,7,29,"60e0f0f0f8787c7c7c3c3e3e3e3e3e3e3e3e3e3c7c7c7c78f8f8f0f0e0"],"*":[15,1,11,13,11,"18c01dc01fc00f80fff8fff83fe01fc01dc03de018c0"],"+":[19,1,16,16,16,"01c001c001c001c001c001c07fffffffffff7ffe01c001c001c001c001c001c0"],",":[8,1,28,6,9,"78fcfcfc7c1c383870"],"-":[14,2,22,10,4,"7f8ffcffc7f8"],".":[8,1,28,6,5,"78fcfcfc78"],"/":[11,0,9,11,26,"01e01e01e03c03c03c0780780780f00f00f01e01e01e03c03c03c0380780780700f00f00e00e00"],"0":[19,1,10,17,23,"07e000ff801ffc03ffe07c3f07c1f0781f0f80f0f80f8f80f8f80f8f80f8f80f8f80f8f80f8f80f0781f07c1f07c3f03ffe01ffc00ff8003e00"],"1":[19,3,10,15,23,"03800fc01fc07fc0ffc0ffc0f7c047c007c007c007c007c007c007c007c007c007c007c007c07ffcfffefffe7ffc"],"2":[19,2,10,16,23,"1fc07ff8fffcfffce07e003e003e003e003e007c00fc01f801f803f007e00fc01f803f007e00fffeffffffff7ffe"],"3":[19,2,10,16,23,"1fc07ff8fffcfffce07e003e003e003e007c0ffc1ff01ff80ffc007e001f001f001f001fe03ffffefffc7ff81fe0"],"4":[19,1,10,18,23,"001c0003e0007e000fe000fe001fe003fe003fe007be00fbe01f3e01e3e03e3e07c3e0783e0ffff8ffffcffffc3fff8003e0003e0003e0001c0"],"5":[19,2,10,16,23,"7ffcfffefffefff8f800f800f800f800f9c0fff8fffcfffef87ef03f001f001f001f001fe03efffefffc7ff81fe0"],"6":[19,1,10,17,23,"01f8007ff01fff83fff03e0307c0007c00078000f8f80fbfc0fffe0ffff0fe1f0fc0f8fc0f8fc0f87c0f87c0f87e1f03fff01ffe00ffc003f00"],"7":[19,1,10,16,23,"7fffffffffff7fff001f003e003e007c007c00f800f801f001f003e003e007c00fc00f801f801f003f003e001c00"],"8":[19,1,10,17,23,"07f001ffc07fff07fff0fc1f8f80f8f80f8f80f87c1f07fff01ffc01ffc07fff07c1f0f80f8f80f8f80f8f80f8fc1f87fff07fff01ffc007f00"],"9":[19,1,10,17,23,"07e001ff803ffc07ffe07c3e0f81f0f81f0f81f0f81f8f81f87c3f87fff83fef81fcf8030f8000f0001f0001f0603e0fffc0fff807ff001fc00"],":":[8,1,17,6,16,"78fcfcfc7800000000000078fcfcfc78"],";":[8,1,17,6,20,"78fcfcfc7800000000000078fcfcfc7c1c383870"],"<":[20,2,16,16,15,"0003001f007f03fe0ff83fc0ff00f800fc007f803fe007fc01ff003f000f"],"=":[19,1,19,16,10,"7ffeffffffff7ffe000000007ffeffffffff7ffe"],">":[19,1,16,16,15,"6000f800ff007fc00ff803fe007f001f003f00ff07fc1ff07f80fe00f000"],"?":[16,1,10,14,23,"1fc07ff0fff8fffce07c007c007c007c00f801f803f003e003c00780070003000000000007800fc00fc00fc00780"],"@":[31,2,10,27,29,"003fc0000fff8003fffc007c03f00f000f81e000383c0003c381f39c703fb9c707ff8ef0f8f8ee0f078ee1f070ee1e070ee1e070ee1e070ee1e0f0ce1e0f1ce0f1f3c70ffff8707f3f0783c1e038000001c000001f000c00fc03c003fffc001fff00003f800"],"A":[24,1,10,22,23,"003800007c0000fc0000fe0001fe0001fe0003ef0003cf0007cf800787800f87c00f03c01f03e01f03e01ffff03ffff03ffff87ffff8780078f8007cf8003cf0003ce0001c"],"B":[22,2,10,19,23,"7ffc0ffff0ffff8ffff8f80fcf807cf807cf807cf807cf80f8ffff0fffe0ffff8ffffcf807cf803ef803ef803ef807effffcffffcffff07ffc0"],"C":[22,2,10,19,23,"00fe007ff80fffc1fffe3f83c7e0007c0007c000f8000f8000f8000f8000f8000f8000f80007c0007c0007e0003f83c1fffe0fffc07ff801fe0"],"D":[24,2,10,21,23,"7ff800ffff00ffff80ffffc0f807e0f803f0f801f0f801f0f800f8f800f8f800f8f800f8f800f8f800f8f800f8f801f0f801f0f803e0f807e0ffffc0ffff80ffff007ff800"],"E":[19,2,10,15,23,"7ffefffefffefffcf800f800f800f800f800f800fffcfffefffefffcf800f800f800f800f800fffcfffefffe7ffe"],"F":[18,2,10,15,23,"7ffefffefffefffcf800f800f800f800f800fffcfffefffefffcf800f800f800f800f800f800f800f800f8007000"],"G":[24,2,10,20,23,"00ff007ffc0fffe1fffe3f81e7e0007c0007c000f8000f8000f80fef81fff81fff80fff800f7800f7c00f7e00f3f00f1ffff0ffff07ffe00ff0"],"H":[24,2,10,20,23,"7000ef801ff801ff801ff801ff801ff801ff801ff801ffffffffffffffffffffff801ff801ff801ff801ff801ff801ff801ff801ff801f7000e"],"I":[9,2,10,5,23,"70f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f870"],"J":[12,0,10,10,23,"03807c07c07c07c07c07c07c07c07c07c07c07c07c07c07c07c07c0fc7f8ff8ff07c0"],"K":[22,2,10,18,23,"7001cf807cf80fcf81f8f83f0f87e0f8fc0f9f80fbf00fff00ffe00ffc00ffe00fbf00f9f80f8fc0f87e0f83f0f81f8f80fcf807cf803c7001c"],"L":[18,2,10,15,23,"7000f800f800f800f800f800f800f800f800f800f800f800f800f800f800f800f800f800f800fffcfffefffe7ffe"],"M":[28,2,10,24,23,"70000ef8001ff8003ffc003ffe007ffe007fff00ffff00ffff81ffff81fffbc3dffbe7dff9e79ff9ff9ff8ff1ff8fe1ff87e1ff87c1ff83c1ff8181ff8001ff8001f70000e"],"N":[24,2,10,20,23,"7000ef801ff801ffc01ffe01fff01fff81fff81fffc1ffbe1ff9f1ff9f9ff8f9ff87dff83fff81fff81fff80fff807ff803ff803ff801f7000e"],"O":[26,2,10,22,23,"00fe0007ff800fffc01fffe03f03f07e01f87c00f87c00f8f8007cf8007cf8007cf8007cf8007cf8007cf8007c7c00f87c00f87e01f83f03f01fffe00fffc007ff8001fc00"],"P":[21,2,10,18,23,"7ff80fffe0ffff0ffff8f80fcf807cf807cf807cf807cf80fcf81f8ffff8ffff0fffe0fff00f8000f8000f8000f8000f8000f8000f800070000"],"Q":[26,2,10,22,29,"00fe0007ff800fffc01fffe03f03f07e01f87c00f87c00f8f8007cf8007cf8007cf8007cf8007cf8007cf8007c7c00f87c00f87e01f83f03f01fffe00fffc007ff8001ffc00007e00003e00001f00001f00000f8000070"],"R":[22,2,10,18,23,"7ffc0fffe0ffff8ffff8f80fcf807cf807cf807cf807cf80fcffff8ffff0fffe0fffc0f87e0f83e0f81f0f81f8f80f8f80fcf807cf807c70038"],"S":[21,2,10,18,23,"03f801fff03fff87fff87c070f8000f8000f8000fc000ffe007ffc03fff01fff803ff8003fc000fc0007c0007cf00f8ffff8ffff07ffe00ff00"],"T":[20,0,10,20,23,"7fffeffffffffff7fffe00f8000f8000f8000f8000f8000f8000f8000f8000f8000f8000f8000f8000f8000f8000f8000f8000f8000f8000700"],"U":[24,2,10,20,23,"7000ef801ff801ff801ff801ff801ff801ff801ff801ff801ff801ff801ff801ff801ff801ff801ff801f7c03e7e07e3fffc1fff80fff003fc0"],"V":[23,1,10,22,23,"e00038f0007cf8007cf800f8fc00f87c01f07c01f03e01f03e03e01f03e01f07c00f87c00f8f800f8f8007cf0007df0003fe0003fe0001fe0001fc0000fc0000f800007000"],"W":[36,1,10,34,23,"7000c0038f801e007cf801f007c7c03f00f87c03f00f87c07f80f03e07f81f03e07f81f03e0ffc1e01f0f7c3e01f0f3c3e00f1f3e3c00f9e1e7c00f9e1e7c007be1f78007fc0ff8007fc0ff8003fc0ff0003f807f0003f807e0001f007e0001f003e0000e001c00"],"X":[22,2,10,19,23,"6001cf003cf807cfc0fc7e1f83e1f01f3f01ffe00ffc007f8003f0003f0007f8007f800ffc01ffe03f3f03e1f07c0f8fc0fcf807cf003ee001c"],"Y":[21,1,10,19,23,"7001cf803efc03e7c07c7e0fc3f1f81f1f01fbf00ffe007fc003f8003f8001f0001f0001f0001f0001f0001f0001f0001f0001f0001f0000e00"],"Z":[20,1,10,18,23,"7fff8ffff8ffffc7fff8001f8001f0003e0007e000fc000f8001f0003f0007e0007c000fc001f8001f0003e0007e0007fff8ffffc7fffc7fff8"],"[":[12,3,10,8,29,"7ffffffef8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8feffff7f"],"\\":[11,0,9,11,26,"e00f00f00f007807807803c03c03c01e01e01e00e00f00f007007807807803c03c03c01e01e00c"],"]":[12,1,10,8,29,"feffff7f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f7ffffffe"],"^":[19,2,13,15,16,"038007c007c00fe00fe00ef01ef01c703c783c38383c783c701cf01ee00ee00e"],"_":[17,1,33,15,3,"7ffcfffefffe"],"`":[12,3,8,6,8,"60f0f078383c1c08"],"a":[18,1,17,15,16,"0fe03ff87ffc7ffc203e003e0ffe3ffe7ffefc3ef83ef87efffe7ffe3fbe1f1c"],"b":[20,2,10,17,23,"70000f8000f8000f8000f8000f8000f8000f9f00fbfc0fffe0ffff0fc1f0f80f8f80f8f80f8f80f8f80f8f81f8fc1f0ffff0fffe0fbfc071f00"],"c":[15,1,17,14,16,"07e01ff83ffc7ffc7c00f800f800f800f800f800f8007c007ff83ffc1ff807e0"],"d":[20,1,10,17,23,"00070000f8000f8000f8000f8000f8000f80f8f81fef83fff87fff87c1f8f80f8f80f8f80f8f80f8f80f8f81f87c1f87fff83fff81fef80f870"],"e":[18,1,17,16,16,"07e01ff83ffc7ffe7c1ef80ffffffffffffff800f8007c067ffe3ffe0ffe03f8"],"f":[14,1,10,13,23,"00f003f80ff80fe01f801f001f007fe0fff0fff07fe01f001f001f001f001f001f001f001f001f001f001f000e00"],"g":[20,1,17,17,22,"0f8701fef83fff87fff87c1f8f81f8f80f8f80f8f80f8f80f8f81f87c1f87fff83fff81fef80f8f8000f8301f07fff07ffe03ffc00ff00"],"h":[20,2,10,16,23,"7000f800f800f800f800f800f800f8f8fbfcfffefffefc3ff81ff81ff81ff81ff81ff81ff81ff81ff81ff81f700e"],"i":[9,1,9,6,24,"78fcfcfc7800000070f8f8f8f8f8f8f8f8f8f8f8f8f8f870"],"j":[10,-2,10,10,29,"0780fc0fc0fc0780000000700f80f80f80f80f80f80f80f80f80f80f80f80f80f80f80f80f83f87f0fe07c0"],"k":[18,2,10,15,23,"7000f800f800f800f800f800f800f81cf83cf87cf8fcf9f8fbf0ffe0ffc0ffe0ffe0fbf0f9f8f8fcf87ef83e701c"],"l":[12,2,10,9,23,"700f80f80f80f80f80f80f80f80f80f80f80f80f80f80f80f80f80f80ff07f83f81f0"],"m":[29,2,17,25,16,"71f07c0fbf8fe0fffdff0ffffff0fc3f0f8f83e0f8f83e0f8f83e0f8f83e0f8f83e0f8f83e0f8f83e0f8f83e0f8f83e0f8f83e0f8701c070"],"n":[20,2,17,16,16,"70f8fbfcfffefffefc3ff81ff81ff81ff81ff81ff81ff81ff81ff81ff81f700e"],"o":[19,1,17,17,16,"07f001ffc03ffe07fff07c1f0f80f8f80f8f80f8f80f8f80f8f81f07c1f07fff03ffe01ffc007f00"],"p":[20,2,17,17,22,"71f00fbfc0fffe0ffff0fc1f0f80f8f80f8f80f8f80f8f80f8f81f8fc1f0ffff0fffe0fbfc0f9f00f8000f8000f8000f8000f800070000"],"q":[20,1,17,17,22,"0f8701fef83fff87fff87c1f8f80f8f80f8f80f8f80f8f80f8f81f87c1f87fff83fff81fef80f8f8000f8000f8000f8000f8000f800070"],"r":[14,2,17,11,16,"71efbeffeffcfe0fc0f80f80f80f80f80f80f80f80f80700"],"s":[17,2,17,14,16,"0fe03ff87ff8fff8f810f800fc007fe01ff801fc007cc07cfffcfff8fff01fc0"],"t":[13,0,12,13,21,"0e001f001f001f001f007ff0fff8fff87ff01f001f001f001f001f001f001f001f800ff80ff807f801f8"],"u":[19,2,17,15,16,"701cf83ef83ef83ef83ef83ef83ef83ef83ef83ef83ef87efffe7ffe3fbe1f1c"],"v":[17,1,17,15,16,"e00ef01ef81ef83e783e7c3c7c7c3e783ef81ff01ff00fe00fe007e007c00380"],"w":[28,1,17,26,16,"700c038f01e03cf83e07cf83f078783f0f87c7f0f07c7f8f03e7f9f03ef7de01ef3de01fe3fc00fe3fc00fe1fc00fc1f8007c0f800380700"],"x":[17,1,17,15,16,"7038f87cf87c7cf83ff03ff01fe00fc00fc01fe03ff03ff87cfcf87ef03e601c"],"y":[17,1,17,16,22,"700ef80ff81ff81f7c3e7c3e3e3c3e7c1e781ff80ff00ff00ff007e007e007c007c00f800f800f000f000e00"],"z":[16,1,17,14,16,"7ff8fffcfffc7ff801f801f003e007c00f801f003f003e007ff8fffcfffc7ff8"],"{":[13,1,10,11,29,"07e0fe1fe1fc1f01f01f01f01f01f01f01f03f0fe0fc0fe07e01f01f01f01f01f01f01f01f01fc1fe0fe07e"],"|":[9,2,10,5,29,"70f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f8f870"],"}":[14,1,10,11,29,"fc0fe0ff07f01f01f01f01f01f01f01f01f01f80fe07e0fe0fc1f01f01f01f01f01f01f01f07f0ff0fe0fc0"],"~":[19,2,20,15,6,"18007f067ffefffee3fc0078"]}},"44":{"ascent":45,"height":61,"glyphs":{" ":[12,0,0,0,0,""],"!":[12,2,14,8,31,"3c7efefefefefefefe7e7e7e7e7e7c7c7c7c7c7c3c3800003c7effffff7e3c"],"\"":[21,2,14,17,14,"380e07c1f0fe3f8fe3f8fe3f8fe3f87e3f87e1f87c1f07c1f07c1f07c1f07c1f0380e0"],"#":[27,2,14,23,31,"00e03000f07801f0f801e0f801e0f001e0f003e0f03ffffc7ffffe7ffffe3ffffc07c1e007c3e00783e00783c00783c00f83c00f87c00f07c07ffff8fffffcfffffc7ffff81e0f801e0f001e0f003e0f003e1f003c1f003c1e00180e00"],"$":[27,2,9,24,41,"003800007c00007c00007c00007c0000ff8007ffe00ffff83ffffc3ffffc7f80f87f0030fe0000fe0000fe0000fe0000ff8000fff8007fff807fffe03ffff80ffffc03fffe007ffe0007fe0000ff00007f00007f00007ef000fefe01fefffffcfffff8fffff03fffc007fe00007c00007c00007c00007c00003800"],"%":[43,2,13,39,33,"000000300007e00078001ff800f8003ffc00f8007ffe01f8007c3e01f0007c3f03f000f81f07e000f81f07c000f81f0fc000f81f0f8000f81f1f8000f81f3f0000fc3e3f0fc07c3e7e3ff07ffe7c7ff83ffcfc7ffc1ff8f8fcfc07e1f8f87c0003f1f03e0003f1f03e0007e1f03e0007c1f03e000fc1f03e000f81f03e001f81f03e003f00f87c003e00fcfc007e007ff8007c007ff8007c003ff00078000fc00030000000"],"&":[32,2,14,28,31,"007e00003ff80007ffe000fffe000ffff001fc3f001f81f001f81f001f81f001fc7e000fffe0007ffc1c07ff83e03ff03e0ffe03e1fff07e3fff87e7fbfc7e7f1fefcfe0fffcfe07ffcfe03ff8fe01ff8fe00ff0ff00ff87f83ffc7fffffe3ffffff1fffe7f0fff83f01fe01e"],"'":[11,2,14,7,14,"387cfefefefe7e7e7c7c7c7c7c38"],"(":[16,4,14,10,39,"07807c0fc0fc1f81f83f83f03f07f07f07e07e0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe07e07e07f07f03f03f03f81f81f80fc0fc07c078"],")":[16,2,14,10,39,"700f80fc0fc0fe07e07e07f03f03f03f83f83f81f81f81f81fc1fc1fc1fc1fc1fc1fc1f81f81f83f83f83f83f03f07f07e07e0fe0fc0fc0f80700"],"*":[20,1,14,18,15,"0e1c01f3e00f3c00ffc007f8037fb0ffffcffffcffffc1ffe007f800ffc00f3c01f3e00e1c0"],"+":[26,2,22,22,22,"003800007c00007c00007c00007c00007c00007c00007c007ffff8fffffcfffffcfffffc7ffff8007c00007c00007c00007c00007c00007c00007c00007c00003800"],",":[12,2,38,8,13,"3c7effffff7f3f0f1e3e3c3830"],"-":[20,3,31,14,5,"7ff8fffcfffcfffc7ff8"],".":[12,2,38,8,7,"3c7effffff7e3c"],"/":[15,0,12,15,36,"001c003e003e007e007c007c00fc00f800f801f801f001f003f003e003e007e007c007c00fc00f800f801f801f801f001f003f003e003e007e007c007c00fc00f800f800f8007000"],"0":[26,2,14,23,31,"00fe0003ff800fffe01ffff01ffff03fc7f83f01f87f01fc7e00fc7e00fcfe00fefe00fefe00fefe00fefe00fefe00fefe00fefe00fefe00fefe00fefe00fe7e00fc7f01fc7f01fc3f83f83fc7f81ffff01ffff00fffe003ff8000fe00"],"1":[26,4,14,21,31,"00780001fc0007fc000ffc003ffc007ffc00fffc00fffc00fdfc0079fc0001fc0001fc0001fc0001fc0001fc0001fc0001fc0001fc0001fc0001fc0001fc0001fc0001fc0001fc0001fc0001fc007ffff0fffff8fffff8fffff87ffff0"],"2":[26,2,14,23,31,"03fe001fff803fffc07fffe0fffff0fffff0fc0ff87003f80003f80003f80003f80003f80003f00007f0000ff0000fe0001fc0003fc0007f8000ff0001fe0003fc0007f8000ff0001fe0003fc0007ffffc7ffffe7ffffe7ffffe3ffffc"],"3":[26,1,14,23,31,"01fe000fffc03fffe07ffff07ffff87ffff87e07fc3801fc0001fc0001f80003f80007f001fff003ffc003ffc003fff001fff80003fc0001fc0000fc0000fe0000fe0000fe7001fefe03fcfffffcfffff87ffff83fffe01fffc001fe00"],"4":[26,2,14,24,31,"0001c00007e00007f0000ff0001ff0003ff0003ff0007ff000fff001fff001fff003f7f007e7f007e7f00fc7f01f87f03f87f03f07f07e07f0fc07f0fffffeffffffffffffffffff7ffffe0007f00007f00007f00007f00003e00001c0"],"5":[26,2,14,23,31,"3ffff07ffff87ffff87ffff87ffff07f00007f00007f00007f00007f00007f00007f3f007fffc07ffff07ffff87ffff87f03fc7c01fc1000fc0000fe0000fe0000fe0000fe7801fc7e07fcfffffcfffff87ffff03fffe00fff8001fe00"],"6":[26,2,14,23,31,"003fc001fff003fffc07fffe0ffffe1ffffe3fe07c3f80187f00007f00007e0000fe1f80fe7fe0fefff0fffff8fffffcffc3fcff81feff00feff00feff00fe7f00fe7f00fe7f00fe3f81fc3fc3fc1ffff80ffff807fff003ffc0007f00"],"7":[26,2,14,23,31,"7ffffcfffffefffffefffffefffffe7ffffc0003fc0003f80007f80007f0000ff0000fe0001fe0001fc0003f80003f80007f0000ff0000fe0001fe0001fc0003fc0003f80007f80007f0000fe0001fe0001fc0001fc0001f80000f0000"],"8":[26,1,14,24,31,"01ff000fffe01ffff03ffff87ffffc7f83feff00fefe00fefe00fe7e00fe7f00fc7f83fc3ffff80ffff00fffe01ffff83ffffc7f81fc7f00fefe007efe007ffe007ffe007ffe007fff00fe7f81fe7ffffc3ffffc1ffff807ffe001ff00"],"9":[26,2,14,23,31,"01fc0007ff801fffc03fffe03ffff07f87f87f03f8fe01fcfe01fcfe01fcfe01fefe01fefe01feff03fe7f87fe7ffffe3ffffe1ffefe0ffcfe03f0fe0000fc0001fc0001fc3003f87c0ff8fffff0ffffe0ffffc07fff801fff0007f800"],":":[12,2,23,8,22,"3c7effffff7e3c00000000000000003c7effffff7e3c"],";":[12,2,23,8,28,"3c7effffff7e3c00000000000000003c7effffff7f3f0f1e3e3c3830"],"<":[26,2,22,22,21,"00003c0000fc0003fc001ffc007ff803ffc00fff003ff8007fe000ff0000fe0000ff80007fe0003ffc000fff0001ffe0007ff8000ffc0003fc00007c000018"],"=":[26,2,25,22,14,"7ffff8fffffcfffffcfffffc7ffff80000000000000000000000007ffff8fffffcfffffcfffffc7ffff8"],">":[26,2,22,22,21,"f00000fc0000ff8000ffe0007ff8000fff0003ffc0007ff0001ff80003fc0001fc0007fc001ff800fff003ffc01ffe007ff800ffc000ff0000fc0000600000"],"?":[21,0,14,20,31,"01fc00fff03fffc7fffeffffeffffffe0ff7007f0007f0007f0007e000fe001fc003f8003f0007e000fc000f8000f8000f0000f0000600000000000000f0001f8003fc003fc003fc001f8000f00"],"@":[41,2,14,37,38,"0001ff8000001ffff000007ffffc0000fffffe0003fe00ff0007f0001f800fc00007c00f800003e01f000001e03e01f8f1f03c07fef0f07c0ffff0f0781ffff078781f87f078783f03f078f03e03f078f07e03e078f07c03e078f07c03e078f07c03e078f07c03e0f0f07c07e0f0f07e07e1f0f03f1fe3e0783fffffe0781ffdffc0780ff8ff807c03e03e003e000000003e000000001f000000000fc0000c0007e0003e0003fc01fe0001fffffc0000fffff800001fffe0000003ff0000"],"A":[33,1,14,31,31,"000380000007e000000fe000001ff000001ff000003ff800003ff800007ffc00007efc00007e7e0000fc7e0000fc7f0001f83f0001f83f8003f01f8003f01f8007f00fc007e00fc00fe00fe00fffffe01ffffff01ffffff03ffffff83ffffff87f0001fc7f0001fc7e0000fefe0000fefc00007efc00007e7800003c"],"B":[31,3,14,26,31,"3fffc007ffff80fffffc0fffffe0ffffff0fe00ff0fe007f8fe003f8fe003f8fe003f8fe003f0fe007f0fe00fe0fffffe0fffff80fffff80fffffe0ffffff0fe007f8fe003f8fe001f8fe001fcfe001fcfe001fcfe003f8fe007f8ffffff8ffffff0fffffe07ffffc03fffe00"],"C":[29,2,14,26,31,"001ff0000fffe003ffff007ffff80fffffc1fffffc3ff01f83fc00707f800007f000007f00000fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe000007f000007f000007f800003fc00303ff01f81fffffc0fffffc07ffff803ffff000fffe0001ff00"],"D":[34,3,14,29,31,"3fff80007ffff000fffffc00ffffff00ffffff80fe00ffc0fe003fc0fe001fe0fe000fe0fe0007f0fe0007f0fe0003f0fe0003f0fe0003f8fe0003f8fe0003f8fe0003f8fe0003f8fe0003f0fe0007f0fe0007f0fe0007f0fe000fe0fe001fe0fe003fc0fe00ffc0ffffff80ffffff00fffffc007ffff0003fff8000"],"E":[26,3,14,21,31,"3ffff87ffff8fffff8fffff8fffff8fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fffff0fffff0fffff0fffff0fffff0fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fffff8fffff8fffff87ffff83ffff8"],"F":[25,3,14,21,31,"3ffff87ffff8fffff8fffff8fffff0fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000ffffe0fffff0fffff0fffff0ffffe0fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe00007c0000380000"],"G":[33,2,14,28,31,"001ff8000ffff003ffffc07ffffe0fffffe1fffffe3ff00fc3fc00187f800007f000007f00000fe00000fe00000fe00ffefe01ffffe01ffffe01ffffe00ffffe0003ffe0003f7f0003f7f0003f7f8003f3fc003f3ff807f1ffffff0ffffff07fffff01ffffe007fffc000ffc0"],"H":[34,3,14,28,31,"380001c7c0003efe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffffffffffffffffffffffffffffffffffffffffffffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffe0007ffc0003e780001e"],"I":[13,3,14,7,31,"387cfefefefefefefefefefefefefefefefefefefefefefefefefefefefc78"],"J":[16,-1,14,14,31,"00f000f801fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc01fc03f807f87ff8fff0ffe0ffc07e00"],"K":[30,3,14,25,31,"78000f0fc001f8fe003f8fe007f0fe00ff0fe01fe0fe03fc0fe07f80fe0ff00fe1fe00fe3fc00fe7f800feff000fffe000fffc000fffc000fffe000ffff000feff800fe7fc00fe3fe00fe1ff00fe0ff80fe07fc0fe03fe0fe01ff0fe00ff8fe007f8fe003f8fc001f878000f0"],"L":[25,3,14,21,31,"780000fc0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fffff0fffff8fffff8fffff87ffff83ffff0"],"M":[39,3,14,33,31,"7800000e0fc00003f0fe00003f8ff00007f8ff00007f8ff8000ff8ff8000ff8ffc001ff8ffc003ff8ffe003ff8fff007ff8fff007ff8fff80fff8fff80fbf8fefc1fbf8fefc3f3f8fe7e3f3f8fe3f7e3f8fe3f7e3f8fe1ffc3f8fe1ff83f8fe0ff83f8fe0ff03f8fe07f03f8fe03e03f8fe03c03f8fe00003f8fe00003f8fe00003f8fc00003f07800001e0"],"N":[33,3,14,27,31,"780003cfc0007efe000feff000feff000feff800feffc00feffe00fefff00fefff00fefff80fefffc0fefefe0fefe7f0fefe3f8fefe3f8fefe1fcfefe0fefefe07ffefe03ffefe03ffefe01ffefe00ffefe007fefe007fefe003fefe001fefe000fefe000fefc0007e780003c"],"O":[35,2,14,31,31,"001ff00000fffe0003ffff0007ffffc00fffffe01ffffff03ff01ff03fc007f87f8003f87f0003fc7f0001fcfe0001fcfe0000fcfe0000fefe0000fefe0000fefe0000fefe0000fefe0000fcfe0001fc7f0001fc7f0003fc7f8003f83fc007f83ff01ff01fffffe00fffffe007ffffc003ffff0000fffc00001ff000"],"P":[29,3,14,25,31,"3fffc007ffff80fffffc0fffffe0ffffff0fe00ff0fe007f8fe003f8fe003f8fe003f8fe003f8fe003f8fe007f8fe00ff0ffffff0fffffe0fffffc0fffff80ffffc00fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe00000fe000007c000007800000"],"Q":[35,2,14,31,39,"001ff00000fffe0003ffff0007ffffc00fffffe01ffffff03ff01ff03fc007f87f8003f87f0003fc7f0001fcfe0001fcfe0000fcfe0000fefe0000fefe0000fefe0000fefe0000fefe0000fcfe0001fc7f0001fc7f0003fc7f8003f83fc007f83ff01ff01fffffe00fffffe007ffffc003ffff0000ffff00001fff8000003fc000001fe000000fe000000ff0000007f0000003f8000003f8000001f0"],"R":[31,3,14,25,31,"3fffc007ffff80fffffc0fffffe0ffffff0fe00ff0fe007f8fe003f8fe003f8fe003f8fe003f8fe003f8fe007f8fe00ff0ffffff0fffffe0fffffc0fffff80ffffe00fe07f00fe03f80fe03fc0fe01fe0fe00fe0fe00ff0fe007f0fe007f8fe003f8fe003f87c001f878000f0"],"S":[28,2,14,25,31,"007fc0003fff8007fffe00fffff01fffff03fffff03fc07f07f800e07f000007f000007f000007f800003fc00003ffe0001fffe000ffff8003fffe0007fff00003ff000007f800003f800003f800003f878003f8ff00ff8ffffff0ffffff07ffffe03ffffc00ffff0000ff800"],"T":[28,0,14,28,31,"7fffffeffffffffffffffffffffffffffff7fffffe001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001fc00001f800000f000"],"U":[33,3,14,27,31,"780003cfc0007efe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fefe000fe7f001fc7f803fc7fe0ffc3fffff83fffff81fffff007fffe003fff80007fc00"],"V":[32,1,14,30,31,"78000078fc0000fcfc0000fcfe0001fcfe0001fc7f0003f87f0003f83f8003f03f8007f03fc007f01fc00fe01fc00fe00fe01fc00fe01fc007f03f8007f03f8003f83f0003f87f0001fc7e0001fcfe0000fcfc0000fffc0000fffc00007ff800007ff800003ff000003ff000001fe000001fe000000fc00000078000"],"W":[49,2,14,46,31,"780007800070fc000fc000f8fc000fc001fcfe001fc001f8fe001fe001f87f001fe003f87f003fe003f07f003ff003f03f807ff007f03f807ff807e03f807ff80fe01fc0fdf80fe01fc0fdfc0fc00fc0fcfc1fc00fe1f8fc1f800fe1f8fe1f8007e1f07e3f8007f3f07e3f0007f3f03f3f0003f7e03f7f0003ffe03f7e0003ffe01ffe0001ffc01ffc0001ffc01ffc0000ffc00ffc0000ff800ff80000ff800ff800007f0007f800007f0007f000003f0003f000001e0001e000"],"X":[30,2,14,26,31,"7800070fc001f8fe001fcff003f87f007f87f80ff03fc0fe01fe1fe00fe3fc00ff7f8007fff0003fff0001ffe0001ffc0000ff800007f80000ffc0001ffc0003ffe0003fff0007fff800ff3f801fe3fc01fc1fe03fc0ff07f807f8ff007f8fe003fcfe001fcfc000fc7800078"],"Y":[27,1,14,25,31,"7000070fc001f8fc001f8fe003f8ff007f87f80ff07f80fe03fc1fe01fe3fc00fe3f800ff7f0007fff0003ffe0003ffc0001ffc0000ff800007f000007f000007f000007f000007f000007f000007f000007f000007f000007f000007f000007f000007f000003e000003c000"],"Z":[28,2,14,25,31,"7ffffe0ffffff0ffffff0ffffff0ffffff07fffff00001fe00003fc00007f800007f80000ff00001fe00003fc00003fc00007f80000ff00001fe00003fc00003fc00007f80000ff00001fe00001fe00003fc00007f80000ffffff0ffffff8ffffff8ffffff8ffffff87fffff0"],"[":[18,5,14,12,39,"7fefffffffffffefe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0ffefffffffff7fe"],"\\":[15,0,12,15,36,"7000f800f800f800fc007c007c007e003e003e003f001f001f001f801f800f800f800fc007c007c007e003e003e003f001f001f001f800f800f800fc007c007c007e003e003e001c"],"]":[17,1,14,12,39,"7fcffeffffff7ff07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f07f7ffffffffffe7fc"],"^":[26,3,17,21,22,"00f00001f80001fc0003fc0003fc0003fe0007fe0007df000f9f000f8f000f0f801f0f801f07c03e07c03e03e07c03e07c03e07c01f0f801f0f800f8f000f8f00070"],"_":[23,1,45,21,4,"7ffff0fffff8fffff87ffff0"],"`":[17,4,11,9,10,"780780fc07e03e03f01f00f00f8070"],"a":[25,2,23,21,22,"01fe001fff803fffc03fffe03ffff03e07f00003f00003f80003f803fff81ffff87ffff87f03f8fe03f8fe03f8fe07f8ff0ff8fffff87ffff83ffbf81ff1f007e0e0"],"b":[27,3,14,23,31,"780000fc0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe3f00fe7fc0fffff0fffff8fffff8ff87fcff01fcfe01fcfe00fcfe00fefe00fefe00fefe00fefe00fcfe01fcff01fcff87fcfffff8fffff8fffff0fc7fc0783f00"],"c":[20,1,23,19,22,"00fe007ffc0fffe1fffe3fffe7fc1c7f000fe000fe000fe000fe000fe000fe000fe000fe0007f0007fc1c3fffe1fffe0fffc07ffc00fe0"],"d":[26,1,14,23,31,"0000780000fc0000fe0000fe0000fe0000fe0000fe0000fe0000fe03f0fe0ffcfe1ffefe3ffffe3ffffe7f87fe7f01fefe01fefe00fefe00fefe00fefe00fefe00fefe00fefe01fe7f01fe7f87fe3ffffe3ffffe1ffefe0ffcfc03f078"],"e":[24,1,23,22,22,"00fe0007ff800fffe01ffff03ffff07f83f87f01f87e00fcfe00fcfffffcfffffcfffff8fe0000fe00007e00007f00007fc0f83ffff81ffff80ffff803ffe0007f80"],"f":[18,1,14,18,31,"003f800ffc01ffc03ff807ff007f000fe000fe000fe007fff0ffff0ffff0ffff07ffe00fe000fe000fe000fe000fe000fe000fe000fe000fe000fe000fe000fe000fe000fe000fe000fc0007800"],"g":[27,1,23,23,30,"03f83c0ffc7e1ffffe3ffffe7ffffe7f83fe7f01fefe00fefe00fefe00fefe00fefe00fefe00fefe00fe7f01fe7f83fe7ffffe3ffffe1ffefe0ffcfe03f0fe0000fe0000fe1001fc3e03fc7ffff87ffff83ffff01fffc003fe00"],"h":[26,3,14,21,31,"780000fc0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe3f00fe7fc0ffffe0fffff0fffff0ff87f8ff03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fc01f87800f0"],"i":[12,2,12,8,33,"3c7effffff7e3c00000000387cfefefefefefefefefefefefefefefefefefe7c3c"],"j":[12,-3,12,13,41,"01e003f007f807f807f803f001e0000000000000000001e003f007f007f007f007f007f007f007f007f007f007f007f007f007f007f007f007f007f007f007f007f007f007f00ff07fe0ffe0ffc0ff807e00"],"k":[25,3,14,21,31,"780000fc0000fe0000fe0000fe0000fe0000fe0000fe0000fe0000fe01e0fe03f0fe07f0fe0ff0fe1fe0fe3fc0fe7f80feff00fffe00fffe00fffc00fffc00fffe00feff00fe7f80fe3fc0fe1fe0fe1ff0fe0ff0fe07f8fc03f07800f0"],"l":[16,3,14,12,31,"780fc0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0fe0ff07ff7ff3ff1ff07e"],"m":[39,3,23,33,22,"783f01f80fc7f87fe0ffffcfff0ffffffff0ffffffff8ff8ffc7f8ff07f83f8fe07f01f8fe07f01f8fe07f01f8fe07f01f8fe07f01f8fe07f01f8fe07f01f8fe07f01f8fe07f01f8fe07f01f8fe07f01f8fe07f01f8fe07f01f8fc03f01f87801e00f0"],"n":[26,3,23,21,22,"781f80fc7fc0ffffe0fffff0fffff0ff87f8ff03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fc01f87800f0"],"o":[26,1,23,23,22,"00fe0007ffc00fffe01ffff03ffff87f83fc7f01fcfe00fefe00fefe00fefe00fefe00fefe00fefe00fefe00fc7f01fc7f83fc3ffff81ffff00fffe007ffc000fe00"],"p":[27,3,23,23,30,"783f00fc7fc0fffff0fffff8fffff8ff87fcff01fcfe01fcfe00fcfe00fefe00fefe00fefe00fefe00fcfe01fcff01fcff87fcfffff8fffff8fffff0fe7fc0fe3f00fe0000fe0000fe0000fe0000fe0000fe0000fc0000780000"],"q":[26,1,23,23,30,"03f0780ffcfc1ffefe3ffffe3ffffe7f87fe7f01fefe01fefe00fefe00fefe00fefe00fefe00fefe00fefe01fe7f01fe7f87fe3ffffe3ffffe1ffefe0ffcfe03f0fe0000fe0000fe0000fe0000fe0000fe0000fe0000fc000078"],"r":[19,3,23,15,22,"783efcfefdfefffefffefff8ff80ff00fe00fe00fe00fe00fe00fe00fe00fe00fe00fe00fe00fe00fc007800"],"s":[21,2,23,18,22,"03fc01fff03fff87fffcffffcfe078fc000fc000fe0007fe007ffe01fff003ff8001fc000fc400fcf81fcffffcffff8ffff07ffe00ff80"],"t":[18,0,16,18,29,"03c0007c000fe000fe000fe000fe000fe007fff8ffffcffffcffffc7fff80fe000fe000fe000fe000fe000fe000fe000fe000fe000fe0007f0007f0007ffc03ffc03ffc00ffc003f8"],"u":[26,2,23,21,22,"7800f0fc01f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe03f8fe07f8ff0ff87ffff87ffff83ffff81ff9f807e0f0"],"v":[24,1,23,22,22,"780078fc00f8fc00fcfe01fcfe01f87f03f87f03f03f03f03f87e01f87e01fcfc01fcfc00fdfc00fff8007ff8007ff0003ff0003fe0001fe0001fc0000fc00007800"],"w":[38,1,23,36,22,"7800f001efc00f803ffc01f803ffe01f807f7e03fc07e7f03fc07e7f03fe0fc3f07fe0fc3f87fe0fc1f8fff1f81f8fff1f81fcf9f3f00fdf9fbf00fff1fff007ff0ffe007ff0ffe003fe07fc003fe07fc003fc07fc001fc03f8001f803f8000f000e00"],"x":[25,2,23,21,22,"7801e0fc03f0fe07f0ff0ff07f9fe03f9fc01fff801fff800fff0007fe0003fc0003fe0007ff000fff001fff803fffc03f9fe07f0ff0fe07f8fe03f8fc01f87800f0"],"y":[23,1,23,22,30,"780078fc00f8fc00fcfe01fcfe01f87f03f87f03f03f03f03f87e01f87e01fcfe01fcfc00fcfc00fff8007ff8007ff0003ff0003fe0003fe0001fe0001fc0001fc0001f80003f80003f00007f00007e00007e00007c000038000"],"z":[22,2,23,19,22,"7fff8ffffcffffcffffc7fffc003f8007f0007e000fc001fc003f8007f0007e000fc001f8003f8007f0007fffcffffeffffeffffe7fffc"],"{":[19,1,14,17,39,"00ff001ff803ff807ff807ff007f0007f0007f0007f0007f0007f0007f0007f0007f0007f0007f000fe007fe00ffc00ff800ffc007fe000fe0007f0007f0007f0007f0007f0007f0007f0007f0007f0007f0007f0007ff007ff803ff801ff800ff0"],"|":[13,3,14,7,39,"78fcfefefefefefefefefefefefefefefefefefefefefefefefefefefefefefefefefefefefc78"],"}":[19,1,14,16,39,"7f00ffc0ffe0ffe07ff007f007f007f007f007f007f007f007f007f007f007f007f803ff01ff00ff01ff03ff07f807f007f007f007f007f007f007f007f007f007f007f07ff0ffe0ffe0ffc07f80"],"~":[26,3,29,21,7,"1f00003fc0707ff8f8fffff0f0fff0e03fe0000f80"]}}};
// Drawkit: smooth-looking shapes and text made only of opaque, whole-pixel rows.
// Every edge is computed with exact integer or IEEE arithmetic (Math.sqrt is correctly rounded),
// so every machine draws the same pixels. Copied into each game by tools/drawkit/sync.py.
// Needs a 2D context `g` in scope.
const rect = (x, y, w, h, c) => { if (w > 0 && h > 0) { g.fillStyle = c; g.fillRect(x, y, w, h); } };
const hex2 = (v) => (v < 16 ? "0" : "") + v.toString(16);
const rgbOf = (c) => [parseInt(c.slice(1, 3), 16), parseInt(c.slice(3, 5), 16), parseInt(c.slice(5, 7), 16)];
// Mix two #rrggbb colours, t in [0, 1].
function mix(a, b, t) {
  const p = rgbOf(a), q = rgbOf(b);
  return "#" + [0, 1, 2].map((i) => hex2(Math.round(p[i] + (q[i] - p[i]) * t))).join("");
}
// A rectangle with corners of radius r.
function rrect(x, y, w, h, r, c) {
  r = Math.min(r, w >> 1, h >> 1);
  g.fillStyle = c;
  for (let j = 0; j < h; j++) {
    let inset = 0;
    if (j < r || j >= h - r) {
      const d = j < r ? r - j - 0.5 : j - (h - r) + 0.5;
      inset = r - Math.floor(Math.sqrt(r * r - d * d) + 0.5);
    }
    if (w - 2 * inset > 0) g.fillRect(x + inset, y + j, w - 2 * inset, 1);
  }
}
// An ellipse centred on (cx, cy); disc() is the circular case.
function ellipse(cx, cy, rx, ry, c) {
  g.fillStyle = c;
  for (let j = -ry; j < ry; j++) {
    const d = (j + 0.5) / ry, hw = Math.floor(rx * Math.sqrt(Math.max(0, 1 - d * d)) + 0.5);
    if (hw > 0) g.fillRect(cx - hw, cy + j, 2 * hw, 1);
  }
}
const disc = (cx, cy, r, c) => ellipse(cx, cy, r, r, c);
// A filled polygon, [[x, y], ...], sampled at pixel centres.
function poly(pts, c) {
  // Edges sorted by their top, so each row only looks at the edges that cross it. The crossing is
  // computed from each edge's own endpoints in polygon order, exactly as a full scan would.
  const n = pts.length, edges = [];
  let y0 = Infinity, y1 = -Infinity;
  for (let i = 0; i < n; i++) {
    const [ax, ay] = pts[i], [bx, by] = pts[(i + 1) % n];
    y0 = Math.min(y0, ay); y1 = Math.max(y1, ay);
    if (ay !== by) edges.push({ ax, ay, bx, by, lo: Math.min(ay, by), hi: Math.max(ay, by) });
  }
  edges.sort((p, q) => p.lo - q.lo);
  g.fillStyle = c;
  // The active edges are kept in place, in the order a filter would leave them, and two crossings, the usual
  // case, are put in order without a sort: the same crossings in the same order, with no new arrays a row.
  let next = 0, count = 0;
  const active = [], xs = [];
  for (let y = Math.floor(y0); y < Math.ceil(y1); y++) {
    const sy = y + 0.5;
    while (next < edges.length && edges[next].lo <= sy) active[count++] = edges[next++];
    let kept = 0;
    for (let k = 0; k < count; k++) if (active[k].hi > sy) active[kept++] = active[k];
    count = kept;
    xs.length = count;
    for (let k = 0; k < count; k++) { const e = active[k]; xs[k] = e.ax + (sy - e.ay) * (e.bx - e.ax) / (e.by - e.ay); }
    if (count === 2) { if (xs[1] < xs[0]) { const t = xs[0]; xs[0] = xs[1]; xs[1] = t; } }
    else xs.sort((a, b) => a - b);
    for (let k = 0; k + 1 < xs.length; k += 2) {
      const a = Math.round(xs[k]), b = Math.round(xs[k + 1]);
      if (b > a) g.fillRect(a, y, b - a, 1);
    }
  }
}
// A thick straight stroke from (x0, y0) to (x1, y1).
function line(x0, y0, x1, y1, w, c) {
  const dx = x1 - x0, dy = y1 - y0, len = Math.sqrt(dx * dx + dy * dy) || 1, nx = -dy / len * w / 2, ny = dx / len * w / 2;
  poly([[x0 + nx, y0 + ny], [x1 + nx, y1 + ny], [x1 - nx, y1 - ny], [x0 - nx, y0 - ny]], c);
}
// A vertical gradient in 2-pixel bands.
function vgrad(x, y, w, h, top, bottom) {
  for (let j = 0; j < h; j += 2) rect(x, y + j, w, Math.min(2, h - j), mix(top, bottom, h > 2 ? j / (h - 2) : 0));
}
// Text in baked Nunito ExtraBold; size is one of FONT's keys. y is the top of the line.
function textWidth(str, size) {
  const f = FONT[size];
  let w = 0;
  for (const ch of String(str)) w += (f.glyphs[ch] || f.glyphs[" "])[0];
  return w;
}
function text(str, x, y, size, color, align = "left") {
  const f = FONT[size];
  str = String(str);
  if (align === "center") x -= Math.floor(textWidth(str, size) / 2);
  else if (align === "right") x -= textWidth(str, size);
  g.fillStyle = color;
  for (const ch of str) {
    const [adv, ox, oy, w, h, bits] = f.glyphs[ch] || f.glyphs[" "];
    const digits = (w + 3) >> 2;
    for (let j = 0; j < h; j++) {
      const row = bits.slice(j * digits, (j + 1) * digits);
      let run = -1;
      for (let i = 0; i <= w; i++) {
        const on = i < w && (parseInt(row[i >> 2], 16) >> (3 - (i & 3))) & 1;
        if (on && run < 0) run = i;
        else if (!on && run >= 0) { g.fillRect(x + ox + run, y + oy + j, i - run, 1); run = -1; }
      }
    }
    x += adv;
  }
  return x;
}
// Text with a dark outline, for labels over busy scenery.
function textOutlined(str, x, y, size, color, outline, align = "left") {
  for (const [dx, dy] of [[-2, 0], [2, 0], [0, -2], [0, 2], [-1, -1], [1, -1], [-1, 1], [1, 1]]) text(str, x + dx, y + dy, size, outline, align);
  return text(str, x, y, size, color, align);
}
// ---- drawkit end ----
  // The solver reads the four tile corners (STONE, WARM, or lava) and the flat blue tunic, so those colours
  // stay exact and no scenery colour comes near them. Lava, rock and effects use reds, oranges and dark violets.
  const INK = "#1b1424", PAPER = "#fff4dd", PLAYER = "#3a6cff";
  const STONE = ["#7d8595", "#838a99"], WARM = "#94776c", WARM_FLASH = "#a8806e";
  const MARK = "#6c7282";                                        // a previewed tile: darker, strained stone
  const SINK = ["#7a6a70", "#6a6070", "#5a4f5c", "#4a3e48"];   // a falling slab, in the solver's lava colours
  const WAVE = [0, 4, 7, 9, 10, 9, 7, 4, 0, -4, -7, -9, -10, -9, -7, -4];
  const SPOKES = [[1, 0], [0.71, 0.71], [0, 1], [-0.71, 0.71], [-1, 0], [-0.71, -0.71], [0, -1], [0.71, -0.71]];
  const hash = (a, b) => (Math.imul(a + 1, 2654435761) ^ Math.imul(b + 7, 40503)) >>> 0;

  // How far a rounded rectangle's row j is inset from its sides, matching rrect().
  function inset(j, h, r) {
    if (j >= r && j < h - r) return 0;
    const d = j < r ? r - j - 0.5 : j - (h - r) + 0.5;
    return r - Math.floor(Math.sqrt(r * r - d * d) + 0.5);
  }
  // The outline of a rounded rectangle, t pixels thick, leaving its inside untouched.
  function outline(x, y, w, h, r, t, c) {
    r = Math.min(r, w >> 1, h >> 1);
    const wi = w - 2 * t, hi = h - 2 * t, ri = Math.min(Math.max(0, r - t), wi >> 1, hi >> 1);
    g.fillStyle = c;
    for (let j = 0; j < h; j++) {
      const a = inset(j, h, r), ji = j - t;
      if (ji < 0 || ji >= hi) { if (w - 2 * a > 0) g.fillRect(x + a, y + j, w - 2 * a, 1); continue; }
      const b = t + inset(ji, hi, ri);
      if (b > a) { g.fillRect(x + a, y + j, b - a, 1); g.fillRect(x + w - b, y + j, b - a, 1); }
    }
  }
  // A circular ring of outer radius r and thickness t.
  function ring(cx, cy, r, t, c) {
    const ri = r - t;
    g.fillStyle = c;
    for (let j = -r; j < r; j++) {
      const d = (j + 0.5) / r, hw = Math.floor(r * Math.sqrt(Math.max(0, 1 - d * d)) + 0.5);
      let hi = 0;
      if (ri > 0 && Math.abs(j + 0.5) < ri) { const e = (j + 0.5) / ri; hi = Math.floor(ri * Math.sqrt(1 - e * e) + 0.5); }
      if (hw > hi) { g.fillRect(cx - hw, cy + j, hw - hi, 1); g.fillRect(cx + hi, cy + j, hw - hi, 1); }
    }
  }

  // ---------- the chamber: flowing lava, basalt outcrops and embers ----------
  function lavaBand(b, frame, half, c) {
    const base = ((b * 151 + frame * 2) % 1080) - 160, left = [], right = [];
    for (let k = 0; k <= 22; k++) {
      const y = HUD + k * 32, x = base + (k * 32 >> 2) + WAVE[(k + b * 5 + (frame >> 2)) & 15];
      left.push([x - half, y]);
      right.unshift([x + half, y]);
    }
    poly(left.concat(right), c);
  }
  function chamber(frame) {
    frameWords.set(CHAMBER, HUD * SIZE);
    for (let b = 0; b < 7; b++) lavaBand(b, frame, 26, "#a62a0c");
    for (let b = 0; b < 7; b++) lavaBand(b, frame, 13, "#d9481a");
    for (let b = 0; b < 7; b++) lavaBand(b, frame, 4, "#ff9330");
    for (let k = 0; k < 26; k++) {
      const x = (hash(k, 1) % 820 + (frame >> 1) * (k % 2 ? 1 : -1) % 820 + 820) % 820 - 26;
      const y = HUD + 16 + hash(k, 2) % 660 + WAVE[(k + (frame >> 3)) & 15];
      ellipse(x, y, 12 + hash(k, 3) % 10, 4, "#f0661f");
      ellipse(x - 3, y - 1, 5 + hash(k, 4) % 4, 2, "#ffc85a");
    }
    // Basalt outcrops in the margins, with glowing seams.
    for (const [x, y, w, h, s] of [[0, 84, 46, 176, 1], [768, 76, 50, 168, -1], [0, 590, 44, 178, 1], [768, 600, 46, 168, -1]]) {
      const X = (dx) => x + s * dx;
      poly([[X(0), y], [X(w - 10), y + 14], [X(w), y + h * 0.45], [X(w - 6), y + h - 18], [X(w - 18), y + h], [X(0), y + h]], "#241a29");
      poly([[X(0), y], [X(w - 10), y + 14], [X(w - 13), y + 22], [X(0), y + 10]], "#3a2c3f");
      line(X(w - 12), y + 30, X(w - 22), y + h * 0.5, 2, "#d9481a");
      line(X(w - 22), y + h * 0.5, X(w - 14), y + h - 30, 2, "#d9481a");
    }
    // Embers rising past the board.
    for (let k = 0; k < 20; k++) {
      const x = k % 2 ? 724 + hash(k, 3) % 30 : 10 + hash(k, 4) % 34;
      const y = HUD + 680 - ((hash(k, 5) + frame * (1 + k % 3)) % 690);
      disc(x, y, 1 + k % 3, k % 3 ? "#ffc85a" : "#ff9330");
    }
    // A basalt ledge around the floor.
    outline(BX - 9, BY - 9, N * TILE + 18, N * TILE + 18, 14, 7, "#241a29");
    rect(BX - 2, BY - 9, N * TILE + 4, 2, "#3a2c3f");
  }

  // ---------- tiles ----------
  // A bevelled slab lit from the top left: thickness and shadow below, a light rim, a dark rim and a flat face.
  // The face is flat for at least 3 pixels around each sampled corner, (8, 8) to (59, 59) from (x, y).
  function slab(x, y, face, light, dark, side) {
    rrect(x + 4, y + 9, 68, 63, 10, "#2c0905");
    rrect(x, y + 5, 68, 66, 10, side);
    rrect(x, y, 68, 66, 10, dark);
    rrect(x, y, 66, 63, 10, light);
    rrect(x + 3, y + 3, 62, 60, 7, face);
  }
  function tile(game, i, marked) {
    const r = Math.floor(i / N), c = i % N, s = game.state[i], tm = game.timer[i];
    const x = BX + c * TILE + 2, y = BY + r * TILE + 2;
    if (s === GONE) {
      // A hole: a dark crust edge and a hot glowing rim. Before it rises the rim cools and pulses dark.
      ellipse(x + 34, y + 33, 22, 19, "#c2370f");
      ellipse(x + 34, y + 34, 14, 11, "#e65a1c");
      const drift = (game.frame + hash(i, 1)) % 40;
      ellipse(x + 18 + drift, y + 24 + (hash(i, 2) % 18), 6, 2, "#ffc85a");
      outline(x, y, 68, 66, 10, 3, "#3a1a14");
      outline(x + 3, y + 3, 62, 60, 7, 2, tm < 24 && tm % 6 < 3 ? "#3a1a14" : "#ff9a2e");
      return;
    }
    if (s === FALLING || s === RISING) {
      const k = s === FALLING ? FALL - tm + 1 : tm, d = k * 4, w = 68 - d * 2;
      if (s === FALLING) {
        // The slab shatters: four pieces drift apart, sink and darken while lava wells up between them.
        outline(x, y, 68, 66, 10, 3, "#3a1a14");
        ring(x + 34, y + 33, 34 - k, 2, "#ffc85a");
        const size = 30 - 3 * k, col = SINK[Math.min(3, k >> 1)];
        if (size > 2) {
          for (const [qx, qy] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) {
            const cx = x + 34 + qx * (16 + (k >> 1)), cy = y + 33 + qy * (15 + (k >> 1)) + 2 * k, h = size >> 1;
            rrect(cx - h - 1, cy - h - 1, size + 2, size + 4, 5, "#ff7a1c");
            rrect(cx - h, cy - h + 2, size, size, 4, "#3a2e36");
            rrect(cx - h, cy - h, size, size, 4, col);
          }
        }
        for (let j = 0; j < 5; j++) disc(x + 14 + j * 10, y + 30 - ((k * (j % 3 + 2)) % 16), 2, "#ffc85a");
      } else if (w > 0) {
        // A rising slab still glows at its edges as it cools.
        rrect(x + d - 2, y + d - 2, w + 4, w + 4, 8, "#ff7a1c");
        rrect(x + d, y + d, w, w, 6, STONE[(r + c) % 2]);
        if (w > 12) line(x + d + 6, y + d + 2, x + d + w - 6, y + d + 2, 2, "#aab2c2");
      }
      return;
    }
    if (s === SOLID && marked) {
      const q = Math.max(0, Math.min(1, 1 - (marked - game.frame) / PREVIEW));
      blit(MARKED_SLAB, x, y);
      crackLines(x, y, i, 8 + Math.round(8 * q), 2, "#2a2630", null, false);
      rrect(x + 22, y + 54, 24, 3, 1, "#414554");
      rect(x + 22, y + 54, Math.max(1, Math.ceil(24 * (1 - q))), 3, "#b9bec8");
      return;
    }
    if (s === SOLID) {
      blit(SOLID_SLABS[(r + c) % 2], x, y);
      return;
    }
    // Orange means imminent collapse, with a bright branching crack and a one-second fuse.
    const face = tm <= 8 && tm % 4 < 2 ? WARM_FLASH : WARM;
    const prog = (WARN - tm) / WARN;
    blit(face === WARM ? CRACKED_SLAB : FLASHING_SLAB, x, y);
    crackLines(x, y, i, 17 + Math.round(8 * prog), 5, "#43281f", null, false);
    crackLines(x, y, i, 17 + Math.round(8 * prog), 3, "#ff8a1e", tm <= 8 ? "#fff4b0" : "#ffd84a", false);
    rrect(x + 21, y + 55, 26, 4, 2, "#5a2f1e");
    rect(x + 21, y + 55, Math.max(1, Math.ceil(26 * tm / WARN)), 4, "#ffd84a");
  }

  // A solid slab looks the same every frame, so each of its two stones is drawn once, before the first frame, and
  // copied row by row after that: exactly the pixels slab() draws, leaving the scenery showing at its rounded corners.
  // It is drawn twice, over two backgrounds no drawing makes (alpha 0), and a pixel it covers is the same in both.
  function sprite(size, paint) {
    const runs = [], copies = [0x00000000, 0x00ffffff].map((background) => {
      for (let j = 0; j < size; j++) frameWords.fill(background, j * SIZE, j * SIZE + size);
      paint();
      const copy = new Uint32Array(size * size);
      for (let j = 0; j < size; j++) copy.set(frameWords.subarray(j * SIZE, j * SIZE + size), j * size);
      return copy;
    });
    const [pixels, other] = copies;
    for (let j = 0; j < size; j++) {
      for (let i = 0; i < size; i++) {
        if (pixels[j * size + i] !== other[j * size + i]) continue;
        let end = i;
        while (end < size && pixels[j * size + end] === other[j * size + end]) end++;
        runs.push(j, i, end);
        i = end;
      }
    }
    return { size, pixels, runs };
  }
  function blit({ size, pixels, runs }, x, y) {
    for (let k = 0; k < runs.length; k += 3) {
      const j = runs[k], a = runs[k + 1], b = runs[k + 2];
      frameWords.set(pixels.subarray(j * size + a, j * size + b), (y + j) * SIZE + x + a);
    }
  }
  const SOLID_SLABS = STONE.map((face) => sprite(TILE, () => slab(0, 0, face, "#aab2c2", "#565d6d", "#353845")));
  const MARKED_SLAB = sprite(TILE, () => slab(0, 0, MARK, "#9aa1ae", "#4a505e", "#30343f"));
  const [CRACKED_SLAB, FLASHING_SLAB] = [WARM, WARM_FLASH].map((face) => sprite(TILE, () => slab(0, 0, face, "#c4a294", "#674940", "#44302b")));
  // The chamber's gradient, under everything below the HUD, never changes either: drawn once, then copied whole.
  const CHAMBER = (() => {
    vgrad(0, HUD, SIZE, SIZE - HUD, "#4e0d05", "#8a1f0a");
    return frameWords.slice(HUD * SIZE);
  })();

  // ---------- the miner ----------
  // Round head, headlamp helmet, a flat blue tunic centred where the solver looks for it, and eyes that look
  // the way it walks. It blinks now and then and looks worried when its tile cracks.
  function miner(x, y, frame, moving, face, mood) {
    const step = moving ? (frame % 4 < 2 ? 3 : -3) : 0, bob = moving && frame % 4 < 2 ? -1 : 0, falling = mood === "fall";
    if (!falling) ellipse(x + 36, y + 61, 18, 5, "#26202b");
    line(x + 30, y + 46, x + 28 + step, y + 56, 7, "#33304a");
    line(x + 42, y + 46, x + 44 - step, y + 56, 7, "#33304a");
    rrect(x + 19 + step, y + 54, 16, 7, 3, "#3b2a22");
    rrect(x + 38 - step, y + 54, 16, 7, 3, "#3b2a22");
    const arm = falling ? -14 : moving ? -step : 0;
    line(x + 21, y + 34 + bob, x + 16, y + 44 + arm + bob, 6, "#f4c393");
    line(x + 51, y + 34 + bob, x + 56, y + 44 + arm + bob, 6, "#f4c393");
    ellipse(x + 36, y + 39 + bob, 16, 10, falling ? "#303e78" : PLAYER);
    line(x + 30, y + 31 + bob, x + 30, y + 38 + bob, 3, falling ? "#26305e" : "#2848b8");
    line(x + 42, y + 31 + bob, x + 42, y + 38 + bob, 3, falling ? "#26305e" : "#2848b8");
    rrect(x + 22, y + 43 + bob, 28, 3, 1, "#2a2236");
    rect(x + 34, y + 43 + bob, 4, 3, "#e9b84a");
    // Head and face.
    const hy = y + 21 + bob, look = face < 0 ? -1 : 1;
    disc(x + 36, hy, 14, "#f6c595");
    disc(x + 27, hy + 5, 3, "#f29a8a"); disc(x + 45, hy + 5, 3, "#f29a8a");
    if (frame % 72 < 3 && !falling && mood !== "worried") {
      rect(x + 29, hy + 1, 6, 2, INK); rect(x + 38, hy + 1, 6, 2, INK);
    } else {
      disc(x + 32, hy + 1, 4, "#ffffff"); disc(x + 41, hy + 1, 4, "#ffffff");
      disc(x + 32 + look, hy + 1 + (falling ? -1 : 0), 2, INK); disc(x + 41 + look, hy + 1 + (falling ? -1 : 0), 2, INK);
    }
    if (mood === "worried" || falling) {
      line(x + 28, hy - 6, x + 34, hy - 4, 2, "#8a5236"); line(x + 38, hy - 4, x + 44, hy - 6, 2, "#8a5236");
      ellipse(x + 36, hy + 8, 3, falling ? 4 : 3, "#8a3a2a");
    } else {
      poly([[x + 32, hy + 6], [x + 41, hy + 6], [x + 39, hy + 9], [x + 36, hy + 10], [x + 34, hy + 9]], "#8a3a2a");
    }
    // Helmet with a headlamp on the side it faces.
    ellipse(x + 36, hy - 9, 16, 10, "#ffc93c");
    ellipse(x + 31, hy - 13, 6, 3, "#ffe38a");
    rrect(x + 18, hy - 7, 36, 5, 2, "#d8941f");
    const lx = x + (face < 0 ? 24 : 48);
    disc(lx, hy - 9, 6, "#7a5726");
    disc(lx, hy - 9, 4, "#fff4b0");
  }
  // The crack network of tile i: six jagged branches from the centre, reaching `reach` pixels (at most 26,
  // so they stay clear of the sampled corners). The same branches grow while a tile is marked and after it
  // cracks, so the dark hairline becomes a bright orange fissure.
  function crackLines(x, y, i, reach, width, ink, glow, forks) {
    const cx = x + 34, cy = y + 33;
    for (let b = 0; b < 6; b++) {
      const [ux, uy] = SPOKES[(b * 3 + hash(i, 2)) % 8];
      if (reach < 6 && b > 2) break;
      let px = cx, py = cy;
      for (let seg = 1; seg <= 3; seg++) {
        const len = Math.round(reach * seg / 3), jx = (hash(i, b * 3 + seg) % 7) - 3, jy = (hash(i, b * 3 + seg + 40) % 7) - 3;
        const f = Math.min(1, reach / 12);
        const nx = cx + Math.round(ux * len + (seg < 3 ? jx * f : 0)), ny = cy + Math.round(uy * len + (seg < 3 ? jy * f : 0));
        line(px, py, nx, ny, seg === 1 ? width : Math.max(1, width - 1), ink);
        if (glow) line(px, py, nx, ny, 1, glow);
        if (seg === 2 && forks) {
          const fx = nx + Math.round(uy * 7) + Math.round(ux * 4), fy = ny - Math.round(ux * 7) + Math.round(uy * 4);
          line(nx, ny, fx, fy, 1, ink);
        }
        px = nx; py = ny;
      }
    }
  }

  function draw(game) {
    const f = game.frame;
    chamber(f);
    const marks = new Array(N * N).fill(0);
    for (const pat of game.pending) for (const i of pat.tiles) if (!marks[i] || pat.at < marks[i]) marks[i] = pat.at;
    for (let i = 0; i < N * N; i++) tile(game, i, marks[i]);
    const p = game.p;
    if (!game.dead) {
      const k = p.move / p.len;
      const x = BX + Math.round((p.c - (p.c - p.fc) * k) * TILE), y = BY + Math.round((p.r - (p.r - p.fr) * k) * TILE);
      const cracked = (game.state[p.r * N + p.c] === CRACK || marks[p.r * N + p.c]) && !p.move;
      // A thin golden ring shows the safe moment after a respawn.
      if (f < game.protect.until && !p.move) ring(x + 36, y + 37, 31, 2, "#ffd84a");
      miner(x, y, f, p.move, p.face, cracked ? "worried" : "");
      if (cracked) {
        disc(x + 36, y - 6, 10, "#ffcf56");
        text("!", x + 36, y - 15, 18, INK, "center");
      }
    } else if (game.dead > DEAD - 16) {
      // The miner sinks into a lava pool that welled up where its tile was.
      const k = DEAD - game.dead, x = BX + p.c * TILE, y = BY + p.r * TILE;
      g.save(); g.beginPath(); g.rect(x, y - 24, TILE, 78); g.clip();
      miner(x, y + k * 2, f, true, p.face, "fall");
      g.restore();
      rrect(x + 4, y + 50, 64, 20, 9, "#e0501a");
      ellipse(x + 36, y + 54, 26, 4, "#ff9a2e");
      for (let j = 0; j < 6; j++) disc(x + 10 + j * 10, y + 46 - ((k * (j % 3 + 2)) % 18), 2 + j % 2, "#ffc85a");
    }
    // A survival goal and controls are always on canvas.
    vgrad(0, 0, SIZE, HUD, "#1b1424", "#2a1e33");
    text("STAY ON STONE", 20, 7, 24, PAPER);
    text("ARROWS / WASD move", 20, 38, 14, "#d2c6d9");
    rrect(596, 12, 152, 48, 24, "#ffcf56");
    const secs = Math.ceil(Math.max(0, MAX_FRAMES - f) / FPS);
    const end = text(String(secs), 652, 13, 32, INK, "center");
    text("s", end + 4, 25, 18, "#5a3a20");
    rect(0, HUD - 4, SIZE, 4, "#120d19");
    rect(0, HUD - 4, Math.floor(SIZE * Math.min(f, MAX_FRAMES) / MAX_FRAMES), 4, "#ff8a1e");
    // The waves: survived, being played, and still to come.
    for (let w = 0; w < PLAN.length; w++) {
      const x = 400 + 36 * w;
      disc(x, 36, 12, w < game.wave ? "#ffcf56" : "#120d19");
      if (w === game.wave && !game.done) ring(x, 36, 12, 3, "#ffcf56");
    }
    rect(0, 746, SIZE, 22, INK);
    rrect(36, 751, 15, 12, 3, STONE[0]);
    text("Grey: safe", 60, 748, 14, PAPER);
    rrect(222, 751, 15, 12, 3, MARK);
    text("Dark: cracks in 2s", 246, 748, 14, PAPER);
    rrect(462, 751, 15, 12, 3, WARM);
    line(467, 755, 474, 760, 2, "#ffcf56");
    text("Orange: falls in 1s", 486, 748, 14, "#ffd38a");
    if (game.done) {
      rrect(160, 312, 460, 150, 26, "#0c0810");
      rrect(154, 302, 460, 150, 26, INK);
      rrect(174, 320, 420, 4, 2, "#ffcf56");
      text(game.wave === PLAN.length ? "All waves survived" : "Time's up", 384, 338, 32, PAPER, "center");
      text("Waves " + game.wave + " of " + PLAN.length, 384, 394, 24, "#e7c4a5", "center");
    }
  }

  // ---------- the step-mode contract ----------
  // The RGB bytes of a rectangle of the frame, read a whole pixel word at a time.
  const rgbBytes = (x0, y0, w, h) => {
    const rgb = new Uint8Array(w * h * 3);
    for (let y = 0, j = 0; y < h; y++) {
      for (let i = (y0 + y) * SIZE + x0, end = i + w; i < end; i++, j += 3) {
        const v = frameWords[i];
        rgb[j] = v & 0xff; rgb[j + 1] = (v >>> 8) & 0xff; rgb[j + 2] = (v >>> 16) & 0xff;
      }
    }
    return rgb;
  };
  const base64 = (bytes) => {
    if (bytes.toBase64) return bytes.toBase64();
    let s = "";
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(s);
  };
  // The rectangle that changed since the last call, relative to a copy of the frame it kept, or null.
  const delta = (raw) => {
    let x0 = 0, y0 = 0, x1 = SIZE - 1, y1 = SIZE - 1;
    if (previous) {
      x0 = SIZE; y0 = SIZE; x1 = -1; y1 = -1;
      for (let y = 0; y < SIZE; y++) {
        const row = y * SIZE, end = row + SIZE;
        let i = row;
        while (i < end && frameWords[i] === previous[i]) i++;
        if (i === end) continue;
        let k = end - 1;
        while (frameWords[k] === previous[k]) k--;
        if (i - row < x0) x0 = i - row;
        if (k - row > x1) x1 = k - row;
        if (y0 === SIZE) y0 = y;
        y1 = y;
      }
    } else previous = new Uint32Array(SIZE * SIZE);
    previous.set(frameWords);
    if (x1 < 0) return null;
    const w = x1 - x0 + 1, h = y1 - y0 + 1, rgb = rgbBytes(x0, y0, w, h);
    return { x: x0, y: y0, w, h, rgb: raw ? rgb : base64(rgb) };
  };
  const game = new SinkingFloor();
  let previous = null, changed = true;
  const env = {
    fps: FPS,
    size: SIZE,
    reset(seed = 0) { game.reset(seed); previous = null; changed = true; draw(game); present(); return this.state(); },
    step(action) {
      if (game.done) { changed = false; return this.state(); }
      game.step(action); changed = true; draw(game); present();
      return this.state();
    },
    state() { return { frame: game.frame, score: game.score, done: game.done, changed, milestones: { ...game.milestones } }; },
    frameRGB() { return base64(rgbBytes(0, 0, SIZE, SIZE)); },
    frameDelta() { return delta(false); },
    frameDeltaBytes() { return delta(true); },
  };

  const params = pageParams;
  if (params.get("mode") === "step") {
    if (params.get("debug")) window.sinking = { game, draw };  // lets tests read the rules' state and set up a scene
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
    player.src = "../player.js";
    document.body.append(player);
    return;
  }

  // Opened as a local file: play directly with a 24 fps clock, for development.
  const empty = () => ({ mouse: null, mouse_down: [], mouse_up: [], keys_down: [], keys_up: [] });
  let pending = empty(), started = false, seed = Number(params.get("seed") || 0);
  window.addEventListener("keydown", (e) => {
    if (e.key.startsWith("Arrow")) e.preventDefault();
    if (e.repeat) return;
    if (!started || game.done) { if (e.key === "Enter") { started = true; env.reset(seed++); pending = empty(); } return; }
    pending.keys_down.push(e.key);
  });
  window.addEventListener("keyup", (e) => { if (started) pending.keys_up.push(e.key); });
  env.reset(seed);
  rect(164, 300, 440, 120, INK);
  text("SINKING FLOOR", 384, 322, 32, PAPER, "center");
  text("PRESS ENTER TO START", 384, 376, 18, "#d6cfdc", "center");
  present();
  setInterval(() => { if (started && !game.done) env.step(pending); pending = empty(); }, 1000 / FPS);
})();
