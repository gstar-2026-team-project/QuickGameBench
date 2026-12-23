"""Tests of what is particular to this solver: its turns' text, its actions and their regex, one a turn or chained, and a
game played with them.

A fake SGLang server answers each turn with the output scripted for it, and a fake game session steps a frame each time
one is waited for.
"""

import importlib.util
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent


@pytest.fixture
def modules(monkeypatch, tmp_path):
    """This folder's modules, loaded by their paths, since another folder's module of the same name can be on sys.path."""
    loaded = {}
    for name in ("prompt", "traces", "solver"):
        spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, module)
        spec.loader.exec_module(module)
        loaded[name] = module
    monkeypatch.setattr(loaded["traces"], "RECORDINGS", tmp_path / "recordings")
    return loaded


@pytest.mark.parametrize("model, head, tail", [
    ("Qwen/Qwen3.5-0.8B", "<|im_start|>system\nYou are a helpful assistant.<|im_end|>\n",
     "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"),
    ("Qwen/Qwen4-35B-A3B-FP8", "<|im_start|>system\nReasoning effort is set to off.<|im_end|>\n"
     "<|im_start|>system\nYou are a helpful assistant.<|im_end|>\n", "<|im_end|>\n<|im_start|>assistant\n<think></think>")])
def test_turns_meet_at_special_tokens(modules, model, head, tail):
    prompt = modules["prompt"]
    chat = prompt.chat(model)
    first = prompt.first(chat, "Clear rows.", 0, frozenset())
    assert first.startswith(head + "<|im_start|>user\nYou are playing")
    assert "Game brief:\nClear rows.\n\n" in first and first.count(prompt.VISION) == 1
    assert first.endswith(prompt.VISION + "\nFrame 0. 0.00 s. Holding: nothing. Pointer: none." + tail)
    # An output that stopped at </count> is closed first, and one that ended with <|im_end|> is not closed again.
    assert prompt.later(chat, 24, frozenset(), "</count>") == ("<|im_end|>\n<|im_start|>user\n" + prompt.VISION
                                                               + "\nFrame 24. 1.00 s. Holding: nothing. Pointer: none." + tail)
    assert prompt.later(chat, 24, frozenset(), "<|im_end|>").startswith("\n<|im_start|>user\n")


INKLING_FRAME = "<|message_user|><|content_image|><|unused_200054|><|end_message|>"


def test_inklings_turns_are_its_templates_messages_without_thinking(modules):
    prompt = modules["prompt"]
    chat = prompt.chat("thinkingmachines/Inkling-2-Mini")
    first = prompt.first(chat, "Clear rows.", 0, frozenset())
    # The system text, then the effort, then the instructions, the frame and the status line, a message each, as its
    # template renders them, and the model's turn started with its text.
    assert first.startswith("<|message_system|><|content_text|>You are a helpful assistant.<|end_message|>"
                            "<|message_system|><|content_text|>Thinking effort level: 0<|end_message|>"
                            "<|message_user|><|content_text|>You are playing")
    assert first.endswith("<|end_message|>" + INKLING_FRAME + "<|message_user|><|content_text|>Frame 0. 0.00 s. Holding: nothing. "
                          "Pointer: none.<|end_message|><|message_model|><|content_text|>")
    assert first.count("<|unused_200054|>") == 1 and chat.effort == "none"
    # An output that stopped at </count> gets both tokens that end a turn, one that ended its message only the last,
    # and one that ended its turn neither.
    status = "<|message_user|><|content_text|>Frame 24. 1.00 s. Holding: nothing. Pointer: none.<|end_message|><|message_model|><|content_text|>"
    assert prompt.later(chat, 24, frozenset(), "</count>") == "<|end_message|><|content_model_end_sampling|>" + INKLING_FRAME + status
    assert prompt.later(chat, 24, frozenset(), "<|end_message|>") == "<|content_model_end_sampling|>" + INKLING_FRAME + status
    assert prompt.later(chat, 24, frozenset(), "<|content_model_end_sampling|>") == INKLING_FRAME + status


def test_nemotron_omnis_turns_are_qwen4s_without_the_effort_turn_and_with_its_image_token(modules):
    prompt = modules["prompt"]
    chat = prompt.chat("nvidia/Nemotron-3-Nano-Omni-30B-A3B-Reasoning-BF16")
    first = prompt.first(chat, "Clear rows.", 0, frozenset())
    assert first.startswith("<|im_start|>system\nYou are a helpful assistant.<|im_end|>\n<|im_start|>user\nYou are playing")
    assert first.endswith("\n<image>\nFrame 0. 0.00 s. Holding: nothing. Pointer: none.<|im_end|>\n<|im_start|>assistant\n<think></think>")
    assert first.count("<image>") == 1 and chat.effort == "off" and chat.placeholder is None
    assert prompt.later(chat, 24, frozenset(), "</count>").startswith("<|im_end|>\n<|im_start|>user\n<image>\nFrame 24. 1.00 s.")


def test_a_model_with_no_chat_template_is_refused(modules):
    with pytest.raises(ValueError, match="no chat template for Qwen/Qwen3-8B"):
        modules["prompt"].chat("Qwen/Qwen3-8B")


def test_the_regex_allows_what_can_be_done(modules):
    prompt = modules["prompt"]
    nothing = frozenset()
    allowed = lambda text, held: re.fullmatch(prompt.action_regex(held), text) is not None
    for text in ("<action>wait</action><count>10</count>", "<action>tap Space</action><count>3</count>",
                 "<action>click left 767 0</action><count>1</count>", "<action>press ArrowLeft</action><count>1</count>"):
        assert allowed(text, nothing) and prompt.parse_action(text, nothing) is not None, text
    for text in ("<action>release Space</action><count>1</count>", "<action>wait</action><count>11</count>",
                 "<action>move 768 0</action><count>1</count>", "<action>press Space</action><count>2</count>",
                 "<action>wait</action><count>01</count>"):
        assert not allowed(text, nothing), text
    actions, held = prompt.parse_action("<action>press Space</action><count>1</count>", nothing)
    assert [a.keys_down for a in actions] == [{" "}] and prompt.holding(held) == "Holding: Space"
    assert allowed("<action>release Space</action><count>1</count>", held)
    assert not allowed("<action>press Space</action><count>1</count>", held)
    taps, _ = prompt.parse_action("<action>tap ArrowLeft</action><count>2</count>", nothing)
    assert [(a.keys_down, a.keys_up) for a in taps] == [({"ArrowLeft"}, set()), (set(), {"ArrowLeft"})] * 2


DRAG = ("<action>press left 10 20</action><count>1</count><action>move 30 40</action><count>1</count>"
        "<action>release left</action><count>1</count>")


def test_a_chain_holds_its_first_action_to_what_can_be_done_and_the_rest_to_any_action(modules):
    prompt = modules["prompt"]
    nothing = frozenset()
    regex = prompt.chain_regex(nothing, 3)
    allowed = lambda text: re.fullmatch(regex, text) is not None
    assert allowed(DRAG) and allowed("<action>tap Space</action><count>2</count>")
    assert allowed("<action>wait</action><count>1</count><action>release Space</action><count>1</count>")  # skipped as it plays
    for text in ("<action>release left</action><count>1</count>",  # the first action must be one that can be done
                 DRAG + "<action>wait</action><count>1</count>",  # at most 3
                 "<action>wait</action><count>1</count><action>press Space</action><count>2</count>",
                 "<action>wait</action><count>1</count><action>move 768 0</action><count>1</count>", ""):
        assert not allowed(text), text
    assert prompt.chain_regex(nothing) == prompt.action_regex(nothing)
    actions, held, skipped = prompt.parse_actions(DRAG, nothing, 3)
    assert [(a.mouse, a.mouse_down, a.mouse_up) for a in actions] == [((10, 20), {"left"}, set()), ((30, 40), set(), set()),
                                                                      (None, set(), {"left"})]
    assert skipped == 0 and prompt.status(0, held) == "Frame 0. 0.00 s. Holding: nothing. Pointer: 30 40."
    # An action that cannot be done once those before it are is skipped, and the rest are done.
    twice = "<action>press Space</action><count>1</count>" * 2 + "<action>release Space</action><count>1</count>"
    actions, held, skipped = prompt.parse_actions(twice, nothing, 3)
    assert [(a.keys_down, a.keys_up) for a in actions] == [({" "}, set()), (set(), {" "})] and skipped == 1 and held == nothing
    # A chain of 1 reads the first action alone, as parse_action does.
    assert prompt.parse_actions(DRAG, nothing)[0] == prompt.parse_action(DRAG, nothing)[0]
    assert prompt.parse_actions("<action>release left</action><count>1</count>", nothing) is None


def test_a_chained_prompt_says_how_many_actions_a_turn_may_have(modules):
    prompt = modules["prompt"]
    one, four = prompt.instructions("Clear rows."), prompt.instructions("Clear rows.", 4)
    assert one == prompt.INSTRUCTIONS.format(brief="Clear rows.") and "write one action" in one
    assert "write 1 to 4 actions" in four and "Your actions start" in four and "write one action" not in four
    assert four.split("ACTION is one of these")[1] == one.split("ACTION is one of these")[1]


class Session:
    """A game that steps a frame each time one is waited for, and ends after `frames`."""

    def __init__(self, frames: int):
        self.frames, self.frame_index, self.done = frames, 0, False
        self.brief, self.start_info = "Clear rows.", {"recording": "rec-1"}
        self.sent = []  # (frame, action, notes)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def latest_frame(self):
        return np.zeros((8, 8, 3), np.uint8)

    def wait_for_frame(self, after, timeout=None):
        self.frame_index = max(self.frame_index, after + 1)
        self.done = self.frame_index >= self.frames
        return self.frame_index

    def act(self, action, notes=None):
        self.sent.append((self.frame_index, action, notes))


class Server:
    """Answers each turn with the next scripted output, which takes two frames of the game's, and records what it was sent."""

    def __init__(self, session, outputs, context=262144, end=False, model="Qwen/Qwen3.5-0.8B", metrics=True):
        self.session, self.outputs, self.context, self.end, self.model = session, list(outputs), context, end, model
        self.metrics = metrics
        self.turns, self.chains, self.placeholders, self.length, self.opened, self.closed = [], [], [], 0, [], []

    def call(self, path, body=None):
        if path == "/get_server_info":
            return {"model_path": self.model, "enable_streaming_session": True, "enable_metrics": self.metrics,
                    "context_length": self.context, "version": "0"}
        if path == "/open_session":
            self.opened.append(body["session_id"])
            self.length = 0
        if path == "/close_session":
            self.closed.append(body["session_id"])
        return None

    def generate(self, session, text, image, regex, chain=1, placeholder=None):
        self.turns.append((self.session.frame_index, text, regex))
        self.chains.append(chain)
        self.placeholders.append(placeholder)
        self.session.wait_for_frame(self.session.frame_index + 1)
        output = self.outputs.pop(0) if self.outputs else "<action>wait</action><count>1</count>"
        tokens = [[-0.5, 1, "<action>"], [-0.1, 2, "</count>"]] + ([[-0.01, 3, "<|im_end|>"]] if self.end else [])
        self.length += 600 + len(tokens)
        return {"text": output, "meta_info": {"prompt_tokens": self.length - len(tokens), "completion_tokens": len(tokens),
                                              "output_token_logprobs": tokens, "finish_reason": {"type": "stop", "matched": "</count>"},
                                              "forward_entry_time": 1000.0, "prefill_finished_time": 1000.0, "request_finished_ts": 1000.0}}


def play(modules, monkeypatch, frames, outputs, chain=1, **server):
    session = Session(frames)
    fake = Server(session, outputs, **server)
    monkeypatch.setattr(modules["solver"], "RemoteSession", lambda *args: session)
    monkeypatch.setattr(modules["solver"], "Sglang", lambda *args: fake)
    modules["solver"].play("http://game", "clear-two", model=fake.model, chain=chain)
    return session, fake


def test_each_turn_plays_its_action_a_frame_at_a_time(modules, monkeypatch):
    outputs = ["<action>press Space</action><count>1</count>", "<action>tap ArrowLeft</action><count>2</count>",
               "<action>release Space</action><count>1</count>"]
    session, server = play(modules, monkeypatch, 40, outputs)
    # The first turn is asked about frame 0 and its output arrives at frame 2: its input waits for frame 3.
    assert session.sent[0][:1] == (3,) and session.sent[0][1].keys_down == {" "} and session.sent[0][2] == outputs[0]
    asked = [frame for frame, _, _ in server.turns]
    assert asked[:3] == [0, 4, 11]  # each turn is about the frame after its last input
    taps = [(frame, a.keys_down, a.keys_up) for frame, a, _ in session.sent[1:5]]
    assert taps == [(7, {"ArrowLeft"}, set()), (8, set(), {"ArrowLeft"}), (9, {"ArrowLeft"}, set()), (10, set(), {"ArrowLeft"})]
    assert session.sent[5][0] == 14 and session.sent[5][1].keys_up == {" "}
    # Later turns close the last output, say what is held, and their regex allows only what can be done.
    second, third = server.turns[1][1], server.turns[2][1]
    assert second.startswith("<|im_end|>\n<|im_start|>user\n") and "Frame 4. 0.17 s. Holding: Space." in second
    assert "Holding: Space." in third and "release Space" in server.turns[1][2] and "press Space<" not in server.turns[1][2]
    run = next(d for d in modules["traces"].RECORDINGS.iterdir() if d.is_dir())
    turns = [json.loads(line) for line in (run / "turns.jsonl").read_text().splitlines()]
    assert [t["output"] for t in turns[:3]] == outputs and turns[1]["status"] == "Frame 4. 0.17 s. Holding: Space. Pointer: none."
    assert all(t["valid"] for t in turns) and (run / turns[0]["image"]).is_file()
    meta = json.loads((run / "meta.json").read_text())
    assert meta["turns"] == len(turns) and meta["recording"] == "rec-1" and meta["cached_tokens"] == sum(t["cached_tokens"] for t in turns)
    trajectory = json.loads((run / "trajectory.json").read_text())
    assert [s["source"] for s in trajectory["steps"][:3]] == ["system", "user", "agent"]
    assert trajectory["final_metrics"]["total_completion_tokens"] == sum(t["completion_tokens"] for t in turns)
    # The agent step has the output as it was written, then its <metadata> block, which the model never saw.
    assert trajectory["steps"][2]["message"] == outputs[0] + "\n" + modules["traces"].metadata(turns[0])[0]
    assert trajectory["steps"][2]["extra"]["asked_frame"] == 0


def test_a_turns_metadata_splits_its_seconds_as_the_server_timed_them(modules):
    # The times a server started with --enable-metrics reports, as SGLang 0.5.23 gave them for a frame of Circles.
    meta = {"forward_entry_time": 1797155845.6296, "prefill_finished_time": 1797155845.8006, "request_finished_ts": 1797155846.0076}
    split = modules["solver"].timing(meta, 0.414)
    assert split == {"comms_seconds": 0.036, "prefill_seconds": 0.171, "decode_seconds": 0.207}
    line, extra = modules["traces"].metadata({"seconds": 0.414, **split, "completion_tokens": 22, "asked": 0, "arrived": 8})
    assert line == ("<metadata>\nmodel 0.414 s (0.036 comms, 0.171 prefill, 0.207 decode)\noutput 22 tokens\n"
                    "asked at frame 0\nout at frame 8\n</metadata>")
    assert extra == {"model_seconds": 0.414, **split, "asked_frame": 0, "arrived_frame": 8}


def test_a_server_started_without_its_timings_is_refused(modules, monkeypatch):
    with pytest.raises(RuntimeError, match="--enable-metrics"):
        play(modules, monkeypatch, 12, [], metrics=False)


def test_an_output_that_ended_with_im_end_is_not_closed_again(modules, monkeypatch):
    _, server = play(modules, monkeypatch, 12, [], end=True)
    assert server.turns[1][1].startswith("\n<|im_start|>user\n")


def test_a_full_sequence_is_followed_by_a_new_one(modules, monkeypatch):
    outputs = ["<action>press Space</action><count>1</count>"]
    session, server = play(modules, monkeypatch, 30, outputs, context=2000)
    # The third turn would pass 2000 tokens with its reserve, so it starts a new sequence, from the instructions again,
    # with what is still held.
    texts = [text for _, text, _ in server.turns]
    assert texts[2].startswith("<|im_start|>system\n") and "Holding: Space." in texts[2] and texts[3].startswith("<|im_end|>")
    assert len(server.opened) == len(set(server.opened)) == len(server.closed) and server.closed == server.opened
    assert len(server.opened) == 1 + sum(text.startswith("<|im_start|>system") for text in texts[1:])


def test_harbors_copy_has_the_frames_at_half_size(modules, monkeypatch, tmp_path):
    traces = modules["traces"]
    rgb = np.random.default_rng(0).integers(0, 256, (8, 6, 3), dtype=np.uint8)
    image = modules["solver"].png.encode(rgb, level=1)
    half = traces.half(image)
    assert half[16:24] == (3).to_bytes(4, "big") + (4).to_bytes(4, "big")  # width 3, height 4
    assert half == modules["solver"].png.encode(np.ascontiguousarray(rgb[::2, ::2]))
    session, _ = play(modules, monkeypatch, 12, [])
    run = next(d for d in traces.RECORDINGS.iterdir() if d.is_dir())
    traces.to_atif(run, tmp_path / "agent")
    full, copied = sorted((run / "images").iterdir()), sorted((tmp_path / "agent" / "run" / "images").iterdir())
    assert [p.name for p in copied] == [p.name for p in full] and copied[0].read_bytes() == traces.half(full[0].read_bytes())


def test_qwen4_plays_with_its_own_template_and_records_its_effort(modules, monkeypatch):
    session, server = play(modules, monkeypatch, 12, [], model="Qwen/Qwen4-35B-A3B-FP8")
    texts = [text for _, text, _ in server.turns]
    assert texts[0].startswith("<|im_start|>system\nReasoning effort is set to off.<|im_end|>\n<|im_start|>system\n")
    assert all(text.endswith("<|im_start|>assistant\n<think></think>") for text in texts) and texts[1].startswith("<|im_end|>\n")
    run = next(d for d in modules["traces"].RECORDINGS.iterdir() if d.is_dir())
    meta = json.loads((run / "meta.json").read_text())
    assert meta["model"] == "Qwen/Qwen4-35B-A3B-FP8" and meta["effort"] == "off" and meta["config"].endswith(", reasoning effort off")


def test_inkling_plays_with_its_own_template_and_records_its_effort(modules, monkeypatch):
    session, server = play(modules, monkeypatch, 12, [], model="thinkingmachines/Inkling-2-Mini")
    texts = [text for _, text, _ in server.turns]
    assert texts[0].startswith("<|message_system|>") and texts[1].startswith("<|end_message|><|content_model_end_sampling|>" + INKLING_FRAME)
    assert all(text.endswith("<|message_model|><|content_text|>") for text in texts)
    assert set(server.placeholders) == {(200054, -101)}
    run = next(d for d in modules["traces"].RECORDINGS.iterdir() if d.is_dir())
    meta = json.loads((run / "meta.json").read_text())
    assert meta["effort"] == "none" and meta["config"].endswith(", reasoning effort none")


def test_a_turn_with_a_placeholder_goes_as_its_tokens_with_the_frames_id(modules, monkeypatch):
    server, sent = modules["solver"].Sglang("http://sglang"), {}

    def call(path, body=None):
        sent[path] = body
        return {"tokens": [200000, 200005, 200054, 200010]} if path == "/tokenize" else {"text": ""}

    monkeypatch.setattr(server, "call", call)
    server.generate("s", "<|message_user|><|content_image|><|unused_200054|><|end_message|>", b"png", "regex", 1, (200054, -101))
    assert sent["/tokenize"] == {"prompt": "<|message_user|><|content_image|><|unused_200054|><|end_message|>", "add_special_tokens": False}
    assert sent["/generate"]["input_ids"] == [200000, 200005, -101, 200010] and "text" not in sent["/generate"]
    assert sent["/generate"]["image_data"] == ["data:image/png;base64,cG5n"]
    server.generate("s", "Frame 0.", b"png", "regex")
    assert sent["/generate"]["text"] == "Frame 0." and "input_ids" not in sent["/generate"]


def test_a_chained_turn_plays_its_actions_one_after_another(modules, monkeypatch):
    session, server = play(modules, monkeypatch, 20, [DRAG], chain=3)
    assert server.chains[0] == 3 and "write 1 to 3 actions" in server.turns[0][1]
    assert server.turns[0][2] == modules["prompt"].chain_regex(frozenset(), 3)
    # The output arrives at frame 2, and the drag plays from frame 3: press, move and release on three frames in a row.
    drag = [(frame, a.mouse, a.mouse_down, a.mouse_up) for frame, a, _ in session.sent[:3]]
    assert drag == [(3, (10, 20), {"left"}, set()), (4, (30, 40), set(), set()), (5, None, set(), {"left"})]
    assert server.turns[1][0] == 6 and "Holding: nothing. Pointer: 30 40." in server.turns[1][1]
    sampling = modules["solver"].sampling(3)
    assert "stop" not in sampling and sampling["max_new_tokens"] == 3 * modules["solver"].SAMPLING["max_new_tokens"]
    run = next(d for d in modules["traces"].RECORDINGS.iterdir() if d.is_dir())
    meta = json.loads((run / "meta.json").read_text())
    assert meta["skipped"] == 0 and "up to 3 actions" in meta["config"] and "write 1 to 3 actions" in (run / "instructions.txt").read_text()
