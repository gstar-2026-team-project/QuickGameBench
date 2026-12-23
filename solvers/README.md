# Solvers

A solver plays a game through the interface, `framework.client.RemoteSession`: it watches the frames and sends actions, by a script or by asking a model.
Each solver is a folder here.

| Solver | What it is |
|---|---|
| [`idle-agent`](idle-agent/README.md) | Starts the game and never acts: the baseline |
| [`claude-agent-sdk`](claude-agent-sdk/README.md) | Claude Code, through the Claude Agent SDK, with one tool, `act` |
| [`codex-agent-sdk`](codex-agent-sdk/README.md) | Codex, through its Python SDK, calling `act` from its JavaScript `exec` |
| [`openai-skydive`](openai-skydive/README.md) | Skydive, OpenAI's agent for the Mac, playing the games on the exam, with no Harbor task |
| [`jev-decisions`](jev-decisions/README.md) | Jev, TypeSafe's decision model, choosing every input, with no LLM |
| [`openai-decisions`](openai-decisions/README.md) | gpt-6-luna through OpenAI's Decisions API, choosing every input, with no text generated |
| [`openai-realtime`](openai-realtime/README.md) | gpt-realtime-2.1-mini through OpenAI's Realtime API, over one WebSocket, with one tool, `act` |
| [`local-inference`](local-inference/README.md) | An open model on an SGLang server on the team's own GPU, writing its actions as text: Qwen3.5-0.8B and 9B, Qwen4-35B-A3B, Inkling 2 Mini and Nemotron 3 Nano Omni |
| [`local-decisions`](local-decisions/README.md) | mammoth-1, Base Labs' open decision model, on the team's own GPU, choosing every input, with no LLM |

## Writing a solver

A solver opens a session on a game server, waits for frames and sends actions, as [`framework/DESIGN.md`](../framework/DESIGN.md#inputs-and-outputs) defines them:

```python
from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

server = "http://127.0.0.1:8000"
solver = SolverConfig(name="my-solver")
game = EnvironmentConfig(game="clear-two")
with RemoteSession(server, solver, game) as session:
    seen = -1
    while not session.done:
        seen = session.wait_for_frame(seen)  # waits for a newer frame
        frame = session.latest_frame()  # 768×768×3 RGB
        if seen % 24 == 0:  # act about once a second
            session.act(Action(keys_down={"ArrowLeft"}, keys_up={"ArrowLeft"}))
```

## What every solver has

| File | What it is |
|---|---|
| `solver.py` | Plays one game: `python solver.py [server-url] [game]` |
| `agent.py` | The class `Agent`, its Harbor agent, which Harbor imports as `solvers.<solver>.agent:Agent` |
| `job.yaml` | Its Harbor job, naming that agent, its models and the tasks, so it runs with `harbor run -c solvers/<solver>/job.yaml` |
| `README.md` | What it is, its sign-in, how to run it locally and on Harbor, its settings and its traces |
| `traces.py` | A model solver's: it keeps each run's trace in `recordings/`, which git ignores, with `recordings/index.jsonl` linking each run to its game recording, and `--atif` writes the trace as the trial's `agent/trajectory.json` |

[`test_solvers.py`](test_solvers.py) checks every solver folder against these requirements and the rules below.
A solver that cannot be scripted reliably, as Skydive cannot, has its README alone, which says how a person sets it going, and no Harbor task.

## Rules for every solver

- Each folder is complete on its own, and solvers share no code.
  A solver needs nothing outside its folder but `framework/`, and no file in one solver's folder imports, reads, tests or names another solver.
- Do not if-else on the solver: no code, in a solver, a test, `harbor/` or any tool, branches on which solver it is dealing with.
  Two scripts in `harbor/` are the exceptions: `leaderboard_rows.py` keeps Skydive's row, `SITE_ONLY`, off the Hub, and `recording_trajectory.py` gives the idle agent's trials, `IDLE`, their first and last frames as their steps.
- Do not use environment variables for settings.
  A solver's settings are set in its code or passed as command-line arguments, and given to its SDK.
- Nothing in a solver is particular to a game: the only game-specific text it gets is the game's brief, as [`games/REQUIREMENTS.md`](../games/REQUIREMENTS.md) says.
- An LLM solver has one game tool, `act`, which returns the latest screen, and each action names how many frames it lasts, so holding a key or waiting is one action.
  A model the team serves itself, as in `local-inference`, has no tools and writes its actions as text.
- A trace is a solver's own record of a game, such as an LLM's conversation, beside the server's [recording](../framework/RECORDINGS.md), so each solver's README describes its own.

## Running one solver again

When one solver runs again, such as with other models or after a fix to it, it plays the games as the leaderboard has them, three times, and replaces its own rows, while every other row stays as it is.
Take every step without asking the owner first, as [`AGENTS.md`](../AGENTS.md) says.
Run every command from the top of the repo, with `<scratch>` a folder outside it, `<bench>` a name for the run, such as `rev29`, and `<play>` each of `r1`, `r2` and `r3`.

1. Download the dataset's latest revision, which the leaderboard compares, and run the solver's job on it once for each play.
   The job is a copy of the solver's `job.yaml` with its `datasets` path pointed at the download, `<scratch>/realtime-games`, and its models cut to those to run.
   Upload each job, publicly, as soon as it finishes, as [`harbor/README.md`](../harbor/README.md#uploading) says, the jobs of step 2 too.

   ```sh
   harbor dataset download gstar-2026-team-project/realtime-games -o <scratch>
   harbor run -c <scratch>/job.yaml -o jobs --job-name <bench>-<play>-<solver>
   ```

2. Check every trial for late frames, and run again, one at a time, any game with more than about 2% of its frames late.
   The job for that is the same copy with no `datasets` and `n_concurrent_trials: 1`, given the game's task folder, named as the dataset names it, `tetris` for Clear Two.

   ```sh
   uv run python harbor/late_frames.py jobs/<bench>-<play>-<solver>
   harbor run -c <scratch>/job-one.yaml -p <scratch>/realtime-games/<task> -o jobs --job-name <bench>-<play>-<solver>-<game>
   ```

3. Replace the solver's rows with the jobs' trials.
   Each `--and` starts another play, so each game shows the mean of its three.
   Within a play, a later job's trial of a game takes the place of an earlier one's.
   A game that changed on the leaderboard after the download, so that its column holds trials of a newer version, is named with `--keep`, and the rows keep their trials of it.

   ```sh
   uv run python harbor/replace_rows.py harbor/leaderboard-rows.yaml <solver> \
     <bench>-r1-<solver> <bench>-r1-<solver>-<game> --and <bench>-r2-<solver> --and <bench>-r3-<solver> --keep <game>,<game>
   ```

   To add plays to the rows' own instead, start with `--and`, as `replace_rows.py harbor/leaderboard-rows.yaml <solver> --and <bench>-r2-<solver> --and <bench>-r3-<solver>`: the rows keep their trials, which need not be in `jobs/`, as the first play, and their Job link.

4. Update the Hub's rows in place and check that the site's page agrees with them.

   ```sh
   harbor hub leaderboard row export gstar-2026-team-project/realtime-games/framework --all --force -o <scratch>/rows-export.yaml
   uv run python harbor/update_rows.py <scratch>/rows-export.yaml --apply
   uv run python harbor/check_leaderboard_page.py
   ```

5. Commit `harbor/leaderboard-rows.yaml` and `leaderboard/rows.json` and push, which updates https://quickgamebench.com/leaderboard/.
   If another session pushed changes to them in the meantime, update to its push first and run step 3 again on its rows.

## Benching every solver

The leaderboard has every solver and model on every game at the game's fixed seed, through Harbor.
Each model's row is the mean of three plays of every game, and the oracle's and the idle agent's are one play.
Run it on a machine with Docker and Harbor set up as in [`harbor/README.md`](../harbor/README.md#run), signed in for each solver as its own README says.
Run every command from the top of the repo, with `<bench>` one name for the whole bench, such as `rev12`, and `<play>` each of `r1`, `r2` and `r3`.
The commands maintain the dataset `realtime-games`, not its frozen copy `quick-game-bench`, which [`harbor/README.md`](../harbor/README.md#dataset-and-leaderboard) explains.

1. Build the tasks from this checkout and publish them as a new revision of the dataset.
   Any change to `framework/` changes every task, so every solver runs again on the new revision, and the leaderboard compares them on the same tasks.
   A change to one game only has its column cleared and filled again, as [`harbor/README.md`](../harbor/README.md#when-a-game-changes) describes.
   `harbor publish` asks before it makes the tasks public: answer `y`, and note the revision it prints.

   ```sh
   uv run python harbor/make_tasks.py
   harbor init -d gstar-2026-team-project/realtime-games -o tasks
   harbor publish tasks --public
   ```

2. Run the oracle and the idle agent once, and every other solver's job once for each play, over every task.
   Upload each job, publicly, as soon as it finishes, as [`harbor/README.md`](../harbor/README.md#uploading) says, and the oracle's and the idle agent's only after step 4.

   ```sh
   harbor run -p tasks -a oracle -n 2 -o jobs --job-name <bench>-oracle
   harbor run -c solvers/idle-agent/job.yaml -o jobs --job-name <bench>-idle
   harbor run -c solvers/claude-agent-sdk/job.yaml -o jobs --job-name <bench>-<play>-claude-agent-sdk
   harbor run -c solvers/codex-agent-sdk/job.yaml -o jobs --job-name <bench>-<play>-codex-agent-sdk
   harbor run -c solvers/jev-decisions/job.yaml -o jobs --job-name <bench>-<play>-jev-decisions
   harbor run -c solvers/openai-decisions/job.yaml -o jobs --job-name <bench>-<play>-openai-decisions
   harbor run -c solvers/openai-realtime/job.yaml -o jobs --job-name <bench>-<play>-openai-realtime
   ```

   `local-inference` runs on the GPU's machine, with its SGLang server on Docker's bridge, as its [README](local-inference/README.md#harbor) says, and its jobs are then copied into `jobs/` here.
   It runs once for each model, with that model on the server.

   ```sh
   harbor run -c solvers/local-inference/job.yaml -o jobs --job-name <bench>-<play>-local-inference
   harbor run -c solvers/local-inference/job.yaml -a solvers.local-inference.agent:Agent -m Qwen/Qwen3.5-9B -o jobs --job-name <bench>-<play>-local-inference-qwen35-9b
   harbor run -c solvers/local-inference/job.yaml -a solvers.local-inference.agent:Agent -m Qwen/Qwen4-35B-A3B-FP8 -o jobs --job-name <bench>-<play>-local-inference-qwen4
   harbor run -c solvers/local-inference/job.yaml -a solvers.local-inference.agent:Agent -m thinkingmachines/Inkling-2-Mini -o jobs --job-name <bench>-<play>-local-inference-inkling
   harbor run -c solvers/local-inference/job.yaml -a solvers.local-inference.agent:Agent -m nvidia/Nemotron-3-Nano-Omni-30B-A3B-Reasoning-BF16 -o jobs --job-name <bench>-<play>-local-inference-nemotron
   ```

   `local-decisions` runs there too, after the SGLang server is stopped, with its decision server on Docker's bridge, as its [README](local-decisions/README.md#the-server) says.

   ```sh
   harbor run -c solvers/local-decisions/job.yaml -o jobs --job-name <bench>-<play>-local-decisions
   ```

3. Keep the games in real time.
   The game server steps a game 24 times a second and never drops a frame, so a game that falls behind runs slower, and the solver gets more time than the benchmark allows.
   Each running game takes about one CPU core, so run no more trials at once, across all jobs, than Docker has cores, less one for each solver that runs a model client.
   Check each job, and run any game with more than about 2% of its frames late again, as step 2 of [Running one solver again](#running-one-solver-again) does.

   ```sh
   uv run python harbor/late_frames.py jobs/<job>
   ```

4. Before uploading the oracle's and the idle agent's jobs, give their trials their trajectories, which the Hub shows step by step, since an upload skips the trials the Hub already has.

   ```sh
   uv run python harbor/recording_trajectory.py jobs/<bench>-oracle
   uv run python harbor/recording_trajectory.py jobs/<bench>-idle
   ```

5. Write the leaderboard's rows, and `leaderboard/rows.json` for the site, from the oracle's, the idle agent's and the first play's jobs, one job per solver and model.

   ```sh
   uv run python harbor/leaderboard_rows.py harbor/leaderboard-rows.yaml \
     <bench>-oracle:oracle:oracle:script \
     <bench>-idle:idle-agent:idle:script \
     <bench>-r1-claude-agent-sdk:claude-agent-sdk:claude-agent-sdk:reasoning \
     <bench>-r1-codex-agent-sdk:codex-agent-sdk:codex-agent-sdk:reasoning \
     <bench>-r1-jev-decisions:jev-decisions:jev-decisions:decision \
     <bench>-r1-openai-decisions:openai-decisions:openai-decisions:decision \
     <bench>-r1-openai-realtime:openai-realtime:openai-realtime:reasoning \
     <bench>-r1-local-inference:local-inference:local-inference:reasoning \
     <bench>-r1-local-inference-qwen35-9b:local-inference:local-inference:reasoning \
     <bench>-r1-local-inference-qwen4:local-inference:local-inference:reasoning \
     <bench>-r1-local-inference-inkling:local-inference:local-inference:reasoning \
     <bench>-r1-local-inference-nemotron:local-inference:local-inference:reasoning \
     <bench>-r1-local-decisions:local-decisions:local-decisions:decision
   ```

   Then put in each solver's other plays, and the games run again, with `replace_rows.py` as in step 3 of [Running one solver again](#running-one-solver-again).
   A solver with several jobs a play, as `local-inference` has, names them all within the play.

6. Attach the Hub's leaderboard to the new revision, update its rows in place and check that the site's page agrees with them.

   ```sh
   harbor hub leaderboard update gstar-2026-team-project/realtime-games/framework --dataset-version-ref <revision>
   harbor hub leaderboard row export gstar-2026-team-project/realtime-games/framework --all --force -o rows-export.yaml
   uv run python harbor/update_rows.py rows-export.yaml --apply
   uv run python harbor/check_leaderboard_page.py
   ```

7. Commit `harbor/leaderboard-rows.yaml` and `leaderboard/rows.json` and push, which updates https://quickgamebench.com/leaderboard/.
