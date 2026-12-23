function createVaultArt(surface, buttons) {
  const { plate, atlas, frames } = window.vaultSheets;
  const bytes = value => Uint8Array.fromBase64 ? Uint8Array.fromBase64(value) : value;
  const corridor = createVaultCorridor(Storybook.decodePNG(bytes(plate))),
    sprites = Storybook.sheet(bytes(atlas), { frames });
  const stamp = (key, x, y) =>
    surface.blit(sprites, key, Math.round(x), Math.round(y));
  // The left side of each banner contains just the name or outcome.
  const labels = { ...sprites, frames: {} };
  for (const key of ["high", "low", "patrol", "rolling", "armor", "core"]) {
    labels.frames[key] = { ...frames[key], w: 210 };
  }
  const { projection, worldX, length, runnerDepth, coreHeight } = corridor;
  const corePoint = (x) => projection(worldX(x), coreHeight, length);
  const gold = 0xff68bdff,
    pink = 0xffa274ff,
    mint = 0xffdce768,
    white = 0xfffffff3;
  function rect(x, y, w, h, color) {
    const l = Math.max(0, Math.round(x)),
      r = Math.min(768, Math.round(x + w));
    if (r <= l) return;
    for (
      let j = Math.max(0, Math.round(y));
      j < Math.min(768, Math.round(y + h));
      j++
    )
      surface.words.fill(color, j * 768 + l, j * 768 + r);
  }
  function line(x, y, tx, ty, width, color) {
    const n = Math.max(
      1,
      Math.ceil(
        Math.max(Math.abs(tx - x), Math.abs(ty - y)) / Math.max(1, width / 2),
      ),
    );
    for (let i = 0; i <= n; i++)
      rect(
        x + ((tx - x) * i) / n - width / 2,
        y + ((ty - y) * i) / n - width / 2,
        width,
        width,
        color,
      );
  }
  const fireButton = buttons.find(({ key }) => key === " ");
  function drawAmmo(g) {
    const left = Math.round(fireButton.x + (fireButton.w - (PrismVault.MAGAZINE_SIZE * 13 - 3)) / 2);
    const y = 624;
    const progress = 1 - (g.reloadAt - g.frame) / PrismVault.RELOAD_FRAMES;
    for (let i = 0; i < PrismVault.MAGAZINE_SIZE; i++) {
      const x = left + i * 13;
      const fill = g.ammo === 0 ? progress : Number(i < g.ammo);
      const height = Math.floor(14 * fill);
      rect(x + 2, y, 6, 4, 0xff252731);
      rect(x, y + 3, 10, 17, 0xff252731);
      rect(x + 2, y + 4, 6, 14, 0xff64616b);
      rect(x + 2, y + 18 - height, 6, height, g.ammo === 0 ? mint : gold);
      rect(x + 1, y + 16, 8, 2, fill === 1 ? gold : 0xff989398);
    }
  }
  function polygon(points, color) {
    const ys = points.map((p) => p[1]);
    for (
      let y = Math.max(130, Math.ceil(Math.min(...ys)));
      y <= Math.min(640, Math.floor(Math.max(...ys)));
      y++
    ) {
      const hits = [];
      for (let i = 0; i < points.length; i++) {
        const a = points[i],
          b = points[(i + 1) % points.length];
        if ((a[1] <= y && b[1] > y) || (b[1] <= y && a[1] > y))
          hits.push(a[0] + ((b[0] - a[0]) * (y - a[1])) / (b[1] - a[1]));
      }
      if (hits.length === 2)
        rect(Math.min(...hits), y, Math.abs(hits[1] - hits[0]), 1, color);
    }
  }
  function shadow(x, y, rx, ry, color) {
    for (let dy = -ry; dy <= ry; dy++) {
      const w = rx * Math.sqrt(Math.max(0, 1 - (dy * dy) / (ry * ry)));
      rect(x - w, y + dy, w * 2, 1, color);
    }
  }
  function wave(g, z) {
    const high = g.plan.type === "high",
      h = high ? 0.67 : 0.13,
      col = high ? pink : gold;
    const half = 1.7,
      scale = 280 / z;
    const point = (x, y, d = 0) => projection(x, y, z + d);
    const left = point(-half, h),
      right = point(half, h);
    // Dark contact shadows and solid bases put both ends on the same tile.
    for (const dir of [-1, 1]) {
      const x = dir * (half + 0.08),
        base = point(x, 0);
      shadow(
        base[0],
        base[1],
        0.25 * scale,
        Math.max(2, Math.round(0.036 * scale)),
        0xff252044,
      );
      const l = x - 0.13,
        r = x + 0.13,
        top = h + 0.085;
      polygon(
        [
          point(l, 0, -0.08),
          point(r, 0, -0.08),
          point(r, top, -0.08),
          point(l, top, -0.08),
        ],
        0xff3c4140,
      );
      polygon(
        [
          point(x - dir * 0.13, 0, -0.08),
          point(x - dir * 0.13, 0, 0.12),
          point(x - dir * 0.13, top, 0.12),
          point(x - dir * 0.13, top, -0.08),
        ],
        0xff262d2f,
      );
      polygon(
        [
          point(l, top, -0.08),
          point(r, top, -0.08),
          point(r, top, 0.12),
          point(l, top, 0.12),
        ],
        0xff9fa599,
      );
      const rim = point(l + 0.018, top, -0.085),
        baseFront = point(l + 0.018, 0.035, -0.085);
      rect(
        rim[0],
        rim[1],
        Math.max(1, 0.018 * scale),
        baseFront[1] - rim[1],
        0xffa0a495,
      );
      const hatch = point(x, top * 0.55, -0.086);
      for (let slot = 0; slot < 3; slot++)
        rect(
          hatch[0] - 0.071 * scale,
          hatch[1] + slot * 0.026 * scale,
          0.145 * scale,
          Math.max(1, 0.014 * scale),
          0xff232928,
        );
      const bumper = point(x, 0.055, -0.087);
      rect(
        bumper[0] - 0.113 * scale,
        bumper[1],
        0.226 * scale,
        Math.max(2, 0.036 * scale),
        0xff232928,
      );
      const cap = point(x, h, -0.085),
        w = 0.18 * scale;
      rect(cap[0] - w / 2, cap[1], w, Math.max(2, 0.028 * scale), col);
    }
    const amplitude = Math.max(2, 0.019 * scale);
    const arcs = high ? 2 : 1;
    for (let r = 0; r < arcs; r++) {
      const y = left[1] + r * amplitude * 3;
      for (let i = 0; i < 36; i++) {
        const a = left[0] + ((right[0] - left[0]) * i) / 36,
          b = left[0] + ((right[0] - left[0]) * (i + 1)) / 36;
        const zig = (i % 2 === 0 ? 1 : -1) * amplitude;
        line(a, y + zig, b, y - zig, Math.max(3, 0.031 * scale), col);
        line(a, y + zig, b, y - zig, Math.max(1, 0.012 * scale), white);
      }
    }
  }
  const patrolDepth = 3.55,
    cargoDepth = 3.95;
  function actorDepth(g, a) {
    if (a.kind !== "drum") return patrolDepth;
    const tick = a.hp > 0 ? g.encounterTick : a.hitAt - g.enteredAt;
    const t = tick / a.contact;
    return length - 0.35 + (runnerDepth - length + 0.35) * t;
  }
  function burst(x, y, age, color) {
    for (let i = 0; i < 8; i++) {
      const dx = [1, 0.7, 0, -0.7, -1, -0.7, 0, 0.7][i],
        dy = [0, 0.7, 1, 0.7, 0, -0.7, -1, -0.7][i];
      const rad = 6 + age * 3;
      rect(x + dx * rad - 2, y + dy * rad - 2, 4, 4, color);
    }
  }
  const zoomed = new Map();
  function actorStamp(key, x, y, scale, step) {
    if (scale === 1) {
      stamp(key, x - frames[key].w / 2, y - frames[key].h);
      return;
    }
    const f = frames[key],
      w = Math.round(f.w * scale),
      h = Math.round(f.h * scale);
    if (y - h > 641 || x + w / 2 < 0 || x - w / 2 > 768) return;
    const id = key + ":" + step;
    if (!zoomed.has(id)) {
      const pixels = new Uint32Array(w * h);
      const source = new Uint32Array(
        sprites.data.buffer,
        sprites.data.byteOffset,
        sprites.data.length / 4,
      );
      for (let j = 0; j < h; j++) {
        const start = (f.y + Math.floor((j * f.h) / h)) * sprites.width + f.x;
        for (let i = 0; i < w; i++)
          pixels[j * w + i] = source[start + Math.floor((i * f.w) / w)];
      }
      zoomed.set(id, {
        data: new Uint8Array(pixels.buffer),
        width: w,
        frames: { [key]: { x: 0, y: 0, w, h } },
      });
    }
    surface.blit(zoomed.get(id), key, Math.round(x - w / 2), Math.round(y - h));
  }
  function tag(key, x, y) {
    const w = frames[key].w;
    stamp(
      key,
      Math.max(8, Math.min(760 - w, x - w / 2)),
      Math.max(134, Math.min(605, y)),
    );
  }
  function encounters(g, front) {
    for (const a of g.actors) {
      const tick = g.encounterTick,
        drum = a.kind === "drum",
        age = g.frame - a.hitAt;
      const depth = actorDepth(g, a) - corridor.cameraAdvance(g.travelStep);
      if (depth < 0.6) continue;
      const feet = projection(worldX(g.actorX(a)), 0, depth);
      if (depth <= runnerDepth === front && (!drum || a.hp > 0 || age < 18)) {
        const scaleIndex = Math.max(
          0,
          Math.min(21, Math.round(((48 * (length - 0.35)) / depth - 44) / 5)),
        );
        const scale = drum ? 1 : Math.min(4, patrolDepth / depth);
        const baseKey = drum ? "drum" + scaleIndex : a.kind;
        const { w, h } = frames[baseKey];
        const recoil = a.hp > 0 && age < 6 ? [0, 5, 7, 5, 3, 1][age] : 0;
        let key = baseKey;
        if (!drum && !a.hp)
          key =
            age < 3
              ? a.kind + "Flash"
              : a.kind + "Fall" + Math.min(5, Math.floor((age - 3) / 2));
        else if (!drum && age < 4) key = a.kind + "Flash";
        if (!drum || a.hp > 0) {
          shadow(
            feet[0],
            feet[1],
            w * 0.46 * scale,
            Math.max(2, Math.round(w * 0.055 * scale)),
            0xff352738,
          );
          const bob = drum
            ? Math.floor(tick / 3) % 2
            : a.kind === "guard" && a.hp && tick < 9
              ? tick % 3
              : 0;
          actorStamp(key, feet[0] + recoil, feet[1] - bob, scale, g.travelStep);
        }
        if (a.hp > 0 && drum) {
          rect(
            feet[0] - w * 0.28,
            feet[1] - h * 0.8 + ((tick % 9) / 9) * h * 0.6,
            w * 0.16,
            2,
            0xff82c9fc,
          );
        } else if (a.hp > 0) {
          if (a.maxHp > 1) {
            const x = Math.round(feet[0]) - 44;
            const y = Math.round(feet[1] - h * scale) - 27;
            stamp("healthBar", x, y);
            rect(x + 30, y + 7, 52, 9, 0xff49574d);
            rect(x + 30, y + 7, 52 * a.hp / a.maxHp, 9, 0xff90e399);
          } else if (!g.travelStep) {
            rect(feet[0] - 8, feet[1] - h - 8, 13, 7, 0xff292521);
            rect(feet[0] - 7, feet[1] - h - 7, 11, 5, gold);
          }
          if (tick >= a.aimAt && tick <= a.launch + 2) {
            const size = 3 + Math.round((tick - a.aimAt) * 0.55);
            rect(
              feet[0] - size / 2,
              feet[1] - h * 0.61 - size / 2,
              size,
              size,
              white,
            );
          }
        }
        if (age < 18) {
          const y = feet[1] - h * 0.52;
          if (age < 9) {
            burst(feet[0], y, age, white);
            for (const side of [-1, 1]) {
              const dx = side * (8 + age * 2);
              line(
                feet[0] + dx,
                y - 6 - age,
                feet[0] + dx + side * 7,
                y - 12 - age,
                3,
                gold,
              );
            }
          }
          const label = a.hp
            ? "armorHit"
            : drum
              ? "drumBreak"
              : a.kind === "guard"
                ? "guardDown"
                : "sentryDown";
          if (!a.connected || !drum)
            tag(label, feet[0], feet[1] - h - (a.maxHp > 1 ? 61 : 44) - Math.min(age, 8));
        }
      }
      const shotX = a.chaseX ?? PrismVault.LANES[a.lane];
      const locked = a.chaseX !== null && tick >= a.aimAt;
      if (!front && tick <= a.contact && (a.hp > 0 || a.launched)) {
        const col = locked ? pink : drum ? 0xff6389c9 : 0xffaf76be;
        for (let j = 1; j <= 7; j++) {
          const d = runnerDepth + ((patrolDepth - runnerDepth) * j) / 8;
          const m = projection(worldX(shotX), 0, d);
          const half = locked ? 6 : 2;
          rect(m[0] - half, m[1], half * 2, locked ? 4 : 2, col);
        }
      }
      if (
        a.launched &&
        !a.connected &&
        tick >= a.launch &&
        tick <= a.contact + 2 &&
        front === tick >= a.contact
      ) {
        const t = (tick - a.launch) / (a.contact - a.launch);
        const depth = patrolDepth + (runnerDepth - patrolDepth) * t;
        const pos = projection(worldX(shotX), 0.65, depth);
        const r = Math.round(15 / depth);
        shadow(pos[0], pos[1], r + 3, r + 2, 0xff982995);
        shadow(pos[0], pos[1], r, r, 0xffec76eb);
        rect(pos[0] - 2, pos[1] - 2, 5, 5, white);
      }
    }
  }
  return function draw(g, title = false, practice = false) {
    corridor.draw(surface, g);
    const p = g.plan,
      phase = g.phase,
      elapsed = g.frame - g.eventAt;
    const lane = PrismVault.LANES;
    const travel = phase === "travel",
      aim = corePoint(g.x);
    const target = corePoint(g.targetX);
    if (!travel && !p.crate) {
      const l = corePoint(lane[0]),
        r = corePoint(lane[2]);
      rect(l[0] - 17, l[1] + 8, r[0] - l[0] + 34, 7, 0xff383b32);
      rect(l[0] - 17, l[1] + 6, r[0] - l[0] + 34, 2, 0xffa1a387);
      stamp("shieldCore", target[0] - 26, target[1] - 21);
      const foot = projection(worldX(g.x), 0, length);
      line(aim[0] - 7, foot[1] - 2, aim[0], foot[1] - 8, 2, mint);
      line(aim[0], foot[1] - 8, aim[0] + 7, foot[1] - 2, 2, mint);
    }
    const cargoBase = projection(worldX(lane[p.lane]), 0, cargoDepth);
    if (g.crate || g.frame - g.crateBrokenAt < 5) {
      const base = cargoBase;
      if (g.crate) {
        const c = frames.cargo;
        shadow(base[0], base[1], c.w * 0.5, 4, 0xff362b3b);
        stamp("cargo", base[0] - c.w / 2, base[1] - c.h);
        for (const off of [-7, 5]) {
          rect(
            base[0] - c.w * 0.44,
            base[1] - c.h * 0.48 + off,
            c.w * 0.88,
            4,
            0xff332b26,
          );
          rect(
            base[0] - c.w * 0.44,
            base[1] - c.h * 0.48 + off,
            c.w * 0.88,
            1,
            gold,
          );
        }
      } else burst(base[0], base[1] - 27, g.frame - g.crateBrokenAt, gold);
    }

    const danger = g.barrierVisible;
    const progress = (g.age - 16) / (p.impact - 16);
    const z = Math.max(0.92, length + (runnerDepth - length) * progress);
    const pose =
      g.height > 0
        ? "air"
        : g.duck
          ? "duck"
          : travel
            ? "run" + (Math.floor(g.travelStep / 4) % 2)
            : "stand";
    const hurt = g.frame - g.hurtAt;
    const recoil = hurt < 9 ? (hurt % 2 ? 6 : -6) : 0;
    const moving = travel || Math.abs(lane[g.lane] - g.x) > 1;
    const bob = moving ? [0, 2, 4, 2][Math.floor(g.frame / 2) % 4] : 0;
    const feet = 610 - g.height - bob;
    shadow(g.x, 611, 35 - g.height * 0.1, 5, 0xff2e263b);
    if (danger && z > patrolDepth) wave(g, z);
    encounters(g, false);
    if (danger && z > runnerDepth && z <= patrolDepth) wave(g, z);
    stamp(pose, g.x - frames[pose].w / 2 + recoil, feet - frames[pose].h);
    encounters(g, true);
    if (danger && z <= runnerDepth) wave(g, z);
    if (g.bolt) {
      const shot = g.bolt,
        progress = Math.min(1, (g.frame - shot.frame) / PrismVault.FLIGHT);
      // Launch at the runner's shoulder and shrink along the shot's world ray.
      const actor = g.actorInShot(shot.x);
      const cargo = g.crate && Math.abs(shot.x - lane[p.lane]) <= 58;
      const endDepth = actor
        ? actorDepth(g, actor)
        : cargo
          ? cargoDepth
          : length;
      const endHeight = actor
        ? actor.kind === "drum"
          ? 0.22
          : 0.65
        : cargo
          ? 0.38
          : coreHeight;
      const shotPoint = (t) => {
        const depth = runnerDepth + (endDepth - runnerDepth) * t;
        const launchHeight = ((120 + shot.height) * runnerDepth) / 280;
        return projection(
          worldX(shot.x) + 0.12 * (1 - t),
          launchHeight + (endHeight - launchHeight) * t,
          depth,
        );
      };
      const a = shotPoint(Math.max(0, progress - 0.2)),
        b = shotPoint(progress);
      line(a[0], a[1], b[0], b[1], 5, gold);
      line(a[0], a[1], b[0], b[1], 2, white);
    }
    if (
      !p.crate &&
      (g.event === "core" || g.event === "miss") &&
      elapsed < 10
    ) {
      const pos = g.event === "core" ? target : corePoint(g.impactX),
        r = 14 + elapsed * 3;
      for (let i = 0; i < 8; i++) {
        const dx = [1, 0.7, 0, -0.7, -1, -0.7, 0, 0.7][i],
          dy = [0, 0.7, 1, 0.7, 0, -0.7, -1, -0.7][i];
        rect(
          pos[0] + dx * r,
          pos[1] + dy * r,
          4,
          4,
          g.event === "core" ? mint : gold,
        );
      }
    }
    if (!travel) {
      const meter = (p.crate ? "crateHp" : "lockHp") + g.lockHp;
      const x = p.crate ? cargoBase[0] : target[0];
      const top = p.crate ? cargoBase[1] - frames.cargo.h : target[1] - 21;
      const y = top - frames[meter].h - (p.crate ? 16 : 3);
      stamp(meter, x - frames[meter].w / 2, y);
      if (elapsed < 12 && g.event === "lockHit") {
        burst(x, p.crate ? top + frames.cargo.h / 2 : target[1], elapsed, gold);
        tag("lockDamage", x, y - 27);
      }
    }
    if (hurt < 20) {
      // A split shield is anchored to the runner; target impacts use a star and a target label.
      const cx = g.x,
        cy = feet - frames[pose].h * 0.55,
        spread = Math.min(16, hurt),
        red = 0xff6767ff;
      if (hurt < 13) {
        for (const d of [-1, 1]) {
          const x = cx + d * spread;
          const pts = [
            [x + d * 3, cy - 30],
            [x + d * 32, cy - 21],
            [x + d * 26, cy + 9],
            [x + d * 8, cy + 32],
          ];
          for (let i = 1; i < pts.length; i++)
            line(pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1], 4, red);
        }
      }
      tag("suitLoss", cx, feet - frames[pose].h - 38 - Math.min(8, hurt));
    }
    surface.words.fill(0xff191c1b, 641 * 768);
    stamp("hud", 16, 14);
    stamp("gate" + (g.room + 1), 333, 44);
    const secondsLeft = Math.ceil((PrismVault.TIME_LIMIT - g.frame) / PrismVault.FPS);
    stamp("timeLabel", 482, 27);
    stamp("digit" + Math.floor(secondsLeft / 60), 487, 44);
    stamp("timeColon", 505, 44);
    stamp("digit" + Math.floor((secondsLeft % 60) / 10), 515, 44);
    stamp("digit" + (secondsLeft % 10), 533, 44);
    if (secondsLeft <= 10) rect(487, 77, 64, 2, pink);
    for (let i = 0; i < g.cores; i++) rect(42 + i * 33, 58, 25, 11, mint);
    for (let i = 0; i < g.health; i++)
      rect(629 + i * 36, 58, 28, 11, g.health === 1 ? pink : gold);
    if (hurt < 20 && g.health < 3) {
      const x = 629 + g.health * 36;
      rect(x, 58, 28, 11, 0xff403c76);
      line(x + 6, 54, x + 22, 72, 3, 0xff9ca1ff);
      line(x + 22, 54, x + 6, 72, 3, 0xff9ca1ff);
    }
    if (!title && !g.done) {
      if (travel) {
        surface.blit(labels, "core", 34, 86);
      } else if (danger && g.frame - g.firstBarrierFrame.get(p.type) < PrismVault.FPS) {
        surface.blit(labels, p.type, 34, 86);
      } else if (g.inEncounter && g.encounterTick < PrismVault.FPS && g.actors[0].hp > 0) {
        // The new enemy type enters first in each combat room.
        const name = { guard: "patrol", drum: "rolling", sentry: "armor" }[g.actors[0].kind];
        surface.blit(labels, name, 34, 86);
      }
    }
    const names = ["left", "right", "jump", "duck", "fire"];
    buttons.forEach(({ x, key }, i) =>
      stamp(
        names[i] +
          Number(
            g.held.has(key) || g.touch === key || (i === 2 && g.height > 0),
          ),
        x,
        648,
      ),
    );
    if (!title && !g.done) drawAmmo(g);
    if (title || g.done) {
      stamp(
        title
          ? "title"
          : g.cores === PrismVault.GOAL
            ? "win"
            : g.health === 0
              ? "out"
              : "bell",
        162,
        371,
      );
      if (!title && g.cores < PrismVault.GOAL)
        stamp("partial" + g.cores, 221, 439);
      if (title || practice) stamp(title ? "start" : "restart", 214, 499);
    }
    return surface.present();
  };
}
