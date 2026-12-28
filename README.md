# QuickGameBench

Can AI match human performance on short realtime browser games?

QuickGameBench is a benchmark of such games, each over within a minute.

People and AI play them through the same interface: frames in, keyboard and mouse out.

## Where it is

| What | Where |
|---|---|
| The site, with every game to play | https://quickgamebench.com/ |
| The leaderboard of AI systems, game by game | https://quickgamebench.com/leaderboard/ |
| The humans' leaderboard | https://quickgamebench.com/leaderboard/humans/ |
| People's games | https://quickgamebench.com/recordings/ |
| The exam | https://quickgamebench.com/exam/ |
| The Harbor dataset, with its leaderboard | https://hub.harborframework.com/datasets/gstar-2026-team-project/quick-game-bench |
| The technical report, from the private [quickgamebench-reports](https://github.com/gstar-2026-team-project/quickgamebench-reports) | https://gstar-2026-team-project.github.io/quickgamebench-reports/report/final-paper.pdf |
| The literature review | https://literature.quickgamebench.com/ |

GitHub Pages serves the site from this repository's `main`.

## The repository

| Path | What it is |
|---|---|
| [`games/`](games/README.md) | The games, one folder each, the player people play them in, and what every game must meet |
| `framework/` | The game server, the client solvers play through, and recordings and replays: the reasons in [`DESIGN.md`](framework/DESIGN.md), the recordings in [`RECORDINGS.md`](framework/RECORDINGS.md), and the protocol at the top of [`server.py`](framework/server.py) |
| [`solvers/`](solvers/README.md) | Every solver but the games' own oracles, and the rules for them |
| [`harbor/`](harbor/README.md) | The games as Harbor tasks, running solvers on them, uploading the jobs, and the leaderboard's rows |
| `leaderboard/` | The site's leaderboard pages and the rows they show, with [the humans' leaderboard](leaderboard/humans/README.md) |
| `exam/` | The exam's page, where an agent plays every game in turn |
| `recordings/` | The site's page of people's games |
| [`deploy/`](deploy/README.md) | The logging endpoint, which stores the seed, actions and result of each game people play on the site |
| `replays/` | [The homepage's replays](replays/website/README.md) and [the slides' GIFs](replays/assets/README.md) |
| `preview/` | The pictures that links to the homepage and to the exam show when shared, and [the script](preview/card.py) that makes them |
| `literature/` | A redirect to the literature review |
| `index.html` and [`FAQ.md`](FAQ.md) | The homepage, and the Markdown copy of its FAQ |
| [`AGENTS.md`](AGENTS.md) | The rules for coding agents working here |

## Quickstart

Install [uv](https://docs.astral.sh/uv/) and run `uv sync`, adding `--group agents` for the LLM solvers.
Then start the game server and open a game, for example http://127.0.0.1:8000/games/clear-two:

```sh
uv run python -m framework.server
```

Run the tests, which sit beside the code they test, as `test_*.py`:

```sh
uv run pytest
```

[`solvers/README.md`](solvers/README.md) says how to write and run a solver, and [`harbor/README.md`](harbor/README.md) how to run one on Harbor and put it on the leaderboard.

## License

Except where otherwise noted, QuickGameBench is licensed under the [Creative Commons Attribution 4.0 International License](https://creativecommons.org/licenses/by/4.0/).
Third-party components remain subject to their respective licenses.
