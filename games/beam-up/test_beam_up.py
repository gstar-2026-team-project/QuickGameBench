"""The Beam Up game, driven in step mode through headless Chrome."""

import asyncio
import base64
import hashlib
import math

import pytest

from framework.browser import GAMES_DIR, launch_browser
from games.test_games import _refusal

pytestmark = pytest.mark.browser

# From games/beam-up/beam-up.js: the episode, the UFO's speeds and start, the beam's circle, charge and lift, the fall,
# the waves, and where a wave's sheep appear.
FPS, EPISODE_FRAMES = 24, 1080
SPEED, ACC = 12, 1
UFO_START = (0, 170)
HEIGHT, SHEEP_H, R, LIFT, GRAVITY = 140, 44, 44, 24, 0.75
RISE = (HEIGHT - SHEEP_H) / LIFT
BEAM_FRAMES, REFILL = 36, 3
WAVES = [1, 2, 2]
SPEEDS = [0, 2.25, 2.25]
FLEE, CALM, RUN = 110, 140, 4
SPAWN, AWAY, SPACING = 250, 170, 90
SHEEP_BOUND = 276
PERFORMANCE = [0, 0.01, 0.03, 0.1, 0.3, 1]  # by sheep taken, by performance.js: the first sheep, which stands still, earns 0.01

# With no input on seed 5, no sheep is ever lifted and the episode ends at step 1080. Recorded from the game as drawn,
# so matching them also checks that the drawing is unchanged and that every machine draws the same pixels.
GOLDEN = {
    0: "c1e410f10219698c8bc53ad1f333c73e60788ff5c7824290d12ea526aca595b0",
    24: "365a89d717f0109c8537097c01506c276bc3a805ad0690a1086c413b40b7c0e4",
    540: "24bcc9699af34d19129ce0e9c394c0e72bdf286163044aeb3d038d8a2f3204ef",
    1079: "f0e54b96043c0de24d7f9af71c5a8d78b464f50345c82af7ab3ba68c570da2db",
    1080: "ea343a8d7b6937b805dbe39c6a1e58ebebb2e82fd839700068ff799b3a5339e9",
}

# Players on the rules alone, without drawing, so hundreds of games take seconds: play(seed, policy) steps the game
# with policy()'s action each frame and returns the sheep taken. A person sees each frame `delay` frames late but knows
# the keys they have pressed since, so knows where the UFO is now, carries each sheep on at the speed they saw it move,
# steers at the nearest, braking in time, and holds Space from once the sheep is well inside the circle until it leaves
# it. A slow player looks, thinks `lag` frames with nothing held, then plays an act of 48 frames (2 s, the most one act
# may take) planned from what it saw: each sheep carried on in a straight line at its wave's speed, its heading read
# exactly, and the UFO steered at the nearest, Space held while it is over it, all its keys let go as the act ends. A
# blind player never looks, and holds Space all game. Its performance comes from the sheep taken, by the game's
# performance.js: PERFORMANCE[taken].
PLAY = """
const g = window.beamUp.game;
const SPEED = %d, ACC = %f, R = %d, SPEEDS = %s;
const keysFor = (dx, dz, dead) => {
  const on = new Set();
  if (dx > dead) on.add("ArrowRight"); if (dx < -dead) on.add("ArrowLeft");
  if (dz > dead) on.add("ArrowDown"); if (dz < -dead) on.add("ArrowUp");
  return on;
};
const act = (held, on) => {
  const a = { keys_down: [...on].filter(k => !held.has(k)), keys_up: [...held].filter(k => !on.has(k)) };
  held.clear(); for (const k of on) held.add(k);
  return a;
};
const fly = (u, on) => {
  const kx = (on.has("ArrowRight") ? 1 : 0) - (on.has("ArrowLeft") ? 1 : 0), kz = (on.has("ArrowDown") ? 1 : 0) - (on.has("ArrowUp") ? 1 : 0);
  let tx = 0, tz = 0; if (kx || kz) { const m = Math.sqrt(kx * kx + kz * kz); tx = kx / m * SPEED; tz = kz / m * SPEED; }
  let dx = tx - u.vx, dz = tz - u.vz; const dm = Math.sqrt(dx * dx + dz * dz); if (dm > ACC) { dx *= ACC / dm; dz *= ACC / dm; }
  const vx = u.vx + dx, vz = u.vz + dz; return { x: u.x + vx, z: u.z + vz, vx, vz };
};
const nearest = (list, x, z) => list.reduce((a, b) => ((a.x - x) ** 2 + (a.z - z) ** 2 <= (b.x - x) ** 2 + (b.z - z) ** 2 ? a : b));
const person = delay => {
  const hist = [], held = new Set(), mine = [];
  let target = null;
  return () => {
    hist.push({ u: { ...g.ufo }, sheep: g.sheep.filter(s => s.taken === null).map(s => ({ id: s, x: s.x, z: s.z })) });
    if (hist.length < delay + 3) { mine.push(new Set()); return act(held, new Set()); }
    const now = hist[hist.length - 1 - delay], before = hist[hist.length - 3 - delay];
    let u = now.u;
    for (const on of mine.slice(mine.length - delay)) u = fly(u, on);
    const seen = now.sheep.map(s => { const b = before.sheep.find(o => o.id === s.id); const vx = b ? (s.x - b.x) / 2 : 0, vz = b ? (s.z - b.z) / 2 : 0; return { id: s.id, x: s.x + vx * (delay + 3), z: s.z + vz * (delay + 3) }; });
    let on = new Set();
    if (seen.length) {
      let t = target && seen.find(s => s.id === target);
      if (!t) { t = nearest(seen, u.x, u.z); target = t.id; }
      on = keysFor(t.x - u.x - u.vx * Math.abs(u.vx) / (2 * ACC), t.z - u.z - u.vz * Math.abs(u.vz) / (2 * ACC), 6);
      const d = Math.hypot(t.x - u.x, t.z - u.z);
      if (d < R - 16 || (held.has(" ") && d < R + 8)) on.add(" ");
    }
    mine.push(new Set(on));
    return act(held, on);
  };
};
const slow = lag => {
  const held = new Set();
  let phase = "look", until = 0, seen = null;
  return () => {
    const f = g.frame, u = g.ufo;
    if (phase === "look") {
      seen = { f, sheep: g.sheep.filter(s => s.taken === null).map(s => ({ x: s.x, z: s.z, hx: s.moving ? Math.cos(s.heading * Math.PI / 8) : 0, hz: s.moving ? Math.sin(s.heading * Math.PI / 8) : 0 })) };
      phase = "think"; until = f + lag;
      return act(held, new Set());
    }
    if (phase === "think") { if (f < until) return act(held, new Set()); phase = "play"; until = f + 48; }
    if (f >= until || !seen.sheep.length) { phase = "look"; return act(held, new Set()); }
    const sp = SPEEDS[g.wave], age = f - seen.f;
    const t = nearest(seen.sheep.map(s => ({ x: s.x + s.hx * sp * age, z: s.z + s.hz * sp * age })), u.x, u.z);
    const on = keysFor(t.x - u.x - u.vx * Math.abs(u.vx) / (2 * ACC), t.z - u.z - u.vz * Math.abs(u.vz) / (2 * ACC), 4);
    const d = Math.hypot(t.x - u.x, t.z - u.z);
    if (d < 30 || (held.has(" ") && d < 50)) on.add(" ");
    return act(held, on);
  };
};
const blind = move => {
  const held = new Set();
  let s = 12345, spot = null;
  const rnd = () => { s = (Math.imul(s, 1103515245) + 12345) >>> 0; return s / 4294967296; };
  return () => {
    const f = g.frame, u = g.ufo, on = new Set([" "]);
    if (move === "rows") {
      const row = Math.floor(f / 90);
      on.add(row %% 2 ? "ArrowLeft" : "ArrowRight");
      if (f %% 90 < 10) on.add(Math.floor(row / 7) %% 2 ? "ArrowUp" : "ArrowDown");
    } else if (move === "spots") {
      if (f %% 108 === 0) spot = { x: -250 + rnd() * 500, z: -250 + rnd() * 500 };
      for (const k of keysFor(spot.x - u.x, spot.z - u.z, 6)) on.add(k);
    }
    return act(held, on);
  };
};
const play = (seed, policy) => { g.reset(seed); while (!g.done) g.step(policy()); return g.taken; };
const PERFORMANCE = %s;
""" % (SPEED, ACC, R, SPEEDS, PERFORMANCE)


def run(script: str, arg=None):
    """Run a script on the game's page in step mode, with its debug hook, window.beamUp = {game, draw, project, ground, ...}."""
    async def go():
        pw, browser = await launch_browser()
        try:
            page = await browser.new_page()
            await page.goto((GAMES_DIR / "beam-up" / "index.html").as_uri() + "?mode=step&debug=1")
            await page.wait_for_function("() => window.realtimeEnv !== undefined")
            return await page.evaluate("arg => {" + PLAY + script + "}", arg)
        finally:
            await browser.close()
            await pw.stop()
    return asyncio.run(go())


def test_doing_nothing_on_seed_5_takes_no_sheep_lasts_45_seconds_and_draws_the_same_frames():
    out = run("""
      const env = window.realtimeEnv;
      let s = env.reset(5); const frames = {};
      const keep = () => { if (arg.includes(s.frame)) frames[s.frame] = env.frameRGB(); };
      keep();
      while (!s.done) { s = env.step({}); keep(); }
      return { s, frames };""", list(GOLDEN))
    s = out["s"]
    assert s["score"] == 0 and s["frame"] == EPISODE_FRAMES and s["result"]["performance"] == 0
    assert all(f is None for f in s["milestones"].values())
    sums = {int(k): hashlib.sha256(base64.b64decode(v)).hexdigest() for k, v in out["frames"].items()}
    assert sums == GOLDEN


def test_the_arrows_and_wasd_fly_the_ufo_at_up_to_12_a_frame_its_speed_changing_by_at_most_1():
    out = run("""
      const env = window.realtimeEnv, at = [];
      const go = a => { env.step(a); at.push([g.ufo.x, g.ufo.z, g.ufo.vx, g.ufo.vz]); };
      env.reset(5);
      g.ufo.x = -200;  // room to speed up and slow down
      go({ keys_down: ["ArrowRight"] }); for (let i = 0; i < 13; i++) go({});
      go({ keys_up: ["ArrowRight"] }); for (let i = 0; i < 13; i++) go({});
      const right = at.splice(0);
      env.reset(5);
      g.ufo.x = -200;
      go({ keys_down: ["d"] }); for (let i = 0; i < 13; i++) go({});
      go({ keys_up: ["d"] }); for (let i = 0; i < 13; i++) go({});
      const d = at.splice(0);
      env.reset(5);
      go({ keys_down: ["w", "ArrowLeft"] }); for (let i = 0; i < 14; i++) go({});
      const diagonal = at.splice(0);
      env.reset(5);
      go({ keys_down: ["ArrowDown"], keys_up: ["ArrowDown"] }); go({});
      const tap = at.splice(0);
      env.reset(5);
      go({ keys_down: ["Enter", "x", "Shift"], mouse: [100, 100], mouse_down: ["left"] }); go({ mouse_up: ["left"] });
      const others = at.splice(0);
      return { right, d, diagonal, tap, others };""")
    speeds = [v for _, _, v, _ in out["right"]]
    # Up to 12 by 1 a frame, held on the frame the key is let go, then down by 1 a frame to a stop.
    assert speeds == pytest.approx(list(range(1, 13)) + [12, 12, 12] + list(range(11, -1, -1)) + [0])
    assert all(vz == 0 for *_, vz in out["right"])
    assert out["d"] == out["right"], "WASD flies it as the arrows do"
    vx, vz = out["diagonal"][-1][2:]
    assert vx == pytest.approx(-SPEED / math.sqrt(2)) and vz == pytest.approx(-SPEED / math.sqrt(2)), "two keys at once: at 12 along the diagonal"
    assert [round(v, 6) for *_, v in out["tap"]] == [1, 0], "a press released within its frame counts for that frame"
    assert all(x == UFO_START[0] and z == UFO_START[1] for x, z, *_ in out["others"]), "the mouse and other keys do nothing"


def test_the_beam_lifts_a_sheep_in_its_circle_as_it_walks_on_and_takes_it_after_24_frames():
    out = run("""
      const env = window.realtimeEnv;
      env.reset(5);
      g.spawn(1);
      // The UFO set over a walking sheep, Space held, and the UFO moved along with it by hand.
      const s = g.sheep[0];
      g.sheep = [s, g.sheep[1]];
      g.sheep[1].x = 250; g.sheep[1].z = 250; g.sheep[1].turnAt = 9999;
      s.x = -100; s.z = 0; s.moving = true; s.heading = 0; s.turnAt = 9999; g.ufo.x = s.x; g.ufo.z = s.z;
      const rows = [];
      let st = env.step({ keys_down: [" "] });
      rows.push([s.h, s.x, st.score]);
      while (s.taken === null) { g.ufo.x = s.x; g.ufo.z = s.z; st = env.step({}); rows.push([s.h, s.x, st.score]); }
      // A sheep just outside the circle is not lifted, and one just inside is.
      env.reset(5);
      const t = g.sheep[0];
      g.ufo.x = t.x - 44.5; g.ufo.z = t.z;
      env.step({ keys_down: [" "] });
      const outside = t.h;
      g.ufo.x = t.x - 43.5;
      env.step({});
      return { rows, outside, inside: t.h, still: [t.x, t.z, t.moving], milestones: st.milestones };""")
    rows = out["rows"]
    assert len(rows) == LIFT, "taken on the 24th frame in the beam"
    assert [h for h, _, _ in rows[:-1]] == pytest.approx([RISE * k for k in range(1, LIFT)])
    xs = [x for _, x, _ in rows]
    assert all(b - a == pytest.approx(SPEEDS[1]) for a, b in zip(xs, xs[1:])), "it walks on as it rises"
    assert rows[-1][2] == 1 and all(score == 0 for *_, score in rows[:-1])
    assert out["outside"] == 0 and out["inside"] == pytest.approx(RISE)
    assert out["still"][2] is False, "the first wave's sheep stands still, even in the beam"


def test_holding_space_drains_the_beam_in_36_frames_and_once_empty_it_stays_off_until_recharged_in_full():
    out = run("""
      const env = window.realtimeEnv;
      env.reset(5);
      g.ufo.x = -280; g.ufo.z = 280;  // away from the sheep
      const rows = [];
      env.step({ keys_down: [" "] }); rows.push([g.beam, g.charge, g.empty]);
      for (let i = 0; i < 60; i++) { env.step({}); rows.push([g.beam, g.charge, g.empty]); }
      env.step({ keys_up: [" "] }); rows.push([g.beam, g.charge, g.empty]);
      // Let go early: it recharges three times as fast as it drains, and can shine again at once.
      env.reset(5);
      g.ufo.x = -280; g.ufo.z = 280;
      env.step({ keys_down: [" "] }); for (let i = 0; i < 8; i++) env.step({});
      const drained = g.charge;
      env.step({ keys_up: [" "] }); env.step({});
      const refilled = g.charge;
      env.step({ keys_down: [" "] });
      const again = [g.beam, g.charge];
      return { rows, drained, refilled, again, beams: g.beams, empty: g.emptyBeams };""")
    rows = out["rows"]
    beams = [on for on, _, _ in rows]
    assert beams[:BEAM_FRAMES] == [True] * BEAM_FRAMES, "held all along, it shines 36 frames"
    assert not any(beams[BEAM_FRAMES:BEAM_FRAMES + 12]), "then, empty, stays off for the 12 frames it takes to recharge"
    assert rows[BEAM_FRAMES - 1][1:] == [0, True]
    # Empty, it refills 3 a frame while Space is still held, and stays off until full, after 12 frames; held on, it
    # would shine again from then, but Space is let go on the 62nd frame.
    charges = [c for _, c, _ in rows[BEAM_FRAMES:BEAM_FRAMES + 12]]
    assert charges == [REFILL * k for k in range(1, 13)]
    assert rows[BEAM_FRAMES + 11][2] is True and rows[BEAM_FRAMES + 12][0] is True, "full again after 12 frames, and on while held"
    # Let go, it shines on the frame it is let go, then refills 3 a frame.
    assert out["drained"] == BEAM_FRAMES - 9 and out["refilled"] == BEAM_FRAMES - 9 - 1 + REFILL
    assert out["again"] == [True, out["refilled"] - 1], "let go before it is empty, it shines again at once"


def test_a_sheep_under_a_beam_that_runs_out_falls_back_and_the_beam_lifts_it_again_from_its_height():
    out = run("""
      const env = window.realtimeEnv;
      env.reset(5);
      const s = g.sheep[0];
      g.ufo.x = s.x; g.ufo.z = s.z;
      g.charge = 10;  // nearly empty
      env.step({ keys_down: [" "] });
      for (let i = 0; i < 9; i++) env.step({});
      const lifted = s.h;
      const heights = [];
      for (let i = 0; i < 4; i++) { env.step({}); heights.push(s.h); }
      while (g.empty) env.step({});
      const before = s.h;
      env.step({});
      return { lifted, heights, before, again: s.h, drops: g.drops, lifts: g.lifts };""")
    assert out["lifted"] == pytest.approx(10 * RISE)
    h, v, falls = 10 * RISE, 0.0, []
    for _ in range(4):
        v -= GRAVITY
        h += v
        falls.append(max(0.0, h))
    assert out["heights"] == pytest.approx(falls), "out of charge, it falls faster and faster"
    assert out["before"] == 0 or out["again"] == pytest.approx(out["before"] + RISE), "and is lifted again from its height"


def test_the_waves_bring_1_2_and_2_sheep_away_from_the_ufo_the_first_standing_still():
    out = run("""
      const waves = [];
      for (let seed = 0; seed < 60; seed++) {
        g.reset(seed);
        const seen = [];
        let wave = -1;
        while (!g.done) {
          if (g.wave !== wave) {
            wave = g.wave;
            seen.push({ wave, ufo: [g.ufo.x, g.ufo.z], sheep: g.sheep.map(s => [s.x, s.z]) });
          }
          // Cheat: the UFO kept over the first sheep left, Space held and its charge kept full.
          const s = g.sheep.find(s => s.taken === null);
          if (s) { g.ufo.x = s.x; g.ufo.z = s.z; g.ufo.vx = 0; g.ufo.vz = 0; }
          g.charge = 36; g.empty = false;
          g.step({ keys_down: [" "] });
        }
        waves.push({ seen, taken: g.taken });
      }
      // How far a sheep walks in a frame, in each wave.
      const speeds = [];
      g.reset(3);
      for (let w = 0; w < 3; w++) {
        if (w) g.spawn(w);
        const s = g.sheep[0]; g.sheep = [s]; s.turnAt = 9999; s.moving = w > 0; s.heading = 4; s.x = 0; s.z = -200;
        const z = s.z; g.step({}); speeds.push(s.z - z);
      }
      return { waves, speeds };""")
    for game in out["waves"]:
        assert [len(w["sheep"]) for w in game["seen"]] == WAVES and game["taken"] == 5
        for w in game["seen"]:
            ux, uz = w["ufo"]
            for i, (x, z) in enumerate(w["sheep"]):
                assert abs(x) <= SPAWN and abs(z) <= SPAWN and math.hypot(x - ux, z - uz) >= AWAY
                assert all(math.hypot(x - a, z - b) >= SPACING for a, b in w["sheep"][:i])
    assert out["speeds"] == pytest.approx(SPEEDS)


def test_the_last_waves_sheep_bolt_straight_away_from_the_ufo_until_it_is_140_away():
    out = run("""
      const env = window.realtimeEnv;
      env.reset(5);
      g.spawn(2);
      const s = g.sheep[0];
      g.sheep = [s];
      s.x = 0; s.z = 0; s.turnAt = 9999; s.heading = 0;
      g.ufo.x = -100; g.ufo.z = -60; g.ufo.vx = 0; g.ufo.vz = 0;  // 116.6 away: not yet
      env.step({});
      const before = [s.running, s.x, s.z];
      g.ufo.x = -90; g.ufo.z = 0;  // 90 away, to the left: it bolts to the right
      const path = [];
      for (let i = 0; i < 10; i++) { env.step({}); path.push([s.x, s.z, s.running]); }
      g.ufo.x = s.x + 30; g.ufo.z = s.z;  // ahead of it now: it runs on all the same
      env.step({});
      const ahead = [s.x, s.z, s.running];
      g.ufo.x = s.x - 150; g.ufo.z = s.z;  // far enough: it stops running
      env.step({});
      return { before, path, ahead, after: [s.running, s.heading] };""")
    assert out["before"][0] is False
    xs = [x for x, _, _ in out["path"]]
    assert all(r for *_, r in out["path"]) and all(z == 0 for _, z, _ in out["path"])
    assert all(b - a == pytest.approx(RUN) for a, b in zip(xs, xs[1:])), "straight away from the UFO, 4 a frame"
    assert out["ahead"][0] == pytest.approx(xs[-1] + RUN) and out["ahead"][2] is True, "the way it bolted, even past the UFO"
    assert out["after"] == [False, 0], "140 away, it walks on the way it ran"


def test_sheep_keep_off_the_fence_turning_away_within_60_of_it():
    """A bolting sheep running straight at the fence curves away before it reaches it, and so does one running into a
    corner, and a walking sheep heading out turns back in, so a sheep is seldom caught against the fence."""
    out = run("""
      const env = window.realtimeEnv;
      const bolt = (x, z, ux, uz) => {
        env.reset(5); g.spawn(2);
        const s = g.sheep[0]; g.sheep = [s];
        s.x = x; s.z = z; s.turnAt = 9999;
        g.ufo.x = ux; g.ufo.z = uz; g.ufo.vx = 0; g.ufo.vz = 0;
        let most = 0;
        for (let i = 0; i < 40; i++) {
          env.step({});
          g.ufo.x = s.x - 100 * s.rx; g.ufo.z = s.z - 100 * s.rz;  // chased from behind all the way
          most = Math.max(most, Math.abs(s.x), Math.abs(s.z));
        }
        return most;
      };
      const walk = () => {
        env.reset(5); g.spawn(1);
        const s = g.sheep[0]; g.sheep = [s];
        s.x = 200; s.z = 0; s.heading = 0; s.moving = true; s.turnAt = 9999;
        let most = 0;
        for (let i = 0; i < 60; i++) { env.step({}); most = Math.max(most, s.x); }
        return [most, s.heading];
      };
      return { wall: bolt(150, 10, 60, 10), corner: bolt(150, 150, 80, 80), walk: walk() };""")
    assert out["wall"] < SHEEP_BOUND and out["corner"] < SHEEP_BOUND, out
    most, heading = out["walk"]
    assert most < SHEEP_BOUND and heading not in (0, 1, 15), "a walking sheep turns back before the fence"


def test_sheep_stay_inside_the_fence_turning_back_off_it():
    out = run("""
      let most = 0;
      for (let seed = 0; seed < 30; seed++) {
        g.reset(seed);
        g.spawn(2);
        while (!g.done) {
          g.step({});
          for (const s of g.sheep) most = Math.max(most, Math.abs(s.x), Math.abs(s.z));
        }
      }
      return most;""")
    assert out <= SHEEP_BOUND


@pytest.mark.parametrize("delay", [5, 7, 10])
def test_a_person_who_reacts_within_0_42_s_takes_every_sheep_with_time_to_spare(delay):
    """A person sees the game a reaction time late: 0.21 s, 0.29 s or 0.42 s. Each takes all 5 sheep on every seed."""
    out = run("""
      const out = [];
      for (let seed = 0; seed < 60; seed++) { const taken = play(seed, person(arg)); out.push([taken, g.frame]); }
      return out;""", delay)
    assert all(taken == 5 for taken, _ in out), out
    assert max(frame for _, frame in out) <= 35 * FPS, "with 10 s to spare"


@pytest.mark.parametrize("lag, most", [(48, 0.1), (72, 0.045), (108, 0.03)])
def test_a_player_that_answers_in_seconds_takes_almost_none(lag, most):
    """A player that looks, thinks 2, 3 or 4.5 s, then plays a 2 s act planned from what it saw, with every sheep's
    heading read exactly, takes about one sheep, the first, which stands still and is worth no points: the others have
    walked, turned or bolted by the time it acts, and its beam goes off as its act ends."""
    mean = run("""
      let total = 0;
      for (let seed = 0; seed < 100; seed++) total += PERFORMANCE[play(seed, slow(arg))];
      return total / 100;""", lag)
    assert mean <= most, mean


@pytest.mark.parametrize("move", ["none", "rows", "spots"])
def test_a_player_that_never_looks_takes_almost_none(move):
    """Space held all game, with the UFO left where it is, swept along rows, or sent to a random spot every 4.5 s."""
    mean = run("""
      let total = 0;
      for (let seed = 0; seed < 100; seed++) total += PERFORMANCE[play(seed, blind(arg))];
      return total / 100;""", move)
    assert mean <= 0.03, mean


def test_the_logging_endpoint_takes_a_persons_game_of_it():
    """The site saves people's games through deploy/recordings/rules.js, which must take the result Beam Up reports: a
    game with every sheep taken, and one with none."""
    results = run("""
      const env = window.realtimeEnv, out = [];
      for (const policy of [person(7), () => ({})]) {
        let s = env.reset(5);
        while (!s.done) s = env.step(policy());
        out.push(s.result);
      }
      return out;""")
    assert [r["score"] for r in results] == [5, 0] and [r["performance"] for r in results] == [1, 0]
    for r in results:
        meta = {"game": "beam-up", "score": r["score"], "performance": r["performance"], "frames": r["frames"],
                "milestones": r["milestones"], "gameplay": r["gameplay"], "result": r}
        assert _refusal(meta) is None


def test_the_first_sheep_earns_0_01_and_each_after_it_more():
    """The first sheep, which stands still, is the tutorial and earns 0.01, and each sheep after it earns more, by performance.js."""
    out = run("""
      const env = window.realtimeEnv, scores = [];
      let s = env.reset(5);
      // Cheat: the UFO kept over the first sheep left, Space held and its charge kept full.
      while (!s.done) {
        const sh = g.sheep.find(x => x.taken === null);
        if (sh) { g.ufo.x = sh.x; g.ufo.z = sh.z; g.ufo.vx = 0; g.ufo.vz = 0; }
        g.charge = 36; g.empty = false;
        const before = g.taken;
        s = env.step({ keys_down: [" "] });
        if (g.taken > before) scores.push(s.score);
      }
      const performance = [0, 1, 2, 3, 4, 5].map(score => RealtimeResult.performance({ score, frames: 0, milestones: {} }));
      return { scores, result: s.result, performance };""")
    assert out["scores"] == [1, 2, 3, 4, 5]
    assert out["result"]["performance"] == 1 and out["result"]["gameplay"]["raw_score"] == 5
    assert out["performance"] == PERFORMANCE
