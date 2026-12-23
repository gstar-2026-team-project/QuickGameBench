"""The game tool (act) as a stdio MCP server, for agents that take MCP servers, like Codex.

Started by solvers/codex-agent-sdk/solver.py, which passes the game as arguments in the server's config:
  --server (server URL), --game, --model and --config (optional, for the recording), --status (where frame,
  done and the recording id are written as JSON, so the launcher can stop the agent when the game ends), --notes
  (JSON lines of the agent's own words, which the launcher appends and this server records as notes).
stdout carries the MCP protocol, so nothing else may print to it.
"""

import argparse
import atexit
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import Image, MCPServer
from pydantic import BaseModel, Field

from game_tools import MAX_FRAMES, EnvironmentConfig, GameTools, RemoteSession, SolverConfig, instructions  # noqa: E402

URL = "http://127.0.0.1:8000"
GAME = "clear-two"
STATUS: str | None = None
NOTES: str | None = None

solver = SolverConfig(name="codex-agent-sdk")
server = MCPServer("game", instructions=instructions())
session: RemoteSession | None = None
tools: GameTools | None = None
tool_calls = 0
status_lock = threading.Lock()


def configure(argv: list[str] | None = None) -> None:
    """The game and the files to share with the launcher, from the arguments solver.py gives."""
    global URL, GAME, STATUS, NOTES
    parser = argparse.ArgumentParser(description="The game tool act as a stdio MCP server.")
    parser.add_argument("--server", default=URL, help="the game server's URL")
    parser.add_argument("--game", default=GAME)
    parser.add_argument("--model", help="the model, for the recording")
    parser.add_argument("--config", help="the solver's settings, for the recording")
    parser.add_argument("--status", help="where frame, done and the recording id are written as JSON")
    parser.add_argument("--notes", help="JSON lines of the agent's own words, recorded as notes")
    args = parser.parse_args(argv)
    URL, GAME, STATUS, NOTES = args.server, args.game, args.status, args.notes
    for key, value in (("main_model", args.model), ("config_string", args.config)):
        if value:
            solver[key] = value


def game() -> GameTools:
    """Start the game on the first tool call, once Codex is up and ready to play, not while it starts."""
    global session, tools
    if tools is None:
        session = RemoteSession(URL, solver, EnvironmentConfig(game=GAME))
        session.wait_for_frame(-1, 60)
        tools = GameTools(session)
        atexit.register(session.close)
        update_status()
        threading.Thread(target=write_status, daemon=True).start()
        threading.Thread(target=record_notes, daemon=True).start()
    return tools


def update_status() -> None:
    if not STATUS or session is None:
        return
    data = {"frame": session.frame_index, "done": session.done,
            "recording": session.start_info.get("recording"), "tool_calls": tool_calls,
            "error": str(session.error) if session.error else None}
    with status_lock:
        path = Path(STATUS)
        pending = path.with_suffix(".tmp")
        pending.write_text(json.dumps(data))
        pending.replace(path)


def write_status() -> None:
    while True:
        update_status()
        if session.done:
            return
        time.sleep(0.2)


def read_notes(path: Path, offset: int) -> tuple[list[str], int]:
    """Keep an incomplete last line for the next poll."""
    if not path.exists():
        return [], offset
    with path.open("rb") as stream:
        stream.seek(offset)
        content = stream.read()
    complete = content.rfind(b"\n") + 1
    return [json.loads(line) for line in content[:complete].splitlines()], offset + complete


def record_notes() -> None:
    """Codex's own words reach the launcher, not this server, so they come through the notes file."""
    offset = 0
    while NOTES and not session.done:
        lines, offset = read_notes(Path(NOTES), offset)
        for line in lines:
            tools.note(line)
        time.sleep(0.2)



class GameAction(BaseModel):
    """One action, as framework/DESIGN.md defines it, lasting the frames it names. Every field is optional."""

    cursor: list[float] | None = Field(None, min_length=2, max_length=2, description="Mouse position [x, y] in image pixels")
    keys_down: list[str] | None = Field(None, description="Keys pressed this frame (any KeyboardEvent.key name)")
    keys_up: list[str] | None = Field(None, description="Keys released this frame")
    mouse_down: list[Literal["left", "middle", "right"]] | None = Field(None, description="Mouse buttons pressed this frame")
    mouse_up: list[Literal["left", "middle", "right"]] | None = Field(None, description="Mouse buttons released this frame")
    frames: int | None = Field(None, ge=1, le=MAX_FRAMES, description="How many frames the action lasts, 1 if left out: its input applies on the first, and held keys and buttons stay held")


def reply(png_text: tuple[bytes, str]) -> list[Any]:
    image, text = png_text
    return [Image(data=image, format="png"), text]


# structured_output=False: the result is an image plus text, not JSON.
@server.tool(
    description=(
        "Apply a list of actions in order, then see the screen afterwards. An action has optional "
        "cursor [x, y], keys_down, keys_up, mouse_down, mouse_up and frames, how many frames it lasts; "
        "any key works; an empty list returns the latest screen."
    ),
    structured_output=False,
)
async def act(
    actions: list[GameAction] = Field(max_length=MAX_FRAMES),
):
    global tool_calls
    active = game()
    tool_calls += 1
    try:
        return reply(await active.act([a.model_dump(exclude_none=True) for a in actions]))
    finally:
        update_status()

if __name__ == "__main__":
    configure()
    server.run("stdio")
