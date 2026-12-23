// Clear Two, a falling-block game, on the realtime interface: a 768x768 canvas that advances one frame every 1/24 s.
//
// Goal: clear 2 rows with a single piece. The score is the most rows cleared by one piece so far:
// 0, 1 or 2. The episode ends when it reaches 2, on game over or after 1 minute.
//
// Input is one action per frame, the same shape as framework.Action:
//   { mouse: [x, y] | null, mouse_down: [...], mouse_up: [...], keys_down: [...], keys_up: [...] }
// Keys are KeyboardEvent.key names. This game uses the keyboard only:
//   ArrowLeft / ArrowRight  move (hold to repeat)
//   ArrowDown               soft drop (hold)
//   " " (Space)             rotate clockwise
//
// Two ways to run:
//   index.html?mode=step    a driver calls window.realtimeEnv.reset(seed) and .step(action)
//   index.html              a person plays; from a web server the player (../player.js) takes over the page,
//                           and streams the frames from a server or runs the game in the browser; opened
//                           as a file it runs here directly with its own 24 fps clock
(() => {
  "use strict";

  const FPS = 24;
  const SIZE = 768;
  const COLS = 10, ROWS = 20, CELL = 32;
  const BOARD_X = 224, BOARD_Y = 64;
  const EPISODE_FRAMES = 60 * FPS; // 1 minute
  const DAS_FRAMES = 4;              // hold this long before a move repeats
  const ARR_FRAMES = 1;              // then repeat every frame
  const LOCK_FRAMES = 12;            // a landed piece locks after half a second
  const SOFT_DROP_FRAMES = 1;

  const PIECES = {
    I: { color: "#3fc6e0", cells: [[0, 1], [1, 1], [2, 1], [3, 1]], size: 4 },
    O: { color: "#f3d34a", cells: [[1, 0], [2, 0], [1, 1], [2, 1]], size: 4 },
    T: { color: "#a35fd6", cells: [[1, 0], [0, 1], [1, 1], [2, 1]], size: 3 },
    S: { color: "#4cb944", cells: [[1, 0], [2, 0], [0, 1], [1, 1]], size: 3 },
    Z: { color: "#e54b4b", cells: [[0, 0], [1, 0], [1, 1], [2, 1]], size: 3 },
    J: { color: "#3f6fd6", cells: [[0, 0], [0, 1], [1, 1], [2, 1]], size: 3 },
    L: { color: "#f2a541", cells: [[2, 0], [0, 1], [1, 1], [2, 1]], size: 3 },
  };
  const NAMES = Object.keys(PIECES);
  const hard = name => name === "S" || name === "Z";
  const EASY_START = 10;  // no S or Z among the first 10 pieces
  const HARD_GAP = 4;     // and any 4 pieces in a row hold at most one S or Z
  const KICKS = [[0, 0], [-1, 0], [1, 0], [0, -1], [-2, 0], [2, 0]];
  const GOAL_ROWS = 2;
  // Milestones, from easiest to the goal, as in game.json: checked on the board each time a piece locks, with its
  // new cells in place and before full rows are cleared, so each one implies those before it.
  const READ_KEYS = new Set(["ArrowLeft", "ArrowRight", "ArrowDown", " "]);  // the keys step() acts on
  const MILESTONES = ["piece_placed", "key_pressed", "moved_left", "moved_right", "rotated", "placed_left", "placed_right", "left_corner_covered", "right_corner_covered", "row_of_5", "row_of_6", "row_of_7", "row_of_8", "row_of_9", "two_rows_of_9", "row_cleared", "two_rows_cleared_by_one_piece"];

  // Drawing uses only opaque, whole-pixel rectangles and a built-in 5x7 pixel font, so every
  // browser (a Mac, a Linux container, GitHub Pages) produces exactly the same pixels.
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
  // Blend two #rrggbb colours into an opaque colour, instead of relying on the browser's alpha blending.
  function mix(a, b, t) {
    const c = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
    const [x, y] = [c(a), c(b)];
    return "#" + x.map((v, i) => Math.round(v + (y[i] - v) * t).toString(16).padStart(2, "0")).join("");
  }

  // Seeded PRNG so a seed always gives the same pieces.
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

  function rotateCells(cells, size, turns) {
    let out = cells;
    for (let i = 0; i < ((turns % 4) + 4) % 4; i++) out = out.map(([x, y]) => [size - 1 - y, x]);
    return out;
  }

  class ClearTwo {
    reset(seed) {
      this.rand = mulberry32(seed);
      this.bag = [];
      this.dealt = [];            // every piece dealt, in order
      this.queue = [];
      this.board = Array.from({ length: ROWS }, () => Array(COLS).fill(null));
      this.frame = 0;
      this.score = 0;             // most rows cleared by one piece so far
      this.lines = 0;
      this.done = false;
      this.held = new Set();      // keys currently held down
      this.holdFrames = {};       // how long ArrowLeft/ArrowRight/ArrowDown have been held
      this.gravityCount = 0;
      this.lockCount = 0;
      this.flash = 0;             // frames left of the line-clear flash
      this.milestones = Object.fromEntries(MILESTONES.map(id => [id, null]));  // id: the frame it was first reached
      this.bottomRowMax = 0;      // the most cells the bottom row ever had filled, counted before any clear
      this.mousePresses = 0;      // mouse buttons pressed, though the game reads only the keyboard
      this.keyPresses = 0;        // keys pressed
      this.gameKeyPresses = 0;    // presses of the keys the game reads: the arrows it uses and Space
      this.readKeysUsed = new Set();  // which of those keys were ever pressed
      this.spawn();
    }

    // What the game reports about its play beyond the score and milestones, in its state and its result (see ../result.js).
    gameplay() {
      const presses = this.mousePresses + this.keyPresses;  // click_share: the share of presses that were clicks, null with none
      return { bottom_row_cells: this.board[ROWS - 1].filter(Boolean).length, bottom_row_cells_max: this.bottomRowMax,
        mouse_presses: this.mousePresses, key_presses: this.keyPresses, game_key_presses: this.gameKeyPresses, read_keys_used: this.readKeysUsed.size,
        click_share: presses ? this.mousePresses / presses : null };
    }

    get level() { return 1 + Math.floor(this.lines / 10); }
    get gravityFrames() { return Math.max(2, 24 - 2 * (this.level - 1)); }

    shuffledBag() {
      const bag = NAMES.slice();
      for (let i = bag.length - 1; i > 0; i--) {
        const j = Math.floor(this.rand() * (i + 1));
        [bag[i], bag[j]] = [bag[j], bag[i]];
      }
      return bag;
    }

    // Pieces come from shuffled bags of all seven, dealt from the end, but none of the first 10 is an S or Z, and
    // any 4 pieces in a row hold at most one: until then, or if one was dealt in the last three, the next S or Z
    // waits while another piece is dealt first.
    nextName() {
      if (!this.bag.length) this.bag = this.shuffledBag();
      const wait = this.dealt.length < EASY_START || this.dealt.slice(1 - HARD_GAP).some(hard);
      let i = this.bag.length - 1;
      while (wait && i >= 0 && hard(this.bag[i])) i--;
      // Only S and Z are left in the bag: they are set aside for a fresh bag. Kept, they would pile up, since one in 4
      // is fewer than a bag's 2 in 7, and then come every fourth piece.
      if (i < 0) {
        this.bag = this.shuffledBag();
        return this.nextName();
      }
      const [name] = this.bag.splice(i, 1);
      this.dealt.push(name);
      return name;
    }

    spawn() {
      while (this.queue.length < 4) this.queue.push(this.nextName());
      const name = this.queue.shift();
      this.queue.push(this.nextName());
      const p = PIECES[name];
      this.piece = { name, rot: 0, x: Math.floor((COLS - p.size) / 2), y: 0 };
      this.piece.from = this.piece.x;  // the column it appeared at, which every move and rotation carries along
      this.lockCount = 0;
      this.gravityCount = 0;
      if (!this.fits(this.piece)) this.done = true;
    }

    cellsOf(piece) {
      const p = PIECES[piece.name];
      return rotateCells(p.cells, p.size, piece.rot).map(([x, y]) => [piece.x + x, piece.y + y]);
    }

    fits(piece) {
      return this.cellsOf(piece).every(([x, y]) => x >= 0 && x < COLS && y < ROWS && (y < 0 || !this.board[y][x]));
    }

    tryMove(dx, dy) {
      const moved = { ...this.piece, x: this.piece.x + dx, y: this.piece.y + dy };
      if (!this.fits(moved)) return false;
      this.piece = moved;
      if (dx) this.lockCount = 0;
      // tryMove() runs inside step(), before the frame count goes up: the milestone is reached on the frame step produces.
      const id = dx < 0 ? "moved_left" : dx > 0 ? "moved_right" : null;
      if (id && this.milestones[id] === null) this.milestones[id] = this.frame + 1;
      return true;
    }

    tryRotate(turn) {
      for (const [kx, ky] of KICKS) {
        const r = { ...this.piece, rot: this.piece.rot + turn, x: this.piece.x + kx, y: this.piece.y + ky };
        if (this.fits(r)) {
          this.piece = r; this.lockCount = 0;
          if (this.milestones.rotated === null) this.milestones.rotated = this.frame + 1;  // inside step(), as tryMove()
          return;
        }
      }
    }

    lock() {
      for (const [x, y] of this.cellsOf(this.piece)) {
        if (y < 0) { this.done = true; return; }
        this.board[y][x] = PIECES[this.piece.name].color;
      }
      const full = this.board.filter(row => row.every(Boolean)).length;
      const filled = this.board.map(row => row.filter(Boolean).length);
      const at = n => filled.filter(c => c >= n).length;
      this.bottomRowMax = Math.max(this.bottomRowMax, filled[ROWS - 1]);
      // lock() runs inside step(), before the frame count goes up: the milestone is reached on the frame step produces.
      for (const [id, reached] of [["piece_placed", true], ["placed_left", this.piece.x < this.piece.from], ["placed_right", this.piece.x > this.piece.from], ["left_corner_covered", Boolean(this.board[ROWS - 1][0])],
        ["right_corner_covered", Boolean(this.board[ROWS - 1][COLS - 1])], ["row_of_5", at(COLS - 5) >= 1], ["row_of_6", at(COLS - 4) >= 1],
        ["row_of_7", at(COLS - 3) >= 1], ["row_of_8", at(COLS - 2) >= 1], ["row_of_9", at(COLS - 1) >= 1],
        ["two_rows_of_9", at(COLS - 1) >= 2], ["row_cleared", full >= 1], ["two_rows_cleared_by_one_piece", full >= GOAL_ROWS]]) {
        if (reached && this.milestones[id] === null) this.milestones[id] = this.frame + 1;
      }
      if (full) {
        this.board = this.board.filter(row => !row.every(Boolean));
        while (this.board.length < ROWS) this.board.unshift(Array(COLS).fill(null));
        this.lines += full;
        this.score = Math.min(GOAL_ROWS, Math.max(this.score, full));
        this.flash = 4;
        if (this.score >= GOAL_ROWS) { this.done = true; return; }
      }
      this.spawn();
    }

    // Advance one frame with this frame's action.
    step(action) {
      if (this.done) return;
      this.mousePresses += (action.mouse_down || []).length;
      const down = new Set(action.keys_down || []);
      this.keyPresses += down.size;
      for (const k of down) if (READ_KEYS.has(k)) { this.gameKeyPresses++; this.readKeysUsed.add(k); }
      if (down.size && this.milestones.key_pressed === null) this.milestones.key_pressed = this.frame + 1;
      for (const k of down) this.held.add(k);
      for (const k of action.keys_up || []) this.held.delete(k);

      if (down.has(" ")) this.tryRotate(1);

      // A press always moves once, even if the key is released within the same frame
      // (common over a network); holding the key then repeats the move.
      for (const [key, dx] of [["ArrowLeft", -1], ["ArrowRight", 1]]) {
        if (down.has(key)) { this.tryMove(dx, 0); this.holdFrames[key] = 1; continue; }
        if (!this.held.has(key)) { this.holdFrames[key] = 0; continue; }
        const n = ++this.holdFrames[key];
        if (n > DAS_FRAMES && (n - DAS_FRAMES) % ARR_FRAMES === 0) this.tryMove(dx, 0);
      }
      if (down.has("ArrowDown")) this.tryMove(0, 1);

      // Holding ArrowDown drops a row every frame from the frame after its press, as holding an arrow repeats its move:
      // the press has already moved the piece one row this frame.
      const soft = this.held.has("ArrowDown") && !down.has("ArrowDown");
      this.gravityCount++;
      if (this.gravityCount >= (soft ? SOFT_DROP_FRAMES : this.gravityFrames)) {
        this.gravityCount = 0;
        this.tryMove(0, 1);
      }
      const landed = !this.fits({ ...this.piece, y: this.piece.y + 1 });
      if (landed && ++this.lockCount >= LOCK_FRAMES) this.lock();

      if (this.flash) this.flash--;
      this.frame++;
      if (this.frame >= EPISODE_FRAMES) this.done = true;
    }

    // Everything the picture depends on; if it is unchanged, so is the frame.
    renderKey() {
      const left = Math.max(0, EPISODE_FRAMES - this.frame);
      return JSON.stringify([this.board, this.piece, this.queue.slice(0, 3), this.score, this.lines, Math.floor(left / FPS), this.flash > 0, this.done]);
    }

    draw(g) {
      g.fillStyle = "#12141c";
      g.fillRect(0, 0, SIZE, SIZE);

      // board well
      const well = this.flash ? "#2a2f40" : "#0a0b10";
      g.fillStyle = well;
      g.fillRect(BOARD_X, BOARD_Y, COLS * CELL, ROWS * CELL);
      g.fillStyle = "#1c1f2b";
      for (let x = 1; x < COLS; x++) g.fillRect(BOARD_X + x * CELL, BOARD_Y, 1, ROWS * CELL);
      for (let y = 1; y < ROWS; y++) g.fillRect(BOARD_X, BOARD_Y + y * CELL, COLS * CELL, 1);
      const frame = (x, y, w, h, t, color) => {
        g.fillStyle = color;
        g.fillRect(x, y, w, t); g.fillRect(x, y + h - t, w, t); g.fillRect(x, y, t, h); g.fillRect(x + w - t, y, t, h);
      };
      frame(BOARD_X - 2, BOARD_Y - 2, COLS * CELL + 4, ROWS * CELL + 4, 2, "#5d6573");

      const block = (px, py, color, size = CELL) => {
        g.fillStyle = color; g.fillRect(px + 1, py + 1, size - 2, size - 2);
        g.fillStyle = mix(color, "#ffffff", 0.28); g.fillRect(px + 1, py + 1, size - 2, 4);
        g.fillStyle = mix(color, "#000000", 0.25); g.fillRect(px + 1, py + size - 5, size - 2, 4);
      };
      this.board.forEach((row, y) => row.forEach((c, x) => c && block(BOARD_X + x * CELL, BOARD_Y + y * CELL, c)));

      if (!this.done) {
        // ghost piece shows where the falling piece will land
        let gy = this.piece.y;
        while (this.fits({ ...this.piece, y: gy + 1 })) gy++;
        for (const [x, y] of this.cellsOf({ ...this.piece, y: gy })) if (y >= 0) frame(BOARD_X + x * CELL + 3, BOARD_Y + y * CELL + 3, CELL - 6, CELL - 6, 2, mix(well, "#ffffff", 0.35));
        const color = PIECES[this.piece.name].color;
        for (const [x, y] of this.cellsOf(this.piece)) if (y >= 0) block(BOARD_X + x * CELL, BOARD_Y + y * CELL, color);
      }

      // side panels
      const LABEL = "#98a1ae", VALUE = "#e7eaef";
      drawText(g, "NEXT", 584, 78, 2, LABEL);
      this.queue.slice(0, 3).forEach((name, i) => {
        const p = PIECES[name];
        for (const [x, y] of p.cells) block(584 + x * 24, 112 + i * 80 + y * 24, p.color, 24);
      });

      const stat = (label, value, y) => { drawText(g, label, 40, y, 2, LABEL); drawText(g, value, 40, y + 24, 4, VALUE); };
      const left = Math.max(0, EPISODE_FRAMES - this.frame);
      drawText(g, "GOAL", 40, 78, 2, LABEL);
      drawText(g, `CLEAR ${GOAL_ROWS} ROWS`, 40, 104, 2, "#f3d34a");
      drawText(g, "WITH ONE PIECE", 40, 126, 2, "#f3d34a");
      stat("BEST CLEAR", `${this.score} / ${GOAL_ROWS}`, 186);
      stat("LINES", String(this.lines), 274);
      stat("TIME", `${Math.floor(left / FPS / 60)}:${String(Math.floor(left / FPS) % 60).padStart(2, "0")}`, 362);

      if (this.done) {
        const cx = BOARD_X + COLS * CELL / 2;
        g.fillStyle = "#0e1016";
        g.fillRect(BOARD_X, BOARD_Y + 260, COLS * CELL, 120);
        const headline = this.score >= GOAL_ROWS ? `${GOAL_ROWS} ROWS CLEARED` : this.frame >= EPISODE_FRAMES ? "TIME UP" : "GAME OVER";
        drawText(g, headline, cx, BOARD_Y + 288, 3, VALUE, "center");
        const secs = (this.frame / FPS).toFixed(1);
        drawText(g, this.score >= GOAL_ROWS ? `IN ${secs} S` : `BEST CLEAR ${this.score} / ${GOAL_ROWS}`, cx, BOARD_Y + 332, 2, LABEL, "center");
      }
    }
  }

  const canvas = document.getElementById("screen");
  const g = canvas.getContext("2d");
  const game = new ClearTwo();
  const emptyAction = () => ({ mouse: null, mouse_down: [], mouse_up: [], keys_down: [], keys_up: [] });

  // The contract a driver (for example framework.browser.BrowserGame) uses in step mode.
  // state().changed is false when the frame is identical to the previous one.
  let lastKey = null;
  const redraw = () => { const key = game.renderKey(); const changed = key !== lastKey; if (changed) { game.draw(g); lastKey = key; } return changed; };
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

  // window.realtimeEnv in step mode, once game.json has loaded, with the result published on done.
  const env = {
    fps: FPS,
    size: SIZE,
    // The message is shown to the solver when the game starts.
    reset(seed = 0) { game.reset(seed); lastKey = null; previous = null; return this.state(redraw()); },
    step(action) { game.step({ ...emptyAction(), ...action }); return this.state(redraw()); },
    state(changed = false) { return { frame: game.frame, score: game.score, done: game.done, changed, milestones: { ...game.milestones }, gameplay: game.gameplay() }; },
    // RGB bytes of the whole frame, base64-encoded (768*768*3 bytes).
    frameRGB() { return packRGB(g.getImageData(0, 0, SIZE, SIZE).data, 0, 0, SIZE, SIZE); },
    // Only the pixels that changed since the last call: {x, y, w, h, rgb} or null. Copying the
    // whole frame out of a headless browser is what dominates a server's time per frame.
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
    if (params.get("debug")) window.clearTwo = game; // lets tests set up a board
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

  // A person plays: keyboard events are collected and applied at the next 1/24 s tick,
  // and the game advances whether or not a key was pressed.
  const GAME_KEYS = new Set(["ArrowLeft", "ArrowRight", "ArrowDown", " "]);
  let pending = emptyAction();
  let started = false;
  window.addEventListener("keydown", e => {
    if (GAME_KEYS.has(e.key) || e.key === "Enter") e.preventDefault();
    if (e.repeat) return;
    if (!started || (game.done && e.key === "Enter")) {
      if (e.key === "Enter") { started = true; game.reset(Number(params.get("seed") || Date.now() % 1e9)); pending = emptyAction(); }
      return;
    }
    pending.keys_down.push(e.key);
  });
  window.addEventListener("keyup", e => { if (started) pending.keys_up.push(e.key); });
  window.addEventListener("blur", () => { pending.keys_up.push(...game.held); });

  game.reset(0);
  game.draw(g);
  const title = () => {
    g.fillStyle = "#0e1016"; g.fillRect(BOARD_X, BOARD_Y + 260, COLS * CELL, 120);
    drawText(g, "CLEAR TWO", BOARD_X + COLS * CELL / 2, BOARD_Y + 288, 3, "#e7eaef", "center");
    drawText(g, "PRESS ENTER TO START", BOARD_X + COLS * CELL / 2, BOARD_Y + 332, 2, "#98a1ae", "center");
  };
  title();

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
    if (n) game.draw(g);
  }
  requestAnimationFrame(loop);
})();
