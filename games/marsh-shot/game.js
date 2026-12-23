(() => {
  "use strict";
  const SIZE = 768, FPS = 24, ROUND_FRAMES = 40 * FPS, ATTEMPT_FRAMES = 5 * FPS;
  const WAVES = [
    {birds: ["slow"], points: 5},
    {birds: ["fast"], points: 10},
    {birds: ["fast", "fast"], points: 20},
    {birds: ["veryFast"], points: 25},
    {birds: ["veryFast", "fast"], points: 40},
  ];
  const {planEntrances, planWave, HALF_W, HALF_H, GRASS} = typeof module !== "undefined" && module.exports
    ? require("./flights.js") : window.MarshFlights;
  const START_MESSAGE = "Click to shoot down the birds.";
  const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));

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

  class MarshShot {
    get secondsLeft() { return Math.ceil((ROUND_FRAMES - this.frame) / FPS); }
    get waveNumber() { return Math.min(this.wavesCleared + 1, WAVES.length); }
    get waveCount() { return WAVES.length; }

    reset(seed) {
      this.random = mulberry32(seed);
      this.frame = 0;
      this.score = 0;
      this.wavesCleared = 0;
      this.milestones = Object.fromEntries(WAVES.map((_, i) => ["wave_" + (i + 1), null]));
      this.nextBirdId = 1;
      this.aim = [384, 384];
      this.flash = null;
      this.done = false;
      this.entrances = [];
      this.startWave();
      this.entrances = planEntrances(this.random, this.flight[0].x / 5);
    }

    startWave() {
      const speeds = WAVES[this.wavesCleared].birds;
      const entrance = this.entrances[this.wavesCleared - 1];
      this.flight = planWave(speeds, this.random, ATTEMPT_FRAMES, this.nextBirdId, entrance);
      this.nextBirdId += speeds.length;
      this.startAttempt(false);
    }

    startAttempt(replaying) {
      this.ducks = this.flight.map(bird => ({...bird}));
      this.age = 0;
      this.shells = 3;
      this.replaying = replaying;
    }

    shoot() {
      const [x, y] = this.aim;
      const hit = this.ducks.findLast(d => {
        const dx = x - Math.round(d.x / 5), dy = y - Math.round(d.y / 5);
        return d.phase === "flying" && dx >= -HALF_W && dx < HALF_W && dy >= -HALF_H && dy < HALF_H;
      });
      if (hit) {
        hit.phase = "hit";
        hit.hitFrame = this.frame;
      }
      this.shells--;
      this.flash = {x, y, hit: Boolean(hit), end: this.frame + 4};
    }

    step(action = {}) {
      if (this.done) return;
      this.frame++;
      if (this.flash && this.frame >= this.flash.end) this.flash = null;
      if (action.mouse) this.aim = action.mouse.map(v => clamp(Math.round(v), 0, SIZE - 1));
      if (action.mouse_down?.includes("left")) this.shoot();
      const cleared = this.ducks.every(bird => bird.phase === "hit");
      if (cleared) {
        this.score += WAVES[this.wavesCleared].points;
        this.wavesCleared++;
        this.milestones["wave_" + this.wavesCleared] = this.frame;
      }
      this.done = this.wavesCleared === WAVES.length || this.frame >= ROUND_FRAMES;
      if (this.done) return;
      if (cleared) return this.startWave();
      if (++this.age >= ATTEMPT_FRAMES || this.shells === 0) return this.startAttempt(true);
      for (const bird of this.ducks) {
        if (bird.phase === "flying") Object.assign(bird, bird.path[this.age]);
        else {
          bird.x += bird.facing * 6;
          bird.y -= 6;
        }
      }
    }
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {MarshShot, mulberry32, HALF_W, HALF_H, GRASS};
    return;
  }

  const params = new URLSearchParams(location.search);
  const revision = new URL(document.currentScript.src).search;
  if (params.get("mode") !== "step" && location.protocol !== "file:") {
    const player = document.createElement("script");
    player.src = "../player.js?gameRev=" + encodeURIComponent(new URLSearchParams(revision).get("v"));
    document.body.append(player);
    return;
  }
  const canvas = document.querySelector("canvas");
  const surface = new Storybook.Surface(canvas);
  const paint = createMarshPainter(surface);
  const game = new MarshShot();
  let changed;
  const env = {
    fps: FPS, size: SIZE,
    reset(seed = 0) {
      game.reset(seed);
      surface.resetDelta();
      paint(game);
      changed = true;
      return this.state();
    },
    step(action) {
      if (game.done) changed = false;
      else {
        game.step(action);
        changed = paint(game);
      }
      return this.state();
    },
    state() { return {frame:game.frame, score:game.score, done:game.done, milestones:{...game.milestones}, gameplay:{waves_cleared:game.wavesCleared}, changed}; },
    frameRGB() { return surface.frameRGB(); },
    frameDelta() { return surface.frameDelta(); },
    frameDeltaBytes() { return surface.frameDelta(true); },
  };
  let seed = Number(params.get("seed") || 0);
  if (params.get("mode") === "step") {
    RealtimeResult.load("game.json" + revision).then(info => {
      window.realtimeEnv = RealtimeResult.publish(env, info);
    });
    return;
  }

  let pending = {}, started = false;
  function move(event) {
    const r = canvas.getBoundingClientRect();
    pending.mouse = [Math.round((event.clientX-r.left)*SIZE/r.width),
                     Math.round((event.clientY-r.top)*SIZE/r.height)];
  }
  canvas.addEventListener("pointermove",move);
  canvas.addEventListener("pointerdown", event => {
    if(event.button !== 0) return;
    move(event);
    if (!started || game.done) {
      started = true;
      env.reset(seed++);
    } else pending.mouse_down = ["left"];
  });
  canvas.addEventListener("pointerup",event => { if(event.button===0) pending.mouse_up = ["left"]; });
  canvas.addEventListener("contextmenu",event => event.preventDefault());
  env.reset(seed);
  paint(game,START_MESSAGE);
  setInterval(() => {
    if (started && !game.done) {
      env.step(pending);
      if(game.done) paint(game,"Click to play again");
    }
    pending = {};
  },1000/FPS);
})();
