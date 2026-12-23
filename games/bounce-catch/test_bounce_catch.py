import asyncio
import base64
import hashlib
import importlib.util
from contextlib import asynccontextmanager

import pytest

from framework import Action
from framework.browser import GAMES_DIR, BrowserGame, launch_browser

pytestmark = pytest.mark.browser

# From games/bounce-catch/bounce-catch.js.
X0, XMIN, XMAX, HALF, SPEED = 384, 44, 724, 32, 12
AWAY = 88
BOUNCES = [0, 1, 1, 2, 2]
FIRST, GAP, FLIGHT, END = 12, 24, 96, 1440


@asynccontextmanager
async def open_page():
    """The game in step mode with its debug hook, window.bounce = {game, draw}."""
    pw, browser = await launch_browser()
    try:
        page = await browser.new_page()
        await page.goto((GAMES_DIR / "bounce-catch" / "index.html").as_uri() + "?mode=step&debug=1")
        await page.wait_for_function("() => window.realtimeEnv !== undefined")
        yield page
    finally:
        await browser.close()
        await pw.stop()


def evaluate(script: str, arg=None):
    async def run():
        async with open_page() as page:
            return await page.evaluate(script, arg)
    return asyncio.run(run())


# Plays the rules alone, without drawing, so thousands of games take seconds. play(seed, targets) moves the mouse to
# targets(frame, game) where it gives one, and returns the final performance and the rules' state.
PLAY = """
const game = window.bounce.game;
const play = (seed, targets) => {
  game.reset(seed);
  while (!game.done) {
    const x = targets(game.frame + 1, game);
    game.step(x == null ? {} : { mouse: [x, 400] });
  }
  return { performance: RealtimeResult.performance({ score: game.score, frames: game.frame, milestones: { ...game.milestones }, gameplay: game.gameplay }), caught: game.caught, missed: game.missed, frame: game.frame };
};
// A player with perfect physics that looks every `every` frames, and whose move arrives `lag` frames after its look:
// it works out the landing of the ball in flight, if any, exactly.
const slow = (seed, every, lag, phase) => {
  const moves = new Map();
  return play(seed, (f, g) => {
    if ((f + phase) % every === 0) {
      const b = g.balls[g.balls.length - 1];
      if (b && b.caught === null && f >= b.launch) moves.set(f + lag, b.land);
    }
    return moves.has(f) ? moves.get(f) : null;
  });
};
"""


def test_each_ball_lands_away_from_the_basket_with_its_waves_bounces():
    """Every ball lands on the floor between the walls, at least a basket and a ball from where the basket was when
    it fired, after its wave's bounces, and a missed wave repeats with a ball aimed elsewhere."""
    runs = evaluate(PLAY + """() => {
      const out = [];
      for (let seed = 0; seed < 200; seed++) {
        play(seed, f => (f % 60 === 1 ? 64 + ((seed * 97 + f * 31) % 641) : null));
        out.push(game.balls.map(b => ({ ...b })));
      }
      return out;
    }""")
    span = XMAX - XMIN
    for balls in runs:
        wave = 0
        for b in balls:
            assert XMIN + 4 <= b["land"] <= XMAX - 4 and abs(b["land"] - b["from"]) > AWAY, b
            assert b["bounces"] == BOUNCES[wave]
            assert b["lands"] - b["launch"] == FLIGHT
            assert len(b["hits"]) == b["bounces"], "the drawing's wall impacts are the planned bounces"
            u = X0 + b["vx"] * FLIGHT
            assert abs(((u - XMIN) // span) if u >= XMIN else (-(XMIN - u) // span)) == b["bounces"]
            wave += b["caught"] is True
        assert balls[0]["launch"] == FIRST
        assert all(n["launch"] == p["lands"] + GAP for p, n in zip(balls, balls[1:]))


def test_a_basket_parked_anywhere_catches_at_most_one_ball():
    """Each ball lands away from where the basket is as it fires, so a basket parked anywhere, once there, catches
    nothing more: at most a ball fired while it was still on its way."""
    scores = evaluate(PLAY + """() => {
      const out = [];
      for (let seed = 0; seed < 40; seed++) for (let x = 64; x <= 704; x += 16) out.push(play(seed, f => f === 1 ? x : null));
      return out;
    }""")
    assert max(s["caught"] for s in scores) <= 1


@pytest.mark.parametrize("every", [24, 108])
def test_a_random_basket_scores_little(every):
    """A basket sent to a random spot every second, or every 4.5 s, the time a model takes to answer."""
    mean = evaluate(PLAY + """every => {
      let s = 12345, total = 0;
      const random = () => { s = (Math.imul(s, 1103515245) + 12345) >>> 0; return s / 4294967296; };
      for (let seed = 0; seed < 400; seed++) total += play(seed, f => f % every === 1 ? 64 + Math.floor(random() * 641) : null).performance;
      return total / 400;
    }""", every)
    assert mean <= 0.1, mean


@pytest.mark.parametrize("every, lag, most", [(24, 12, 1), (36, 36, 1), (108, 108, 0.1)])
def test_a_player_that_answers_slowly_catches_little(every, lag, most):
    """A person, looking all the time and moving within half a second, clears every wave, and so does a player that
    answers in 1.5 s. A player that answers in 4.5 s sees a ball only after it has landed, or too late to move."""
    means = evaluate(PLAY + """([every, lag]) => {
      let total = 0, n = 0;
      for (let seed = 0; seed < 200; seed++) for (const phase of [0, Math.floor(every / 2)]) { total += slow(seed, every, lag, phase).performance; n++; }
      return total / n;
    }""", [every, lag])
    if most == 1:
        assert means == 1, means
    else:
        assert means <= most, means


def test_a_ball_is_caught_when_its_centre_lands_inside_the_basket():
    """The basket waits at the first landing, offset by d: a ball is caught for |d| up to half the basket's width."""
    caught = evaluate(PLAY + """offsets => offsets.map(d => {
      const g = window.bounce.game; g.reset(5);
      while (!g.balls.length) g.step({});
      const land = g.balls[0].land;
      g.reset(5);
      let first = null;
      play(5, (f, g) => (g.balls.length && first === null ? (first = land + d) : null));
      return g.balls[0].caught ? 1 : 0;
    })""", [-33, -32, 0, 32, 33])
    # The basket's centre is clamped to the field, which the first landing allows on this seed.
    assert caught == [0, 1, 1, 1, 0]


def test_the_basket_moves_at_most_12_pixels_a_frame_toward_the_mouse():
    xs = evaluate("""() => {
      const g = window.bounce.game; g.reset(5);
      const xs = [g.bx];
      g.step({ mouse: [700, 300] });
      xs.push(g.bx);
      for (let i = 0; i < 40; i++) { g.step({}); xs.push(g.bx); }
      return xs;
    }""")
    steps = [b - a for a, b in zip(xs, xs[1:])]
    assert max(steps) == SPEED and min(steps) == 0 and xs[-1] == 700


# With no input on seed 5, these frames are the same as when the game was made: the first, one with a ball in
# flight, and the end screen.
GOLDEN = {
    0: "abb5b049a67713f8e1d55a112c36cb0ded66482d7f62b6890c7e4800a0f4d439",
    150: "4283aab31012812ec8e4bf238672768acf2ae64754074e07846ca669c097fd9d",
    1440: "0d28c0a4b47e543a925747df31c15b6f7e9d151c35e8718ab419db683d8599ed",
}


def test_doing_nothing_on_seed_5_draws_the_same_frames():
    digests = evaluate("""frames => {
      const env = window.realtimeEnv; env.reset(5);
      const out = {};
      for (let f = 0; f <= 1440; f++) {
        if (frames.includes(f)) out[f] = env.frameRGB();
        if (f < 1440) env.step({});
      }
      return out;
    }""", list(GOLDEN))
    got = {int(f): hashlib.sha256(base64.b64decode(rgb)).hexdigest() for f, rgb in digests.items()}
    assert got == GOLDEN


def test_the_oracle_catches_every_ball_on_more_seeds():
    spec = importlib.util.spec_from_file_location("bounce_catch_oracle", GAMES_DIR / "bounce-catch" / "oracle" / "solver.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    async def run(seeds):
        pw, browser = await launch_browser()
        try:
            out = []
            for seed in seeds:
                game = await BrowserGame.open(browser, "bounce-catch")
                frame, state = await game.reset(seed)
                oracle, index = module.Oracle(), 0
                while not state["done"]:
                    frame, state = await game.step(oracle.act(index, frame) or Action())
                    index += 1
                out.append(state["result"]["gameplay"]["caught"])
                await game.close()
            return out
        finally:
            await browser.close()
            await pw.stop()

    assert asyncio.run(run([10, 11, 12, 13])) == [5, 5, 5, 5]
