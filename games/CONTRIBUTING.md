# Contributing

## Adding or updating a game

A game lives in `games/<game>/`, and [`games/REQUIREMENTS.md`](REQUIREMENTS.md) is what it must meet.
Change it there, never in `tasks/`, which is built from it.
How the games, the player and the Harbor tasks fit together is in [`games/README.md`](README.md).
You, the agent making the change, take every step below yourself, pushing, publishing and uploading included, with no need to ask for permission first.
A change that stops halfway, such as a task published with its column on the leaderboard still from the old game, is worse than one carried through.
Run every command from the top of the repo.

1. Create `games/<game>/` with `index.html`, which loads the shared `../result.js` and then the game's `performance.js` before the game's script, `game.json`, `performance.js` and the game's script, following `clear-two/`, or change the game there.
   A game ends within 60 seconds.
   Its performance rule, brief and mechanics never change to make the target easier.
   It defines no reward, which is the trainer's responsibility alone, and reports its milestones, and its latency and gameplay where it has them, for the trainer to draw on.
2. A new game: add it to `games/index.json`.
3. Keep its text in step with the game: the brief, which states the objective and the controls and never the performance rule (see the `brief` row in [`REQUIREMENTS.md`](REQUIREMENTS.md#files)), the `_not_for_agent_use` sentences, the `tags` for what a person needs to play it in `game.json`, the comment that opens `performance.js`, the time or score it draws on screen, and its README, which has its rules as they are now.
4. Play it: `uv run python -m framework.server`, then open `http://127.0.0.1:8000/games/<game>`.
5. A new game: add its oracle, its own tests and its README, like `games/clear-two/oracle/`, `games/clear-two/test_clear_two.py` and `games/clear-two/README.md`.
   A changed game: update its tests, such as the checksums of its frames, and its oracle, which must still reach a performance of 1.0.
6. If its `index.html` gives its files a revision, as Summit Rush's `?v=` does, change them all to the new one together, so returning players load the new build at once rather than when their browser's cache expires, after up to 4 hours.
7. If its result reports something new, such as a new `gameplay` value, check that the logging endpoint, [`deploy/recordings/rules.js`](../deploy/recordings/rules.js), accepts it, or people's games of it cannot be saved: `_refusal` in `games/test_games.py` asks it from a game's tests, as `marsh-shot/test_marsh_shot.py` does.
   After a change there, test it with `node --test deploy/recordings/worker.test.mjs` and deploy it, as [`deploy/README.md`](../deploy/README.md) describes.
8. Test it, once the changes are done and before publishing, with one script: `uv run python games/check.py <game>`.
   It runs the shared rules in `games/test_games.py` for this game alone, and the game's own tests, with no other game, and fails if any test is skipped.
9. Commit the change and push it, then build its Harbor task with `uv run python harbor/make_tasks.py <game>` and publish it with `harbor publish tasks/<game> --public`, which adds a revision of the task (see [`harbor/README.md`](../harbor/README.md)).
10. Every game, new or changed: fill its column on the leaderboard with three runs on its newest published task, the oracle, the idle agent and one Claude Code or Codex run, with [`claude-agent-sdk`](../solvers/claude-agent-sdk/README.md) or [`codex-agent-sdk`](../solvers/codex-agent-sdk/README.md), signed in as its README says.
    The site gives every game in `games/index.json` a column, so a new game's column stays empty until this step fills it.
    A game counts as changed once its task has been published, so a new game changed after its first publish follows this step as a changed game.
    Step by step in [`harbor/README.md`](../harbor/README.md#when-a-game-changes):
    a new revision of the dataset with the game's task at its new revision, the three runs on the task from the Hub with `-t`, never on `tasks/`, the oracle's trajectories, the three jobs uploaded publicly, a look at the oracle's trial page for its steps, and the column filled and pushed.
    The idle run shows that doing nothing scores 0, and the Claude Code or Codex run that an agent can play the game through the interface.
    A changed game's column is cleared first, since every result in it was played on the old game, and the other columns stay as they are.
    Note: a row with no result for the game averages over the games it has, so rows can average over different games until every solver is run again.
    That needs no fixing until the leaderboard is finalized.
    Clear a changed game's column on the humans' leaderboard as well, once it is pushed, since the panel's runs of the old game no longer count: `uv run python leaderboard/humans/rows.py --clear <game>`, which drops them from `leaderboard/humans/runs.json`, then commit `leaderboard/humans/` and push.
    The column stays empty until runs of the new game are picked for it in `runs.json`.
11. Before reporting, check the work against the rules rather than from memory.
    Read [`REQUIREMENTS.md`](REQUIREMENTS.md) again in full, its Design section included, and check the game against each rule.
    Open https://quickgamebench.com/leaderboard/ and check that the game's column has the oracle, the idle agent and the Claude Code or Codex run.
    A subagent given part of the work reads this section and `REQUIREMENTS.md` too, since it knows only what its brief tells it.
