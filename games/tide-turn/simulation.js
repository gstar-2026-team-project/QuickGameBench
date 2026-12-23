"use strict";

const TIDE_LIMIT = 45 * 24;
const STAGE_START = [0, 5, 7];
const GOAL_BITES = 8;
const SHARK_WARNING = 24;
const SHARK_WIDTH = 228;
const SPECIES = ["minnow", "striped", "grouper"];
const FISH_WIDTH = { minnow: 52, striped: 96, grouper: 148 };
const PLAYER_WIDTH = [76, 122, 182];
const clamp = (n, low, high) => Math.min(high, Math.max(low, n));

function tideRandom(seed) {
  let value = seed >>> 0;
  return () => {
    value = (Math.imul(value, 1664525) + 1013904223) >>> 0;
    return value / 4294967296;
  };
}

class TideRound {
  constructor(seed) {
    const random = tideRandom(seed);
    this.frame = this.score = this.stage = this.protection = 0;
    this.hearts = 3;
    this.reason = null;
    this.player = { x: 285, y: 380, facing: 1 };
    this.target = null;
    this.notice = null;
    this.milestones = { first_bite: null, rush_warning: null, first_growth: null, second_growth: null, grouper: null };
    const school = [
      ["minnow", 375, 370], ["minnow", 425, 340], ["minnow", 488, 392],
      ["minnow", 210, 243], ["minnow", 310, 208], ["minnow", 448, 520], ["minnow", 521, 548],
      ["striped", 145, 485], ["striped", 598, 230], ["striped", 655, 475],
      ["grouper", 570, 165],
    ];
    this.fish = school.map(([kind, x, y]) => {
      const heading = random() > 0.5 ? 1 : -1;
      return { kind, x: x + (random() - 0.5) * 70, y: y + (random() - 0.5) * 44,
        vx: heading, vy: 0, heading, phase: random() * 6.28, eaten: false };
    });
    this.grouper = this.fish.find(fish => fish.kind === "grouper");
    this.random = random;
    this.shark = null;
    this.rush = null;
  }

  scheduleShark(warningFrame) {
    const facing = this.random() < 0.5 ? -1 : 1;
    const y = 180 + 380 * this.random();
    const endY = clamp(y + (this.random() - 0.5) * 220, 155, 580);
    const duration = 140;
    const entryX = facing > 0 ? -SHARK_WIDTH / 2 : 768 + SHARK_WIDTH / 2;
    this.shark = { facing, entryX, startY: y, endY, x: entryX, y, duration,
      warningFrame, entryFrame: warningFrame + SHARK_WARNING };
  }

  moveShark() {
    const shark = this.shark;
    if (!shark || this.frame < shark.entryFrame) return;
    const t = (this.frame - shark.entryFrame) / shark.duration;
    if (t > 1) {
      this.scheduleShark(this.frame + 72 + Math.floor(this.random() * 49));
      return;
    }
    shark.x = shark.entryX + shark.facing * t * (768 + SHARK_WIDTH);
    shark.y = shark.startY + (shark.endY - shark.startY) * t;
  }

  startRush() {
    const fish = this.grouper, p = this.player;
    // Aim once using the swimmer's current heading. Steering after the cue dodges the rush.
    const dx = clamp(p.x + p.vx * 9, 20, 748) - fish.x;
    const dy = clamp(p.y + p.vy * 9, 140, 600) - fish.y;
    const distance = Math.hypot(dx, dy);
    this.rush = { launch: this.frame + 12, end: this.frame + 42,
      vx: distance ? 11 * dx / distance : 11 * fish.heading, vy: distance ? 11 * dy / distance : 0 };
  }

  updateFish(fish) {
    const { frame, player } = this;
    const dx = player.x - fish.x, dy = player.y - fish.y;
    const distance = Math.max(1, Math.hypot(dx, dy));
    const edible = FISH_WIDTH[fish.kind] < PLAYER_WIDTH[this.stage];
    let vx = fish.heading * (fish.kind === "minnow" ? 1.7 : 1.3);
    let vy = Math.sin(frame / 27 + fish.phase) * 1.35;
    const rush = fish === this.grouper && this.rush;
    if (fish.escapeUntil > frame) {
      vx = fish.escapeX;
      vy = fish.escapeY;
    } else if (rush && frame < rush.end) {
      const windingUp = frame < rush.launch;
      vx = windingUp ? 0 : rush.vx;
      vy = windingUp ? 0 : rush.vy;
      fish.vx = vx;
      fish.vy = vy;
      fish.facing = Math.sign(rush.vx) || fish.heading;
    } else if (edible && distance < (fish.kind === "grouper" ? 245 : 105)) {
      const speed = fish.kind === "grouper" ? 4.0 : 2.8;
      vx = -dx / distance * speed;
      vy = -dy / distance * speed;
    } else if (!edible && frame > 60 && distance < 215) {
      const speed = this.protection ? -3.1 : 2.3;
      vx = dx / distance * speed;
      vy = dy / distance * speed;
    }
    fish.vx += (vx - fish.vx) * 0.18;
    fish.vy += (vy - fish.vy) * 0.18;
    const margin = FISH_WIDTH[fish.kind] / 2 + 5;
    fish.x = clamp(fish.x + fish.vx, margin, 768 - margin);
    fish.y = clamp(fish.y + fish.vy, 148, 599);
    if (fish.x <= margin + 1) fish.heading = 1;
    if (fish.x >= 767 - margin) fish.heading = -1;
    if (Math.abs(fish.vx) > 0.2) fish.facing = Math.sign(fish.vx);
  }

  eat(fish) {
    fish.eaten = true;
    if (fish.kind !== SPECIES[this.stage]) return;
    this.score++;
    const checkpoint = { 1: "first_bite", 2: "rush_warning", [STAGE_START[1]]: "first_growth", [STAGE_START[2]]: "second_growth", [GOAL_BITES]: "grouper" }[this.score];
    if (checkpoint) this.milestones[checkpoint] = this.frame;
    if (this.score === 2) this.startRush();
    if (this.score === STAGE_START[this.stage + 1]) {
      this.stage++;
      const margin = PLAYER_WIDTH[this.stage] / 2 + 2;
      this.player.x = clamp(this.player.x, margin, 768 - margin);
      this.player.y = clamp(this.player.y, 92 + margin * 0.7, 637 - margin * 0.7);
      if (this.stage === 1) this.scheduleShark(this.frame);
      if (this.stage === 2) { this.rush = null; this.startleGrouper(); }
      this.notice = { id: "growth", until: this.frame + 34 };
    }
    if (this.score === GOAL_BITES) this.reason = "clear";
  }

  startleGrouper() {
    const fish = this.grouper;
    // Pick an escape direction with room to swim, including at a reef edge.
    const corners = [[84, 149], [684, 149], [84, 598], [684, 598]];
    const exits = corners.map(([x, y]) => {
      const dx = x - fish.x, dy = y - fish.y, length = Math.max(1, Math.hypot(dx, dy));
      const travel = Math.min(195, length);
      const clearance = Math.hypot(fish.x + travel * dx / length - this.player.x,
        fish.y + travel * dy / length - this.player.y);
      return { vx: 18 * dx / length, vy: 18 * dy / length, clearance };
    });
    const exit = exits.reduce((best, next) => best.clearance >= next.clearance ? best : next);
    fish.vx = fish.escapeX = exit.vx;
    fish.vy = fish.escapeY = exit.vy;
    fish.escapeUntil = this.frame + 14;

  }

  takeHit() {
    if (this.protection || this.reason) return;
    this.hearts--;
    this.protection = 58;
    this.notice = { id: "hit", until: this.frame + 28 };
    if (this.hearts === 0) this.reason = "caught";
  }

  step(action = {}) {
    if (this.reason) return;
    this.frame++;
    this.protection = Math.max(0, this.protection - 1);
    if (Array.isArray(action.mouse) && action.mouse.length === 2 && action.mouse.every(Number.isFinite)) {
      this.target = action.mouse.slice();
    }
    const p = this.player;
    const margin = PLAYER_WIDTH[this.stage] / 2 + 2;
    const dx = this.target ? clamp(this.target[0], margin, 768 - margin) - p.x : 0;
    const dy = this.target ? clamp(this.target[1], 92 + margin * 0.7, 637 - margin * 0.7) - p.y : 0;
    const distance = Math.hypot(dx, dy);
    const speed = Math.min(8.5, distance);
    p.vx = speed ? dx / distance * speed : 0;
    p.vy = speed ? dy / distance * speed : 0;
    if (speed > 0) {
      p.x += p.vx;
      p.y += p.vy;
      if (Math.abs(dx) > 1.5) p.facing = Math.sign(dx);
    }
    for (const fish of this.fish) if (!fish.eaten) this.updateFish(fish);
    this.moveShark();
    // Resolve bites against the size at the start of contact. A growth spurt
    // gives the newly edible school until the following frame to react.
    const width = PLAYER_WIDTH[this.stage];
    for (const fish of this.fish) {
      if (fish.eaten || this.reason) continue;
      const reach = (width + FISH_WIDTH[fish.kind]) * 0.34;
      const touching = Math.hypot((p.x - fish.x) / reach, (p.y - fish.y) / (reach * 0.62)) <= 1;
      // A catch starts after the grouper breaks away from its old encounter.
      if (!touching || fish.escapeUntil > this.frame) continue;
      if (FISH_WIDTH[fish.kind] < width) {
        if (this.target) this.eat(fish);
      } else if (width === PLAYER_WIDTH[this.stage]) {
        this.takeHit();
      }
    }
    const shark = this.shark;
    if (shark && this.frame >= shark.entryFrame) {
      // A narrow body ellipse keeps the fins and the warning shadow safe to graze.
      const reachX = 84 + PLAYER_WIDTH[this.stage] * 0.32;
      const reachY = 16 + PLAYER_WIDTH[this.stage] * 0.16;
      if (Math.hypot((p.x - shark.x) / reachX, (p.y - shark.y) / reachY) <= 1) {
        this.takeHit();
      }
    }
    if (!this.reason && this.frame >= TIDE_LIMIT) this.reason = "timeout";
  }
}
