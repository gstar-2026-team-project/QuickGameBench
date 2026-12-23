"""The Paddle Bounce game, driven in step mode through headless Chrome."""

import asyncio
import base64
import hashlib
import math

import pytest

from framework.browser import GAMES_DIR, launch_browser

pytestmark = pytest.mark.browser

# From games/paddle-bounce/paddle-bounce.js: the episode, the racket's start, grip, lag and box, how far the arrows
# move it, the ball's gravity, drop and bounce, how far a new ball drops from the racket and a bounce sends it, how
# long a missed ball stays, and how far spin makes a dropped ball drift.
FPS, EPISODE_FRAMES = 24, 1080
START = (384, 560)
GRIP = (146 * 0.6, 146 * 0.8)
FOLLOW, MAX_STEP, KEY_STEP = 0.5, 64, 25
AREA = (70, 120, 698, 730)
GRAVITY, SERVE_H, BOUNCE_SHARE = 2400, 1000, 0.77
SERVE_AWAY, HOP_MIN, HOP_MAX, LAND = 200, 130, 230, (170, 210, 598, 610)
MISS_FRAMES = 30
DRIFT_MIN, DRIFT_MAX = 80, 150

# With no input on seed 5, no ball is ever bounced and the episode ends at step 1080. Recorded from the game as drawn,
# so matching them also checks that the drawing is unchanged and that every machine draws the same pixels.
GOLDEN = {
    0: "043a08b08459efbdddb974a253046b7d0e5fae15d8715f86a14027d1656a73ef",
    24: "4eccf0b2d2be7f883b74d842c8d0d9f2999d68f45a9688b4177d93f44c496be6",
    540: "b20596d1117233de3f7712a7e86493bff93479cf588f1c8e92b15f0a233eba09",
    1079: "81c92d39224af247b376d3a6df9bf7d465db49051543c433ea32884b8073e3b0",
    1080: "80bf2a010ed8f179558fd0ef4614252892a403307cc9242918dce4fd1a7a0232",
}

# In the page: where the ball now in the air comes down to the blade's height, and the action that holds the racket so
# its blade's centre is at (x, y).
HELPERS = """
  const env = window.realtimeEnv, g = window.paddleBounce;
  const landing = () => { const b = g.ball0, t = g.downTo(0) - b.t0; return [b.x + b.vx * t + b.ax * t * t / 2, b.y + b.vy * t + b.ay * t * t / 2]; };
  const holdAt = (x, y) => ({ mouse: [Math.min(767, Math.round(x + %f)), Math.min(767, Math.round(y + %f))] });
""" % GRIP


def run(script: str, arg=None):
    """Run a script on the game's page in step mode, with its debug hook, window.paddleBounce."""
    async def go():
        pw, browser = await launch_browser()
        try:
            page = await browser.new_page()
            await page.goto((GAMES_DIR / "paddle-bounce" / "index.html").as_uri() + "?mode=step&debug=1")
            await page.wait_for_function("() => window.realtimeEnv !== undefined")
            return await page.evaluate("arg => {" + HELPERS + script + "}", arg)
        finally:
            await browser.close()
            await pw.stop()
    return asyncio.run(go())


def test_doing_nothing_on_seed_5_never_bounces_the_ball_and_lasts_45_seconds_with_the_same_frames():
    out = run("""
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


def test_the_pointer_holds_the_handle_and_the_racket_follows_with_a_lag():
    moves = run("""
      env.reset(5); const out = [];
      for (const mouse of [[500, 600], [500, 600], [767, 767], [20, 20]]) { env.step({ mouse }); out.push([g.tx, g.ty, g.px, g.py]); }
      return out;""")
    px, py = START
    for (mx, my), (tx, ty, gx, gy) in zip([(500, 600), (500, 600), (767, 767), (20, 20)], moves):
        want = (min(max(mx - GRIP[0], AREA[0]), AREA[2]), min(max(my - GRIP[1], AREA[1]), AREA[3]))
        assert (tx, ty) == pytest.approx(want)  # the blade's centre heads up and to the left of the pointer, inside its box
        dx, dy = (want[0] - px) * FOLLOW, (want[1] - py) * FOLLOW
        d = math.hypot(dx, dy)
        if d > MAX_STEP:
            dx, dy = dx * MAX_STEP / d, dy * MAX_STEP / d
        px, py = px + dx, py + dy
        assert (gx, gy) == pytest.approx((px, py))  # half the gap a step, at most 64 px


def test_the_arrows_move_where_the_racket_heads_25_px_a_step_and_other_keys_do_nothing():
    heads = run("""
      env.reset(5); const out = [];
      const at = a => { env.step(a); out.push([g.tx, g.ty]); };
      at({ keys_down: ["ArrowRight"] }); at({}); at({}); at({ keys_up: ["ArrowRight"] }); at({});
      at({ keys_down: ["ArrowDown", "ArrowLeft"], keys_up: ["ArrowDown", "ArrowLeft"] });
      at({ keys_down: [" ", "a", "Enter"], keys_up: [" ", "a", "Enter"], mouse_down: ["left"], mouse_up: ["left"] });
      return out;""")
    x, y = START
    h = KEY_STEP / math.sqrt(2)
    want = [(x + 25, y), (x + 50, y), (x + 75, y), (x + 100, y), (x + 100, y), (x + 100 - h, y + h), (x + 100 - h, y + h)]
    assert heads == [pytest.approx(w) for w in want]


def test_a_ball_coming_down_on_the_blade_bounces_to_77_percent_of_the_height_it_fell_from_and_one_beside_it_falls():
    out = run("""
      let s = env.reset(5); const seen = [];
      while (g.bounces < 2) { const [x, y] = landing(); s = env.step(holdAt(x, y)); if (g.ball0.h === 0 && g.ball0.t0 * 24 > s.frame - 1) seen.push({ ...g.ball0, streak: g.streak, frame: s.frame }); }
      // Then the racket is kept away from the next spot: the ball falls past it.
      const [lx, ly] = landing(), away = [lx < 384 ? lx + 260 : lx - 260, ly];
      while (g.phase !== "missed") s = env.step(holdAt(...away));
      const missed = { streak: g.streak, frame: s.frame, h: g.ballNow().h };
      while (g.phase === "missed") s = env.step(holdAt(...away));
      const served = { frame: s.frame, phase: g.phase, landing: landing(), px: g.px, py: g.py, best: g.best };
      return { seen, missed, served };""")
    first, second = out["seen"][:2]
    assert (first["streak"], second["streak"]) == (1, 2)
    # Off the blade it rises to 77% of the height it fell from: 1000 px for a new ball, then 770.
    assert first["vh"] ** 2 / (2 * GRAVITY) == pytest.approx(BOUNCE_SHARE * SERVE_H)
    assert second["vh"] ** 2 / (2 * GRAVITY) == pytest.approx(BOUNCE_SHARE * BOUNCE_SHARE * SERVE_H)
    missed, served = out["missed"], out["served"]
    assert missed["streak"] == 0 and missed["h"] < 0  # past the blade, and the count starts again
    assert served["phase"] == "hold" and served["frame"] == missed["frame"] + MISS_FRAMES and served["best"] == 2
    lx, ly = served["landing"]
    assert math.hypot(lx - served["px"], ly - served["py"]) >= SERVE_AWAY  # a new ball drops away from the racket


def test_five_in_a_row_ends_the_game_at_once_with_full_performance():
    s = run("""
      let s = env.reset(5);
      while (!s.done) { const [x, y] = landing(); s = env.step(holdAt(x, y)); }
      return s;""")
    assert s["done"] and s["score"] == 5 and s["frame"] < EPISODE_FRAMES and s["result"]["performance"] == 1.0
    frames = list(s["milestones"].values())
    assert None not in frames and frames == sorted(frames)


def test_spin_makes_a_dropped_ball_drift_and_curves_each_flight_to_its_spot():
    out = run("""
      const drops = [], flights = [];
      for (const seed of [0, 1, 2, 3, 4, 5]) {
        let s = env.reset(seed);
        const b = g.ball0, [lx, ly] = landing();
        drops.push(Math.hypot(lx - b.x, ly - b.y));
        while (!s.done) {
          const before = g.bounces, [x, y] = landing();
          s = env.step(holdAt(x, y));
          if (g.bounces > before && !s.done) {
            const b = g.ball0, T = 2 * b.vh / 2400, mid = g.ballAt(b.t0 + T / 2), end = g.ballAt(b.t0 + T);
            flights.push({ hop: Math.hypot(end.x - b.x, end.y - b.y), bend: Math.hypot(mid.x - (b.x + end.x) / 2, mid.y - (b.y + end.y) / 2), end: [end.x, end.y] });
          }
        }
      }
      return { drops, flights };""")
    assert all(DRIFT_MIN - 1e-6 <= d <= DRIFT_MAX + 1e-6 for d in out["drops"]), out["drops"]
    for f in out["flights"]:
        assert HOP_MIN - 1e-6 <= f["hop"] <= HOP_MAX + 1e-6  # it lands on its spot, HOP_MIN to HOP_MAX away
        assert LAND[0] <= f["end"][0] <= LAND[2] and LAND[1] <= f["end"][1] <= LAND[3]
        assert 5 < f["bend"] < 100, f  # and its sidespin bends its path off the straight line on the way
