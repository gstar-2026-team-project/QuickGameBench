# claude-agent-sdk

Claude Code, through the Claude Agent SDK, playing with one in-process tool, `act`, from [`game_tools.py`](game_tools.py).
Every built-in Claude Code tool is removed, and the user's own Claude Code settings and connectors are left out, so it sees the game only through `act`.

## Run

Run `uv sync --group agents`, sign in to Claude Code with `claude`, and start the game server in another terminal, then:

```sh
uv run --group agents python solvers/claude-agent-sdk/solver.py http://127.0.0.1:8000 clear-two --model claude-opus-5-5
```

The server, the game and the model default to those shown.
With a Claude subscription, runs count against its usage limits, and the dollar figures printed are estimates at API prices.

## Settings

| Setting | Value | Where |
|---|---|---|
| Thinking | adaptive, at effort `low` | `EFFORT` in `solver.py` |
| Screen | 384×384, half the frame | `IMAGE_SIZE` in `game_tools.py` |
| Longest act | 48 frames, 2 s | `MAX_FRAMES` in `game_tools.py` |
| Instructions | how to play in real time, and `act` | `INSTRUCTIONS` in `game_tools.py` |

The game starts once Claude Code is up, and the first message has the game's brief and screen.
If Claude ends its turn before the game is over, it is told to keep playing.
What it writes besides tool calls goes into the game's recording as notes.

## Harbor

Once, save a Claude OAuth token for the containers, which run Linux and cannot use the Mac's login in its keychain:

```sh
mkdir -p ~/.claude-harbor
claude setup-token
```

Save the token it prints in `~/.claude-harbor/oauth-token`.
Then, with Harbor installed and the tasks made, as [`harbor/README.md`](../../harbor/README.md#run) says, run every model on the leaderboard from the top of the repo:

```sh
harbor run -c solvers/claude-agent-sdk/job.yaml
```

[`job.yaml`](job.yaml) names `claude-opus-5-6`, `claude-opus-5-5`, `claude-sonnet-5-6`, `claude-sonnet-5-5`, `claude-haiku-5-5` and `claude-fable-5-2`, and runs two trials at a time.
For one model, name the agent and the model instead: `harbor run -p tasks -a solvers.claude-agent-sdk.agent:Agent -m claude-haiku-5-5`.

The agent installs `claude-agent-sdk==0.2.182` in the container, from wheels it downloads once into `~/.claude-harbor/wheels`, since a container's network can be far slower than the host's.
It copies the token into the container, and `solver.py --oauth-token-file` gives it to Claude Code.
A trial's cost is the SDK's own estimate at API prices, the last one `solver.py` printed.
The pinned SDK does not know `claude-opus-5-6` or `claude-sonnet-5-6` and prices either as Sonnet, so the agent works out their costs from the session log at the prices in `PRICES` in `agent.py`.

## Traces

Each run gets a folder in `recordings/`, named by its start time in UTC and a hash of the session id, with copies of the session files Claude Code stored, `instructions.txt`, the exact instructions, and `trajectory.json` and `trace.html`, the game to read.

On Harbor, `traces.py --atif` writes the run as the trial's `agent/trajectory.json`, with the images the model saw in `agent/images/` and the session files in `agent/session/`.
Each agent step's message ends with a `<metadata>` block of the seconds the model and the act took and the output tokens, the thinking among them, from the session log, as [`framework/metadata.py`](../../framework/metadata.py) says.
The agent records the effort the model actually ran at, from the session log's API requests, in the trial's agent metadata.
