"""Tests of the Paddle Bounce oracle: fitting the ball's flight, in pure Python, and reading the ball from the game's
frames and playing whole games, against the game in headless Chrome."""

import asyncio
import base64
import importlib.util
import math
from pathlib import Path

import numpy as np
import pytest

from framework.browser import GAMES_DIR, launch_browser

# Loaded under its own name, since other games' oracles are also solver.py.
_spec = importlib.util.spec_from_file_location("paddle_bounce_oracle", Path(__file__).resolve().parent / "solver.py")
oracle = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oracle)


def flight(x0, y0, vx, vy, ax, ay, vh, frames):
    """The ball's points (frame, x, y, h) on a flight launched from the blade at frame 0, as the game works it out."""
    return [(f, x0 + vx * (f / 24) + ax * (f / 24) ** 2 / 2, y0 + vy * (f / 24) + ay * (f / 24) ** 2 / 2,
             vh * (f / 24) - oracle.GRAVITY * (f / 24) ** 2 / 2) for f in frames]


def test_fits_a_curved_flight_to_where_it_comes_down():
    vh = math.sqrt(2 * oracle.GRAVITY * 770)  # a first bounce, 770 px high
    T = 2 * vh / oracle.GRAVITY
    vx, vy, ax, ay = 150, -60, 120, 240
    land = (300 + vx * T + ax * T * T / 2, 400 + vy * T + ay * T * T / 2)
    points = flight(300, 400, vx, vy, ax, ay, vh, range(1, 13))
    assert oracle.landing(points, 12) == pytest.approx(land, abs=1e-6)  # exactly, from points read exactly
    # A straight line until it has 8 points, which misses the curve: the oracle aims again once it can fit it.
    assert math.dist(oracle.landing(points[:5], 5), land) > 50
    assert oracle.landing(points[:8], 8) == pytest.approx(land, abs=1e-6)


def test_takes_a_ball_that_only_hangs_to_come_down_where_it_is():
    points = [(f, 412.0, 300.0, 1000.0) for f in range(1, 5)]
    assert oracle.landing(points, 4) == pytest.approx((412, 300))


def play(seeds, every=1, late=0):
    """Whole games, each frame as soon as the game draws it: the oracle sees every `every`-th frame and its moves
    reach the game `late` frames late. For each game, its final state and how far each reading of the ball was from
    the truth, (x, y, h), while the ball was over the blade's plane."""
    async def go():
        pw, browser = await launch_browser()
        try:
            page = await browser.new_page()
            await page.goto((GAMES_DIR / "paddle-bounce" / "index.html").as_uri() + "?mode=step&debug=1")
            await page.wait_for_function("() => window.realtimeEnv !== undefined")
            games = []
            for seed in seeds:
                state = await page.evaluate("s => window.realtimeEnv.reset(s)", seed)
                player, errors, queue = oracle.Oracle(), [], []
                while not state["done"]:
                    rgb, truth, phase = await page.evaluate("() => [window.realtimeEnv.frameRGB(), window.paddleBounce.ballNow(), window.paddleBounce.phase]")
                    frame = np.frombuffer(base64.b64decode(rgb), np.uint8).reshape(768, 768, 3)
                    action = None
                    if state["frame"] % every == 0:
                        seen = oracle.find_ball(frame)
                        if seen and truth["h"] >= 0 and phase != "missed":
                            x, y, h = oracle.to_plane(seen)
                            errors.append((abs(x - truth["x"]), abs(y - truth["y"]), abs(h - truth["h"])))
                        action = player.act(state["frame"], frame)
                    queue.append(action)
                    sent = queue.pop(0) if len(queue) > late else None
                    state = await page.evaluate("a => window.realtimeEnv.step(a)", {"mouse": list(sent.mouse)} if sent else {})
                games.append((state, np.array(errors)))
            return games
        finally:
            await browser.close()
            await pw.stop()
    return asyncio.run(go())


@pytest.mark.browser
def test_reads_the_ball_where_the_game_draws_it_and_bounces_it_5_times_in_a_row():
    for state, errors in play([5, 0, 1]):
        assert state["score"] == 5 and state["result"]["performance"] == 1.0
        x, y, h = errors.T
        assert x.mean() < 6 and y.mean() < 6 and x.max() < 20 and y.max() < 20  # where it is over the plane, in px
        assert h.mean() < 100 and h.max() < 200  # and its height, from its drawn size


@pytest.mark.browser
def test_bounces_it_5_times_in_a_row_when_it_misses_frames_and_its_moves_arrive_late():
    for state, _ in play([2, 3], every=2, late=2):
        assert state["score"] == 5
