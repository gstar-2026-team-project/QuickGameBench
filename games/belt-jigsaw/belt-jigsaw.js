// Belt Jigsaw on the realtime interface: a seeded jigsaw on a 768x768 canvas that advances one frame every 1/24 s.
//
// A picture drawn from the seed is cut into nine 128-pixel pieces, three by three. The picture is shown at half size
// on the right, and its pieces ride a conveyor belt along the bottom: they come out of a feeder at the right end, a
// piece the feeder holds picked at random each time, and the belt carries them left in spells, each spell easing to a
// speed drawn from 2 to 10 pixels a step for 1 to 2.5 s, or stopping for 0.5 to 1 s, so it runs, slows, stops and
// speeds up. A piece that reaches the left end drops into a return pipe and back into the feeder, so every piece comes
// round again. Clicking a piece on the belt selects it, outlined, with a bar under it that runs out in 1.5 s, when it
// is let go.
// Clicking an empty place in the frame on the left while it is selected puts it there. A piece in its own place locks
// in. A piece put anywhere else goes back to the feeder and knocks the piece placed last out of the frame, back to the
// feeder with it. Clicking another piece selects it instead, clicking the selected one again lets it go, and a selected
// piece that drops off the end is let go. The score is the pieces in the frame, and the episode ends after 60 s, or
// once every piece is placed. Everything is whole frames and fixed arithmetic, so every machine computes the same run.
//
// Input is one action per frame, the same shape as framework.Action:
//   { mouse: [x, y] | null, mouse_down: [...], mouse_up: [...], keys_down: [...], keys_up: [...] }
// A left click selects or places a piece. No key does anything.
//
// Two ways to run:
//   index.html?mode=step    a driver calls window.realtimeEnv.reset(seed) and .step(action)
//   index.html              a person plays; from a web server the player (../player.js) takes over the page,
//                           and streams the frames from a server or runs the game in the browser; opened
//                           as a file it runs here directly with its own 24 fps clock
(() => {
  "use strict";
  const SIZE = 768, FPS = 24, MAX_FRAMES = 60 * FPS;
  const PIECES = 9, PIECE = 128, PICTURE = 3 * PIECE;
  // The frame on the left, the half-size picture on the right and the belt along the bottom.
  const FRAME_X = 40, FRAME_Y = 88, REF_X = 520, REF_Y = 88, TILE = PIECE / 2;
  // The belt runs from its left end to the feeder's mouth, where pieces come out, at least GAP apart.
  const BELT_Y = 568, BELT_X0 = 48, FEED_X = 696, BELT_X1 = 724, GAP = 160, FIRST_X = 80;
  // The belt runs in spells: each spell it eases, 1 pixel a step each step, to a speed drawn from SPEEDS (pixels a
  // step) and holds it for a number of steps drawn between its bounds. A stop is short.
  const SPEEDS = [0, 2, 4, 6, 8, 10], RUN_STEPS = [24, 60], STOP_STEPS = [12, 24];
  // A selected piece is let go after LAPSE steps unless it is put in the frame.
  const LAPSE = 36;
  const MILESTONES = ["first_select", "first_correct", "five_correct", "all_nine"];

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

  // What the picture holds, drawn from the seed: a time of day, a horizon with hills and a river, and nine objects, one
  // centred in each piece, three in the sky, three on the horizon and three on the ground, all different.
  const SKY = ["sun", "cloud", "birds", "balloon", "kite"];
  const HORIZON = ["house", "pines", "tree", "windmill", "barn", "tent"];
  const GROUND = ["flowers", "rocks", "fence", "pond", "mushroom", "hay"];
  function planPicture(random) {
    const pick = (n) => Math.floor(random() * n);
    const deal = (pool) => {
      const p = pool.slice();
      for (let i = p.length - 1; i > 0; i--) { const j = pick(i + 1); [p[i], p[j]] = [p[j], p[i]]; }
      return p.slice(0, 3);
    };
    const time = pick(3);                                // day, dusk or night
    const horizon = 168 + 4 * pick(9);                   // inside the middle row
    const hills = Array.from({ length: 3 }, (_, i) => ({ x: 64 + 128 * i + pick(65) - 32, rx: 90 + pick(50), ry: 34 + pick(24) }));
    const river = [24 + pick(48), 120 + pick(144), 96 + pick(192)];  // its x at the horizon, the middle and the bottom
    // In each column the sky's object and the horizon's lean to opposite sides, so the tall ones rarely meet.
    const sides = [0, 1, 2].map(() => (pick(2) ? 1 : -1));
    const objects = [];
    [deal(SKY), deal(HORIZON), deal(GROUND)].forEach((row, r) => row.forEach((kind, c) => {
      const x = 64 + 128 * c + (r === 0 ? sides[c] * (18 + pick(13)) : r === 1 ? -sides[c] * (14 + pick(9)) : pick(25) - 12);
      const y = r === 0 ? 44 + pick(17) : r === 1 ? horizon : 316 + pick(25) - 12;
      objects.push({ kind, x, y });
    }));
    const stars = Array.from({ length: 14 }, () => [8 + pick(368), 6 + pick(140)]);
    return { time, horizon, hills, river, objects, stars };
  }

  // ---------- the rules ----------
  class BeltJigsaw {
    reset(seed) {
      const random = mulberry32(seed);
      this.picture = planPicture(random);
      // The pieces in a seeded order: the first four on the belt, the rest queued in the feeder. A piece's number is its
      // place in the picture, row by row.
      const order = Array.from({ length: PIECES }, (_, i) => i);
      for (let i = PIECES - 1; i > 0; i--) { const j = Math.floor(random() * (i + 1)); [order[i], order[j]] = [order[j], order[i]]; }
      this.belt = [];                                    // { piece, x }, x the piece's left edge, left to right
      this.queue = [];                                   // the pieces in the feeder, next out first
      order.forEach((piece, i) => {
        const x = FIRST_X + GAP * i;
        if (x < FEED_X) this.belt.push({ piece, x }); else this.queue.push(piece);
      });
      this.travelled = 0;                                // how far the belt has run, for its treads
      // The belt's speed and the feeder's choices come from their own stream, so the picture stays the seed's.
      this.beltRandom = mulberry32((seed ^ 0x5bd1e995) >>> 0);
      this.speed = 0;                                    // pixels a step now
      this.target = 0;                                   // the speed it eases to this spell
      this.spell = 0;                                    // steps left in this spell
      this.selected = null;                              // the piece selected, if any
      this.selectedAt = 0;                               // the frame it was selected
      this.slots = Array(PIECES).fill("empty");          // "empty" or "placed", by the piece it is for
      this.flash = null;                                 // { slot, good, frame, out } after a placement
      this.order = [];                                   // the places filled, oldest first
      this.frame = 0;
      this.done = false;
      this.mouse = null;
      this.placed = 0;
      this.wrong = 0;
      this.selections = 0;
      this.recycled = 0;
      this.milestones = Object.fromEntries(MILESTONES.map((id) => [id, null]));
    }

    get rawScore() { return this.placed; }
    // The raw score: the pieces in the frame. performance.js turns it into a performance.
    get score() { return this.placed; }
    get gameplay() {
      return { placed: this.placed, wrong_placements: this.wrong, pieces_selected: this.selections, pieces_recycled: this.recycled, raw_score: this.rawScore };
    }

    reach(id) { if (this.milestones[id] === null) this.milestones[id] = this.frame; }

    // The pieces on the belt with any part in view, between its left end and the feeder's mouth.
    shown() { return this.belt.filter((b) => b.x + PIECE > BELT_X0 && b.x < FEED_X); }
    // The piece on the belt under a point, if one is in view there.
    pieceAt([x, y]) {
      if (y < BELT_Y || y >= BELT_Y + PIECE || x < BELT_X0 || x >= FEED_X) return null;
      const hit = this.belt.find((b) => x >= b.x && x < b.x + PIECE);
      return hit ? hit.piece : null;
    }
    remove(piece) { this.belt = this.belt.filter((b) => b.piece !== piece); }
    // One step of the belt: every piece moves left, a piece past the left end drops into the return pipe and joins the
    // back of the queue, and the feeder lets the next piece out once the last one is GAP from its mouth.
    run() {
      if (this.spell <= 0) {
        const r = this.beltRandom;
        this.target = SPEEDS[Math.floor(r() * SPEEDS.length)];
        const [lo, hi] = this.target ? RUN_STEPS : STOP_STEPS;
        this.spell = lo + Math.floor(r() * (hi - lo + 1));
      }
      this.spell--;
      this.speed += Math.sign(this.target - this.speed);
      this.travelled += this.speed;
      for (const b of this.belt) b.x -= this.speed;
      while (this.belt.length && this.belt[0].x + PIECE <= BELT_X0) {
        const { piece } = this.belt.shift();
        if (piece === this.selected) this.selected = null;
        this.queue.push(piece);
        this.recycled++;
      }
      const last = this.belt[this.belt.length - 1];
      if (this.queue.length && (!last || last.x + GAP <= FEED_X)) {
        // The feeder lets out any piece it holds, at random.
        const i = Math.floor(this.beltRandom() * this.queue.length);
        this.belt.push({ piece: this.queue.splice(i, 1)[0], x: FEED_X });
      }
    }
    slotAt([x, y]) {
      const c = Math.floor((x - FRAME_X) / PIECE), r = Math.floor((y - FRAME_Y) / PIECE);
      return c >= 0 && c < 3 && r >= 0 && r < 3 ? 3 * r + c : null;
    }

    click(at) {
      const hit = this.pieceAt(at);
      if (hit !== null) {
        if (hit === this.selected) { this.selected = null; return; }
        this.selected = hit;
        this.selectedAt = this.frame;
        this.selections++;
        this.reach("first_select");
        return;
      }
      const slot = this.slotAt(at);
      if (slot === null || this.selected === null || this.slots[slot] !== "empty") return;
      const piece = this.selected;
      this.selected = null;
      this.remove(piece);
      if (piece === slot) {
        this.slots[slot] = "placed";
        this.order.push(slot);
        this.placed++;
        this.flash = { slot, good: true, frame: this.frame };
        this.reach("first_correct");
        if (this.placed >= 5) this.reach("five_correct");
        if (this.placed === PIECES) this.reach("all_nine");
      } else {
        // A wrong piece goes back to the feeder and knocks the piece placed last out of the frame, back with it.
        this.queue.push(piece);
        this.wrong++;
        const out = this.order.length ? this.order.pop() : null;
        if (out !== null) { this.slots[out] = "empty"; this.placed--; this.queue.push(out); }
        this.flash = { slot, good: false, frame: this.frame, out };
      }
    }

    step(action) {
      if (this.done) return;
      this.frame++;
      if (action && action.mouse) this.mouse = action.mouse;
      if (this.selected !== null && this.frame - this.selectedAt >= LAPSE) this.selected = null;
      if (action && (action.mouse_down || []).includes("left") && this.mouse) this.click(this.mouse);
      this.run();
      if (this.frame >= MAX_FRAMES || this.slots.every((s) => s !== "empty")) this.done = true;
    }

    // The state, for checks only. Solvers get frames.
    snapshot() {
      return { frame: this.frame, done: this.done, score: this.score, belt: this.belt.map((b) => ({ ...b })),
        queue: this.queue.slice(), selected: this.selected, slots: this.slots.slice(), picture: this.picture };
    }
  }

  const canvas = document.querySelector("canvas");
  const screen = canvas.getContext("2d", { alpha: false });
  // The scene is drawn into a pixel buffer and shown once per frame. `g` stands in for the canvas context with just
  // the calls drawkit makes, and fills exactly the pixels the canvas would.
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

  // A dark workbench in a few colours, so the picture is what stands out: steel for the frame and the belt,
  // teal for a piece that fits and a muted red for one that does not.
  const BG = "#12161f", PANEL = "#0d1017", SLOT = "#1b212c", SLOT_EDGE = "#232a37", INK = "#e6e9ef", DIM = "#7f8a9c";
  const HOUSING = "#262e3d", HOUSING_EDGE = "#323c4f", RUBBER = "#171b24", TREAD = "#20262f", RAIL = "#3a4456", SHADOW = "#090b10";
  const GOOD = "#4f8f87", BAD = "#b0605a", GLOW = "#ffd25a", GLOW_OUT = "#9c7a2a";
  const DROP = "#07090d", PIPE = "#2b3444", PIPE_ARROW = "#56647a", FEEDER = "#2f394a", FEEDER_TOP = "#3b475b", CHEVRON = "#56647a", QUEUED = "#8a7a5a";

  // The times of day: sky top and bottom, hills, ground top and bottom, river, and the light and dark of the objects.
  const TIMES = [
    { sky: ["#5b95c9", "#b9d8ee"], hill: "#6f9a72", ground: ["#5f9450", "#3d6a36"], river: "#3f7fb5", ripple: "#8cc0e6", sun: "#ffd36b", cloud: "#f4f6fb" },
    { sky: ["#7a4f86", "#f0a46c"], hill: "#6b587e", ground: ["#6b7a45", "#3f4b2e"], river: "#9a6f9c", ripple: "#f0b98a", sun: "#ffb35c", cloud: "#f6d3c0" },
    { sky: ["#141d38", "#34477a"], hill: "#27344f", ground: ["#2f4d3b", "#1c3026"], river: "#2b4f7a", ripple: "#6f93c4", sun: "#efe8cc", cloud: "#59688d" },
  ];

  // One object, standing on or centred at (x, y), in shapes about 100 pixels across at most.
  function object(o, t) {
    const { x, y } = o;
    switch (o.kind) {
      case "sun":
        if (t === TIMES[2]) { disc(x, y, 26, t.sun); disc(x + 12, y - 8, 22, mix(t.sky[0], t.sky[1], y / 170)); break; }
        disc(x, y, 34, mix(t.sun, t.sky[1], 0.5)); disc(x, y, 26, t.sun); break;
      case "cloud":
        ellipse(x, y + 10, 46, 14, t.cloud); disc(x - 18, y + 2, 18, t.cloud); disc(x + 10, y - 6, 24, t.cloud); disc(x + 32, y + 6, 14, t.cloud); break;
      case "birds":
        for (const [dx, dy, s] of [[-26, 6, 12], [4, -10, 14], [28, 10, 10]]) {
          line(x + dx - s, y + dy - s / 2, x + dx, y + dy, 4, "#20242c"); line(x + dx, y + dy, x + dx + s, y + dy - s / 2, 4, "#20242c");
        }
        break;
      case "balloon":
        line(x - 12, y + 18, x - 6, y + 38, 2, "#3b3226"); line(x + 12, y + 18, x + 6, y + 38, 2, "#3b3226");
        ellipse(x, y - 4, 26, 30, "#d65a4a"); ellipse(x, y - 4, 10, 30, "#f0d36b"); rect(x - 8, y + 36, 16, 12, "#8a5a32"); break;
      case "kite":
        line(x, y + 30, x - 20, y + 56, 2, "#e6e9ef"); line(x - 20, y + 56, x - 6, y + 70, 2, "#e6e9ef");
        poly([[x, y - 34], [x + 24, y], [x, y + 30], [x - 24, y]], "#3fb0a0"); poly([[x, y - 34], [x + 24, y], [x, y]], "#f2c14e");
        poly([[x, y], [x - 24, y], [x, y + 30]], "#f2c14e"); break;
      case "house":
        rect(x - 30, y - 44, 60, 44, "#e4d2b0"); poly([[x - 38, y - 42], [x, y - 76], [x + 38, y - 42]], "#a4453a");
        rect(x - 8, y - 26, 16, 26, "#5a3a2a"); rect(x + 14, y - 34, 10, 10, "#7fb6d8"); rect(x - 26, y - 34, 10, 10, "#7fb6d8"); break;
      case "pines":
        for (const [dx, h] of [[-18, 80], [14, 64]]) {
          rect(x + dx - 4, y - 12, 8, 14, "#5a3a2a");
          poly([[x + dx, y - h], [x + dx + 20, y - 10], [x + dx - 20, y - 10]], "#1f5a3c");
          poly([[x + dx, y - h], [x + dx + 12, y - h / 2], [x + dx - 12, y - h / 2]], "#2c7350");
        }
        break;
      case "tree":
        rect(x - 6, y - 34, 12, 36, "#6a4430"); disc(x, y - 54, 30, "#3f8a3f"); disc(x - 12, y - 62, 14, "#5aa64f"); break;
      case "windmill":
        poly([[x - 14, y], [x + 14, y], [x + 8, y - 64], [x - 8, y - 64]], "#d9d2c4"); rect(x - 5, y - 18, 10, 18, "#5a3a2a");
        line(x - 34, y - 98, x + 34, y - 30, 6, "#8a7a66"); line(x + 34, y - 98, x - 34, y - 30, 6, "#8a7a66");
        disc(x, y - 64, 6, "#5a4a3a"); break;
      case "barn":
        rect(x - 36, y - 40, 72, 40, "#b5483b"); poly([[x - 40, y - 38], [x - 26, y - 62], [x + 26, y - 62], [x + 40, y - 38]], "#5c2f2a");
        rect(x - 12, y - 28, 24, 28, "#f0e6d0"); line(x - 12, y - 28, x + 12, y, 3, "#b5483b"); line(x + 12, y - 28, x - 12, y, 3, "#b5483b"); break;
      case "tent":
        poly([[x - 40, y], [x, y - 58], [x + 40, y]], "#e08a3c"); poly([[x - 10, y], [x, y - 30], [x + 10, y]], "#4a2c1c");
        line(x, y - 58, x + 10, y - 70, 3, "#4a2c1c"); break;
      case "flowers":
        for (const [dx, dy, c] of [[-28, 4, "#e85d75"], [-8, -10, "#f2c14e"], [12, 6, "#ffffff"], [30, -6, "#b86bd6"], [-18, 22, "#f2c14e"], [20, 24, "#e85d75"]]) {
          line(x + dx, y + dy, x + dx, y + dy + 18, 3, "#2f6a2c"); disc(x + dx, y + dy, 7, c); disc(x + dx, y + dy, 2, "#3a2a1a");
        }
        break;
      case "rocks":
        ellipse(x - 14, y + 8, 26, 18, "#7d8590"); ellipse(x + 20, y + 14, 18, 12, "#9aa1ab"); ellipse(x - 20, y + 2, 12, 8, "#a9b0b9"); break;
      case "fence":
        for (const dx of [-36, -12, 12, 36]) rect(x + dx - 4, y - 22, 8, 44, "#b08a5a");
        rect(x - 44, y - 12, 88, 6, "#c9a36e"); rect(x - 44, y + 6, 88, 6, "#c9a36e"); break;
      case "pond":
        ellipse(x, y, 44, 20, "#2f6f9f"); ellipse(x - 8, y - 4, 22, 6, "#6fb0d8"); ellipse(x + 26, y + 8, 6, 3, "#e6e9ef"); break;
      case "mushroom":
        rect(x - 8, y - 6, 16, 30, "#efe6d6"); ellipse(x, y - 8, 30, 20, "#c8403a"); rect(x - 30, y - 8, 60, 6, mix(t.ground[0], t.ground[1], 0.6));
        disc(x - 12, y - 16, 5, "#ffffff"); disc(x + 10, y - 20, 4, "#ffffff"); disc(x + 18, y - 10, 3, "#ffffff"); break;
      case "hay":
        ellipse(x, y + 4, 36, 26, "#d9b04a"); ellipse(x - 6, y - 2, 20, 12, "#efcd6a"); line(x - 30, y + 14, x + 30, y + 14, 3, "#a9832f"); break;
    }
  }

  // Draws the picture at the top left of the frame buffer, inside a clip, and keeps its pixels: the pieces are cut
  // from them and the half-size picture is every second pixel of them.
  let pictureWords = null, referenceWords = null, pictureOf = null;
  function paintPicture(p) {
    const t = TIMES[p.time];
    g.save(); g.beginPath(); g.rect(0, 0, PICTURE, PICTURE); g.clip();
    vgrad(0, 0, PICTURE, p.horizon, t.sky[0], t.sky[1]);
    if (p.time === 2) for (const [sx, sy] of p.stars) rect(sx, sy, 3, 3, "#dfe6f5");
    for (const h of p.hills) ellipse(h.x, p.horizon, h.rx, h.ry, t.hill);
    vgrad(0, p.horizon, PICTURE, PICTURE - p.horizon, t.ground[0], t.ground[1]);
    // The river widens from the horizon to the bottom.
    const [a, b, c] = p.river, mid = (p.horizon + PICTURE) >> 1;
    poly([[a - 5, p.horizon], [a + 5, p.horizon], [b + 20, mid], [c + 40, PICTURE], [c - 40, PICTURE], [b - 20, mid]], t.river);
    line(b - 6, mid + 10, b + 10, mid + 10, 3, t.ripple); line(c - 14, PICTURE - 30, c + 12, PICTURE - 30, 3, t.ripple);
    for (const o of p.objects) object(o, t);             // the sky's first, so the horizon's stand in front
    g.restore();
    pictureWords = new Uint32Array(PICTURE * PICTURE);
    for (let y = 0; y < PICTURE; y++) pictureWords.set(frameWords.subarray(y * SIZE, y * SIZE + PICTURE), y * PICTURE);
    referenceWords = new Uint32Array(PICTURE * PICTURE / 4);
    for (let y = 0; y < PICTURE / 2; y++) for (let x = 0; x < PICTURE / 2; x++) referenceWords[y * (PICTURE / 2) + x] = pictureWords[2 * y * PICTURE + 2 * x];
    pictureOf = p;
  }

  // Copies piece n to (x, y), only the columns from x0 to x1.
  function blitPiece(n, x, y, x0 = 0, x1 = SIZE) {
    const sx = (n % 3) * PIECE, sy = Math.floor(n / 3) * PIECE;
    const from = Math.max(x, x0), to = Math.min(x + PIECE, x1);
    if (to <= from) return;
    for (let j = 0; j < PIECE; j++) {
      const src = (sy + j) * PICTURE + sx + (from - x);
      frameWords.set(pictureWords.subarray(src, src + to - from), (y + j) * SIZE + from);
    }
  }
  const outline = (x, y, s, w, c) => { rect(x - w, y - w, s + 2 * w, w, c); rect(x - w, y + s, s + 2 * w, w, c); rect(x - w, y, w, s, c); rect(x + s, y, w, s, c); };

  let background = null;
  function drawBackground() {
    rect(0, 0, SIZE, SIZE, BG);
    // The frame, with an empty place for each piece.
    rrect(FRAME_X - 12, FRAME_Y - 12, 3 * PIECE + 24, 3 * PIECE + 24, 16, PANEL);
    for (let n = 0; n < PIECES; n++) {
      const x = FRAME_X + (n % 3) * PIECE, y = FRAME_Y + Math.floor(n / 3) * PIECE;
      rrect(x + 2, y + 2, PIECE - 4, PIECE - 4, 8, SLOT_EDGE);
      rrect(x + 4, y + 4, PIECE - 8, PIECE - 8, 6, SLOT);
    }
    // The picture at half size.
    rrect(REF_X - 12, REF_Y - 12, 3 * TILE + 24, 3 * TILE + 24, 14, PANEL);
    for (let y = 0; y < 3 * TILE; y++) frameWords.set(referenceWords.subarray(y * 3 * TILE, (y + 1) * 3 * TILE), (REF_Y + y) * SIZE + REF_X);
    // The belt: a housing, rails along its edges and a rubber band the pieces ride on, from the drop at its left end to
    // the feeder at its right, with the return pipe under it.
    rrect(24, BELT_Y - 28, 720, PIECE + 56, 22, HOUSING);
    rrect(28, BELT_Y - 24, 712, PIECE + 48, 18, HOUSING_EDGE);
    rect(BELT_X0, BELT_Y - 14, FEED_X - BELT_X0, PIECE + 28, RUBBER);
    rect(BELT_X0, BELT_Y - 20, FEED_X - BELT_X0, 4, RAIL);
    rect(BELT_X0, BELT_Y + PIECE + 16, FEED_X - BELT_X0, 4, RAIL);
    // The drop at the left end: a dark slot the pieces fall into.
    rect(28, BELT_Y - 14, BELT_X0 - 28, PIECE + 28, DROP);
    // The return pipe: down from the drop, along under the belt and up into the feeder.
    rect(32, BELT_Y + PIECE + 28, 12, 34, PIPE);
    rect(32, BELT_Y + PIECE + 50, 704, 12, PIPE);
    rect(724, BELT_Y + PIECE + 28, 12, 34, PIPE);
    // The feeder at the right end: a hopper over the belt with a dark mouth the pieces come out of.
    rrect(FEED_X, BELT_Y - 52, BELT_X1 + 28 - FEED_X, PIECE + 84, 12, FEEDER);
    rrect(FEED_X + 6, BELT_Y - 46, BELT_X1 + 16 - FEED_X, 20, 6, FEEDER_TOP);
    rect(FEED_X, BELT_Y - 8, 10, PIECE + 16, DROP);
    background = new Uint32Array(frameWords);
  }

  function draw(game) {
    if (pictureOf !== game.picture) { paintPicture(game.picture); background = null; }
    if (!background) drawBackground();
    frameWords.set(background);
    const f = game.frame;
    text(Math.ceil((MAX_FRAMES - f) / FPS) + " s", 744, 18, 24, INK, "right");
    text("Placed " + game.placed + " of " + PIECES, 384, 24, 18, DIM, "center");

    // The frame: placed pieces.
    for (let n = 0; n < PIECES; n++) {
      const x = FRAME_X + (n % 3) * PIECE, y = FRAME_Y + Math.floor(n / 3) * PIECE;
      if (game.slots[n] === "placed") blitPiece(n, x, y);
    }
    // A placement lights its place for half a second: teal when it fits, red when it does not.
    if (game.flash && f - game.flash.frame < FPS / 2) {
      // A piece knocked out of the frame by a wrong one lights its place red too.
      for (const n of [game.flash.slot, game.flash.out]) {
        if (n !== null && n !== undefined) outline(FRAME_X + (n % 3) * PIECE + 2, FRAME_Y + Math.floor(n / 3) * PIECE + 2, PIECE - 4, 4, game.flash.good ? GOOD : BAD);
      }
    }

    // The belt: treads that run with it, chevrons on its edges pointing the way it runs, and arrows along the return
    // pipe the other way, then each piece in view with its shadow, cut off at the drop and at the feeder's mouth.
    const run = game.travelled;
    g.save(); g.beginPath(); g.rect(BELT_X0, 0, FEED_X - BELT_X0, SIZE); g.clip();
    for (let x = BELT_X0 + 39 - (run % 40); x < FEED_X; x += 40) rect(x, BELT_Y - 12, 4, PIECE + 24, TREAD);
    for (let x = BELT_X0 + 79 - (run % 80); x < FEED_X + 16; x += 80) for (const y of [BELT_Y - 26, BELT_Y + PIECE + 20]) {
      poly([[x, y + 3], [x + 8, y - 1], [x + 12, y - 1], [x + 4, y + 3], [x + 12, y + 7], [x + 8, y + 7]], CHEVRON);
    }
    for (const b of game.belt) rect(b.x + 6, BELT_Y + 6, PIECE, PIECE, SHADOW);
    g.restore();
    g.save(); g.beginPath(); g.rect(44, 0, 680, SIZE); g.clip();
    for (let x = 44 + (run % 80); x < 724; x += 80) {
      const y = BELT_Y + PIECE + 52;
      poly([[x + 12, y + 4], [x + 4, y], [x, y], [x + 8, y + 4], [x, y + 8], [x + 4, y + 8]], PIPE_ARROW);
    }
    g.restore();
    for (const b of game.belt) blitPiece(b.piece, b.x, BELT_Y, BELT_X0, FEED_X);
    // The selected piece glows: a bright outline just outside it, on the belt.
    const chosen = game.selected !== null && game.belt.find((b) => b.piece === game.selected);
    if (chosen) {
      g.save(); g.beginPath(); g.rect(BELT_X0, 0, FEED_X - BELT_X0, SIZE); g.clip();
      outline(chosen.x, BELT_Y, PIECE, 4, GLOW);
      outline(chosen.x - 4, BELT_Y - 4, PIECE + 8, 3, GLOW_OUT);
      // Under it, a bar that shrinks as the selection runs out.
      const left = LAPSE - (f - game.selectedAt);
      rect(chosen.x - 4, BELT_Y + PIECE + 9, Math.ceil((PIECE + 8) * left / LAPSE), 4, GLOW);
      g.restore();
    }
    // The feeder's queue, as a stack of piece edges in its hopper, one for each piece waiting.
    for (let i = 0; i < game.queue.length; i++) rect(FEED_X + 14, BELT_Y + PIECE + 2 - 14 * i, BELT_X1 - FEED_X - 2, 8, QUEUED);

    if (game.done) {
      rrect(204, 300, 360, 140, 24, PANEL);
      text(game.placed + " of " + PIECES + " placed", 384, 326, 32, INK, "center");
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
  const game = new BeltJigsaw();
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
    state() {
      return { frame: game.frame, score: game.score, done: game.done, changed, milestones: { ...game.milestones }, gameplay: game.gameplay };
    },
    frameRGB() { return base64(rgbBytes(0, 0, SIZE, SIZE)); },
    frameDelta() { return delta(false); },
    frameDeltaBytes() { return delta(true); },
  };

  const params = pageParams;
  if (params.get("mode") === "step") {
    if (params.get("debug")) window.jigsaw = { game, draw, reference: () => referenceWords };  // lets tests read the rules' state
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
  const toCanvas = (e) => {
    const box = canvas.getBoundingClientRect();
    return [Math.floor((e.clientX - box.left) * SIZE / box.width), Math.floor((e.clientY - box.top) * SIZE / box.height)];
  };
  canvas.addEventListener("mousemove", (e) => { pending.mouse = toCanvas(e); });
  canvas.addEventListener("mousedown", (e) => { if (e.button === 0) { pending.mouse = toCanvas(e); pending.mouse_down.push("left"); } });
  window.addEventListener("keydown", (e) => {
    if ((!started || game.done) && e.key === "Enter") { started = true; env.reset(seed++); pending = empty(); return; }
  });
  env.reset(seed);
  rect(164, 300, 440, 120, PANEL);
  text("PRESS ENTER TO START", 384, 350, 24, INK, "center");
  present();
  setInterval(() => { if (started && !game.done) env.step(pending); pending = empty(); }, 1000 / FPS);
})();
