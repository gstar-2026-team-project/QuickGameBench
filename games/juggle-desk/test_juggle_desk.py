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

# From games/juggle-desk/juggle-desk.js: the goal in lamps, the steps a failure shows red, the steps after a lamp goes
# dark in which a click on it does nothing, the frame LIGHTS starts, the crate size and the line a crate's bottom crosses
# to hit the robot, in body pixels.
GOAL, FLASH, GRACE, LIGHTS_ON, CRATE, HIT_LINE = 20, 12, 6, 48, 40, 578


@asynccontextmanager
async def open_game(seed):
    """The game in step mode with its debug hook, window.juggle = {game, draw}, reset to a seed."""
    pw, browser = await launch_browser()
    try:
        game = await BrowserGame.open(browser, "juggle-desk")
        await game.page.goto((GAMES_DIR / "juggle-desk" / "index.html").as_uri() + "?mode=step&debug=1")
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
    return await game.page.evaluate("() => window.juggle.game.snapshot()")


def tap(key):
    return Action(keys_down={key}, keys_up={key})


def click(x, y):
    return Action(mouse=(x, y), mouse_down={"left"}, mouse_up={"left"})


def oracle():
    spec = importlib.util.spec_from_file_location("juggle_desk_oracle", GAMES_DIR / "juggle-desk" / "oracle" / "solver.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# A player that sees the rules' state, used to stay alive while a test waits for something: it steps until
# `until(s)`, a JavaScript expression on the snapshot s, is true, and returns that snapshot.
KEEP_ALIVE = """until => {
    const stop = new Function("s", "return " + until), g = window.juggle.game;
    let s = g.snapshot();
    while (!stop(s) && !s.done) {
        const keys = [];
        let at = null;
        const d = s.dodge, busy = (lane) => d.crates.some((c) => c.lane === lane && c.y + 40 > 380);
        if (busy(d.lane)) {
            if (d.lane > 0 && !busy(d.lane - 1)) keys.push("a"); else if (d.lane < 4 && !busy(d.lane + 1)) keys.push("d");
        }
        const lit = s.lights.lamps.filter((l) => l.life > 0).sort((a, b) => a.life - b.life);
        if (lit.length) at = [lit[0].rect[0] + 64, lit[0].rect[1] + 64];
        window.realtimeEnv.step({ mouse: at, mouse_down: at ? ["left"] : [], mouse_up: at ? ["left"] : [], keys_down: keys, keys_up: keys });
        s = g.snapshot();
    }
    return s;
}"""


# With no input on seed 5, crates hit the robot and lamps go dark, but no failure ends the game: it runs the whole
# 40 s with a score of 0. Matching these checksums also checks that the drawing is unchanged and that every machine
# draws the same pixels.
GOLDEN = {
    0: "49b41764525d851443781b070bc8321b5fcb73974b08c26bbbf74450a43be96e",
    24: "0a30666610f31a09b50f3bc0898f2855a8f55cdde68faa9ef6aa48a5def4977a",
    60: "03d59bb232c081eb7fcef7de6ea7cb57de756b1a70a116fab2e1753bcd5d2381",
    200: "0efc91162d61fbe0dcd69b0b82d0c1548436f7f8f8bcc02d5ddb11291a275dd2",
    600: "4a9d1e9f2417a4810eb5fdf46ea93c56779b57479e5a18f046dc5d9d4eea9117",
    960: "f83475603a9b2dd3936f3027942ce714133b78c4f2e4993fed108bc564bf25cd",
}


def test_doing_nothing_on_seed_5_runs_the_whole_shift_with_the_same_frames_and_scores_0():
    async def run():
        async with open_game(5) as game:
            for target, expected in GOLDEN.items():
                state = await game.page.evaluate("""n => {
                    let s = window.realtimeEnv.state();
                    while (s.frame < n && !s.done) s = window.realtimeEnv.step({});
                    return s;
                }""", target)
                assert state["frame"] == target
                assert hashlib.sha256(await full_frame(game)).hexdigest() == expected, target
            r = await rules(game)
            # Crates hit the robot and every lamp went dark, but the score never goes below 0.
            assert state["done"] and r["bonks"] > 0 and r["missed"] > 0 and r["hits"] == 0 and state["score"] == 0
            assert state["milestones"]["crate_dodged"] is not None
            assert all(frame is None for id, frame in state["milestones"].items() if id != "crate_dodged")
            assert state["result"]["performance"] == 0

    asyncio.run(run())


def test_a_and_d_and_the_arrow_keys_step_the_robot_one_lane():
    async def run():
        async with open_game(5) as game:
            lane = (await rules(game))["dodge"]["lane"]
            await game.step(tap(" "))
            assert (await rules(game))["dodge"]["lane"] == lane
            # A press and release in one step moves the robot one lane, and capital letters count too.
            await game.step(tap("d"))
            assert (await rules(game))["dodge"]["lane"] == lane + 1
            await game.step(tap("a"))
            await game.step(tap("A"))
            assert (await rules(game))["dodge"]["lane"] == lane - 1
            await game.step(tap("ArrowRight"))
            await game.step(tap("D"))
            assert (await rules(game))["dodge"]["lane"] == lane + 1
            # The robot stops at the edge.
            for _ in range(4):
                await game.step(tap("ArrowLeft"))
            assert (await rules(game))["dodge"]["lane"] == 0

    asyncio.run(run())


def test_a_crate_on_the_robot_breaks_and_takes_one_lamp_back_but_never_below_0():
    async def run():
        async with open_game(5) as game:
            return await game.page.evaluate("""([crate, hitLine]) => {
                const g = window.juggle.game, d = g.dodge, out = [];
                for (const lamps of [3, 0]) {
                    g.lamps = lamps;
                    // One crate a step above the robot, and one in the next lane that keeps falling.
                    d.crates = [{ lane: d.lane, y: hitLine - crate - 8 }, { lane: (d.lane + 1) % 5, y: 100 }];
                    d.spawn = 99;
                    g.step({});
                    const s = g.snapshot();
                    out.push({ lamps: s.lamps, done: s.done, crates: s.dodge.crates.map((c) => c.lane), hurt: g.frame - d.hurt });
                }
                return { out, lane: d.lane };
            }""", [CRATE, HIT_LINE])

    after = asyncio.run(run())
    next_lane = (after["lane"] + 1) % 5
    assert after["out"] == [
        {"lamps": 2, "done": False, "crates": [next_lane], "hurt": 0},
        {"lamps": 0, "done": False, "crates": [next_lane], "hurt": 0},
    ]


def test_a_click_on_a_lit_lamp_scores_and_a_click_on_a_dark_one_takes_a_lamp_back():
    async def run():
        async with open_game(5) as game:
            s = await game.page.evaluate("() => (" + KEEP_ALIVE + ")('s.lights.lamps.some((l) => l.life > 20)')")
            assert not s["done"] and s["frame"] >= LIGHTS_ON
            lit = next(i for i, lamp in enumerate(s["lights"]["lamps"]) if lamp["life"] > 20)
            x, y, w, h = s["lights"]["lamps"][lit]["rect"]
            # A click beside the lamp does nothing, and a click on its corner turns it off.
            await game.step(click(x - 2, y + 5))
            assert (await rules(game))["lamps"] == s["lamps"]
            await game.step(click(x + 5, y + 5))
            after = await rules(game)
            assert after["lamps"] == s["lamps"] + 1 and after["hits"] == s["hits"] + 1 and after["lights"]["lamps"][lit]["life"] == 0
            return await game.page.evaluate("""([lit, grace]) => {
                const g = window.juggle.game, [x, y] = g.snapshot().lights.lamps[lit].rect, at = { mouse: [x + 64, y + 64], mouse_down: ["left"], mouse_up: ["left"] };
                g.dodge.crates = []; g.dodge.spawn = 999; g.lights.spawn = 999;
                g.lights.lamps.forEach((l) => { l.life = 0; });
                const result = {};
                // Clicking it again within the grace steps does nothing.
                g.step(at);
                result.double = [g.lamps, g.wrong];
                // A lamp left to go dark costs nothing but itself.
                const other = (lit + 1) % 6;
                g.lights.lamps[other].life = 1;
                const missed = g.missed;
                g.step({});
                result.ranOut = [g.lamps, g.missed - missed, g.lights.lamps[other].life];
                // Once the grace has passed, a click on the dark lamp takes one lamp back and shows it red.
                for (let i = 0; i < grace; i++) g.step({});
                g.step(at);
                result.wrong = [g.lamps, g.wrong, g.frame - g.lights.lamps[lit].flash, g.done];
                return result;
            }""", [lit, GRACE]), after

    result, after = asyncio.run(run())
    assert result["double"] == [after["lamps"], 0]
    assert result["ranOut"] == [after["lamps"], 1, 0]
    assert result["wrong"] == [after["lamps"] - 1, 1, 0, False]


def test_the_episode_ends_at_20_lamps_with_full_performance():
    async def run():
        async with open_game(5) as game:
            s = await game.page.evaluate("() => (" + KEEP_ALIVE + ")('s.lights.lamps.some((l) => l.life > 20) && s.frame > 100')")
            lit = next(i for i, lamp in enumerate(s["lights"]["lamps"]) if lamp["life"] > 20)
            x, y, _, _ = s["lights"]["lamps"][lit]["rect"]
            await game.page.evaluate(f"() => {{ window.juggle.game.lamps = {GOAL - 1}; }}")
            _, state = await game.step(click(x + 64, y + 64))
            return state

    state = asyncio.run(run())
    assert state["done"] and state["score"] == GOAL and state["result"]["performance"] == 1
    assert state["milestones"]["twenty_lamps"] == state["frame"]


def test_the_performance_rises_by_steps_and_evenly_from_15_lamps():
    """By performance.js: 0.01 for a lamp, 0.03 for 5 and 0.1 for 10, and from 15 lamps 0.3, rising evenly to 1.0 at 20."""
    reached = {1: ["lamp_clicked"], 5: ["lamp_clicked", "five_lamps"], 10: ["lamp_clicked", "five_lamps", "ten_lamps"]}
    reached[17] = reached[10] + ["fifteen_lamps"]
    reached[20] = reached[17] + ["twenty_lamps"]
    played = [(0, {})] + [(score, {id: 1 for id in ids}) for score, ids in reached.items()]

    async def run():
        async with open_game(5) as game:
            return await game.page.evaluate("played => played.map(([score, milestones]) => RealtimeResult.performance({ score, frames: 0, milestones }))", played)

    assert asyncio.run(run()) == [0, 0.01, 0.03, 0.1, 0.3 + 0.7 * (2 / 5), 1]


def test_the_oracle_reads_the_panels_like_the_game_state():
    solver = oracle()

    async def run():
        async with open_game(2) as game:
            checked = 0
            for until in ["s.frame >= 40", "s.frame >= 200", "s.frame >= 400", "s.frame >= 640 && s.dodge.crates.length > 1"]:
                s = await game.page.evaluate("() => (" + KEEP_ALIVE + ")('" + until + "')")
                if s["done"]:
                    continue
                seen = solver.observe(await full_frame(game))
                assert seen.lane == s["dodge"]["lane"]
                for lane in range(5):
                    bottoms = [c["y"] + CRATE for c in s["dodge"]["crates"] if c["lane"] == lane]
                    assert seen.crates[lane] == (max(bottoms) if bottoms else None)
                assert [bar > 0 for bar in seen.lamps] == [lamp["life"] > 0 for lamp in s["lights"]["lamps"]]
                checked += 1
            assert checked >= 3
            # A dark lamp that shows red after a wrong click still reads as dark, and the robot still reads while it
            # shows a crate breaking on it.
            await game.page.evaluate("""([crate, hitLine]) => {
                const g = window.juggle.game;
                g.lights.lamps.forEach((l) => { l.life = 0; l.out = -99; });
                g.dodge.crates = [{ lane: g.dodge.lane, y: hitLine - crate - 8 }];
                const [x, y] = g.snapshot().lights.lamps[2].rect;
                window.realtimeEnv.step({ mouse: [x + 64, y + 64], mouse_down: ["left"], mouse_up: ["left"] });
            }""", [CRATE, HIT_LINE])
            seen = solver.observe(await full_frame(game))
            r = await rules(game)
            assert r["wrong"] == 1 and r["bonks"] >= 1
            assert seen.lamps == [0] * 6 and seen.lane == r["dodge"]["lane"]

    asyncio.run(run())


def test_frames_rebuilt_from_changes_match_whole_frames():
    async def run():
        async with open_game(3) as game:
            for action in [tap("d"), Action(mouse=(500, 300)), tap("ArrowLeft"), click(600, 400)] + [Action()] * 60:
                rebuilt, _ = await game.step(action)
                assert np.array_equal(rebuilt, await full_frame(game))

    asyncio.run(run())
