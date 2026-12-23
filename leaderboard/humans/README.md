# The humans' leaderboard

https://quickgamebench.com/leaderboard/humans/, headed Human Gameplay, shows the panel's run of each game, a row for each participant, under an Average row.
The panel is the people the team asked to play every game, shown as participant-a to participant-e, and no one's name is kept in this repository.
Its runs are picked by hand: `runs.json` holds, for each participant, the id of the run picked for each game, and nothing else counts.
The Average is also the `human-panel` row of https://quickgamebench.com/leaderboard/ and of the homepage's leaderboard, ranked among the solvers.
All of these pages read `rows.json`, never the games, so they change only when `rows.py` writes it again.

| File | What it is |
|---|---|
| `index.html` | The page |
| `runs.json` | The panel: each participant's run of each game, by its id |
| `rows.py` | Writes `rows.json` from `runs.json` and each run's `meta.json` on the logging endpoint, tested by `test_rows.py` |
| `rows.json` | What the pages show |

## How the rows are worked out

- A cell is the participant's run of the game, linked to its recording on the site, which opens for anyone.
- Its performance is worked out again by the game's `performance.js` as it is now, from the result its recording keeps, so a changed performance function scores every run again.
  A run that did not finish scores 0.
- A row's performance is the mean of its cells.
  Rows are ranked by it, rows with the same performance share a rank, and of those, the one with more games comes first.
- The Average row has, on each game, the mean of everyone's run of it, and the mean of those.

## Update humans

"Update humans" means writing `rows.json` again from `runs.json`, after a run is picked or a game's `performance.js` changes, and publishing it.
Every command runs from the top of the repository.

1. Start from `main`, up to date, since others push to it too: `git checkout main && git pull --rebase`.
2. To pick a run, find it, for example in the team's list of every game, https://quickgamebench.com/recordings/?all, and set the participant's game in `runs.json` to its id.
   The id is the `id=` of its recording's address, as in https://quickgamebench.com/recordings/?id=20261216-231208-balloon-guard-dd10ff.
3. Write `rows.json` again with `uv run python leaderboard/humans/rows.py`.
   It reads each run's `meta.json` from the logging endpoint by its id, which needs no passcode, and runs each game's `performance.js` with `node`.
4. Check what changed with `git diff leaderboard/humans/rows.json`.
   If nothing changed but the date, there is nothing to publish.
5. Commit `runs.json` and `rows.json` alone, saying what changed, and push.

   ```sh
   git add leaderboard/humans/runs.json leaderboard/humans/rows.json
   git commit -m "Humans' leaderboard: <what changed>"
   git push origin main
   ```

6. After about a minute, once GitHub Pages serves it, check the Average row on https://quickgamebench.com/leaderboard/humans/ and the `human-panel` row on https://quickgamebench.com/leaderboard/.

## When a game changes

The panel's runs of a changed game were played on the old game, so once the changed game is pushed, clear its column, then commit `leaderboard/humans/` and push:

```sh
uv run python leaderboard/humans/rows.py --clear <game>
```

`--clear` drops the game's runs from `runs.json` and writes `rows.json` again, and takes several games at once.
The other columns keep their runs, and a cleared one stays empty until runs of the new game are picked for it.
[`games/CONTRIBUTING.md`](../../games/CONTRIBUTING.md) (step 10) and [`harbor/README.md`](../../harbor/README.md#when-a-game-changes) say when.
