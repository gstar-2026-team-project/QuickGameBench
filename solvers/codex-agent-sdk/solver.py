"""Play through act using the Codex Python SDK and its bundled runtime.

Usage: uv run --group agents python solvers/codex-agent-sdk/solver.py [server-url] [game] [--model MODEL]
The model defaults to Codex's own. The reasoning effort is EFFORT and the screenshot size IMAGE_SIZE, both in
game_tools.py. No setting is read from the environment.
Authenticate with `codex login` before running. Each invocation plays one game.
"""

import argparse
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from openai_codex import CodexConfig
from openai_codex.async_client import AsyncCodexClient
from openai_codex.generated.v2_all import ConfigReadResponse, ListMcpServerStatusResponse
from openai_codex.models import UnknownNotification

from game_tools import EFFORT, FPS, IMAGE_SIZE, instructions
from traces import RunTrace

from framework.recording import RECORDINGS_DIR  # where a local game server keeps recordings

HERE = Path(__file__).resolve().parent
DISABLED = (
    "shell_tool", "unified_exec", "computer_use", "browser_use", "browser_use_external",
    "in_app_browser", "view_image", "image_generation", "apps", "plugins", "multi_agent",
    "multi_agent_v2", "goals", "skill_search", "tool_suggest", "sleep_tool",
    "ultrafast_mode", "incremental_tools", "memory_tool",
)
START_TIMEOUT = 60
STOP_TIMEOUT = 10


def agent_instructions() -> str:
    dispatch = (
        "Call the game tool from exec, for example:\n"
        'const r = await tools.mcp__game__act({actions: [{keys_down: ["a"], keys_up: ["a"]}, {frames: 5}]});\n'
        'for (const c of r.content ?? []) { if (c.type === "image") image(c); else if (c.type === "text") text(c.text); }\n'
        "tools.mcp__game__act({actions: []}) returns the latest screen the same way."
    )
    return instructions() + "\n\n" + dispatch


def game_arguments(url: str, game: str, model: str, work: Path) -> list[str]:
    """mcp_server.py's settings, passed in its command line."""
    return ["--server", url, "--game", game, "--model", model, "--config", f"effort={EFFORT} image_size={IMAGE_SIZE}",
            "--status", str(work / "status.json"), "--notes", str(work / "notes.jsonl")]


def configuration(work: Path, game_args: list[str], inherited: tuple[str, ...] = ()) -> CodexConfig:
    overrides = [f"features.{feature}=false" for feature in DISABLED]
    overrides += [
        'web_search="disabled"', 'model_provider="openai"',
        'forced_login_method="chatgpt"', 'hooks.enabled=false', 'project_doc_max_bytes=0',
    ]
    for name in inherited:
        overrides.append(f"mcp_servers.{json.dumps(name)}.enabled=false")
    if game_args:
        server = {
            "command": sys.executable,
            "args": [str(HERE / "mcp_server.py"), *game_args],
            "enabled": True,
            "enabled_tools": ["act"],
            "required": True,
            "tool_timeout_sec": 60,
            "default_tools_approval_mode": "approve",
        }
        # Each field is TOML-encoded: JSON strings, numbers, booleans and lists of strings are valid TOML.
        for key, value in server.items():
            overrides.append(f"mcp_servers.game.{key}={json.dumps(value)}")
    return CodexConfig(cwd=str(work), config_overrides=tuple(overrides), client_name="realtime_codex_agent_sdk")


async def preflight(work: Path) -> tuple[str, ...]:
    """Discover inherited server names without starting a game or a model turn."""
    async with AsyncCodexClient(configuration(work, [])) as client:
        await client.initialize()
        account = await client.account_read()
        if account.account is None or account.account.root.type != "chatgpt":
            raise RuntimeError("A ChatGPT subscription login is required. Run `codex login` first.")
        response = await client.request(
            "config/read", {"cwd": str(work), "includeLayers": False}, response_model=ConfigReadResponse,
        )
        effective = response.config.model_dump(mode="json")
        return tuple(effective.get("mcp_servers", {}))


async def check_tools(client: AsyncCodexClient, thread_id: str) -> None:
    tools = set()
    cursor = None
    while True:
        response = await client.request(
            "mcpServerStatus/list", {"threadId": thread_id, "cursor": cursor},
            response_model=ListMcpServerStatusResponse,
        )
        for server in response.data:
            tools.update((server.name, name) for name in server.tools)
            if server.tools_error:
                raise RuntimeError(f"MCP discovery failed for {server.name}: {server.tools_error}")
        cursor = response.next_cursor
        if not cursor:
            break
    if tools != {("game", "act")}:
        raise RuntimeError(f"Expected only game.act, received {sorted(tools)}")


def read_status(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def print_summary(trace: RunTrace, status: dict, exit_code: int) -> None:
    outcome = "Game finished" if exit_code == 0 else "Interrupted" if exit_code == 130 else "Run failed"
    print(f"\n{outcome}: {trace.meta['game']}")
    print(f"  Model:        {trace.meta.get('model') or trace.meta['requested_model']}")
    if status:
        print(f"  Game time:    {status.get('frame', 0) / FPS:.1f}s ({status.get('frame', 0)} frames)")
        print(f"  Tool calls:   {status.get('tool_calls', 0)}")
    else:
        print("  Game:         Did not start")
    print(f"  Total time:   {time.monotonic() - trace.started:.1f}s (including startup and shutdown)")
    if trace.meta.get("error"):
        print(f"  Error:        {trace.meta['error']}")
    if usage := trace.meta.get("usage"):
        print(f"  Tokens:       {usage['inputTokens']:,} input ({usage['cachedInputTokens']:,} cached), {usage['outputTokens']:,} output")
    if recording := status.get("recording"):
        location = f"{recording} (on the game server)"
        if urlsplit(trace.meta["server"]).hostname in {"localhost", "127.0.0.1", "::1"} and (RECORDINGS_DIR / recording).is_dir():
            location = str((RECORDINGS_DIR / recording).resolve())
        print(f"\nGameplay recording: {location}")
    print(f"Conversation files: {trace.folder}", flush=True)
    html_path = trace.folder / "trace.html"
    if html_path.is_file():
        print(f"Trace HTML:         {html_path}", flush=True)


async def monitor_game(path: Path) -> dict:
    deadline = time.monotonic() + START_TIMEOUT
    while True:
        status = read_status(path)
        if status.get("done") or status.get("error"):
            return status
        if not status and time.monotonic() > deadline:
            raise TimeoutError("Codex did not start a game within 60 seconds.")
        await asyncio.sleep(0.25)


async def consume_events(client: AsyncCodexClient, turn_id: str, trace: RunTrace, notes: Path) -> dict:
    said = set()
    while True:
        event = await client.next_turn_notification(turn_id)
        if isinstance(event.payload, UnknownNotification):
            params = event.payload.params
        else:
            params = event.payload.model_dump(mode="json", by_alias=True, exclude_none=True)
        trace.event(event.method, params)
        item = params.get("item", {})
        if event.method == "item/started" and item.get("type") == "mcpToolCall":
            detail = ""
            if item.get("tool") == "act":
                count = len((item.get("arguments") or {}).get("actions", []))
                detail = f" ({count} frame actions, {count / FPS:.1f}s)"
            print(f"[{time.monotonic() - trace.started:6.1f}s] {item.get('tool')}{detail}", flush=True)
        if event.method == "item/completed" and item.get("type") == "mcpToolCall":
            for block in (item.get("result") or {}).get("content", []):
                if block.get("type") == "text" and block.get("text", "").strip():
                    print(f"           {block['text'].strip().splitlines()[-1]}", flush=True)
        if event.method == "item/completed" and item.get("type") == "agentMessage":
            text = item.get("text", "").strip()
            if text and item["id"] not in said:
                said.add(item["id"])
                with notes.open("a") as stream:
                    stream.write(json.dumps(text) + "\n")
                print(f"  codex: {text[:200]}", flush=True)
        if event.method == "turn/completed":
            return params["turn"]


async def run_turn(client: AsyncCodexClient, thread_id: str, trace: RunTrace, work: Path) -> dict:
    game = asyncio.create_task(monitor_game(work / "status.json"))
    prompt = "The game has started. Play now with the game tools."
    events = turn_id = None
    try:
        while True:
            response = await client.turn_start(thread_id, prompt, {"effort": EFFORT})
            turn_id = response.turn.id
            events = asyncio.create_task(consume_events(client, turn_id, trace, work / "notes.jsonl"))
            finished, _ = await asyncio.wait({events, game}, return_when=asyncio.FIRST_COMPLETED)
            if events not in finished:  # the game ended first
                status = game.result()
                await asyncio.wait_for(client.turn_interrupt(thread_id, turn_id), STOP_TIMEOUT)
                await asyncio.wait_for(asyncio.shield(events), STOP_TIMEOUT)
                break
            turn = events.result()
            if turn.get("status") == "failed":
                raise RuntimeError(f"Codex turn failed: {turn.get('error')}")
            try:
                status = await asyncio.wait_for(asyncio.shield(game), 0.5)
                break
            except TimeoutError:
                # Codex ended its turn with the game still running, so it is told to keep playing.
                prompt = "The game is still running. Keep playing."
        if status.get("error"):
            raise RuntimeError(status["error"])
        return status
    finally:
        if events is not None and not events.done():
            try:
                await asyncio.wait_for(client.turn_interrupt(thread_id, turn_id), STOP_TIMEOUT)
            except Exception:
                pass  # Closing the SDK below also terminates an unresponsive runtime.
        tasks = [task for task in (events, game) if task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def play(url: str, game: str, model: str | None = None) -> int:
    prompt = agent_instructions()
    trace = RunTrace(game, url, prompt, model, EFFORT, IMAGE_SIZE)
    status = {}
    exit_code = 0
    print(f"Codex SDK | {game} | {url}", flush=True)
    print(f"Requested model: {trace.meta['requested_model']} | Effort: {trace.meta['effort']} | Image: {trace.meta['image_size']}px", flush=True)
    print("Checking login and starting Codex...", flush=True)
    try:
        with tempfile.TemporaryDirectory(prefix="codex-agent-sdk-") as temporary:
            work = Path(temporary)
            inherited = await asyncio.wait_for(preflight(work), START_TIMEOUT)
            game_args = game_arguments(url, game, trace.meta["requested_model"], work)
            async with AsyncCodexClient(configuration(work, game_args, inherited)) as client:
                metadata = await asyncio.wait_for(client.initialize(), START_TIMEOUT)
                trace.meta["runtime"] = metadata.model_dump(mode="json", by_alias=True)
                response = await asyncio.wait_for(client.thread_start({
                    "cwd": str(work), "model": model,
                    "modelProvider": "openai", "sandbox": "read-only", "approvalPolicy": "never",
                    "ephemeral": False, "baseInstructions": prompt, "developerInstructions": "",
                    "config": {"model_reasoning_effort": EFFORT, "service_tier": "default"},
                }), START_TIMEOUT)
                trace.thread(response.thread)
                trace.meta["model"] = response.model
                await asyncio.wait_for(check_tools(client, response.thread.id), START_TIMEOUT)
                print(f"Ready: {response.model}. Game tools verified. Waiting for Codex's first move...", flush=True)
                try:
                    status = await run_turn(client, response.thread.id, trace, work)
                finally:
                    status = read_status(work / "status.json")
                    # The SDK's thread metadata gives the real session path, including custom CODEX_HOME.
                    refreshed = await asyncio.wait_for(client.thread_read(response.thread.id), STOP_TIMEOUT)
                    trace.thread(refreshed.thread)
                    trace.save_rollout()
    except asyncio.CancelledError:
        trace.meta["error"] = "Interrupted by the user."
        exit_code = 130
    except Exception as error:
        trace.meta["error"] = f"{type(error).__name__}: {error}"
        exit_code = 1
    finally:
        trace.finish(status, exit_code)
        print_summary(trace, status, exit_code)
    return exit_code


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Play one game with Codex through its Python SDK.")
    parser.add_argument("server", nargs="?", default="http://127.0.0.1:8000", help="the game server's URL")
    parser.add_argument("game", nargs="?", default="clear-two")
    parser.add_argument("--model", help="the Codex model, Codex's own default if left out")
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = arguments()
    sys.exit(asyncio.run(play(args.server, args.game, args.model)))
