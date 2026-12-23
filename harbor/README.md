# Harbor

This folder runs the games on [Harbor](https://docs.harborframework.com/), the agent evaluation framework from the Laude Institute: it makes each game a task, runs solvers on the tasks, uploads the jobs to the Harbor Hub and keeps the leaderboard's rows.
Harbor starts the containers, runs the solver, grades the game and collects the games into a job, while the solver still sees only frames and sends only actions.

| File | What it does |
|---|---|
| `make_tasks.py` | Writes `tasks/<game>/` for each game, and `tasks/README.md`, the dataset's page |
| `templates/` | The tasks' Dockerfiles and verifier, the same for every game |
| `recording_trajectory.py` | Gives the oracle's and the idle agent's trials a trajectory, from the game's recording |
| `late_frames.py` | Shows how close a job's games ran to real time |
| `prepare_upload.py` | Builds a job's upload archives, small enough for the Hub |
| `reupload_job.py` | Copies a stuck job with new ids, to upload it again |
| `leaderboard.yaml` | Defines the Hub's leaderboard and its columns |
| `leaderboard-rows.yaml` | The Hub's rows, with their trials |
| `leaderboard_rows.py`, `replace_rows.py`, `replace_column.py`, `rescore_rows.py`, `latency_rows.py`, `exam_rows.py` | Write the rows, as [Keeping the rows](#keeping-the-rows) says |
| `api_prices.py` | The prices of trials that record no cost |
| `update_rows.py` | Updates the Hub's rows in place from `leaderboard-rows.yaml` |
| `check_leaderboard_page.py` | Checks the site's rows, `leaderboard/rows.json`, against the Hub's |

Each script's docstring gives its usage.
Run every command from the top of the repo.

## Concepts

```
Organization      gstar-2026-team-project, on the Hub
├── Task          one game with a fixed seed, such as gstar-2026-team-project/circles, with revisions
├── Dataset       a list of tasks, each at one revision, with revisions of its own
│   └── Leaderboard   framework, shown on the dataset revision it is attached to
│       └── Row       one solver with one model, ranked by its performance
│           └── its trials, one or more of each task, from one job or several
└── Job           one harbor run: one or more solvers and models over a set of tasks
    └── Trial     one task played once by one solver with one model
        ├── agent/       the solver's trace as trajectory.json, with the images a model saw
        ├── verifier/    reward.json (the performance), stats.json, recording/ (the graded game)
        └── artifacts/   recordings/, every recording the game server made
```

- A task is built in `tasks/<game>/` from `games/<game>/`, as [`games/README.md`](../games/README.md#games-and-harbor-tasks) maps it, and `harbor publish tasks/<game> --public` publishes it as `gstar-2026-team-project/<game>`, adding a revision each time it changes.
- A job is kept in `jobs/<job>/`, with `config.json`, `result.json`, `job.log`, `lock.json` and a folder for each trial, such as `balloon-guard__w8gA33B`.
  Git ignores `tasks/` and `jobs/`, and on the Hub a job belongs to the organization, not to a dataset or a leaderboard.
- The performance, from 0 to 1, comes from the game's own `performance.js`, and Harbor calls it the reward.
  A row's performance is the mean of its games', each the mean of its plays', and [`solvers/README.md`](../solvers/README.md#benching-every-solver) says how many plays a row has.
- The recording is the game server's record of a game, as [`framework/RECORDINGS.md`](../framework/RECORDINGS.md) has it, and the trace is the solver's own, as each solver's README has it.

## How a task works

```
your computer runs `harbor run`
└─ one private Docker network per trial
     game     the engine: the one game, with the task's seed, at http://game:8000
     main     the solver, which reaches the game only there
afterwards
└─ verifier   its own container, which reads the performance from the game's recordings
```

- The seed is the game's `seed` in its `game.json`, else 0, unless `make_tasks.py` is given `--seed`, and `task.toml` keeps it under `[metadata]`.
  `game` runs the server with it, so every game there has the task's seed whatever the solver asks for, with `--engine-only` and `--recordings /recordings`.
- `main` has only the client, `framework/`, at `/app/framework` on the Python path, so any agent can play from `instruction.md` alone.
- Harbor copies the recordings into the verifier through the `artifacts` entry in `task.toml`, from a container the solver cannot write to.
  `tests/verify.py` grades the first game the solver started, so a solver cannot replay until it scores well, and an unfinished game scores 0.
  It writes the performance the game published to `reward.json` under `reward`, which the Hub reads, the score, frames, milestones and the rest of the result to `stats.json`, and the graded game to `verifier/recording/`.
- The oracle, `-a oracle`, runs `solution/solve.sh`, the game's rule-based solver from `games/<game>/oracle/`, which should reach 1.0.
  The engine's copy of the game leaves it out.

## Run

You need Docker, such as Colima (`colima start --cpu 6 --memory 8 --disk 15`), and Harbor, installed once with `uv tool install harbor --with-editable .`.
That puts this repo in Harbor's own environment, so Harbor imports the solvers' agents and `harbor run` needs no environment variable.
Then make a game's task, run its oracle and upload the job:

```sh
uv run python harbor/make_tasks.py clear-two      # with no game, every game
harbor run -p tasks/clear-two -a oracle -o jobs --job-name <job>
uv run python harbor/recording_trajectory.py jobs/<job>
uv run python harbor/prepare_upload.py jobs/<job>
harbor upload jobs/<job> --org gstar-2026-team-project --public -c 1
```

- `-p tasks` runs every task in the folder, `-p tasks/<game>` one, and `-t gstar-2026-team-project/<game>` one from the Hub, at its newest revision.
- `-a solvers.<solver>.agent:Agent -m <model>` runs one solver with one model, and `-c solvers/<solver>/job.yaml` the solver's job, with the leaderboard's models, over `tasks/`.
- `-n` sets how many trials run at once: keep it as low as [`solvers/README.md`](../solvers/README.md#benching-every-solver) says, since the games run in real time, and check each job with `late_frames.py`.
- `harbor view jobs` shows the finished jobs locally.

The first run builds the images in a few minutes, and later runs take about a minute a game, all on the machine that runs `harbor run` but for the solvers' model calls.
Docker's disk only grows, so after a batch run `docker system prune -af`, and with Colima `colima ssh -- sudo fstrim -a` to give the space back to the Mac.
Keep well over 15 GB free, since a full disk can break Docker's storage mid-run.

A solver's Harbor agent copies the framework and the solver into `main`, installs what it needs and runs its `solver.py` unchanged, with `-m` as its `--model`.
It records the thinking effort the model actually ran at, from its session log, as `effort` in the trial's agent metadata, which the rows scripts read.
`idle-agent` is the baseline, since Harbor's own `nop` agent would not even start a game.

## Uploading

Upload every job to the Hub as soon as it finishes, publicly and under the organization:

```sh
uv run python harbor/prepare_upload.py jobs/<job>
harbor upload jobs/<job> --org gstar-2026-team-project --public -c 1
```

Without `--org` the job goes to the uploader's personal account, and uploading it again cannot change its owner.
Without `--public` a new job is private.
Anything that changes a trial's files, such as `recording_trajectory.py`, runs before `prepare_upload.py`, since the archives are made from the files as they are, and an upload skips the trials the Hub already has.
A script that runs jobs one after another uploads each as it finishes, in the background, so none waits for the end:

```sh
for job in <job> <job>; do
  harbor run -c <config> -o jobs --job-name $job
  (uv run python harbor/prepare_upload.py jobs/$job && harbor upload jobs/$job --org gstar-2026-team-project --public -c 1) &
done
wait
```

`harbor upload` sends each trial as an archive of its own, then the whole job as one archive, whose upload alone gives the job its `finished_at` on the Hub.
Harbor's documentation gives none of the Hub's limits, and these rules come from uploads in December 2026:

- **Small archives:** the Hub's last step of an upload, `complete`, answers some archives with 546 `WORKER_RESOURCE_LIMIT`, and big ones more often: archives of 78 MB and more failed for hours, while most under 63 MB got through within 4 tries.
  `prepare_upload.py` leaves out of the archives, though not out of the job's folder, the recording frames a trial has twice, the verifier's frames too in a trial still over 35 MB, and every PNG and every file over 1 MB in the job's archive, since each trial's archive has them.
- **The job archive's name:** Harbor sends a job archive it finds in `.harbor-upload/` only if it is named `job-<revision>.tar.gz`, from a hash of the trials' ids, with a `.tus-urls.json` beside it, and otherwise builds one of every file without saying so.
  `prepare_upload.py` names it that way, so run it once the job's trials are final.
- **The same bytes for 24 hours:** after a failed upload the Hub takes only the same archive again, for 24 hours from the first try, and answers a rebuilt one with 409 `Upload or copy state changed; retry with the original request identity`.
  So retry by running `harbor upload` again, which sends the same archives and skips the trials the Hub has, and never delete or rebuild a `.harbor-upload/` after a failure, though `prepare_upload.py` leaves an archive already there as it is.
  The lock holds that one job only, so if an archive keeps failing or gets 409, upload the job again at once as a copy, as below.
- **`-c 1`:** upload one trial at a time rather than the default 10, which was faster the one time it was tried, though one of its 48 trial archives got 546.
- **The Hub, not the disk, says what is left:** a trial's archive can reach the Hub although `harbor upload` ended with an error on it.
  The Hub's public API, at `HUB` with the `KEY` header in `replace_column.py`, has each trial's `archive_path` at `/rest/v1/trial?job_id=eq.<job id>` and the job's `archive_path` and `finished_at` at `/rest/v1/job?id=eq.<job id>`.
  A trial's reward goes up before its archive, so a row can use a trial whose archive failed, but its steps show only once the archive is up.

### Uploading a job again

The Hub knows a job and its trials by their ids, so a stuck job goes up again at once as a copy with new ids.
`reupload_job.py` copies it to `jobs/<job>-reupload` without its `.harbor-upload/` folders, gives it a new job id and each trial a new id, and writes `reupload.json`, pairing each old id with its new one, while every other file, and so every score and cost, stays the same.

```sh
uv run python harbor/reupload_job.py jobs/<job>                    # jobs/<job>-reupload, with new ids
uv run python harbor/prepare_upload.py jobs/<job>-reupload
harbor upload jobs/<job>-reupload --org gstar-2026-team-project --public -c 1
uv run python harbor/reupload_job.py --rows jobs/<job>-reupload    # the rows files point at the new trials
harbor hub leaderboard row export gstar-2026-team-project/realtime-games/framework --all --force -o <scratch>/rows-export.yaml
uv run python harbor/update_rows.py <scratch>/rows-export.yaml --apply
uv run python harbor/check_leaderboard_page.py
harbor hub job delete <the stuck job's id> -y
```

Delete the stuck job last, since deleting a job deletes its trials, which the Hub's rows use until `update_rows.py` has moved them.
Then commit the rows files and push.

## Dataset and leaderboard

There are two datasets on the Hub, each with a leaderboard named `framework`:

- [`gstar-2026-team-project/realtime-games`](https://hub.harborframework.com/datasets/gstar-2026-team-project/realtime-games), with its [leaderboard](https://hub.harborframework.com/datasets/gstar-2026-team-project/realtime-games?tab=leaderboard), is the one every script and command here maintains.
  It is private, so only the organization's members can open it, though its tasks are public, and `harbor publish --public` sets only a new package's visibility.
  Clear Two's task in it is still `gstar-2026-team-project/tetris`, the game's name before it was renamed, and the scripts count its trials as Clear Two's by `renamed` in `games/index.json`.
- [`gstar-2026-team-project/quick-game-bench`](https://hub.harborframework.com/datasets/gstar-2026-team-project/quick-game-bench), with its [leaderboard](https://hub.harborframework.com/datasets/gstar-2026-team-project/quick-game-bench?tab=leaderboard), is the public copy that the homepage and the root README link.
  It was made on 2026-12-20 from revision 82 of `realtime-games`, and it and each of its tasks are at revision 1.
  Its tasks are `gstar-2026-team-project/qgb-<game>`, each the same as the game's task in revision 82 but for its name, and Clear Two's, `qgb-clear-two`, is named Clear Two inside as well.
  Its leaderboard has the same 21 rows, on the same trials, which were played on the `realtime-games` tasks: the 19 of that day, and those of `claude-opus-5-6` and `claude-sonnet-5-6`, added on 2026-12-22.
  No script here updates it, so a new row is added to it by hand, with the same `harbor hub leaderboard row create` as for `realtime-games` but on `gstar-2026-team-project/quick-game-bench/framework`, and needs no new revision while the tasks stay the same.

A new revision of `realtime-games` is published from `tasks/` for a whole bench, as [`solvers/README.md`](../solvers/README.md#benching-every-solver) says, or with one game's task changed, as [When a game changes](#when-a-game-changes) says.
The leaderboard shows only on the revision it is attached to, so `harbor hub leaderboard update gstar-2026-team-project/realtime-games/framework --dataset-version-ref <revision>` moves it to each new one.

`leaderboard.yaml` defines the leaderboard and describes its columns, and `harbor hub leaderboard create --config harbor/leaderboard.yaml --rows harbor/leaderboard-rows.yaml` created it.
It ranks by performance, which Harbor names `reward`, so the rows keep it as `metrics.reward`.
A trial's cost is its own where the agent records one, else its tokens at the API prices in `api_prices.py`.
An open model the team runs on its own GPU costs, game by game, the lower of its tokens at the cheapest per-token price of Fireworks, Baseten, DeepInfra and Prime Intellect, where one serves it, and the time its agent ran at $4.50 an hour.

## Keeping the rows

The rows are in three places, which must agree: the Hub's leaderboard, `leaderboard-rows.yaml`, with each trial's id and latency, and `leaderboard/rows.json`, which https://quickgamebench.com/leaderboard/ and the homepage's ranking read, with each game's performance and trace.
Each script below writes both files, from the jobs in `jobs/` and the trials the rows keep on the Hub, so run it once the jobs are uploaded.
Then update the Hub's rows in place, check the site's against them, and commit both files and push:

```sh
harbor hub leaderboard row export gstar-2026-team-project/realtime-games/framework --all --force -o <scratch>/rows-export.yaml
uv run python harbor/update_rows.py <scratch>/rows-export.yaml --apply     # without --apply, it shows what would change
uv run python harbor/check_leaderboard_page.py
```

Export again before each `--apply`, and always with `--force`.
`update_rows.py` sends each row's `expected_updated_at`, so the Hub refuses a row that changed since the export, and an export without `--force` onto an existing file writes nothing, leaving the old one in its place.

- **Every solver on a new revision:** `leaderboard_rows.py`, as [Benching every solver](../solvers/README.md#benching-every-solver) does.
- **One solver run again:** `replace_rows.py`, as [Running one solver again](../solvers/README.md#running-one-solver-again) does.
- **A game changed:** `replace_column.py`, as [When a game changes](#when-a-game-changes) does.
- **More solvers on a game's current task:** run them on that task alone, then `replace_column.py --add`, which leaves the other rows' trials of the game as they are.
- **Only games' `performance.js` changed:** `rescore_rows.py`, which scores every row's trials again from their recorded results and changes only performance.
  The Hub's trials keep the reward their verifier gave until the game is run again.
- **A stuck job uploaded again:** `reupload_job.py --rows`, as [Uploading a job again](#uploading-a-job-again) does.
- **A solver or model new to the leaderboard:** `leaderboard_rows.py` writes both files with only the rows it is given, so write the new rows to a file of their own, put `leaderboard/rows.json` back, add the rows to `leaderboard-rows.yaml`, let `replace_rows.py` write both files again with every play, and create the rows on the Hub from a copy without their `latency`, which the Hub refuses:

  ```sh
  uv run python harbor/leaderboard_rows.py <scratch>/new-rows.yaml <job>:<solver>:<label>:<type>
  git checkout leaderboard/rows.json
  tail -n +3 <scratch>/new-rows.yaml >> harbor/leaderboard-rows.yaml
  uv run python harbor/replace_rows.py harbor/leaderboard-rows.yaml <solver> <job> --and <job> --and <job>
  uv run python -c 'import sys, yaml; rows = yaml.safe_load(open("harbor/leaderboard-rows.yaml"))["rows"]; print(yaml.safe_dump({"rows": [{k: v for k, v in row.items() if k != "latency"} for row in rows if row["metadata"]["model"] in sys.argv[1:]]}))' <model> > <scratch>/hub-rows.yaml
  harbor hub leaderboard row create gstar-2026-team-project/realtime-games/framework -c <scratch>/hub-rows.yaml
  ```

A model shows under the name its trials record, unless `SHOWN` in `leaderboard_rows.py` gives a shorter one, as `nvidia/Nemotron-3-Nano` for `nvidia/Nemotron-3-Nano-Omni-30B-A3B-Reasoning-BF16`, and the scripts refuse a name longer than `Qwen/Qwen4-35B-A3B-FP8`, 22 characters.
A trial's latency is its model's response time, the seconds from sending a request to receiving the complete response, averaged over the trial's requests, and a row's is the mean of its games'.
Each solver's `traces.py` notes it on its trajectory's steps, the scripts work it out for the trials they add, and `latency_rows.py` works it out again for every row.

Skydive's row, `openai-skydive` with `gpt-6.1-terra`, is on the site alone, since Skydive plays the exam and has no Harbor task.
`SITE_ONLY` in `leaderboard_rows.py` keeps it out of `leaderboard-rows.yaml` and in `leaderboard/rows.json`, and `check_leaderboard_page.py` expects it on the page alone.
`exam_rows.py` writes it from sittings of the exam, read with the team's passcode as [`deploy/README.md`](../deploy/README.md#the-passcode) says.
Its three plays are the sittings `ef6cb2f1` (Skydive), `b64d6912` (Skydive-2) and `c425e490` (Skydive-3), the last two added with `--and`, which keeps a sitting beside the plays before it.
Its first play of Summit Rush was changed by hand to the attempt Skydive played after reloading, which writing the sitting `ef6cb2f1` again would undo.

The site's table also takes `?summary=true`, for each agent's best row alone, and `?style=light`.

## When a game changes

A changed game's column on the leaderboard is cleared and filled again with three runs on its new task, the oracle, the idle agent and one Claude Code or Codex run, as step 10 of [`games/CONTRIBUTING.md`](../games/CONTRIBUTING.md#adding-or-updating-a-game) asks.
A new game's column is filled the same way, and the other columns keep their results.
Below, `<scratch>` is a folder outside the repo and `<rev>` names the game's new revision, such as `rev8`.

1. Publish the game's task, as step 9 of `games/CONTRIBUTING.md` says, then a new revision of `realtime-games`, with the last revision's tasks and only this game's at its new revision.
   The folder needs the dataset's README, `tasks/README.md`, which `harbor init` keeps.
   If `harbor publish` asks before making a package public, answer `y`, and note the revision it prints.

   ```sh
   mkdir <scratch>/realtime-games && cp tasks/README.md <scratch>/realtime-games/
   harbor init -d gstar-2026-team-project/realtime-games -o <scratch>/realtime-games
   harbor dataset add gstar-2026-team-project/realtime-games --to <scratch>/realtime-games
   harbor dataset add gstar-2026-team-project/<game> --to <scratch>/realtime-games
   harbor publish <scratch>/realtime-games --public
   harbor hub leaderboard update gstar-2026-team-project/realtime-games/framework --dataset-version-ref <revision>
   ```

   The first time Clear Two changes, its new task, `gstar-2026-team-project/clear-two`, takes the place of `tetris`: run `harbor dataset remove gstar-2026-team-project/tetris --from <scratch>/realtime-games` before publishing.
   A change to the dataset's README alone is published the same way, with no game's task added and `--no-tasks` on `harbor publish`.

2. Run the three on the task's newest revision, one after another, since two runs started together both download the task into Harbor's cache and break it.
   The Claude Code or Codex model must already have a row.
   Check each job for late frames, and run a game again if too many were, as [`solvers/README.md`](../solvers/README.md#running-one-solver-again) says.

   ```sh
   harbor run -t gstar-2026-team-project/<game> -a oracle -o jobs --job-name <game>-<rev>-oracle
   harbor run -t gstar-2026-team-project/<game> -a solvers.idle-agent.agent:Agent -o jobs --job-name <game>-<rev>-idle
   harbor run -t gstar-2026-team-project/<game> -a solvers.claude-agent-sdk.agent:Agent -m <model> -o jobs --job-name <game>-<rev>-claude-agent-sdk
   uv run python harbor/late_frames.py jobs/<job>
   ```

   Games that changed together run in one job per solver, from a download of the new revision, `harbor dataset download gstar-2026-team-project/realtime-games -o <download>`, with `-p <download>/realtime-games` and `-i <game>` for each game.

3. Give the oracle's and the idle agent's trials their trajectories, then upload the three jobs.
   Then check that their trial pages on the Hub show their steps, as [`games/REQUIREMENTS.md`](../games/REQUIREMENTS.md) says of the oracle's.

   ```sh
   uv run python harbor/recording_trajectory.py jobs/<game>-<rev>-oracle
   uv run python harbor/recording_trajectory.py jobs/<game>-<rev>-idle
   uv run python harbor/prepare_upload.py jobs/<job>
   harbor upload jobs/<job> --org gstar-2026-team-project --public -c 1
   ```

4. Clear the column and fill it with the three jobs' trials, joining several games with commas, then update the Hub's rows and check the site's.

   ```sh
   uv run python harbor/replace_column.py harbor/leaderboard-rows.yaml <game> \
     <game>-<rev>-oracle:oracle <game>-<rev>-idle:idle-agent <game>-<rev>-claude-agent-sdk:claude-agent-sdk
   harbor hub leaderboard row export gstar-2026-team-project/realtime-games/framework --all --force -o <scratch>/rows-export.yaml
   uv run python harbor/update_rows.py <scratch>/rows-export.yaml --apply
   uv run python harbor/check_leaderboard_page.py
   ```

5. Commit `harbor/leaderboard-rows.yaml` and `leaderboard/rows.json` and push, which updates https://quickgamebench.com/leaderboard/.
6. Clear the game's column on the humans' leaderboard too, as [`leaderboard/humans/README.md`](../leaderboard/humans/README.md#when-a-game-changes) says.
