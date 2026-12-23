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

# From games/sheepdog/sheepdog.js.
F, FIELD_X, FIELD_Y, FX = 672, 48, 80, 256


@asynccontextmanager
async def open_page():
    """The game in step mode with its debug hook, window.sheepdog = {game, draw}."""
    pw, browser = await launch_browser()
    try:
        page = await browser.new_page()
        await page.goto((GAMES_DIR / "sheepdog" / "index.html").as_uri() + "?mode=step&debug=1")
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
const game = window.sheepdog.game, FX = 256, F = 672;
const play = (seed, policy) => {
  game.reset(seed);
  while (!game.done) game.step(policy(game) || {});
  return { performance: RealtimeResult.performance({ score: game.score, frames: game.frame, milestones: { ...game.milestones }, gameplay: game.gameplay }), ...game.gameplay };
};
const click = (x, y) => ({ mouse: [x, y], mouse_down: ["left"] });
let s = 12345;
const random = () => { s = (Math.imul(s, 1103515245) + 12345) >>> 0; return s / 4294967296; };
// Scripts that never look at the screen, each a list of clicks it repeats.
const sweep = (points, every) => g => g.frame % every === 1 ? click(...points[Math.floor(g.frame / every) % points.length]) : null;
const edge = [];
for (let i = 0; i < 8; i++) edge.push([60 + 81 * i, 100]);
for (let i = 0; i < 8; i++) edge.push([708, 100 + 80 * i]);
for (let i = 0; i < 8; i++) edge.push([708 - 81 * i, 740]);
for (let i = 0; i < 8; i++) edge.push([60, 740 - 80 * i]);
const BLIND = {
  corners: sweep([[60, 100], [708, 100], [708, 740], [60, 740]], 72),
  centre_out: sweep([[384, 416], [60, 100], [384, 416], [708, 100], [384, 416], [708, 740], [384, 416], [60, 740]], 60),
  perimeter: sweep(edge, 12),
  rows: sweep([...Array(16).keys()].map(k => [k % 2 ? 60 : 708, 100 + (k % 8) * 90]), 48),
  columns: sweep([...Array(16).keys()].map(k => [60 + (k % 8) * 92, k % 2 ? 100 : 740]), 48),
};
"""


def test_the_pen_is_in_every_corner_and_no_sheep_starts_within_the_dogs_reach():
    r = evaluate("""seeds => seeds.map(seed => {
      const g = window.sheepdog.game; g.reset(seed);
      return { corner: g.corner, zone: g.zone.map(v => v / 256), dog: g.dog.map(v => v / 256), sheep: g.sheep.map(s => s.p.map(v => v / 256)) };
    })""", list(range(400)))
    counts = [sum(x["corner"] == c for x in r) for c in range(4)]
    assert min(counts) >= 70, counts
    for x in r:
        for u, v in x["sheep"]:
            assert u + v > F, "every sheep starts in the half of the field away from the pen"
            assert np.hypot(u - x["dog"][0], v - x["dog"][1]) > 160


def test_the_pen_is_drawn_in_the_seeds_corner():
    async def run():
        async with open_page() as page:
            out = []
            for seed in range(12):
                corner = await page.evaluate("seed => { window.realtimeEnv.reset(seed); return window.sheepdog.game.corner; }", seed)
                rgb = base64.b64decode(await page.evaluate("() => window.realtimeEnv.frameRGB()"))
                out.append((corner, np.frombuffer(rgb, np.uint8).reshape(768, 768, 3)))
            return out

    straw = np.array([0x3E, 0x37, 0x26])
    for corner, frame in asyncio.run(run()):
        x = FIELD_X + (F - 20 if corner & 1 else 20)
        y = FIELD_Y + (F - 20 if corner & 2 else 20)
        assert (frame[y, x] == straw).all()
        x = FIELD_X + (20 if corner & 1 else F - 20)
        assert not (frame[y, x] == straw).all()


def test_an_idle_dog_pens_nothing_and_the_sheep_stay_in_their_zone():
    r = evaluate(PLAY + """seeds => seeds.map(seed => {
      const out = play(seed, () => null);
      const far = Math.max(...game.sheep.map(s => Math.hypot(s.p[0] - game.zone[0], s.p[1] - game.zone[1]) / 256));
      return { penned: out.penned, far };
    })""", list(range(100)))
    assert all(x["penned"] == 0 for x in r)
    assert max(x["far"] for x in r) <= 96 + 30   # the zone, give or take the push between sheep


def test_sheep_driven_out_of_their_zone_stray_only_once_the_dog_has_stood_still_1_25_s():
    """Sheep are driven out of the zone, then the dog stops: they keep still for 1.25 s, then bolt, each its own way."""
    r = evaluate(PLAY + """() => {
      game.reset(5);
      // Send the dog through the flock's zone, so sheep run out of it, then to the field's corner farthest from their zone.
      const z = game.toScreen(Math.round(game.zone[0] / FX), Math.round(game.zone[1] / FX));
      game.step(click(z[0], z[1]));
      for (let i = 0; i < 120; i++) game.step({});
      const away = [[F, 0], [0, F]].sort((p, q) => Math.hypot(q[0] * FX - game.zone[0], q[1] * FX - game.zone[1]) - Math.hypot(p[0] * FX - game.zone[0], p[1] * FX - game.zone[1]))[0];
      game.step(click(...game.toScreen(...away)));
      while (game.dogTo) game.step({});
      const out = () => game.sheep.filter(s => s.penned === null && Math.hypot(s.p[0] - game.zone[0], s.p[1] - game.zone[1]) > 100 * FX && Math.hypot(s.p[0] - game.dog[0], s.p[1] - game.dog[1]) > 170 * FX);
      const ids = out().map(s => game.sheep.indexOf(s));
      const pos = () => ids.map(i => game.sheep[i].p.slice());
      const a = pos(); for (let i = 0; i < 28; i++) game.step({}); const b = pos();
      for (let i = 0; i < 60; i++) game.step({}); const c = pos();
      const moved = (p, q) => p.map((x, i) => Math.hypot(x[0] - q[i][0], x[1] - q[i][1]) / FX);
      const dirs = ids.map((i, k) => Math.atan2(c[k][1] - b[k][1], c[k][0] - b[k][0]));
      return { n: ids.length, still: moved(a, b), strayed: moved(b, c), dirs };
    }""")
    assert r["n"] >= 2, r
    assert max(r["still"]) < 1, "they graze while the dog has stood still under 1.25 s"
    assert sorted(r["strayed"])[len(r["strayed"]) // 2] > 40, "then they bolt, unless a fence or the edge holds one"
    assert len({round(d, 1) for d in r["dirs"]}) > 1, "each its own way"


@pytest.mark.parametrize("every", [24, 108])
def test_a_random_clicker_scores_at_most_a_tenth_on_average(every):
    """A click anywhere every second, or every 4.5 s, the time a model takes to answer."""
    mean = evaluate(PLAY + """every => {
      let total = 0;
      for (let seed = 0; seed < 400; seed++) total += play(seed, g => g.frame % every === 1 ? click(Math.floor(random() * 768), Math.floor(random() * 768)) : null).performance;
      return total / 400;
    }""", every)
    assert mean <= 0.1, mean


def test_a_script_that_never_looks_scores_at_most_a_tenth_on_average():
    means = evaluate(PLAY + """() => {
      const out = {};
      for (const [name, policy] of Object.entries(BLIND)) {
        let total = 0;
        for (let seed = 0; seed < 200; seed++) total += play(seed, policy).performance;
        out[name] = total / 200;
      }
      return out;
    }""")
    assert max(means.values()) <= 0.1, means


def test_a_sheep_pushed_into_a_fence_slides_along_it_into_the_gate_and_never_crosses_it():
    r = evaluate("""() => {
      const g = window.sheepdog.game; g.reset(1);
      // One sheep just outside the funnel's first fence, the dog behind it pushing it into the fence at a slant, and the
      // others far away.
      g.sheep.slice(1).forEach((s, i) => { s.p = [(500 + 30 * (i % 3)) * 256, (560 + 40 * Math.floor(i / 3)) * 256]; });
      const s = g.sheep[0];
      s.p = [230 * 256, 50 * 256];
      g.dog = [290 * 256, 90 * 256];
      const path = [];
      for (let i = 0; i < 90 && s.penned === null; i++) { g.step({}); path.push(s.p.map(v => v / 256)); }
      return { path, penned: s.penned };
    }""")
    # The fence runs from (162, 54) to (270, 0): along it the sheep stays on the field's side, below the line.
    for u, v in r["path"]:
        if u >= 170:
            assert v >= 54 - (u - 162) / 2 + 16, (u, v)
    assert r["penned"] is not None, "it slid along the fence and through the gate"


def test_the_dog_walks_6_pixels_a_frame_and_stops_where_it_was_sent():
    r = evaluate("""() => {
      const g = window.sheepdog.game; g.reset(2);
      const [x, y] = g.toScreen(400, 200);
      g.step({ mouse: [x, y], mouse_down: ["left"] });
      const steps = [];
      let last = g.dog.slice();
      for (let i = 0; i < 60; i++) { g.step({}); steps.push(Math.hypot(g.dog[0] - last[0], g.dog[1] - last[1]) / 256); last = g.dog.slice(); }
      g.step({ mouse: [10, 10], mouse_down: ["left"] });   // outside the field: no move
      return { steps, dog: g.dog.map(v => v / 256), moves: g.moves };
    }""")
    assert max(r["steps"]) <= 6.01 and r["steps"][0] > 5.9
    assert r["dog"] == [400, 200] and r["steps"][-1] == 0
    assert r["moves"] == 1


# With no input on seed 5, these frames are the same as when the game was made: the first, one 20 s in, and the end
# screen.
GOLDEN = {
    0: "85860b9a66cf4f0cedd682b4d179e8028ddde0cf15b5d53bbf2c77886204faeb",
    480: "c40b551f1bb935f2e69993ce17d754959a166e3d6b2a6d16abdc0dbcef7f7355",
    1440: "09af83c0a5de2cb89150a6e71feba5cea14a2cfc8b1f0b743b8a14535919b437",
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


def test_the_oracle_pens_every_sheep_on_more_seeds():
    spec = importlib.util.spec_from_file_location("sheepdog_oracle", GAMES_DIR / "sheepdog" / "oracle" / "solver.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    async def run(seeds):
        pw, browser = await launch_browser()
        try:
            out = []
            for seed in seeds:
                game = await BrowserGame.open(browser, "sheepdog")
                frame, state = await game.reset(seed)
                oracle, index = module.Oracle(), 0
                while not state["done"]:
                    frame, state = await game.step(oracle.act(index, frame) or Action())
                    index += 1
                out.append(state["result"]["gameplay"]["penned"])
                await game.close()
            return out
        finally:
            await browser.close()
            await pw.stop()

    assert asyncio.run(run([10, 11, 12, 13])) == [8, 8, 8, 8]
