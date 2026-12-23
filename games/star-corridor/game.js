// Star Corridor runs the same 24 Hz simulation for the player and research interface.
(() => {
  "use strict";
  const FPS = 24, SIZE = 768, LIMIT = 60 * FPS;
  const POINTS_AFTER_CLEAR = [0, 5, 20, 40, 65, 100];
  const WAVES = 5, HULL = 4, FLIGHT = 120;
  const SHOT_COOLDOWN = 18;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  function mulberry32(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), a | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // Rendering, collision and the engine trail all use the same flight path.
  function position(e, age) {
    if (e.id === 0) return {x:580, y:e.lane};
    const t = clamp(age / FLIGHT, 0, 1);
    const progress = e.kind === "scout" ? t : t + e.turn * 0.9 * t * (1-t);
    let x = 810 - 852 * progress, y = e.lane;
    if (e.kind === "bank") y += e.turn * 72 * Math.sin(t * Math.PI);
    if (e.kind === "weave") y += e.turn * 48 * Math.sin(t * Math.PI * 2);
    if (e.kind === "flank") {
      x = -42 + 852 * progress;
      y += e.turn * 68 * Math.sin(t * Math.PI);
    }
    if (e.kind === "hook") {
      const edge = e.turn > 0 ? 58 : 709;
      x = e.column - 205 * Math.sin(t * Math.PI) + 60 * t;
      y = edge + (e.lane - edge) * Math.sin(t * Math.PI);
    }
    if (e.escort) {
      const spread = clamp(Math.min(age, FLIGHT-age)/10, 0, 1);
      const side = e.lane < 260 ? 1 : e.lane > 515 ? -1 : e.turn;
      x += (e.kind === "flank" ? -54 : 54) * spread;
      y += side * 80 * spread;
    }
    return {x:Math.round(x), y:Math.round(y)};
  }

  function schedule(seed) {
    const random = mulberry32(seed);
    const order = ["bank","hook","flank","weave"];
    let previousBand = -1;
    return Array.from({length:WAVES}, (_, i) => {
      // Draw from the other three bands so successive targets call for a new aim.
      const band = previousBand < 0 ? Math.floor(random()*4) :
        (previousBand + 1 + Math.floor(random()*3)) % 4;
      previousBand = band;
      if (i >= 2 && (i-2)%4 === 0) {
        for (let k=order.length-1; k>0; k--) {
          const j=Math.floor(random()*(k+1));
          [order[k],order[j]]=[order[j],order[k]];
        }
      }
      return {
        id:i, ships:i<2 ? 1 : 2, kind:i<2 ? "scout" : order[(i-2)%4],
        lane:i===0 ? 344 : 177+119*band+Math.floor(random()*51),
        turn:random()<0.5 ? -1 : 1, column:530+Math.floor(random()*115),
        lockAge:26+Math.floor(random()*9),
      };
    });
  }

  class Game {
    reset(seed) {
      this.schedule = schedule(seed);
      this.wave = this.frame = this.escaped = 0;
      this.milestones = Object.fromEntries(this.schedule.map((_, i) => [`wave_${i + 1}`, null]));
      this.reason = ""; this.done = false;
      this.ship = {x:120,y:384}; this.hull = HULL; this.safeUntil = 0;
      this.held = new Set(); this.drag = false; this.pointer = null; this.cooldown = 0;
      this.bursts = [];
      this.damageFrame = -Infinity;
      this.beginWave(false);
      this.fly();
    }

    beginWave(retry) {
      if (retry) {
        this.ship = {...this.entryShip};
        this.hull = this.entryHull;
        this.safeUntil = 0;
      } else {
        this.entryShip = {...this.ship};
        this.entryHull = this.hull;
      }
      this.retry = retry;
      this.release = this.frame + (this.frame === 0 ? 0 : 16);
      this.enemies = [];
      this.bolt = null;
      this.shots = [];
    }

    move(action) {
      const pressed = new Set(action.keys_down || []);
      for (const key of pressed) this.held.add(key);
      for (const key of action.keys_up || []) this.held.delete(key);
      const active = key => pressed.has(key) || this.held.has(key);
      const down = (action.mouse_down || []).includes("left");
      if (down) this.drag = true;
      const pointing = this.drag && (down || !(action.mouse_up || []).includes("left"));
      if (action.mouse) this.pointer = action.mouse;
      let dx = Number(active("ArrowRight")) - Number(active("ArrowLeft"));
      let dy = Number(active("ArrowDown")) - Number(active("ArrowUp"));
      if (pointing && this.pointer) {
        dx = this.pointer[0] - this.ship.x;
        dy = this.pointer[1] - this.ship.y;
        const distance = Math.hypot(dx,dy);
        if (distance > 10) { dx *= 10/distance; dy *= 10/distance; }
      } else {
        const speed = dx && dy ? 7 : 10;
        dx *= speed; dy *= speed;
      }
      this.ship.x = clamp(Math.round(this.ship.x+dx), 30, 738);
      this.ship.y = clamp(Math.round(this.ship.y+dy), 114, 657);
      if ((action.mouse_up || []).includes("left")) this.drag = false;
      if (this.cooldown > 0) this.cooldown--;
      if ((active(" ") || pointing) && !this.cooldown) {
        this.shots.push({x:this.ship.x+25,y:this.ship.y});
        this.cooldown = SHOT_COOLDOWN;
      }
    }

    fly() {
      const drop = this.schedule[this.wave];
      if (this.frame === this.release) {
        const leader = {...drop, escort:false, lock:null};
        this.enemies.push(leader);
        if (drop.ships === 2) this.enemies.push({...leader, escort:true});
      }
      for (const enemy of this.enemies) {
        const age = this.frame - this.release;
        enemy.age = age;
        Object.assign(enemy,position(enemy,age));
        if (!enemy.escort && enemy.id >= 2 && age === enemy.lockAge)
          enemy.lock = {x:this.ship.x, y:this.ship.y};
        if (enemy.lock && age === enemy.lockAge+18) {
          const dx=enemy.lock.x-enemy.x, dy=enemy.lock.y-enemy.y, length=Math.hypot(dx,dy);
          this.bolt = {x:enemy.x,y:enemy.y,vx:length?12*dx/length:-12,vy:length?12*dy/length:0,age:0};
          enemy.lock = null;
        }
      }
    }

    step(action) {
      if (this.done) return;
      this.move(action);
      this.frame++;
      this.fly();
      if (this.bursts.length) this.bursts = this.bursts.filter(b => this.frame - b.frame < 19);
      this.shots = this.shots.filter(shot => {
        const oldX=shot.x;
        shot.x += 29;
        // Each pulse hits the nearest intersected hull.
        let first;
        for (const enemy of this.enemies) {
          if (enemy.x < 0 || enemy.x >= SIZE || Math.abs(shot.y-enemy.y)>18 ||
              oldX-11>enemy.x+20 || shot.x+11<enemy.x-20) continue;
          if (!first || enemy.x<first.x) first=enemy;
        }
        if (!first) return shot.x-14 < SIZE;
        this.bursts.push({x:first.x,y:first.y,frame:this.frame});
        this.enemies.splice(this.enemies.indexOf(first),1);
        return false;
      });
      let impact=false;
      if (this.bolt) {
        const b=this.bolt;
        b.x+=b.vx; b.y+=b.vy; b.age++;
        impact = Math.hypot(b.x-this.ship.x,b.y-this.ship.y) <= 17;
        if (impact || b.age>=60 || b.x<0 || b.x>SIZE || b.y<83 || b.y>684) this.bolt=null;
      }
      if (this.enemies.some(e => Math.abs(this.ship.x-e.x)<26 && Math.abs(this.ship.y-e.y)<20)) impact=true;
      if (impact && this.frame >= this.safeUntil) {
        this.hull--;
        this.damageFrame = this.frame;
        this.safeUntil = this.frame + 30;
      }
      if (this.frame >= this.release) {
        if (this.enemies.length === 0 && this.hull > 0) {
          this.wave++;
          this.milestones[`wave_${this.wave}`] = this.frame;
          if (this.wave === WAVES) this.reason = "MISSION COMPLETE";
          else this.beginWave(false);
        } else if (!this.hull || this.frame - this.release >= FLIGHT) {
          this.escaped += this.enemies.length;
          this.beginWave(true);
        }
      }
      if (!this.reason && this.frame >= LIMIT) this.reason = "PATROL COMPLETE";
      this.done=Boolean(this.reason);
    }

    get score() {return POINTS_AFTER_CLEAR[this.wave];}
    get waveSecondsLeft() {return Math.ceil((FLIGHT - Math.max(0, this.frame - this.release)) / FPS);}
    get maxHull() {return HULL;}
    get secondsLeft() {return Math.ceil((LIMIT-this.frame)/FPS);}
    renderKey() {return this.frame;}
    draw(ctx) {window.starCorridorArt.draw(ctx,this,position);}
  }

  if (typeof module !== "undefined" && module.exports) {module.exports={Game,position};return;}
  window.addEventListener("load", () => {
  const canvas = /** @type {HTMLCanvasElement} */ (document.getElementById("screen"));
  const params = new URLSearchParams(location.search);
  const surface = new Storybook.Surface(canvas, params.get("output") !== "rgb");
  const game = new Game();
  function resetGame(seed) {
    game.reset(seed);
  }
  const emptyAction = () => ({ mouse: null, mouse_down: [], mouse_up: [], keys_down: [], keys_up: [] });

  // The contract a driver (for example interface.browser.BrowserGame) uses in step mode.
  // state().changed is false when the frame is identical to the previous one.
  let lastKey = null;
  const redraw = () => { const key = game.renderKey(); const changed = key !== lastKey; if (changed) { game.draw(surface); lastKey = key; } return changed; };
  const env = {
    fps: FPS,
    size: SIZE,
    reset(seed = 0) {
      resetGame(seed);
      lastKey = null;
      surface.resetDelta();
      return this.state(redraw());
    },
    step(action) { game.step({...emptyAction(), ...action}); return this.state(redraw()); },
    state(changed = false) { return {frame:game.frame, score:game.score, gameplay:{waves_cleared:game.wave}, done:game.done, milestones:{...game.milestones}, changed}; },
    frameRGB() { return surface.frameRGB(); },
    frameDelta() { return surface.frameDelta(); },
    frameDeltaBytes() { return surface.frameDelta(true); },
    framePatches() { return surface.framePatches(); },
  };

  if (params.get("mode") === "step") {
    RealtimeResult.load("game.json?v=remap-2").then(info => {
      window.realtimeEnv = RealtimeResult.publish(env, info);
      window.realtimeEnv.reset(Number(params.get("seed") || 0));
    });
    return;
  }
  // People play through the player, so they see the same H.264 frames as solvers.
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
      if (e.key === "Enter") { started = true; resetGame(Number(params.get("seed") || Date.now() % 1e9)); pending = emptyAction(); }
      return;
    }
    pending.keys_down.push(e.key);
  });
  window.addEventListener("keyup", e => { if (started) pending.keys_up.push(e.key); });
  let localPointer = null;
  function canvasPoint(e) {
    const r=canvas.getBoundingClientRect();
    return [Math.round((e.clientX-r.left)*SIZE/r.width),Math.round((e.clientY-r.top)*SIZE/r.height)];
  }
  canvas.addEventListener("pointerdown", e => {
    if (!started || game.done || e.button !== 0 || localPointer !== null) return;
    localPointer=e.pointerId;canvas.setPointerCapture(localPointer);
    pending.mouse=canvasPoint(e);pending.mouse_down.push("left");
  });
  canvas.addEventListener("pointermove", e => {
    if(e.pointerId===localPointer) pending.mouse=canvasPoint(e);
  });
  function releasePointer() {
    if(localPointer===null)return;
    const id=localPointer;localPointer=null;pending.mouse_up.push("left");
    if(canvas.hasPointerCapture(id))canvas.releasePointerCapture(id);
  }
  for (const type of ["pointerup","pointercancel","lostpointercapture"])
    canvas.addEventListener(type,e=>{if(e instanceof PointerEvent && e.pointerId===localPointer)releasePointer();});
  window.addEventListener("blur", () => {
    if(started) {pending.keys_up.push(...game.held,...pending.keys_down); releasePointer();}
  });

  resetGame(0);
  game.draw(surface);
  window.starCorridorArt.title(surface);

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
    if (n) game.draw(surface);
  }
  requestAnimationFrame(loop);

  }, {once:true});
})();
