// Cup Shuffle on the realtime interface: a seeded tracking game on a 768x768 canvas that advances one frame every 1/24 s.
//
// Three identical cups stand in a row, and a round opens with one of them lifted over a coin. Swaps move two cups at a
// time along fixed arcs, the cup on the left over the top and the other underneath, so no cup ever hides another. In
// each round a click on the lifted cup starts a shuffle that runs on its own, of 1, 2, 3, 4 and then 6 swaps of about a second each, easy to
// follow by eye and too quick for a player that sees one frame every few seconds. After the last swap the player clicks
// the cup they think hides the coin, within 2 s. A right pick scores 1, a wrong pick costs 1, and no pick scores 0, so not guessing beats guessing.
// A shuffle not started within 5 s in the first round, or 2 s in the others, starts on its own. The next round starts with the
// coin where this one left it, its cup still lifted.
// The score is never below 0. The episode ends after the fifth round, or after 60 s. Everything is whole frames and
// whole pixels, so every machine computes the same run.
//
// Input is one action per frame, the same shape as framework.Action:
//   { mouse: [x, y] | null, mouse_down: [...], mouse_up: [...], keys_down: [...], keys_up: [...] }
// The game reads only left clicks: one on the lifted cup starts a shuffle, and one over a cup picks it.
//
// Two ways to run:
//   index.html?mode=step    a driver calls window.realtimeEnv.reset(seed) and .step(action)
//   index.html              a person plays; from a web server the player (../player.js) takes over the page,
//                           and streams the frames from a server or runs the game in the browser; opened
//                           as a file it runs here directly with its own 24 fps clock
(() => {
  "use strict";
  const SIZE = 768, FPS = 24, MAX_FRAMES = 60 * FPS;
  // The cups: their centres at rest, the table line their rims stand on, and their size.
  const SLOTS = [192, 384, 576], REST_Y = 440;
  const CUP_W = 140, CUP_TOP_W = 104, CUP_H = 130, HALF = CUP_W / 2;
  // A swap's arcs rise ARC pixels above the row and dip ARC below it. They rise early, before the cups close in, so no two
  // cups ever touch: the boxes around them stay at least 9 pixels apart.
  const ARC = 170;
  // The rounds: how many swaps, and how many frames each takes. One click starts each round's whole shuffle, and its
  // swaps follow one another with no rest, so seeing them all takes watching all along. The first is a single swap.
  const ROUNDS = [
    { swaps: 1, frames: 28, auto: true },    // 1.17 s
    { swaps: 2, frames: 27, auto: true },    // 1.13 s each
    { swaps: 3, frames: 26, auto: true },    // 1.08 s
    { swaps: 4, frames: 24, auto: true },    // 1 s
    { swaps: 6, frames: 22, auto: true },    // 0.92 s
  ];
  const PAIRS = [[0, 1], [1, 2], [0, 2]];
  const LIFT = 80;                                       // how high a lifted cup stands over the table
  const RISE = [0, 18, 36, 52, 64, 72, 78, 80];          // a cup lifting, by frame
  const DROP_H = [80, 68, 48, 20, 0, 7, 9, 6, 0];        // the coin's cup coming down at the click that starts the round
  const DROP = DROP_H.length - 1;
  const PICK = 2 * FPS, REVEAL = 36;                     // the time to pick, and how long the cups stay lifted after
  const WAIT_FIRST = 5 * FPS, WAIT = 2 * FPS;            // the time to start the first round's shuffle and the others'
  // A click picks a cup, or starts the shuffle on the lifted one, when it is over the cup's width, anywhere from above the
  // arcs to below them.
  const PICK_TOP = 200, PICK_BOTTOM = 660;
  const MILESTONES = ["first_swap", "first_correct", "three_ahead"];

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

  // ---------- the rules ----------
  class CupShuffle {
    reset(seed) {
      const random = mulberry32(seed);
      const pick = (n) => Math.floor(random() * n);
      // The coin's first cup, then the pair each swap moves, uniformly, so the coin ends under each cup equally often.
      // Each later round starts with the coin where the last one left it.
      this.coin = pick(3);                             // the slot of the cup over the coin
      this.rounds = ROUNDS.map((spec) => ({
        ...spec, pairs: Array.from({ length: spec.swaps }, () => PAIRS[pick(3)]), outcome: null, chosen: null,
      }));
      this.frame = 0;
      this.done = false;
      this.round = 0;
      this.phase = "show";
      this.start = 0;                                  // the frame the phase began
      this.swap = 0;                                   // the swap under way, or the last one done
      this.lifted = LIFT;                              // how high the coin's cup stood at the click that started the round
      this.mouse = null;
      this.clicks = 0;
      this.clickStarts = 0;                            // shuffles started by a click rather than on their own
      this.milestones = Object.fromEntries(MILESTONES.map((id) => [id, null]));
    }

    // Rounds with this outcome: all of them, or only rounds 1 to 4 (last false) or only round 5 (last true).
    count(outcome, last) { return this.rounds.filter((r, i) => r.outcome === outcome && (last === undefined || (i === ROUNDS.length - 1) === last)).length; }
    get correct() { return this.count("correct"); }
    get wrong() { return this.count("wrong"); }
    get rawScore() { return this.correct - this.wrong; }
    get wait() { return this.round === 0 ? WAIT_FIRST : WAIT; }

    // The raw score: right picks less wrong ones, never below 0. performance.js turns it into a performance.
    get score() { return Math.max(0, this.rawScore); }

    get gameplay() {
      return {
        tier1_correct: this.count("correct", false), tier2_correct: this.count("correct", true),
        rounds_reached: this.round + 1, wrong_picks: this.wrong, timeouts: this.count("timeout"),
        clicks: this.clicks, click_starts: this.clickStarts, raw_score: this.rawScore,
      };
    }

    reach(id) { if (this.milestones[id] === null) this.milestones[id] = this.frame; }

    begin(phase) { this.phase = phase; this.start = this.frame; }

    startSwap(k) { this.swap = k; this.begin("swap"); this.reach("first_swap"); }

    // The slot whose cup is under a point, or null.
    slotAt([x, y]) {
      if (y < PICK_TOP || y > PICK_BOTTOM) return null;
      const s = SLOTS.findIndex((c) => Math.abs(x - c) <= HALF);
      return s < 0 ? null : s;
    }

    resolve(slot) {
      const round = this.rounds[this.round];
      round.chosen = slot;
      round.outcome = slot === null ? "timeout" : slot === this.coin ? "correct" : "wrong";
      this.begin("reveal");
      if (round.outcome === "correct") {
        this.reach("first_correct");
        if (this.rawScore >= 3) this.reach("three_ahead");
      }
    }

    step(action) {
      if (this.done) return;
      this.frame++;
      if (action && action.mouse) this.mouse = action.mouse;
      const click = !!action && (action.mouse_down || []).includes("left");
      if (click) this.clicks++;
      const round = this.rounds[this.round], t = this.frame - this.start;
      switch (this.phase) {
        case "show": {
          // A click on the lifted cup starts the shuffle, and so does the wait running out.
          const clicked = click && this.mouse && this.slotAt(this.mouse) === this.coin;
          if (clicked) this.clickStarts++;
          if (clicked || t >= this.wait) { this.lifted = this.cups()[this.coin].lift; this.begin("drop"); }
          break;
        }
        case "drop":
          if (t >= DROP) this.startSwap(0);
          break;
        case "swap":
          if (t >= round.frames) {
            const [a, b] = round.pairs[this.swap];
            if (this.coin === a) this.coin = b; else if (this.coin === b) this.coin = a;
            if (this.swap + 1 === round.swaps) this.begin("pick");
            else if (round.auto) this.startSwap(this.swap + 1);
            else this.begin("rest");
          }
          break;
        case "rest":
          if (click) this.startSwap(this.swap + 1);
          break;
        case "pick": {
          const slot = click && this.mouse ? this.slotAt(this.mouse) : null;
          if (slot !== null) this.resolve(slot);
          else if (t >= PICK) this.resolve(null);
          break;
        }
        case "reveal":
          if (t >= REVEAL) {
            if (this.round + 1 === ROUNDS.length) { this.done = true; break; }
            this.round++;
            this.begin("show");
          }
          break;
      }
      if (this.frame >= MAX_FRAMES) this.done = true;
    }

    // Where each slot's cup is this frame: its centre x, the y of its rim, how high it is lifted, and its lean.
    cups(frame = this.frame) {
      const t = frame - this.start, round = this.rounds[this.round];
      const out = SLOTS.map((x) => ({ x, y: REST_Y, lift: 0, lean: 0 }));
      const rise = (age, end) => age < 0 ? 0 : RISE[Math.max(0, Math.min(age, end - age, RISE.length - 1))];
      // The first round's coin cup lifts, and each later one's is still lifted from the round before.
      if (this.phase === "show") out[this.coin].lift = this.round > 0 ? LIFT : RISE[Math.min(t, RISE.length - 1)];
      else if (this.phase === "drop") out[this.coin].lift = t < 4 ? Math.min(DROP_H[t], this.lifted) : DROP_H[t];
      else if (this.phase === "swap") {
        const [a, b] = round.pairs[this.swap], D = round.frames, d = SLOTS[b] - SLOTS[a];
        // Smooth along x, 3u^2 - 2u^3, and quickly up or down in y, 1 - (1 - 2u)^4, in exact arithmetic before rounding.
        const along = Math.round(d * t * t * (3 * D - 2 * t) / (D * D * D));
        const w = D - 2 * t, up = Math.round(ARC * (D ** 4 - w ** 4) / D ** 4);
        // The cup leans back against its motion, more the faster it goes.
        const speed = d * 6 * t * (D - t) / (D * D * D);
        const lean = Math.max(-12, Math.min(12, Math.round(speed / 2)));
        out[a] = { x: SLOTS[a] + along, y: REST_Y - up, lift: 0, lean: -lean };
        out[b] = { x: SLOTS[b] - along, y: REST_Y + up, lift: 0, lean: lean };
      } else if (this.phase === "reveal") {
        // The picked cup lifts, then the coin's if it was another. The coin's cup stays up into the next round, and comes
        // down only after the last.
        const chosen = round.chosen, last = this.round + 1 === ROUNDS.length;
        const up = (age, end) => last ? rise(age, end) : RISE[Math.max(0, Math.min(age, RISE.length - 1))];
        if (chosen !== null && chosen !== this.coin) out[chosen].lift = rise(t, REVEAL);
        out[this.coin].lift = chosen === this.coin ? up(t, REVEAL) : up(t - 6, REVEAL - 6);
        if (round.outcome === "wrong" && t < WOBBLE.length) out[chosen].lean = WOBBLE[t];
      }
      return out;
    }

    // The state, for checks only. Solvers get frames.
    snapshot() {
      return { frame: this.frame, done: this.done, score: this.score, round: this.round, phase: this.phase,
        start: this.start, swap: this.swap, coin: this.coin, rounds: this.rounds.map((r) => ({ ...r })) };
    }
  }
  const WOBBLE = [0, 0, -4, 6, -6, 5, -4, 3, -2, 1, 0];  // an empty cup shaking its head, by frame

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

  // A card table under a lamp, in a few colours: a dark room, green felt, terracotta cups, an amber coin, teal for right
  // and a muted red for wrong. The solver finds cups and the coin by their colours, so nothing else uses them.
  const BG = "#12161f", FELT = "#15292a", FELT_MID = "#173031", FELT_LIT = "#1a3536", FELT_EDGE = "#21403f";
  const SHADOW = "#0d1c1d";
  const INK = "#e6e9ef", DIM = "#7f8a9c", PANEL = "#0d1017", WAITING = "#2a3140", TIMER = "#8d99ab";
  // A cup's body in eight upright slices, lit from the upper left, then its highlight, bands, base and rim.
  const SHADES = ["#8c4532", "#b25a40", "#c86b4c", "#d27a58", "#c46a4c", "#ac583f", "#934a35", "#7a3c2b"];
  const CUP_SHINE = "#e6a07c", CUP_BAND = "#e8cfa6", CUP_BASE = "#d9876a", CUP_BASE_IN = "#b9603f", CUP_RIM = "#6a3224", CUP_LIP = "#9c4b36";
  const CUP_COLOURS = [...SHADES, CUP_SHINE, CUP_BAND, CUP_BASE, CUP_BASE_IN, CUP_RIM, CUP_LIP];
  const COIN = "#f2b84b", COIN_HI = "#ffd98a", COIN_EDGE = "#b9832c", SPARK = "#ffe6a6";
  const GOOD = "#4f8f87", BAD = "#b0605a";
  // Effects are tables of whole pixels by age in frames, so no machine computes a different picture.
  const BURST = [[-6, -7], [-3, -10], [0, -11], [3, -10], [6, -7], [-9, -4], [9, -4], [-5, -12], [5, -12]];

  let background = null;
  function drawBackground() {
    rect(0, 0, SIZE, SIZE, BG);
    // The felt, with the lamp's light pooled in the middle.
    rrect(40, 104, 688, 564, 28, FELT_EDGE);
    rrect(48, 112, 672, 548, 22, FELT);
    ellipse(384, 400, 320, 230, FELT_MID);
    ellipse(384, 400, 220, 150, FELT_LIT);
    background = new Uint32Array(frameWords);
  }

  function particles(x, y, dirs, age, life, colour) {
    if (age < 0 || age >= life) return;
    const size = Math.max(2, 8 - Math.floor(age * 7 / life));
    for (const [dx, dy] of dirs) rect(x + dx * age - (size >> 1), y + dy * age + ((age * age) >> 2) - (size >> 1), size, size, colour);
  }

  // A cup upside down: a tapered body standing on its rim at y, lifted by lift, its top shifted by lean.
  function cup(x, y, lift, lean) {
    const by = y - lift, ty = by - CUP_H, hb = HALF, ht = CUP_TOP_W / 2, n = SHADES.length;
    // Where the body's edge is, h pixels above the rim: its half width, and how far the lean has shifted it.
    const half = (h) => hb - (hb - ht) * h / CUP_H, shift = (h) => lean * h / CUP_H;
    const slice = (f0, f1, h0, h1, c) => {
      const at = (f, h) => [Math.round(x + shift(h) - half(h) + 2 * half(h) * f), by - h];
      poly([at(f0, h0), at(f1, h0), at(f1, h1), at(f0, h1)], c);
    };
    for (let k = 0; k < n; k++) slice(k / n, (k + 1) / n, 0, CUP_H, SHADES[k]);
    slice(0.2, 0.26, 16, CUP_H - 10, CUP_SHINE);
    slice(0, 1, 30, 38, CUP_BAND);
    slice(0, 1, 44, 47, CUP_BAND);
    ellipse(x + lean, ty, ht, 8, CUP_BASE);
    ellipse(x + lean, ty, ht - 12, 5, CUP_BASE_IN);
    rrect(x - hb - 4, by - 12, CUP_W + 8, 12, 5, CUP_RIM);
    rect(x - hb - 2, by - 12, CUP_W + 4, 2, CUP_LIP);
  }

  function draw(game) {
    if (!background) drawBackground();
    frameWords.set(background);
    const f = game.frame, t = f - game.start, round = game.rounds[game.round];
    text("Round " + (game.round + 1) + " of " + ROUNDS.length, 384, 24, 18, DIM, "center");

    const cups = game.cups();
    // Shadows on the table, under each cup's ground point, narrower as it lifts.
    for (const c of cups) ellipse(c.x, c.y + 6, 64 - (c.lift >> 2), 6, SHADOW);
    // The coin, under its cup: seen only while that cup is lifted. Never during a swap.
    if (game.phase !== "swap" && cups[game.coin].lift > 0) {
      const x = cups[game.coin].x;
      ellipse(x, REST_Y - 7, 30, 10, COIN_EDGE);
      ellipse(x, REST_Y - 11, 30, 10, COIN);
      ellipse(x - 8, REST_Y - 13, 12, 3, COIN_HI);
    }
    for (const c of cups) cup(c.x, c.y, c.lift, c.lean);

    // A pick's outcome: sparks over the coin.
    if (game.phase === "reveal" && round.chosen !== null) {
      const x = SLOTS[round.chosen], age = t - 6;
      if (round.outcome === "correct") particles(x, REST_Y - 16, BURST, age, 16, SPARK);
    }

    // What the game waits for: a line of text over a thin bar draining over the wait while it waits for a click on the
    // lifted cup, and a thick draining bar while it waits for a pick.
    if (game.phase === "show" || game.phase === "rest") {
      text("Click the lifted cup to start", 384, 676, 18, INK, "center");
      rrect(264, 708, 240, 8, 4, WAITING);
      rrect(264, 708, Math.ceil(240 * (game.wait - t) / game.wait), 8, 4, TIMER);
    } else if (game.phase === "pick") {
      rrect(204, 690, 360, 20, 10, WAITING);
      rrect(204, 690, Math.ceil(360 * (PICK - t) / PICK), 20, 10, TIMER);
    }

    // The rounds, below the table: right, wrong, no pick, or still to come.
    for (let i = 0; i < ROUNDS.length; i++) {
      const o = game.rounds[i].outcome;
      disc(384 - 20 * (ROUNDS.length - 1) + 40 * i, 744, 10, o === "correct" ? GOOD : o === "wrong" ? BAD : o === "timeout" ? DIM : WAITING);
    }
    if (game.done) {
      rrect(204, 300, 360, 140, 24, PANEL);
      text("Found " + game.correct + " of " + ROUNDS.length, 384, 326, 32, INK, "center");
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
  const game = new CupShuffle();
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
    if (params.get("debug")) window.cups = { game, draw };  // lets tests read the rules' state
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
  canvas.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    if (!started || game.done) { started = true; env.reset(seed++); pending = empty(); return; }
    pending.mouse = toCanvas(e); pending.mouse_down.push("left");
  });
  env.reset(seed);
  rect(164, 300, 440, 120, PANEL);
  text("CLICK TO START", 384, 350, 24, INK, "center");
  present();
  setInterval(() => { if (started && !game.done) env.step(pending); pending = empty(); }, 1000 / FPS);
})();
