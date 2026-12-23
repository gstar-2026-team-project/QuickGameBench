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

FINISH, LIMIT = 2340, 60 * 24

@asynccontextmanager
async def open_game(seed):
    """The game in step mode with its debug hook, window.summitRush = {race, view}, reset to a seed."""
    pw, browser = await launch_browser()
    try:
        game = await BrowserGame.open(browser, "summit-rush")
        await game.page.goto((GAMES_DIR / "summit-rush" / "index.html").as_uri() + "?mode=step&debug=1")
        await game.page.wait_for_function("() => window.realtimeEnv !== undefined")
        await game.reset(seed)
        yield game
    finally:
        await browser.close()
        await pw.stop()


async def full_frame(game) -> np.ndarray:
    raw = base64.b64decode(await game.page.evaluate("() => window.realtimeEnv.frameRGB()"))
    return np.frombuffer(raw, dtype=np.uint8).reshape(768, 768, 3)


def oracle():
    spec = importlib.util.spec_from_file_location("summit_rush_oracle", GAMES_DIR / "summit-rush" / "oracle" / "solver.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_idle_and_holding_gas_time_out_on_each_benchmark_seed():
    async def run():
        async with open_game(5) as game:
            for seed in (1, 2, 5):
                for gas in (False, True):
                    state, x, distance, reason = await game.page.evaluate("""([seed, gas]) => {
                      const env = window.realtimeEnv, r = window.summitRush.race;
                      env.reset(seed);
                      r.step(gas ? {keys_down:["ArrowUp"]} : {});
                      while (r.frame < SummitRace.LIMIT - 1 && !r.done) r.step({});
                      return [env.step({}), r.x, r.distance, r.reason];
                    }""", [seed, gas])
                    assert reason == "TIME UP" and state["frame"] == LIMIT
                    gates = state["result"]["milestones"]  # by performance.js: 0.01 past the start gate, 0.1 past the gate 790 m in
                    assert state["result"]["performance"] == (0.1 if gates["first_gate"] is not None else 0.01 if gates["start_gate"] is not None else 0)
                    assert state["result"]["gameplay"]["finish_seconds"] is None
                    assert state["score"] == state["result"]["gameplay"]["distance_metres"] == distance
                    assert state["result"]["gameplay"]["course_metres"] == FINISH
                    assert distance > 0 if gas else distance == 0
                    assert abs(x) > 4.8 if gas else x == 0

    asyncio.run(run())


def test_the_last_stretch_earns_continuous_credit():
    """By performance.js: 0.01 past the start gate, 0.1 past the gate 790 m in, and past the gate 1550 m in 0.3, rising
    evenly with the distance to 1.0 at the finish, 2340 m in."""
    async def run():
        async with open_game(5) as game:
            for distance, expected in [(555, .01), (1110, .1), (1549, .1), (1550, .3), (1945, .65), (2339, .3 + .7 * 789 / 790)]:
                result = await game.page.evaluate("""distance => {
                    const env = realtimeEnv, r = summitRush.race;
                    env.reset(5);
                    r.distance = distance;
                    r.frame = 1439;
                    return env.step({}).result;
                }""", distance)
                assert result["score"] == distance
                assert result["performance"] == pytest.approx(expected)
    asyncio.run(run())


def test_finish_credit_and_terminal_freeze():
    async def run():
        async with open_game(5) as game:
            for seconds in (52, 59, 60):
                state, again = await game.page.evaluate("""s => {
                  const env = window.realtimeEnv, r = window.summitRush.race;
                  env.reset(5);
                  r.bendIndex = r.course.bends.length; r.distance = 2339.9; r.heading = r.course.sample(r.distance).heading; r.speed = 55; r.frame = 24*s - 1;
                  return [env.step({}), env.step({})];
                }""", seconds)
                assert state["done"] and state["frame"] == seconds * 24
                assert state["score"] == FINISH
                assert state["gameplay"]["finish_seconds"] == seconds
                assert state["result"]["performance"] == 1
                assert again["result"] == state["result"] and not again["changed"]

    asyncio.run(run())


def test_the_oracle_reads_how_far_the_car_is_from_the_middle_of_the_road():
    solver = oracle()

    async def run():
        async with open_game(5) as game:
            for seed, distance, x in [(5, 0, 0), (5, 300, 2.5), (5, 1200, -4.2), (1, 640, 4.6), (1, 1700, -1.3), (2, 990, -5.5), (2, 2100, 0.8)]:
                await game.page.evaluate("""([seed, distance, x]) => {
                  const { race, view } = window.summitRush;
                  window.realtimeEnv.reset(seed);
                  race.distance = distance; race.x = x; view.draw(race);
                }""", [seed, distance, x])
                assert solver.lateral(await full_frame(game)) == pytest.approx(x, abs=0.3), (seed, distance, x)

    asyncio.run(run())


def test_the_oracle_steers_back_to_the_middle_from_the_edge_of_the_road():
    solver = oracle()

    async def run():
        async with open_game(2) as game:
            await game.page.evaluate("() => { const r = window.summitRush.race; r.distance = 500; r.heading = r.cameraHeading = r.course.sample(r.distance).heading; r.x = 4.4; r.speed = 50; }")
            frame, _ = await game.step(Action())
            player, widest = solver.Oracle(), 0.0
            for i in range(40):
                frame, _ = await game.step(player.act(i, frame) or Action())
                widest = max(widest, abs(await game.page.evaluate("() => window.summitRush.race.x")))
            assert widest < 4.8  # it never ran onto the shoulder
            assert abs(await game.page.evaluate("() => window.summitRush.race.x")) < 1.0

    asyncio.run(run())


def test_frames_rebuilt_from_changes_match_whole_frames():
    async def run():
        async with open_game(3) as game:
            await game.page.evaluate("() => { window.summitRush.race.speed = 40; }")  # fast enough to drift, with tyre smoke
            actions = [Action(keys_down={"ArrowUp"})] + [Action()] * 12 + [Action(keys_down={"ArrowLeft", " "})] + [Action()] * 6
            actions += [Action(keys_up={"ArrowLeft", " ", "ArrowUp"})] + [Action()] * 6
            for action in actions:
                rebuilt, _ = await game.step(action)
                assert np.array_equal(rebuilt, await full_frame(game))
            # Parked with no input, the frame changes only when the clock's second does.
            await game.reset(3)
            states = [(await game.step(Action()))[1]["changed"] for _ in range(30)]
            assert states[23]  # the countdown changes after one second

    asyncio.run(run())


def test_centre_traffic_delays_a_driver_who_tracks_the_middle():
    async def run():
        async with open_game(5) as game:
            for seed in (1, 2, 5):
                score, traffic, centres, gap = await game.page.evaluate("""seed => {
                    const r = summitRush.race;
                    r.reset(seed);
                    const first = r.traffic.find(car => car.lane === 0);
                    while (!r.done) {
                        const bend = r.course.bends[r.bendIndex], keys = [];
                        if (!bend || r.distance < bend.start-55 || r.speed < (bend.hairpin ? 31 : 40))
                            keys.push("ArrowUp");
                        const error = r.course.sample(r.distance+r.speed*.2).heading - Math.atan(r.x/14) - r.heading;
                        if (Math.abs(error) > .015) keys.push(error > 0 ? "ArrowRight" : "ArrowLeft");
                        r.step({keys_down: keys, keys_up: [...r.held].filter(key => !keys.includes(key))});
                    }
                    return [r.score, r.traffic.length, r.traffic.filter(car => car.lane === 0).length,
                            first.distance-r.distance];
                }""", seed)
                assert (traffic, centres) == (18, 4)
                assert score < FINISH / 2 and gap == pytest.approx(4.2)

    asyncio.run(run())


def test_gas_only_keeps_car_and_camera_straight_into_both_opening_turns():
    async def run():
        async with open_game(5) as game:
            for seed in (5, 2):
                result = await game.page.evaluate("""seed => {
                    const {race, view} = summitRush;
                    realtimeEnv.reset(seed);
                    race.step({keys_down:["ArrowUp"]});
                    while (!race.stuckOnShoulder && !race.done) race.step({});
                    view.draw(race);
                    return [race.heading, view.camCurve.heading,
                            view.project(race.distance,race.x,0)[0], race.distance];
                }""", seed)
                assert result[:3] == pytest.approx([0, 0, 384])
                assert 250 < result[3] < 350
    asyncio.run(run())
