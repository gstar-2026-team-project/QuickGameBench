import asyncio
import math

import pytest

from framework.browser import GAMES_DIR, launch_browser

pytestmark = pytest.mark.browser


async def _open_debug(browser, seed):
    page = await browser.new_page(viewport={"width": 768, "height": 768})
    await page.goto((GAMES_DIR / "circles" / "index.html").as_uri() + "?mode=step&debug=1")
    await page.wait_for_function("() => window.realtimeEnv !== undefined")
    state = await page.evaluate("s => window.realtimeEnv.reset(s)", seed)
    return page, state


# A note's beat t and the frame it shows are infinite until the note before it is hit.
NOTE = """i => { const n = window.circles.notes[i];
  return {t: n.t, show: n.show, result: n.result, x: n.x, y: n.y, kind: n.kind, shape: n.shape, ex: n.ex, ey: n.ey, dur: n.dur,
    arcs: n.arcs, pts: n.pts, length: n.length, drawn: n.drawn, sliding: n.sliding, along: n.along}; }"""


async def _step(page, action):
    return await page.evaluate("a => window.realtimeEnv.step(a)", action)


CURVE = 120  # the radius of each half of the S, from games/circles/circles.js


def _drag_position(n, k):
    """Where to have the cursor a fraction k of the way along a drag's path."""
    s = k * n["length"]
    if n["shape"] == "s":
        arc = n["arcs"][0 if s < math.pi * CURVE else 1]
        a = arc["a0"] + arc["turn"] * (s - (0 if arc is n["arcs"][0] else math.pi * CURVE)) / CURVE
        return [round(arc["cx"] + CURVE * math.cos(a)), round(arc["cy"] + CURVE * math.sin(a))]
    for (ax, ay), (bx, by) in zip(n["pts"], n["pts"][1:]):
        leg = math.hypot(bx - ax, by - ay)
        if s <= leg:
            return [round(ax + (bx - ax) * s / leg), round(ay + (by - ay) * s / leg)]
        s -= leg
    return list(n["pts"][-1])


async def _hit(page, n):
    """Hit a note that shows: click a circle, or drag a slider's ball along its path in 8 moves."""
    if n["kind"] == "circle":
        return await _step(page, {"mouse": [n["x"], n["y"]], "mouse_down": ["left"], "mouse_up": ["left"]})
    await _step(page, {"mouse": [n["x"], n["y"]], "mouse_down": ["left"]})
    for k in range(1, 9):
        await _step(page, {"mouse": _drag_position(n, k / 8)})
    return await _step(page, {"mouse_up": ["left"]})


async def _until_shown(page, state, i):
    """Hit the notes before note i not yet hit, stepping with no input until each shows, then until note i shows."""
    for j in range(i + 1):
        while True:
            n = await page.evaluate(NOTE, j)
            if n["result"] is not None or n["show"] <= state["frame"] + 1:
                break
            state = await _step(page, {})
        if j < i and n["result"] is None:
            state = await _hit(page, n)
    return state, n


def _perfect_play(use_key, details=None):
    async def play():
        pw, browser = await launch_browser()
        try:
            page, state = await _open_debug(browser, 5)
            down, up = ("keys_down", "keys_up") if use_key else ("mouse_down", "mouse_up")
            button = "z" if use_key else "left"
            total = await page.evaluate("() => window.circles.notes.length")
            sliders = await page.evaluate("() => window.circles.notes.filter(n => n.kind === 'slider').length")
            holding = False
            presses = {}  # note index: the frame its press produced
            while not state["done"]:
                f = state["frame"] + 1  # the frame this action produces
                action = {}
                index = await page.evaluate("() => window.circles.notes.findIndex(n => n.result === null)")
                n = await page.evaluate(NOTE, index) if index >= 0 else None
                drag = n is not None and n["kind"] == "slider" and n["t"] <= f <= n["t"] + n["dur"]
                if holding and not drag:
                    action[up] = [button]  # the last drag is over
                    holding = False
                if n is not None and n["t"] != math.inf:
                    if drag:
                        action["mouse"] = _drag_position(n, (f - n["t"]) / n["dur"])
                    else:
                        action["mouse"] = [n["x"], n["y"]]
                    if n["t"] == f:  # press on the beat
                        action[down] = [button]
                        presses[index] = f
                        if n["kind"] == "circle":
                            action[up] = [button]
                        else:
                            holding = True
                state = await _step(page, action)
            judged = await page.evaluate("() => window.circles.notes.map(n => ({show: n.show, at: n.at, result: n.result}))")
            if details is not None:
                details.update(state=state, presses=presses, judged=judged)
            return state["score"], total, sliders
        finally:
            await browser.close()
            await pw.stop()

    return asyncio.run(play())


def test_the_latency_and_milestones_are_the_frames_the_game_judged():
    details = {}
    score, *_ = _perfect_play(use_key=False, details=details)
    state, presses, judged = details["state"], details["presses"], details["judged"]
    assert score == 5
    for i, (latency, note) in enumerate(zip(state["latency"], judged)):
        assert latency["note"] == i + 1 and latency["appeared"] == note["show"]
        assert latency["hit"] == presses[i] and latency["frames"] == presses[i] - note["show"]
        if latency["kind"] == "drag":
            assert latency["completed"] == note["at"] and latency["completed"] >= latency["hit"]
        else:
            assert latency["hit"] == note["at"] and "completed" not in latency
    assert [l["kind"] for l in state["latency"]] == ["circle", "circle", "drag", "drag", "drag"]
    assert state["frame"] < 30 * 24  # over once all five are hit, before the time limit
    m = state["milestones"]
    assert m["first_circle_hit"] == judged[0]["at"] and m["second_circle_hit"] == judged[1]["at"]
    for i, word in ((2, "third"), (3, "fourth"), (4, "fifth")):
        assert m[f"{word}_pressed"] == presses[i] <= m[f"{word}_dragged"] <= m[f"{word}_cleared"] == judged[i]["at"]
    assert m["fifth_dragged"] <= m["fifth_end_shown"] <= m["fifth_cleared"]  # its end circle shows before the ball reaches it
    assert m["all_notes_hit"] == judged[4]["at"] and state["result"]["performance"] == 1.0
    assert state["gameplay"] == {"first_hit_frames": presses[0] - judged[0]["show"], "first_press_distance": 0, "aimed_notes": 5}  # pressed on centres


def test_perfect_play_by_clicking_hits_every_note_and_keys_do_nothing():
    score, total, sliders = _perfect_play(use_key=False)
    assert (score, total, sliders) == (5, 5, 3)
    assert _perfect_play(use_key=True)[0] == 0  # keys do nothing: it is clicks only


def test_letting_go_of_a_drag_or_straying_from_its_path_shows_it_again_somewhere_else():
    async def play():
        pw, browser = await launch_browser()
        try:
            page, state = await _open_debug(browser, 5)
            lost = []
            state, n = await _until_shown(page, state, 2)  # the straight drag: let go halfway
            await _step(page, {"mouse": [n["x"], n["y"]], "mouse_down": ["left"]})
            state = await _step(page, {"mouse": _drag_position(n, 0.5), "mouse_up": ["left"]})
            lost.append((n, await page.evaluate(NOTE, 2), state["frame"]))
            state, n = await _until_shown(page, state, 4)  # the S: leave it for the centre of its first half
            await _step(page, {"mouse": [n["x"], n["y"]], "mouse_down": ["left"]})
            await _step(page, {"mouse": _drag_position(n, 0.2)})
            state = await _step(page, {"mouse": [round(n["arcs"][0]["cx"]), round(n["arcs"][0]["cy"])]})
            lost.append((n, await page.evaluate(NOTE, 4), state["frame"]))
            return lost
        finally:
            await browser.close()
            await pw.stop()

    for n, again, frame in asyncio.run(play()):
        assert (again["result"], again["sliding"], again["along"]) == (None, False, 0)
        assert again["show"] == frame + 6 and math.hypot(again["x"] - n["x"], again["y"] - n["y"]) >= 160
        assert again["t"] - again["show"] == n["t"] - n["show"]  # as long to hit it as before
        assert again["drawn"] == (again["length"] if again["shape"] == "line" else 3 * 48)  # its path hidden again


def test_a_drag_round_a_corner_must_go_round_it():
    async def play(points):
        pw, browser = await launch_browser()
        try:
            page, state = await _open_debug(browser, 5)
            state, n = await _until_shown(page, state, 3)  # the bent drag
            assert n["shape"] == "bend" and len(n["pts"]) == 3
            await _step(page, {"mouse": [n["x"], n["y"]], "mouse_down": ["left"]})
            for point in points(n):
                await _step(page, {"mouse": point})
            return n, await page.evaluate(NOTE, 3)
        finally:
            await browser.close()
            await pw.stop()

    straight_across = lambda n: [[round(n["x"] + (n["ex"] - n["x"]) * k / 8), round(n["y"] + (n["ey"] - n["y"]) * k / 8)] for k in range(1, 9)]
    for points in (straight_across, lambda n: [[n["ex"], n["ey"]]]):
        n, note = asyncio.run(play(points))
        assert note["result"] is None and math.hypot(note["x"] - n["x"], note["y"] - n["y"]) >= 160  # it left the path, so it moved
    assert asyncio.run(play(lambda n: [_drag_position(n, k / 8) for k in range(1, 9)]))[1]["result"] == "hit"
    assert asyncio.run(play(lambda n: [n["pts"][1], [n["ex"], n["ey"]]]))[1]["result"] == "hit"  # to the corner, then the end


def test_an_s_must_be_followed_round_both_halves():
    async def play(points):
        pw, browser = await launch_browser()
        try:
            page, state = await _open_debug(browser, 5)
            state, n = await _until_shown(page, state, 4)  # the S
            assert n["shape"] == "s" and math.hypot(n["ex"] - n["x"], n["ey"] - n["y"]) == pytest.approx(4 * CURVE, abs=2)
            await _step(page, {"mouse": [n["x"], n["y"]], "mouse_down": ["left"]})
            for point in points(n):
                await _step(page, {"mouse": point})
            return n, await page.evaluate(NOTE, 4)
        finally:
            await browser.close()
            await pw.stop()

    straight_across = lambda n: [[round(n["x"] + (n["ex"] - n["x"]) * k / 16), round(n["y"] + (n["ey"] - n["y"]) * k / 16)] for k in range(1, 17)]
    for points in (straight_across, lambda n: [[n["ex"], n["ey"]]]):
        n, note = asyncio.run(play(points))
        assert note["result"] is None and math.hypot(note["x"] - n["x"], note["y"] - n["y"]) >= 160  # it left the path, so it moved
    assert asyncio.run(play(lambda n: [_drag_position(n, k / 8) for k in range(1, 9)]))[1]["result"] == "hit"


def test_the_bent_drag_and_the_s_show_their_path_as_the_ball_goes_along_it():
    """A bent path and the S show only AHEAD of the farthest their ball has been, from its start circle at first, and the
    end circle once the path reaches it. Pressing alone shows no more."""
    ENDS = """n => { const g = document.getElementById("screen").getContext("2d"), d = g.getImageData(n.ex - 30, n.ey - 30, 61, 61).data;
      let lit = 0; for (let i = 0; i < d.length; i += 4) if (d[i] !== 0x14 || d[i + 1] !== 0x12 || d[i + 2] !== 0x1c) lit++; return lit; }"""

    async def play():
        pw, browser = await launch_browser()
        try:
            page, state = await _open_debug(browser, 5)
            seen = {}
            for i in (2, 3, 4):
                state, n = await _until_shown(page, state, i)
                for _ in range(3):  # until the last note's HIT has gone
                    state = await _step(page, {"mouse": [n["x"], n["y"]]})
                shown = [((await page.evaluate(NOTE, i))["drawn"], await page.evaluate(ENDS, n))]
                if n["shape"] != "line":
                    await _step(page, {"mouse": [n["x"], n["y"]], "mouse_down": ["left"]})
                    shown.append(((await page.evaluate(NOTE, i))["drawn"], await page.evaluate(ENDS, n)))
                    at = 0
                    for target in (100, n["length"] - 150):  # a little way along, then near the end
                        for s in [*range(at + 30, round(target), 30), target]:  # along the path, 30 px a frame
                            await _step(page, {"mouse": _drag_position(n, s / n["length"])})
                        at = round(target)
                        note = await page.evaluate(NOTE, i)
                        shown.append((note["drawn"], await page.evaluate(ENDS, n), note["along"], note["result"]))
                    await _step(page, {"mouse_up": ["left"]})
                    note = await page.evaluate(NOTE, i)
                    shown.append((note["drawn"], note["sliding"]))
                seen[n["shape"]] = (n, shown)
            return seen
        finally:
            await browser.close()
            await pw.stop()

    seen = asyncio.run(play())
    n, [(drawn, lit)] = seen["line"]
    assert drawn == n["length"] and lit > 1000  # a straight drag shows all of it from the start
    for shape in ("bend", "s"):
        n, [shown, pressed, early, near_end, let_go] = seen[shape]
        assert shown == (3 * 48, 0) and pressed == (pytest.approx(3 * 48, abs=1), 0)  # a little of the path, and pressing shows no more
        drawn, lit, along, result = early
        assert along == pytest.approx(100, abs=2) and drawn == pytest.approx(along + 3 * 48) and lit == 0
        drawn, lit, along, result = near_end
        assert along == pytest.approx(n["length"] - 150, abs=2) and drawn == pytest.approx(min(n["length"], along + 3 * 48))
        assert lit > 1000 and result is None  # the end circle shows before the ball reaches it
        assert let_go == (3 * 48, False)  # letting go shows it again elsewhere, its path hidden again


def test_with_four_notes_the_performance_rises_with_how_much_of_the_last_drag_was_done():
    """1.0 for all five notes, which perfect play shows. With notes 1 to 4 hit, 0.3, and 0.7 / 4 more for each of the last
    note's drag started, its ball moved out of its start circle and its end circle shown, by performance.js."""
    TO_THE_END = "() => { let state; do state = window.realtimeEnv.step({}); while (!state.done); return state; }"

    async def play(show_end):
        pw, browser = await launch_browser()
        try:
            page, state = await _open_debug(browser, 5)
            state, n = await _until_shown(page, state, 4)  # notes 1 to 4 hit, and the S showing
            if show_end:  # along the S to 150 px short of its end, which then shows, and let go
                await _step(page, {"mouse": [n["x"], n["y"]], "mouse_down": ["left"]})
                for k in range(1, 15):
                    await _step(page, {"mouse": _drag_position(n, k / 14 * (n["length"] - 150) / n["length"])})
                await _step(page, {"mouse_up": ["left"]})
            return await page.evaluate(TO_THE_END)
        finally:
            await browser.close()
            await pw.stop()

    shown, left = asyncio.run(play(True)), asyncio.run(play(False))
    assert shown["score"] == left["score"] == 4
    assert shown["milestones"]["fifth_end_shown"] is not None and shown["result"]["performance"] == 0.3 + 0.7 * 3 / 4
    assert left["milestones"]["fifth_pressed"] is None and left["result"]["performance"] == 0.3


def test_a_note_not_hit_in_time_shows_again_somewhere_else_with_as_long_to_hit_it():
    async def play():
        pw, browser = await launch_browser()
        try:
            page, state = await _open_debug(browser, 5)
            repeats = []
            for i in range(5):
                state, n = await _until_shown(page, state, i)
                while state["frame"] < n["t"] + 31:  # its window closes 30 frames after its beat
                    state = await _step(page, {})
                repeats.append((n, await page.evaluate(NOTE, i), state["frame"]))
            # A player who never acts sees the notes again until the time limit.
            idle = await page.evaluate("""s => { const env = window.realtimeEnv; let state = env.reset(s), shown = 0, last = -1;
              while (!state.done) { state = env.step({}); const n = window.circles.notes[0];
                if (n.show !== last) { shown++; last = n.show; } }
              return { frame: state.frame, score: state.score, shown }; }""", 5)
            return repeats, idle
        finally:
            await browser.close()
            await pw.stop()

    repeats, idle = asyncio.run(play())
    for n, again, frame in repeats:
        assert again["result"] is None and again["show"] == frame + 6
        assert math.hypot(again["x"] - n["x"], again["y"] - n["y"]) >= 160
        assert again["t"] - again["show"] == n["t"] - n["show"]
    windows = [n["t"] - n["show"] for n, *_ in repeats]
    assert windows[0] > windows[1] == windows[2]  # the first note, bigger, has longer than the others
    assert idle["frame"] == 30 * 24 and idle["score"] == 0 and idle["shown"] > 5


def test_a_click_on_a_drag_without_dragging_shows_it_again_somewhere_else_to_drag():
    async def play():
        pw, browser = await launch_browser()
        try:
            page, state = await _open_debug(browser, 5)
            state, n = await _until_shown(page, state, 2)  # the first drag
            state = await _step(page, {"mouse": [n["x"], n["y"]], "mouse_down": ["left"], "mouse_up": ["left"]})
            again = await page.evaluate(NOTE, 2)
            state, again = await _until_shown(page, state, 2)
            await _step(page, {"mouse": [again["x"], again["y"]], "mouse_down": ["left"]})
            await _step(page, {"mouse": [again["ex"], again["ey"]], "mouse_up": ["left"]})
            return n, again, (await page.evaluate(NOTE, 2))["result"]
        finally:
            await browser.close()
            await pw.stop()

    n, again, result = asyncio.run(play())
    assert math.hypot(again["x"] - n["x"], again["y"] - n["y"]) >= 160 and result == "hit"


def test_a_drag_pressed_as_soon_as_it_shows_counts():
    """People start a drag as soon as it shows, well before its beat."""
    async def play():
        pw, browser = await launch_browser()
        try:
            page, state = await _open_debug(browser, 5)
            state, n = await _until_shown(page, state, 2)
            assert state["frame"] + 1 < n["t"] - 20  # well before the beat
            await _step(page, {"mouse": [n["x"], n["y"]], "mouse_down": ["left"]})
            for k in range(1, 9):
                await _step(page, {"mouse": [round(n["x"] + (n["ex"] - n["x"]) * k / 8), round(n["y"] + (n["ey"] - n["y"]) * k / 8)]})
            await _step(page, {"mouse_up": ["left"]})
            return (await page.evaluate(NOTE, 2))["result"]
        finally:
            await browser.close()
            await pw.stop()

    assert asyncio.run(play()) == "hit"


def test_a_drag_must_reach_the_end_circle_by_its_deadline():
    async def play(frames_to_drag):
        pw, browser = await launch_browser()
        try:
            page, state = await _open_debug(browser, 5)
            state, slider = await _until_shown(page, state, 2)
            while state["frame"] + 1 < slider["t"]:
                state = await _step(page, {"mouse": [slider["x"], slider["y"]]})
            state = await _step(page, {"mouse": [slider["x"], slider["y"]], "mouse_down": ["left"]})
            for i in range(1, frames_to_drag + 1):
                k = i / frames_to_drag
                pos = [round(slider["x"] + (slider["ex"] - slider["x"]) * k), round(slider["y"] + (slider["ey"] - slider["y"]) * k)]
                state = await _step(page, {"mouse": pos})
            for _ in range(10):
                state = await _step(page, {})
            return (await page.evaluate(NOTE, 2))["result"]
        finally:
            await browser.close()
            await pw.stop()

    assert asyncio.run(play(8)) == "hit"  # arrives well before the end circle's ring closes
    assert asyncio.run(play(100)) is None  # arrives after it has closed: it shows again elsewhere


def test_each_note_shows_only_after_the_one_before_it_is_hit():
    async def play():
        pw, browser = await launch_browser()
        try:
            page, state = await _open_debug(browser, 5)
            first = await page.evaluate(NOTE, 0)
            assert (await page.evaluate(NOTE, 1))["show"] == math.inf  # not yet on screen
            while state["frame"] + 1 < first["show"] + 10:
                state = await _step(page, {})
            assert (await page.evaluate(NOTE, 1))["show"] == math.inf  # still waiting for the first
            state = await _step(page, {"mouse": [first["x"], first["y"]], "mouse_down": ["left"], "mouse_up": ["left"]})
            return state["frame"], await page.evaluate(NOTE, 0), await page.evaluate(NOTE, 1)
        finally:
            await browser.close()
            await pw.stop()

    frame, first, second = asyncio.run(play())
    assert first["result"] == "hit"
    assert second["show"] == frame + 6  # a quarter of a second after the hit


def test_a_press_away_from_a_circle_does_not_miss_it():
    async def play():
        pw, browser = await launch_browser()
        try:
            page, state = await _open_debug(browser, 5)
            first = await page.evaluate("() => { const n = window.circles.notes[0]; return {t: n.t, x: n.x, y: n.y}; }")
            while state["frame"] + 1 < first["t"] - 2:
                state = await page.evaluate("a => window.realtimeEnv.step(a)", {})
            away = [(first["x"] + 300) % 768, first["y"]]
            await page.evaluate("a => window.realtimeEnv.step(a)", {"mouse": away, "mouse_down": ["left"], "mouse_up": ["left"]})
            await page.evaluate("a => window.realtimeEnv.step(a)", {"mouse": [first["x"], first["y"]], "mouse_down": ["left"], "mouse_up": ["left"]})
            return await page.evaluate("() => window.circles.notes[0].result")
        finally:
            await browser.close()
            await pw.stop()

    assert asyncio.run(play()) == "hit"


def test_a_click_counts_as_soon_as_the_circle_shows():
    async def play():
        pw, browser = await launch_browser()
        try:
            page, state = await _open_debug(browser, 5)
            first = await page.evaluate("() => { const n = window.circles.notes[0]; return {x: n.x, y: n.y, show: n.show}; }")
            while state["frame"] + 1 < first["show"]:
                state = await page.evaluate("a => window.realtimeEnv.step(a)", {})
            await page.evaluate("a => window.realtimeEnv.step(a)", {"mouse": [first["x"], first["y"]], "mouse_down": ["left"], "mouse_up": ["left"]})
            return await page.evaluate("() => window.circles.notes[0].result")
        finally:
            await browser.close()
            await pw.stop()

    assert asyncio.run(play()) == "hit"


def test_a_drag_released_on_the_frame_it_reaches_the_end_counts():
    async def play():
        pw, browser = await launch_browser()
        try:
            page, state = await _open_debug(browser, 5)
            state, n = await _until_shown(page, state, 2)  # the first drag
            await _step(page, {"mouse": [n["x"], n["y"]], "mouse_down": ["left"]})
            await _step(page, {"mouse": [n["ex"], n["ey"]], "mouse_up": ["left"]})
            return (await page.evaluate(NOTE, 2))["result"]
        finally:
            await browser.close()
            await pw.stop()

    assert asyncio.run(play()) == "hit"
