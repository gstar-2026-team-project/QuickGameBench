"""A Paddle Bounce solver with no LLM: moves the paddle to where the ball will come down, every time.

Goal of the game: bounce a ball on a table tennis paddle 5 times in a row within 45 s, seen from straight above. The
paddle's face heads for the point 146 px up and to the left of the pointer, which holds it by its handle, with a lag,
and the ball bounces each time it comes down onto the paddle's face, then flies to a new spot, curved by its spin.

What it sees is the ball: the orange disc, found by its colour on the table, which gives where it is drawn and how
large. The camera is straight above, so a ball drawn s times its size at the face is at height h = Z_CAM (1 - 1/s),
and over the point of the face's plane C + (drawn - C) / s. From the ball's points over the last frames it fits a
path across the table, curved by the ball's spin, and, knowing gravity, a parabola in height, and moves the pointer
to where that path is when the parabola comes down to the face, holding the handle that far below and to the right
of it, inside the frame. A ball cut off by the edge of the table is not read.

It knows the game's camera and gravity from paddle-bounce.js, and only uses what every solver gets: 768x768 frames
from the interface, and pointer moves sent back.

Usage: uv run python games/paddle-bounce/oracle/solver.py [server-url]
"""

import math
import sys

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

# The camera, the ball and gravity, from games/paddle-bounce/paddle-bounce.js, in px and seconds.
FPS = 24
CX, CY, Z_CAM = 384, 414, 2200
BALL_R = 22
GRAVITY = 2400
HUD_H = 59
TABLE_X = (50, 718)                    # where it looks for the ball: the table between its white side lines
AREA = (70, 120, 698, 730)             # the paddle's centre stays in this box
GRIP = (146 * 0.6, 146 * 0.8)          # the pointer holds the handle this far below and to the right of the face's centre
FIT = 40                               # it fits the ball's points since it last turned upward, up to 40
CURVED = 8                             # and its curve once it has 8 of them
MOVE = 2                               # it moves the pointer again once its aim shifts by more than 2 px


def find_ball(frame: np.ndarray) -> tuple[float, float, float] | None:
    """Where the ball is drawn and its radius, in px, or None if no ball is in sight. The ball is the only saturated
    orange: its colours have green from 0.31 to 0.62 of their red and blue under 0.23 of it, unlike the red rubber, the
    light wood of the blade and the handle, where the two meet, and the blue table. Its glint and its darkest edge are
    left out, so its size is taken from how far it reaches across and down, among the orange near its middle: within
    1.35 times the radius its area gives, which leaves out any stray pixel of the right colour."""
    region = frame[HUD_H:, TABLE_X[0]:TABLE_X[1]].astype(np.int32)
    r, g, b = region[..., 0], region[..., 1], region[..., 2]
    mask = (r > 80) & (100 * g > 31 * r) & (100 * g < 62 * r) & (100 * b < 23 * r)
    ys, xs = np.nonzero(mask)
    if len(xs) < 40:
        return None
    mx, my = np.median(xs), np.median(ys)
    reach = 1.35 * math.sqrt(len(xs) / math.pi) + 2
    near = (xs - mx) ** 2 + (ys - my) ** 2 < reach ** 2
    xs, ys = xs[near], ys[near]
    if len(xs) < 40:
        return None
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    if x0 == 0 or y0 == 0 or x1 == region.shape[1] or y1 == region.shape[0]:
        return None  # cut off, so its size cannot be read
    radius = (x1 - x0 + y1 - y0) / 4
    return (x0 + x1) / 2 + TABLE_X[0], (y0 + y1) / 2 + HUD_H, radius


def to_plane(seen: tuple[float, float, float]) -> tuple[float, float, float]:
    """The ball's point on the face's plane and its height above it, from where it is drawn and how large."""
    sx, sy, radius = seen
    s = max(radius / BALL_R, 0.9)
    return CX + (sx - CX) / s, CY + (sy - CY) / s, Z_CAM * (1 - 1 / s)


def landing(points: list[tuple[int, float, float, float]], now: int) -> tuple[float, float]:
    """Where the ball comes down to the face, from its points (frame, x, y, h) since it last turned upward, fitted by
    least squares: in height a parabola under gravity, and across, as its spin curves it with a steady sideways push,
    a parabola too once it has CURVED points, and a straight line before."""
    if len(points) < 3:
        return points[-1][1], points[-1][2]
    t = np.array([p[0] for p in points], float) / FPS
    x, y, h = (np.array([p[i] for p in points], float) for i in (1, 2, 3))
    s = t - t[-1]
    # Height: h + g s² / 2 = h0 + vh s, a straight line in s.
    a = np.vstack([np.ones_like(s), s]).T
    h0, vh = np.linalg.lstsq(a, h + GRAVITY * s ** 2 / 2, rcond=None)[0]
    # It comes down to the face when h0 + vh τ - g τ² / 2 = 0, τ after the last point.
    tau = (vh + math.sqrt(max(vh * vh + 2 * GRAVITY * max(h0, 0.0), 0.0))) / GRAVITY
    if len(points) >= CURVED:
        q = np.vstack([np.ones_like(s), s, s * s / 2]).T
        (x0, vx, ax), (y0, vy, ay) = (np.linalg.lstsq(q, v, rcond=None)[0] for v in (x, y))
        return float(x0 + vx * tau + ax * tau * tau / 2), float(y0 + vy * tau + ay * tau * tau / 2)
    (x0, vx), (y0, vy) = (np.linalg.lstsq(a, v, rcond=None)[0] for v in (x, y))
    if math.hypot(vx, vy) < 20:  # a ball barely moving yet, as one just dropped, comes down near where it is
        return float(x.mean()), float(y.mean())
    return float(x0 + vx * tau), float(y0 + vy * tau)


class Oracle:
    def __init__(self):
        self.points: list[tuple[int, float, float, float]] = []  # the ball's (frame, x, y, h) since it last turned upward
        self.aim: tuple[float, float] | None = None              # where the pointer was last sent

    def act(self, frame_index: int, frame: np.ndarray) -> Action | None:
        """The action for this frame, if any: the pointer moved so the face is where the ball will come down."""
        seen = find_ball(frame)
        if seen is None:
            return None
        x, y, h = to_plane(seen)
        if self.points:
            last = self.points[-1]
            # A new flight: the ball turned upward off the face, or a new ball appeared somewhere else.
            rose = h > last[3] + 25 and last[3] < 160
            jumped = math.hypot(x - last[1], y - last[2]) > 60 + 12 * (frame_index - last[0])
            if rose or jumped or frame_index < last[0]:
                self.points = []
        self.points = (self.points + [(frame_index, x, y, h)])[-FIT:]
        tx, ty = landing(self.points, frame_index)
        tx, ty = min(max(tx, AREA[0]), AREA[2]), min(max(ty, AREA[1]), AREA[3])
        if self.aim is not None and math.hypot(tx - self.aim[0], ty - self.aim[1]) <= MOVE:
            return None
        self.aim = (tx, ty)
        return Action(mouse=(min(round(tx + GRIP[0]), 767), min(round(ty + GRIP[1]), 767)))


def play(url: str, verbose: bool = True, seed: int | None = None) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="paddle-bounce")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="paddle-bounce-oracle"), environment) as session:
        oracle = Oracle()
        seen = session.wait_for_frame(-1, timeout=60)
        while not session.done:
            # The frame and its number, read together: the oracle times the ball by the frames.
            frame = session.latest_frame()
            while seen != session.frame_index:
                seen = session.frame_index
                frame = session.latest_frame()
            action = oracle.act(seen, frame)
            if action is not None:
                session.act(action)
            seen = session.wait_for_frame(seen, timeout=5)
        if verbose:
            secs = session.frame_index / 24
            print(f"game over after {secs:.1f} s ({session.frame_index} frames)")
            if "recording" in session.start_info:
                print(f"recording: {session.start_info['recording']}")
        return session


if __name__ == "__main__":
    play(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000")
