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

# From games/sinking-floor/sinking-floor.js: the tile states and the board size.
GAME_SOLID, GAME_CRACK, GAME_FALLING, GAME_GONE, GAME_RISING = range(5)
N = 9


@asynccontextmanager
async def open_game(seed):
    """The game in step mode with its debug hook, window.sinking = {game, draw}, reset to a seed."""
    pw, browser = await launch_browser()
    try:
        game = await BrowserGame.open(browser, "sinking-floor")
        await game.page.goto((GAMES_DIR / "sinking-floor" / "index.html").as_uri() + "?mode=step&debug=1")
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
    return await game.page.evaluate("() => window.sinking.game.snapshot()")


async def run_until(game, condition: str, limit: int = 2000) -> dict:
    """Step with no input until a JS condition on r, the rules' state, holds."""
    return await game.page.evaluate(f"""() => {{
        let s = window.realtimeEnv.state();
        for (let i = 0; i < {limit} && !s.done; i++) {{
            const r = window.sinking.game.snapshot();
            if ({condition}) break;
            s = window.realtimeEnv.step({{}});
        }}
        return s;
    }}""")


def tap(key):
    return Action(keys_down={key}, keys_up={key})


def oracle():
    spec = importlib.util.spec_from_file_location("sinking_floor_oracle", GAMES_DIR / "sinking-floor" / "oracle" / "solver.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# With no input on seed 5, the first wave's first chase drops the miner at step 96, and each restart of the wave drops
# it again 132 steps later, 11 times in all, and the episode runs its 60 s. Frame 1440 is the end panel.
GOLDEN = {
    0: "e179a38ef0bcd703e66e55b505010be654585f0ae85ad62c668f4f8e3c227949",
    24: "3df0121c0686f4d938069a6d91d8ea4514b645cdff6b5ea3cd750e5148899a62",
    72: "adf3e6f87f9f87491f6be16ffa17395af845a17e77a157dae32b1fb57f011c88",
    360: "6cfa7e3976aeeb694b99a550480551db6449e2173bac8bdd51b70701ad15bd9a",
    1440: "18e6d54911cb1bb02d61912afeb365acc23dd31a57bd45ee522c471bdca63557",
}


def test_doing_nothing_on_seed_5_falls_again_and_again_and_scores_0_with_the_same_frames():
    async def run():
        async with open_game(5) as game:
            for target, expected in GOLDEN.items():
                state = await run_until(game, f"r.frame >= {target}")
                assert state["frame"] == target
                assert hashlib.sha256(await full_frame(game)).hexdigest() == expected
            r = await rules(game)
            assert state["done"] and state["frame"] == 1440 and r["falls"] == 11 and state["score"] == 0
            assert set(state["milestones"].values()) == {None}
            _, again = await game.step(tap("ArrowLeft"))
            assert again["frame"] == state["frame"] and again["changed"] is False

    asyncio.run(run())


def test_a_tap_moves_one_tile_a_held_key_keeps_walking_and_the_edge_blocks():
    async def run():
        async with open_game(5) as game:
            # A press and release in one step moves exactly one tile, in 4 frames.
            await game.step(tap("ArrowLeft"))
            for _ in range(6):
                await game.step(Action())
            p = (await rules(game))["player"]
            assert (p["r"], p["c"], p["move"]) == (4, 3, 0)
            # A held key keeps walking, one tile per 4 frames, until the edge stops it.
            await game.step(Action(keys_down={"ArrowUp"}))
            for _ in range(7):
                await game.step(Action())
            assert (await rules(game))["player"]["r"] == 2
            await game.page.evaluate("() => { for (let i = 0; i < 20; i++) window.realtimeEnv.step({}); }")
            p = (await rules(game))["player"]
            assert (p["r"], p["c"], p["move"]) == (0, 3, 0)
            await game.step(Action(keys_up={"ArrowUp"}))
            await game.step(tap("w"))
            assert (await rules(game))["player"]["r"] == 0

    asyncio.run(run())


def test_quick_taps_queue_and_run_in_order():
    async def run():
        async with open_game(5) as game:
            # Four taps in four consecutive steps, far faster than the 4-step moves, all run in order.
            seen = await game.page.evaluate("""() => {
                const env = window.realtimeEnv, g = window.sinking.game, seen = [[4, 4]];
                const taps = ["ArrowLeft", "ArrowUp", "a", "w"].map(k => ({ keys_down: [k], keys_up: [k] }));
                for (const action of taps.concat(Array(24).fill({}))) {
                    env.step(action);
                    const last = seen[seen.length - 1];
                    if (last[0] !== g.p.r || last[1] !== g.p.c) seen.push([g.p.r, g.p.c]);
                }
                return seen;
            }""")
            assert seen == [[4, 4], [4, 3], [3, 3], [3, 2], [2, 2]]

    asyncio.run(run())


def test_marked_stone_has_a_two_second_preview_then_a_one_second_crack():
    async def run():
        async with open_game(5) as game:
            await run_until(game, "r.frame >= 24")
            r = await rules(game)
            assert r["pending"][0]["at"] == 72 and any(r["marked"])
            assert set(r["state"]) == {GAME_SOLID}
            await run_until(game, "r.frame >= 71")
            assert set((await rules(game))["state"]) == {GAME_SOLID}
            await run_until(game, "r.frame >= 72")
            r = await rules(game)
            cracked = [i for i, value in enumerate(r["state"]) if value == GAME_CRACK]
            assert cracked and all(r["timer"][i] == 24 for i in cracked)
            await run_until(game, "r.frame >= 95")
            r = await rules(game)
            assert all(r["state"][i] == GAME_CRACK and r["timer"][i] == 1 for i in cracked)
            await run_until(game, "r.frame >= 96")
            r = await rules(game)
            assert all(r["state"][i] == GAME_FALLING for i in cracked)

    asyncio.run(run())


def test_a_fall_never_ends_the_game_and_respawns_on_solid_stone_then_a_hole_is_another_fall():
    async def run():
        async with open_game(5) as game:
            state = await run_until(game, "r.dead > 0")
            r = await rules(game)
            assert r["falls"] == 1 and not state["done"]
            hole = (r["player"]["r"], r["player"]["c"])
            await run_until(game, "r.dead === 0")
            r = await rules(game)
            p = r["player"]
            assert r["state"][p["r"] * N + p["c"]] == GAME_SOLID and r["falls"] == 1
            # Walk into the hole left by the first fall: it is still lava, so it is a second fall.
            assert r["state"][hole[0] * N + hole[1]] == GAME_GONE
            keys = ["ArrowDown" if hole[0] > p["r"] else "ArrowUp"] * abs(hole[0] - p["r"])
            keys += ["ArrowRight" if hole[1] > p["c"] else "ArrowLeft"] * abs(hole[1] - p["c"])
            for key in keys:
                await game.step(tap(key))
                await game.page.evaluate("() => { for (let i = 0; i < 4; i++) window.realtimeEnv.step({}); }")
            r = await rules(game)
            assert r["falls"] == 2 and r["dead"] > 0

    asyncio.run(run())


def test_every_pattern_leaves_a_reachable_safe_tile():
    """Whenever tiles crack, a miner that stands still, wanders or hugs a corner can still walk to an uncracked tile,
    over tiles that have not fallen, 8 frames before the crack falls: checked by a search of its own."""
    async def run():
        async with open_game(5) as game:
            return await game.page.evaluate("""() => {
              const Floor = window.sinking.game.constructor, N = 9, MOVE = 4, WARN = 24;
              const [SOLID, CRACK, FALLING, GONE, RISING] = [0, 1, 2, 3, 4];
              const KEYS = ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"];
              const tap = k => ({ keys_down: [k], keys_up: [k] });
              const escapes = (before, after) => {
                const p = before.player, st = after.state, budget = WARN - 8 - p.move;
                const spent = new Map([[p.r * N + p.c, 0]]), queue = [p.r * N + p.c];
                for (const i of queue) {
                  if (st[i] === SOLID || st[i] === RISING) return true;
                  const t = spent.get(i) + MOVE;
                  if (t > budget) continue;
                  for (const [dr, dc] of [[-1, 0], [1, 0], [0, -1], [0, 1]]) {
                    const r = Math.floor(i / N) + dr, c = i % N + dc, j = r * N + c;
                    if (r < 0 || r >= N || c < 0 || c >= N || spent.has(j) || st[j] === FALLING || st[j] === GONE) continue;
                    spent.set(j, t); queue.push(j);
                  }
                }
                return false;
              };
              const out = { patterns: 0, ownTile: 0, violations: [] };
              for (let seed = 1; seed <= 60; seed++) {
                const g = new Floor(), policy = seed % 3;
                let a = seed * 2654435761 >>> 0;
                const rnd = () => (a = (Math.imul(a, 1664525) + 1013904223) >>> 0) / 4294967296;
                g.reset(seed);
                while (!g.done) {
                  const before = g.snapshot();
                  g.step(policy === 0 ? {} : policy === 1 ? (rnd() < 0.2 ? tap(KEYS[Math.floor(rnd() * 4)]) : {})
                                                          : (rnd() < 0.3 ? tap(KEYS[2 * Math.floor(rnd() * 2)]) : {}));
                  const after = g.snapshot(), pi = before.player.r * N + before.player.c;
                  if (!after.state.some((s, i) => s === CRACK && after.timer[i] === WARN)) continue;
                  if (before.dead || after.state[pi] === FALLING || after.state[pi] === GONE) continue;
                  out.patterns++;
                  if (after.state[pi] === CRACK) out.ownTile++;
                  if (!escapes(before, after)) out.violations.push([seed, after.frame]);
                }
              }
              return out;
            }""")

    result = asyncio.run(run())
    assert result["violations"] == []
    # The check is not vacuous: many patterns crack the miner's own tile.
    assert result["patterns"] > 250 and result["ownTile"] > 80, result


# A player that sees the board LAG frames late, every EVERY frames or, with EVERY 0, whenever its last move has shown,
# leaves its tile as soon as it is marked or cracked by the shortest way to the nearest solid, unmarked tile, around
# cracked tiles where it can. It returns each seed's waves survived.
CAREFUL = """([LAG, EVERY, SEEDS]) => {
              const Floor = window.sinking.game.constructor, N = 9, SOLID = 0, FALLING = 2, GONE = 3, RISING = 4;
              const DIRS = [["ArrowUp", -1, 0], ["ArrowDown", 1, 0], ["ArrowLeft", 0, -1], ["ArrowRight", 0, 1]];
              const search = (v, avoidCracks) => {
                const here = v.player.r * N + v.player.c, bad = i => v.state[i] !== SOLID || v.marked[i];
                const prev = new Array(N * N).fill(-2), depth = new Array(N * N).fill(0), queue = [here];
                prev[here] = -1;
                let best = -1, bestKey = -1e9;
                for (const i of queue) {
                  const r = Math.floor(i / N), c = i % N;
                  if (!bad(i)) {
                    let open = 0;
                    for (const [, dr, dc] of DIRS) {
                      const rr = r + dr, cc = c + dc;
                      if (rr >= 0 && rr < N && cc >= 0 && cc < N && !bad(rr * N + cc)) open++;
                    }
                    const key = -depth[i] * 10 + open * 3 - (Math.abs(r - 4) + Math.abs(c - 4));
                    if (key > bestKey) { bestKey = key; best = i; }
                    if (depth[i] > 3) break;
                  }
                  for (const [, dr, dc] of DIRS) {
                    const rr = r + dr, cc = c + dc, j = rr * N + cc;
                    if (rr < 0 || rr >= N || cc < 0 || cc >= N || prev[j] !== -2) continue;
                    const s = v.state[j];
                    if (s === FALLING || s === GONE || (avoidCracks && s !== SOLID && s !== RISING)) continue;
                    prev[j] = i; depth[j] = depth[i] + 1; queue.push(j);
                  }
                }
                if (best < 0) return null;
                let j = best;
                while (prev[j] !== here) j = prev[j];
                const dr = Math.floor(j / N) - v.player.r, dc = j % N - v.player.c;
                return DIRS.find(([, a, b]) => a === dr && b === dc)[0];
              };
              const decide = v => {
                if (v.dead || v.player.move > 0) return null;
                const here = v.player.r * N + v.player.c;
                if (v.state[here] === SOLID && !v.marked[here]) return null;
                return search(v, true) ?? search(v, false);
              };
              const out = [];
              for (let seed = 1; seed <= SEEDS; seed++) {
                const g = new Floor(), seen = [];
                let last = -1000;
                g.reset(seed);
                while (!g.done) {
                  seen.push(g.snapshot());
                  let key = null;
                  if (seen.length > LAG && (EVERY ? g.frame % EVERY === 0 : g.frame - last > LAG + 4)) key = decide(seen[seen.length - 1 - LAG]);
                  if (key) last = g.frame;
                  g.step(key ? { keys_down: [key], keys_up: [key] } : {});
                }
                out.push({ waves: g.wave, performance: RealtimeResult.performance({ score: g.score, frames: g.frame, milestones: { ...g.milestones } }) });
              }
              return out;
            }"""


def careful_player(lag, every, seeds):
    async def run():
        async with open_game(5) as game:
            return await game.page.evaluate(CAREFUL, [lag, every, seeds])
    return asyncio.run(run())


def test_a_player_who_reacts_a_quarter_second_late_survives_every_wave():
    """No position leaves a careful person with no way out: a player that sees the board 6 frames (250 ms) late and
    waits after each press to see the move survives all five waves on every one of seeds 1 to 200."""
    played = careful_player(6, 0, 200)
    assert [p["waves"] for p in played] == [5] * 200, played


def test_a_player_that_answers_in_4_5_s_survives_few_waves():
    """A player that looks every 4.5 s, the time a model takes to answer, and whose move arrives 4.5 s after its look,
    is too late for the chases that mark its own tile."""
    played = careful_player(108, 108, 200)
    assert sum(p["performance"] for p in played) / len(played) <= 0.06, played


def test_the_score_is_the_waves_survived_and_a_fall_restarts_the_wave():
    """Kept on solid stone, the miner survives each wave once its last pattern's tiles have fallen, and the game ends
    with the fifth. A fall part way through a wave starts it again from its first pattern."""
    async def run():
        async with open_game(5) as game:
            return await game.page.evaluate("""() => {
              const g = window.sinking.game, ends = [];
              g.reset(5);
              let wave = 0;
              while (!g.done) {
                g.state = g.state.map(() => 0); g.timer = g.timer.map(() => 0);
                g.step({});
                if (g.wave > wave) { wave = g.wave; ends.push(g.frame); }
              }
              const clean = { ends, milestones: { ...g.milestones }, score: g.score, frame: g.frame };
              g.reset(5);
              while (g.next < 3) { g.state = g.state.map(() => 0); g.timer = g.timer.map(() => 0); g.step({}); }
              g.state[g.p.r * 9 + g.p.c] = 3; g.timer[g.p.r * 9 + g.p.c] = 100;
              g.step({});
              const performance = [0, 1, 2, 3, 4, 5].map(score => RealtimeResult.performance({ score, frames: 0, milestones: {} }));
              return { clean, restart: { wave: g.wave, next: g.next, falls: g.falls, pending: g.pending.length }, performance };
            }""")

    out = asyncio.run(run())
    clean = out["clean"]
    # Four patterns 36 frames apart, the last falling 80 frames after it is marked, then a pause of 24 frames.
    assert clean["ends"] == [212, 424, 636, 848, 1060] and clean["frame"] == 1060 and clean["score"] == 5
    assert clean["milestones"] == {"moved": None, "dodged": None, "wave_1": 212, "wave_3": 636, "all_waves": 1060}
    assert out["restart"] == {"wave": 0, "next": 0, "falls": 1, "pending": 0}
    assert out["performance"] == [0, 0.02, 0.03, 0.1, 0.3, 1]  # by the waves survived, by performance.js


def test_milestones_follow_a_move_and_a_dodge():
    async def run():
        async with open_game(5) as game:
            # The first pattern, marked at frame 24, is a chase of the miner's tile: stepping off it is a move and a dodge.
            await run_until(game, "r.frame >= 30")
            _, state = await game.step(tap("ArrowLeft"))
            assert state["milestones"]["moved"] == state["milestones"]["dodged"] == 31
            # Another step from unmarked stone is a move only, and moved keeps its first frame.
            _, state = await game.step(tap("ArrowUp"))
            assert state["milestones"]["moved"] == 31

    asyncio.run(run())


def test_marks_always_leave_an_unmarked_tile_within_reach():
    """What is marked is what cracks: whenever a pattern is marked, a tile no pattern marks can be walked to, over tiles
    that have not fallen, well before the marks crack, so the board never shows a trap that is not one."""
    async def run():
        async with open_game(5) as game:
            return await game.page.evaluate("""() => {
              const Floor = window.sinking.game.constructor, N = 9, MOVE = 4;
              const KEYS = ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"];
              let checked = 0;
              const bad = [];
              for (let seed = 1; seed <= 60; seed++) {
                const g = new Floor();
                let a = seed * 2654435761 >>> 0;
                const rnd = () => (a = (Math.imul(a, 1664525) + 1013904223) >>> 0) / 4294967296;
                g.reset(seed);
                while (!g.done) {
                  const before = g.next;
                  const k = KEYS[Math.floor(rnd() * 4)];
                  g.step(rnd() < 0.2 ? { keys_down: [k], keys_up: [k] } : {});
                  if (g.next === before || g.next === 0 || g.dead) continue;
                  checked++;
                  const s = g.snapshot(), p = s.player, budget = 40 - p.move;
                  const spent = new Map([[p.r * N + p.c, 0]]), queue = [p.r * N + p.c];
                  let ok = false;
                  for (const i of queue) {
                    if ((s.state[i] === 0 || s.state[i] === 4) && !s.marked[i]) { ok = true; break; }
                    const t = spent.get(i) + MOVE;
                    if (t > budget) continue;
                    for (const [dr, dc] of [[-1, 0], [1, 0], [0, -1], [0, 1]]) {
                      const r = Math.floor(i / N) + dr, c = i % N + dc, j = r * N + c;
                      if (r < 0 || r >= N || c < 0 || c >= N || spent.has(j) || s.state[j] === 2 || s.state[j] === 3) continue;
                      spent.set(j, t); queue.push(j);
                    }
                  }
                  if (!ok) bad.push([seed, g.frame]);
                }
              }
              return { checked, bad };
            }""")

    out = asyncio.run(run())
    assert out["bad"] == [] and out["checked"] > 500, out


def test_the_oracle_reads_the_tiles_and_the_miner():
    solver = oracle()
    expected = {GAME_SOLID: {solver.SOLID}, GAME_CRACK: {solver.CRACK}, GAME_FALLING: {solver.HOLE},
                GAME_GONE: {solver.HOLE}, GAME_RISING: {solver.HOLE, solver.SOLID}}

    async def run():
        async with open_game(3) as game:
            seen = set()
            moves = {40: "ArrowLeft", 50: "ArrowUp", 120: "ArrowRight", 200: "ArrowDown", 300: "ArrowLeft"}
            for n in range(0, 460, 10):
                await game.page.evaluate("""([n, key]) => {
                  const env = window.realtimeEnv;
                  while (env.state().frame < n && !env.state().done) env.step({});
                  if (key) env.step({ keys_down: [key], keys_up: [key] });
                }""", [n, moves.get(n)])
                r = await rules(game)
                frame = await full_frame(game)
                s = solver.read(frame)
                for i, st in enumerate(r["state"]):
                    want = {solver.MARKED} if st == GAME_SOLID and r["marked"][i] else expected[st]
                    assert s["grid"][i // N, i % N] in want, (r["frame"], i, st)
                    seen.add(int(s["grid"][i // N, i % N]))
                # The miner: none while it falls, its tile when it stands, and either end of a move while it walks.
                p = r["player"]
                if r["dead"]:
                    assert s["player"] is None
                elif p["move"] == 0:
                    assert s["player"] == (p["r"], p["c"], True), (r["frame"], p, s["player"])
                else:
                    assert s["player"][:2] in {(p["r"], p["c"]), (p["fr"], p["fc"])}, (r["frame"], p, s["player"])
                if r["done"]:
                    break
            return seen

    # Every kind of tile showed up on the way.
    assert asyncio.run(run()) == {solver.SOLID, solver.CRACK, solver.HOLE, solver.MARKED}


def test_frames_rebuilt_from_changes_match_whole_frames():
    async def run():
        async with open_game(3) as game:
            for action in [tap("ArrowRight"), Action(keys_down={"ArrowDown"}), Action(), Action(keys_up={"ArrowDown"})] + [Action()] * 40:
                rebuilt, _ = await game.step(action)
                assert np.array_equal(rebuilt, await full_frame(game))

    asyncio.run(run())
