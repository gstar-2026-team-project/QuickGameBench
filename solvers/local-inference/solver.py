"""A solver for any game: an open model, as released, on an SGLang server, prompted and acting as grpo-sample-games has it.

The model runs on an SGLang server with a GPU, not here: this solver sends it each turn over HTTP. A game is one
streaming session on the server, as a rollout of grpo-sample-games is: one sequence of tokens, the instructions with the
game's brief, then turn after turn of the newest frame, its status line and the model's output. Each turn sends only
what is new, its text and its frame, and the session keeps the rest, so the server computes only the turn's own tokens.

Each turn the model writes one action and how many times to do it, as in <action>tap ArrowLeft</action><count>3</count>,
and sampling is held to a regular expression of the actions that can be done given what is held, so every action is
well-formed. The game keeps running while the model writes. Then the action plays, one input a frame, and the next turn
is about the first frame that shows the last of it. With --chain N the model may write up to N actions a turn, which
play one after another; sampling holds the first to what can be done, and the rest to actions as the prompt writes them,
and skips any that cannot be done once those before it are. prompt.py has the prompt and the actions, and the chat templates of
the models it knows, Qwen3.5's, Qwen4's and Inkling 2's, each without thinking. Inkling's turns go as their tokens, which the
server's own tokenizer makes of their text, since its server counts a frame by an id no text tokenizes to.

Usage:
  uv run python solvers/local-inference/solver.py [server-url] [game] [--sglang URL] [--model MODEL] [--api-key-file FILE] [--chain N]
The SGLang server defaults to http://127.0.0.1:30000, and the model, which the server must be serving, to
Qwen/Qwen3.5-0.8B. An API key file is needed only for a server started with --api-key. The chain defaults to 1, one
action a turn, as grpo-sample-games has it. No setting is read from the environment.
"""

import argparse
import base64
import json
import time
import urllib.request
import uuid
from pathlib import Path

import prompt  # first: it puts the repository root on the path, for `framework`
from framework import FPS
from framework import png
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig
from traces import Run

MODEL = "Qwen/Qwen3.5-0.8B"  # the base model, as Qwen released it
SGLANG = "http://127.0.0.1:30000"
# Sampling as grpo-sample-games samples its games: at temperature 1, at most 64 tokens a turn, stopping at </count>,
# which the output keeps. An action and its count are some 13 tokens.
SAMPLING = {"temperature": 1.0, "max_new_tokens": 64, "stop": ["</count>"], "no_stop_trim": True}


def sampling(chain: int) -> dict:
    """A turn's sampling. A chained turn ends where the model ends its turn, with up to 64 tokens for each action."""
    if chain == 1:
        return SAMPLING
    return {"temperature": SAMPLING["temperature"], "max_new_tokens": SAMPLING["max_new_tokens"] * chain}

RESERVE = 1024  # tokens a turn may need, its frame's 576, its status line and its output: no turn starts without them
TIMEOUT = 120  # seconds a request may take before it fails
SESSION_TIMEOUT = 3600  # seconds the server keeps a game's session after its last turn


class Sglang:
    """The SGLang server: its settings, and one streaming session a game, each turn sending only what is new."""

    def __init__(self, url: str, api_key: str | None = None):
        self.url = url.rstrip("/")
        self.headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {api_key}"} if api_key else {})}

    def call(self, path: str, body: dict | None = None):
        """GET path, or POST body to it as JSON, and the JSON the server answers with, if any."""
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=data, headers=self.headers)
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            text = response.read()
        return json.loads(text) if text.strip() else None

    def tokens(self, text: str, placeholder: tuple[int, int]) -> list[int]:
        """The text's tokens, as the server tokenizes it, with the frame's token as the id the server counts as a frame."""
        tokens = self.call("/tokenize", {"prompt": text, "add_special_tokens": False})["tokens"]
        return [placeholder[1] if token == placeholder[0] else token for token in tokens]

    def generate(self, session: str, text: str, image: bytes, regex: str, chain: int = 1,
                 placeholder: tuple[int, int] | None = None) -> dict:
        """One turn: its text and its frame appended to the game's session, and the model's output, with each token's
        log-prob and text. The text goes as its tokens for a chat with a placeholder. A turn that fails is sent once
        more, as grpo-sample-games' engine sends it."""
        turn = {"input_ids": self.tokens(text, placeholder)} if placeholder else {"text": text}
        frame = "data:image/png;base64," + base64.b64encode(image).decode("ascii")  # a data URI, which every processor reads
        body = {**turn, "image_data": [frame], "session_params": {"id": session},
                "sampling_params": {**sampling(chain), "regex": regex}, "return_logprob": True, "return_text_in_logprobs": True}
        try:
            return self.call("/generate", body)
        except OSError as e:
            print(f"  a turn failed ({e}), so it is sent once more")
            return self.call("/generate", body)


class Sequence:
    """The game's one sequence of tokens: a streaming session on the server, which keeps every turn so far."""

    def __init__(self, server: Sglang, context: int):
        self.server, self.context = server, context
        self.id: str | None = None
        self.length = 0  # its tokens so far, each frame's included
        self.ended = ""  # the last output's last token, such as <|im_end|>, which says what the next turn must close

    def open(self) -> None:
        self.id, self.length, self.ended = uuid.uuid4().hex, 0, ""
        self.server.call("/open_session", {"session_id": self.id, "capacity_of_str_len": self.context, "streaming": True,
                                           "timeout": SESSION_TIMEOUT})

    def close(self) -> None:
        if self.id is not None:
            try:
                self.server.call("/close_session", {"session_id": self.id})
            except OSError:
                pass
            self.id = None

    def full(self) -> bool:
        return self.length + RESERVE > self.context


def timing(meta: dict, seconds: float) -> dict:
    """A turn's seconds as the server timed them, which it does since it was started with --enable-metrics: the prefill,
    from the request's forward starting to its prefill finishing, the decode, from there to its last token, and the rest,
    the request's way to the server and back, its tokenizing and its wait for the scheduler, as comms. The prefill and
    the decode are spans of the server's own clock, so the split holds whatever the time on this machine."""
    prefill = meta["prefill_finished_time"] - meta["forward_entry_time"]
    decode = meta["request_finished_ts"] - meta["prefill_finished_time"]
    return {"comms_seconds": round(seconds - prefill - decode, 3), "prefill_seconds": round(prefill, 3), "decode_seconds": round(decode, 3)}


def apply(session: RemoteSession, actions: list, notes: str) -> None:
    """A turn's input, one action a frame, and the model's output in the recording as notes, with the first.

    An output comes between two frames, so the first input waits for a new one: sent at once, it could reach the server
    just after it stepped a frame that has not arrived here yet, and the next input, sent once that frame arrives, would
    fall in the same frame and merge with it.
    """
    session.wait_for_frame(session.frame_index, 2.0)
    for i, action in enumerate(actions):
        if session.done:
            return
        if i == 0 or not action.is_empty():  # a wait sends nothing, but the first action carries the notes
            session.act(action, notes=notes if i == 0 else None)
        session.wait_for_frame(session.frame_index, 2.0)  # the frame that applies it


def turns(server: Sglang, sequence: Sequence, chat: prompt.Chat, session: RemoteSession, run: Run, started: float,
          chain: int = 1) -> dict:
    """Play until the game is over, turn after turn, each about the newest frame, and return the totals.

    A game longer than the model's context starts a new sequence once its sequence is full: the instructions again,
    then the newest frame and what is held, as a game's first turn is.
    """
    held: frozenset[str] = frozenset()  # the keys and buttons held down, and the pointer, once the input sent is done
    totals = {"turns": 0, "invalid": 0, "skipped": 0, "prompt_tokens": 0, "cached_tokens": 0, "completion_tokens": 0, "late_frames": 0,
              "sequences": 1}
    while not session.done:
        if sequence.full():
            print(f"the game's {sequence.length} tokens fill the server's context of {sequence.context}: a new sequence starts")
            sequence.close()
            sequence.open()
            totals["sequences"] += 1
        frame = session.frame_index
        image = png.encode(session.latest_frame(), level=1)
        text = (prompt.first(chat, session.brief, frame, held, chain) if not sequence.length
                else prompt.later(chat, frame, held, sequence.ended))
        asked = time.monotonic()
        out = server.generate(sequence.id, text, image, prompt.chain_regex(held, chain), chain, chat.placeholder)
        seconds, arrived = time.monotonic() - asked, session.frame_index
        meta = out["meta_info"]
        tokens = meta.get("output_token_logprobs") or []  # [log-prob, token id, token text] for each token written
        sequence.ended = tokens[-1][2] if tokens else ""
        cached, sequence.length = sequence.length, meta["prompt_tokens"] + meta["completion_tokens"]
        parsed = prompt.parse_actions(out["text"], held, chain)  # never None while sampling is held to the regex
        skipped = parsed[2] if parsed else 0
        print(f"[{time.monotonic() - started:6.1f} s, frame {frame:4d}] {out['text'].strip()}  ({seconds:.2f} s, {arrived - frame} frames)")
        run.turn({"asked": frame, "arrived": arrived, "seconds": round(seconds, 3), **timing(meta, seconds), "status": prompt.status(frame, held),
                  "text": text, "output": out["text"],
                  "valid": parsed is not None, "skipped": skipped, "prompt_tokens": meta["prompt_tokens"], "cached_tokens": cached,
                  "completion_tokens": meta["completion_tokens"], "finish_reason": meta.get("finish_reason"),
                  "logprobs": [round(t[0], 4) for t in tokens]}, image)
        totals = {**totals, "turns": totals["turns"] + 1, "invalid": totals["invalid"] + (parsed is None), "skipped": totals["skipped"] + skipped,
                  "prompt_tokens": totals["prompt_tokens"] + meta["prompt_tokens"], "cached_tokens": totals["cached_tokens"] + cached,
                  "completion_tokens": totals["completion_tokens"] + meta["completion_tokens"],
                  "late_frames": totals["late_frames"] + arrived - frame}
        if parsed is not None:
            actions, held, _ = parsed
            apply(session, actions, out["text"].strip())
    return totals


def play(url: str, game: str, sglang: str = SGLANG, model: str = MODEL, api_key_file: str | None = None, chain: int = 1) -> None:
    server = Sglang(sglang, Path(api_key_file).expanduser().read_text().strip() if api_key_file else None)
    info = server.call("/get_server_info")
    if info.get("model_path") != model:
        raise RuntimeError(f"the SGLang server at {sglang} serves {info.get('model_path')}, not {model}")
    if not info.get("enable_streaming_session"):
        raise RuntimeError(f"the SGLang server at {sglang} was not started with --enable-streaming-session")
    if not info.get("enable_metrics"):
        raise RuntimeError(f"the SGLang server at {sglang} was not started with --enable-metrics, which times each turn's prefill and decode")
    chat = prompt.chat(model)
    turn = (f"at most {SAMPLING['max_new_tokens']} tokens a turn, each action held to those that can be done" if chain == 1 else
            f"up to {chain} actions and at most {sampling(chain)['max_new_tokens']} tokens a turn, the first held to those that can be done")
    config = (f"SGLang {info.get('version')}, temperature {SAMPLING['temperature']:g}, {turn}"
              + (f", reasoning effort {chat.effort}" if chat.effort else ""))
    solver = SolverConfig(name="local-inference", main_model=model, config_string=config)
    started, started_wall = time.monotonic(), time.time()
    sequence = Sequence(server, info["context_length"])
    sequence.open()  # before the game starts, so the game does not run while it opens
    try:
        with RemoteSession(url, solver, EnvironmentConfig(game=game)) as session:
            run = Run(started_wall, model, config, prompt.instructions(session.brief, chain), chat.effort)
            session.wait_for_frame(-1, 60)
            totals = turns(server, sequence, chat, session, run, started, chain)
    finally:
        sequence.close()
    late = totals["late_frames"] / max(1, totals["turns"])
    print(f"game over after {session.frame_index / FPS:.1f} s of game time ({totals['turns']} turns in "
          f"{totals['sequences']} sequence(s), {totals['invalid']} not well-formed, {late:.1f} frames a turn while the model wrote)")
    if chain > 1:
        print(f"{totals['skipped']} chained action(s) skipped, as they could not be done once those before them were")
    print(f"tokens: {totals['prompt_tokens']} input ({totals['cached_tokens']} kept by the session), {totals['completion_tokens']} output")
    recording = session.start_info.get("recording")
    if recording:
        print(f"recording: {recording}")
    trace = run.finish(recording, {"game": game, **totals, "sglang": sglang})
    print(f"trace: {trace}")
    if (trace / "trace.html").is_file():
        print(f"html: {trace / 'trace.html'}")


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Play one game with an open model, as released, on an SGLang server.")
    parser.add_argument("server", nargs="?", default="http://127.0.0.1:8000", help="the game server's URL")
    parser.add_argument("game", nargs="?", default="clear-two")
    parser.add_argument("--sglang", default=SGLANG, help=f"the SGLang server's URL, {SGLANG} if left out")
    parser.add_argument("--model", default=MODEL, help=f"the model the SGLang server serves, {MODEL} if left out")
    parser.add_argument("--api-key-file", help="a file holding the SGLang server's API key, for a server started with --api-key")
    parser.add_argument("--chain", type=int, default=1, help="the most actions the model may write a turn, 1 if left out, "
                        "as grpo-sample-games has it")
    args = parser.parse_args(argv)
    if args.chain < 1:
        parser.error("--chain must be at least 1")
    return args


if __name__ == "__main__":
    args = arguments()
    play(args.server, args.game, args.sglang, args.model, args.api_key_file, args.chain)
