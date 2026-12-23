"""A Cup Shuffle solver with no LLM: follows the three cups through every swap and picks the one over the coin.

It finds the cups by their colours, as three separate shapes, and matches each to where a cup was in the frame before,
choosing the matching that moves the cups least. A cup moves at most 84 pixels a frame, counting x and y, and two cups'
centres stay at least 150 pixels apart in x or in y, so that matching follows each cup. The cup over the coin is the one nearest the coin whenever the
coin shows. It clicks the lifted cup while the game asks for that, and clicks the coin's cup while the pick timer runs.
It uses only what every solver gets: frames, and actions sent back.

Usage: uv run python games/cup-shuffle/oracle/solver.py [server-url]
"""

import itertools
import sys
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

# Layout and colours from games/cup-shuffle/cup-shuffle.js.
FIELD_TOP, FIELD_BOTTOM = 96, 664
def rgb(*hexes: str) -> np.ndarray:
    return np.array([tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in hexes])


CUP_COLOURS = rgb("#8c4532", "#b25a40", "#c86b4c", "#d27a58", "#c46a4c", "#ac583f", "#934a35", "#7a3c2b",
                  "#e6a07c", "#e8cfa6", "#d9876a", "#b9603f", "#6a3224", "#9c4b36")
COIN_COLOURS = rgb("#f2b84b", "#ffd98a", "#b9832c")
INK = (0xE6, 0xE9, 0xEF)          # the line under the table that asks for a click on the lifted cup
TIMER = (0x8D, 0x99, 0xAB)        # the pick timer, shown while the game waits for a pick
CUE_ROWS = slice(682, 722)
GRID = 4                          # cups are found on every 4th pixel, plenty for shapes 140 pixels wide
CLICK_Y = 400


def mask_of(pixels: np.ndarray, colours: np.ndarray) -> np.ndarray:
    m = np.zeros(pixels.shape[:2], bool)
    for c in colours:
        m |= (pixels == c).all(axis=-1)
    return m


def find_cups(frame: np.ndarray) -> list[tuple[float, float]]:
    """The centres of the cups' shapes, largest first, from the pixels in the cup colours, joined where they touch."""
    grid = mask_of(frame[FIELD_TOP:FIELD_BOTTOM:GRID, ::GRID].astype(int), CUP_COLOURS)
    seen = np.zeros_like(grid)
    shapes = []
    for y0, x0 in zip(*np.nonzero(grid)):
        if seen[y0, x0]:
            continue
        seen[y0, x0] = True
        queue, cells = deque([(y0, x0)]), []
        while queue:
            y, x = queue.popleft()
            cells.append((y, x))
            for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= ny < grid.shape[0] and 0 <= nx < grid.shape[1] and grid[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    queue.append((ny, nx))
        ys, xs = np.array(cells).T
        shapes.append((len(cells), (xs.min() + xs.max()) / 2 * GRID, (ys.min() + ys.max()) / 2 * GRID + FIELD_TOP))
    shapes.sort(reverse=True)
    return [(x, y) for _, x, y in shapes[:3]]


def find_coin(frame: np.ndarray) -> float | None:
    ys, xs = np.nonzero(mask_of(frame[FIELD_TOP:FIELD_BOTTOM].astype(int), COIN_COLOURS))
    return None if len(xs) < 20 else (xs.min() + xs.max()) / 2


def cue(frame: np.ndarray) -> str | None:
    """What the game waits for: "start", "pick", or None."""
    rows = frame[CUE_ROWS].astype(int)
    if (rows == INK).all(axis=-1).sum() > 100:
        return "start"
    if (rows == TIMER).all(axis=-1).any():
        return "pick"
    return None


@dataclass
class Oracle:
    """The decisions: given each frame as it arrives, and its number, the action to send, if any.

    It sees only frames and sends only actions, so the same decisions play in real time (play below)
    or as fast as a test can step the game. It keeps where each cup is, and which one is over the coin.
    """

    cups: list[tuple[float, float]] = field(default_factory=list)
    coin: int | None = None           # the index in cups of the cup over the coin
    answered: str | None = None       # the cue already answered, so each is answered once

    def act(self, seen: int, frame: np.ndarray) -> Action | None:
        found = find_cups(frame)
        if len(found) == 3:
            if len(self.cups) == 3:
                # Keep each cup's index: the matching that moves the three cups least.
                order = min(itertools.permutations(range(3)),
                            key=lambda p: sum(abs(found[p[i]][0] - c[0]) + abs(found[p[i]][1] - c[1]) for i, c in enumerate(self.cups)))
                found = [found[i] for i in order]
            self.cups = found
        coin = find_coin(frame)
        if coin is not None and len(self.cups) == 3:
            self.coin = min(range(3), key=lambda i: abs(self.cups[i][0] - coin))
        now = cue(frame)
        if now != self.answered:
            self.answered = None
        if now is None or now == self.answered:
            return None
        if now == "start":
            if coin is None:
                return None
            self.answered = now
            return Action(mouse=(int(round(coin)), CLICK_Y), mouse_down={"left"})
        if self.coin is None or len(self.cups) != 3:
            return None
        self.answered = now
        return Action(mouse=(int(round(self.cups[self.coin][0])), CLICK_Y), mouse_down={"left"})


def play(url: str, seed: int | None = None, verbose: bool = True) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="cup-shuffle")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="cup-shuffle-oracle"), environment) as session:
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
