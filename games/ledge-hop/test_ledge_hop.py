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

# From games/ledge-hop/ledge-hop.js: the tile, the runner's box, a plank's width, the camera's lead on the runner,
# the trail from the start to the flag, in pixels, and the episode's steps.
TILE, PW, PH, PLANK_W, LEAD, TRAIL, STEPS = 48, 30, 42, 96, 260, 5559, 1440
# A fire vent's spells, in steps: quiet, glowing and burning, and its flame's width and height.
OFF_MIN, OFF_MAX, WARN, ON_MIN, ON_MAX, FLAME_W, FLAME_H = 24, 48, 36, 48, 96, 36, 168
QUIET, GLOW, BURN = 0, 1, 2


@asynccontextmanager
async def open_game(seed):
    """The game in step mode with its debug hook, window.ledgeHop = {game, draw}, reset to a seed."""
    pw, browser = await launch_browser()
    try:
        game = await BrowserGame.open(browser, "ledge-hop")
        await game.page.goto((GAMES_DIR / "ledge-hop" / "index.html").as_uri() + "?mode=step&debug=1")
        await game.page.wait_for_function("() => window.realtimeEnv !== undefined")
        await game.reset(seed)
        yield game
    finally:
        await browser.close()
        await pw.stop()


async def full_frame(game) -> np.ndarray:
    raw = base64.b64decode(await game.page.evaluate("() => window.realtimeEnv.frameRGB()"))
    return np.frombuffer(raw, dtype=np.uint8).reshape(768, 768, 3)


async def rules(game) -> dict:
    return await game.page.evaluate("() => window.ledgeHop.game.snapshot()")


async def scene(game, script: str) -> np.ndarray:
    """Set up a scene through the debug hook, with the game as g, draw it and return its frame."""
    await game.page.evaluate("js => { const { game: g, draw } = window.ledgeHop; new Function('g', js)(g); draw(g); }", script)
    return await full_frame(game)


def oracle():
    spec = importlib.util.spec_from_file_location("ledge_hop_oracle", GAMES_DIR / "ledge-hop" / "oracle" / "solver.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# With no input on seed 5 the runner stands at the start until the time runs out at step 1440, while the first vent
# flares up and dies down. Matching these frames checks that every machine draws the same pixels.
GOLDEN = {
    0: "75034ab59b1e25aeac7e5b79addb1d751841ccb59e93d6e030efa90538d86f59",
    240: "f3132812279b894441a390eda83cbaabf3302899553b525d077c539e5026c38f",
    1440: "fabc91fa0eddcf2a02f3a1e2bac77acc3e440c1b4a2e60bb71cb096fb2c96e88",
}


def test_doing_nothing_on_seed_5_runs_out_the_time_with_the_same_frames():
    async def run():
        async with open_game(5) as game:
            for target, expected in GOLDEN.items():
                state = await game.page.evaluate("""n => {
                    let s = window.realtimeEnv.state();
                    while (s.frame < n && !s.done) s = window.realtimeEnv.step({});
                    return s;
                }""", target)
                assert state["frame"] == target and state["score"] == 0
                assert hashlib.sha256(await full_frame(game)).hexdigest() == expected
            assert state["done"] and all(f is None for f in state["milestones"].values())
            _, again = await game.step(Action(keys_down={"ArrowRight"}))
            assert again["frame"] == STEPS and again["changed"] is False and again["result"]["performance"] == 0.0

    asyncio.run(run())


def test_the_trail_is_eight_slots_from_a_gap_to_the_fastest_beetle_on_every_seed():
    async def run():
        async with open_game(5) as game:
            levels = await game.page.evaluate("""() => {
              const g = window.ledgeHop.game, out = [];
              for (let seed = 1; seed <= 12; seed++) { g.reset(seed); out.push(g.snapshot()); }
              return out;
            }""")
            for r in levels:
                kinds = r["kinds"]
                # Eight slots in a fixed order, never the same challenge twice in a row.
                assert len(kinds) == 8 and all(a != b for a, b in zip(kinds, kinds[1:]))
                assert kinds[:2] == ["gap1", "beetleSlow"] and kinds[-1] == "beetleFast"
                # The first beetle is among the slowest, with five flat tiles before its patrol, and the last is the fastest.
                beetles = r["beetles"]
                first, last = beetles[0], beetles[-1]
                assert first["speed"] == min(b["speed"] for b in beetles) and last["speed"] == max(b["speed"] for b in beetles) == 5
                col = first["min"] // TILE
                assert all(r["ground"][c] == r["ground"][col] for c in range(col - 4, col + 1))
                # Three checkpoints in order, each on solid ground and away from fire.
                assert len(r["checkpoints"]) == 3 and r["checkpoints"] == sorted(r["checkpoints"])
                assert all(r["ground"][c - 1] and r["ground"][c] and r["ground"][c + 1] for c in r["checkpoints"])
                assert all(abs(v["col"] - c) > 2 for v in r["vents"] for c in r["checkpoints"])
                # Fire: one vent on the opening stretch, then before every second slot a pair a tile apart, a single, a
                # pair and a single, each on flat ground and outside every beetle's walk, so a runner waiting at a vent
                # is safe.
                cols = [v["col"] for v in r["vents"]]
                assert len(cols) == 7 and cols[0] == 6 and cols[2] - cols[1] == 2 and cols[5] - cols[4] == 2
                assert all(b - a > 4 for a, b in [cols[:2], cols[2:4], cols[3:5], cols[5:7]])
                assert all(r["ground"][c - 1] == r["ground"][c] == r["ground"][c + 1] for c in cols)
                walks = [b for b in beetles if b["plank"] < 0]
                assert all(not (b["min"] - TILE <= c * TILE <= b["max"] + 2 * TILE) for c in cols for b in walks)
                assert r["goalX"] - r["startX"] == TRAIL

    asyncio.run(run())


def test_a_key_counts_in_the_step_that_releases_it_and_a_tap_still_jumps():
    async def run():
        async with open_game(5) as game:
            start = (await rules(game))["player"]
            await game.step(Action(keys_down={"ArrowRight"}))
            await game.step(Action(keys_up={"ArrowRight"}))
            # The key counts in the step that releases it: two steps of 10 pixels.
            assert (await rules(game))["player"]["x"] == start["x"] + 20
            # A press and release in one step jumps, and the short press gives a lower jump than a held one.
            await game.step(Action(keys_down={" "}, keys_up={" "}))
            tap_top = start["y"]
            for _ in range(20):
                await game.step(Action())
                tap_top = min(tap_top, (await rules(game))["player"]["y"])
            await game.step(Action(keys_down={"ArrowUp"}))
            held_top = start["y"]
            for _ in range(20):
                await game.step(Action())
                held_top = min(held_top, (await rules(game))["player"]["y"])
            assert start["y"] - tap_top >= TILE  # high enough for a one-tile step
            assert held_top < tap_top

    asyncio.run(run())


def test_a_fall_into_the_first_gap_costs_a_life_and_keeps_the_score():
    async def run():
        async with open_game(5) as game:
            # The first vent stays quiet, so the runner reaches the gap.
            await game.page.evaluate("() => { for (const v of window.ledgeHop.game.level.vents) { v.phase = 0; v.left = 10000; } }")
            await game.step(Action(keys_down={"ArrowRight"}))
            state = await game.page.evaluate("""() => {
                let s = window.realtimeEnv.state();
                while (!s.done && window.ledgeHop.game.dead === 0) s = window.realtimeEnv.step({});
                return s;
            }""")
            r = await rules(game)
            assert not state["done"] and r["deaths"] == 1 and state["score"] == r["best"] - r["startX"] > 0
            # 18 steps later the runner is back at the start, on solid ground, and the score has not gone down.
            for _ in range(18):
                _, after = await game.step(Action(keys_up={"ArrowRight"}))
            p = (await rules(game))["player"]
            assert p["ground"] and p["x"] == r["startX"] and after["score"] == state["score"]
            assert after["milestones"]["first_gap_crossed"] is None

    asyncio.run(run())


def test_landing_on_a_beetle_squashes_it_and_any_other_touch_costs_a_life():
    async def run():
        async with open_game(5) as game:
            squash = await game.page.evaluate("""PH => {
              const g = window.ledgeHop.game, b = g.level.beetles[0];
              // Falling onto the beetle, the feet 6 pixels above its back.
              Object.assign(g.p, { x: b.x + 3, y: b.y - PH - 6, vy: 4, ground: false });
              g.step({});
              return [b.alive, g.p.vy, g.dead];
            }""", PH)
            assert squash == [False, -14, 0]
            await game.reset(5)
            touch = await game.page.evaluate("""PW => {
              const g = window.ledgeHop.game, b = g.level.beetles[0];
              // Running into it on the ground from the left.
              g.p.x = b.x - PW - 5;
              g.step({ keys_down: ["ArrowRight"] });
              return [b.alive, g.dead, g.deaths];
            }""", PW)
            assert touch == [True, 18, 1]

    asyncio.run(run())


def test_the_score_is_the_furthest_point_reached_and_the_whole_trail_at_the_flag():
    async def run():
        async with open_game(5) as game:
            for _ in range(5):
                _, state = await game.step(Action(keys_down={"ArrowRight"}, keys_up={"ArrowRight"}))
            assert state["score"] == 50
            for _ in range(3):
                _, state = await game.step(Action(keys_down={"ArrowLeft"}, keys_up={"ArrowLeft"}))
            assert state["score"] == 50 and (await rules(game))["player"]["x"] < (await rules(game))["best"]
            # Just short of the flag, on the ground there, a step to the right reaches it, and with it the whole trail.
            await game.page.evaluate("""([PW, PH]) => {
              const g = window.ledgeHop.game;
              g.p.x = g.goalX - PW - 5; g.p.y = 768 - g.level.ground[Math.floor(g.p.x / 48)] * 48 - PH;
            }""", [PW, PH])
            _, state = await game.step(Action(keys_down={"ArrowRight"}))
            assert state["done"] and state["score"] == TRAIL and state["result"]["performance"] == 1.0
            assert state["milestones"]["flag_reached"] == state["frame"] == 9

    asyncio.run(run())


def test_the_oracle_reads_the_runner_the_ground_a_lift_and_a_beetle():
    solver = oracle()

    async def run():
        async with open_game(1) as game:  # seed 1 has a lift for its first plank
            # At the start: the camera has not moved, and the grass under the runner shows 4 pixels below its dark rim.
            r = await rules(game)
            s = solver.read(await full_frame(game))
            p = r["player"]
            assert (s["x0"], s["x1"], s["feet"]) == (p["x"], p["x"] + PW - 1, p["y"] + PH)
            under = s["top"][(s["cols"] >= s["x0"]) & (s["cols"] <= s["x1"])]
            assert set(under.tolist()) == {p["y"] + PH + 4}
            # On the lift at the top of its ride, level with the next ledge: the oracle walks off.
            frame = await scene(game, """const k = g.level.planks[0]; Object.assign(k, { p: k.len, y: k.y1, rest: 6, dir: -1 });
              Object.assign(g.p, { x: k.x - 18, y: k.y1 - 42, ground: true, plank: k });""")
            r = await rules(game)
            k, p = r["planks"][0], r["player"]
            s = solver.read(frame)
            # The runner hides the plank's left end, and its right end is where the plank's top ends on screen.
            camera = p["x"] - LEAD
            assert s["feet"] == k["y"] == p["y"] + PH and solver.plank_under(s)[1] == k["x"] + PLANK_W - 1 - camera
            assert solver.decide(s, s) == (True, False)
            # Walking at the first beetle on its own level: the oracle sees it ahead and jumps.
            frame = await scene(game, """const b = g.level.beetles[0];
              Object.assign(g.p, { x: b.x - 80, y: b.y + 30 - 42, ground: true, plank: null });""")
            r = await rules(game)
            s = solver.read(frame)
            bxs, bys = s["beetles"]
            assert bxs.min() - s["x1"] < 70 and s["feet"] - 30 <= bys.min() < s["feet"]
            assert solver.decide(s, s) == (True, True)

    asyncio.run(run())


def test_a_vent_is_quiet_then_glows_then_burns_for_spells_of_random_length():
    async def run():
        async with open_game(5) as game:
            phases = await game.page.evaluate("""n => {
              const g = window.ledgeHop.game, out = g.level.vents.map(() => []);
              for (let i = 0; i < n; i++) { g.step({}); g.level.vents.forEach((v, k) => out[k].push(v.phase)); }
              return out;
            }""", STEPS)
            lengths = {QUIET: set(), GLOW: set(), BURN: set()}
            for seq in phases:
                runs = []
                for ph in seq:
                    if runs and runs[-1][0] == ph:
                        runs[-1][1] += 1
                    else:
                        runs.append([ph, 1])
                for (a, _), (b, _) in zip(runs, runs[1:]):
                    assert b == (a + 1) % 3  # quiet, glowing, burning, quiet again
                for ph, n in runs[1:-1]:  # whole spells, not the first and last, which the episode cuts
                    lengths[ph].add(n)
            assert lengths[GLOW] == {WARN}
            assert min(lengths[QUIET]) >= OFF_MIN and max(lengths[QUIET]) <= OFF_MAX and len(lengths[QUIET]) > 5
            assert min(lengths[BURN]) >= ON_MIN and max(lengths[BURN]) <= ON_MAX and len(lengths[BURN]) > 5

    asyncio.run(run())


def test_a_burning_vent_costs_a_life_and_a_glowing_one_does_not():
    async def run():
        async with open_game(5) as game:
            touch = await game.page.evaluate("""([PW, PH]) => {
              const g = window.ledgeHop.game, v = g.level.vents[0], out = [];
              for (const [phase, left] of [[1, 18], [2, 40]]) {
                Object.assign(v, { phase, left, age: 0 });
                // The runner stands in the middle of the vent.
                g.p.x = v.col * 48 + 9; g.p.y = 768 - g.level.ground[v.col] * 48 - PH;
                g.step({});
                out.push([g.dead, g.deaths]);
              }
              return out;
            }""", [PW, PH])
            assert touch == [[0, 0], [18, 1]]
            # A jump does not clear the flame: the runner rises at most about 130 pixels, and the flame is taller.
            await game.reset(5)
            top = await game.page.evaluate("""() => {
              const g = window.ledgeHop.game, y0 = g.p.y;
              let top = y0;
              g.step({ keys_down: [" "] });
              for (let i = 0; i < 20; i++) { g.step({}); top = Math.min(top, g.p.y); }
              return y0 - top;
            }""")
            assert top + PH < FLAME_H

    asyncio.run(run())


def test_the_oracle_waits_at_a_lit_vent_and_runs_past_a_dark_one():
    solver = oracle()

    async def run():
        async with open_game(5) as game:
            for phase, want in [(QUIET, (True, False)), (GLOW, (False, False)), (BURN, (False, False))]:
                frame = await scene(game, f"""const v = g.level.vents[1]; Object.assign(v, {{ phase: {phase}, left: 10, age: 2 }});
                  Object.assign(g.p, {{ x: v.col * 48 - 36, y: 768 - g.level.ground[v.col] * 48 - 42, ground: true, plank: null }});""")
                s = solver.read(frame)
                assert solver.decide(s, s) == want, phase

    asyncio.run(run())


def test_a_pit_is_black_from_the_top_of_its_banks_down():
    async def run():
        async with open_game(5) as game:
            frame = await scene(game, "g.p.x = g.level.spans[0][0] * 48 + 20;")
            r = await rules(game)
            camera = r["player"]["x"] - LEAD
            col = next(c for c in range(r["spans"][0][0], r["spans"][0][1]) if not r["ground"][c])
            top = 768 - min(r["ground"][col - 1], r["ground"][col + 1]) * TILE
            x = col * TILE - camera
            hole = frame[top:, x:x + TILE]
            assert (hole == hole[0, 0]).all() and hole[0, 0].max() < 20
            # Above the hole is the sky and the hills, as above any ground.
            assert frame[top - 4, x + TILE // 2].max() > 100

    asyncio.run(run())


def test_frames_rebuilt_from_changes_match_whole_frames():
    async def run():
        async with open_game(3) as game:
            for action in [Action(keys_down={"ArrowRight"}), Action(keys_down={" "}), Action(), Action(keys_up={"ArrowRight", " "})] + [Action()] * 30:
                rebuilt, _ = await game.step(action)
                assert np.array_equal(rebuilt, await full_frame(game))

    asyncio.run(run())
