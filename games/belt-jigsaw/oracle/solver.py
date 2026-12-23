"""A Belt Jigsaw solver with no LLM: matches each piece it sees against the half-size picture, then puts it in place.

The half-size picture on the right is every second pixel of the full picture, so a piece halved the same way, every
second pixel of its 128, is exactly one of the picture's nine 64-pixel tiles. The belt runs by itself, at a speed that
changes, so each frame it finds the pieces wholly in view by the run of 128 columns across the belt that are not the
belt's own colours, measures the belt's speed from how far they moved since the frame before, and does one thing: if
the frame shows a piece selected, by its bright outline, it puts that piece in its place, and otherwise it selects a
wanted piece clear of both ends of the belt, aiming at its centre where it will be when the click lands.
It uses only what every solver gets: frames, and actions sent back.

Usage: uv run python games/belt-jigsaw/oracle/solver.py [server-url]
"""

import sys
from dataclasses import dataclass

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

# Layout and colours from games/belt-jigsaw/belt-jigsaw.js.
PIECE, TILE = 128, 64
FRAME_X, FRAME_Y = 40, 88               # the frame's top left; piece n goes in column n % 3 and row n // 3
REF_X, REF_Y = 520, 88                  # the half-size picture's top left
BELT_Y, BELT_X0, FEED_X = 568, 48, 696  # the belt's top, its left end and the feeder's mouth
GLOW = (0xFF, 0xD2, 0x5A)               # the selected piece's outline
BELT = [(0x17, 0x1B, 0x24), (0x20, 0x26, 0x2F), (0xFF, 0xD2, 0x5A), (0x9C, 0x7A, 0x2A), (0x09, 0x0B, 0x10)]
LEAD = 2                                # steps ahead it aims a click on the belt
SETTLE = 3                              # frames to wait after a click, for the frame to show it


def reference(frame: np.ndarray) -> list[np.ndarray]:
    """The picture's nine tiles, row by row."""
    return [frame[REF_Y + TILE * (n // 3):REF_Y + TILE * (n // 3 + 1), REF_X + TILE * (n % 3):REF_X + TILE * (n % 3 + 1)]
            for n in range(9)]


def which(frame: np.ndarray, x: int, y: int, tiles: list[np.ndarray]) -> int | None:
    """The piece whose full-size picture is at (x, y), or None if no tile matches it exactly."""
    half = frame[y:y + PIECE:2, x:x + PIECE:2]
    for n, tile in enumerate(tiles):
        if np.array_equal(half, tile):
            return n
    return None


def slot_xy(n: int) -> tuple[int, int]:
    return FRAME_X + PIECE * (n % 3), FRAME_Y + PIECE * (n // 3)


def pieces_in_view(frame: np.ndarray) -> list[int]:
    """The left edges of the pieces wholly on the belt: runs of exactly 128 columns, across its middle, of no belt colour."""
    row = frame[BELT_Y + PIECE // 2, BELT_X0:FEED_X]
    belt = np.zeros(len(row), bool)
    for c in BELT:
        belt |= (row == c).all(axis=-1)
    edges, x = [], 0
    while x < len(row):
        if belt[x]:
            x += 1
            continue
        start = x
        while x < len(row) and not belt[x]:
            x += 1
        if x - start == PIECE and start > 0 and x < len(row):
            edges.append(BELT_X0 + start)
    return edges


def selected_edge(frame: np.ndarray) -> int | None:
    """The left edge of the piece the frame shows selected, by the bright outline just above it, if it is wholly in view."""
    row = frame[BELT_Y - 2, BELT_X0:FEED_X]
    xs = np.flatnonzero((row == GLOW).all(axis=-1))
    if not len(xs):
        return None
    x = BELT_X0 + int(xs[0]) + 4 if xs[0] > 0 else BELT_X0 + int(xs[-1]) - PIECE - 3
    return x if BELT_X0 <= x and x + PIECE <= FEED_X else None


@dataclass
class Oracle:
    """The decisions: given each frame as it arrives, and its number, the action to send, if any.

    It sees only frames and sends only actions, so the same decisions play in real time (play below)
    or as fast as a test can step the game.
    """

    wait_until: int = 0
    last: tuple[int, list[int]] | None = None   # the frame number and piece edges it saw last, for the belt's speed

    def speed(self, seen: int, edges: list[int]) -> float:
        """Pixels a step the belt moved since the frame before, from the pieces seen in both."""
        last, self.last = self.last, (seen, edges)
        if last is None or seen <= last[0] or not edges or not last[1]:
            return 0.0
        steps = seen - last[0]
        moves = [min((e0 - e for e0 in last[1] if 0 <= e0 - e <= 12 * steps), default=None) for e in edges]
        moves = [m for m in moves if m is not None]
        return sum(moves) / len(moves) / steps if moves else 0.0

    def act(self, seen: int, frame: np.ndarray) -> Action | None:
        edges = pieces_in_view(frame)
        speed = self.speed(seen, edges)
        if seen < self.wait_until:
            return None
        tiles = reference(frame)
        placed = {n for n in range(9) if which(frame, *slot_xy(n), tiles) == n}
        x = selected_edge(frame)
        if x is not None:
            n = which(frame, x, BELT_Y, tiles)
            if n is not None and n not in placed:
                sx, sy = slot_xy(n)
                self.wait_until = seen + SETTLE
                return Action(mouse=(sx + PIECE // 2, sy + PIECE // 2), mouse_down={"left"})
        # Select a wanted piece far enough from both ends that it is still there when the click lands.
        for x in sorted(edges, reverse=True):
            centre = x + PIECE // 2 - round(speed * LEAD)
            if centre - PIECE // 2 < BELT_X0 + 64 or centre + PIECE // 2 > FEED_X - 8:
                continue
            n = which(frame, x, BELT_Y, tiles)
            if n is not None and n not in placed:
                self.wait_until = seen + SETTLE
                return Action(mouse=(centre, BELT_Y + PIECE // 2), mouse_down={"left"})
        return None


def play(url: str, seed: int | None = None, verbose: bool = True) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="belt-jigsaw")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="belt-jigsaw-oracle"), environment) as session:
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
