# jev-decisions

Jev, TypeSafe's decision model, choosing every input, with no LLM.
It follows the decision-model harness of [Generalist Gaming Agents](https://generalistgaming.org/?show=decision): each step Jev gets the game's brief and two frames, the screen and the screen 0.25 s before it, and gives a probability for every option it is asked about, and the solver samples one.
It has no tools and no system prompt, and the brief is its only game-specific text.

## A step

A step asks the action, a Choice of 48 options in [`decisions.py`](decisions.py), and after `click` or `move` asks where, about the same frames.

| Options | What each does |
|---|---|
| `wait` | No new input |
| `key_a` to `key_z`, `key_0` to `key_9`, `key_left`, `key_right`, `key_up`, `key_down`, `key_space`, `key_enter`, `key_shift` | Holds the key until the next choice, so choosing it again keeps it held |
| `mouse_down`, `mouse_up` | Presses and holds the left mouse button, and releases it |
| `click` | Clicks the left mouse button where the second question says |
| `move` | Moves the cursor where the second question says, dragging if the button is held |

Where is a Choice of 100 cells, `x05_y05` to `x95_y95`, the centres of a 10×10 grid over the screen named by their position in percent, so they need no descriptions.
Escape is left out, since the framework uses it to pause a local game.
The state also says what is held and where the cursor is.
A request that fails from a dropped connection, a rate limit or a server error is sent up to 5 times, and a step with no answer sends no input.

## Settings

- `INTERVAL` in `solver.py`, 0.1 s: a step starts at least this long after the last one started, so Jev decides at most 10 times a second, and how many steps a game gets depends less on how fast the API answers.
- `IMAGE_SIZE` in `decisions.py`, 384: half the frame's size, within the 280 to 1568 pixels a side Jev takes.
- `EARLIER`, 6 frames: the earlier screen is 0.25 s back.
- `MODEL` in `solver.py`, `jev-1.14.0`: the latest Jev, which `jev-latest` points to, pinned since the alias moves with each release.

Jev bills $0.042 per million input tokens, `PRICE`, and output is free.
The action question is some 2,200 input tokens and where some 2,400 more, so a 1-minute game of Clear Two, mostly keys, costs about $0.05, and one of Circles, mostly clicks, about $0.02.

## Run

Save a TypeSafe API key from [console.typesafe.ai](https://console.typesafe.ai) once:

```sh
mkdir -p ~/.jev && (umask 077 && printf %s "$JEV_API_KEY" > ~/.jev/api-key)
```

Then, with the game server running:

```sh
uv run python solvers/jev-decisions/solver.py http://127.0.0.1:8000 clear-two --model jev-1.14.0
```

Those are the defaults, and `--api-key-file` defaults to `~/.jev/api-key`.

## Harbor

With Harbor set up as in [`harbor/README.md`](../../harbor/README.md#run) and the key saved, run the leaderboard's model, or another, from the top of the repo:

```sh
harbor run -c solvers/jev-decisions/job.yaml
harbor run -p tasks -a solvers.jev-decisions.agent:Agent -m jev-1.13.0
```

The agent copies the key file into the container and installs nothing, since the solver uses only the standard library.
The trial records the tokens and the cost at Jev's price.
In the trajectory each request is a user step, the whole prompt as Jev got it, and each answer an agent step with the option sampled, the top probabilities and the tokens.
An answer ends with a `<metadata>` block, as [`framework/metadata.py`](../../framework/metadata.py) writes it, of its seconds and its output tokens, which Jev does not split into thinking and the rest.

## Traces

Each run gets a folder in `recordings/`, which git ignores:

| File | What it has |
|---|---|
| `question.json` | The model, the settings, the brief and both questions |
| `steps.jsonl` | A line a step: the frames seen, what was held, the probabilities, the action and cell sampled, the tokens, and when Jev was asked and answered |
| `images/` | The two images each step sent |
| `meta.json` | The outcome: steps, failed steps, tokens, cost and the game recording |
| `trace.html` | The run to read |

`recordings/index.jsonl` links each run to its game recording, whose notes give each action's option and top probabilities.
