// The browser and deterministic replays advance this same model at 24 Hz.
(() => {
  "use strict";
  const FPS = 24, ROUNDS = 12, PERIOD = 84, FIRST = 24;
  const PAIRS_FROM = 8, TOTAL_SHARKS = ROUNDS + (ROUNDS - PAIRS_FROM);
  const LIMIT = FIRST + ROUNDS * PERIOD;
  const BRIEF = "Keep at least one fish safe until the tide turns.\nTap approaching sharks to send them away.\nA missed pulse takes a second to recharge.";

  function mulberry32(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), a | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  class ReefKeeper {
    constructor(seed = 0) { this.reset(seed); }
    reset(seed) {
      this.random = mulberry32(seed);
      this.frame = 0;
      this.repelled = 0;
      this.firstRepel = null;
      this.reached = {};  // the frame wave 5, the first shark marked 2, and wave 9, the first pair, came with a fish safe
      this.done = false;
      this.reason = "";
      this.nextPulse = 0;
      this.sharks = [];
      this.departures = [];
      this.pulse = null;
      this.cursor = [384,384];
      this.wave = 0;
      this.nextArrival = FIRST;
      this.fish = [0,1,2].map(id => {
        const x = this.roll(200,555), y = 240 + id*115 + this.roll(-24,24);
        return {id,x,y,face:x<384?1:-1, fromX:x,fromY:y,toX:x,toY:y,leg:0,length:0};
      });
    }
    get score() { return this.done && this.fish.length ? TOTAL_SHARKS : this.repelled; }
    // The milestones of game.json, in its order: each the frame it was first reached, or null.
    get milestones() {
      return {first_repel: this.firstRepel, wave_5: this.reached.wave_5 ?? null, wave_9: this.reached.wave_9 ?? null,
        protected: this.done && this.fish.length ? this.frame : null};
    }
    roll(low,high) { return low + Math.floor(this.random()*(high-low+1)); }
    swim() {
      for (const fish of this.fish) {
        if (fish.leg === fish.length) {
          fish.fromX = fish.x;
          fish.fromY = fish.y;
          fish.toX = fish.x < 384 ? this.roll(434,628) : this.roll(140,334);
          fish.toY = this.roll(175,587);
          fish.length = this.roll(125,215);
          fish.leg = 0;
          fish.face = Math.sign(fish.toX-fish.x);
        }
        const t = ++fish.leg / fish.length;
        fish.x = Math.round(fish.fromX + (fish.toX-fish.fromX)*t);
        fish.y = Math.round(fish.fromY + (fish.toY-fish.fromY)*t);
      }
    }
    release(index) {
      const target = this.fish[Math.floor(this.random() * this.fish.length)];
      const side = this.random() < 0.5 ? 1 : -1;
      const tough = index === 4 || index === 6 || index >= PAIRS_FROM;
      this.spawn(index, target, side, tough);
      if (index >= PAIRS_FROM) {
        const others = this.fish.filter(fish => fish !== target);
        const secondTarget = others.length ? others[this.roll(0,others.length-1)] : target;
        this.spawn(index, secondTarget, -side, false);
      }
    }
    spawn(index, target, side, tough) {
      const inset = this.roll(74,116);
      const x = side === 1 ? inset : 768-inset;
      const y = 160 + Math.floor(this.random() * 428);
      this.sharks.push({x, y, startX:x, startY:y, face:side, target, tough, hitsLeft:tough ? 2 : 1,
        bend:Math.floor(this.random() * 117) - 58,
        duration:index < 2 ? this.roll(70,76) : tough ? this.roll(58,66) :
          index < 6 ? this.roll(54,64) : this.roll(44,52), age:0});
    }
    approach(s) {
      const t = ++s.age / s.duration;
      s.x = Math.round(s.startX + (s.target.x - s.startX) * t);
      s.y = Math.round(s.startY + (s.target.y - s.startY) * t + 4 * t * (1-t) * s.bend);
      if (s.age === s.duration) {
        this.fish = this.fish.filter(f => f !== s.target);
        this.leave(s, true);
        if (!this.fish.length) { this.done = true; this.reason = "School lost"; }
      }
    }
    leave(shark, caught=false) {
      this.departures.push({x:shark.x, y:shark.y, face:-shark.face, caught, at:this.frame});
      this.sharks = this.sharks.filter(other => other !== shark);
    }
    tap() {
      if (this.frame < this.nextPulse) return;
      const [x,y] = this.cursor;
      let target = null, nearest = Infinity;
      for (const shark of this.sharks) {
        const distance = ((x-shark.x)/79) ** 2 + ((y-shark.y)/53) ** 2;
        if (distance <= 1 && distance < nearest) { nearest = distance; target = shark; }
      }
      if (target) {
        target.hitsLeft--;
        if (!target.hitsLeft) { this.repelled++; this.firstRepel ??= this.frame + 1; this.leave(target); }
      } else this.nextPulse = this.frame + FPS;
      this.pulse = {x,y,at:this.frame,hit:Boolean(target), needsFollowup:Boolean(target?.hitsLeft)};
    }
    step(action = {}) {
      if (this.done) return;
      if (action.mouse) this.cursor = action.mouse;
      if (action.mouse_down?.includes("left")) this.tap();
      this.frame++;
      this.swim();
      this.departures = this.departures.filter(d => this.frame-d.at < 32);
      for (const shark of this.sharks) {
        this.approach(shark);
        if (this.done) break;
      }
      if (this.wave < ROUNDS && this.frame === this.nextArrival) {
        // Every shark of the waves before has been sent away or has caught its fish by now.
        if (this.fish.length && (this.wave === 4 || this.wave === PAIRS_FROM)) this.reached["wave_" + (this.wave + 1)] = this.frame;
        this.release(this.wave++);
        this.nextArrival = FIRST + this.wave * PERIOD + this.roll(0,this.wave < 2 ? 5 : 17);
      }
      if (this.frame === LIMIT && this.fish.length) { this.done = true; this.reason = "Reef protected"; }
    }
  }
  if (typeof module !== "undefined" && module.exports) { module.exports = {ReefKeeper, FPS, LIMIT, BRIEF}; return; }
  startReefPlayer(ReefKeeper, FPS, LIMIT, BRIEF);
})();
