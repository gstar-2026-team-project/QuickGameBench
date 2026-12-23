"""Tests of what is particular to this solver: the Realtime session's events, the screens it keeps, its cost and its trace.

A fake WebSocket answers each response.create with the events scripted for it, and a fake game session steps a frame
each time one is waited for.
"""

import asyncio
import base64
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent


@pytest.fixture
def modules(monkeypatch):
    """This folder's modules, loaded by their paths, since another folder's module of the same name can be on sys.path."""
    loaded = {}
    for name in ("act_tool", "traces", "solver"):
        spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, module)
        spec.loader.exec_module(module)
        loaded[name] = module
    loaded["solver"].RETRY_WAIT = 0
    return loaded


class Socket:
    """Answers each response.create with the next scripted reply, and a response.cancel with a cancelled reply."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.sent = []
        self.queue = asyncio.Queue()

    async def send(self, text):
        event = json.loads(text)
        self.sent.append(event)
        if event["type"] == "response.create":
            for reply_event in self.replies.pop(0):
                self.queue.put_nowait(reply_event)
        elif event["type"] == "response.cancel":
            self.queue.put_nowait(done("cancelled", [], 7))

    async def recv(self):
        return json.dumps(await self.queue.get())


class Game:
    """A game that steps a frame each time one is waited for, and ends at frame `end`."""

    brief = "Click each circle."

    def __init__(self, end):
        self.end = end
        self.frame_index = 0
        self.done = False
        self.sent = []

    def latest_frame(self):
        return np.zeros((768, 768, 3), dtype=np.uint8)

    def wait_for_frame(self, after, timeout=None):
        self.frame_index = after + 1
        self.done = self.frame_index >= self.end
        return self.frame_index

    def act(self, action, notes=None):
        self.sent.append((action, notes))


class Trace:
    def event(self, direction, event):
        pass


USAGE = {"input_tokens": 600, "output_tokens": 50, "input_token_details": {"text_tokens": 400, "image_tokens": 200, "cached_tokens": 300,
                                                                            "cached_tokens_details": {"text_tokens": 300, "image_tokens": 0}},
         "output_token_details": {"text_tokens": 50, "reasoning_tokens": 20}}


def done(status, output, output_tokens=50):
    return {"type": "response.done", "response": {"status": status, "output": output, "usage": {**USAGE, "output_tokens": output_tokens}}}


def call(call_id, actions):
    arguments = json.dumps({"actions": actions})
    return [{"type": "response.created"},
            {"type": "response.function_call_arguments.done", "call_id": call_id, "name": "act", "arguments": arguments},
            done("completed", [{"type": "function_call", "call_id": call_id, "name": "act", "arguments": arguments}])]


def summary(sent):
    """Each event sent, in short: its type, and the item's id or kind."""
    names = []
    for event in sent:
        item = event.get("item") or {}
        names.append(" ".join(filter(None, [event["type"], item.get("id") or item.get("type"), event.get("item_id")])))
    return names


def play(modules, replies, end):
    solver = modules["solver"]
    socket, game = Socket(replies), Game(end)
    api = solver.Realtime(socket, Trace())
    asyncio.run(solver.turns(api, modules["act_tool"].GameTools(game), game, 0.0))
    return api, socket, game


def test_each_reply_is_followed_by_its_output_and_the_newest_screen_alone(modules):
    replies = [call("call_1", "click 100 100"), call("call_2", "wait 5"), call("call_3", "wait 48")]
    _, socket, game = play(modules, replies, end=40)
    assert summary(socket.sent)[:9] == [
        "conversation.item.create message", "conversation.item.create screen_0001", "response.create",
        "conversation.item.create function_call_output", "conversation.item.create screen_0002", "conversation.item.delete screen_0001", "response.create",
        "conversation.item.create function_call_output", "conversation.item.create screen_0003"]
    opening = socket.sent[0]["item"]["content"][0]["text"]
    assert "Click each circle." in opening  # the brief, in a message that stays when its screen goes
    outputs = [e["item"]["output"] for e in socket.sent if (e.get("item") or {}).get("type") == "function_call_output"]
    assert outputs[0].startswith("Applied 1 action(s) over 1 frame(s).") and outputs[1].startswith("Applied 1 action(s) over 5 frame(s).")
    assert game.sent[0][0].mouse == (200, 200) and game.sent[0][0].mouse_down == {"left"}  # image pixels doubled to frame pixels


def test_a_game_that_ends_during_a_reply_cancels_it_and_counts_its_tokens(modules):
    running = [{"type": "response.created"}, {"type": "response.function_call_arguments.done", "call_id": "call_2", "name": "act",
                                              "arguments": json.dumps({"actions": "wait 48"})}]
    api, socket, game = play(modules, [call("call_1", ""), running], end=20)
    assert game.done and summary(socket.sent)[-1] == "response.cancel"
    assert api.replies == 2 and api.usage["output_tokens"] == 50 + 7 and api.usage["input_token_details"]["cached_tokens_details"]["text_tokens"] == 600


def test_a_failed_reply_is_asked_for_again(modules):
    failed = [{"type": "response.created"}, {"type": "response.done", "response": {"status": "failed", "output": [], "usage": USAGE,
                                                                                   "status_details": {"error": {"code": "rate_limit_exceeded"}}}}]
    api, socket, _ = play(modules, [failed, call("call_1", "wait 48")], end=30)
    assert summary(socket.sent).count("response.create") == 2 and api.failed == 1


def test_a_rejected_request_stops_the_run(modules):
    with pytest.raises(RuntimeError, match="rejected the request"):
        play(modules, [[{"type": "error", "error": {"message": "Unknown parameter"}}]], end=30)


def test_arguments_that_are_not_actions_are_answered_with_an_error(modules):
    solver = modules["solver"]
    tools = modules["act_tool"].GameTools(Game(end=30))
    for arguments in ('{"actions": "click"', '{"actions": [{"frames": 5}]}'):
        image, output = asyncio.run(solver.Realtime(None, Trace()).call(tools, "act", arguments))
        assert image is None and output.startswith("error:") and "frame 0" in output


def test_an_action_that_cannot_be_read_is_left_out_and_the_rest_applied(modules):
    solver = modules["solver"]
    game = Game(end=30)
    image, output = asyncio.run(solver.Realtime(None, Trace()).call(modules["act_tool"].GameTools(game), "act", '{"actions": "click 10 10; jump"}'))
    assert image is not None and output.startswith('Left out "jump": an action starts with click, move') and "Applied 1 action(s)" in output
    assert game.sent[0][0].mouse == (20, 20)


def test_a_string_of_actions_stands_for_the_actions_act_applies(modules):
    parse = modules["act_tool"].parse
    assert parse("click 120 340; wait 6") == ([{"cursor": [120, 340], "mouse_down": ["left"], "mouse_up": ["left"]}, {"frames": 6}], [])
    assert parse("move 100 100\nhold mouse; move 200 100 4; release mouse")[0] == [
        {"cursor": [100, 100]}, {"mouse_down": ["left"]}, {"cursor": [200, 100], "frames": 4}, {"mouse_up": ["left"]}]
    assert parse("hold left 10; tap space 2; down a; up Enter")[0] == [
        {"keys_down": ["ArrowLeft"], "frames": 10}, {"keys_up": ["ArrowLeft"]}, {"keys_down": [" "], "keys_up": [" "], "frames": 2},
        {"keys_down": ["a"]}, {"keys_up": ["Enter"]}]
    assert parse("Click(120, 340); tap mouse_right")[0] == [{"cursor": [120, 340], "mouse_down": ["left"], "mouse_up": ["left"]},
                                                            {"mouse_down": ["right"], "mouse_up": ["right"]}]
    assert parse(" ; ") == ([], [])
    actions, problems = parse("click 120; wait; hold a 2 3; move 1 2 3 4; click a b; drag 1 2; down Arrow; tap enter")
    assert actions == [{"keys_down": ["Enter"], "keys_up": ["Enter"]}]
    assert [p.split('" ')[-1].split(": ")[-1] for p in problems] == [
        "needs X and Y", "needs a frame count", "needs a key or mouse button and a frame count", "has too many arguments",
        "a is not a number", "an action starts with click, move, down, up, tap, hold or wait", "Arrow is not a key"]


def test_the_cost_prices_text_and_images_cached_or_not_and_the_output(modules):
    solver = modules["solver"]
    total = solver.add(solver.add({}, USAGE), USAGE)
    assert total["input_token_details"]["image_tokens"] == 400 and total["output_tokens"] == 100
    # 100 uncached and 300 cached text tokens, 200 uncached image tokens and 50 output tokens, at $0.60, $0.06, $0.80 and $2.40 a million
    assert solver.cost_usd("gpt-realtime-2.1-mini", USAGE) == pytest.approx((100 * 0.60 + 300 * 0.06 + 200 * 0.80 + 50 * 2.40) / 1e6)
    assert solver.cost_usd("some-other-model", USAGE) is None


def test_the_trace_keeps_each_image_as_a_file_and_becomes_a_trajectory(modules, tmp_path, monkeypatch):
    traces = modules["traces"]
    monkeypatch.setattr(traces, "RECORDINGS", tmp_path)
    run = traces.Run(0.0, "gpt-realtime-2.1-mini", "effort=low", "Play well.")
    image = "data:image/png;base64," + base64.b64encode(b"png bytes").decode()
    run.event("sent", {"type": "conversation.item.create", "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Go."}]}})
    run.event("sent", {"type": "conversation.item.create", "item": {"id": "screen_0001", "type": "message", "role": "user",
                                                                    "content": [{"type": "input_text", "text": "The screen at frame 0:"}, {"type": "input_image", "image_url": image}]}})
    for event in call("call_1", "wait 2")[1:]:
        run.event("received", event)
    run.event("sent", {"type": "conversation.item.create", "item": {"type": "function_call_output", "call_id": "call_1", "output": "Applied. frame 3"}})
    folder = run.finish("rec-1", {"replies": 1})
    assert (folder / "images" / "0001.png").read_bytes() == b"png bytes" and "base64" not in (folder / "events.jsonl").read_text()
    steps = json.loads((folder / "trajectory.json").read_text())["steps"]
    assert [s["source"] for s in steps] == ["system", "user", "user", "agent"]
    assert steps[2]["message"][1]["source"]["path"] == "images/0001.png"
    assert steps[3]["tool_calls"][0]["arguments"] == {"actions": "wait 2"}
    assert steps[3]["observation"]["results"][0]["content"][0]["text"] == "Applied. frame 3"
    out = tmp_path / "harbor"
    out.mkdir()
    assert traces.to_atif(folder, out)["steps"][2]["message"][1]["source"]["path"] == "run/images/0001.png"
