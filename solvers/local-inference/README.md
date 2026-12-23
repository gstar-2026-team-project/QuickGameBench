# local-inference

An open model, as released and untrained, on an [SGLang](https://github.com/sgl-project/sglang) server on the team's own GPU, prompted and acting as [grpo-sample-games](https://github.com/gstar-2026-team-project/grpo-sample-games) has it.
The models are [Qwen3.5-0.8B](https://huggingface.co/Qwen/Qwen3.5-0.8B), which grpo-sample-games trains, here as it plays before training, [Qwen3.5-9B](https://huggingface.co/Qwen/Qwen3.5-9B), [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B-FP8) in Qwen's FP8 release, Thinking Machines' [Inkling 2 Mini](https://huggingface.co/thinkingmachines/Inkling-2-Mini) and NVIDIA's [Nemotron 3 Nano Omni](https://huggingface.co/nvidia/Nemotron-3-Nano-Omni-30B-A3B-Reasoning-BF16) in its BF16 release, each with the same prompt in its own chat template.
The solver sends the server each turn over HTTP.

## How it plays

A game is one streaming session on the server, as a rollout of grpo-sample-games is: one sequence of tokens, the instructions with the game's brief, then turn after turn of the newest frame, its status line and the model's output.
Each turn sends only its own text and frame, so the server computes only the turn's new tokens.
The status line gives the frame's number and time, what is held down and where the pointer is.
The prompt and the actions, in [`prompt.py`](prompt.py), are grpo-sample-games' `prompt.py` word for word, and the brief is the only game-specific text.

Each turn the model writes one action and how many times to do it, and nothing else, such as `<action>tap ArrowLeft</action><count>3</count>`, and a pressed key stays held, across turns, until the model releases it.
Sampling is held to a regular expression of the actions that can be done given what is held, and is otherwise grpo-sample-games': temperature 1 and at most 64 tokens a turn, `SAMPLING` in `solver.py`.
The game keeps running while the model writes.
Then the action plays, one input a frame, starting on a new frame so that no two inputs fall in the same frame, and the next turn is about the first frame that shows the last of them.
The output goes into the game recording as a note.

The server holds 262,144 tokens.
On an H100 a turn of Qwen3.5-0.8B took 0.12 s and came every 4 or 5 frames, so a 60-second game was some 350 turns and 220,000 tokens.
A game that fills the context starts a new sequence: the instructions again, then the newest frame and what is held.

### Chat templates

The turns are text, laid out as the model's chat template lays out a turn without thinking, and `prompt.chat` picks the template by the model's name.
Each was checked on the server, for a first turn and later ones:

| Model | Template | Effort recorded | Same tokens as |
|---|---|---|---|
| Qwen3.5-0.8B and 9B | Qwen3.5's, the model's turn opening with an empty thinking block | not set | grpo-sample-games' rollouts, by token counts and greedy outputs |
| Qwen4-35B-A3B | Qwen4's, opening with a system turn of its own that sets the reasoning effort to off | off | Qwen4's processor |
| Inkling 2 Mini | Inkling 2's, with a system turn setting the thinking effort level to 0, a message each for the instructions, the frame and the status line, and the model's turn opened with its text, as SGLang opens a continuation for Inkling | none | SGLang's Inkling renderer, Thinking Machines' `tml-renderers` |
| Nemotron 3 Nano Omni | Qwen4's without the effort turn, with an empty thinking block, and `<image>` for the frame | off | Nemotron's processor |

SGLang's processor for Inkling counts a frame by the id -101, which no text tokenizes to, so Inkling's turns go as tokens: the server's `/tokenize` makes them of the turn's text, and the frame's token, `<|unused_200054|>`, becomes -101.
SGLang's processor for Nemotron puts every frame of a request at its first `<image>`, which matches the template only with one frame a request, as each turn has.

### Chaining actions

With `--chain N`, which grpo-sample-games does not have, the model may write 1 to N actions a turn, done in order, with up to 64 tokens for each.
Sampling holds the first to what can be done, and the rest to any action as the prompt writes them, since an expression that followed what is held through a chain would grow with every key it could press.
So an action that cannot be done once those before it are is skipped, and the trace counts it.
With a chain of 4, Qwen4 played Circles with 38 of its 44 turns a whole drag, a press, a move and a release, which took three turns without a chain, and scored the same, 3.
A turn of three actions took some 0.54 s, 13 frames, against 0.3 s for one, and none was skipped.

### What the models do

- Qwen3.5-0.8B, asked 48 times about Clear Two's first frame, waited in 34 and tapped Space, clicked or moved in the rest, as in 28 of grpo-sample-games' 48 first turns.
  In one game of Clear Two all 349 of its turns were `move 100 200`, the point of the prompt's examples.
- Inkling 2 Mini, asked to describe a frame of Clear Two, read the HUD's text and named the pieces and their colors, and asked 12 times about one, tapped or pressed ArrowLeft in most, with the regex or without it.
  Yet in one game of Clear Two it waited all 188 turns.
- Nemotron 3 Nano Omni read a Clear Two frame's HUD word for word and named the pieces by their colors, though it called a J a Z and missed the piece at the bottom.
  In Balloon Guard it pressed and released Space in turn, and in Circles it clicked the same point all 104 turns.

## The server

The solver checks that the server serves the model it was given, with `--enable-streaming-session` and `--enable-metrics`, and reads the context's length from it.
With `--enable-metrics` each turn's output says when its prefill started and ended and when its last token was made, so the trace splits the turn's seconds into prefill, decode and comms, the rest: the way to the server and back, tokenizing and the wait for the scheduler.
`--host 127.0.0.1` serves the machine alone, and `--host 172.17.0.1` Docker's bridge, which Harbor's containers on the machine reach and nothing outside it does.
A server started with `--api-key KEY` needs the key saved in `~/.local-inference/api-key` and given with `--api-key-file`.

### Qwen3.5

Qwen3.5-0.8B needs a GPU with a few GB free.
Set SGLang up in its own environment, as grpo-sample-games' README does, then start it:

```sh
uv venv -p 3.12 ~/sgl
VIRTUAL_ENV=~/sgl uv pip install "sglang[all]==0.5.23" ninja
PATH=~/sgl/bin:$PATH ~/sgl/bin/python -m sglang.launch_server --model-path Qwen/Qwen3.5-0.8B --host 127.0.0.1 --port 30000 \
  --enable-streaming-session --enable-metrics --context-length 262144 --mem-fraction-static 0.4
```

Qwen3.5-9B, whose weights are 19 GB, runs the same way with its own `--model-path` and `--mem-fraction-static 0.8`.

### Qwen4

Qwen4-35B-A3B's FP8 weights are 57 GB, so it needs a GPU with 80 GB, such as an H100, where its BF16 weights, 106 GiB, do not fit.
No SGLang release runs it yet, so build SGLang from its Qwen4 pull request, [sgl-project/sglang#55182](https://github.com/sgl-project/sglang/pull/55182), at the commit benched here, with [`sglang-qwen4-sessions.patch`](sglang-qwen4-sessions.patch) applied:

```sh
git clone https://github.com/sgl-project/sglang.git sglang-qwen4 && cd sglang-qwen4
git fetch origin refs/pull/55182/head && git checkout b69214f35e86050e9e7663fefb0836c2b630b323
git apply <this repo>/solvers/local-inference/sglang-qwen4-sessions.patch
uv venv -p 3.12 ~/sgl4
SGLANG_BUILD_RUST_EXTS=none VIRTUAL_ENV=~/sgl4 uv pip install -e python ninja tiktoken
PATH=~/sgl4/bin:$PATH ~/sgl4/bin/python -m sglang.launch_server --model-path Qwen/Qwen4-35B-A3B-FP8 --trust-remote-code \
  --qsa-indexer-dtype fp8_e4m3 --linear-attn-prefill-backend flashinfer --linear-attn-decode-backend flashinfer \
  --mamba-ssm-dtype bfloat16 --host 127.0.0.1 --port 30000 --enable-streaming-session --enable-metrics --context-length 262144
```

The flags after `--trust-remote-code` are SGLang's own for Qwen4 FP8 on an H200, and `SGLANG_BUILD_RUST_EXTS=none` skips SGLang's optional Rust extensions, which need a Rust toolchain.
Without the patch the server crashes on a session's second turn.
Qwen4's sparse attention compresses the index keys of every 4 tokens into one, and a prefill read a group's members only from its own tokens, so the cached prefix had to be a multiple of 4, while a session's next turn continues from wherever the last one ended.
The patch reads the group's earlier members from the per-request ring where decoding keeps them, copied before the prefill overwrites it, and over a 14-turn session of 9,645 tokens the compressed keys of the groups that straddle a turn matched those of the same conversation sent as one request, with a cosine similarity of at least 0.999 at the first sparse layer, as close as every other group.

### Inkling 2 Mini

Inkling 2 Mini's weights, in its NVFP4 and MXFP8 release, are 20 GB.
No SGLang release runs it yet, so run SGLang's image for it, `lmsysorg/sglang:inkling-2-mini`, built from its pull request [sgl-project/sglang#51926](https://github.com/sgl-project/sglang/pull/51926), at the digest benched here, with the weights downloaded to `~/hf` first:

```sh
uvx --from huggingface_hub hf download thinkingmachines/Inkling-2-Mini --cache-dir ~/hf/hub
docker run -d --name inkling --gpus all --network host --ipc host --shm-size 16g -v ~/hf:/root/.cache/huggingface \
  -e HF_HUB_OFFLINE=1 lmsysorg/sglang@sha256:efac853b46811ccb760545b7b29e7119bdf907537ccf6e863fac3011fe8b98de \
  python3 -m sglang.launch_server --model-path thinkingmachines/Inkling-2-Mini --host 127.0.0.1 --port 30000 \
  --enable-streaming-session --enable-metrics --enable-multimodal --context-length 262144
```

The image reports its version as `0.0.0.dev1+inkling2`.
On an H100 the server picks FA4 attention, which runs there on its Hopper kernel, and takes some 9 minutes to start, mostly capturing CUDA graphs.

### Nemotron 3 Nano Omni

Nemotron 3 Nano Omni's BF16 weights are 62 GB, so it needs a GPU with 80 GB, such as an H100.
It runs on Qwen3.5's SGLang with `librosa` added, which its processor needs for audio though the solver sends none:

```sh
VIRTUAL_ENV=~/sgl uv pip install librosa
PATH=~/sgl/bin:$PATH ~/sgl/bin/python -m sglang.launch_server --model-path nvidia/Nemotron-3-Nano-Omni-30B-A3B-Reasoning-BF16 --trust-remote-code \
  --host 127.0.0.1 --port 30000 --enable-streaming-session --enable-metrics --context-length 262144 --max-running-requests 4 --mem-fraction-static 0.92
```

With at most 4 requests at once and 92% of the GPU's memory, the cache holds 961,239 tokens, more than a whole sequence.

### On rtx

The leaderboard's runs are on rtx, the team's machine with one RTX PRO 6000, a Blackwell GPU with 96 GB.
SGLang 0.5.23 brings PyTorch 2.14.1 for CUDA 13.0, which has the GPU's kernels, but SGLang compiles some kernels as it starts, and rtx has no CUDA toolkit.
So each SGLang environment gets CUDA 13.0's compiler from pip, and the library names its linker looks for.
The compiler must be 13.0, the version of the runtime's headers, since the newest, 13.5, refuses them:

```sh
VIRTUAL_ENV=~/sgl uv pip install "nvidia-cuda-nvcc==13.0.*" "nvidia-cuda-crt==13.0.*" "nvidia-nvvm==13.0.*"
CU=~/sgl/lib/python3.12/site-packages/nvidia/cu13
ln -sfn lib $CU/lib64 && ln -sfn libcudart.so.13 $CU/lib/libcudart.so
export CUDA_HOME=$CU PATH=$CU/bin:$PATH SGLANG_ENABLE_JIT_DEEPGEMM=0
```

Qwen4's environment, `~/sgl4`, gets the same, with DeepGEMM left on.
The servers run as above with `--host 172.17.0.1`, and Nemotron's with `--mem-fraction-static 0.88`, where its cache holds 1,475,139 tokens.
Inkling 2 Mini runs in its image with `-v /srv/models:/root/.cache/huggingface`, where rtx keeps the weights, and takes some 4 minutes to start.

## Run

Start the game server and the SGLang server, then:

```sh
uv run python solvers/local-inference/solver.py http://127.0.0.1:8000 clear-two
```

The server and the game default to these, `--sglang` and `--model` to `http://127.0.0.1:30000` and `Qwen/Qwen3.5-0.8B`, and `--chain` to 1.
From another machine, forward the port first, as in `ssh -N -L 30000:127.0.0.1:30000 <gpu-machine>`, though each turn then waits longer.
The terminal shows each turn's output, its seconds and the frames that passed meanwhile, then the tokens: each turn's whole sequence as input, how much of it the session kept, and the outputs.

## Harbor

Run it on the GPU's machine, with the SGLang server on Docker's bridge as above and Harbor set up as in [`harbor/README.md`](../../harbor/README.md#run).
[`job.yaml`](job.yaml) runs Qwen3.5-0.8B, and for another model, with that model on the server, name the agent again with its model, since Harbor takes `-m` only with `-a`, which replaces the job file's agents:

```sh
harbor run -c solvers/local-inference/job.yaml
harbor run -c solvers/local-inference/job.yaml -a solvers.local-inference.agent:Agent -m Qwen/Qwen3.5-9B
harbor run -c solvers/local-inference/job.yaml -a solvers.local-inference.agent:Agent -m Qwen/Qwen4-35B-A3B-FP8
harbor run -c solvers/local-inference/job.yaml -a solvers.local-inference.agent:Agent -m thinkingmachines/Inkling-2-Mini
harbor run -c solvers/local-inference/job.yaml -a solvers.local-inference.agent:Agent -m nvidia/Nemotron-3-Nano-Omni-30B-A3B-Reasoning-BF16
```

The task's container, with one CPU and no GPU, reaches the server at the job's `sglang_url`, `http://172.17.0.1:30000`, or another given with `--ak sglang_url=<url>`, and `--ak chain=4` chains up to 4 actions a turn.
The agent installs nothing, since the solver uses only the standard library, and copies `~/.local-inference/api-key` into the container if it exists.
The job runs one game at a time, since games at once share the GPU and each turn waits longer the more there are.
A server that cannot be reached, or that fails, makes the trial an error, not a game played badly.

The trajectory is the game's one sequence: the instructions, then each turn's frame and status line, and the model's output.
Its frames are at half size, 384×384, since a game has hundreds, and the game's recording in the trial has them whole.
Each output ends with a block the model never saw, of its seconds split as the server timed them, its tokens, the frame the turn was asked about and the frame the output arrived at, with the same numbers in the step's `extra`:

```
<metadata>
model 0.414 s (0.036 comms, 0.171 prefill, 0.207 decode)
output 22 tokens
asked at frame 0
out at frame 8
</metadata>
```

The trial records the tokens, how many of them the session kept, and the effort the template set.
The leaderboard prices a game at the lower of its tokens and the GPU's time, as [`harbor/README.md`](../../harbor/README.md#dataset-and-leaderboard) says.
Each turn's input is the game's whole sequence so far, so a game's input runs to millions of tokens, nearly all of them kept, and the tokens cost less than the GPU's time only at a low cached rate.
No provider serves Qwen3.5-0.8B or Nemotron 3 Nano Omni per token, and Prime Intellect's cached rate for Qwen3.5-9B is nine tenths of its input price, so their games cost the GPU's time.

## The leaderboard's runs

A turn on rtx, one game at a time, the median over each model's turns on the 24 games of dataset revision 75, so the split need not add up to the turn:

| Model | A turn | Comms | Prefill | Decode | Frames while it wrote |
|---|---|---|---|---|---|
| Qwen3.5-0.8B | 0.11 s | 0.03 s | 0.03 s | 0.05 s | 2 |
| Qwen3.5-9B | 0.27 s | 0.03 s | 0.07 s | 0.16 s | 6 |
| Qwen4-35B-A3B | 0.21 s | 0.02 s | 0.11 s | 0.07 s | 5 |
| Inkling 2 Mini | 0.21 s | 0.03 s | 0.05 s | 0.12 s | 5 |
| Nemotron 3 Nano Omni | 0.19 s | 0.02 s | 0.09 s | 0.07 s | 4 |

Each row on the 20 games of dataset revision 81 is the mean of three plays of every game, each with the GPU to itself: the bench of revision 80 on 14 December 2026, whose games are the same but for Summit Rush, played again at its new version, and two of five passes on 15 to 17 December.
The passes in parentheses are left out, not for their scores but because other projects' browser games shared rtx's GPU, and the turns took 8 to 34% longer.
Their jobs are on the Hub as `rev81-r1-`, `rev81-r2-` and `rev81-r3-`.

| Model | Bench of revision 80 | Pass 1 | Pass 2 | Pass 3 | Pass 4 | Pass 5 | Row |
|---|---|---|---|---|---|---|---|
| Qwen3.5-0.8B | 0.000, 0.10 s | (0.001, 0.12 s) | (0.000, 0.12 s) | (0.001, 0.13 s) | 0.005, 0.10 s | 0.001, 0.10 s | 0.002 |
| Qwen3.5-9B | 0.003, 0.29 s | (0.019, 0.36 s) | (0.003, 0.35 s) | (0.004, 0.38 s) | 0.004, 0.28 s | 0.004, 0.28 s | 0.004 |
| Qwen4-35B-A3B | 0.118, 0.20 s | (0.023, 0.26 s) | (0.082, 0.24 s) | 0.113, 0.21 s | 0.145, 0.21 s | | 0.126 |
| Inkling 2 Mini | 0.092, 0.21 s | (0.114, 0.26 s) | (0.079, 0.25 s) | 0.079, 0.21 s | 0.096, 0.21 s | | 0.089 |
| Nemotron 3 Nano Omni | 0.010, 0.19 s | (0.009, 0.24 s) | (0.008, 0.21 s) | 0.009, 0.19 s | 0.017, 0.19 s | | 0.012 |

Each cell is a run's mean performance and its mean turn, the mean over the games of each game's mean.
One game played to 1.0 adds 0.05 to a run's mean, so the runs are too few to tell what the slower turns cost.
Qwen4 played Tide Turn to 1.0 in all three runs that count and in neither left out, and Inkling played Marsh Shot to 1.0 in all five of its runs.
No game that counts had more than 2% of its frames late.

## Traces

Each run gets a folder in `recordings/`, which git ignores:

| File | What it has |
|---|---|
| `instructions.txt` | The instructions with the game's brief |
| `turns.jsonl` | A line a turn: the frames it was asked about and arrived at, its seconds split into comms, prefill and decode, the text sent, the output, its tokens and each token's log-prob |
| `images/` | The frame each turn was asked about |
| `meta.json` | The model, the settings, the effort the template set and the outcome: turns, tokens and the game recording |
| `trajectory.json`, `trace.html` | The game to read |

`recordings/index.jsonl` links each run to its game recording.
