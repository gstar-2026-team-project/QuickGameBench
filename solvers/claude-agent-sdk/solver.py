"""A solver for any game: a Claude Code agent (the Claude Agent SDK) playing through the interface.

The agent gets the game tool from game_tools.py (act) as an in-process MCP
tool. Every built-in Claude Code tool is removed, so it cannot take screenshots, run commands
or read files: it sees the game only through the interface.

Usage:
  uv run --group agents python solvers/claude-agent-sdk/solver.py [server-url] [game] [--model MODEL] [--oauth-token-file FILE]
The model defaults to claude-opus-5-5. The thinking effort is EFFORT, below, given to the SDK, and the
screenshot size is IMAGE_SIZE in game_tools.py. No setting is read from the environment.
Uses the logged-in Claude Code (`claude` on PATH), or the OAuth token from `claude setup-token` in the
file given, which the Harbor agent gives. With a Claude subscription, runs count against its usage
limits and the dollar figures printed are estimates.
"""

import argparse
import asyncio
import base64
import json
import time
from pathlib import Path
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
    create_sdk_mcp_server,
    tool,
)

from game_tools import ACT_SCHEMA, FPS, IMAGE_SIZE, EnvironmentConfig, GameTools, RemoteSession, SolverConfig, instructions  # noqa: E402
from traces import save_claude_code  # noqa: E402

# The thinking effort, set here and not from the environment: Claude Code exports its own session's effort to every
# command it runs as CLAUDE_EFFORT, so a variable of that name made runs started from a Claude Code session use its xhigh.
EFFORT = "low"
MODEL = "claude-opus-5-5"  # the model when --model is not given


def result(png_text: tuple[bytes, str]) -> dict[str, Any]:
    image, text = png_text
    return {"content": [{"type": "image", "data": base64.b64encode(image).decode("ascii"), "mimeType": "image/png"}, {"type": "text", "text": text}]}


def build_server(game: dict[str, GameTools]):
    """The game tool; game["tools"] is set once the game starts, after Claude Code is up."""
    @tool("act", "Apply a list of actions (cursor, keys and mouse buttons down and up), each lasting the frames it names, then see the screen afterwards.", ACT_SCHEMA)
    async def act(args: dict[str, Any]) -> dict[str, Any]:
        return result(await game["tools"].act(args.get("actions", [])))

    return create_sdk_mcp_server(name="game", version="1.0.0", tools=[act])


async def opening(tools: GameTools):
    """The first message: the game has started, with its brief and the screen."""
    image, text = tools.observation()
    content = [{"type": "text", "text": f"The game has started. Play now.\n{text}"},
               {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(image).decode("ascii")}}]
    yield {"type": "user", "message": {"role": "user", "content": content}, "parent_tool_use_id": None}


async def responses(client: ClaudeSDKClient, session: RemoteSession):
    """Every message of the run; if Claude ends its turn before the game is over, tell it to keep playing."""
    while True:
        async for message in client.receive_response():
            yield message
        if session.done:
            return
        await client.query("The game is still running. Keep playing.")


async def play(url: str, game: str, model: str = MODEL, oauth_token_file: str | None = None) -> None:
    prompt = instructions()
    started = time.monotonic()
    started_wall = time.time()
    effort = EFFORT
    config = f"effort={effort} thinking=adaptive image_size={IMAGE_SIZE}"
    solver = SolverConfig(name="claude-agent-sdk", main_model=model, config_string=config)
    game_tools: dict[str, GameTools] = {}
    options = ClaudeAgentOptions(
        model=model,
        effort=effort,
        thinking={"type": "adaptive"},  # Opus 5.5 and Fable 5.x cannot turn thinking off
        system_prompt=prompt,
        tools=[],  # no built-in tools: no screenshots, shell or files, only the interface
        mcp_servers={"game": build_server(game_tools)},
        allowed_tools=["mcp__game__act"],
        setting_sources=[],  # ignore the user's own Claude Code settings
        strict_mcp_config=True,  # only the game tools: without it, the account's claude.ai connectors add about 160k tokens a turn
        max_turns=400,
        # The token is given to the Claude Code process only, which reads it from its environment: it has no file form.
        env={"CLAUDE_CODE_OAUTH_TOKEN": Path(oauth_token_file).read_text().strip()} if oauth_token_file else {},
    )
    calls = 0
    session_id = None
    # Claude Code takes a few seconds to start, so the game starts only once it is up.
    async with ClaudeSDKClient(options=options) as client:
        with RemoteSession(url, solver, EnvironmentConfig(game=game)) as session:
            await asyncio.to_thread(session.wait_for_frame, -1, 60)
            tools = game_tools["tools"] = GameTools(session)
            await client.query(opening(tools))

            async def stop_when_done():
                while not session.done:
                    await asyncio.sleep(0.2)
                await client.interrupt()

            watcher = asyncio.create_task(stop_when_done())
            try:
                async for message in responses(client, session):
                    if isinstance(message, AssistantMessage):
                        for block in message.content:
                            if isinstance(block, ToolUseBlock):
                                calls += 1
                                print(f"[{time.monotonic() - started:6.1f} s, frame {session.frame_index:4d}] {block.name.split('__')[-1]} {json.dumps(block.input) if block.input else ''}")
                            elif isinstance(block, TextBlock) and block.text.strip():
                                tools.note(block.text)  # its words go into the recording as notes
                                print(f"  claude: {block.text.strip()[:200]}")
                    elif isinstance(message, ResultMessage):
                        session_id = message.session_id
                        cost = getattr(message, "total_cost_usd", None)
                        print(f"agent turn ended: {message.subtype}" + (f", about ${cost:.4f} at API prices so far" if cost else ""))
                        if message.subtype != "success" and not session.done:
                            break  # turn limit reached, or an error
            finally:
                watcher.cancel()
    print(f"game over after {session.frame_index / FPS:.1f} s of game time ({calls} tool calls)")
    recording = session.start_info.get("recording")
    if recording:
        print(f"recording: {recording}")
    trace = save_claude_code(session_id, recording, started_wall, prompt) if session_id else None
    print(f"conversation: {trace}" if trace else "conversation: not found")
    if trace and (trace / "trace.html").is_file():
        print(f"html: {trace / 'trace.html'}")


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Play one game with a Claude Code agent.")
    parser.add_argument("server", nargs="?", default="http://127.0.0.1:8000", help="the game server's URL")
    parser.add_argument("game", nargs="?", default="clear-two")
    parser.add_argument("--model", default=MODEL, help=f"the Claude model, {MODEL} if left out")
    parser.add_argument("--oauth-token-file", help="a file holding the OAuth token from `claude setup-token`, else Claude Code's own login")
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = arguments()
    asyncio.run(play(args.server, args.game, args.model, args.oauth_token_file))
