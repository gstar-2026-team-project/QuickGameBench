import asyncio
import base64
import hashlib
import importlib.util
from contextlib import asynccontextmanager

import numpy as np
import pytest

from framework import Action
from framework.browser import GAMES_DIR, BrowserGame, launch_browser

pytestmark = pytest.mark.browser

# From games/belt-jigsaw/belt-jigsaw.js.
FRAME_X, FRAME_Y, PIECE = 40, 88, 128
BELT_Y = 568


@asynccontextmanager
async def open_page():
    """The game in step mode with its debug hook, window.jigsaw = {game, draw, reference}."""
    pw, browser = await launch_browser()
    try:
        page = await browser.new_page()
        await page.goto((GAMES_DIR / "belt-jigsaw" / "index.html").as_uri() + "?mode=step&debug=1")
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


def slot(n):
    return [FRAME_X + PIECE * (n % 3) + 64, FRAME_Y + PIECE * (n // 3) + 64]


# Plays the rules alone, without drawing, so thousands of games take seconds. play(seed, policy) sends each frame the
# action policy(game) returns, and returns the final performance, by performance.js, and the rules' gameplay.
PLAY = """
const game = window.jigsaw.game;
const play = (seed, policy) => {
  game.reset(seed);
  while (!game.done) game.step(policy(game) || {});
  return { performance: RealtimeResult.performance({ score: game.score, frames: game.frame, milestones: { ...game.milestones }, gameplay: game.gameplay }), ...game.gameplay };
};
const click = (x, y) => ({ mouse: [x, y], mouse_down: ["left"] });
const slotXY = n => [40 + 128 * (n % 3) + 64, 88 + 128 * Math.floor(n / 3) + 64];
// The first piece wholly in view nearest the feeder, if any, and a click on it.
const nearest = g => g.belt.filter(b => b.x >= 48 && b.x + 128 <= 696).pop();
const pick = b => click(b.x + 64, 632);
let s = 12345;
const random = () => { s = (Math.imul(s, 1103515245) + 12345) >>> 0; return s / 4294967296; };
// A player that sees the game `lag` frames late: it aims at the centre of a wanted piece where the belt, at the speed
// it saw, would have carried it, and after each click waits to see what it did. Then it puts the piece it sees
// selected in its place, if the selection it saw has time left.
const latePlayer = lag => {
  const seen = [];
  let wait = 0;
  return g => {
    seen.push({ frame: g.frame, belt: g.belt.map(b => ({ ...b })), selected: g.selected, selectedAt: g.selectedAt,
      slots: g.slots.slice(), speed: g.speed });
    const f = g.frame + 1, o = seen[f - 1 - lag];
    if (!o || f < wait) return null;
    if (o.selected !== null && o.slots[o.selected] === "empty" && f - o.selectedAt < 36) {
      wait = f + lag + 1;
      return click(...slotXY(o.selected));
    }
    const ahead = o.belt.map(b => ({ ...b, x: b.x - o.speed * lag }))
      .filter(b => o.slots[b.piece] === "empty" && b.x >= 48 && b.x + 128 <= 696).pop();
    if (!ahead) return null;
    wait = f + lag + 1;
    return pick(ahead);
  };
};
"""


def test_the_nine_tiles_of_every_picture_differ_and_none_is_plain():
    tiles = evaluate("""seeds => seeds.map(seed => {
      window.realtimeEnv.reset(seed);
      const ref = window.jigsaw.reference(), out = [];
      for (let n = 0; n < 9; n++) {
        const words = [];
        for (let y = 0; y < 64; y++) for (let x = 0; x < 64; x++) words.push(ref[(64 * Math.floor(n / 3) + y) * 192 + 64 * (n % 3) + x]);
        out.push(words);
      }
      return out;
    })""", list(range(200)))
    for picture in tiles:
        assert len({tuple(t) for t in picture}) == 9
        assert all(len(set(t)) >= 6 for t in picture), "every tile shows more than a plain colour"


def test_each_belt_piece_halved_is_exactly_its_tile_of_the_half_size_picture():
    async def run():
        async with open_page() as page:
            out = []
            for seed in range(10):
                await page.evaluate("seed => window.realtimeEnv.reset(seed)", seed)
                rgb = base64.b64decode(await page.evaluate("() => window.realtimeEnv.frameRGB()"))
                belt = await page.evaluate("() => window.jigsaw.game.belt.map(b => [b.piece, b.x])")
                out.append((np.frombuffer(rgb, np.uint8).reshape(768, 768, 3), belt))
            return out

    for frame, belt in asyncio.run(run()):
        assert [x for _, x in belt] == [80, 240, 400, 560], "four pieces in view at the start"
        for n, x in belt:
            half = frame[BELT_Y:BELT_Y + PIECE:2, x:x + PIECE:2]
            tile = frame[88 + 64 * (n // 3):152 + 64 * (n // 3), 520 + 64 * (n % 3):584 + 64 * (n % 3)]
            assert np.array_equal(half, tile)


def test_a_wrong_place_sends_the_piece_back_and_knocks_the_piece_placed_last_out_with_it():
    r = evaluate(PLAY + """() => {
      const g = game; g.reset(3);
      const n = g.belt[0].piece;
      g.step(click(144, 632));                     // select the first piece in view and put it in its place
      g.step(click(...slotXY(n)));
      const before = { slots: g.slots.slice(), score: g.score };
      const b = nearest(g), m = b.piece, wrong = [...Array(9).keys()].find(k => k !== m && k !== n);
      g.step(pick(b));                             // select another and put it in a wrong place
      g.step(click(...slotXY(wrong)));
      const after = { onBelt: g.belt.some(b => b.piece === m), queue: g.queue.slice(-2), selected: g.selected, wrong: g.wrong,
        slots: g.slots.slice(), score: g.score };
      g.step(click(...slotXY(m)));                 // with nothing selected, a click on the frame does nothing
      return { n, m, before, after, slotsLater: g.slots.slice(), wrongLater: g.wrong };
    }""")
    assert r["before"]["score"] == 1 and r["before"]["slots"][r["n"]] == "placed"
    assert not r["after"]["onBelt"] and r["after"]["queue"] == [r["m"], r["n"]] and r["after"]["selected"] is None
    assert r["after"]["wrong"] == 1 and r["after"]["score"] == 0
    assert r["after"]["slots"] == ["empty"] * 9
    assert r["slotsLater"] == r["after"]["slots"] and r["wrongLater"] == 1


def test_clicking_another_piece_selects_it_instead_and_clicking_the_selected_one_lets_it_go():
    r = evaluate(PLAY + """() => {
      const g = game; g.reset(4);
      const before = g.belt.map(b => b.piece);
      g.step(click(144, 632)); const first = g.selected;
      g.step(click(304, 632)); const second = g.selected;
      g.step(click(304, 632)); const none = g.selected;
      return { before, after: g.belt.map(b => b.piece), first, second, none, selections: g.selections };
    }""")
    assert r["after"][:4] == r["before"], "selecting takes nothing off the belt"
    assert r["first"] == r["before"][0] and r["second"] == r["before"][1] and r["none"] is None
    assert r["selections"] == 2


def test_a_selection_lapses_after_one_and_a_half_seconds():
    r = evaluate(PLAY + """() => {
      const g = game; g.reset(8);
      g.step(click(624, 632));                     // the fourth piece, far from the end
      const n = g.selected, out = [];
      for (let f = 0; f < 36; f++) { out.push(g.selected); g.step({}); }
      return { n, out, after: g.selected, onBelt: g.belt.some(b => b.piece === n) };
    }""")
    assert r["n"] is not None and r["out"] == [r["n"]] * 36 and r["after"] is None and r["onBelt"]


def test_the_belt_runs_slows_and_stops_in_spells_and_lets_pieces_out_in_a_random_order():
    r = evaluate(PLAY + """seeds => seeds.map(seed => {
      const g = game; g.reset(seed);
      const start = g.belt.map(b => b.piece).concat(g.queue), speeds = [], order = [];
      for (let f = 0; f < 900; f++) {
        const before = g.belt.map(b => b.piece);
        g.step({ keys_down: [" "] });                          // no key does anything
        speeds.push(g.speed);
        for (const b of g.belt) if (!before.includes(b.piece) && order.length < 5) order.push(b.piece);
      }
      return { start, speeds, order, recycled: g.recycled };
    })""", list(range(40)))
    fifo = 0
    for game in r:
        speeds = game["speeds"]
        assert min(speeds) >= 0 and max(speeds) <= 10
        assert all(abs(a - b) <= 1 for a, b in zip(speeds, speeds[1:])), "the belt eases from one speed to the next"
        assert game["recycled"] >= 9, "every piece comes round"
        fifo += game["order"] == game["start"][4:]
    assert any(0 in g["speeds"][100:] for g in r) and any(10 in g["speeds"] for g in r)
    assert fifo < 4, "the feeder lets out the pieces it holds in a random order"


def test_a_misplaced_piece_comes_back():
    r = evaluate(PLAY + """() => {
      const g = game; g.reset(8);
      const b = nearest(g), n = b.piece;
      g.step(pick(b)); g.step(click(...slotXY((n + 1) % 9)));
      const seen = [];
      for (let f = 0; f < 900; f++) { g.step({}); g.belt.forEach(b => seen.push(b.piece)); }
      return seen.includes(n);
    }""")
    assert r


def test_the_game_ends_once_every_piece_is_placed():
    r = evaluate(PLAY + """() => {
      // A player that peeks at the rules: select the first piece in view and put it in its place.
      const out = play(6, g => {
        if (g.frame % 2) return null;
        if (g.selected !== null) return click(...slotXY(g.selected));
        const b = nearest(g);
        return b ? pick(b) : null;
      });
      return { ...out, frame: game.frame, milestones: game.milestones };
    }""")
    assert r["performance"] == 1 and r["placed"] == 9 and r["frame"] < 24 * 60
    assert all(v is not None for v in r["milestones"].values())


def test_a_player_a_quarter_second_late_places_every_piece():
    """A person's reaction time: 6 frames late, it still places all nine, on seed 5 and on others."""
    got = evaluate(PLAY + """seeds => seeds.map(seed => play(seed, latePlayer(6)).performance)""", [5] + list(range(100)))
    assert got[0] == 1 and sum(got) / len(got) >= 0.99


@pytest.mark.parametrize("every", [24, 108])
def test_a_random_clicker_scores_at_most_a_tenth_on_average(every):
    """Every second, or every 4.5 s, the time a model takes to answer: a click anywhere."""
    mean = evaluate(PLAY + """every => {
      let total = 0;
      for (let seed = 0; seed < 400; seed++) total += play(seed, g => g.frame % every !== 1 ? null
        : click(Math.floor(random() * 768), Math.floor(random() * 768))).performance;
      return total / 400;
    }""", every)
    assert mean <= 0.1, mean


def test_a_player_who_puts_each_piece_in_a_random_empty_place_scores_at_most_a_tenth_on_average():
    mean = evaluate(PLAY + """() => {
      let total = 0;
      for (let seed = 0; seed < 1000; seed++) total += play(seed, g => {
        if (g.frame % 2) return null;
        if (g.selected !== null) {
          const open = [...Array(9).keys()].filter(n => g.slots[n] === "empty");
          return click(...slotXY(open[Math.floor(random() * open.length)]));
        }
        const b = nearest(g);
        return b ? pick(b) : null;
      }).performance;
      return total / 1000;
    }""")
    assert mean <= 0.1, mean


def test_a_player_that_sees_the_game_4_5_s_late_scores_at_most_a_tenth_on_average():
    """The time a model takes to answer: its selection has run out before it sees it, so it never places a piece."""
    mean = evaluate(PLAY + """() => {
      let total = 0;
      for (let seed = 0; seed < 200; seed++) total += play(seed, latePlayer(108)).performance;
      return total / 200;
    }""")
    assert mean <= 0.1, mean


# On seed 5, these frames are the same as when the game was made: the first, one with a piece selected and its bar
# running out, one with the piece placed and the belt running, and the end screen. The player selects the second piece in view at frame 10, puts it in place at 20, and
# then does nothing.
GOLDEN = {
    0: "09366949b6f26bae6a6599c7323ec7d699c57f86e50d398307b2ab3433ff9783",
    15: "f64c53800b6fef584daa5d71c970f27cebb3d93c45ae8c54cf39d456a0af8ba5",
    36: "c6e64be128107a0abe846886ff2d3f91e8644144338915e9f5017e823e213625",
    1440: "02eadde2e68861f6dd83a91ddf222616ba8db3efbc93f824b597dd7d2b0d0cb0",
}


def test_these_frames_on_seed_5_are_the_same_as_when_the_game_was_made():
    digests = evaluate("""frames => {
      const env = window.realtimeEnv, g = window.jigsaw.game; env.reset(5);
      const out = {};
      for (let f = 0; f <= 1440; f++) {
        if (frames.includes(f)) out[f] = env.frameRGB();
        if (f === 1440) break;
        const at = f === 10 ? [g.belt[1].x + 64, 632] : f === 20 ? [40 + 128 * (g.selected % 3) + 64, 88 + 128 * Math.floor(g.selected / 3) + 64] : null;
        env.step(at ? { mouse: at, mouse_down: ["left"] } : {});
      }
      return out;
    }""", list(GOLDEN))
    got = {int(f): hashlib.sha256(base64.b64decode(rgb)).hexdigest() for f, rgb in digests.items()}
    assert got == GOLDEN


def test_the_oracle_places_every_piece_on_more_seeds():
    spec = importlib.util.spec_from_file_location("belt_jigsaw_oracle", GAMES_DIR / "belt-jigsaw" / "oracle" / "solver.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    async def run(seeds):
        pw, browser = await launch_browser()
        try:
            out = []
            for seed in seeds:
                game = await BrowserGame.open(browser, "belt-jigsaw")
                frame, state = await game.reset(seed)
                oracle, index = module.Oracle(), 0
                while not state["done"]:
                    frame, state = await game.step(oracle.act(index, frame) or Action())
                    index += 1
                out.append(state["result"]["gameplay"]["placed"])
                await game.close()
            return out
        finally:
            await browser.close()
            await pw.stop()

    assert asyncio.run(run([10, 11, 12, 13])) == [9, 9, 9, 9]
