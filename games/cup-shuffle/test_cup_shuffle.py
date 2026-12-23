import asyncio
import base64
import hashlib
import importlib.util
from contextlib import asynccontextmanager

import pytest

from framework import Action
from framework.browser import GAMES_DIR, BrowserGame, launch_browser

pytestmark = pytest.mark.browser

# From games/cup-shuffle/cup-shuffle.js.
SLOTS = [192, 384, 576]
RIM_W, CUP_TALL = 148, 138  # the box around a cup: its rim's width, and its height with the knob on top


@asynccontextmanager
async def open_page():
    """The game in step mode with its debug hook, window.cups = {game, draw}."""
    pw, browser = await launch_browser()
    try:
        page = await browser.new_page()
        await page.goto((GAMES_DIR / "cup-shuffle" / "index.html").as_uri() + "?mode=step&debug=1")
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


# Plays the rules alone, without drawing, so thousands of games take seconds. play(seed, policy) sends each frame the
# action policy(game) returns, and returns the final performance and the rules' gameplay.
PLAY = """
const game = window.cups.game;
const play = (seed, policy) => {
  game.reset(seed);
  while (!game.done) game.step(policy(game) || {});
  return { performance: RealtimeResult.performance({ score: game.score, frames: game.frame, milestones: { ...game.milestones }, gameplay: game.gameplay }), ...game.gameplay };
};
const click = (x, y) => ({ mouse: [x, y], mouse_down: ["left"] });
const start = (g) => click([192, 384, 576][g.coin], 300);   // a click on the lifted cup
let s = 12345;
const random = () => { s = (Math.imul(s, 1103515245) + 12345) >>> 0; return s / 4294967296; };
"""


def test_cups_never_touch_during_any_swap():
    """Every swap of every round, frame by frame: the boxes around the three cups never meet, so no cup hides another."""
    frames = evaluate("""() => {
      const g = window.cups.game, out = [];
      for (let r = 0; r < g.rounds.length; r++) for (const pair of [[0, 1], [1, 2], [0, 2]]) {
        g.reset(0);
        g.round = r; g.rounds[r].pairs = [pair]; g.phase = "swap"; g.start = 0; g.swap = 0;
        for (let t = 0; t <= g.rounds[r].frames; t++) out.push(g.cups(t));
      }
      return out;
    }""")
    gaps = []
    for cups in frames:
        for i in range(3):
            for j in range(i + 1, 3):
                a, b = cups[i], cups[j]
                gaps.append(max(abs(a["x"] - b["x"]) - RIM_W, abs(a["y"] - b["y"]) - CUP_TALL))
    assert min(gaps) > 0, min(gaps)


def test_once_the_coin_is_covered_every_frame_is_the_same_wherever_it_is():
    """Two games with the same swaps but the coin under different cups draw the same frames from the first swap to the
    pick: only the cups' motion tells where the coin went."""
    digests = evaluate("""() => {
      const env = window.realtimeEnv, g = window.cups.game, runs = [];
      const hash = (str) => { let h = 2166136261; for (let i = 0; i < str.length; i++) h = Math.imul(h ^ str.charCodeAt(i), 16777619); return h >>> 0; };
      for (const coin of [0, 1, 2]) {
        env.reset(5);
        g.coin = coin;
        const seen = [];
        for (let f = 1; f <= 120; f++) {
          env.step(f === 10 ? { mouse: [[192, 384, 576][coin], 300], mouse_down: ["left"] } : {});
          if (g.phase === "swap" || g.phase === "pick") seen.push(hash(env.frameRGB()));
        }
        runs.push(seen);
      }
      return runs;
    }""")
    assert len(digests[0]) > 60
    assert digests[0] == digests[1] == digests[2]


@pytest.mark.parametrize("cheat", ["guess", "random"])
def test_guessing_scores_at_most_an_eighth_on_average(cheat):
    """A player that starts every shuffle and then clicks a random cup, and one that clicks a random spot every second.
    Guessing every round reaches the goal only with four or five right of five, 11 in 243."""
    mean = evaluate(PLAY + """cheat => {
      const policy = cheat === "guess"
        ? (g) => g.phase === "show" || g.phase === "rest" ? start(g) : g.phase === "pick" ? click([192, 384, 576][Math.floor(random() * 3)], 400) : null
        : (g) => g.frame % 24 !== 0 ? null : click(Math.floor(random() * 768), Math.floor(random() * 768));
      let total = 0;
      for (let seed = 0; seed < 1000; seed++) total += play(seed, policy).performance;
      return total / 1000;
    }""", cheat)
    assert mean <= 0.125, mean


def test_clicks_count_only_when_the_game_waits_for_them():
    """Space does nothing, and nor does a click away from the lifted cup while it waits, a click on the lifted cup starts
    the shuffle, a click during it does nothing, and no pick within 2 s scores 0 and moves on to the next round."""
    log = evaluate(PLAY + """() => {
      const g = window.cups.game; g.reset(5);
      const out = [];
      const other = [192, 384, 576][(g.coin + 1) % 3];
      g.step({ keys_down: [" "] }); out.push(g.phase);          // Space while the coin shows
      g.step(click(40, 40)); out.push(g.phase);                 // a click away from the coin
      g.step(click(other, 430)); out.push(g.phase);             // a click on another cup
      g.step(start(g)); out.push(g.phase);                      // a click on the lifted cup: it comes down
      while (g.phase !== "swap") g.step({});
      g.step(click(384, 400)); out.push(g.phase + " " + g.swap); // a click during the swap
      while (g.phase !== "pick") g.step({});
      const at = g.frame;
      while (g.phase === "pick") g.step({});
      out.push(g.frame - at, g.rounds[0].outcome, g.score);
      while (g.phase !== "show") g.step({});
      out.push(g.round);
      return out;
    }""")
    assert log == ["show", "show", "show", "drop", "swap 0", 48, "timeout", 0, 1]


def test_a_shuffle_not_started_in_time_starts_on_its_own():
    """With no clicks, the first shuffle starts after 5 s and each later one after 2 s, a click on the coin under the
    lifted cup starts one too, and the game ends with every round played and none picked."""
    log = evaluate(PLAY + """() => {
      const g = window.cups.game, waits = [];
      g.reset(5);
      while (!g.done) {
        const at = g.frame;
        while (!g.done && g.phase === "show") g.step({});
        if (!g.done) waits.push(g.frame - at);
        while (!g.done && g.phase !== "show") g.step({});
      }
      const idle = { waits, frame: g.frame, ...g.gameplay, score: g.score };
      g.reset(5); g.step(click([192, 384, 576][g.coin], 430));
      return { idle, coin: g.phase };
    }""")
    assert log["idle"]["waits"] == [120, 48, 48, 48, 48], log
    assert log["idle"]["frame"] < 50 * 24 and log["idle"]["timeouts"] == 5 and log["idle"]["click_starts"] == 0, log
    assert log["idle"]["score"] == 0 and log["coin"] == "drop", log


def test_each_round_starts_with_the_coin_where_the_last_left_it():
    """The coin never jumps: each round starts with it under the cup where the last round left it, and that cup stays
    lifted from the reveal into the next round, whether the pick was right, wrong or missing."""
    log = evaluate(PLAY + """() => {
      const g = window.cups.game, out = [];
      for (const seed of [1, 2, 3, 4, 5, 6, 7, 8]) {
        g.reset(seed);
        let k = 0;
        while (!g.done) {
          if (g.phase === "show") g.step(start(g));
          else if (g.phase === "pick") {
            // Right, then wrong, then no pick, in turn.
            const kind = k++ % 3;
            if (kind === 0) g.step(click([192, 384, 576][g.coin], 400));
            else if (kind === 1) g.step(click([192, 384, 576][(g.coin + 1) % 3], 400));
            else while (g.phase === "pick") g.step({});
            const ended = g.coin, round = g.round;
            let lowest = 80;
            while (!g.done && g.phase !== "show") { g.step({}); if (g.frame - g.start >= 13) lowest = Math.min(lowest, g.cups()[g.coin].lift); }
            if (!g.done) out.push([g.round === round + 1, g.coin === ended, lowest, g.cups()[g.coin].lift]);
          } else g.step({});
        }
      }
      return out;
    }""")
    assert len(log) == 32 and all(entry == [True, True, 80, 80] for entry in log), log


def test_a_click_picks_the_cup_under_it():
    """The pick is the cup whose width the click is over, between y 200 and 660: anywhere else is no pick yet."""
    picks = evaluate(PLAY + """points => points.map(([x, y]) => {
      const g = window.cups.game; g.reset(5);
      g.step(start(g));
      while (g.phase !== "pick") g.step({});
      g.step(click(x, y));
      return g.phase === "reveal" ? g.rounds[0].chosen : null;
    })""", [[122, 400], [121, 400], [262, 400], [263, 400], [384, 200], [384, 199], [576, 660], [576, 661]])
    assert picks == [0, None, 0, None, 1, None, 2, None]


# With no input on seed 5, these frames are the same as when the game was made: the first, one with the coin's cup
# lifted, and the end screen.
GOLDEN = {
    0: "7583634bea3eb5ec448db0bb795a1c25acd5fcb69e4ae1005e89c17107704574",
    12: "de4399e4d4dbdc7674120711d08a7ccc3d932a6c793d5ac39070fdcb8a4e6d05",
    1440: "d711f1b10c09d9328e8951636f0e8280c5bf366cbebb065f2b6a58be172c62a9",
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


def test_the_oracle_finds_every_coin_on_more_seeds():
    spec = importlib.util.spec_from_file_location("cup_shuffle_oracle", GAMES_DIR / "cup-shuffle" / "oracle" / "solver.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    async def run(seeds):
        pw, browser = await launch_browser()
        try:
            out = []
            for seed in seeds:
                game = await BrowserGame.open(browser, "cup-shuffle")
                frame, state = await game.reset(seed)
                oracle, index = module.Oracle(), 0
                while not state["done"]:
                    frame, state = await game.step(oracle.act(index, frame) or Action())
                    index += 1
                out.append(state["result"]["gameplay"]["raw_score"])
                await game.close()
            return out
        finally:
            await browser.close()
            await pw.stop()

    assert asyncio.run(run([10, 11, 12, 13])) == [5, 5, 5, 5]
