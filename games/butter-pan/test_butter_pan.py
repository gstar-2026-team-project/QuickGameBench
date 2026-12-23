"""The Butter Pan game, driven in step mode through headless Chrome."""

import asyncio
import base64
import functools
import hashlib
import itertools
import math

import numpy as np
import pytest

from framework.browser import GAMES_DIR, launch_browser

pytestmark = pytest.mark.browser

# From games/butter-pan/butter-pan.js: the pan's centre and its floor's radius, the floor's 4x4 cells on a 128x128 grid
# from (GX, GY), how far from the centre the butter's centre can go and how close to its path it coats, the tilt's lag,
# the butter's motion in 5 steps of 1/120 s, the episode and when the bare cells glow after 99% is buttered.
CX, CY, R, CELL, N, GX, GY = 384, 404, 256, 4, 128, 128, 148
FLOOR_CELLS, LIMIT, COAT_R = 12892, 253, 50
TILT_F = 0.4419648542299529
SUBSTEPS, DT, GRAVITY, DAMP_F, BOUNCE = 5, 1 / 120, 2156, 0.9785663694822792, 0.05
FPS, EPISODE_FRAMES, HINT_FRAMES = 24, 960, 48
START = (399, 426)  # where the butter starts on seed 5
BUTTER_PIXEL = [399, 396]  # the pixel it is drawn on there, level: project(399, 426) = (399, 396.96)
CLICK_NEAR = 4  # a click this close to the butter asks for no tilt
CLICK = "click"  # in a case's targets: full tilt from the butter towards the point pressed
VALUE = (0xFF, 0xE0, 0x8A)  # the colour of the bar's figures, the share buttered and the clock
HUD_H = 59  # the bar along the top, y 0 to 55, and its edge, 56 to 58
CLOCK = (slice(16, 56), slice(640, 736))  # the clock's "M:SS", right-aligned at x = 736 after "TIME LEFT"
CARD = (slice(310, 450), slice(154, 614))  # the end card, its border included

LEFT, RIGHT, UP, DOWN = "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"
H = 1 / math.sqrt(2)  # each part of a diagonal of length 1

# With no input on seed 5, the butter sits on its start spot and the episode ends at frame 960 with 3% buttered.
# Recorded from the game drawn in 3D, so matching them also checks that the drawing is unchanged and that every machine
# draws the same pixels.
GOLDEN = {
    0: "9b5399a105a1aca314ea2d229296d6acf5d873622095373456aeea0c704a468d",
    24: "38f17a0539662f99ea3ff745a8a0e512b924fbff2a500ddc52b769ae33fbca3a",
    480: "ddce7cfcc476d88e90cd99a7f80f86f8a90656c7f35397c3116ab24ae4153fd4",
    959: "805a89e8f1017b48dadfd4b4bfec3a79f7911750dbc244d84719d8a3eea6b080",
    960: "405dfd265a414db69da85e7945ec565fade455d8eeb6b94c77d3982eff892eba",
}
CLOCK_FRAMES = [0, 23, 24, 47, 48, 480, 936, 937, 959, 960]  # either side of a few changes of the seconds left


def run(script: str, arg=None):
    """Run a script on the game's page in step mode, with its debug hook, window.butterPan."""
    async def go():
        pw, browser = await launch_browser()
        try:
            page = await browser.new_page()
            await page.goto((GAMES_DIR / "butter-pan" / "index.html").as_uri() + "?mode=step&debug=1")
            await page.wait_for_function("() => window.realtimeEnv !== undefined")
            return await page.evaluate(script, arg)
        finally:
            await browser.close()
            await pw.stop()

    return asyncio.run(go())


def pixels(rgb: str) -> np.ndarray:
    """A frame from frameRGB(), as rows of RGB pixels."""
    return np.frombuffer(base64.b64decode(rgb), dtype=np.uint8).reshape(768, 768, 3)


def glyphs(mask: np.ndarray) -> list:
    """The glyphs in a mask of text, from left to right: the runs of columns with something in them, each as its shape."""
    columns = np.flatnonzero(mask.any(axis=0))
    runs = np.split(columns, np.flatnonzero(np.diff(columns) > 1) + 1)
    return [(mask[:, run[0]:run[-1] + 1].shape, mask[:, run[0]:run[-1] + 1].tobytes()) for run in runs]


def floor_cells():
    """Every floor cell, those with their centre within R of the pan's centre: its index j * 128 + i and its centre."""
    j, i = np.divmod(np.arange(N * N), N)
    x, y = GX + CELL * i + 2, GY + CELL * j + 2
    on = (x - CX) ** 2 + (y - CY) ** 2 <= R * R
    return np.flatnonzero(on), x[on], y[on]


def tilts(targets):
    """The pan's tilt after each step, from level, heading for one target tilt a step."""
    tx = ty = 0.0
    out = []
    for gx, gy in targets:
        tx += (gx - tx) * TILT_F
        ty += (gy - ty) * TILT_F
        out.append([tx, ty])
    return out


def motion(targets, x, y):
    """The butter's motion from rest at (x, y) as the pan's tilt follows the targets: after each step its [x, y, vx, vy]
    and whether it met the wall. The same operations in the same order as the game, so the same bits."""
    vx = vy = 0.0
    out = []
    for tx, ty in tilts(targets):
        wall = False
        for _ in range(SUBSTEPS):
            vx = (vx + tx * GRAVITY * DT) * DAMP_F
            vy = (vy + ty * GRAVITY * DT) * DAMP_F
            nx, ny = x + vx * DT, y + vy * DT
            dx, dy = nx - CX, ny - CY
            if dx * dx + dy * dy > LIMIT * LIMIT:  # put back on the circle, losing its speed into the wall
                d = math.sqrt(dx * dx + dy * dy)
                ux, uy = dx / d, dy / d
                nx, ny = CX + ux * LIMIT, CY + uy * LIMIT
                vn = vx * ux + vy * uy
                if vn > 0:
                    vx -= (1 + BOUNCE) * vn * ux
                    vy -= (1 + BOUNCE) * vn * uy
                wall = True
            x, y = nx, ny
        out.append(([x, y, vx, vy], wall))
    return out


@functools.cache
def idle_on_seed_5() -> dict:
    """Seed 5 played with no input to the end: {frame: [state, the whole frame from frameRGB()]} at the golden frames
    and the clock's frames, and the first frame that was done."""
    return run("""wanted => {
        const E = window.realtimeEnv, frames = {};
        let s = E.reset(5), firstDone = null;
        for (const n of wanted) {
            while (s.frame < n && !s.done) {
                s = E.step({});
                if (s.done && firstDone === null) firstDone = s.frame;
            }
            frames[n] = [s, E.frameRGB()];
        }
        return { frames, firstDone };
    }""", sorted(set(GOLDEN) | set(CLOCK_FRAMES)))


def test_doing_nothing_on_seed_5_butters_only_the_start_spot_with_the_same_frames():
    idle = idle_on_seed_5()
    for target, expected in GOLDEN.items():
        state, rgb = idle["frames"][str(target)]
        assert state["frame"] == target
        assert hashlib.sha256(base64.b64decode(rgb)).hexdigest() == expected, target
    assert state["done"] and state["score"] == 3
    assert all(frame is None for frame in state["milestones"].values())
    assert state["result"]["score"] == 3 and state["result"]["performance"] == 0


def play(cases: dict, inert: list) -> tuple[dict, bool]:
    """Each case's actions, or {"at": [x, y], "actions": [...]} to put the butter at (x, y) first, played from a reset to
    seed 5, with what the game made of each step; and whether the `inert` actions leave the frame byte-identical to as
    many steps with no input. Before each step, `from` is where the butter is and `under` the point of the floor drawn
    under the pointer, which a press there takes as the point clicked."""
    return run("""([cases, inert]) => {
        const E = window.realtimeEnv, b = window.butterPan;
        const seen = Object.fromEntries(Object.entries(cases).map(([name, c]) => {
            const { at, actions } = Array.isArray(c) ? { actions: c } : c;
            E.reset(5);
            if (at) [b.x, b.y] = at;
            return [name, actions.map(a => {
                const p = a.mouse || b.pointer, from = [b.x, b.y], under = p && b.unproject(p[0] + 0.5, p[1] + 0.5);
                E.step(a);
                return { from, under, target: [b.targetX, b.targetY], tilt: [b.tiltX, b.tiltY], active: b.active.slice(),
                         held: [...b.held], at: [b.x, b.y], dragging: b.dragging, dragFrom: b.dragFrom, dragActive: b.dragActive,
                         clickPoint: b.clickPoint, arrowsCount: b.arrowsCount };
            })];
        }));
        E.reset(5);
        for (const a of inert) E.step(a);
        const withInert = E.frameRGB();
        E.reset(5);
        for (const a of inert) E.step({});
        return [seen, withInert === E.frameRGB()];
    }""", [cases, inert])


def toward(point, x, y):
    """A click's target: full tilt from the butter at (x, y) towards the point of the floor clicked, brought to a length
    of at most 1 as every target is, or none within CLICK_NEAR px of it."""
    cx, cy = point[0] - x, point[1] - y
    d = math.sqrt(cx * cx + cy * cy)
    if d <= CLICK_NEAR:
        return [0, 0]
    tx, ty = cx / d, cy / d
    m = math.sqrt(tx * tx + ty * ty)
    return [tx / m, ty / m] if m > 1 else [tx, ty]


def check_targets(cases: dict, seen: dict):
    """Each case's steps asked for its targets, exactly, with CLICK towards the point clicked, the one kept from the press
    or, on a step that pressed and released, the one under the pointer; and the tilt followed them as the formula says."""
    for name, (_, targets) in cases.items():
        steps = seen[name]
        expected = [toward(s["clickPoint"] or s["under"], *s["from"]) if t == CLICK else list(t) for t, s in zip(targets, steps)]
        assert len(steps) == len(targets) and [s["target"] for s in steps] == expected, name
        assert [s["tilt"] for s in steps] == tilts(expected), name


def test_the_arrows_held_set_the_tilt_the_pan_heads_for_and_other_keys_do_nothing():
    others = [{"keys_down": [" ", "a", "Enter"]}, {}, {"keys_up": [" ", "a", "Enter"]}]
    cases = {
        # Held for three steps, then released: the release stops it counting on its own step.
        "held": ([{"keys_down": [UP]}, {}, {}, {"keys_up": [UP]}, {}], [(0, -1)] * 3 + [(0, 0)] * 2),
        # Pressed and released in one step: it counts on that step.
        "tapped": ([{"keys_down": [LEFT], "keys_up": [LEFT]}, {}], [(-1, 0), (0, 0)]),
        "opposite": ([{"keys_down": [LEFT, RIGHT]}, {}, {}], [(0, 0)] * 3),
        "diagonal": ([{"keys_down": [UP, RIGHT]}, {}, {}], [(H, -H)] * 3),
        "others": (others, [(0, 0)] * 3),
    }
    active = {"held": [[UP]] * 3 + [[]] * 2, "tapped": [[LEFT], []], "opposite": [[LEFT, RIGHT]] * 3, "diagonal": [[RIGHT, UP]] * 3, "others": [[]] * 3}
    seen, others_drawn_as_idle = play({name: actions for name, (actions, _) in cases.items()}, others)
    check_targets(cases, seen)
    assert {name: [s["active"] for s in steps] for name, steps in seen.items()} == active
    assert seen["tapped"][0]["held"] == [] and seen["held"][2]["held"] == [UP] and seen["held"][3]["held"] == []
    assert math.hypot(*seen["diagonal"][0]["target"]) == pytest.approx(1)
    for name in ("opposite", "others"):
        assert all(s["tilt"] == [0, 0] and s["at"] == list(START) for s in seen[name]), name
    assert others_drawn_as_idle, "other keys change nothing on screen either"


def test_a_left_drag_tilts_the_pan_by_the_pointers_offset_over_128_px_in_place_of_the_arrows():
    # Pressed on the butter, a click that asks for no tilt, so each drag starts from a level pan.
    p = BUTTER_PIXEL
    press = {"mouse": p, "mouse_down": ["left"]}

    def to(dx, dy):
        return {"mouse": [p[0] + dx, p[1] + dy]}

    cases = {
        # Pressed, then 128 px to the right: full tilt right, kept while the pointer is not moved.
        "across": ([press, to(128, 0), {}, {}], [(0, 0)] + [(1, 0)] * 3),
        "diagonal": ([press, to(64, 64)], [(0, 0), (0.5, 0.5)]),
        # Longer than 128 px: brought to a length of 1, the way it points.
        "long": ([press, to(300, 400)], [(0, 0), (0.6, 0.8)]),
        # The release ends the drag on its own step.
        "released": ([press, to(128, 0), {"mouse_up": ["left"]}, {}], [(0, 0), (1, 0), (0, 0), (0, 0)]),
        # An arrow held during a drag does not count until the release, and counts from that step.
        "arrows": ([{**press, "keys_down": [UP]}, to(0, 128), {}, {"mouse_up": ["left"]}, {}], [(0, 0), (0, 1), (0, 1), (0, -1), (0, -1)]),
        # A press and release in one step on the butter: on that step it, not the arrow held, sets the target, to none.
        "click": ([{"keys_down": [RIGHT]}, {**press, "mouse_up": ["left"]}, {}], [(1, 0), (0, 0), (1, 0)]),
        # A press while dragging starts again from the pointer, as a click towards the point under it.
        "again": ([press, to(128, 0), {"mouse_down": ["left"]}, to(192, 0)], [(0, 0), (1, 0), CLICK, (0.5, 0)]),
        # Pressed before the pointer was ever seen: the drag starts where it is first seen.
        "unseen": ([{"mouse_down": ["left"]}, {"mouse": p}, to(64, 0)], [(0, 0), (0, 0), (0.5, 0)]),
    }
    seen, _ = play({name: actions for name, (actions, _) in cases.items()}, [])
    check_targets(cases, seen)
    assert [s["dragging"] for s in seen["released"]] == [True, True, False, False] and seen["released"][2]["dragFrom"] is None
    assert [s["dragFrom"] for s in seen["again"]] == [p, p, [p[0] + 128, p[1]], [p[0] + 128, p[1]]]
    assert [s["dragActive"] for s in seen["again"]] == [False, True, False, True]
    assert [s["dragFrom"] for s in seen["unseen"]] == [None, p, p]
    assert [s["active"] for s in seen["arrows"]] == [[UP]] * 5, "the arrow is still held, though the drag overrides it"


def test_a_left_click_tilts_the_pan_fully_towards_the_point_pressed_as_an_arrow_does():
    q = [250, 250]

    def to(dx):
        return {"mouse": [q[0] + dx, q[1]]}

    tap = {"mouse": q, "mouse_down": ["left"], "mouse_up": ["left"]}
    # With the butter at x = 399.5, pixel 399's centre shows the floor straight below it.
    below = {"mouse": [399, 600], "mouse_down": ["left"], "mouse_up": ["left"]}
    cases = {
        # Pressed and released in one step: one step of full tilt towards the point, then none.
        "tap": ([tap, {}, {}], [CLICK, (0, 0), (0, 0)]),
        "tap below": ({"at": [399.5, 426], "actions": [below, {}, {}]}, [(0, 1), (0, 0), (0, 0)]),
        "arrow below": ({"at": [399.5, 426], "actions": [{"keys_down": [DOWN], "keys_up": [DOWN]}, {}, {}]}, [(0, 1), (0, 0), (0, 0)]),
        # Held still: full tilt towards the point pressed, kept from the press while the pan tilts.
        "held": ([{"mouse": q, "mouse_down": ["left"]}, {}, {}, {}], [CLICK] * 4),
        # Moved up to 8 px it stays a click; further, a drag, which stays one when moved back.
        "slop": ([{"mouse": q, "mouse_down": ["left"]}, to(5), to(8), to(9), to(0), {"mouse_up": ["left"]}],
                 [CLICK, CLICK, CLICK, (9 / 128, 0), (0, 0), (0, 0)]),
        "on the butter": ([{"mouse": BUTTER_PIXEL, "mouse_down": ["left"]}, {}], [(0, 0), (0, 0)]),
        # An arrow held while the button is down does not count, and counts from the release.
        "arrows": ([{"keys_down": [UP], "mouse": q, "mouse_down": ["left"]}, {}, {"mouse_up": ["left"]}, {}], [CLICK, CLICK, (0, -1), (0, -1)]),
    }
    seen, _ = play({name: actions for name, (actions, _) in cases.items()}, [])
    check_targets(cases, seen)
    first = seen["tap"][0]
    assert math.hypot(*first["target"]) == pytest.approx(1) and first["tilt"] == [TILT_F * t for t in first["target"]]
    assert first["clickPoint"] is None and not first["dragging"], "the release clears the click"
    # Straight below the butter, a tap is an arrow tap: the same tilt and motion, to the bit.
    assert [[s["target"], s["tilt"], s["at"]] for s in seen["tap below"]] == [[s["target"], s["tilt"], s["at"]] for s in seen["arrow below"]]
    # The point is the one under the pointer at the press, kept as the pan tilts and the same pixel shows another point.
    held = seen["held"]
    assert all(s["clickPoint"] == held[0]["under"] for s in held) and held[-1]["under"] != held[0]["under"]
    assert [s["dragActive"] for s in seen["slop"]] == [False, False, False, True, True, False]
    assert math.dist(seen["on the butter"][0]["clickPoint"], START) <= CLICK_NEAR
    assert [s["arrowsCount"] for s in seen["arrows"]] == [False, False, True, True] and all(s["active"] == [UP] for s in seen["arrows"])


def test_the_pointer_alone_and_the_other_buttons_do_nothing():
    inert = [{"mouse": [600, 200]}, {"mouse": [100, 700], "mouse_down": ["right"]}, {"mouse": [300, 300]},
             {"mouse_up": ["right"], "mouse_down": ["middle"]}, {"mouse": [700, 700], "mouse_up": ["middle"]}]
    seen, drawn_as_idle = play({"inert": inert}, inert)
    for s in seen["inert"]:
        assert s["target"] == [0, 0] and s["tilt"] == [0, 0] and s["at"] == list(START) and not s["dragging"], s
    assert drawn_as_idle, "nor anything on screen"


def test_the_bar_along_the_top_shows_nothing_of_the_tilt():
    idle, tilted = run("""() => {
        const E = window.realtimeEnv, b = window.butterPan;
        return [{}, { keys_down: ["ArrowUp", "ArrowLeft"] }].map(action => {
            E.reset(5);
            const s = E.step(action);
            return { score: s.score, frame: s.frame, tilt: [b.tiltX, b.tiltY], rgb: E.frameRGB() };
        });
    }""")
    # The same score and second, but the pan tilted up and to the left in one: only the pan shows it.
    assert (idle["score"], idle["frame"]) == (tilted["score"], tilted["frame"]) and idle["tilt"] != tilted["tilt"]
    a, b = pixels(idle["rgb"]), pixels(tilted["rgb"])
    assert np.array_equal(a[:HUD_H], b[:HUD_H]) and not np.array_equal(a[HUD_H:], b[HUD_H:])


def test_a_drag_134_px_left_from_the_butter_sends_it_to_the_wall():
    path = run("""butter => {
        const E = window.realtimeEnv, b = window.butterPan, path = [];
        E.reset(5);
        let s = E.step({ mouse: butter, mouse_down: ["left"] });
        path.push([s.milestones.wall_reached, b.x, b.y, b.vx, b.vy]);
        s = E.step({ mouse: [butter[0] - 134, butter[1]] });
        path.push([s.milestones.wall_reached, b.x, b.y, b.vx, b.vy]);
        while (s.frame < 20) { s = E.step({}); path.push([s.milestones.wall_reached, b.x, b.y, b.vx, b.vy]); }
        return path;
    }""", BUTTER_PIXEL)
    # Nothing on the press, a click on the butter, then full tilt left, since 134 px is longer than 128.
    model = motion([(0, 0)] + [(-1, 0)] * (len(path) - 1), *START)
    assert [p[1:] for p in path] == [m for m, _ in model], "the motion is the formulas', exactly"
    wall = next(n for n, (_, met) in enumerate(model, 1) if met)
    assert wall == 18 and path[-1][0] == wall and path[wall - 2][0] is None
    # It met the wall within the step, at the left, and by the step's end had bounced back by less than a pixel.
    x, y = path[wall - 1][1:3]
    assert LIMIT - 1 < math.hypot(x - CX, y - CY) <= LIMIT + 1e-9 and x < CX - 250


def test_the_butter_slides_downhill_to_the_wall_and_along_the_rim_and_never_past_it():
    path, circling = run("""() => {
        const E = window.realtimeEnv, b = window.butterPan, path = [], circling = [];
        const note = s => path.push({ wall: s.milestones.wall_reached, p: [b.x, b.y, b.vx, b.vy] });
        E.reset(5);
        note(E.step({ keys_down: ["ArrowRight"] }));
        for (let i = 1; i < 20; i++) note(E.step({}));
        note(E.step({ keys_down: ["ArrowDown"] }));  // down and to the right
        for (let i = 1; i < 30; i++) note(E.step({}));
        // Then round the pan: an eighth of a turn of the arrows every third of a second, for 10 s.
        const turns = [["ArrowUp"], ["ArrowUp", "ArrowLeft"], ["ArrowLeft"], ["ArrowLeft", "ArrowDown"],
                       ["ArrowDown"], ["ArrowDown", "ArrowRight"], ["ArrowRight"], ["ArrowRight", "ArrowUp"]];
        let held = ["ArrowRight", "ArrowDown"];
        for (let i = 0; i < 240; i++) {
            const next = turns[Math.floor(i / 8) % 8];
            E.step({ keys_down: next, keys_up: held.filter(k => !next.includes(k)) });
            held = next;
            circling.push([b.x, b.y]);
        }
        return [path, circling];
    }""")
    model = motion([(1, 0)] * 20 + [(H, H)] * 30, *START)
    assert [p["p"] for p in path] == [m for m, _ in model], "the motion is the formulas', exactly"
    wall = next(n for n, (_, met) in enumerate(model, 1) if met)
    radius = [math.hypot(p["p"][0] - CX, p["p"][1] - CY) for p in path]
    assert wall == 16 and path[-1]["wall"] == wall
    assert max(radius[:wall - 1]) < LIMIT and radius[wall - 1] == pytest.approx(LIMIT, abs=1e-9)
    # Down and to the right at the wall, it slides round the rim towards 45 degrees, on the rim every step.
    angles = [math.degrees(math.atan2(y - CY, x - CX)) for x, y, _, _ in (p["p"] for p in path[20:])]
    assert all(r == pytest.approx(LIMIT, abs=1e-9) for r in radius[20:])
    assert all(a != b for a, b in itertools.pairwise(angles)) and max(angles) - angles[0] > 40
    # Pressed round the wall as the arrows turn, it never leaves the circle.
    circled = [(math.hypot(x - CX, y - CY), math.atan2(y - CY, x - CX)) for x, y in circling]
    on_rim = [a for r, a in circled if r > LIMIT - 1e-9]
    assert max(r for r, _ in circled) <= LIMIT + 1e-9 and len(on_rim) > 200
    assert {math.floor(4 * a / math.pi) for a in on_rim} == set(range(-4, 4)), "all the way round"


def test_the_butter_coats_every_floor_cell_within_50_px_of_its_path_and_no_other():
    states = run("""() => {
        const E = window.realtimeEnv, b = window.butterPan;
        const note = s => ({ score: s.score, x: b.x, y: b.y, vy: b.vy, covered: Array.from(b.covered.keys()).filter(k => b.covered[k]) });
        const states = [note(E.reset(5))];
        states.push(note(E.step({ keys_down: ["ArrowRight"] })));
        for (let i = 2; i < 16; i++) states.push(note(E.step({})));  // to frame 15, before it meets the wall on 16
        return states;
    }""")
    k, x, y = floor_cells()
    assert len(k) == FLOOR_CELLS
    sx, sy = START
    for frame, state in enumerate(states):
        # Straight across, from the start to where it is now, so the distance to the path is exact.
        assert state["y"] == sy and state["vy"] == 0, frame
        nearest = np.clip(x, sx, state["x"])
        near = (nearest - x) ** 2 + (sy - y) ** 2 <= COAT_R * COAT_R
        assert state["covered"] == k[near].tolist(), frame
        assert state["score"] == 100 * len(state["covered"]) // FLOOR_CELLS, frame
    assert states[0]["score"] == 3 and states[-1]["x"] > sx + 200


def test_short_of_the_whole_pan_the_performance_is_the_step_of_the_pan_buttered():
    scores = [80, 90, 95, 99]
    games = run("""scores => scores.map(score => {
        const E = window.realtimeEnv, b = window.butterPan;
        let s = E.reset(5), last = s;
        for (let k = 0; b.score < score; k++) b.butterCell(k);
        b.frame = 936;  // the last second, as drawing every step of the 40 s takes a while
        while (!s.done) { last = s; s = E.step({}); }
        // The end card's pixels, row by row.
        const raw = atob(E.frameRGB());
        let card = "";
        for (let y = 310; y < 450; y++) card += raw.slice(3 * (y * 768 + 154), 3 * (y * 768 + 614));
        return { last, end: s, card: btoa(card) };
    })""", scores)
    for score, game in zip(scores, games):
        end = game["end"]
        assert end["score"] == score and end["frame"] == EPISODE_FRAMES and not game["last"]["done"]
        assert end["milestones"]["pan_buttered"] is None
    # Three quarters, 90%, and 99% of the floor, by performance.js.
    assert [g["end"]["result"]["performance"] for g in games] == [0.03, 0.1, 0.1, 0.3]
    # The end card says only that time is up: it is the same at every score.
    assert len({g["card"] for g in games}) == 1


def test_buttering_the_last_cell_ends_the_game_at_once_with_full_performance():
    # Every floor cell buttered but five in the butter's row, 71 to 87 px to the right of its start, beyond its start spot.
    bare = [(426 - GY - 2) // CELL * N + i for i in range((470 - GX - 2) // CELL, (486 - GX - 2) // CELL + 1)]
    states = run("""bare => {
        const E = window.realtimeEnv, b = window.butterPan;
        E.reset(5);
        for (let k = 0; k < 128 * 128; k++) if (!bare.includes(k)) b.butterCell(k);
        const note = s => ({ ...s, covered: b.coveredCells });
        let s = E.step({ keys_down: ["ArrowRight"] });
        const states = [note(s)];
        while (!s.done && s.frame < 48) states.push(note(s = E.step({})));
        return states;
    }""", bare)
    k, _, _ = floor_cells()
    assert len(bare) == 5 and set(bare) <= set(k.tolist())
    *before, last = states
    assert before and all(not s["done"] and s["score"] == 99 and s["covered"] < FLOOR_CELLS for s in before)
    assert last["done"] and last["covered"] == FLOOR_CELLS and last["score"] == 100 and last["frame"] < EPISODE_FRAMES
    assert last["frame"] == len(states) and last["milestones"]["pan_buttered"] == last["frame"]
    assert last["result"]["performance"] == 1 and last["result"]["frames"] == last["frame"]


def test_the_bare_cells_glow_48_steps_after_99_percent_and_not_before():
    seen = run("""() => {
        const E = window.realtimeEnv, b = window.butterPan;
        let s = E.reset(5);
        // 99%: every cell buttered but one in 13 each way, spread over the floor.
        for (let k = 0; k < 128 * 128; k++) if (k % 128 % 13 !== 6 || Math.floor(k / 128) % 13 !== 6) b.butterCell(k);
        // The pixels in the hint's colour, #3df5ff over bare floor: far bluer than red, as nothing else drawn is, the glow
        // over buttered floor included.
        const glowing = rgb => {
            const raw = atob(rgb), out = [];
            for (let p = 0; p < 768 * 768; p++) if (raw.charCodeAt(3 * p) - raw.charCodeAt(3 * p + 2) < -130) out.push(p);
            return out;
        };
        const counts = [];
        let first = null;
        while (s.frame < 60) {
            s = E.step({});
            const rgb = E.frameRGB(), lit = glowing(rgb);
            counts.push(lit.length);
            // Where each glowing pixel's centre shows the floor, through the projection the frame was drawn with.
            if (!first && lit.length) first = { rgb, floor: lit.map(p => b.unproject(p % 768 + 0.5, Math.floor(p / 768) + 0.5)) };
        }
        const centre = k => [130 + 4 * (k % 128), 150 + 4 * Math.floor(k / 128)];
        const onFloor = k => { const [x, y] = centre(k); return (x - 384) ** 2 + (y - 404) ** 2 <= 256 * 256; };
        const bare = [...b.covered.keys()].filter(k => onFloor(k) && !b.covered[k]).map(k => [k, ...centre(k), ...b.project(...centre(k))]);
        return { counts, first, bare, reached: s.milestones.ninety_nine_percent_buttered, score: s.score };
    }""")
    reached = seen["reached"]
    assert reached == 1 and seen["score"] == 99
    # The bare cells: those of the 1 in 13 on the floor, but for those buttered with the start spot.
    k, x, y = floor_cells()
    spread = (k % N % 13 == 6) & (k // N % 13 == 6) & ((x - START[0]) ** 2 + (y - START[1]) ** 2 > COAT_R * COAT_R)
    assert [cell[0] for cell in seen["bare"]] == k[spread].tolist() and len(seen["bare"]) > 70
    # Nothing glows until 48 steps after 99% was reached, and from then on it does.
    before = reached + HINT_FRAMES - 1
    assert seen["counts"][:before] == [0] * before and all(seen["counts"][before:])
    # Each bare cell glows where it is drawn: the pool and the pat lie within the start spot, so none is hidden.
    rgb = pixels(seen["first"]["rgb"]).astype(int)
    for cell, cx, cy, sx, sy in seen["bare"]:
        r, _, b = rgb[int(sy), int(sx)]
        assert r - b < -130, (cell, cx, cy)
    # And only there: every pixel in that colour shows the floor within two cells of a bare cell's centre.
    floor = np.array(seen["first"]["floor"])
    centres = np.array([cell[1:3] for cell in seen["bare"]])
    nearest = np.hypot(*(floor[:, None, :] - centres[None, :, :]).transpose(2, 0, 1)).min(axis=1)
    assert nearest.max() < 2 * CELL


def test_the_episode_lasts_960_steps_and_the_clock_counts_down_whole_seconds():
    idle = idle_on_seed_5()
    assert idle["firstDone"] == EPISODE_FRAMES
    assert not idle["frames"][str(EPISODE_FRAMES - 1)][0]["done"] and idle["frames"][str(EPISODE_FRAMES)][0]["done"]
    seen = {}
    for frame in CLOCK_FRAMES:
        rgb = pixels(idle["frames"][str(frame)][1])
        # The clock shows the whole seconds left, rounded up, as M:SS: one glyph a character, and across all these
        # frames the same character draws the same glyph and different ones different glyphs.
        secs = -(-(EPISODE_FRAMES - frame) // FPS)
        clock = f"{secs // 60}:{secs % 60:02d}"
        drawn = glyphs(np.all(rgb[CLOCK] == VALUE, axis=2))
        assert len(drawn) == len(clock), (frame, clock)
        for char, glyph in zip(clock, drawn):
            seen.setdefault(char, set()).add(glyph)
    assert set(seen) == set("0:123489")
    assert all(len(g) == 1 for g in seen.values()) and len({g for gs in seen.values() for g in gs}) == len(seen)

