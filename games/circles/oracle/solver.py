"""A circles-game solver with no LLM: finds the notes in the frames and clicks or drags each one.

The game has five notes in order: two circles to click, a straight drag, a drag round a right-angled
corner and a drag along an S. A click counts any time after a note shows, so the solver does not wait for the beat.
Each frame it finds the circles by their colour and measures each one's approach ring to pick the
earliest. It moves the cursor onto it and presses the left button in the same action.
A note with a path of dots in its darker track colour is a drag, and a large circle in that colour is where it ends.
The bent drag and the S show their path only a little ahead of the ball, more as it goes along, so for every drag
the solver keeps the button held and walks the cursor along the dots shown so far, 70 px a frame, then looks again,
until the end circle shows, and then moves onto it.
The dots are in order along the path by their distance from its start, which grows along all three paths.
It lets go once the drag's end circle is gone, and presses again if a note is still there.
It uses only what every solver gets: frames, and actions sent back.

Usage: uv run python games/circles/oracle/solver.py [server-url]
"""

import math
import sys

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

# Drawing constants from games/circles/circles.js.
COLORS = [(229, 104, 122), (95, 176, 232), (242, 185, 80), (127, 207, 106)]
RADIUS = 48            # a usual circle's radius (the first one is bigger)
SHRINK = 2 * 48 / 36   # pixels per frame every approach ring shrinks by
STEP = 4               # sample every 4th pixel when looking for circles

PALETTE = np.array(COLORS)
BG = np.array((20, 18, 28))
TRACKS = np.round(PALETTE + (BG - PALETTE) * 0.6)  # each note colour's darker track shade
HOP = 70               # pixels along a drag's path to move the cursor each frame
SETTLE = 3             # frames to wait after a release before pressing again, for stale frames
GRACE = 6              # frames to keep holding after a drag's path is done before giving up on it


def find_discs(small: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Centres and radii in full-frame pixels, and sizes in samples, of the filled circles in a quarter-size colour mask.

    Rings are thin, so they are left out.
    """
    seen = np.zeros_like(small)
    centres = []
    for y, x in zip(*np.nonzero(small)):
        if seen[y, x]:
            continue
        todo, pts = [(y, x)], []
        seen[y, x] = True
        while todo:
            cy, cx = todo.pop()
            pts.append((cy, cx))
            for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                if 0 <= ny < small.shape[0] and 0 <= nx < small.shape[1] and small[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    todo.append((ny, nx))
        ys, xs = np.array(pts).T
        area = (np.ptp(ys) + 1) * (np.ptp(xs) + 1)
        if len(pts) >= 100 and len(pts) / area > 0.5:  # filled, not a ring
            # The coloured part stops at the 4 px white border, so the circle's edge is 4 px further out.
            centres.append((int(xs.mean() * STEP), int(ys.mean() * STEP), int((np.ptp(xs) + 1) * STEP / 2) + 4, len(pts)))
    return centres


# The four directions to look for the approach ring.
DIRECTIONS = [(1, 0), (-1, 0), (0, 1), (0, -1)]


def frames_left(frame: np.ndarray, color, cx: int, cy: int, r: int) -> int:
    """Frames until the beat, from the approach ring's radius; 0 once the ring has closed.

    Only the pixels on four lines out from the centre are checked.
    """
    h, w = frame.shape[:2]
    DISTANCES = np.arange(r + 2, 3 * r + 8)  # from just outside the circle's edge
    radii = []
    for dx, dy in DIRECTIONS:
        xs, ys = cx + dx * DISTANCES, cy + dy * DISTANCES
        inside = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
        line = frame[ys[inside], xs[inside]].astype(int)
        hits = np.nonzero(np.abs(line - color).sum(axis=1) < 60)[0]
        if len(hits):
            radii.append(int(DISTANCES[inside][hits[0]]) - 1)  # the first ring pixel is just past its inner edge
    if not radii:
        return 0
    return max(0, round((min(radii) - r) / SHRINK))


def track_end(small: np.ndarray, color_index: int) -> tuple[int, int] | None:
    """The centre of a drag's end circle, the large disc in the note's track colour, or None for a plain circle.

    The start circle's approach ring can cut the end circle in pieces, so the pieces near the largest are joined.
    """
    discs = find_discs(np.abs(small - TRACKS[color_index]).sum(axis=2) < 40)
    if not discs:
        return None
    big = max(discs, key=lambda d: d[3])
    pieces = [d for d in discs if math.hypot(d[0] - big[0], d[1] - big[1]) < RADIUS]
    size = sum(d[3] for d in pieces)
    if size < 150:  # a whole end circle is about 400 samples
        return None
    return round(sum(d[0] * d[3] for d in pieces) / size), round(sum(d[1] * d[3] for d in pieces) / size)


def path_dots(frame: np.ndarray, color_index: int, start: tuple[int, int]) -> tuple[np.ndarray, np.ndarray]:
    """The x and y of the pixels of a drag's path shown so far, in the note's track colour, outside its start circle."""
    ys, xs = np.nonzero(np.abs(frame.astype(int) - TRACKS[color_index]).sum(axis=2) < 40)
    away = np.hypot(xs - start[0], ys - start[1]) > RADIUS + 6
    return xs[away], ys[away]


def walk(frame: np.ndarray, color_index: int, start: tuple[int, int], cursor: tuple[int, int],
         end: tuple[int, int] | None) -> list[tuple[int, int]]:
    """Cursor positions, one a frame, HOP apart along a drag's path shown so far, from the cursor on to its farthest
    dot, and then onto its end circle if it shows.

    The path's dots are in order along it by their distance from its start, which grows along a straight path, a bent
    one and the S alike, so those farther from the start than the cursor are the ones still ahead.
    """
    xs, ys = path_dots(frame, color_index, start)
    if end is not None:  # the end circle is in the track colour too
        away = np.hypot(xs - end[0], ys - end[1]) > RADIUS + 6
        xs, ys = xs[away], ys[away]
    d = np.hypot(xs - start[0], ys - start[1])
    ahead = [(int(xs[i]), int(ys[i])) for i in np.argsort(d) if d[i] > math.dist(cursor, start)]
    path, last = [], cursor
    for point in ahead:
        if math.dist(point, last) >= HOP:
            path.append(last := point)
    if ahead and math.dist(ahead[-1], last) > 9:
        path.append(ahead[-1])
    return path + ([end] if end is not None else [])


def notes(frame: np.ndarray) -> list[tuple[int, int, int, int]]:
    """(frames left, x, y, colour index) for every circle on screen, a slider's ball included."""
    small = frame[::STEP, ::STEP].astype(int)
    # Distance of every sampled pixel to each note colour, all four colours at once.
    near = np.abs(small[:, :, None, :] - PALETTE[None, None, :, :]).sum(axis=3) < 60
    found = []
    for i, color in enumerate(COLORS):
        for cx, cy, r, _ in find_discs(near[:, :, i]):
            found.append((frames_left(frame, color, cx, cy, r), cx, cy, i))
    return sorted(found)


class Oracle:
    """The decisions: given each frame as it arrives, and its number, the action to send, if any.

    It sees only frames and sends only actions, so the same decisions play in real time (play below)
    or as fast as a test can step the game.
    """

    def __init__(self) -> None:
        self.holding = None    # colour index of the drag the button is held for, if any
        self.path = []         # cursor positions still to move through on the drag
        self.waited = 0        # frames since the press, or since the drag's path was done
        self.rest = 0          # frames to wait before the next press
        self.release = False   # a circle was clicked: let go on the next frame
        self.start = None      # the start circle of the drag held for
        self.walking = False   # the drag's path shows more as the ball goes along it: look again after each walk
        self.cursor = None     # where the cursor was last moved to

    def act(self, seen: int, frame: np.ndarray) -> Action | None:
        if self.release:
            # A circle: the click counts as soon as it lands, so let go on the next frame.
            self.release, self.rest = False, SETTLE
            return Action(mouse_up={"left"})
        if self.holding is not None:
            # One frame with no action between the press and the first move, so the two never merge into one frame.
            self.waited += 1
            if self.waited >= 2 and self.path:
                self.cursor = self.path.pop(0)
                if not self.path:
                    self.waited = 0
                return Action(mouse=self.cursor)
            if self.path:
                return None
            # While moving, the ball and its follow ring can hide the end circle, so only look once the path is done.
            end = track_end(frame[::STEP, ::STEP].astype(int), self.holding)
            if self.walking and self.waited <= GRACE:
                # Once the frame shows the last move, walk on along what the path shows now, onto the end circle if it shows.
                if self.waited < SETTLE:
                    return None
                self.path, self.walking = walk(frame, self.holding, self.start, self.cursor, end), end is None
                if not self.path:
                    return None
                self.cursor, self.waited = self.path.pop(0), 0
                return Action(mouse=self.cursor)
            if self.waited > GRACE or end is None:
                # The drag is over, or it never started: let go, and press again if the note is still there.
                self.holding, self.path, self.walking, self.rest = None, [], False, SETTLE
                return Action(mouse_up={"left"})
            return None
        if self.rest:
            self.rest -= 1
            return None
        found = notes(frame)
        if not found:
            return None
        _, x, y, color = found[0]
        end = track_end(frame[::STEP, ::STEP].astype(int), color)
        if end is None and not len(path_dots(frame, color, (x, y))[0]):
            self.release = True  # a circle
        else:
            # A drag: press on its start circle, keep holding and walk along its path.
            self.path, self.walking = walk(frame, color, (x, y), (x, y), end), end is None
            self.holding, self.start, self.waited = color, (x, y), 0
        self.cursor = (x, y)
        return Action(mouse=(x, y), mouse_down={"left"})


def play(url: str, seed: int | None = None, verbose: bool = True) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="circles")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="circles-oracle"), environment) as session:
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
