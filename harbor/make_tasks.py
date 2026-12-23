"""Write one Harbor task per game, into tasks/<game>/, with the game's seed fixed.

    uv run python harbor/make_tasks.py                 # every game, with its own seed
    uv run python harbor/make_tasks.py clear-two --seed 3

Each task runs two containers: `game`, our server with the one game and a fixed seed, and
`main`, where the solver runs and reaches the game only at http://game:8000.
Grading runs in a third container of its own, after `main` has stopped: Harbor copies the game's
recordings out of `game`, which the solver cannot write to, and tests/verify.py scores them.
A game with an oracle, a rule-based solver in games/<game>/oracle/, gets it as the task's
solution: `harbor run -a oracle` plays it.
"""

import argparse
import json
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TEMPLATES = HERE / "templates"
REPO = "https://github.com/gstar-2026-team-project/realtime-framework"
LEADERBOARD = "https://hub.harborframework.com/datasets/gstar-2026-team-project/realtime-games?tab=leaderboard"
SITE = "https://quickgamebench.com/"
IGNORE = shutil.ignore_patterns("__pycache__", "test_*.py", "*.md", "playtest-*.json", "thumbnail.webp", "oracle")  # no tests, docs or thumbnail, and the oracle only in solution/

SOLVE = """\
#!/bin/bash
# The oracle: our rule-based solver for {game}, playing through the interface like any solver.
cd /solution && python -m oracle.solver http://game:8000 {game}
"""

INSTRUCTION = """\
Play the game `{game}`, served at http://game:8000.

The game runs at 24 frames per second whether or not you act.
You receive every frame as raw RGB pixels and send only cursor, key and mouse button actions, from Python, with the client in `/app/framework`, which is on the Python path:

```python
from framework.action import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

with RemoteSession("http://game:8000", SolverConfig(name="my-solver"), EnvironmentConfig(game="{game}")) as session:
    print(session.brief)  # the game's brief, the same text a person reads
    seen = -1
    while not session.done:
        seen = session.wait_for_frame(seen)  # blocks until a newer frame, and returns its index
        frame = session.latest_frame()  # 768x768x3 RGB pixels, as a numpy array
        session.act(Action())  # this frame's input, such as Action(mouse=(x, y), mouse_down={{"left"}}, keys_down={{"ArrowLeft"}})
```

Connecting starts a game, which ends on its own.
You get the brief and the frames, and never a score.
The performance, from 0.0 to 1.0, is worked out after the game from the first game you start, so a test connection uses up your game.
Harbor reports the performance as the reward.
The docstrings in `/app/framework/client.py` and `/app/framework/action.py` describe the rest.
"""

TASK_README = """\
# {game}

{what}
A solver plays it in real time, through the same interface as every other solver: frames in, keyboard and mouse out.

| | |
|---|---|
| Input | {controls} |
| Frames | 768×768 RGB at 24 fps, whether or not the solver acts |
| Seed | {seed}, fixed by the task |
| Raw score | {score} |
| Performance | {performance} |

Only the first game a solver starts counts, and an unfinished game earns 0.0.

## How it runs

- The game runs in its own container, `game`, which serves only the interface at `http://game:8000`, so a solver cannot read the game's source.
- The solver runs in `main`, Harbor's agent container, and reaches the game only at that address.
- After the solver stops, Harbor copies the game's recording into a separate verifier container, which reads the performance the game worked out from its result, with its own `performance.js`.
  Harbor reports the performance as the trial's reward.
  The recording is kept in the trial's `verifier/recording/`.

```sh
harbor run -t gstar-2026-team-project/{game} -a oracle
```

The oracle is the game's scripted solver, which reads the frames and reaches a performance of 1.0.

## More

- Results: the [`realtime-games` leaderboard]({leaderboard}).
- Source, solvers and how to write one: [{repo_name}]({repo}).
"""

# The dataset's README: what the games are and how to run them, with no list of them, as each task's own page describes its game.
DATASET_README = """\
# gstar-2026-team-project/realtime-games

QuickGameBench: short realtime browser games.
Each game is a task that ends within a minute, scored from 0 to 1, with 1 for reaching its goal.
A solver sees only the frames, 768×768 at 24 fps, and sends only keyboard and mouse actions, while the game keeps running.
Each task fixes the seed, and only the first game a solver starts counts.

```sh
harbor run -d gstar-2026-team-project/realtime-games -a <agent> -m <model>
```

The oracle, `-a oracle`, reaches every game's goal.
The [leaderboard]({leaderboard}) ranks each solver and model by its mean performance over the tasks, which Harbor calls the reward, with its cost at API prices.
The games to play in a browser, people's scores and the paper are at [quickgamebench.com]({site}).
"""

COMPOSE = """\
services:
  game:
    build: game
    command: ["python", "-m", "framework.server", "--host", "0.0.0.0", "--port", "8000", "--seed", "{seed}", "--engine-only", "--recordings", "/recordings"]
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/games')"]
      interval: 2s
      timeout: 5s
      retries: 60
  main:
    depends_on:
      game:
        condition: service_healthy
"""

TASK_TOML = """\
schema_version = "1.4"
# The game server's recordings, copied out of the `game` container for the verifier.
artifacts = [{{ source = "/recordings", service = "game" }}]

[task]
name = "gstar-2026-team-project/{name}"
description = "Play {game} with seed {seed} through the realtime interface: frames in, key and mouse actions out."
keywords = ["realtime", "game", "{game}"]

[metadata]
game = "{game}"
seed = {seed}

[agent]
timeout_sec = 900

[verifier]
timeout_sec = 120
# Its own container, built from tests/Dockerfile, so nothing the solver did in `main` can touch grading.
environment_mode = "separate"

[environment]
build_timeout_sec = 1800
cpus = 1
memory_mb = 2048
"""


def describe(game: str) -> dict:
    """What the game says about itself in its game.json: description_not_for_agent_use, controls_not_for_agent_use and score_not_for_agent_use."""
    return json.loads((ROOT / "games" / game / "game.json").read_text())


def performance_text(game: str) -> str:
    """How the game works out its performance, in words: the comment lines that open its performance.js."""
    words = []
    for line in (ROOT / "games" / game / "performance.js").read_text().splitlines():
        if not line.startswith("//"):
            break
        words.append(line.removeprefix("//").strip())
    return " ".join(words)


def make_task(game: str, seed: int, out: Path) -> Path:
    name = game
    task = out / name
    if task.exists():
        shutil.rmtree(task)
    env = task / "environment"
    # The game server's build context: the framework and this one game, its performance.js among its files, with the
    # games' shared result.js.
    src = env / "game" / "realtime"
    shutil.copytree(ROOT / "framework", src / "framework", ignore=IGNORE)
    shutil.copytree(ROOT / "games" / game, src / "games" / game, ignore=IGNORE)
    shutil.copy(ROOT / "games" / "result.js", src / "games" / "result.js")  # the result the game publishes when it ends
    shutil.copy(TEMPLATES / "game.Dockerfile", env / "game" / "Dockerfile")
    shutil.copy(TEMPLATES / "main.Dockerfile", env / "Dockerfile")
    shutil.copytree(ROOT / "framework", env / "framework", ignore=IGNORE)  # the client, in main, for any agent
    (env / "docker-compose.yaml").write_text(COMPOSE.format(seed=seed))
    (task / "tests").mkdir()
    shutil.copy(TEMPLATES / "test.sh", task / "tests" / "test.sh")
    shutil.copy(TEMPLATES / "verify.py", task / "tests" / "verify.py")
    shutil.copy(TEMPLATES / "verifier.Dockerfile", task / "tests" / "Dockerfile")
    oracle = ROOT / "games" / game / "oracle"
    if oracle.exists():
        solution = task / "solution"
        shutil.copytree(ROOT / "framework", solution / "framework", ignore=IGNORE)
        shutil.copytree(oracle, solution / "oracle", ignore=IGNORE)
        (solution / "solve.sh").write_text(SOLVE.format(game=game))
    (task / "instruction.md").write_text(INSTRUCTION.format(game=game))
    about = describe(game)
    (task / "README.md").write_text(TASK_README.format(game=game, what=about["description_not_for_agent_use"], controls=about["controls_not_for_agent_use"], seed=seed, score=about["score_not_for_agent_use"],
                                                       performance=performance_text(game), leaderboard=LEADERBOARD, repo=REPO, repo_name=REPO.split("/", 3)[3]))
    (task / "task.toml").write_text(TASK_TOML.format(name=name, game=game, seed=seed))
    return task


def main() -> None:
    games = sorted(p.name for p in (ROOT / "games").iterdir() if (p / "index.html").exists())
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("games", nargs="*", help=f"default: all ({', '.join(games)})")
    parser.add_argument("--seed", type=int, help="the seed every game of the task uses (default: the game's own seed in its game.json, else 0)")
    parser.add_argument("--out", type=Path, default=ROOT / "tasks")
    args = parser.parse_args()
    for game in args.games:
        if game not in games:
            parser.error(f"unknown game {game}, choose from {', '.join(games)}")
    for game in args.games or games:
        if not (ROOT / "games" / game / "performance.js").exists():
            parser.error(f"{game} has no performance.js: add one beside its game.json")
    for game in args.games or games:
        print(make_task(game, args.seed if args.seed is not None else describe(game).get("seed", 0), args.out))
    # The dataset's README, which harbor init keeps rather than writing its own.
    (args.out / "README.md").write_text(DATASET_README.format(leaderboard=LEADERBOARD, site=SITE))


if __name__ == "__main__":
    main()
