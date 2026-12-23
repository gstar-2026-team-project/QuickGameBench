// All art is baked at gameplay size. Both players composite the same RGBA pixels.
function createBalloonGuardPainter(surface) {
  const art = Storybook.sheet(AlpineWatch.png, AlpineWatch.meta);
  const stamp = (name, x, y) => surface.blit(art, name, x, y);
  const center = (name, y) => stamp(name, 384 - Math.floor(art.frames[name].w / 2), y);
  stamp("scene", 0, 0);
  const background = surface.rgba.slice();
  const topPixels = 768 * 4 * 88, bottomOffset = 768 * 4 * 704;
  const header = background.subarray(0, topPixels), footer = background.subarray(bottomOffset);

  function carrier(b, falling) {
    if (!falling) {
      stamp(b.red ? "red" : "mint", b.x - 27, b.y - 22);
      // The balloon's knot ends at +22 and the raider catches the line at +25.
      for (let dy = 21; dy < 27; dy++) surface.words[(b.y + dy) * 768 + b.x] = ropeColor;
    }
    stamp("raccoon", b.x - 14, b.y + 24);
    if (!falling && b.armed && !b.thrown) stamp("stone", b.x + 9, b.y + 27);
  }

  // Get native-endian RGBA words from the same byte format as the surface.
  const ropeColor = new Uint32Array(new Uint8Array([105, 82, 55, 255]).buffer)[0];

  const colorWord = rgba => new Uint32Array(Uint8Array.from(rgba).buffer)[0];
  const glint = colorWord([140, 225, 247, 255]);
  const sight = colorWord([255, 225, 146, 255]);
  const reloadTrack = colorWord([69, 97, 106, 255]);
  function stripe(x, y, width, color) {
    surface.words.fill(color, y * 768 + x, y * 768 + x + width);
  }

  function attack(game) {
    for (const rock of game.rocks) {
      const x = Math.round(rock.x), y = Math.round(rock.y);
      stamp("trail", x - 25, y - 2);
      stamp("stone", x - 7, y - 7);
      for (let dy = -4; dy <= -2; dy++) stripe(x - 3, y + dy, 5, glint);
    }
  }

  function drawRail(game) {
    for (const y of game.rungs) stamp("rung", 714, y + 16);
    for (const climber of game.climbers) {
      const y = climber.y;
      const sinceSwipe = game.frame - climber.swipeAt;
      if (y > climber.rungY) {
        const sway = Math.floor(y / 16) % 2 ? 3 : -3;
        stamp("perched", 710 + sway, y - 24);
      } else if (sinceSwipe < 0) {
        stamp("pawRaised", 709, y - 31);
      } else if (sinceSwipe < 5) {
        stamp("swipe", 679 + sinceSwipe * 4, y - 24);
      } else {
        stamp("perched", 710, y - 24);
      }
    }
  }

  function draw(game, title = false) {
    surface.rgba.set(background);
    for (const b of game.balloons) carrier(b, false);
    for (const p of game.falling) {
      carrier(p, true);
      const age = game.frame - p.hitFrame;
      if (age < 10) {
        const radius = 6 + age * 2;
        for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
          stamp("spark", p.x + radius * dx - 3, p.y + radius * dy - 3);
        }
      }
    }
    drawRail(game);
    const sinceHit = game.frame - game.lastHit;
    if (game.lastSwipeY !== null && sinceHit < 4) stamp("swipe", 677 + sinceHit * 2, game.lastSwipeY - 24);
    stamp("ranger", 660, game.y - 20);
    if (sinceHit < 8) {
      for (const side of [-1, 1]) stamp("spark", 700 + sinceHit, game.y + side * (6 + sinceHit));
    }
    // The gold sight shows the basket center on the rail.
    for (let dy = -2; dy <= 2; dy++) stripe(711, game.y + dy, 6 - Math.abs(dy), sight);
    attack(game);
    for (const a of game.arrows) stamp("arrow", a.x - 24, a.y - 3);

    // Hide sprite overshoot at the two visible edges of the field.
    surface.rgba.set(header);
    surface.rgba.set(footer, bottomOffset);
    stamp("watch", 89, 57);
    stamp("wave" + game.wave, 329, 33);
    for (let i = 0; i < game.wavesCleared; i++) stamp("progress", 329 + 24 * i, 68);
    for (let i = 0; i < 3; i++) stamp(i < game.health ? "heart" : "emptyHeart", 487 + 39 * i, 38);
    stamp("time" + game.secondsLeft, 641, 33);
    for (let i = 0; i < game.arrowCapacity; i++) {
      stamp(i < game.arrowsReady ? "arrowReady" : "arrowUsed", 657 + i * 40, 721);
    }
    if (game.reloadTicks) {
      stamp("reload", 563, 717);
      const filled = Math.round(75 * game.reloadProgress);
      for (let y = 740; y < 744; y++) {
        stripe(657, y, 75, reloadTrack);
        stripe(657, y, filled, sight);
      }
    } else stamp("arrows", 585, 718);
    if (game.feedback && !game.done) center(game.feedback, 720);

    if (title || game.done) {
      stamp("card", 174, 285);
      center(title ? "title" : game.reason, 306);
      if (title) {
        center("controls", 358);
        center("dodge", 382);
        center("startHint", 421);
      } else {
        center("wave" + game.wave, 374);
      }
    }
    return surface.present();
  }
  return draw;
}
