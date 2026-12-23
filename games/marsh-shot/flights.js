(() => {
  "use strict";
  const SIZE = 768, GRASS = 620, HALF_W = 63, HALF_H = 50;
  const roll = (rng, lo, hi) => lo + Math.floor(rng() * (hi - lo + 1));

  function samplePath(id, limit, heading, position) {
    const path = [];
    let here = position(0);
    for (let age = 0; age < limit; age++) {
      const next = position(age + 1);
      const x = Math.round(here.x * 5), y = Math.round(here.y * 5);
      const vx = Math.round(next.x * 5) - x, vy = Math.round(next.y * 5) - y;
      const dx = next.x - here.x, dy = next.y - here.y;
      if (Math.abs(dx) > 0.1) heading = Math.sign(dx);
      const pitch = Math.atan2(-dy, Math.abs(dx)) * 180 / Math.PI;
      let bank = "level";
      if (pitch > 50) bank = "turnUp";
      else if (pitch < -50) bank = "turnDown";
      else if (pitch > 23) bank = "up";
      else if (pitch < -23) bank = "down";
      else if (pitch > 8) bank = "across";
      else if (pitch < -8) bank = "shallowDown";
      path.push({x, y, vx, vy, facing: heading, bank});
      here = next;
    }
    return {id, path, ...path[0], phase: "flying", hitFrame: -1};
  }

  function planEntrances(rng, openingX) {
    // The first fast bird enters high on the far side. Deal the other three
    // corners without replacement so every wave has its own approach.
    const farSide = openingX < SIZE / 2 ? -1 : 1;
    const remaining = [
      {heading: -farSide, high: true},
      {heading: farSide, high: false},
      {heading: -farSide, high: false},
    ];
    for (let i = remaining.length - 1; i > 0; i--) {
      const j = roll(rng, 0, i);
      [remaining[i], remaining[j]] = [remaining[j], remaining[i]];
    }
    return [{heading: farSide, high: true}, ...remaining];
  }

  function planWave(speeds, rng, limit, firstId, entrance) {
    if (speeds[0] === "slow") {
      const x = roll(rng, 352, 416), y = roll(rng, 250, 360);
      const heading = x < SIZE / 2 ? 1 : -1;
      return [samplePath(firstId, limit, heading, age => ({
        x: x + heading * 150 * age / limit,
        y: y - 28 * (1 - Math.exp(-age / 55)),
      }))];
    }

    const {heading, high} = entrance;
    const span = roll(rng, 300, 315);
    const altitude = high ? roll(rng, 212, 230) : roll(rng, 416, 440);
    const bankHeight = roll(rng, 63, 80), slope = roll(rng, -55, 55);
    const climb = roll(rng, 42, 70), pace = roll(rng, 97, 103) / 100;
    return speeds.map((speed, i) => {
      const lead = speeds.length === 2 && i === 0;
      // The leader has crossed midfield while its partner is still near the edge.
      const inset = lead ? roll(rng, 420, 452) : roll(rng, 89, 111);
      const phase = Math.acos((SIZE / 2 - inset) / span);
      const lane = i * 36;
      const rate = pace * (speed === "veryFast" ? 0.056 : 0.034);
      return samplePath(firstId + i, limit, heading, age => {
        // A broad bank seen from the side: forward motion trades into vertical
        // motion at the turn. The gradual climb puts the return on a new line.
        const angle = phase + age * rate;
        const along = -Math.cos(angle);
        return {
          x: SIZE / 2 + heading * span * along,
          y: altitude + lane + slope * along / 2 - bankHeight * Math.sin(angle)
             - climb * (1 - Math.exp(-age / 55)),
        };
      });
    });
  }

  const flights = {planEntrances, planWave, HALF_W, HALF_H, GRASS};
  if (typeof module !== "undefined" && module.exports) module.exports = flights;
  else window.MarshFlights = flights;
})();
