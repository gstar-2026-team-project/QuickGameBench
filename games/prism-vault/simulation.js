const PrismVault = (() => {
  "use strict";
  const FPS = 24,
    GOAL = 5,
    LOCK_HP = 2,
    LANES = [166, 384, 602],
    AIRTIME = 29,
    FLIGHT = 7,
    MAGAZINE_SIZE = 3,
    RELOAD_FRAMES = 2 * FPS,
    TRAVEL = 19,
    TIME_LIMIT = FPS * 60;
  const BRIEF =
    "Shoot the marked targets to open five gates.\nAim with [Left] [Right]. Press [Space] to fire.\nJump with [Up]. Duck with [Down].";

  function makeRooms(seed) {
    let state = seed >>> 0;
    function random(n) {
      state = (state + 0x6d2b79f5) >>> 0;
      let bits = Math.imul(state ^ (state >>> 15), 1 | state);
      bits ^= bits + Math.imul(bits ^ (bits >>> 7), 61 | bits);
      return Math.floor((((bits ^ (bits >>> 14)) >>> 0) / 4294967296) * n);
    }
    const firstLane = ((seed >>> 0) + 1) % LANES.length;
    const barrier = () => random(2) === 0 ? "high" : "low";
    return [null, "high", "low", barrier(), barrier()].map((type, i) => {
      const lane =
        i === 0 ? firstLane : i === 1 ? (firstLane + 2) % 3 : random(3);
      const impact = i === 1 ? 74 : i === 2 ? 68 : 51 + random(32);
      const open = type ? impact + 6 : 0;
      const kinds = i < 3 ? [] : i === 3 ? ["guard"] : [random(2) ? "drum" : "sentry", "guard"];
      const crate = i === 4 && random(2) === 0;
      // The first enemy intercepts shots at the lock until it is cleared.
      const encounters = kinds.map((kind, n) => ({
        kind,
        lane: (lane + n) % LANES.length,
        maxHp: kind === "sentry" ? 2 : 1,
      }));
      return {
        type,
        lane,
        impact,
        open,
        close: open + 39,
        encounters,
        encounterEnd: kinds.length ? 48 : 0,
        crate,
      };
    });
  }
  class Game {
    constructor(seed = 0) {
      this.reset(seed);
    }
    reset(seed) {
      this.rooms = makeRooms(seed);
      this.firstBarrierFrame = new Map();
      this.frame = this.room = this.start = this.cores = 0;
      this.health = 3;
      this.hurtAt = -100;
      this.lane = 1;
      this.x = LANES[1];
      this.jumpAt = -100;
      this.duck = false;
      this.held = new Set();
      this.touch = null;
      this.pointer = null;
      this.nextStep = 0;
      this.bolt = null;
      this.nextShot = 0;
      this.ammo = MAGAZINE_SIZE;
      this.reloadAt = 0;
      this.event = "";
      this.eventAt = -100;
      this.impactX = this.x;
      this.done = false;
      this.enterGate();
    }
    enterGate() {
      this.lockHp = LOCK_HP;
      this.enteredAt = this.frame;
      this.start = this.frame + this.plan.encounterEnd;
      if (this.plan.type && !this.plan.encounterEnd) this.start -= 16;
      this.unlockedAt = null;
      this.shotPending = false;
      this.retry = false;
      this.hazardHit = false;
      this.event = "";
      this.bolt = null;
      this.crate = this.plan.crate;
      this.crateBrokenAt = -100;
      this.actors = this.plan.encounters.map(({ kind, lane, maxHp }, index) => {
        const launch = this.plan.encounterEnd - 22 + index * 3;
        return {
          kind, lane, maxHp, hp: maxHp,
          chaseX: this.room === 3 && kind === "guard" ? LANES[lane] : null,
          aimAt: launch - 9,
          launch,
          contact: launch + 15,
          launched: false,
          connected: false,
          hitAt: -100,
        };
      });
    }
    get encounterTick() {
      return this.frame - this.enteredAt;
    }
    get inEncounter() {
      return (
        this.unlockedAt === null &&
        !this.retry &&
        this.encounterTick < this.plan.encounterEnd
      );
    }
    actorX(actor) {
      if (actor.chaseX !== null) return actor.chaseX;
      const entering =
        actor.kind === "guard" ? Math.max(0, 1 - this.encounterTick / 8) : 0;
      return LANES[actor.lane] + entering * (actor.lane === 0 ? -130 : 130);
    }
    actorInShot(x) {
      return this.actors.find(
        (a) =>
          a.hp > 0 &&
          (a.kind !== "drum" || this.encounterTick <= a.contact) &&
          Math.abs(x - this.actorX(a)) <= 58,
      );
    }
    unlockGate() {
      if (this.crate) {
        this.crate = false;
        this.crateBrokenAt = this.frame;
      }
      this.unlockedAt = this.frame;
      this.cores++;
      this.mark("core");
    }
    get resolved() {
      if (this.unlockedAt !== null) return "core";
      return this.hazardHit ? "hit" : "";
    }
    takeHit() {
      if (this.hazardHit) return;
      this.hazardHit = true;
      this.health--;
      this.hurtAt = this.frame;
      this.mark("hit");
    }
    get age() {
      return this.frame - this.start;
    }
    get plan() {
      return this.rooms[this.room];
    }
    get score() {
      return this.cores / GOAL;
    }
    get height() {
      const t = this.frame - this.jumpAt;
      return t >= 0 && t < AIRTIME
        ? Math.round((110 * 4 * t * (AIRTIME - t)) / (AIRTIME * AIRTIME))
        : 0;
    }
    get travelStep() {
      return this.unlockedAt === null
        ? 0
        : Math.min(TRAVEL, this.frame - this.unlockedAt);
    }
    get phase() {
      if (this.unlockedAt !== null) return "travel";
      if (!this.plan.type) return "open";
      if (this.age < 16) return "enter";
      if (this.age < this.plan.impact) return "warn";
      if (this.age < this.plan.open) return "wave";
      if (this.age < this.plan.close) return "open";
      return "closing";
    }
    get barrierVisible() {
      return !this.inEncounter && (this.phase === "warn" || this.phase === "wave");
    }
    get targetLane() {
      return this.plan.lane;
    }
    get targetX() {
      return LANES[this.targetLane];
    }
    mark(event) {
      this.event = event;
      this.eventAt = this.frame;
    }
    /** @param {{keys_down?:string[],keys_up?:string[],mouse?:number[],mouse_down?:string[],mouse_up?:string[]}} [action] */
    step(action = {}) {
      if (this.done) return;
      const released = new Set(action.keys_up || []),
        fresh = new Set();
      for (const k of action.keys_down || []) {
        if (!this.held.has(k) || released.has(k)) fresh.add(k);
        this.held.add(k);
      }
      for (const k of released) this.held.delete(k);
      if (action.mouse) this.pointer = action.mouse;
      if (
        action.mouse_down?.includes("left") &&
        (!this.touch || action.mouse_up?.includes("left"))
      ) {
        this.touch = pad.keyAt(this.pointer);
        if (this.touch) fresh.add(this.touch);
      }
      if (action.mouse_up?.includes("left")) this.touch = null;
      const down = (k) => fresh.has(k) || this.held.has(k) || this.touch === k;
      const dir = Number(down("ArrowRight")) - Number(down("ArrowLeft"));
      if (
        dir &&
        (fresh.has(dir > 0 ? "ArrowRight" : "ArrowLeft") ||
          this.frame >= this.nextStep)
      ) {
        this.lane = Math.max(0, Math.min(2, this.lane + dir));
        this.nextStep = this.frame + 17;
      }
      this.x +=
        Math.sign(LANES[this.lane] - this.x) *
        Math.min(22, Math.abs(LANES[this.lane] - this.x));
      if (fresh.has("ArrowUp") && this.frame - this.jumpAt >= AIRTIME)
        this.jumpAt = this.frame;
      const airborne = this.frame - this.jumpAt < AIRTIME;
      this.duck = down("ArrowDown") && !airborne;
      for (const actor of this.actors) {
        if (actor.chaseX !== null && actor.hp > 0 && this.unlockedAt === null && this.encounterTick < actor.aimAt) {
          const gap = this.x - actor.chaseX;
          actor.chaseX += Math.sign(gap) * Math.min(26, Math.abs(gap));
        }
      }
      if (this.phase === "wave" && !this.resolved) {
        const safe = this.plan.type === "high" ? this.duck : this.height >= 36;
        if (!safe) {
          this.takeHit();
        }
      }
      // Buffer a tap between loaded shots.
      if (this.ammo === 0 || this.duck || this.unlockedAt !== null) this.shotPending = false;
      else if (fresh.has(" ")) this.shotPending = true;
      if (
        this.ammo > 0 &&
        (down(" ") || this.shotPending) &&
        !this.duck &&
        this.frame >= this.nextShot &&
        this.unlockedAt === null
      ) {
        this.bolt = { frame: this.frame, x: this.x, height: this.height };
        this.shotPending = false;
        this.nextShot = this.frame + 11;
        this.ammo--;
        if (this.ammo === 0) this.reloadAt = this.frame + RELOAD_FRAMES;
      }
      if (this.bolt && this.frame - this.bolt.frame >= FLIGHT) {
        this.impactX = this.bolt.x;
        const actor = this.actorInShot(this.bolt.x);
        if (actor) {
          actor.hp--;
          actor.hitAt = this.frame;
        } else if (Math.abs(this.impactX - this.targetX) <= 58) {
          this.lockHp--;
          if (this.lockHp === 0) this.unlockGate();
          else this.mark("lockHit");
        } else {
          this.mark("miss");
        }
        this.bolt = null;
      }
      // A pulse already fired can reach the runner during door travel.
      if (this.encounterTick <= this.plan.encounterEnd && !this.retry) {
        for (const actor of this.actors) {
          if (
            this.unlockedAt === null &&
            actor.kind !== "drum" &&
            actor.hp > 0 &&
            this.encounterTick === actor.launch
          )
            actor.launched = true;
          if (
            this.encounterTick !== actor.contact ||
            Math.abs(this.x - (actor.chaseX ?? LANES[actor.lane])) > 71
          )
            continue;
          const caught =
            actor.kind === "drum"
              ? actor.hp > 0 && this.height < 38
              : actor.launched && !this.duck;
          if (caught) {
            actor.connected = true;
            if (actor.kind === "drum") {
              actor.hp = 0;
              actor.hitAt = this.frame;
            }
            this.takeHit();
          }
        }
      }
      // Resolve all impacts on this tick before freezing the earned score.
      this.frame++;
      if (this.ammo === 0 && this.frame >= this.reloadAt) this.ammo = MAGAZINE_SIZE;
      if (this.health === 0 || this.frame >= TIME_LIMIT) {
        this.done = true;
      } else if (this.unlockedAt !== null) {
        if (this.frame - this.unlockedAt >= TRAVEL) {
          if (this.cores === GOAL) this.done = true;
          else {
            this.room++;
            this.enterGate();
          }
        }
      } else if (this.plan.type && this.age >= this.plan.close) {
        // Rearm the barrier in this room. Defeated actors stay gone.
        this.retry = true;
        this.start = this.frame - 16;
        this.hazardHit = false;
      }
      if (this.barrierVisible && !this.firstBarrierFrame.has(this.plan.type)) {
        this.firstBarrierFrame.set(this.plan.type, this.frame);
      }
    }
  }
  const pad = typeof module !== "undefined" ? require("./pad.js") : PrismPad;
  return { Game, LANES, FPS, GOAL, BRIEF, FLIGHT, MAGAZINE_SIZE, RELOAD_FRAMES, TIME_LIMIT };
})();
if (typeof module !== "undefined") module.exports = PrismVault;
