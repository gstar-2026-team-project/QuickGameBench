"""A solver for any game: an open decision model on the team's own GPU, choosing every input, with no LLM.

At each step the model gets the game's brief, the screen and the screen EARLIER frames before it, and gives a
probability for every action in a fixed set (decisions.py), and one action is sampled from them. A click or a
move then asks a second question about the same frames, where, and one cell is sampled the same way.
The action is applied, and the next step starts INTERVAL after this one started, or at once if this one took longer:
one request at a time, at most 10 steps a second.
The model runs on server.py, a System One endpoint on the GPU's machine, not here: this solver sends it each request
over HTTP.

Usage:
  uv run python solvers/local-decisions/solver.py [server-url] [game] [--decisions URL] [--model MODEL]
The decision server defaults to http://127.0.0.1:8100, and the model, which the server must be serving, to
baselabs/mammoth-1. No setting is read from the environment.
"""

import argparse
import collections
import datetime
import http.client
import json
import random
import threading
import time
from urllib.parse import urlparse

from decisions import ACTION, ACTIONS, CELLS, EARLIER, FPS, GRID, IMAGE_SIZE, WHERE, Player, png, request, sample  # noqa: E402
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig  # noqa: E402
from traces import Run  # noqa: E402

MODEL = "baselabs/mammoth-1"  # the model when --model is not given
DECISIONS = "http://127.0.0.1:8100"
TIMEOUT = 10  # seconds for one request
RETRIES = 5  # attempts for one step, after a dropped connection or a server error
# Seconds at least from the start of one step to the start of the next. A floor on the step time makes runs more
# reproducible: how many steps a game gets depends less on how fast the server happens to answer.
INTERVAL = 0.1


class Decisions:
    """The decision server's System One endpoint over one kept-alive HTTP connection."""

    def __init__(self, url: str):
        parsed = urlparse(url)
        self.host, self.port = parsed.hostname, parsed.port or 80
        self.headers = {"Content-Type": "application/json"}
        self.connection: http.client.HTTPConnection | None = None

    def models(self) -> list[str]:
        """The names of the models the server serves."""
        connection = http.client.HTTPConnection(self.host, self.port, timeout=TIMEOUT)
        try:
            connection.request("GET", "/v1/models")
            return [m["name"] for m in json.loads(connection.getresponse().read())["models"]]
        finally:
            connection.close()

    def decide(self, body: dict) -> dict | None:
        """The response, or None if every attempt failed for a reason that can pass. A rejected request raises."""
        data = json.dumps(body).encode()
        for _ in range(RETRIES):
            try:
                if self.connection is None:
                    self.connection = http.client.HTTPConnection(self.host, self.port, timeout=TIMEOUT)
                self.connection.request("POST", "/v1/systemone", data, self.headers)
                response = self.connection.getresponse()
                text = response.read()
            except (OSError, http.client.HTTPException) as e:
                print(f"  decisions: {type(e).__name__} {e}, retrying")
                self.close()
                continue
            if response.status == 200:
                return json.loads(text)
            if response.status >= 500:
                print(f"  decisions: {response.status}, retrying")
                time.sleep(0.5)
                continue
            raise RuntimeError(f"the decision server rejected the request: {response.status} {text[:1000].decode(errors='replace')}")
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


def play(url: str, game: str, decisions: str = DECISIONS, model: str = MODEL) -> None:
    server = Decisions(decisions)
    served = server.models()
    if model not in served:
        raise RuntimeError(f"the decision server at {decisions} serves {', '.join(served)}, not {model}")
    rng = random.Random()
    started, started_wall = time.monotonic(), time.time()
    config = (f"interval>={INTERVAL * 1000:.0f} ms, earlier={EARLIER} frames, image_size={IMAGE_SIZE}, {len(ACTIONS)} actions, "
              f"then {GRID}x{GRID} cells for click and move, sampled")
    solver = SolverConfig(name="local-decisions", main_model=model, config_string=config)
    steps = input_tokens = output_tokens = failed = 0
    with RemoteSession(url, solver, EnvironmentConfig(game=game)) as session:
        run = Run(started_wall, model, config, session.brief)
        session.wait_for_frame(-1, 60)
        history, player = History(session), Player()
        while not history.frames and not session.done:
            session.wait_for_frame(session.frame_index, 1.0)
        asked = -INTERVAL
        while not session.done:
            time.sleep(max(0.0, asked + INTERVAL - time.monotonic()))  # a step starts at most every INTERVAL
            (earlier_index, earlier), (screen_index, screen) = history.pair()
            earlier_png, screen_png = png(earlier), png(screen)
            state = (session.brief, earlier_png, screen_png, player.holding(), player.where())
            asked, asked_at = time.monotonic(), timestamp()
            responses = [server.decide(request(model, ACTION, *state))]
            action_answered_at, where_answered_at = timestamp(), None
            probabilities = responses[0]["answers"][ACTION]["probabilities"] if responses[0] else {}
            option = sample(probabilities, ACTIONS, rng) or "wait"
            cell, where = None, {}
            if responses[0] and option in ("click", "move"):  # then where, about the same frames
                responses.append(server.decide(request(model, option, *state)))
                where_answered_at = timestamp()
                where = responses[1]["answers"][WHERE]["probabilities"] if responses[1] else {}
                cell = sample(where, CELLS, rng)
            latency = time.monotonic() - asked
            for response in filter(None, responses):
                input_tokens += response["usage"].get("input_tokens", 0)
                output_tokens += response["usage"].get("output_tokens", 0)
            if None in responses or (option in ("click", "move") and cell is None):
                failed += 1
                continue
            if session.done:
                break
            chosen = f"{option} at {cell}" if cell else option
            session.act(player.action(option, cell), notes=f"{model}: {chosen} ({probabilities.get(option, 0):.2f}"
                        + (f", {where.get(cell, 0):.2f}" if cell else "") + f"); top: {top(probabilities)}" + (f"; where: {top(where)}" if cell else ""))
            steps += 1
            run.step({"step": steps, "earlier_frame": earlier_index, "screen_frame": screen_index, "acted_frame": session.frame_index,
                      "asked_at": asked_at, "action_answered_at": action_answered_at, "where_answered_at": where_answered_at,
                      "latency_s": round(latency, 3), "holding": state[3], "cursor": state[4], "model": responses[0].get("model"),
                      "option": option, "probabilities": probabilities, "action_usage": responses[0]["usage"],
                      "cell": cell, "where": where, "where_usage": responses[1]["usage"] if cell else None}, earlier_png, screen_png)
            print(f"[{time.monotonic() - started:6.1f} s, frame {session.frame_index:4d}] {chosen:<22} {latency * 1000:4.0f} ms  top: {top(probabilities)}")
            session.wait_for_frame(session.frame_index, 2.0)  # inputs sent within one frame would merge
    server.close()
    print(f"game over after {session.frame_index / FPS:.1f} s of game time ({steps} steps, {failed} failed)")
    print(f"tokens: {input_tokens} input, {output_tokens} output")
    recording = session.start_info.get("recording")
    if recording:
        print(f"recording: {recording}")
    outcome = {"game": game, "steps": steps, "failed_steps": failed,
               "input_tokens": input_tokens, "output_tokens": output_tokens, "decisions": decisions}
    trace_path = run.finish(recording, outcome)
    print(f"trace: {trace_path}")
    html_path = trace_path / "trace.html"
    if html_path.is_file():
        print(f"html: {html_path}")


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Play one game with an open decision model on the team's GPU choosing every input.")
    parser.add_argument("server", nargs="?", default="http://127.0.0.1:8000", help="the game server's URL")
    parser.add_argument("game", nargs="?", default="clear-two")
    parser.add_argument("--decisions", default=DECISIONS, help=f"the decision server's URL, {DECISIONS} if left out")
    parser.add_argument("--model", default=MODEL, help=f"the model the decision server serves, {MODEL} if left out")
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = arguments()
    play(args.server, args.game, args.decisions, args.model)
