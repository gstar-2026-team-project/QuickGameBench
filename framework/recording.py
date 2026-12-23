"""Gameplay records: every action, the result, and the frames just before some actions.

A recording is a folder <id>/ in RECORDINGS_DIR holding:
  meta.json      game, solver (name, main model and config string), the game's brief, seed, start and end time, score, frames, late frames,
                 frame format and size, the milestones reached ({id: frame or null}), the game's latency and gameplay if it reports them,
                 and, for a finished game, the result the game published (games/REQUIREMENTS.md) with its performance
  actions.jsonl  one line per non-empty action or note: {"frame": n, "action": {...}, "notes": "..."},
                 where frame n is the frame the action produced; notes never reach the game
  frames.jsonl   one line per kept frame: {"frame": n, "score": ..., "done": ...}
  frames/<n>.png the kept frames: the first frame, and the frame just before an action, 6 frames apart at least for a press or release
                 and 18 for a cursor move, and always
                 the frame just before Escape, which pauses and resumes every game
  meta.json also lists the pauses: {"frame": n, "paused": true or false} for each pause and resume,
  where frame n is the first frame paused, or the first frame playing again. Frame numbers count
  every frame sent, paused or not; the game is not stepped while paused.

Not every frame is kept. The games are deterministic, so the seed and the actions replay the rest.
Locally recordings go to ~/.realtime-framework/recordings, outside the repository (the server's --recordings sets the folder).
The format is described in RECORDINGS.md.
"""

import json
import secrets
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from framework import png
from framework.env import FPS

ROOT = Path(__file__).resolve().parent.parent
RECORDINGS_DIR = Path.home() / ".realtime-framework" / "recordings"  # the server's --recordings replaces it
KEEP = 500  # oldest are deleted beyond this
# Frames after a kept frame before another is kept: for a key or button press or release, and for anything else.
PRESS_COOLDOWN = 6
MOVE_COOLDOWN = 18
IDLE = 10 * FPS  # frames with none kept, after which the next is kept though no action came: 10 seconds


def new_id(game: str) -> str:
    return f"{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}-{game}-{secrets.token_hex(3)}"


class Recorder:
    def __init__(self, game: str, seed: int, info: dict):
        self.id = new_id(game)
        self.dir = RECORDINGS_DIR / self.id
        (self.dir / "frames").mkdir(parents=True, exist_ok=True)
        self.meta = {"id": self.id, "game": game, "seed": seed, "started": time.time(), **info}
        self._frames = open(self.dir / "frames.jsonl", "w")
        self._actions = open(self.dir / "actions.jsonl", "w")
        self._png = ThreadPoolExecutor(1)  # PNG encoding stays off the game loop
        self._last_kept: int | None = None
        self._latest = 0  # the latest frame kept, the start included
        self._write_meta()
        _prune()

    def wants_frame(self, frame: int, cooldown: int = PRESS_COOLDOWN) -> bool:
        """Whether to keep this frame: none was kept within the last `cooldown` frames."""
        return self._last_kept is None or frame - self._last_kept >= cooldown

    def idle(self, frame: int) -> bool:
        """Whether to keep this frame though no action came: none was kept, the start included, in the last IDLE frames."""
        return frame - self._latest >= IDLE

    def keep(self, frame: int, rgb: np.ndarray, score: float, done: bool, cooldown: bool = True) -> None:
        """Keep this frame. cooldown=False keeps it without delaying the next: the start frame."""
        self._latest = frame
        if cooldown:
            self._last_kept = frame
        self._frames.write(json.dumps({"frame": frame, "score": score, "done": done}) + "\n")
        rgb = rgb.copy()  # the game updates its frame in place on the next step
        self._png.submit(lambda: (self.dir / "frames" / f"{frame}.png").write_bytes(png.encode_indexed(rgb)))

    def pause(self, frame: int, paused: bool) -> None:
        """Record that the game paused (or resumed) from this frame on."""
        self.meta.setdefault("pauses", []).append({"frame": frame, "paused": paused})

    def action(self, frame: int, action: dict, notes: str = "") -> None:
        record = {"frame": frame, "action": action}
        if notes:
            record["notes"] = notes
        self._actions.write(json.dumps(record) + "\n")

    def close(self, **result) -> None:
        self._png.shutdown(wait=True)
        self._frames.close()
        self._actions.close()
        self.meta.update(result, ended=time.time())
        self._write_meta()

    def _write_meta(self) -> None:
        (self.dir / "meta.json").write_text(json.dumps(self.meta, indent=1))


def _prune() -> None:
    dirs = sorted((d for d in RECORDINGS_DIR.iterdir() if d.is_dir()), key=lambda d: d.name)
    for d in dirs[:-KEEP] if len(dirs) > KEEP else []:
        shutil.rmtree(d, ignore_errors=True)
