"""A solver for any game: gpt-6-luna through OpenAI's Decisions API, choosing every input, with no text generated.

At each step the model gets the game's brief, the screen and the screen EARLIER frames before it, and gives a
probability for every action in a fixed set (questions.py), and one action is sampled from them. A click or a
move then asks a second question about the same frames, where, and one cell is sampled the same way.
The action is applied, and the next step starts INTERVAL after this one started, or at once if this one took longer:
one request at a time, at most 10 steps a second.

Usage:
  uv run python solvers/openai-decisions/solver.py [server-url] [game] [--model MODEL] [--api-key-file FILE]
The model defaults to gpt-6-luna, the only one the Decisions API takes, and the key file to
~/.openai-decisions/api-key, which holds an OpenAI API key. No setting is read from the environment.
"""

import argparse
import collections
import datetime
import http.client
import json
import random
import threading
import time
from pathlib import Path

from questions import ACTION, ACTIONS, CELLS, EARLIER, FPS, GRID, IMAGE_SIZE, Player, png, probabilities, request, sample, system  # noqa: E402
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig  # noqa: E402
from traces import Run  # noqa: E402

MODEL = "gpt-6-luna"  # the model when --model is not given, the only one the Decisions API takes
API_KEY_FILE = "~/.openai-decisions/api-key"
HOST = "api.openai.com"
# USD per million tokens: uncached input, cache reads, 30-minute cache writes; output is free on the Decisions API.
# From https://developers.openai.com/api/docs/guides/decisions.md and https://developers.openai.com/api/docs/pricing.md on 2026-11-29.
PRICES = (0.10, 0.01, 0.125)
TIMEOUT = 10  # seconds for one request
RETRIES = 5  # attempts for one request, after a dropped connection, a rate limit or a server error
# Seconds at least from the start of one step to the start of the next. A floor on the step time makes runs more
# reproducible: how many steps a game gets depends less on how fast the API happens to answer that day.
INTERVAL = 0.1


class Decisions:
    """OpenAI's Decisions endpoint over one kept-alive HTTPS connection, so a step does not wait for a new handshake."""

    def __init__(self, api_key: str):
        self.headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        self.connection: http.client.HTTPSConnection | None = None

    def decide(self, body: dict) -> dict | None:
        """The response, or None if every attempt failed for a reason that can pass. A rejected request raises."""
        data = json.dumps(body).encode()
        for _ in range(RETRIES):
            try:
                if self.connection is None:
                    self.connection = http.client.HTTPSConnection(HOST, timeout=TIMEOUT)
                self.connection.request("POST", "/v1/decisions", data, self.headers)
                response = self.connection.getresponse()
                text = response.read()
            except (OSError, http.client.HTTPException) as e:
                print(f"  decisions: {type(e).__name__} {e}, retrying")
                self.close()
                continue
            if response.status == 200:
                return json.loads(text)
            if response.status == 429 or response.status >= 500:
                wait = min(float(response.getheader("retry-after") or 0.5), 2.0)
                print(f"  decisions: {response.status}, retrying in {wait:g} s")
                time.sleep(wait)
                continue
            raise RuntimeError(f"the Decisions API rejected the request: {response.status} {text[:1000].decode(errors='replace')}")
        return None

    def close(self) -> None:
        if self.connection is not None:
            self.connection.close()
            self.connection = None


class History:
    """The frames of the last EARLIER frames and the newest, kept by a thread, so a step can see an earlier screen."""

    def __init__(self, session: RemoteSession):
        self.session = session
        self.frames: collections.deque[tuple[int, object]] = collections.deque(maxlen=EARLIER + 1)
        self.lock = threading.Lock()
        threading.Thread(target=self._keep, daemon=True).start()

    def _keep(self) -> None:
        seen = -1
        while not self.session.done:
            seen = self.session.wait_for_frame(seen, 1.0)
            frame = self.session.latest_frame()
            if frame is not None:
                with self.lock:
                    self.frames.append((seen, frame))

    def pair(self) -> tuple[tuple[int, object], tuple[int, object]]:
        """(index, frame) of the screen EARLIER frames before the newest, or of the oldest kept, and of the newest."""
        with self.lock:
            newest = self.frames[-1]
            earlier = next((f for f in reversed(self.frames) if f[0] <= newest[0] - EARLIER), self.frames[0])
        return earlier, newest


def timestamp() -> str:
    """The time now in UTC, to the millisecond, as the trace's steps record it."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def top(probabilities: dict[str, float], n: int = 3) -> str:
    return ", ".join(f"{name} {p:.2f}" for name, p in sorted(probabilities.items(), key=lambda kv: -kv[1])[:n])


def tokens(usage: dict) -> tuple[int, int, int, int]:
    """Uncached input, cache reads, cache writes and output: the input total includes the reads and the writes."""
    details = usage.get("input_tokens_details") or {}
    cached, written = details.get("cached_tokens", 0), details.get("cache_write_tokens", 0)
    return usage.get("input_tokens", 0) - cached - written, cached, written, usage.get("output_tokens", 0)


def play(url: str, game: str, model: str = MODEL, api_key_file: str = API_KEY_FILE) -> None:
    decisions = Decisions(Path(api_key_file).expanduser().read_text().strip())
    rng = random.Random()
    started, started_wall = time.monotonic(), time.time()
    config = (f"interval>={INTERVAL * 1000:.0f} ms, earlier={EARLIER} frames, image_size={IMAGE_SIZE}, {len(ACTIONS)} actions, "
              f"then {GRID}x{GRID} cells for click and move, sampled, system prompt cached")
    solver = SolverConfig(name="openai-decisions", main_model=model, config_string=config)
    steps = failed = refused = 0
    totals = [0, 0, 0, 0]  # uncached input, cache reads, cache writes, output
    with RemoteSession(url, solver, EnvironmentConfig(game=game)) as session:
        system_text = system(session.brief)
        run = Run(started_wall, model, config, system_text)
        session.wait_for_frame(-1, 60)
        history, player = History(session), Player()
        while not history.frames and not session.done:
            session.wait_for_frame(session.frame_index, 1.0)
        asked = -INTERVAL
        while not session.done:
            time.sleep(max(0.0, asked + INTERVAL - time.monotonic()))  # a step starts at most every INTERVAL
            (earlier_index, earlier), (screen_index, screen) = history.pair()
            earlier_png, screen_png = png(earlier), png(screen)
            state = (system_text, earlier_png, screen_png, player.holding(), player.where())
            asked, asked_at = time.monotonic(), timestamp()
            responses = [decisions.decide(request(model, ACTION, *state))]
            action_answered_at, where_answered_at = timestamp(), None
            chances = probabilities(responses[0]) if responses[0] else {}
            option = sample(chances, ACTIONS, rng)
            cell, where = None, {}
            if option in ("click", "move"):  # then where, about the same frames
                responses.append(decisions.decide(request(model, option, *state)))
                where_answered_at = timestamp()
                where = probabilities(responses[1]) if responses[1] else {}
                cell = sample(where, CELLS, rng)
            latency = time.monotonic() - asked
            for response in filter(None, responses):
                totals = [a + b for a, b in zip(totals, tokens(response["usage"]))]
            if None in responses:
                failed += 1
                continue
            if option is None or (option in ("click", "move") and cell is None):  # a refusal, or no option of ours
                refused += 1
                continue
            if session.done:
                break
            chosen = f"{option} at {cell}" if cell else option
            session.act(player.action(option, cell), notes=f"luna: {chosen} ({chances.get(option, 0):.2f}"
                        + (f", {where.get(cell, 0):.2f}" if cell else "") + f"); top: {top(chances)}" + (f"; where: {top(where)}" if cell else ""))
            steps += 1
            run.step({"step": steps, "earlier_frame": earlier_index, "screen_frame": screen_index, "acted_frame": session.frame_index,
                      "asked_at": asked_at, "action_answered_at": action_answered_at, "where_answered_at": where_answered_at,
                      "latency_s": round(latency, 3), "holding": state[3], "cursor": state[4], "model": responses[0].get("model"),
                      "option": option, "probabilities": chances, "action_usage": responses[0]["usage"],
                      "cell": cell, "where": where, "where_usage": responses[1]["usage"] if cell else None}, earlier_png, screen_png)
            print(f"[{time.monotonic() - started:6.1f} s, frame {session.frame_index:4d}] {chosen:<22} {latency * 1000:4.0f} ms  top: {top(chances)}")
            session.wait_for_frame(session.frame_index, 2.0)  # inputs sent within one frame would merge
    decisions.close()
    uncached, cached, written, output = totals
    cost = (uncached * PRICES[0] + cached * PRICES[1] + written * PRICES[2]) / 1e6
    print(f"game over after {session.frame_index / FPS:.1f} s of game time ({steps} steps, {failed} failed, {refused} refused)")
    print(f"tokens: {uncached + cached + written} input ({cached} cache reads, {written} cache writes), {output} output, ${cost:.4f} at OpenAI's price")
    recording = session.start_info.get("recording")
    if recording:
        print(f"recording: {recording}")
    outcome = {"game": game, "steps": steps, "failed_steps": failed, "refused_steps": refused,
               "input_tokens": uncached + cached + written, "cached_tokens": cached, "cache_write_tokens": written,
               "output_tokens": output, "cost_usd": round(cost, 6)}
    trace_path = run.finish(recording, outcome)
    print(f"trace: {trace_path}")
    html_path = trace_path / "trace.html"
    if html_path.is_file():
        print(f"html: {html_path}")


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Play one game with gpt-6-luna's Decisions API choosing every input.")
    parser.add_argument("server", nargs="?", default="http://127.0.0.1:8000", help="the game server's URL")
    parser.add_argument("game", nargs="?", default="clear-two")
    parser.add_argument("--model", default=MODEL, help=f"the model, {MODEL} if left out")
    parser.add_argument("--api-key-file", default=API_KEY_FILE, help=f"a file holding an OpenAI API key, {API_KEY_FILE} if left out")
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = arguments()
    play(args.server, args.game, args.model, args.api_key_file)
