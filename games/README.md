# Games

Each game is a browser game in its own folder, `games/<game>/`.
The framework (`framework/`) runs it, streams it, takes actions back and records every game.
[`REQUIREMENTS.md`](REQUIREMENTS.md) is what every game must meet, and `clear-two/` is the reference implementation.

Beside the games:
- `index.json` lists them, and `index.html` shows that list to people, with each game's thumbnail.
  Its `renamed` gives each renamed game's old name its name now, so the results, trials and recordings made under the old name still count as the game's.
- `thumbnails.py` makes each game's `thumbnail.webp`, a frame from the middle of its oracle's game.
- `player.js` and `player.css` are the player, which every game's page loads, so people play a game at `games/<game>/`.
- `site-bar.js` draws the site's bar along the top and `site-bar.css` styles it, on every page of the site, the player and the recordings included, so the bar is the same on all of them.
  `site-bar.css` also gives `.wrap`, the column under the bar that a page puts its content in, so it starts under the logo.
  They are here, beside the player, as a game server serves only `games/`.
- `username.js` keeps `?username=<name>` on every link to another of the site's pages, so the player sends the name with each game, for the humans' leaderboard.
  Every page of the site loads it, and the player loads it for the games.
- `performance_of.mjs` works out the performance of finished games by each game's own `performance.js`, outside the browser, for the leaderboards to score recorded results again when a game's function changes.
- `check.py <game>` tests one game, the shared rules in `test_games.py` for it alone and its own tests, with no other game, as [`CONTRIBUTING.md`](CONTRIBUTING.md#adding-or-updating-a-game) says to at the end.

## Games and Harbor tasks

`games/` is the source, and `tasks/` at the top of the repo is built from it, one Harbor task per game, by `harbor/make_tasks.py`.
Git ignores `tasks/`, and nothing in it is edited by hand: change the game here, then rebuild its task and publish it to the Harbor Hub (see [`harbor/README.md`](../harbor/README.md)).

| In `tasks/<game>/` | Comes from |
|---|---|
| The engine's copy of the game | `games/<game>/`, without its tests, docs, thumbnail or oracle |
| `solution/`, the oracle | `games/<game>/oracle/` |
| The fixed seed | `seed` in `game.json`, else 0 |
| `README.md`, the task's page on the Hub | `description_not_for_agent_use`, `controls_not_for_agent_use` and `score_not_for_agent_use` in `game.json`, and the comment that opens `performance.js` |
| `instruction.md` | `INSTRUCTION` in `harbor/make_tasks.py`, the same for every game but its name |
| The Dockerfiles and `tests/verify.py` | `harbor/templates/`, the same for every game |
| The client in `main`, at `/app/framework` | `framework/` |

The player is never copied, since a task has no human player.

## Adding or updating a game

The steps are in [`CONTRIBUTING.md`](CONTRIBUTING.md#adding-or-updating-a-game).
