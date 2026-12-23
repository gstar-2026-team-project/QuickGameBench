"""Tests of the Beam Up oracle: its view of the hilly ground and its flight model, in pure Python, and reading the UFO
and the sheep from the game's frames and playing whole games, against the game in headless Chrome."""

import asyncio
import importlib.util
import math
from pathlib import Path

import numpy as np
import pytest

from framework import Action
from framework.browser import GAMES_DIR, BrowserGame, launch_browser

# Loaded under its own name, since other games' oracles are also solver.py.
_spec = importlib.util.spec_from_file_location("beam_up_oracle", Path(__file__).resolve().parent / "solver.py")
oracle = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oracle)


def test_the_ground_is_the_games_to_the_last_bit():
    # Heights the game's own ground() gives, in the browser.
    for x, z, h in [(0, 0, -10.342462946520047), (-150, -120, 35.75129608122508), (123.4, -56.7, 0.1564444444444437),
                    (-276, 276, 0.4898148148148157), (290, -290, 2.597892895235611), (37.5, 181.25, 0),
                    (-201.3, 13.9, 3.20296165036338), (110, -790.5, 5.901579076362872)]:
        assert oracle.ground(x, z) == h


def test_a_point_drawn_at_a_known_height_is_over_the_point_of_the_ground_it_was_drawn_from():
    for x, h, z in [(0, 0, 0), (-276, 0, 276), (250, 27, -260), (-120, 96, 80), (276, 140, -276), (-150, 10, -120)]:
        view = oracle.scroll(x, z)
        px, py = oracle.drawn_at(x, oracle.ground(x, z) + h, z, view)
        assert oracle.over(px, py, h, view) == pytest.approx((x, z), abs=1e-2)


def test_finds_the_ufo_from_its_underside_however_far_the_view_has_scrolled():
    """The view scrolls by whole pixels, so next to a step of the scroll two places 1/S apart across, or 1/(S SIN_P)
    down, are drawn at the same pixel: it finds one drawn exactly there, and so within that of the UFO."""
    for x, z in [(0, 170), (-290, -290), (290, 290), (143.2, -11.9), (-61.7, 250.3), (3.9, -199.6), (-1.3, 12.1)]:
        px, py = oracle.drawn_at(x, oracle.ground(x, z) + oracle.HEIGHT, z, oracle.scroll(x, z))
        fx, fz = oracle.ufo_over(px, py)
        drawn = oracle.drawn_at(fx, oracle.ground(fx, fz) + oracle.HEIGHT, fz, oracle.scroll(fx, fz))
        assert drawn == pytest.approx((px, py), abs=1e-2)
        assert abs(fx - x) <= 1 / oracle.S + 1e-2 and abs(fz - z) <= 1 / (oracle.S * oracle.SIN_P) + 0.1


def test_the_ufo_takes_12_frames_to_reach_full_speed_and_as_long_to_stop():
    x, z, vx, vz = 0.0, 0.0, 0.0, 0.0
    for _ in range(12):
        x, z, vx, vz = oracle.fly(x, z, vx, vz, {"ArrowRight"})
    assert (vx, vz) == (oracle.SPEED, 0)
    for _ in range(12):
        x, z, vx, vz = oracle.fly(x, z, vx, vz, set())
    assert (vx, vz) == (0, 0)


def test_trusts_the_flight_its_keys_reach_the_game_with():
    """Keys that reach the game 2 frames later than the frame after: the flight that assumes so matches the UFO, and
    the oracle trusts it."""
    keys = [(3, {"ArrowRight"}), (10, {"ArrowDown"}), (16, {"ArrowLeft", "ArrowUp"}), (30, set())]
    sent = [(-1, frozenset())] + [(f, frozenset(k)) for f, k in keys]
    flights = [oracle.Flight(d) for d in oracle.DELAYS]
    truth = oracle.Flight(2)
    for _ in range(45):
        truth.step(sent)
        for f in flights:
            f.step(sent)
            f.correct((truth.x, truth.z))
    best = min(flights, key=lambda f: f.misfit)
    assert best.delay == 2 and (best.x, best.z) == pytest.approx((truth.x, truth.z))


TRUTH = """() => { const g = window.beamUp.game;
  return { u: [g.ufo.x, g.ufo.z], sheep: g.sheep.filter(s => s.taken === null).map(s => [s.x, s.z, s.h]) }; }"""


def play(seeds, every=1, late=0):
    """Whole games, each frame as soon as the game draws it: the oracle sees every `every`-th frame and its keys reach
    the game `late` frames late. For each game, its final state, and how far each reading was from the truth: the UFO,
    on the ground, and the sheep it is after, on the ground and in height, on the frames it sees that sheep."""
    async def go():
        pw, browser = await launch_browser()
        try:
            games = []
            for seed in seeds:
                context = await browser.new_context(viewport={"width": 768, "height": 768})
                page = await context.new_page()
                await page.goto((GAMES_DIR / "beam-up" / "index.html").as_uri() + "?mode=step&output=rgb&debug=1")
                await page.wait_for_function("() => window.realtimeEnv !== undefined")
                game = BrowserGame(page)
                frame, state = await game.reset(seed)
                player, ufo_errors, sheep_errors, height_errors, queue, index = oracle.Oracle(), [], [], [], [], 0
                while not state["done"]:
                    action = None
                    if index % every == 0:
                        truth = await page.evaluate(TRUTH)
                        action = player.act(index, frame)
                        ufo_errors.append(math.dist((player.flight.x, player.flight.z), truth["u"]))
                        t = player.target
                        if t is not None and t.seen == index and truth["sheep"]:
                            x, z, h = min(truth["sheep"], key=lambda s: math.dist((t.x, t.z), s[:2]))
                            sheep_errors.append(math.dist((t.x, t.z), (x, z)))
                            height_errors.append(abs(t.h - h))
                    queue.append(action)
                    sent = queue.pop(0) if len(queue) > late else None
                    frame, state = await game.step(sent or Action())
                    index += 1
                await context.close()
                games.append((state, np.array(ufo_errors), np.array(sheep_errors), np.array(height_errors)))
            return games
        finally:
            await browser.close()
            await pw.stop()
    return asyncio.run(go())


@pytest.mark.browser
def test_reads_the_ufo_and_the_sheep_where_the_game_has_them_and_beams_up_all_5():
    for state, ufo, sheep, height in play([0, 3]):
        assert state["score"] == 5 and state["result"]["performance"] == 1.0
        assert ufo.mean() < 1 and ufo.max() < 4  # the UFO, from its hull and its flight, in units on the ground
        assert np.median(sheep) < 4 and np.percentile(sheep, 95) < 10  # the sheep it is after, from its wool
        assert height.max() < oracle.RISE  # and its height, from the frames the beam shone on it


@pytest.mark.browser
def test_beams_up_all_5_when_it_misses_frames_and_its_keys_arrive_late():
    for state, _, _, _ in play([4, 6], every=2, late=2):
        assert state["score"] == 5, state
