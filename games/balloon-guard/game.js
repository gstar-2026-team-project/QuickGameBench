// Balloon Guard: original sprites and deterministic fixed-step gameplay.
(() => {
  "use strict";
  const FPS = 24, SIZE = 768, LIMIT = 60 * FPS;
  const HEARTS = 3, ARROW_CAPACITY = 2, RELOAD_TICKS = 36;
  const ROCK_SPEED = 7, BASKET_X = 680;
  const NEAR = 500, FAR = 166, SECOND_FAR = 284;
  const WAVES = [
    {columns: [NEAR], armed: false},
    {columns: [NEAR, FAR], armed: false},
    {columns: [FAR], armed: true},
    {columns: [FAR, SECOND_FAR], armed: true},
    {columns: [NEAR, FAR, SECOND_FAR], armed: true},
  ];
  const HIT_RADIUS = 24;
  const RUNGS = Object.freeze([590, 458, 326, 194]); // Leave room to pass at both ends.
  const SWIPE_REACH = 26, WINDUP_TICKS = 8, CLIMB_SPEED = 8;
  // The HUD covers the canvas above and below this strip.
  const FIELD_TOP = 88, FIELD_BOTTOM = 704;
  const TROOP_FEET = 48, ENVELOPE_TOP = 22;
  const ENTRY_Y = FIELD_TOP - TROOP_FEET, EXIT_Y = FIELD_BOTTOM + ENVELOPE_TOP;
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

  class Game {
    reset(seed) {
      const random = mulberry32(seed);
      this.waves = WAVES.map(({columns, armed}) => columns.map((column, slot) => ({
        x: column + Math.floor(random() * 25),
        y: ENTRY_Y - Math.floor(random() * 8),
        speed: armed ? 3 + Math.floor(random() * 2) : 3,
        drift: armed ? Math.floor(random() * 3) - 1 : 0,
        red: random() < 0.5,
        arc: random() < 0.5 ? 0 : 22 + Math.floor(random() * 17),
        delay: slot * (16 + Math.floor(random() * 6)),
        armed,
      })));
      this.frame = 0; this.done = false; this.reason = "";
      this.milestones = {first_pop: null, goal: null};
      this.held = new Set();
      this.railPosition = 48;
      this.health = HEARTS;
      this.wavesCleared = 0;
      this.feedback = "";
      this.falling = [];
      this.rocks = [];
      this.arrowsReady = ARROW_CAPACITY;
      this.reloadTicks = 0;
      this.climbers = [];
      this.lastHit = -Infinity;
      this.lastSwipeY = null;
      this.startWave(12);
    }

    startWave(delay) {
      this.wave = this.wavesCleared + 1;
      this.releaseFrame = this.frame + delay;
      this.next = 0;
      this.balloons = [];
      this.arrows = [];
      this.nextAutoShot = this.frame;
    }

    loseHeart(swipeY = null) {
      this.health--;
      this.lastHit = this.frame;
      this.lastSwipeY = swipeY;
      this.climbers.length = 0;
    }

    moveClimbers() {
      for (const climber of this.climbers) {
        climber.y = Math.max(climber.rungY, climber.y - CLIMB_SPEED);
        if (climber.y !== climber.rungY) continue;
        const inReach = Math.abs(this.y - climber.y) <= SWIPE_REACH;
        if (inReach && !climber.inReach && this.frame > climber.swipeAt) {
          climber.swipeAt = this.frame + WINDUP_TICKS;
        }
        if (inReach && this.frame === climber.swipeAt) {
          this.loseHeart(climber.rungY);
          return;
        }
        climber.inReach = inReach;
      }
    }

    step(action) {
      if (this.done) return;
      const pressed = new Set(action.keys_down || []);
      const firePressed = pressed.has(" ") && (!this.held.has(" ") || (action.keys_up || []).includes(" "));
      for (const key of action.keys_down || []) this.held.add(key);
      for (const key of action.keys_up || []) this.held.delete(key);
      const active = key => this.held.has(key) || pressed.has(key);
      const direction = active("ArrowUp") ? -1 : Number(active("ArrowDown"));
      // Half NES pixels: the 112-pixel rail moves 2.5 NES pixels per 24 Hz step.
      this.railPosition = Math.max(0, Math.min(224, this.railPosition + direction * 5));
      if (this.reloadTicks > 0) {
        this.reloadTicks--;
        if (this.reloadTicks === 0) this.arrowsReady = ARROW_CAPACITY;
      }
      if (this.arrowsReady > 0 && (firePressed || (active(" ") && this.frame >= this.nextAutoShot))) {
        this.arrows.push({x: 660, y: this.y});
        this.arrowsReady--;
        if (this.arrowsReady === 0) this.reloadTicks = RELOAD_TICKS;
        this.nextAutoShot = this.frame + FPS;
      }
      this.frame++;
      const group = this.waves[this.wave - 1];
      const drop = group[this.next];
      if (drop && this.frame >= this.releaseFrame + drop.delay) {
        this.balloons.push({...drop, release: this.frame, thrown: false});
        this.next++;
        this.feedback = "";
      }
      for (const troop of this.falling) {
        if (this.frame - troop.hitFrame > 12) troop.y += 18;
      }
      this.falling = this.falling.filter(troop => troop.y + 24 < FIELD_BOTTOM);
      for (const balloon of this.balloons) {
        balloon.y += balloon.speed;
        // Later carriers can sway eighteen pixels either side of their entry column.
        const phase = (this.frame - balloon.release) % 72;
        balloon.x += balloon.drift * (phase < 18 || phase >= 54 ? 1 : -1);
        if (!balloon.armed || balloon.thrown || this.rocks.length ||
            balloon.y < FIELD_TOP + ENVELOPE_TOP || balloon.y >= FIELD_BOTTOM - TROOP_FEET) continue;
        const x = balloon.x + 12, y = balloon.y + 36;
        this.rocks.push({x, y, originX: x, originY: y, targetY: this.y,
          arc: balloon.arc, start: this.frame});
        balloon.thrown = true;
      }
      this.arrows = this.arrows.filter(arrow => {
        const oldX = arrow.x;
        arrow.x -= 30;
        const crosses = (left, right) => arrow.x - 24 <= right && oldX >= left;
        const touched = this.balloons.filter(b =>
          Math.abs(b.y - arrow.y) <= 24 && crosses(b.x - 27, b.x + 27));
        const hit = touched.sort((a, b) => b.x - a.x)[0];
        if (hit) {
          this.balloons = this.balloons.filter(b => b !== hit);
          this.falling.push({x: hit.x, y: hit.y, hitFrame: this.frame});
          this.milestones.first_pop ??= this.frame;
          return false;
        }
        return arrow.x >= 0;
      });
      if (this.next === group.length && !this.balloons.length) {
        this.wavesCleared++;
        if (this.wavesCleared === WAVES.length) {
          this.milestones.goal = this.frame;
          this.reason = "GOAL REACHED";
          this.done = true;
          return;
        }
        this.feedback = "cleared";
        this.startWave(FPS);
      } else {
        const escaped = this.balloons.filter(b => b.y >= EXIT_Y);
        if (escaped.length) {
          for (const rungY of RUNGS.slice(this.climbers.length, this.climbers.length + escaped.length)) {
            this.climbers.push({y: EXIT_Y, rungY, inReach: false, swipeAt: -Infinity});
          }
          this.feedback = "retry";
          this.startWave(FPS);
        }
      }
      this.rocks = this.rocks.filter(rock => {
        if (rock.start === this.frame) return true;
        rock.x = Math.min(BASKET_X, rock.x + ROCK_SPEED);
        const t = (rock.x - rock.originX) / (BASKET_X - rock.originX);
        rock.y = rock.originY + (rock.targetY - rock.originY) * t - 4 * rock.arc * t * (1 - t);
        if (rock.x < BASKET_X) return true;
        if (Math.abs(this.y - rock.y) <= HIT_RADIUS) {
          this.loseHeart();
        }
        return false;
      });
      this.moveClimbers();
      this.reason = this.health === 0 ? "OUT OF HEARTS" : this.frame >= LIMIT ? "TIME UP" : "";
      this.done = Boolean(this.reason);
    }

    get y() { return 144 + Math.round(496 * this.railPosition / 224); }
    get arrowCapacity() { return ARROW_CAPACITY; }
    get reloadProgress() { return 1 - this.reloadTicks / RELOAD_TICKS; }
    get rungs() { return RUNGS; }
    get secondsLeft() { return Math.ceil((LIMIT - this.frame) / FPS); }
  }
  if (typeof module !== "undefined" && module.exports) { module.exports = {Game}; return; }
  const canvas = document.getElementById("screen");
  const params = new URLSearchParams(location.search);
  const stepMode = params.get("mode") === "step";
  const surface = new Storybook.Surface(canvas, !(stepMode && params.get("output") === "rgb"));
  const paint = createBalloonGuardPainter(surface);
  const game = new Game();
  const emptyAction = () => ({ mouse: null, mouse_down: [], mouse_up: [], keys_down: [], keys_up: [] });

  const env = {
    fps: FPS,
    size: SIZE,
    // The message is shown to the solver when the game starts.
    reset(seed = 0) {
      game.reset(seed);
      surface.resetDelta();
      paint(game);
      return this.state(true);
    },
    step(action) {
      if (game.done) return this.state(false);
      game.step(action ?? {});
      return this.state(paint(game));
    },
    state(changed = false) { return { frame: game.frame, score: game.wavesCleared, milestones: {...game.milestones}, done: game.done, reason: game.reason, changed }; },
    frameRGB() { return surface.frameRGB(); },
    frameDelta() { return surface.frameDelta(); },
    frameDeltaBytes() { return surface.frameDelta(true); },
    framePatches() { return surface.framePatches(); },
  };

  if (stepMode) {
    RealtimeResult.load("game.json?v=remap-2").then(info => {
      window.realtimeEnv = RealtimeResult.publish(env, info);
      env.reset(Number(params.get("seed") || 0));
    });
    return;
  }
  if (location.protocol !== "file:") {
    const player = document.createElement("script");
    player.src = "../player.js?gameRev=remap-2";
    document.body.append(player);
    return;
  }

  // A person plays: keyboard events are collected and applied at the next 1/24 s tick,
  // and the game advances whether or not a key was pressed.
  const GAME_KEYS = new Set(["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", " ", "z", "Z", "x", "X"]);
  let pending = emptyAction();
  let started = false;
  window.addEventListener("keydown", e => {
    if (GAME_KEYS.has(e.key) || e.key === "Enter") e.preventDefault();
    if (e.repeat) return;
    if (!started || (game.done && e.key === "Enter")) {
      if (e.key === "Enter") { started = true; game.reset(Number(params.get("seed") ?? 5)); pending = emptyAction(); }
      return;
    }
    pending.keys_down.push(e.key);
  });
  window.addEventListener("keyup", e => { if (started) pending.keys_up.push(e.key); });
  window.addEventListener("blur", () => { pending.keys_up.push(...game.held); });

  game.reset(0);
  paint(game, true);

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
    if (n) paint(game);
  }
  requestAnimationFrame(loop);

})();
