"""A Sinking Floor solver with no LLM: reads the floor and the miner from the frames and steps off marked stone.

It reads every tile as grey stone, dark marked stone, orange cracked stone or a hole from the colour of
its four corners, and finds the miner by its blue tunic. When the miner's tile is marked or cracked, it
taps the arrow key towards the best tile it can walk to: solid stone away from the other marked and
cracked tiles, near the middle. On safe stone it waits. After each tap it waits until it sees the miner
move, so a stale frame does not make it queue extra steps.
It uses only what every solver gets: frames, and actions sent back.

Usage: uv run python games/sinking-floor/oracle/solver.py [server-url]
"""

import sys
from collections import deque
from dataclasses import dataclass

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

# Layout and colours from games/sinking-floor/sinking-floor.js: 9x9 tiles of 72 pixels from (BX, BY).
N, TILE, BX, BY = 9, 72, 60, 96
SOLID, CRACK, HOLE, UNKNOWN, MARKED = 0, 1, 2, 3, 4
STONE = [(0x7D, 0x85, 0x95), (0x83, 0x8A, 0x99)]
WARM = [(0x94, 0x77, 0x6C), (0xA8, 0x80, 0x6E)]
LAVA = [(0x6E, 0x16, 0x08), (0xA8, 0x2A, 0x10), (0xE0, 0x50, 0x1A), (0xFF, 0x9A, 0x2E), (0x3A, 0x1A, 0x14),
        (0x6A, 0x60, 0x70), (0x5A, 0x4F, 0x5C), (0x4A, 0x3E, 0x48), (0x3A, 0x2E, 0x36), (0x7A, 0x6A, 0x70)]
MARK = [(0x6C, 0x72, 0x82)]
PLAYER = (0x3A, 0x6C, 0xFF)
CORNERS = [(8, 8), (59, 8), (8, 59), (59, 59)]  # inside the slab's bevel, away from its texture and cracks
CORNER_TOLERANCE = 12  # a corner's colour within this of a palette colour, per channel
TUNIC_TOLERANCE = 24
MOVES = {(-1, 0): "ArrowUp", (1, 0): "ArrowDown", (0, -1): "ArrowLeft", (0, 1): "ArrowRight"}
PATIENCE = 30  # frames to wait to see a tap move the miner before tapping again

PALETTE = np.array(STONE + WARM + LAVA + MARK)
CLASS = np.array([SOLID] * len(STONE) + [CRACK] * len(WARM) + [HOLE] * len(LAVA) + [MARKED] * len(MARK))
KINDS = np.array([SOLID, CRACK, HOLE, MARKED])
_R, _C, _K = np.meshgrid(np.arange(N), np.arange(N), np.arange(len(CORNERS)), indexing="ij")
SAMPLE_Y = BY + _R * TILE + 2 + np.array([dy for _, dy in CORNERS])[_K]
SAMPLE_X = BX + _C * TILE + 2 + np.array([dx for dx, _ in CORNERS])[_K]


def read_grid(frame: np.ndarray) -> np.ndarray:
    """Each tile's state by a vote of its four corners. Corners covered by the miner or effects abstain."""
    px = frame[SAMPLE_Y, SAMPLE_X].astype(int)                      # (N, N, 4, 3)
    diff = np.abs(px[..., None, :] - PALETTE).max(axis=-1)           # (N, N, 4, colours)
    cls = np.where(diff.min(axis=-1) <= CORNER_TOLERANCE, CLASS[diff.argmin(axis=-1)], UNKNOWN)
    counts = np.stack([(cls == k).sum(axis=-1) for k in KINDS], axis=-1)
    grid = KINDS[counts.argmax(axis=-1)]                             # ties go to the safer-looking class
    grid[counts.sum(axis=-1) == 0] = HOLE
    return grid


def read(frame: np.ndarray) -> dict:
    """The tile grid, and the miner's tile with whether it stands still on it, or None while it falls or respawns."""
    grid = read_grid(frame)
    board = frame[BY:BY + N * TILE, BX:BX + N * TILE].astype(int)
    ys, xs = np.nonzero((np.abs(board - PLAYER) <= TUNIC_TOLERANCE).all(axis=-1))
    player = None
    if len(xs) >= 40:
        fx, fy = (xs.mean() - 36) / TILE, (ys.mean() - 38) / TILE
        r, c = int(round(fy)), int(round(fx))
        if 0 <= r < N and 0 <= c < N:
            player = (r, c, abs(fx - c) * TILE <= 6 and abs(fy - r) * TILE <= 8)
    return {"grid": grid, "player": player}


def paths(grid: np.ndarray, r: int, c: int, avoid: tuple) -> tuple[dict, dict]:
    """Breadth-first distances and first steps from (r, c), not entering tiles of the classes in avoid."""
    dist, first = {(r, c): 0}, {(r, c): None}
    queue = deque([(r, c)])
    while queue:
        i, j = queue.popleft()
        for (dr, dc) in MOVES:
            k = (i + dr, j + dc)
            if not (0 <= k[0] < N and 0 <= k[1] < N) or k in dist or grid[k] in avoid:
                continue
            dist[k] = dist[(i, j)] + 1
            first[k] = first[(i, j)] or (dr, dc)
            queue.append(k)
    return dist, first


def decide(grid: np.ndarray, r: int, c: int) -> tuple[int, int] | None:
    """Leave marked or cracked stone for the best tile it can walk to, otherwise stay."""
    danger = [(i, j) for i in range(N) for j in range(N) if grid[i, j] in (CRACK, MARKED)]
    if grid[r, c] in (SOLID, UNKNOWN):
        return None
    dist, first = paths(grid, r, c, (HOLE,))
    best, best_key = None, None
    for (i, j), d in dist.items():
        if grid[i, j] not in (SOLID, MARKED) or d == 0:
            continue
        away = min([abs(i - a) + abs(j - b) for a, b in danger if (a, b) != (i, j)] or [3])
        key = 6 * min(away, 3) - 5 * d - 0.5 * (abs(i - 4) + abs(j - 4)) - (20 if grid[i, j] == MARKED else 0)
        if best_key is None or key > best_key:
            best, best_key = (i, j), key
    return first[best] if best else None


@dataclass
class Oracle:
    """The decisions: given each frame as it arrives, and its number, the action to send, if any.

    It sees only frames and sends only actions, so the same decisions play in real time (play below)
    or as fast as a test can step the game. It keeps the tile it last tapped from and how long it has waited.
    """

    waiting_from: tuple | None = None
    waited: int = 0

    def act(self, seen: int, frame: np.ndarray) -> Action | None:
        """One tap of an arrow key, or nothing."""
        s = read(frame)
        if s["player"] is None:
            self.waiting_from = None
            return None
        r, c, aligned = s["player"]
        if self.waiting_from is not None:
            self.waited += 1
            if (r, c) == self.waiting_from and self.waited < PATIENCE:
                return None
            self.waiting_from = None
        if not aligned:
            return None
        step = decide(s["grid"], r, c)
        if step is None:
            return None
        self.waiting_from, self.waited = (r, c), 0
        key = MOVES[step]
        return Action(keys_down={key}, keys_up={key})


def play(url: str, seed: int | None = None, verbose: bool = True) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="sinking-floor")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="sinking-floor-oracle"), environment) as session:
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
