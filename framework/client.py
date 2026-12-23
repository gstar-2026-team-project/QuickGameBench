"""Endpoint client: play a game served by framework.server from Python.

RemoteSession: read frames with latest_frame(), send input with act(). Every frame is received, as raw RGB; which ones the agent looks at
is up to the agent. A solver never gets the score, during the game or after it: the game is graded from the server's recording.
"""

import json
import threading
from typing import NotRequired, TypedDict

import numpy as np
from websockets.sync.client import connect

from framework.action import Action
from framework.browser import action_to_json
from framework.server import HEADER


class SolverConfig(TypedDict):
    """Who is playing; stored with the recording."""

    name: str  # for example "clear-two-oracle", "claude-agent-sdk" or "human"
    main_model: NotRequired[str]  # the main model behind the solver, if any
    config_string: NotRequired[str]  # how the solver is configured, free text, shown with the recording


class EnvironmentConfig(TypedDict):
    """What to play."""

    game: str  # a folder in games/, for example "clear-two"
    seed: NotRequired[int]  # by default there is none, and the server picks one at random


class RemoteSession:
    def __init__(self, url: str, solver: SolverConfig, environment: EnvironmentConfig):
        """url is the server's base address, for example http://127.0.0.1:8000, or http://game:8000 in a Harbor task."""
        ws_url = url.rstrip("/").replace("https://", "wss://").replace("http://", "ws://")
        self._ws = connect(f"{ws_url}/ws/{environment['game']}", max_size=None)
        self._ws.send(json.dumps({"type": "hello", "solver": solver, "environment": environment}))
        self._lock = threading.Lock()
        self._new_frame = threading.Condition(self._lock)
        self._frame: np.ndarray | None = None
        self.frame_index = -1
        self.done = False
        self.paused = False
        self.bytes_received = 0
        self.error: Exception | None = None
        self.result: dict | None = None  # the server's end message: the frames sent, those sent late, and the recording's id
        self.start_info = json.loads(self._ws.recv())
        self.brief: str = self.start_info.get("brief", "")  # the game's brief, the only game-specific text a player gets
        self._thread = threading.Thread(target=self._receive, daemon=True)
        self._thread.start()

    def __enter__(self) -> "RemoteSession":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self._ws.close()
        self._thread.join(timeout=2)

    def latest_frame(self) -> np.ndarray | None:
        with self._lock:
            return self._frame

    def wait_for_frame(self, after: int, timeout: float | None = None) -> int:
        """Block until a frame newer than `after` arrives (or the episode ends); return its index."""
        with self._new_frame:
            self._new_frame.wait_for(lambda: self.frame_index > after or self.done, timeout)
            return self.frame_index

    def act(self, action: Action, notes: str | None = None) -> None:
        """Send one action. Notes never reach the game; they are recorded for review."""
        if not self.done:
            data = action_to_json(action)
            if notes:
                data["notes"] = notes
            self._ws.send(json.dumps(data))

    def _receive(self) -> None:
        try:
            for message in self._ws:
                if isinstance(message, str):
                    data = json.loads(message)
                    if data.get("type") == "end":
                        self.result = data
                        break
                    continue
                index, done, paused, _work = HEADER.unpack_from(message)
                self.bytes_received += len(message)
                size = (self.start_info["height"], self.start_info["width"], 3)
                rgb = np.frombuffer(message, np.uint8, offset=HEADER.size).reshape(size).copy()  # a copy solvers may write to
                with self._new_frame:
                    self._frame = rgb
                    self.frame_index, self.done = index, bool(done)
                    self.paused = bool(paused)  # Escape pauses and resumes; while paused the game does not advance
                    self._new_frame.notify_all()
        except Exception as e:  # keep the reason; the session ends either way
            self.error = e
        finally:
            with self._new_frame:
                self.done = True
                self._new_frame.notify_all()
