"""A Bounce Catch solver with no LLM: finds the flying balls in the frames, predicts where each lands, and moves the basket there.

It finds balls by their two amber colours and follows each from frame to frame. Every ball falls the same way, thrown
down and speeding up under gravity for exactly its flight, so the rows it has fallen give the frames it has left. Its sideways
speed comes from the columns it has moved since its last bounce, so the longer it flies straight the better the
estimate. Unfolding the walls, it predicts where the ball reaches the floor, and points the mouse at the landing of
the ball that lands first.
It uses only what every solver gets: frames, and actions sent back.

Usage: uv run python games/bounce-catch/oracle/solver.py [server-url]
"""

import sys
from dataclasses import dataclass, field

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

# Layout and colours from games/bounce-catch/bounce-catch.js.
XMIN, XMAX = 44, 724            # the ball's centre between the walls
Y0, YL = 120, 684               # the launcher and the floor, for the ball's centre
BX_MIN, BX_MAX = 64, 704        # the basket's centre
BASKET_Y = 690                  # a mouse y over the field, any will do
BALL_COLOURS = np.array([(0xF2, 0xB8, 0x4B), (0xFF, 0xD9, 0x8A)])
FIELD_TOP, FIELD_BOTTOM = 64, 700
MATCH_PX = 40                   # a ball moves at most this far between frames
FLIGHT, THROW = 4 * 24, 0.5     # a flight's frames, and the share of its mean speed a ball is thrown down at


def frames_left(y: float) -> float:
    """The frames a flying ball at height y has left: its fall is the share THROW s + (1 - THROW) s^2 of the drop."""
    q = min(1.0, max(0.0, (y - Y0) / (YL - Y0)))
    s = (-THROW + (THROW * THROW + 4 * (1 - THROW) * q) ** 0.5) / (2 * (1 - THROW))
    return (1 - s) * FLIGHT


def find_balls(frame: np.ndarray) -> list[tuple[float, float]]:
    """The centres of the balls in a frame, from the pixels in either ball colour, grouped by rows that touch."""
    field_ = frame[FIELD_TOP:FIELD_BOTTOM].astype(int)
    mask = np.zeros(field_.shape[:2], bool)
    for c in BALL_COLOURS:
        mask |= (field_ == c).all(axis=-1)
    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return []
    # Balls are far apart, so pixels within a ball's size of each other belong to one ball.
    order = np.argsort(ys, kind="stable")
    ys, xs = ys[order], xs[order]
    groups: list[list[int]] = []
    for i in range(len(ys)):
        for g in groups:
            j = g[-1]
            if abs(int(ys[i]) - int(ys[j])) <= 26 and abs(int(xs[i]) - int(xs[g[0]])) <= 26:
                g.append(i)
                break
        else:
            groups.append([i])
    centres = []
    for g in groups:
        if len(g) < 40:
            continue
        centres.append(((xs[g].min() + xs[g].max() + 1) / 2, (ys[g].min() + ys[g].max() + 1) / 2 + FIELD_TOP))
    return centres


def fold(u: float) -> float:
    span = XMAX - XMIN
    m = (u - XMIN) % (2 * span)
    return XMIN + (m if m <= span else 2 * span - m)


@dataclass
class Track:
    """One ball followed from frame to frame."""

    x: float
    y: float
    first_frame: int                 # when it was first seen flying
    first_y: float
    seg_frame: int                   # when its current straight run began, after the last bounce
    seg_x: float
    direction: int = 0               # its sideways direction on this run, once known

    def landing(self, frame: int) -> tuple[float, float] | None:
        """The frame and x where it reaches the floor, or None while too little is known."""
        if frame - self.first_frame < 2 or self.y <= self.first_y:
            return None
        dt = frame - self.seg_frame
        vx = (self.x - self.seg_x) / dt if dt >= 2 else 0.0
        remaining = frames_left(self.y)
        return frame + remaining, fold(self.x + vx * remaining)


@dataclass
class Oracle:
    """The decisions: given each frame as it arrives, and its number, the action to send, if any.

    It sees only frames and sends only actions, so the same decisions play in real time (play below)
    or as fast as a test can step the game. It keeps the balls it is following.
    """

    tracks: list[Track] = field(default_factory=list)
    aim: int | None = None

    def act(self, seen: int, frame: np.ndarray) -> Action | None:
        """A mouse move to the next landing, or nothing when the aim is unchanged."""
        balls = [(x, y) for x, y in find_balls(frame) if y > Y0 + 1]  # one still in the launcher has not set off
        tracks = []
        for x, y in balls:
            near = [t for t in self.tracks if abs(t.x - x) <= MATCH_PX and 0 <= y - t.y <= MATCH_PX]
            if not near:
                tracks.append(Track(x, y, seen, y, seen, x))
                continue
            t = min(near, key=lambda t: abs(t.x - x) + abs(t.y - y))
            step = np.sign(x - t.x)
            if step and t.direction and step != t.direction:  # a bounce: a new straight run starts here
                t.seg_frame, t.seg_x, t.direction = seen, x, int(step)
            elif step and not t.direction:
                t.direction = int(step)
            t.x, t.y = x, y
            tracks.append(t)
        self.tracks = tracks
        landings = [l for t in tracks if (l := t.landing(seen))]
        if not landings:
            return None
        _, x = min(landings)
        aim = int(round(min(BX_MAX, max(BX_MIN, x))))
        if aim == self.aim:
            return None
        self.aim = aim
        return Action(mouse=(aim, BASKET_Y))


def play(url: str, seed: int | None = None, verbose: bool = True) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="bounce-catch")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="bounce-catch-oracle"), environment) as session:
        oracle = Oracle()
        seen = session.wait_for_frame(-1, timeout=60)
        while not session.done:
            action = oracle.act(seen, session.latest_frame())
            if action is not None:
                session.act(action)
            seen = session.wait_for_frame(seen, timeout=5)
        if verbose:
            print(f"game over after {session.frame_index} frames")
            if session.start_info.get("recording"):
                print(f"recording: {session.start_info['recording']}")
        return session


if __name__ == "__main__":
    play(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000")
