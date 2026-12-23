"""Game server: runs browser games in headless Chrome at 24 fps and streams them over WebSocket.

The same app runs locally (`uv run python -m framework.server`) and as the engine of each Harbor task
(harbor/).

Protocol on ws://<host>/ws/<game>
  player -> server, text:   first: {"type": "hello", "solver": {"name": ..., "main_model": ..., "config_string": ...},
                            "environment": {"game": ..., "seed": ...}}; the seed is optional, and
                            without one the server picks one at random. Both are kept in the recording.
                            Started with --seed, the server uses that seed instead.
                            Started with --engine-only, as in a Harbor task, the server plays one game
                            in all, closing later connections with code 4409, and serves only
                            /api/games and /ws/<game>: no game source or player pages.
  server -> player, text:   {"type": "start", "format": "rgb24", "width": 768, "height": 768, "fps": 24,
                            "brief": ...}; the brief is the game's, from its game.json, as a person sees it
  server -> player, binary: one message per frame: HEADER + the frame's raw RGB pixels, row by row
  server -> player, text:   {"type": "end", "frames": ..., "late_frames": ..., "recording": ...};
                            "frames" counts every frame sent, paused or not, and "late_frames" those sent late;
                            "recording" is the recording's id.
  player -> server, text:   an action, {"mouse": [x, y] | null, "mouse_down": [...], "mouse_up": [...],
                            "keys_down": [...], "keys_up": [...], "notes": "..."}
                            "notes" never reaches the game; it is only recorded, for review.
  player -> server, text:   {"type": "step"}, while paused: advance exactly one frame, with the input sent since
                            the last frame or step, and stay paused. For developing and debugging games.
Actions that arrive between two frames are merged and applied at the next frame. The game
advances every 1/24 s whether or not the player sends anything, and no frame is ever skipped.
Escape pauses and resumes, for every game: the server handles it and the game never sees it.
While paused the server stops stepping the game and sends its last frame, marked paused, every
1/24 s. Releases and cursor moves made while paused reach the game when it resumes, other input
none, unless a step applies it. The frame index counts every frame sent, paused or not.
With --engine-only, as in a Harbor task, there is no pausing or stepping: Escape is dropped,
so a solver cannot stop the clock.
Frames are sent uncompressed, about 42 MB/s, since server and player share a machine or a Docker network.
The player never gets the score, during the game or after it: it sees only what the game draws. The score, the
milestones and the game's result go only into the recording, which grades the game (see games/REQUIREMENTS.md).
Without --engine-only, /api/performance/<recording> gives a finished game's performance.
"""

import argparse
import asyncio
import contextlib
import hashlib
import json
import secrets
import struct
from dataclasses import replace
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from framework.action import Action
from framework.browser import GAMES_DIR, BrowserGame, action_to_json, game_names, launch_browser, results
from framework.env import FPS, FRAME_SIZE
from framework import recording, viewer
from framework.recording import MOVE_COOLDOWN, PRESS_COOLDOWN, Recorder


# frame index (uint32), done (uint8), paused (uint8),
# server time for this frame in 0.1 ms (uint16): from applying the action to sending the frame
HEADER = struct.Struct("<IBBH")
PAUSE = "Escape"  # the key that pauses and resumes every game
# --seed makes every game on this server use one seed (a Harbor task passes its own).
FIXED_SEED: int | None = None
# --engine-only keeps a task's solver to the interface: one game, and nothing else served.
ENGINE_ONLY = False
_games_started = 0
_performances: dict[str, float | None] = {}  # each finished game's, by recording id


def _single_action(data: dict) -> Action:
    mouse = data.get("mouse")
    return Action(
        mouse=(int(mouse[0]), int(mouse[1])) if mouse else None,
        mouse_down=set(data.get("mouse_down", [])),
        mouse_up=set(data.get("mouse_up", [])),
        keys_down=set(data.get("keys_down", [])),
        keys_up=set(data.get("keys_up", [])),
    )


def action_from_json(data: dict) -> Action:
    action = _single_action(data)
    for sample in data.get("pointer_path", []):
        action.pointer_path.extend(_single_action(sample).pointer_sample())
    return action


async def play(ws: WebSocket) -> None:
    game_name = ws.path_params["game"]
    await ws.accept()
    if game_name not in game_names():
        await ws.close(code=4404, reason=f"unknown game {game_name}")
        return

    # The first message says who is playing (solver) and what (environment).
    try:
        hello = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=30))
        solver, environment = hello["solver"], hello.get("environment") or {}
        assert hello.get("type") == "hello" and isinstance(solver.get("name"), str) and solver["name"]
        seed = environment.get("seed")
        assert seed is None or (isinstance(seed, int) and 0 <= seed < 2**32)
    except (asyncio.TimeoutError, ValueError, KeyError, TypeError, AttributeError, AssertionError, WebSocketDisconnect):
        with contextlib.suppress(Exception):
            await ws.close(code=4400, reason='first send {"type": "hello", "solver": {"name": ...}, "environment": {"game": ...}}')
        return
    global _games_started
    if ENGINE_ONLY and _games_started:
        await ws.close(code=4409, reason="this server plays one game only")
        return
    _games_started += 1
    solver = {k: str(v) for k, v in solver.items() if k in ("name", "main_model", "config_string")}
    if FIXED_SEED is not None:
        seed = FIXED_SEED  # a Harbor task fixes the seed on the game side, whatever the solver asks for
    elif seed is None:
        seed = secrets.randbelow(2**31)  # the default: the server picks

    game = await BrowserGame.open(await shared_browser(), game_name)
    frame, state = await game.reset(seed)
    info = {"solver": solver, "header": HEADER.format, "format": "rgb24", "width": FRAME_SIZE, "height": FRAME_SIZE, "fps": FPS}
    # The game's brief, from its game.json: the only game-specific text a player gets, person or solver alike.
    info["brief"] = json.loads((GAMES_DIR / game_name / "game.json").read_text()).get("brief", "")
    recorder = Recorder(game_name, seed, info)
    recorder.keep(0, frame, float(state["score"]), bool(state["done"]), cooldown=False)  # the start, before any input
    await ws.send_text(json.dumps({"type": "start", "recording": recorder.id, **info}))

    pending = Action()
    pending_notes: list[str] = []  # notes never reach the game; they are recorded with the frame they arrive on
    step_requested = False  # a step message arrived: advance one frame while paused
    closed = asyncio.Event()

    async def receive_actions() -> None:
        nonlocal pending, step_requested
        try:
            while True:
                data = json.loads(await ws.receive_text())
                if data.get("type") == "ping":  # lets the player show the network round trip
                    await ws.send_text(json.dumps({"type": "pong", "t": data.get("t")}))
                    continue
                if data.get("type") == "step":
                    step_requested = True
                    continue
                if data.get("notes"):
                    pending_notes.append(str(data["notes"]))
                pending = pending.merge(action_from_json(data), collect_pointer=game_name == "orchard-slash")
        except (WebSocketDisconnect, RuntimeError):
            closed.set()

    receiver = asyncio.create_task(receive_actions())
    loop = asyncio.get_running_loop()
    next_tick = loop.time()
    late = 0
    started = loop.time()  # when work on the current frame began
    n = 0  # the frame index: every frame sent, paused or not
    paused = False
    held_back = Action()  # releases and cursor moves made while paused, given to the game when it resumes
    step_input = Action()  # presses made while paused, given to the game only by a step
    try:
        # Frame 0 is the reset frame; every later frame follows one action.
        while not closed.is_set():
            work = min(65535, round((loop.time() - started) * 10000))
            await ws.send_bytes(HEADER.pack(n, int(state["done"]), int(paused), work) + frame.tobytes())
            if state["done"]:
                recorder.keep(n, frame, float(state["score"]), True, cooldown=False)  # the frame the game ended on
                _performances[recorder.id] = results(state).get("performance")
                await ws.send_text(json.dumps({"type": "end", "frames": n, "late_frames": late, "recording": recorder.id}))
                break
            next_tick += 1 / FPS
            delay = next_tick - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            else:
                late += 1
            action, pending = pending, Action()
            notes, pending_notes = pending_notes, []
            # A Harbor task's engine never pauses, so a solver cannot stop the clock.
            toggle = PAUSE in action.keys_down and not ENGINE_ONLY
            step = paused and not toggle and step_requested and not ENGINE_ONLY
            step_requested = False
            # Keep the frame on screen just before an action applies: what the player saw when acting. A press or
            # release keeps it unless one was kept in the last 6 frames, a cursor move in the last 18, and a pause,
            # resume or step always. While playing, a frame is also kept when none has been for 10 seconds.
            pressed = bool(action.keys_down or action.keys_up or action.mouse_down or action.mouse_up)
            cooldown = PRESS_COOLDOWN if pressed else MOVE_COOLDOWN
            if toggle or step or (not action.is_empty() and recorder.wants_frame(n, cooldown)) or (not paused and recorder.idle(n)):
                recorder.keep(n, frame, float(state["score"]), bool(state["done"]))
            n += 1
            if not action.is_empty() or notes:
                recorder.action(n, action_to_json(action) if not action.is_empty() else {}, "\n".join(notes))
            if toggle:
                paused = not paused
                recorder.pause(n, paused)
            action = replace(action, keys_down=action.keys_down - {PAUSE}, keys_up=action.keys_up - {PAUSE})
            started = loop.time()
            if paused:
                held_back = held_back.merge(Action(mouse=action.mouse, mouse_up=action.mouse_up, keys_up=action.keys_up,
                                                   pointer_path=[{**p, "mouse_down": []} for p in action.pointer_path]))
                step_input = step_input.merge(Action(mouse_down=action.mouse_down, keys_down=action.keys_down,
                                                     pointer_path=action.pointer_path))
                if not step:
                    continue
                # One frame of play: the recording marks it as playing, so a replay steps the game here.
                recorder.pause(n, False)
                recorder.pause(n + 1, True)
                step_action = held_back.merge(step_input)
                step_action.pointer_path = step_input.pointer_path
                frame, state = await game.step(step_action)
                held_back = step_input = Action()
                continue
            frame, state = await game.step(held_back.merge(action))
            held_back = step_input = Action()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        recorder.close(score=state["score"], frames=n, done=bool(state["done"]), late_frames=late, **results(state))
        if not ENGINE_ONLY:
            with contextlib.suppress(Exception):
                viewer.render(recorder.dir)
        receiver.cancel()
        await game.close()
        with contextlib.suppress(Exception):
            await ws.close()


async def frame_hashes(request) -> JSONResponse:
    """Checksums of raw frames for a fixed seed and input script.

    Comparing the result from two hosts (say a Harbor container and a laptop) shows whether they draw the
    game identically, before any compression.
    """
    game_name = request.path_params["game"]
    if game_name not in game_names():
        return JSONResponse({"error": f"unknown game {game_name}"}, status_code=404)
    seed = int(request.query_params.get("seed", 0))
    game = await BrowserGame.open(await shared_browser(), game_name)
    try:
        frame, _ = await game.reset(seed)
        hashes = [hashlib.sha256(frame.tobytes()).hexdigest()[:16]]
        for i in range(1, 121):
            tap = {"ArrowLeft"} if i % 7 == 0 else {" "} if i % 40 == 0 else set()
            frame, _ = await game.step(Action(keys_down=tap, keys_up=tap))
            if i % 30 == 0:
                hashes.append(hashlib.sha256(frame.tobytes()).hexdigest()[:16])
    finally:
        await game.close()
    return JSONResponse({"game": game_name, "seed": seed, "frames": [0, 30, 60, 90, 120], "sha256": hashes})


async def games(request) -> JSONResponse:
    return JSONResponse({"games": game_names()})


async def performance(request) -> JSONResponse:
    """A finished game's performance, by its recording. A Harbor task's engine has no such route, so a solver never
    gets it."""
    recording_id = request.path_params["recording"]
    if recording_id not in _performances:
        return JSONResponse({"error": "no finished game with that recording"}, status_code=404)
    return JSONResponse({"performance": _performances[recording_id]})


async def home(request) -> RedirectResponse:
    return RedirectResponse("/games/")


# One headless browser per server process, started on first use; each game gets its own page.
_browser = None
_browser_lock = asyncio.Lock()


async def shared_browser():
    global _browser
    async with _browser_lock:
        if _browser is None or not _browser[1].is_connected():
            _browser = await launch_browser()
        return _browser[1]


@contextlib.asynccontextmanager
async def lifespan(app):
    yield
    if _browser is not None:
        pw, browser = _browser
        await browser.close()
        await pw.stop()


class FreshStaticFiles(StaticFiles):
    """Static files that browsers revalidate every time, so players never run an old copy after a deploy."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app() -> Starlette:
    if ENGINE_ONLY:
        return Starlette(routes=[Route("/api/games", games), WebSocketRoute("/ws/{game}", play)], lifespan=lifespan)
    return Starlette(
        routes=[
            Route("/", home),
            Route("/api/games", games),
            Route("/api/frame-hashes/{game}", frame_hashes),
            Route("/api/performance/{recording}", performance),
            WebSocketRoute("/ws/{game}", play),
            Mount("/games", FreshStaticFiles(directory=GAMES_DIR, html=True)),
        ],
        # The player page may be hosted elsewhere (GitHub Pages) and point at this server with ?server=.
        middleware=[Middleware(CORSMiddleware, allow_origins=["*"])],
        lifespan=lifespan,
    )


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="Serve the realtime games locally.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--seed", type=int, help="play every game with this seed, as a Harbor task does")
    parser.add_argument("--engine-only", action="store_true", help="one game, and only the engine served, as in a Harbor task")
    parser.add_argument("--recordings", type=Path, help="the folder for recordings (default: ~/.realtime-framework/recordings)")
    args = parser.parse_args()
    global FIXED_SEED, ENGINE_ONLY
    FIXED_SEED, ENGINE_ONLY = args.seed, args.engine_only
    if args.recordings:
        recording.RECORDINGS_DIR = args.recordings
    # No per-message compression on the websocket: deflating every frame would cost the loop that steps the game
    # more time than it saves sending, and frames late on that loop slow the game below real time.
    uvicorn.run(create_app(), host=args.host, port=args.port, ws_per_message_deflate=False)


if __name__ == "__main__":
    main()
