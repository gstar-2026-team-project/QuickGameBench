# openai-realtime

gpt-realtime-2.1-mini through OpenAI's [Realtime API](https://developers.openai.com/api/docs/guides/realtime), over one WebSocket, playing with one tool, `act`.
The [model](https://developers.openai.com/api/docs/models/gpt-realtime-2.1-mini) is a speech-to-speech model that reasons and calls tools, and here it reads text and images and writes text, never audio.

## How it plays

The solver sets the session up before the game starts, so the game does not run while it connects.
The session has the instructions in [`act_tool.py`](act_tool.py), text output, no voice activity detection, since no audio is sent, and the `act` tool, which every reply must call.
The first message has the game's brief, and the screen follows as a message of its own.
Then each reply is asked for in turn, and an `act` runs as soon as its arguments are complete, while the rest of the reply streams in.
What it applied and the frame number go back as the call's output, and the screen afterwards as a user message.
A reply cut short with no call is told to keep playing.
A reply that fails, from a rate limit or a server error, is asked for again after 1 s, and 5 failures in a row stop the run.
When the game ends during a reply, the reply is cancelled, and its tokens still count.

An `act` is a string of actions, such as `click 120 340; wait 6`: `click`, `move`, `down`, `up`, `tap`, `hold` and `wait`, each lasting the frames it names.
The model writes every token of a call before it runs, and the string is a fraction of the tokens of the same actions as JSON.
An act lasts at most 48 frames, 2 s, `MAX_FRAMES` in `act_tool.py`, and anything still held at its end is released.
An action the solver cannot read, such as a note or a key that does not exist, is left out and the rest applied, and the output says so.
It reads `release` as `up`, and `hold` with no frame count as `down`, as the model often writes them.

## Settings

- `EFFORT` in `solver.py`, `minimal`: on ten games a reply's `act` was ready a median of 0.86 s after it was asked for, and 1.09 s for the slowest tenth, so some 20 frames pass before its actions arrive, most of it the 0.35 to 0.6 s to the first token.
  At `low`, with the actions as JSON, it was 1.19 s and 1.99 s, with medians of 88 reasoning and 165 output tokens a reply against 52 and 98.
  `none` was no faster than `minimal` on Circles screens.
- The instructions open with the rule to write no text: with it further down, 43% of replies began with a sentence of about 30 tokens, and with it first, about 1 in 100.
- `KEEP` in `solver.py`, 1: only the newest screen stays in the conversation, which keeps every call and output, since they are short.
  With one disc per screen, clicks landed a median of 94 px from the disc's centre with no earlier screen kept, and 210 px with up to 7.
- `IMAGE_SIZE` in `act_tool.py`, 384: a screen is 194 image tokens whatever its size and `detail`, so the model sees it at a fixed low resolution and aims coarsely.
  At 768×768, with `detail: "high"` or at effort `high` the clicks were no closer, with medians from 82 to 125 px over 8 screens each, and four 384×384 tiles, 776 tokens, landed as many on the disc as one image, 11 of 36.

The model costs $0.60 per million text input tokens, $0.80 per million image input tokens, a tenth of each when cached, and $2.40 per million output tokens, reasoning included, `PRICES` in `solver.py`.
A 30-second game of Circles is some 28 replies and 62,000 input tokens, most of them cached, and costs about $0.015.

## Run

Save an OpenAI API key once:

```sh
mkdir -p ~/.openai-realtime && (umask 077 && printf %s "$OPENAI_API_KEY_TOKEN" > ~/.openai-realtime/api-key)
```

Then, with the game server running:

```sh
uv run python solvers/openai-realtime/solver.py http://127.0.0.1:8000 circles
```

The server, the game and `--model` default to `http://127.0.0.1:8000`, `clear-two` and `gpt-realtime-2.1-mini`, and `--api-key-file` to `~/.openai-realtime/api-key`.
The terminal shows each `act` with its seconds from asking for the reply, and any text the model writes, then the tokens and the cost.

## Harbor

With Harbor set up as in [`harbor/README.md`](../../harbor/README.md#run) and the key saved, run gpt-realtime-2.1-mini from the top of the repo:

```sh
harbor run -c solvers/openai-realtime/job.yaml
```

The agent copies the key file into the container and installs nothing, since the container has `websockets`, which the solver uses.
A session the API refuses, or that fails, makes the trial an error, not a game played badly.
The trial records the tokens, the cache reads and the cost at OpenAI's prices, and its agent metadata the reasoning effort the API confirmed for the session.
The trajectory is the conversation, with every screen, even those deleted from the session: the instructions, each user message, and each reply with its calls and their outputs.
A reply ends with a `<metadata>` block, as [`framework/metadata.py`](../../framework/metadata.py) writes it, of its seconds, the seconds until its call's output was sent, and its output tokens with the reasoning among them.

## Traces

Each run gets a folder in `recordings/`, which git ignores:

| File | What it has |
|---|---|
| `instructions.txt` | The instructions the session was given |
| `events.jsonl` | Every event sent and received, with its time, but the streamed deltas, whose whole text the event ending each repeats, and each image named in place of its data |
| `images/` | Every screen sent |
| `meta.json` | The model, the settings and the outcome: replies, failed replies, tokens, cost and the game recording |
| `trajectory.json`, `trace.html` | The conversation to read |

`recordings/index.jsonl` links each run to its game recording, where any text the model writes is a note.
