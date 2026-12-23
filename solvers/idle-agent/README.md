# idle-agent

The baseline: it starts the game, watches it to the end and never acts, so it gets the performance a game gives on its own, 0.0 by [`games/REQUIREMENTS.md`](../../games/REQUIREMENTS.md).
Every other solver should beat it.
It needs no model and no sign-in, and keeps no trace.

## Run

Start the game server in another terminal, then:

```sh
uv run python solvers/idle-agent/solver.py http://127.0.0.1:8000 clear-two
```

The server and the game default to those shown.
It prints how many frames the game lasted.

## Harbor

With Harbor installed and the tasks made, as [`harbor/README.md`](../../harbor/README.md#run) says, run it from the top of the repo:

```sh
harbor run -c solvers/idle-agent/job.yaml
```

Its output is in each trial's `agent/solver.log`.
It records no steps, so before its job is uploaded, `harbor/recording_trajectory.py` gives each trial the game's first and last frames as its steps, as [`harbor/README.md`](../../harbor/README.md#uploading) says.
