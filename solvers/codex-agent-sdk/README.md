# codex-agent-sdk

Codex, through its Python SDK and the runtime it bundles, playing with one tool, `act`, which [`mcp_server.py`](mcp_server.py) serves.
It calls `act` from Codex's JavaScript `exec`, where it can also write and run code of its own, while web search and its other built-in tools, such as the shell and the browser, are off, as `DISABLED` in `solver.py` lists them.
Before the first model turn it checks that `act` is its only MCP tool.

## Run

Run `uv sync --group agents`, sign in with `codex login`, which needs a ChatGPT subscription, and start the game server in another terminal, then:

```sh
uv run --group agents python solvers/codex-agent-sdk/solver.py http://127.0.0.1:8000 clear-two --model gpt-6.2-sol
```

The server and the game default to those shown, and the model to Codex's own.

## Settings

| Setting | Value | Where |
|---|---|---|
| Reasoning effort | `low` | `EFFORT` in `game_tools.py` |
| Screen | 384×384, half the frame | `IMAGE_SIZE` in `game_tools.py` |
| Longest act | 48 frames, 2 s | `MAX_FRAMES` in `game_tools.py` |
| Instructions | how to play in real time, and how to call `act` from `exec` | `INSTRUCTIONS` in `game_tools.py`, `agent_instructions` in `solver.py` |

`solver.py` gives `mcp_server.py` the game and its settings as command-line arguments in Codex's MCP server config, and turns off every MCP server of the user's own Codex config.
The game starts on the first `act` call, and a run whose game has not started within 60 seconds fails.
If Codex ends its turn before the game is over, it is told to keep playing.
What it writes besides tool calls goes into the game's recording as notes.

## Harbor

Once, make a Codex login of Harbor's own:

```sh
mkdir -p ~/.codex-harbor
CODEX_HOME=~/.codex-harbor codex login
```

`CODEX_HOME` is Codex's own setting for where `codex login` saves the login, not a setting of this solver.
The agent never uses your usual `~/.codex`, since a container that refreshes a shared login can sign the original out.
Each teammate uses their own account, and the login is copied only into that person's containers.
Once the login is a day old, the agent renews it on the host with your `codex` command, so no container has to: a container's renewal would retire the refresh token left in `~/.codex-harbor`.
Then, with Harbor installed and the tasks made, as [`harbor/README.md`](../../harbor/README.md#run) says, run every model on the leaderboard from the top of the repo:

```sh
harbor run -c solvers/codex-agent-sdk/job.yaml
```

[`job.yaml`](job.yaml) names `gpt-6.2-sol`, `gpt-6.3-astra`, `gpt-6.1-terra` and `gpt-6-luna`, and runs two trials at a time.
For one model, name the agent and the model instead: `harbor run -p tasks -a solvers.codex-agent-sdk.agent:Agent -m gpt-6.2-sol`.
The agent installs Node.js, `openai-codex==0.177.4`, with its bundled runtime, and `mcp==2.3.0` in the container.

## Traces

Each run gets a folder in `recordings/`, named by its start time in UTC, with `events.jsonl`, the SDK's events, `instructions.txt`, the exact instructions, `meta.json`, the run's settings and outcome, Codex's session rollout, and `trajectory.json` and `trace.html`, the game to read.
A failed run keeps its partial diagnostics there.

On Harbor, `traces.py --atif` writes the run as the trial's `agent/trajectory.json`, with the images the model saw in `agent/images/` and the run's folder in `agent/session/`.
Its tool calls are `exec` calls, each with the JavaScript it ran as its `code`.
Each agent step's message ends with a `<metadata>` block of the seconds the model and the act took and the output tokens, the reasoning among them as thinking, from the rollout, as [`framework/metadata.py`](../../framework/metadata.py) says.
The agent records the effort the model actually ran at, from the rollout's turn context, in the trial's agent metadata.
