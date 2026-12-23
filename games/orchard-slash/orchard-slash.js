(() => {
  "use strict";
  const SIZE = 768, FPS = 24, END = 1440, FP = 16, GRAVITY = 20, R = 32;
  const MILESTONES = ["wave_one", "wave_two", "wave_three", "wave_four", "won"];
  const STAGES = [
    {fruit:1, bomb:false}, {fruit:2, bomb:false}, {fruit:2, bomb:true},
    {fruit:3, bomb:false}, {fruit:3, bomb:true},
  ];
  const VOLLEY_INTERVAL = 69;
  const pixel = n => Math.floor((n + 8) / FP);
  const clamp = n => Math.min(SIZE - 1, Math.max(0, Math.round(n)));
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

  function launchObjects(random, attempt, stage) {
    const between = (a, b) => a + Math.floor(random() * (b - a + 1));
    const {fruit:count, bomb} = STAGES[stage-1];
    const center = attempt===0 ? 384 : between(160,608);
    const lanes = stage < 3 ? count : 3;
    const spacing = lanes===3 ? between(116,140) : (attempt===0 ? 104 : between(84,110));
    const launchY = attempt===0 ? 800 : between(650,830);
    // Cycle through low, middle and high arcs, with seeded variation within each band.
    const peakY = attempt===0 ? 440 : [520,385,245][attempt%3] + between(-38,38);
    const launchSpeed = peak => Math.sqrt(2 * GRAVITY / FP * (launchY - peak));
    const speed = launchSpeed(peakY);
    const maxSpeed = launchSpeed(152); // Keep the top of the sprite below the HUD at its apex.
    const drift = attempt===0 ? 0 : between(-2,2);
    const slope = stage<3 ? 0 : between(2,4) * (random()<0.5 ? -1 : 1);
    const objects = [];
    function toss(kind, offset, lift, height=launchY) {
      objects.push({kind, x:Math.round((center+offset)*FP), y:height*FP,
        vx:drift*FP, vy:-Math.round(Math.min(speed+lift, maxSpeed)*FP)});
    }
    // Stagger the middle fruit toward mid-field. The bomb guards the inside of the bend.
    const bend = peakY < 385 ? 155 : -155;
    // Introduce the later layout in pieces while preserving the seeded flight paths.
    for (let n=0; n<lanes; n++) {
      const lane = n-(lanes-1)/2;
      const kind = between(0,3);
      if (lanes===3 && count===2 && lane===0) continue;
      const height = lanes===3 && lane===0 ? launchY + bend : launchY;
      toss(kind, lane*spacing, lane*slope, height);
    }
    if (lanes===3) {
      const gap = between(46,50);
      if (bomb) toss(4, 0, 0, launchY + bend - Math.sign(bend)*gap);
    }
    return objects;
  }

  // The bomb's fuse and transparent corners are outside its damaging body.
  function crosses(x0,y0,x1,y1,x,y,radius=R) {
    const dx=x1-x0, dy=y1-y0, length=dx*dx+dy*dy;
    const t=length ? Math.max(0,Math.min(1,((x-x0)*dx+(y-y0)*dy)/length)) : 0;
    return (x0+t*dx-x)**2+(y0+t*dy-y)**2 <= radius*radius;
  }

  function advance(obj) {
    obj.x += obj.vx;
    obj.y += obj.vy;
    obj.vy += GRAVITY;
  }

  class Orchard {
    reset(seed) {
      this.random = mulberry32(seed);
      this.volley = null;
      this.cleared = 0;
      this.milestones = Object.fromEntries(MILESTONES.map(id => [id, null]));
      this.frame = this.sliced = this.bombs = this.bonus = 0;
      this.strokeHitBomb = false;
      this.lastCut = null;
      this.bombNoticeUntil = 0;
      this.cursor = [384, 384];
      this.held = false;
      this.target = null;
      this.objects = [];
      this.halves = [];
      this.flashes = [];
      this.trail = [];
    }
    get stage() { return this.volley?.stage ?? 1; }
    get stageInstruction() {
      const {fruit, bomb} = STAGES[this.stage-1];
      if (fruit === 1) return "Swipe through the fruit.";
      return "Slice all fruit in one swipe." + (bomb ? " Avoid the bomb." : "");
    }
    get points() { return Math.max(0, this.sliced + this.bonus - 3*this.bombs); }
    get won() { return this.cleared === STAGES.length; }
    get done() { return this.frame === END || this.won; }

    cut(x0, y0, x1, y1) {
      this.trail.push({x0, y0, x1, y1, end: this.frame + 4});
      const hits = this.objects.filter(o => crosses(x0,y0,x1,y1,pixel(o.x),pixel(o.y),o.kind===4 ? 26 : R));
      const along = o => (pixel(o.x)-x0)*(x1-x0) + (pixel(o.y)-y0)*(y1-y0);
      hits.sort((a,b) => along(a)-along(b));
      // A bomb anywhere on this segment spoils the swipe, even just past the third fruit.
      if (hits.some(o => o.kind === 4)) {
        this.strokeHitBomb = true;
        this.volley.hitBomb = true;
      }
      for (const o of hits) {
        this.objects.splice(this.objects.indexOf(o), 1);
        const x=pixel(o.x), y=pixel(o.y);
        if (o.kind === 4) {
          this.bombs++;
          this.lastCut = null;
          if (this.cleared < this.stage) this.bombNoticeUntil = this.frame + FPS * 2;
          this.flashes.push({x, y, end: this.frame + 12});
        } else {
          this.sliced++;
          const strokeFruit = (this.lastCut?.strokeFruit ?? 0) + 1;
          const chain = this.lastCut && this.frame-this.lastCut.frame<=10
            ? this.lastCut.chain+1 : 1;
          this.lastCut = {frame:this.frame, chain, strokeFruit};
          if (chain>1) this.bonus++;
          for (const side of [-1, 1]) {
            this.halves.push({...o, side, x: o.x + side * 4 * FP,
                              vx: o.vx + side * 4 * FP, vy: Math.trunc(o.vy / 2) - 4 * FP});
          }
        }
      }
    }

    finishSwipeSample() {
      if (this.volley && !this.volley.hitBomb && !this.strokeHitBomb &&
          this.lastCut?.strokeFruit === STAGES[this.stage-1].fruit) {
        this.cleared = this.stage;
        this.milestones[MILESTONES[this.stage-1]] ??= this.frame;
        this.bombNoticeUntil = 0;
      }
    }

    pointer(action) {
      const down = action.mouse_down?.includes("left"), up = action.mouse_up?.includes("left");
      const previous = this.cursor;
      const known = this.target !== null;
      if (action.mouse) this.cursor = this.target = action.mouse.map(clamp);
      const press = down && !this.held;
      if (press) {
        this.held = true;
        this.strokeHitBomb = false;
        this.lastCut = null;
      }
      // Legacy merged down/up packets use the established cursor as their start.
      if (known && this.held && (!press || up) && action.mouse &&
          (previous[0] !== this.cursor[0] || previous[1] !== this.cursor[1])) {
        this.cut(...previous, ...this.cursor);
      }
      if (up) {
        this.finishSwipeSample();
        this.held = false;
        this.lastCut = null;
      }
    }

    step(action = {}) {
      if (this.done) return;
      this.frame++;
      if (action.pointer_path?.length) {
        for (const sample of action.pointer_path) {
          this.pointer(sample);
          if (this.won) break;
        }
      } else this.pointer(action);
      this.finishSwipeSample();
      this.trail = this.trail.filter(s => s.end > this.frame);
      this.flashes = this.flashes.filter(s => s.end > this.frame);
      if ((this.frame - 1) % VOLLEY_INTERVAL === 0 && !this.done) {
        const attempt = (this.frame - 1) / VOLLEY_INTERVAL;
        this.volley = {at:this.frame, stage:this.cleared + 1, hitBomb:false};
        this.objects = launchObjects(this.random, attempt, this.stage);
        this.lastCut = null;
      }
      for (const o of this.objects) advance(o);
      for (const h of this.halves) advance(h);
      this.objects = this.objects.filter(o => o.vy < 0 || o.y < 800 * FP);
      this.halves = this.halves.filter(h => h.vy < 0 || h.y < 816 * FP);
    }
  }

  // ---------- the step-mode contract ----------
  const canvas = /** @type {HTMLCanvasElement} */ (document.querySelector("#screen"));
  const params = new URLSearchParams(location.search);
  const rgbOnly = params.get("mode") === "step" && params.get("output") === "rgb";
  const surface = new Storybook.Surface(canvas, !rgbOnly);
  const draw = window.createOrchardArt(surface);
  const game = new Orchard();
  let changed = true;
  const env = {
    fps: FPS,
    size: SIZE,
    reset(seed = 0) { game.reset(seed); surface.resetDelta(); changed = true; draw(game, pixel); return this.state(); },
    step(action) {
      if (game.done) { changed = false; return this.state(); }
      game.step(action); changed = draw(game, pixel);
      return this.state();
    },
    state() {
      return { frame: game.frame, score: game.cleared, done: game.done, changed, milestones: { ...game.milestones },
               gameplay: { stage: game.stage, stagesCleared: game.cleared, points: game.points, fruit: game.sliced, bonuses: game.bonus, bombs: game.bombs } };
    },
    frameRGB() { return surface.frameRGB(); },
    frameDeltaBytes() { return surface.frameDelta(true); },
    framePatches() { return surface.framePatches(); },
    frameDelta() { return surface.frameDelta(); },  // {x, y, w, h, rgb} of what changed since the last call, or null
  };

  if (params.get("mode") === "step") {
    // Lets tests read the rules' state, set up a scene and draw it.
    if (params.get("debug")) window.orchard = { game, pixel, draw: () => draw(game, pixel) };
    // The result's performance comes from performance.js, with game.json, loaded before the first reset (see ../result.js).
    RealtimeResult.load("game.json?v=remap-2").then(info => {
      window.realtimeEnv = RealtimeResult.publish(env, info);
      window.realtimeEnv.reset(Number(params.get("seed") || 0));
    }, e => console.error(`${e.message}: the game needs its game.json in step mode`));
    return;
  }
  // People play through the player, with the same frames and timing as solvers: it takes over this page.
  if (location.protocol !== "file:") {
    const player = document.createElement("script");
    player.src = "../player.js?gameRev=remap-2";
    document.body.append(player);
    return;
  }

  // Opened as a local file: play directly with a 24 fps clock, for development. A press starts a round.
  const emptyAction = () => ({ mouse: null, mouse_down: [], mouse_up: [], keys_down: [], keys_up: [] });
  let pending = emptyAction(), started = false, seed = Number(params.get("seed") || 0);
  function sample(e, buttons = {}) {
    const r = canvas.getBoundingClientRect();
    const mouse = e ? [clamp((e.clientX-r.left)*SIZE/r.width), clamp((e.clientY-r.top)*SIZE/r.height)] : null;
    (pending.pointer_path ??= []).push({mouse, ...buttons});
  }
  let pointer=null;
  canvas.addEventListener("pointermove", e => {
    if (e.pointerId!==pointer && !(pointer===null && e.pointerType==="mouse")) return;
    for (const point of e.getCoalescedEvents?.() || []) sample(point);
    sample(e);
  });
  canvas.addEventListener("pointerdown", e => {
    if (e.button!==0 || pointer!==null || !e.isPrimary) return;
    pointer=e.pointerId;
    canvas.setPointerCapture(pointer);
    if (!started || game.done) {
      started=true;
      env.reset(seed++);
      pending=emptyAction();
    }
    sample(e, {mouse_down:["left"]});
  });
  function release(e) {
    if (pointer===null || (e instanceof PointerEvent && e.pointerId!==pointer)) return;
    sample(e.type==="pointerup" ? e : null, {mouse_up:["left"]});
    const id=pointer;
    pointer=null;
    if (canvas.hasPointerCapture(id)) canvas.releasePointerCapture(id);
  }
  for (const type of ["pointerup","pointercancel","lostpointercapture"])
    canvas.addEventListener(type,release);
  window.addEventListener("blur",release);
  canvas.addEventListener("contextmenu",e=>e.preventDefault());
  env.reset(seed);
  draw(game,pixel,true);
  setInterval(() => {
    if (started && !game.done) env.step(pending);
    pending = emptyAction();
  }, 1000 / FPS);
})();
