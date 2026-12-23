"""A solver for any game: gpt-realtime-2.1-mini through OpenAI's Realtime API, over one WebSocket, playing with one tool.

The model gets the game tool from act_tool.py (act) as a function tool, and must call it in every reply. The session's
output is text, never audio. Each act runs as soon as its arguments are complete, while the rest of the reply streams
in. Its result goes back as the call's output, and the screen afterwards as a user message with the image, before the
next reply is asked for. The conversation keeps the instructions, the game's brief and every call, but only the last
KEEP screens: older ones are deleted, so each reply reads a short conversation.

Usage:
  uv run python solvers/openai-realtime/solver.py [server-url] [game] [--model MODEL] [--api-key-file FILE]
The model defaults to gpt-realtime-2.1-mini, and the key file to ~/.openai-realtime/api-key, which holds an OpenAI API
key. The reasoning effort is EFFORT, below, and the screen size IMAGE_SIZE in act_tool.py. No setting is read from the
environment.
"""

import argparse
import asyncio
import base64
import json
import time
from pathlib import Path

from websockets.asyncio.client import connect

from act_tool import ACT_SCHEMA, FPS, IMAGE_SIZE, EnvironmentConfig, GameTools, RemoteSession, SolverConfig, instructions, parse  # noqa: E402
from traces import Run  # noqa: E402

MODEL = "gpt-realtime-2.1-mini"  # the model when --model is not given
API_KEY_FILE = "~/.openai-realtime/api-key"
URL = "wss://api.openai.com/v1/realtime"
EFFORT = "minimal"  # the reasoning effort: as fast as "none", about 0.3 s faster a reply than the API's default, "low"
KEEP = 1  # the screens the conversation keeps, the newest ones: with older ones in it too, its clicks land further off
RETRIES = 5  # replies in a row that may fail, from a rate limit or a server error, before the run stops
RETRY_WAIT = 1.0  # seconds before a failed reply is asked for again
# USD per million tokens for gpt-realtime-2.1-mini: text input, cached text input, image input, cached image input, and
# output, reasoning included. From https://developers.openai.com/api/docs/models/gpt-realtime-2.1-mini on 2026-12-04.
PRICES = {"gpt-realtime-2.1-mini": (0.60, 0.06, 0.80, 0.08, 2.40)}
ACT_DESCRIPTION = 'Apply actions such as "click 120 340; wait 6", each lasting the frames it names. The screen afterwards follows as a user message.'


def add(total: dict, usage: dict) -> dict:
    """The sum of two usage records, field by field, nested ones included."""
    for key, value in usage.items():
        if isinstance(value, dict):
            total[key] = add(total.get(key) or {}, value)
        elif isinstance(value, (int, float)):
            total[key] = total.get(key, 0) + value
    return total


def cost_usd(model: str, usage: dict) -> float | None:
    """The cost of a usage record at OpenAI's prices, or None for a model with no price here. Output has no audio."""
    if model not in PRICES:
        return None
    text, cached_text, image, cached_image, output = PRICES[model]
    details = usage.get("input_token_details") or {}
    cached = details.get("cached_tokens_details") or {}
    return ((details.get("text_tokens", 0) - cached.get("text_tokens", 0)) * text + cached.get("text_tokens", 0) * cached_text
            + (details.get("image_tokens", 0) - cached.get("image_tokens", 0)) * image + cached.get("image_tokens", 0) * cached_image
            + usage.get("output_tokens", 0) * output) / 1e6


class Realtime:
    """One Realtime session: every event sent, and every one received but the streamed deltas, goes to the run's trace."""

    def __init__(self, ws, run):
        self.ws = ws
        self.run = run
        self.usage: dict = {}  # the sum of every reply's usage
        self.replies = 0
        self.failed = 0  # replies that failed, in all
        self.shown = 0  # screens shown, in all
        self.screens: list[str] = []  # the ids of the screens still in the conversation, oldest first

    async def send(self, event: dict) -> None:
        self.run.event("sent", event)
        await self.ws.send(json.dumps(event))

    async def receive(self, session=None) -> dict | None:
        """The next event, or None once the game is over, checked every 0.2 s while waiting."""
        while True:
            if session is not None and session.done:
                return None
            try:
                event = json.loads(await asyncio.wait_for(self.ws.recv(), 0.2))
            except TimeoutError:
                continue
            if not event["type"].endswith(".delta"):
                self.run.event("received", event)
                return event

    async def configure(self, model: str, prompt: str) -> None:
        """Text output, the one tool, which every reply must call, the reasoning effort, and no voice activity detection."""
        tool = {"type": "function", "name": "act", "description": ACT_DESCRIPTION, "parameters": ACT_SCHEMA}
        await self.send({"type": "session.update", "session": {
            "type": "realtime", "model": model, "instructions": prompt, "output_modalities": ["text"],
            "tools": [tool], "tool_choice": "required", "reasoning": {"effort": EFFORT},
            "audio": {"input": {"turn_detection": None}}}})
        while (event := await self.receive())["type"] != "session.updated":
            if event["type"] == "error":
                raise RuntimeError(f"the Realtime API rejected the session: {event['error'].get('message')}")

    async def say(self, text: str) -> None:
        await self.send({"type": "conversation.item.create", "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}})

    async def show(self, image: bytes, frame: int) -> None:
        """Add a screen to the conversation, and delete the oldest once there are more than KEEP."""
        self.shown += 1
        item = f"screen_{self.shown:04d}"  # its own id, so it can be deleted without waiting for the server's
        url = "data:image/png;base64," + base64.b64encode(image).decode("ascii")
        await self.send({"type": "conversation.item.create", "item": {"id": item, "type": "message", "role": "user", "content": [
            {"type": "input_text", "text": f"The screen at frame {frame}:"}, {"type": "input_image", "image_url": url}]}})
        self.screens.append(item)
        while len(self.screens) > KEEP:
            await self.send({"type": "conversation.item.delete", "item_id": self.screens.pop(0)})

    async def reply(self, tools: GameTools, session: RemoteSession, started: float) -> tuple[list[tuple[str, str]], bytes | None] | None:
        """Ask for a reply and act on each call in it as soon as its arguments are complete.

        Returns each call's id and output, and the screen after the last act, or None if the game ended first. A reply
        that fails is asked for again, up to RETRIES times in a row.
        """
        failures = 0
        while True:
            asked = time.monotonic()
            await self.send({"type": "response.create"})
            outputs: list[tuple[str, str]] = []
            image = None
            replying = False  # whether the reply has started: an error before it means the request was rejected
            while True:
                event = await self.receive(session)
                if event is None:
                    await self.cancel(replying)
                    return None
                kind = event["type"]
                if kind == "response.created":
                    replying = True
                elif kind == "error":
                    if not replying:
                        raise RuntimeError(f"the Realtime API rejected the request: {event['error'].get('message')}")
                    print(f"  realtime error: {event['error'].get('message')}")
                elif kind == "response.function_call_arguments.done":
                    latency = time.monotonic() - asked
                    print(f"[{time.monotonic() - started:6.1f} s, frame {session.frame_index:4d}] {event['name']} {event['arguments']}  ({latency:.2f} s)")
                    image, output = await self.call(tools, event["name"], event["arguments"])
                    outputs.append((event["call_id"], output))
                elif kind == "response.output_text.done" and event.get("text", "").strip():
                    tools.note(event["text"])  # its words go into the recording as notes
                    print(f"  model: {event['text'].strip()[:200]}")
                elif kind == "response.done":
                    response = event["response"]
                    self.usage = add(self.usage, response.get("usage") or {})
                    self.replies += 1
                    if response["status"] != "failed" or outputs:
                        return outputs, image
                    self.failed += 1
                    failures += 1
                    error = ((response.get("status_details") or {}).get("error") or {})
                    print(f"  reply failed: {error.get('code')} {error.get('message')}")
                    if failures >= RETRIES:
                        raise RuntimeError(f"{RETRIES} replies in a row failed, the last with {error.get('code')}: {error.get('message')}")
                    await asyncio.sleep(RETRY_WAIT)
                    break

    async def call(self, tools: GameTools, name: str, arguments: str) -> tuple[bytes | None, str]:
        """Run one call: the screen after it, if it acted, and its output."""
        try:
            text = json.loads(arguments)["actions"] if name == "act" else None
            if not isinstance(text, str):
                raise ValueError('act takes {"actions": "click 120 340; wait 6"}')
            actions, problems = parse(text)
            image, output = await tools.act(actions)
            return image, (f"Left out {'; '.join(problems)}. " if problems else "") + output
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            return None, f"error: {e}. {tools.observation()[1]}"

    async def cancel(self, replying: bool) -> None:
        """Stop a reply still running, and wait a little for its usage, so the cost counts it."""
        if not replying:
            return
        await self.send({"type": "response.cancel"})
        try:
            async with asyncio.timeout(3):
                while (event := await self.receive())["type"] != "response.done":
                    pass
            self.usage = add(self.usage, event["response"].get("usage") or {})
            self.replies += 1
        except TimeoutError:
            print("  the last reply's usage did not come within 3 s, so the cost leaves it out")


async def turns(api: Realtime, tools: GameTools, session: RemoteSession, started: float) -> None:
    """Play until the game is over: the opening, then one reply after another, each followed by its outputs and the screen."""
    image, text = tools.observation()
    await api.say(f"The game has started. Play now.\n{text}")  # it holds the brief, so it stays in the conversation
    await api.show(image, session.frame_index)
    while not session.done:
        replied = await api.reply(tools, session, started)
        if replied is None:
            return
        outputs, image = replied
        for call_id, output in outputs:
            await api.send({"type": "conversation.item.create", "item": {"type": "function_call_output", "call_id": call_id, "output": output}})
        if session.done:
            return
        if not outputs:  # tool_choice is required, so a reply without a call is a reply cut short
            await api.say(f"The game is still running. Keep playing. {tools.observation()[1]}")
        await api.show(image if image is not None else tools.observation()[0], session.frame_index)


async def play(url: str, game: str, model: str = MODEL, api_key_file: str = API_KEY_FILE) -> None:
    api_key = Path(api_key_file).expanduser().read_text().strip()
    prompt = instructions()
    started, started_wall = time.monotonic(), time.time()
    config = f"effort={EFFORT} image_size={IMAGE_SIZE} keep={KEEP} screens, text output, tool_choice=required"
    solver = SolverConfig(name="openai-realtime", main_model=model, config_string=config)
    run = Run(started_wall, model, config, prompt)
    # The session is set up before the game starts, so the game does not run while it connects.
    async with connect(f"{URL}?model={model}", additional_headers={"Authorization": f"Bearer {api_key}"}, max_size=None) as ws:
        api = Realtime(ws, run)
        while (event := await api.receive())["type"] != "session.created":
            if event["type"] == "error":
                raise RuntimeError(f"the Realtime API refused the connection: {event['error'].get('message')}")
        await api.configure(model, prompt)
        with RemoteSession(url, solver, EnvironmentConfig(game=game)) as session:
            await asyncio.to_thread(session.wait_for_frame, -1, 60)
            await turns(api, GameTools(session), session, started)
    usage = api.usage
    cost = cost_usd(model, usage)
    details = usage.get("input_token_details") or {}
    print(f"game over after {session.frame_index / FPS:.1f} s of game time ({api.replies} replies, {api.failed} failed)")
    print(f"tokens: {usage.get('input_tokens', 0)} input ({details.get('image_tokens', 0)} image, {details.get('cached_tokens', 0)} cached), "
          f"{usage.get('output_tokens', 0)} output ({(usage.get('output_token_details') or {}).get('reasoning_tokens', 0)} reasoning)"
          + (f", ${cost:.4f} at OpenAI's price" if cost is not None else ""))
    recording = session.start_info.get("recording")
    if recording:
        print(f"recording: {recording}")
    outcome = {"game": game, "replies": api.replies, "failed_replies": api.failed, "usage": usage,
               "cost_usd": round(cost, 6) if cost is not None else None}
    trace = run.finish(recording, outcome)
    print(f"trace: {trace}")
    if (trace / "trace.html").is_file():
        print(f"html: {trace / 'trace.html'}")


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Play one game with gpt-realtime-2.1-mini through OpenAI's Realtime API.")
    parser.add_argument("server", nargs="?", default="http://127.0.0.1:8000", help="the game server's URL")
    parser.add_argument("game", nargs="?", default="clear-two")
    parser.add_argument("--model", default=MODEL, help=f"the model, {MODEL} if left out")
    parser.add_argument("--api-key-file", default=API_KEY_FILE, help=f"a file holding an OpenAI API key, {API_KEY_FILE} if left out")
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = arguments()
    asyncio.run(play(args.server, args.game, args.model, args.api_key_file))
