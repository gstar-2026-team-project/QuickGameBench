# openai-decisions

gpt-6-luna through OpenAI's [Decisions API](https://developers.openai.com/api/docs/guides/decisions), choosing every input, with no text generated.
It follows the decision-model harness of [Generalist Gaming Agents](https://generalistgaming.org/?show=decision): each step the model gets the game's brief and two frames, the screen and the screen 0.25 s before it, and gives a probability for every option it is asked about, and the solver samples one.
It has no tools, and the brief is its only game-specific text.

## A step

A step asks the action, a choice of 48 options in [`questions.py`](questions.py), and after `click` or `move` asks where, about the same frames.

| Options | What each does |
|---|---|
| `wait` | No new input |
| `key_a` to `key_z`, `key_0` to `key_9`, `key_left`, `key_right`, `key_up`, `key_down`, `key_space`, `key_enter`, `key_shift` | Holds the key until the next choice, so choosing it again keeps it held |
| `mouse_down`, `mouse_up` | Presses and holds the left mouse button, and releases it |
| `click` | Clicks the left mouse button where the second question says |
| `move` | Moves the cursor where the second question says, dragging if the button is held |

Where is a choice of 100 cells, `x05_y05` to `x95_y95`, the centres of a 10×10 grid over the screen named by their position in percent.
Escape is left out, since the framework uses it to pause a local game.
A request that fails from a dropped connection, a rate limit or a server error is sent up to 5 times, and a step with no answer, or a refused one, sends no input.

Everything that stays the same through a game is in the system message: how to play, what each action does, the grid row by row, and last the game's brief.
It ends at an explicit cache breakpoint, so from the second request on it is read from OpenAI's prompt cache, at a tenth of the input price.
A prefix must be at least 1,024 tokens to be cached, and this one is about 1,060.
With explicit caching nothing after the breakpoint is written to the cache, so the frames never pay the cache-write price.
Each user message has only the two frames, what is held and where the cursor is, and each question only the option names.

## Settings

- `INTERVAL` in `solver.py`, 0.1 s: a step starts at least this long after the last one started, so the model decides at most 10 times a second, and how many steps a game gets depends less on how fast the API answers.
- `IMAGE_SIZE` in `questions.py`, 384: half the frame's size, 145 input tokens a frame.
- `EARLIER`, 6 frames: the earlier screen is 0.25 s back.
- `MODEL` in `solver.py`, `gpt-6-luna`, the only model the Decisions API takes.

The API bills $0.10 per million uncached input tokens, $0.01 per million cache reads and $0.125 per million cache writes, `PRICES`, and output is free.
A request is some 1,700 input tokens, 1,060 of them cache reads, so a 1-minute game of Clear Two costs about $0.017, and one of Circles about $0.006.

## Run

Save an OpenAI API key once:

```sh
mkdir -p ~/.openai-decisions && (umask 077 && printf %s "$OPENAI_API_KEY_TOKEN" > ~/.openai-decisions/api-key)
```

Then, with the game server running:

```sh
uv run python solvers/openai-decisions/solver.py http://127.0.0.1:8000 clear-two
```

The server and the game default to these, `--model` to `gpt-6-luna` and `--api-key-file` to `~/.openai-decisions/api-key`.

## Harbor

With Harbor set up as in [`harbor/README.md`](../../harbor/README.md#run) and the key saved, run gpt-6-luna from the top of the repo:

```sh
harbor run -c solvers/openai-decisions/job.yaml
```

The agent copies the key file into the container and installs nothing, since the solver uses only the standard library.
The trial records the tokens, the cache reads and the cost at OpenAI's prices.
Each request stands alone, so in the trajectory each is a user step with the whole prompt as the model got it, the system message included, and there is no separate system step.
Each answer is an agent step with the option sampled, the top probabilities and the tokens, cache reads included.
It ends with a `<metadata>` block, as [`framework/metadata.py`](../../framework/metadata.py) writes it, of its seconds and its output tokens with the reasoning among them.

## Traces

Each run gets a folder in `recordings/`, which git ignores:

| File | What it has |
|---|---|
| `question.json` | The model, the settings, the system message and both questions |
| `steps.jsonl` | A line a step: the frames seen, what was held, the probabilities, the action and cell sampled, the tokens with the cache reads and writes, and when the model was asked and answered |
| `images/` | The two images each step sent |
| `meta.json` | The outcome: steps, failed and refused steps, tokens, cost and the game recording |
| `trace.html` | The run to read |

`recordings/index.jsonl` links each run to its game recording, whose notes give each action's option and top probabilities.
