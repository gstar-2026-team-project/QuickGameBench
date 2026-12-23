"""Checks every game in games/ against the rules in REQUIREMENTS.md that a test can check.

The games are stepped directly through window.realtimeEnv, as fast as the browser allows, not on the clock.
Each game's own tests, beside it, check what is particular to that game.
"""

import asyncio
import functools
import hashlib
import importlib.util
import json
import re
import subprocess

import pytest

from framework import Action
from framework.browser import GAMES_DIR, BrowserGame, game_names, launch_browser

GAMES = game_names()
A_MINUTE = 60 * 24  # frames: no game lasts longer
MAX_BRIEF_LINES, MAX_BRIEF_LINE_WORDS = 3, 10  # limits, not targets: the shorter the better (REQUIREMENTS.md), counted in words
# Briefs written before the limit was 3 lines, when it was 5, kept word for word until their game next changes, by the start of
# each brief's SHA-256: a brief changed in any way meets the 3-line limit.
OLDER_BRIEFS, OLDER_MAX_BRIEF_LINES = {
    "clear-two": "2bdd40be7803",
    "tide-turn": "4a013d1c990b",
}, 5
READY_MS = 200  # from the start of loading a game's page until it is ready, with its first reset: all it prepares before it starts
STEP_MS = 10     # one step, the first included: about a quarter of the 41.7 ms a frame has


def _info(game: str) -> dict:
    return json.loads((GAMES_DIR / game / "game.json").read_text())


RESULT_FIELDS = {"score", "performance", "frames", "milestones"}


def _check_result(state: dict) -> dict:
    """The result the game published with its final state: every field, matching the state, no reward, and a
    performance from 0.0 to 1.0. `again` is the game's performance function applied to the rest of the result once more,
    in the page, which must give the same performance, from the result's own fields alone."""
    result = state["result"]
    assert RESULT_FIELDS <= set(result) <= RESULT_FIELDS | {"latency", "gameplay"}, result
    assert result["score"] == state["score"] and result["frames"] == state["frame"] and result["milestones"] == state["milestones"]
    for key in ("latency", "gameplay"):
        assert result.get(key) == state.get(key), key
    assert state["again"] == result["performance"]
    assert 0 <= result["performance"] <= 1
    return result


def _refusal(meta: dict) -> str | None:
    """Why the logging endpoint, deploy/recordings/rules.js, would refuse a person's game with this meta, or None."""
    script = ('import { checked } from "./deploy/recordings/rules.js"; let s = "";'
              'process.stdin.on("data", d => s += d).on("end", () => console.log(JSON.stringify(checked(JSON.parse(s)).reason ?? null)));')
    game = {"meta": {"solver": {"name": "human"}, **meta}, "actions": [], "frames": []}
    answer = subprocess.run(["node", "--input-type=module", "-e", script], input=json.dumps(game), capture_output=True, text=True,
                            cwd=GAMES_DIR.parent, check=True)
    return json.loads(answer.stdout)


async def _evaluate(game: str, script: str, arg=None):
    """Open the game in step mode and run a script on its page."""
    pw, browser = await launch_browser()
    try:
        page = await browser.new_page()
        await page.goto((GAMES_DIR / game / "index.html").as_uri() + "?mode=step")
        await page.wait_for_function("() => window.realtimeEnv !== undefined")
        return await page.evaluate(script, arg)
    finally:
        await browser.close()
        await pw.stop()


def test_the_pages_that_count_the_games_count_every_one():
    """The homepage and the exam say how many games there are in their own text, so nothing moves as they load: a game
    added or taken away changes the number there too."""
    root = GAMES_DIR.parent
    assert f"We have {len(GAMES)} games in this benchmark." in (root / "index.html").read_text()
    assert f"You will play the {len(GAMES)} games in sequence." in (root / "exam" / "index.html").read_text()


def test_the_list_of_games_matches_the_folders():
    """GitHub Pages has no server to ask, so the player lists the games from games/index.json."""
    assert json.loads((GAMES_DIR / "index.json").read_text())["games"] == GAMES


@pytest.mark.parametrize("game", GAMES)
def test_the_page_loads_its_performance_function_right_after_the_shared_result(game):
    """performance.js sets RealtimeResult.performance, so it comes after ../result.js and before the game's own script,
    and opens with a comment that says in words how it works out the performance, for the game's Harbor task page."""
    page = (GAMES_DIR / game / "index.html").read_text()
    scripts = [src.split("?")[0] for src in re.findall(r'<script src="([^"]+)"></script>', page)]
    assert scripts[scripts.index("../result.js") + 1] == "performance.js", scripts
    first = (GAMES_DIR / game / "performance.js").read_text().splitlines()[0]
    assert first.startswith("// ") and len(first) > 10, first


@pytest.mark.parametrize("game", GAMES)
def test_the_list_of_games_has_a_thumbnail_of_it(game):
    """games/thumbnails.py makes it, a WebP image of a frame from the middle of the oracle's game."""
    data = (GAMES_DIR / game / "thumbnail.webp").read_bytes()
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"


@pytest.mark.parametrize("game", GAMES)
def test_the_brief_is_short_and_so_is_each_line(game):
    """The brief is the objective and the key controls, one idea per line: a few lines of a few words each."""
    brief = _info(game).get("brief")
    assert isinstance(brief, str) and brief.strip(), "every game has a brief"
    lines = brief.split("\n")
    assert all(line.strip() for line in lines), "no blank lines"
    older = OLDER_BRIEFS.get(game) == hashlib.sha256(brief.encode()).hexdigest()[:12]
    most = OLDER_MAX_BRIEF_LINES if older else MAX_BRIEF_LINES
    assert len(lines) <= most, f"at most {most} lines, not {len(lines)}"
    for line in lines:
        assert len(line.split()) <= MAX_BRIEF_LINE_WORDS, f"at most {MAX_BRIEF_LINE_WORDS} words a line: {line!r}"


@pytest.mark.parametrize("game", GAMES)
def test_the_game_describes_itself(game):
    info = _info(game)
    for field in ("title", "description_not_for_agent_use", "controls_not_for_agent_use", "score_not_for_agent_use"):
        assert isinstance(info.get(field), str) and info[field], field
    assert isinstance(info.get("brief", ""), str)
    assert "reward" not in info, "a game defines no reward: the trainer alone defines one, from the result's milestones, latency and gameplay"
    assert "performance" not in info, "the game's performance.js works out its performance, and game.json has none"
    assert isinstance(info.get("seed", 0), int)
    milestones = info["milestones"]
    assert isinstance(milestones, list) and len(milestones) >= 2, "milestones, from easiest to the goal"
    for m in milestones:
        assert set(m) == {"id", "description"} and m["id"] and isinstance(m["description"], str) and m["description"]
    assert len({m["id"] for m in milestones}) == len(milestones)
    tags = info["tags"]
    assert set(tags) == {"needs_keyboard", "needs_mouse", "plays_on_phone"} and all(isinstance(v, bool) for v in tags.values()), tags
    assert not (tags["needs_keyboard"] and tags["plays_on_phone"]), "the player has no on-screen keys, so a game that needs the keyboard does not play on a phone"


@pytest.mark.browser
@pytest.mark.parametrize("game", GAMES)
def test_the_same_seed_gives_the_same_frames(game):
    # Every few frames, a checksum of the whole frame, for the same mixed input, played twice.
    script = """seed => {
      const env = window.realtimeEnv;
      const actions = [{}, { mouse: [300, 300], mouse_down: ["left"] }, { mouse: [420, 360], mouse_up: ["left"] },
                       { keys_down: [" "], keys_up: [" "] }, { keys_down: ["ArrowLeft"], keys_up: ["ArrowLeft"] }];
      const checksum = text => { let h = 2166136261; for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619); return h >>> 0; };
      const play = () => {
        env.reset(seed);
        const sums = [checksum(env.frameRGB())];
        for (let i = 0; i < 120; i++) {
          env.step(actions[i % actions.length]);
          if (i % 10 === 9) sums.push(checksum(env.frameRGB()));
        }
        return sums;
      };
      return [play(), play()];
    }"""
    first, second = asyncio.run(_evaluate(game, script, 7))
    assert first == second
    assert len(set(first)) > 1  # the picture changes as the game goes on


@pytest.mark.browser
@pytest.mark.parametrize("game", GAMES)
def test_a_player_who_never_acts_finishes_within_a_minute_with_no_performance(game):
    info = _info(game)
    script = """([seeds, limit]) => seeds.map(seed => {
      const env = window.realtimeEnv;
      let state = env.reset(seed);
      const hasMessage = "message" in state, atReset = state.milestones;
      let resultBeforeDone = "result" in state;
      while (!state.done && state.frame <= limit) {
        state = env.step({});
        if (!state.done && "result" in state) resultBeforeDone = true;
      }
      const later = [env.step({}), env.step({ keys_down: [" "], mouse: [384, 384], mouse_down: ["left"] })].map(s => s.result);
      const { performance, ...rest } = state.result || {};
      return { hasMessage, atReset, resultBeforeDone, later, ...state, again: RealtimeResult.performance(rest) };
    })"""
    seeds = sorted({info.get("seed", 0), 1, 2})
    ids = [m["id"] for m in info["milestones"]]
    for state in asyncio.run(_evaluate(game, script, [seeds, A_MINUTE])):
        assert not state["hasMessage"], "the game sends no text of its own: every player gets its brief"
        assert list(state["atReset"]) == ids and all(f is None for f in state["atReset"].values()), "no milestone at reset"
        assert list(state["milestones"]) == ids
        assert all(state["milestones"][i] is None for i in ids[1:]), "doing nothing reaches none but perhaps the first milestone"
        assert all(entry["frames"] is None for entry in state.get("latency", [])), "doing nothing hits no note"
        assert state["done"] and state["frame"] <= A_MINUTE
        assert not state["resultBeforeDone"], "no result before the episode is done"
        result = _check_result(state)
        assert result["performance"] == 0.0
        assert state["later"] == [result, result], "the result stays the same on later steps"


# Notes, in the page, when the game is ready: the moment it defines realtimeEnv, in ms from the start of loading the page.
_READY_AT = """(() => {
  let env;
  Object.defineProperty(window, "realtimeEnv", { configurable: true, get: () => env, set: value => { env = value; window.readyAt = performance.now(); } });
})()"""

# Times every reset and step inside the page, so the framework's own work, such as reading the pixels out, is not counted.
_TIME_STEPS = """() => {
  const env = window.realtimeEnv, { reset, step } = env;
  const timed = (f, times) => function (...args) { const t = performance.now(); const s = f.apply(this, args); times.push(performance.now() - t); return s; };
  window.timings = { resets: [], steps: [] };
  env.reset = timed(reset, window.timings.resets);
  env.step = timed(step, window.timings.steps);
}"""


@functools.cache
def _oracle_games(game: str) -> list[dict]:
    """The oracle's own decisions, sped up, on the game's seed and seeds 1 and 2: each frame goes to it as soon as the
    game draws it, with no clock. For each game, its final state, `ready`, the milliseconds from the start of loading the
    page until the game was ready, and `resets` and `steps`, the milliseconds each took, all timed in the page."""
    path = GAMES_DIR / game / "oracle" / "solver.py"
    assert path.exists(), "every game has an oracle"
    spec = importlib.util.spec_from_file_location(f"{game}_oracle", path)
    oracle_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(oracle_module)

    async def speedrun(seeds):
        pw, browser = await launch_browser()
        new_context = browser.new_context

        async def noting_when_ready(**options):  # each game's page, which BrowserGame.open makes, notes when it is ready
            context = await new_context(**options)
            await context.add_init_script(_READY_AT)
            return context

        browser.new_context = noting_when_ready
        try:
            games = []
            for seed in seeds:
                played = await BrowserGame.open(browser, game)
                await played.page.evaluate(_TIME_STEPS)
                frame, state = await played.reset(seed)
                oracle, index = oracle_module.Oracle(), 0
                while not state["done"]:
                    frame, state = await played.step(oracle.act(index, frame) or Action())
                    index += 1
                timings = await played.page.evaluate("() => ({ ready: window.readyAt, ...window.timings })")
                rest = {k: v for k, v in state["result"].items() if k != "performance"}
                again = await played.page.evaluate("rest => RealtimeResult.performance(rest)", rest)
                await played.close()
                games.append({"state": {**state, "again": again}, **timings})
            return games
        finally:
            await browser.close()
            await pw.stop()

    return asyncio.run(speedrun(sorted({_info(game).get("seed", 0), 1, 2})))


@pytest.mark.browser
@pytest.mark.parametrize("game", GAMES)
def test_the_oracle_reaches_a_performance_of_1_and_every_milestone(game):
    info = _info(game)
    ids = [m["id"] for m in info["milestones"]]
    for played in _oracle_games(game):
        state = played["state"]
        result = _check_result(state)
        assert result["performance"] == 1.0
        # Every milestone, and the goal, the last, no earlier than any other.
        frames = [state["milestones"][i] for i in ids]
        assert None not in frames and frames[-1] == max(frames), state["milestones"]
        for entry in state.get("latency", []):
            assert entry["hit"] is not None and entry["frames"] == entry["hit"] - entry["appeared"] >= 0, entry
            assert entry.get("completed", entry["hit"]) is not None


@pytest.mark.browser
@pytest.mark.parametrize("game", GAMES)
def test_the_game_is_ready_within_200_ms_and_every_step_takes_at_most_10_ms(game):
    """A game prepares everything before it starts, so play never waits on it: from the start of loading its page
    until it is ready, and its first reset, take at most 200 ms, and every step of the oracle's games after that, the
    first included, at most 10 ms, all timed in the page."""
    for played in _oracle_games(game):
        ready = played["ready"] + played["resets"][0]
        assert ready <= READY_MS, f"ready after {ready:.0f} ms"
        steps = played["steps"]
        slowest = max(range(len(steps)), key=steps.__getitem__)
        assert steps[slowest] <= STEP_MS, f"step {slowest} took {steps[slowest]:.1f} ms"
