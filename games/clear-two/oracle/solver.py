"""A Clear Two solver with no LLM: reads the board from the streamed frames and plans placements by search.

Goal of the game: clear 2 rows with one piece. The plan is the classic one: keep the
rightmost column empty as a well, stack the other nine columns flat with no holes, and once
two or more rows are full except for the well, drop an upright I piece into it.

It only uses what every solver gets: 768x768 frames from the interface, and key taps sent back.
Taps are sent one at a time in a closed loop (tap, wait until the frame shows the effect,
then the next), because taps sent within the same 1/24 s frame would merge into one.

Usage: uv run python games/clear-two/oracle/solver.py [server-url]
"""

import sys
import time

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

COLS, ROWS, CELL = 10, 20, 32
BOARD_X, BOARD_Y = 224, 64
WELL = COLS - 1
GOAL_ROWS = 2

# Shapes, colours and rotation exactly as in games/clear-two/clear-two.js.
PIECES = {
    "I": ("#3fc6e0", [(0, 1), (1, 1), (2, 1), (3, 1)], 4),
    "O": ("#f3d34a", [(1, 0), (2, 0), (1, 1), (2, 1)], 4),
    "T": ("#a35fd6", [(1, 0), (0, 1), (1, 1), (2, 1)], 3),
    "S": ("#4cb944", [(1, 0), (2, 0), (0, 1), (1, 1)], 3),
    "Z": ("#e54b4b", [(0, 0), (1, 0), (1, 1), (2, 1)], 3),
    "J": ("#3f6fd6", [(0, 0), (0, 1), (1, 1), (2, 1)], 3),
    "L": ("#f2a541", [(2, 0), (0, 1), (1, 1), (2, 1)], 3),
}
RGB = {n: np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)]) for n, (c, _, _) in PIECES.items()}


def rotated(name: str, rot: int) -> list[tuple[int, int]]:
    _, cells, size = PIECES[name]
    for _ in range(rot % 4):
        cells = [(size - 1 - y, x) for x, y in cells]
    return cells


# ---------- reading the frame ----------

def read_board(frame: np.ndarray) -> list[list[str | None]]:
    """Name of the piece colour in each cell, or None if empty (the ghost outline counts as empty)."""
    board = []
    for r in range(ROWS):
        row = []
        for c in range(COLS):
            y, x = BOARD_Y + r * CELL + CELL // 2, BOARD_X + c * CELL + CELL // 2
            px = frame[y - 2:y + 3, x - 2:x + 3].reshape(-1, 3).mean(axis=0)
            if px.sum() < 150:
                row.append(None)
                continue
            row.append(min(RGB, key=lambda n: np.abs(RGB[n] - px).sum()))
        board.append(row)
    return board


def find_falling(board) -> tuple[str, set[tuple[int, int]]] | None:
    """The falling piece: the 4 connected cells of one colour that include the topmost filled cell."""
    for r in range(ROWS):
        for c in range(COLS):
            if board[r][c]:
                name, seen, todo = board[r][c], set(), [(c, r)]
                while todo:
                    x, y = todo.pop()
                    if (x, y) in seen or not (0 <= x < COLS and 0 <= y < ROWS) or board[y][x] != name:
                        continue
                    seen.add((x, y))
                    todo += [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
                return (name, seen) if len(seen) == 4 else None
    return None


def pose_of(name: str, cells: set[tuple[int, int]], prefer_rot: int) -> tuple[int, int] | None:
    """(rotation, x) of the piece, choosing among symmetric rotations the one nearest prefer_rot."""
    matches = []
    for rot in range(4):
        local = rotated(name, rot)
        dx = min(x for x, _ in cells) - min(x for x, _ in local)
        dy = min(y for _, y in cells) - min(y for _, y in local)
        if {(x + dx, y + dy) for x, y in local} == cells:
            matches.append((rot, dx))
    if not matches:
        return None
    return min(matches, key=lambda m: (m[0] - prefer_rot) % 4)


# ---------- planning ----------

def drop(grid: np.ndarray, cells) -> np.ndarray | None:
    """Board after dropping these local cells straight down, or None if they do not fit."""
    if any(not 0 <= x < COLS for x, _ in cells):
        return None
    y = -min(cy for _, cy in cells)
    if any(grid[cy + y, x] for x, cy in cells if cy + y >= 0):
        return None
    while all(cy + y + 1 < ROWS and not grid[cy + y + 1, x] for x, cy in cells):
        y += 1
    out = grid.copy()
    for x, cy in cells:
        if cy + y < 0:
            return None
        out[cy + y, x] = True
    return out


def settle(grid: np.ndarray) -> tuple[np.ndarray, int]:
    """Clear full rows; return the new board and how many rows were cleared at once."""
    full = grid.all(axis=1)
    cleared = int(full.sum())
    if not cleared:
        return grid, 0
    return np.vstack([np.zeros((cleared, COLS), bool), grid[~full]]), cleared


def evaluate(grid: np.ndarray, cleared: int) -> float:
    """How good a settled board is for the goal: a flat, hole-free stack next to an open well."""
    heights = np.where(grid.any(axis=0), ROWS - grid.argmax(axis=0), 0)
    holes = sum(int((~grid[ROWS - h:, c]).sum()) for c, h in enumerate(heights) if h)
    stack = heights[:WELL]
    bump = int(np.abs(np.diff(stack)).sum())
    ready = int((grid[:, :WELL].all(axis=1) & ~grid[:, WELL]).sum())  # rows waiting only for the well
    well_blocked = int(grid[:, WELL].sum())
    # When the stack gets high before an I piece arrives, survival comes first: filling the
    # well and clearing rows is then fine, and the well is reopened later.
    danger = stack.max() >= 13
    return (
        -0.5 * stack.sum()
        - 12.0 * holes
        - 0.5 * bump
        - (1.0 if danger else 10.0) * well_blocked
        + 3.0 * min(ready, 4)
        + (4.0 if danger else -4.0) * cleared  # otherwise, clearing 1-2 rows only shrinks the stack we build
        - 4.0 * max(0, stack.max() - 12)
    )


def placements(grid: np.ndarray, name: str):
    """Every (rotation, x, board after the drop) for this piece."""
    for rot in range(4 if name != "O" else 1):
        local = rotated(name, rot)
        for x in range(-3, COLS):
            after = drop(grid, [(cx + x, cy) for cx, cy in local])
            if after is not None:
                yield rot, x, after


def plan(board, name: str, next_name: str | None = None) -> tuple[int, int]:
    """Best (rotation, x) for this piece, looking one piece ahead when the next one is known."""
    grid = np.array([[bool(c) for c in row] for row in board])
    best, best_score = (0, 3), -np.inf
    for rot, x, after in placements(grid, name):
        settled, cleared = settle(after)
        if cleared >= GOAL_ROWS:
            return rot, x  # this piece wins the game
        score = evaluate(settled, cleared)
        if next_name:
            follow = -np.inf
            for _, _, after2 in placements(settled, next_name):
                settled2, cleared2 = settle(after2)
                follow = max(follow, 1e5 if cleared2 >= GOAL_ROWS else evaluate(settled2, cleared2))
            score = 0.3 * score + follow
        if score > best_score:
            best, best_score = (rot, x), score
    return best


def read_next(frame: np.ndarray) -> str | None:
    """The first piece in the NEXT panel, by colour."""
    panel = frame[112:160, 584:680].reshape(-1, 3).astype(int)
    lit = panel[panel.sum(axis=1) > 150]
    if len(lit) < 20:
        return None
    return min(RGB, key=lambda n: np.abs(RGB[n] - np.median(lit, axis=0)).sum())


# ---------- playing ----------

def tap(key: str) -> Action:
    return Action(keys_down={key}, keys_up={key})


class Oracle:
    """The decisions: given each frame as it arrives, and its number, the action to send, if any.

    It sees only frames and sends only actions, so the same decisions play in real time (play below)
    or as fast as a test can step the game.
    """

    def __init__(self) -> None:
        self.pieces = 0
        self.target = None          # (name, rotation, x) for the current piece
        self.last_tap = (None, -1)  # (observed pose when we tapped, frame index)
        self.dropping = False       # holding ArrowDown to bring the placed piece down
        self.landed = None          # cells of the piece that just landed, until it locks and the next one appears

    def act(self, seen: int, frame: np.ndarray) -> Action | None:
        board = read_board(frame)
        falling = find_falling(board)
        if not falling:
            return None
        name, cells = falling
        if self.landed is not None and cells == self.landed:
            return None  # our piece has landed and is waiting to lock
        self.landed = None
        if self.dropping:
            if any(r + 1 >= ROWS or (board[r + 1][c] and (c, r + 1) not in cells) for c, r in cells):
                self.target, self.last_tap, self.dropping, self.landed = None, (None, -1), False, cells
                return Action(keys_up={"ArrowDown"})  # let go before the next piece appears
            return None
        if self.target is None or self.target[0] != name:
            locked = [[None if (c, r) in cells else board[r][c] for c in range(COLS)] for r in range(ROWS)]
            rot, x = plan(locked, name, read_next(frame))
            self.target = (name, rot, x)
            self.pieces += 1
        pose = pose_of(name, cells, self.target[1])
        if pose is None:
            return None
        # Wait for the last tap to show up (or give up on it after half a second).
        if self.last_tap[0] == pose and seen - self.last_tap[1] < 12:
            return None
        _, rot, x = self.target
        if pose[0] != rot:
            action = tap(" ")
        elif pose[1] != x:
            action = tap("ArrowRight" if x > pose[1] else "ArrowLeft")
        else:
            action = Action(keys_down={"ArrowDown"})  # in place: hold ArrowDown until it lands
            self.dropping = True
        self.last_tap = (pose, seen)
        return action


def play(url: str, verbose: bool = True, seed: int | None = None) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="clear-two")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="clear-two-oracle"), environment) as session:
        oracle = Oracle()
        seen = session.wait_for_frame(-1, timeout=60)
        while not session.done:
            action = oracle.act(seen, session.latest_frame())
            if action is not None:
                session.act(action)
            seen = session.wait_for_frame(seen, timeout=5)
        if verbose:
            secs = session.frame_index / 24
            print(f"game over after {secs:.1f} s ({session.frame_index} frames, {oracle.pieces} pieces)")
            if "recording" in session.start_info:
                print(f"recording: {session.start_info['recording']}")
        return session


if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    start = time.monotonic()
    play(url)
