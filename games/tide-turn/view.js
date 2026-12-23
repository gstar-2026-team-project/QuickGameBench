"use strict";

class TideView {
  constructor(canvas, reef, sheet, atlas) {
    this.ctx = canvas.getContext("2d", { alpha: false, willReadFrequently: true });
    this.reef = reef;
    this.sheet = sheet;
    this.atlas = atlas;
  }

  sprite(key, x, y, facing = 1) {
    const ctx = this.ctx;
    const [sx, sy, w, h] = this.atlas[key];
    x = Math.round(x); y = Math.round(y);
    if (facing < 0) ctx.setTransform(-1, 0, 0, 1, 2 * x + w, 0);
    ctx.drawImage(this.sheet, sx, sy, w, h, x, y, w, h);
    if (facing < 0) ctx.resetTransform();
  }

  center(key, x, y, facing = 1) {
    const [, , w, h] = this.atlas[key];
    this.sprite(key, x - w / 2, y - h / 2, facing);
  }

  banner(key, x, y, color) {
    const [, , w, h] = this.atlas[key];
    const ctx = this.ctx;
    ctx.fillStyle = color;
    ctx.fillRect(Math.round(x - w / 2) - 8, Math.round(y - h / 2) - 4, w + 16, h + 8);
    this.center(key, x, y);
  }

  draw(round) {
    const ctx = this.ctx;
    ctx.drawImage(this.reef, 0, 0);
    const phase = Math.floor(round.frame / 4) % 4;
    const shark = round.shark;
    if (shark && round.frame >= shark.warningFrame) {
      if (round.frame < shark.entryFrame) {
        const elapsed = round.frame - shark.warningFrame;
        const edge = shark.facing > 0 ? 0 : 768;
        this.center("sharkShadow", edge + shark.facing * (15 + elapsed * 2), shark.y, shark.facing);
        this.banner("sharkWarning", edge + shark.facing * 84, shark.y - 44, "#073747");
      } else {
        this.center("shark" + phase, shark.x, shark.y, shark.facing);
      }
    }
    for (const [i, fish] of round.fish.entries()) {
      if (fish.eaten) continue;
      if (fish.escapeUntil > round.frame) {
        ctx.fillStyle = "#a1dee8";
        for (let j = 1; j <= 3; j++) {
          ctx.fillRect(Math.round(fish.x - fish.vx * (3 + j)), Math.round(fish.y - fish.vy * (3 + j)), 7 - j, 3);
        }
      }
      const bracing = fish === round.grouper && round.rush && round.frame < round.rush.launch;
      const swimPhase = bracing ? round.frame % 4 : (phase + i) % 4;
      this.center(fish.kind + swimPhase, fish.x, fish.y, fish.facing || fish.heading);
      if (bracing) this.banner("rushWarning", fish.x, fish.y - 57, "#073747");
    }
    const p = round.player;
    const hero = "player" + round.stage + phase;
    // A pale wake indicates hit protection while the fish remains visible.
    if (round.protection) {
      ctx.fillStyle = "#b4efeb";
      for (let i = 0; i < 4; i++) {
        const trail = (round.frame * 2 + i * 8) % 32;
        ctx.fillRect(Math.round(p.x - p.facing * (PLAYER_WIDTH[round.stage] / 2 + trail)), Math.round(p.y + i * 3 - 6), 3, 3);
      }
    }
    this.center(hero, p.x, p.y, p.facing);
    const cueY = Math.max(100, p.y - this.atlas[hero][3] / 2 - 14);
    if (round.notice && round.frame < round.notice.until) {
      this.banner(round.notice.id === "growth" ? "notice0" : "notice1", clamp(p.x, 110, 658), cueY, "#073747");
    } else if (round.frame < 76) {
      this.banner("you", p.x, cueY, "#c2f6d9");
    }
    for (let i = 0; i < 3; i++) this.sprite(i < round.hearts ? "heart" : "empty", 501 + 32 * i, 45);
    this.center("time" + Math.ceil((TIDE_LIMIT - round.frame) / 24), 692, 57);
    const filled = round.score - STAGE_START[round.stage];
    const needed = (STAGE_START[round.stage + 1] ?? GOAL_BITES) - STAGE_START[round.stage];
    this.center("icon" + SPECIES[round.stage], 79, 691);
    this.sprite("goal" + round.stage, 133, 684);
    const left = 535, width = Math.floor((184 - (needed - 1) * 6) / needed);
    for (let i = 0; i < needed; i++) {
      ctx.fillStyle = i < filled ? "#99f0bf" : "#407582";
      ctx.fillRect(left + i * (width + 6), 688, width, 10);
    }
    if (round.reason) {
      ctx.fillStyle = "#082e40";
      ctx.fillRect(172, 294, 424, 154);
      ctx.fillStyle = "#8ce7bc";
      ctx.fillRect(172, 294, 424, 4);
      this.center("end" + ({ clear: 0, caught: 1, timeout: 2 }[round.reason]), 384, 350);
      this.center("score" + round.score, 384, 407);
    }
  }
}
