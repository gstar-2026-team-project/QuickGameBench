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

# From games/orchard-slash/orchard-slash.js: the round's length, the score of a win.
END, WIN = 1440, 5


@asynccontextmanager
async def open_game(seed):
    """The game in step mode with its debug hook, window.orchard = {game, pixel, draw}, reset to a seed."""
    pw, browser = await launch_browser()
    try:
        game = await BrowserGame.open(browser, "orchard-slash")
        await game.page.goto((GAMES_DIR / "orchard-slash" / "index.html").as_uri() + "?mode=step&debug=1")
        await game.page.wait_for_function("() => window.realtimeEnv !== undefined")
        await game.reset(seed)
        yield game
    finally:
        await browser.close()
        await pw.stop()


async def full_frame(game) -> np.ndarray:
    raw = base64.b64decode(await game.page.evaluate("() => window.realtimeEnv.frameRGB()"))
    return np.frombuffer(raw, dtype=np.uint8).reshape(768, 768, 3)


async def objects(game) -> list:
    """What is in flight, at the pixels the game draws it: [kind, x, y], kind 4 a bomb."""
    return await game.page.evaluate("() => { const { game: g, pixel } = window.orchard; return g.objects.map(o => [o.kind, pixel(o.x), pixel(o.y)]); }")


async def play(game, events: list, until: int) -> dict:
    """Reset to seed 5 and play actions on given frames, [[frame, action], ...], until a frame or the end."""
    return await game.page.evaluate("""([events, until]) => {
        const actions = new Map(events);
        let state = window.realtimeEnv.reset(5);
        while (!state.done && state.frame < until) state = window.realtimeEnv.step(actions.get(state.frame) || {});
        return state;
    }""", [events, until])


def oracle():
    spec = importlib.util.spec_from_file_location("orchard_slash_oracle", GAMES_DIR / "orchard-slash" / "oracle" / "solver.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# With no input on seed 5, nothing is cut and the round ends after 60 seconds. The first four are the frames
# reviewed in the authoring player, with the stage instructions centered in the framework HUD.
GOLDEN = {
    0: "ff54a4f1eec70a88cbe219103ba67538886db2329dfbf0cb08f097ff3eca9d2b",
    120: "f0837f2a03ea34896e1b9acd7e0ea58a354a5d421207207084dc9ce1b1095734",
    159: "424321dd146d5d60bae6959c4dbb2f3e87c6c65d117565d16190f5896b6f4982",
    600: "0ac591ce18031a6522302a4734e9b5c7fa005f2d6d5875d931e0d21b8f43ecc2",
    END: "6f5ffb27b9677eb27f816f06d2aee0a2390763b4fc0bbbc8d1ff12d916863c3c",
}


def test_doing_nothing_on_seed_5_harvests_nothing_in_60_seconds_with_the_same_frames():
    async def run():
        async with open_game(5) as game:
            for target, expected in GOLDEN.items():
                state = await game.page.evaluate("""n => {
                    let s = window.realtimeEnv.state();
                    while (s.frame < n && !s.done) s = window.realtimeEnv.step({});
                    return s;
                }""", target)
                assert state["frame"] == target and state["score"] == 0
                assert state["done"] == (target == END)
                assert hashlib.sha256(await full_frame(game)).hexdigest() == expected
            assert state["result"]["performance"] == 0
            assert all(frame is None for frame in state["milestones"].values())
            assert state["gameplay"] == {"stage": 1, "stagesCleared": 0, "points": 0, "fruit": 0, "bonuses": 0, "bombs": 0}

    asyncio.run(run())


RECOVERY = [
    [1, {"mouse_up": ["left"]}],
    [70, {"mouse_up": ["left"]}],
    [71, {"mouse": [462, 339]}],
    [89, {"mouse": [462, 339], "mouse_down": ["left"]}],
    [90, {"mouse": [498, 339]}],
    [91, {"mouse": [534, 339]}],
    [92, {"mouse": [550, 339]}],
    [104, {"mouse_up": ["left"]}],
    [139, {"mouse_up": ["left"]}],
    [140, {"mouse": [516, 328]}],
    [141, {"mouse": [482, 317]}],
    [142, {"mouse": [448, 306]}],
    [143, {"mouse": [414, 295]}],
    [144, {"mouse": [380, 284]}],
    [145, {"mouse": [346, 273]}],
    [146, {"mouse": [312, 262]}],
    [147, {"mouse": [291, 255]}],
    [158, {"mouse": [291, 255], "mouse_down": ["left"]}],
    [159, {"mouse": [326, 255]}],
    [160, {"mouse": [361, 255]}],
    [161, {"mouse": [396, 255]}],
    [162, {"mouse": [431, 254]}],
    [163, {"mouse": [466, 253]}],
    [164, {"mouse": [491, 252]}],
    [173, {"mouse_up": ["left"]}],
    [208, {"mouse_up": ["left"]}],
    [209, {"mouse": [465, 275]}],
    [210, {"mouse": [439, 298]}],
    [211, {"mouse": [413, 321]}],
    [212, {"mouse": [387, 345]}],
    [213, {"mouse": [360, 368]}],
    [214, {"mouse": [345, 382]}],
    [228, {"mouse": [345, 382], "mouse_down": ["left"]}],
    [229, {"mouse": [381, 382]}],
    [230, {"mouse": [417, 382]}],
    [231, {"mouse": [435, 382]}],
    [243, {"mouse_up": ["left"]}],
    [277, {"mouse_up": ["left"]}],
    [278, {"mouse": [401, 371]}],
    [279, {"mouse": [367, 360]}],
    [280, {"mouse": [333, 349]}],
    [281, {"mouse": [299, 338]}],
    [282, {"mouse": [265, 327]}],
    [283, {"mouse": [231, 316]}],
    [284, {"mouse": [197, 305]}],
    [285, {"mouse": [164, 294]}],
    [286, {"mouse": [131, 282]}],
    [287, {"mouse": [98, 271]}],
    [288, {"mouse": [65, 259]}],
    [289, {"mouse": [32, 247]}],
    [290, {"mouse": [0, 236]}],
    [300, {"mouse": [0, 236], "mouse_down": ["left"]}],
    [301, {"mouse": [28, 258]}],
    [302, {"mouse": [56, 280]}],
    [303, {"mouse": [84, 302]}],
    [304, {"mouse": [112, 324]}],
    [305, {"mouse": [140, 346]}],
    [306, {"mouse": [168, 368]}],
    [307, {"mouse": [196, 390]}],
    [308, {"mouse": [224, 411]}],
    [309, {"mouse": [252, 433]}],
    [310, {"mouse": [280, 454]}],
    [311, {"mouse": [308, 476]}],
    [312, {"mouse": [322, 487]}],
    [315, {"mouse_up": ["left"]}],
    [346, {"mouse_up": ["left"]}],
    [347, {"mouse": [290, 472]}],
    [348, {"mouse": [258, 457]}],
    [349, {"mouse": [226, 442]}],
    [350, {"mouse": [194, 427]}],
    [351, {"mouse": [162, 412]}],
    [352, {"mouse": [130, 397]}],
    [353, {"mouse": [98, 381]}],
    [354, {"mouse": [76, 370]}],
    [364, {"mouse": [76, 370], "mouse_down": ["left"]}],
    [365, {"mouse": [106, 352]}],
    [366, {"mouse": [136, 334]}],
    [367, {"mouse": [166, 316]}],
    [368, {"mouse": [196, 298]}],
    [369, {"mouse": [226, 280]}],
    [370, {"mouse": [256, 262]}],
    [371, {"mouse": [286, 244]}],
    [372, {"mouse": [316, 226]}],
    [373, {"mouse": [346, 208]}],
    [374, {"mouse": [376, 190]}],
    [375, {"mouse": [406, 171]}],
    [376, {"mouse": [436, 152]}],
    [377, {"mouse": [438, 151]}],
    [379, {"mouse_up": ["left"]}],
    [415, {"mouse_up": ["left"]}],
    [416, {"mouse": [430, 185]}],
    [417, {"mouse": [421, 219]}],
    [418, {"mouse": [412, 253], "mouse_down": ["left"]}],
    [419, {"mouse": [437, 278]}],
    [420, {"mouse": [462, 303]}],
    [421, {"mouse": [487, 328]}],
    [422, {"mouse": [512, 353]}],
    [423, {"mouse": [537, 378]}],
    [424, {"mouse": [562, 403]}],
    [425, {"mouse": [587, 428]}],
    [426, {"mouse": [612, 452]}],
    [427, {"mouse": [637, 477]}],
    [428, {"mouse": [663, 501]}],
    [429, {"mouse": [672, 510]}],
    [433, {"mouse_up": ["left"]}],
    [484, {"mouse_up": ["left"]}],
    [485, {"mouse": [644, 489]}],
    [486, {"mouse": [616, 468]}],
    [487, {"mouse": [588, 447]}],
    [488, {"mouse": [560, 426]}],
    [489, {"mouse": [532, 405]}],
    [490, {"mouse": [504, 383]}],
    [491, {"mouse": [476, 361]}],
    [492, {"mouse": [448, 340]}],
    [493, {"mouse": [425, 322]}],
    [502, {"mouse": [425, 322], "mouse_down": ["left"]}],
    [503, {"mouse": [457, 338]}],
    [504, {"mouse": [489, 354]}],
    [505, {"mouse": [520, 370]}],
    [506, {"mouse": [551, 386]}],
    [507, {"mouse": [582, 402]}],
    [508, {"mouse": [613, 418]}],
    [509, {"mouse": [644, 434]}],
    [510, {"mouse": [675, 450]}],
    [511, {"mouse": [707, 466]}],
    [512, {"mouse": [738, 482]}],
    [513, {"mouse": [741, 484]}],
    [517, {"mouse_up": ["left"]}],
    [553, {"mouse_up": ["left"]}],
    [554, {"mouse": [708, 472]}],
    [555, {"mouse": [675, 460]}],
    [556, {"mouse": [642, 448]}],
    [557, {"mouse": [609, 436]}],
    [558, {"mouse": [576, 424]}],
    [559, {"mouse": [543, 411]}],
    [560, {"mouse": [510, 398]}],
    [561, {"mouse": [477, 386]}],
    [562, {"mouse": [444, 373]}],
    [563, {"mouse": [440, 371]}],
    [572, {"mouse": [440, 371], "mouse_down": ["left"]}],
    [573, {"mouse": [465, 395]}],
    [574, {"mouse": [490, 419]}],
    [575, {"mouse": [493, 422]}],
    [579, {"mouse": [529, 422]}],
    [580, {"mouse": [565, 422]}],
    [581, {"mouse": [601, 422]}],
    [582, {"mouse": [609, 422]}],
    [583, {"mouse": [616, 387]}],
    [584, {"mouse": [623, 352]}],
    [585, {"mouse": [630, 317]}],
    [586, {"mouse": [637, 282]}],
    [587, {"mouse": [644, 247]}],
    [588, {"mouse": [651, 212]}],
    [589, {"mouse": [659, 178]}],
    [590, {"mouse": [660, 176]}],
    [593, {"mouse_up": ["left"]}],
    [622, {"mouse_up": ["left"]}],
    [623, {"mouse": [635, 201]}],
    [624, {"mouse": [610, 226]}],
    [625, {"mouse": [585, 251]}],
    [626, {"mouse": [560, 276]}],
    [627, {"mouse": [535, 301]}],
    [628, {"mouse": [510, 326]}],
    [629, {"mouse": [485, 351]}],
    [630, {"mouse": [460, 376], "mouse_down": ["left"]}],
    [631, {"mouse": [425, 368]}],
    [632, {"mouse": [391, 360]}],
    [633, {"mouse": [357, 352]}],
    [634, {"mouse": [323, 344]}],
    [635, {"mouse": [314, 341]}],
    [637, {"mouse": [350, 341]}],
    [638, {"mouse": [386, 341]}],
    [639, {"mouse": [422, 341]}],
    [640, {"mouse": [430, 341]}],
    [641, {"mouse": [440, 375]}],
    [642, {"mouse": [450, 409]}],
    [643, {"mouse": [460, 443]}],
    [644, {"mouse": [471, 477]}],
    [645, {"mouse": [474, 485]}],
    [651, {"mouse_up": ["left"]}],
    [691, {"mouse_up": ["left"]}],
    [692, {"mouse": [442, 470]}],
    [693, {"mouse": [410, 455]}],
    [694, {"mouse": [378, 440]}],
    [695, {"mouse": [350, 426]}],
    [704, {"mouse": [350, 426], "mouse_down": ["left"]}],
    [705, {"mouse": [371, 454]}],
    [706, {"mouse": [392, 482]}],
    [707, {"mouse": [413, 510]}],
    [708, {"mouse": [430, 533]}],
    [711, {"mouse": [466, 533]}],
    [712, {"mouse": [502, 533]}],
    [713, {"mouse": [538, 533]}],
    [714, {"mouse": [546, 533]}],
    [715, {"mouse": [559, 500]}],
    [716, {"mouse": [572, 467]}],
    [717, {"mouse": [585, 434]}],
    [718, {"mouse": [598, 401]}],
    [719, {"mouse": [611, 368]}],
    [720, {"mouse": [624, 335]}],
]


def test_failed_waves_repeat_and_clears_survive_a_bomb_and_timeout():
    async def run():
        async with open_game(5) as game:
            for frame, stage, score in [(70, 1, 0), (139, 2, 1), (208, 3, 2), (277, 3, 2), (553, 4, 3), (691, 5, 4)]:
                state = await play(game, RECOVERY, frame)
                assert (state["gameplay"]["stage"], state["score"]) == (stage, score)
            won = await play(game, RECOVERY, END)
            assert won["done"] and won["frame"] == won["milestones"]["won"] == 721
            assert won["score"] == WIN and won["result"]["performance"] == 1
            partial = await play(game, [event for event in RECOVERY if event[0] < 231], END)
            assert partial["frame"] == END and partial["gameplay"]["bombs"] == 1 and partial["score"] == 2
            assert partial["result"]["performance"] == 0.03  # two waves cleared, by performance.js
            assert partial["milestones"]["won"] is None

    asyncio.run(run())


def test_bomb_retry_notice_only_after_a_failed_swipe():
    async def run():
        async with open_game(5) as game:
            await play(game, RECOVERY, 230)
            notice = (await full_frame(game))[89:122, 246:522]
            assert hashlib.sha256(notice.tobytes()).hexdigest() == "203c9a9b4fffbb072f3499825006b5ad1169ef909b63cb14d07143f0f5945726"
            events = [event for event in RECOVERY if event[0] < 512]
            await play(game, events, 553)
            normal = await full_frame(game)
            drag = [[579, 308], [578, 316], [577, 326], [576, 337], [575, 349]]
            events.extend([frame, {"mouse": point}] for frame, point in enumerate(drag, 512))
            state = await play(game, events, 553)
            assert state["gameplay"]["bombs"] == 2 and state["gameplay"]["stage"] == 4
            after_bomb = await full_frame(game)
            assert np.array_equal(after_bomb[89:122, 246:522], normal[89:122, 246:522])
    asyncio.run(run())


def test_bomb_on_the_same_segment_blocks_the_win_and_harvest_points_cannot_win():
    async def run():
        async with open_game(5) as game:
            state = await game.page.evaluate("""() => {
                const g = window.orchard.game;
                g.volley = {stage:5, hitBomb:false};
                g.sliced = 60;
                g.objects = [1, 2, 3, 4].map((kind, i) =>
                    ({kind, wave: 4, x: (300+i)*16, y: 300*16, vx: 0, vy: 0}));
                g.cut(280, 300, 310, 300);
                return window.realtimeEnv.state();
            }""")
            assert state["gameplay"]["bombs"] == 1 and state["gameplay"]["fruit"] == 63
            assert state["score"] == 0 and not state["done"]

    asyncio.run(run())


def test_one_swipe_through_the_pair_earns_a_bonus_that_two_swipes_do_not():
    async def run():
        async with open_game(5) as game:
            scores = await game.page.evaluate("""() => [false,true].map(lift => {
                const e=realtimeEnv; e.reset(5);
                e.step({mouse:[276,425],mouse_down:['left']});
                while(e.state().frame<22)e.step({});
                e.step({mouse:[490,425]});
                while(e.state().frame<60)e.step({});
                e.step({mouse:[418,339],mouse_up:['left']});
                e.step({mouse_down:['left']});
                while(e.state().frame<90)e.step({});
                e.step({mouse:[462,339]});e.step({});
                e.step(lift ? {mouse_up:['left']} : {});
                e.step(lift ? {mouse_down:['left']} : {});
                e.step({mouse:[595,339]}); e.step({});e.step({});
                return [e.state().gameplay.points, e.state().gameplay.stagesCleared];
            })""")
            assert scores == [[4, 2], [3, 1]]
    asyncio.run(run())


def test_the_blade_reaches_the_pointer_in_one_step_and_cuts_only_while_held():
    async def run():
        async with open_game(5) as game:
            path = await game.page.evaluate("""() => {
              const { game: g } = window.orchard, env = window.realtimeEnv, path = [];
              env.step({ mouse: [100, 400] });                          // the first pointer sample places the blade
              path.push(g.cursor.slice());
              env.step({ mouse: [700, 400] });                          // a far move lands immediately
              for (let i = 0; i < 20; i++) { path.push(g.cursor.slice()); env.step({}); }
              return path;
            }""")
            assert path == [[100, 400]] + [[700, 400]] * 20
            # Moving through the first fruit with the button up cuts nothing, and a press far away arrives disarmed.
            state = await play(game, [[20, {"mouse": [276, 425]}], [21, {"mouse": [490, 425]}],
                                      [40, {"mouse": [60, 425]}], [41, {"mouse": [730, 425], "mouse_down": ["left"]}]], 60)
            assert state["score"] == 0 and state["milestones"]["wave_one"] is None

    asyncio.run(run())


def test_the_oracle_reads_the_fruit_the_bombs_and_the_blade():
    solver = oracle()

    async def run():
        async with open_game(5) as game:
            for target in (25, 92, 160, 165):
                await game.page.evaluate("n => { while (window.realtimeEnv.state().frame < n) window.realtimeEnv.step({}); }", target)
                frame, truth = await full_frame(game), await objects(game)
                seen = solver.detect(frame)
                assert len(seen) == len(truth), (seen, truth)
                for kind, x, y in truth:
                    near = 2 if kind == solver.BOMB else 8  # a middle fruit is partly behind its bomb
                    assert any(s.kind == kind and abs(s.x - x) <= near and abs(s.y - y) <= near for s in seen), (kind, x, y, seen)
            frame, _ = await game.step(Action(mouse=(300, 500)))
            frame, _ = await game.step(Action(mouse=(330, 500)))
            assert solver.blade_at(frame, 330, 500) and not solver.blade_at(frame, 300, 500)

    asyncio.run(run())


def test_frames_rebuilt_from_changes_match_whole_frames():
    async def run():
        async with open_game(5) as game:
            actions = [Action(mouse=(276, 425), mouse_down={"left"})] + [Action()] * 20 + [Action(mouse=(485, 425))] + [Action()] * 6
            actions += [Action(mouse_up={"left"}), Action(mouse=(30, 90))] + [Action()] * 60
            for action in actions:
                rebuilt, _ = await game.step(action)
                assert np.array_equal(rebuilt, await full_frame(game))

    asyncio.run(run())
