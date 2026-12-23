# local-decisions

[mammoth-1](https://huggingface.co/baselabs/mammoth-1), Base Labs' open 27B decision model, post-trained from Qwen3.5-27B, as released, on the team's own GPU, choosing every input, with no LLM.
It follows the decision-model harness of [Generalist Gaming Agents](https://generalistgaming.org/?show=decision): each step the model gets the game's brief and two frames, the screen and the screen 0.25 s before it, and gives a probability for every option it is asked about, and the solver samples one.
Its questions, in [`decisions.py`](decisions.py), are word for word those TypeSafe's Jev is asked on the leaderboard, so the two models answer the same questions.
It has no tools and no system prompt, and the brief is its only game-specific text.

## A step

A step asks the action, a Choice of 48 options, and after `click` or `move` asks where, about the same frames.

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
The frames go at half size, 384×384, as Jev gets them, set as `IMAGE_SIZE` in `decisions.py`, and the earlier one is 6 frames back, `EARLIER`.
A step starts at least 0.1 s after the last one started, `INTERVAL` in `solver.py`, so how many steps a game gets depends less on how fast the server answers.
A request that fails from a dropped connection or a server error is sent up to 5 times, and a step with no answer sends no input.

## The server

The model runs on [`server.py`](server.py), a System One endpoint on the GPU's machine, and the solver sends it each request over HTTP.
A request is OneJev's: the state, with the frames as `<image:1>` and `<image:2>`, the frames themselves in `media`, and one question.

mammoth-1's own runtime is [OneJev](https://github.com/OmniJev/OneJev) at a pinned commit with the model's `serve.patch`, which its `setup.sh` installs.
The model was trained with block-bidirectional attention in its full-attention layers, as its `config.json` declares.
The patch applies it in OneJev's text engine, but OneJev's server serves images with an engine the patch leaves as it is, which would run the model with causal attention.
So `server.py` scores a request as OneJev's `train.eval_mm` scores evaluation rows: each question is a row, rendered by `train.common.render_example` in the frozen production rendering and scored by `train.common.batch_scores` under the checkpoint's own readout.
An answer's probabilities are the softmax of its options' scores.
On the action question about Clear Two, as text, it matched the patched text engine: the same top 5 actions in the same order, and no probability more than 0.0093 apart, the bfloat16 difference between a full forward and the engine's shared prefix.
Shown a game's thumbnail and asked which of the 16 games of the time it was, it gave the right one the highest probability: Clear Two, then called Tetris, 0.96, Summit Rush 0.997 and Circles 0.57.

It needs a GPU with 80 GB, such as an H100, since the weights are 55 GB in bfloat16.
Set it up in the image `setup.sh` names, with the weights, OneJev and this repo in one folder, `~/mammoth`:

```sh
uvx --from huggingface_hub hf download baselabs/mammoth-1 --local-dir ~/mammoth/mammoth-1
docker run -d --name mammoth --gpus all --network host --ipc host -v ~/mammoth:/work -w /work \
  pytorch/pytorch:2.8.0-cuda12.8-cudnn9-devel sleep infinity
docker exec mammoth bash /work/mammoth-1/setup.sh /work
docker exec -d mammoth python /work/<this repo>/solvers/local-decisions/server.py --onejev /work/OneJev \
  --model /work/mammoth-1 --name baselabs/mammoth-1 --host 172.17.0.1
```

`--host 172.17.0.1` serves Docker's bridge, which Harbor's containers reach and nothing outside the machine does, and the default, `127.0.0.1`, the machine alone.
It listens on port 8100, takes some 30 s to load and warm up, answers one request at a time, and refuses a question longer than the 16,384 tokens the model was trained on.
On an H100 the action question takes some 0.18 s, and a step with a click or a move, two questions, some 0.42 s.
The leaderboard's runs are on rtx, the team's machine with one RTX PRO 6000, a Blackwell GPU with 96 GB, where the setup above runs as it is, with the weights in `/srv/models` mounted into the container.
There the action question takes some 0.40 s, and a step with a click or a move some 0.86 s.

## Run

Start the game server and the decision server, then:

```sh
uv run python solvers/local-decisions/solver.py http://127.0.0.1:8000 clear-two
```

The server and the game default to these, and `--decisions` and `--model` to `http://127.0.0.1:8100` and `baselabs/mammoth-1`, which the solver checks the decision server serves.

## Harbor

Run it on the GPU's machine, with the decision server on Docker's bridge as above and Harbor set up as in [`harbor/README.md`](../../harbor/README.md#run):

```sh
harbor run -c solvers/local-decisions/job.yaml
```

The task's container, with one CPU and no GPU, reaches the server at the job's `decisions_url`, `http://172.17.0.1:8100`, or another given with `--ak decisions_url=<url>`.
The agent installs nothing, since the solver uses only the standard library.
[`job.yaml`](job.yaml) runs one game at a time, since games at once share the GPU and each step waits longer the more there are.
A server that cannot be reached, or that fails, makes the trial an error, not a game played badly.
In the trajectory each request is a user step, the whole prompt as the model got it, and each answer an agent step with the option sampled, the top probabilities and the tokens.
An answer ends with a `<metadata>` block, as [`framework/metadata.py`](../../framework/metadata.py) writes it, of its seconds alone, since the model writes no tokens.
The trial records the tokens and no cost, and the leaderboard prices its games as [`harbor/README.md`](../../harbor/README.md#dataset-and-leaderboard) says, at the lower of Baseten's $0.10 per million input tokens for mammoth-1 and the GPU's time.

## The leaderboard's row

The row on the 20 games of dataset revision 81, 0.038, is the mean of three plays of every game, each from a run with the GPU to itself.
They are the bench of revision 80 on 14 December 2026, whose games are the same but for Summit Rush, played again at its new version, at 0.014, and passes 3 and 4 of four on 16 December, at 0.080 and 0.019.
Cup Shuffle, at 1.0 that once, is 0.05 of the 0.080.
An answer took 0.31 s on average in each, and at most 0.1% of a game's frames were late.
Passes 1 and 2, at 0.016 and 0.037, are left out for their GPU, not their scores: other projects' browser games used it at the same time, and an answer took 0.39 s and 0.35 s.

## Traces

Each run gets a folder in `recordings/`, which git ignores:

| File | What it has |
|---|---|
| `question.json` | The model, the settings, the brief and both questions |
| `steps.jsonl` | A line a step: the frames seen, what was held, the probabilities, the action and cell sampled, the tokens, and when the model was asked and answered |
| `images/` | The two images each step sent |
| `meta.json` | The outcome: steps, failed steps, tokens, the decision server and the game recording |
| `trace.html` | The run to read |

`recordings/index.jsonl` links each run to its game recording, whose notes give each action's option and top probabilities.
