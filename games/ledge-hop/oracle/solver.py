"""A Ledge Hop solver with no LLM: reads the runner, the ground ahead, planks, beetles and fire from the frames, and runs and jumps.

It finds the runner by its blue shirt, the ground ahead by the grass, brick and plank colours, and planks,
beetles and fire by their own colours. It holds Right, and jumps at gap edges, walls and beetles. It stops short
of a fire vent that glows or burns, and runs on once the vent is dark: a dark vent glows for 1.5 s before it
burns, which is time enough to cross it. At a pit with a plank or a lift in it, it waits at the edge until the
plank is level with its feet and close, rides it, and walks off once the plank's end meets a ledge or another plank.
It uses only what every solver gets: frames, and actions sent back.

Usage: uv run python games/ledge-hop/oracle/solver.py [server-url]
"""

import sys
from dataclasses import dataclass, field

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

# From games/ledge-hop/ledge-hop.js: the HUD's height, the frame's size and the colours a solver may rely on.
HUD, SIZE = 72, 768
SHIRT = (47, 76, 255)
GRASS, BRICK = (76, 187, 58), (194, 96, 58)
PLANK, PLANK_SHADE = (224, 160, 64), (196, 133, 44)
BEETLE = (176, 42, 42)
GRATE_RIM, GRATE = (85, 86, 95), (43, 43, 51)  # a vent's grate, its rim and bars, which are ground to stand and run on, and its inside
FIRE = [(255, 106, 0), (255, 90, 0), (255, 194, 26), (255, 243, 176)]  # flame, glowing grate, flame's middle and core
NONE = 10_000  # no ground under a column


def near(img: np.ndarray, rgb: tuple[int, int, int], tol: int) -> np.ndarray:
    """The pixels within tol of a colour in every channel."""
    out = None
    for i, v in enumerate(rgb):
        channel = img[..., i]
        inside = (channel >= max(0, v - tol)) & (channel <= min(255, v + tol))
        out = inside if out is None else out & inside
    return out


def plank_mask(img: np.ndarray) -> np.ndarray:
    # Planks are matched tightly: the pebbles in the dirt are close to plank orange.
    return near(img, PLANK, 20) | near(img, PLANK_SHADE, 20)


def read(frame: np.ndarray) -> dict | None:
    """Frame -> the runner's box, the ground profile, planks and beetles, or None while the runner is not shown.

    Only the rows near the runner's feet are searched for planks and beetles, which keeps a frame's reading fast.
    """
    ys, xs = np.nonzero(near(frame[HUD:], SHIRT, 50))
    if len(xs) < 60:
        return None  # respawning or off screen
    x0, x1 = int(xs.min()), int(xs.max())
    feet = int(ys.max()) + HUD + 10  # the legs are 10 pixels below the blue shirt
    # The ground profile: for every 4th column, the top of the first solid thing (grass, brick, plank or a vent's grate)
    # below head height, so a low roof of bricks overhead is not mistaken for ground.
    start = min(SIZE, max(HUD, feet - 90))
    below = frame[start:, ::4]
    solid = near(below, GRASS, 45) | near(below, BRICK, 40) | plank_mask(below) | near(below, GRATE_RIM, 4)
    cols = np.arange(0, SIZE, 4)
    top = np.where(solid.any(axis=0), solid.argmax(axis=0) + start, NONE)
    # Planks and beetles: full resolution, in a band of rows around the feet. A plank is its top edge, where a
    # runner stands: plank orange with no plank in the 5 rows above it. So a plank still 14 pixels above the feet
    # does not look level with them, and nor does the plank showing under its bolts.
    band = max(HUD, feet - 120)
    near_feet = frame[band:min(SIZE, feet + 120)]
    plank, above = near(near_feet, PLANK, 20), np.zeros(near_feet.shape[:2], bool)
    whole = plank_mask(near_feet)
    for d in range(1, 6):
        above[d:] |= whole[:-d]
    pys, pxs = np.nonzero(plank & ~above)
    bys, bxs = np.nonzero(near(near_feet, BEETLE, 40))
    # Fire: the columns of a glowing or burning vent, from its grate up, as runs of columns, (left, right).
    fire_rows = frame[max(HUD, feet - 60):min(SIZE, feet + 20)]
    lit = np.zeros(fire_rows.shape[:2], bool)
    for rgb in FIRE:
        lit |= near(fire_rows, rgb, 12)
    fires = runs(np.nonzero(lit.any(axis=0))[0])
    # The grates under the feet, dark or glowing, 5 rows into the ground: where a flame stands when it burns.
    row = frame[min(SIZE - 1, feet + 5)]
    grates = runs(np.nonzero(near(row, GRATE, 4) | near(row, FIRE[1], 4))[0])
    return {"x0": x0, "x1": x1, "feet": feet, "cols": cols, "top": top, "planks": (pxs, pys + band), "beetles": (bxs, bys + band),
            "fires": fires, "grates": grates}


def runs(xs: np.ndarray) -> list[tuple[int, int]]:
    """Columns as runs, (left, right), joining those less than 5 pixels apart."""
    if not len(xs):
        return []
    cuts = np.nonzero(np.diff(xs) > 4)[0]
    return [(int(a), int(b)) for a, b in zip(np.r_[xs[0], xs[cuts + 1]], np.r_[xs[cuts], xs[-1]])]


def plank_under(s: dict) -> tuple[int, int] | None:
    """The plank the runner stands on, (left, right) on screen, or None.

    A plank is a run of plank top at the feet, and two planks that meet are two runs, since each plank's dark
    outline cuts into the one beside it. When the runner stands on two, the one under its front.
    """
    pxs, pys = s["planks"]
    xs = np.unique(pxs[abs(pys - s["feet"]) <= 4])
    if not len(xs):
        return None
    cuts = np.nonzero(np.diff(xs) > 2)[0]
    runs = [(int(a), int(b)) for a, b in zip(np.r_[xs[0], xs[cuts + 1]], np.r_[xs[cuts], xs[-1]])]
    under = [(a, b) for a, b in runs if b >= s["x0"] - 4 and a <= s["x1"] + 4]
    return under[-1] if under else None


def fire_ahead(s: dict) -> bool:
    """A lit vent ahead, not yet entered, within 40 pixels: far enough to stop short even if actions land two steps late."""
    return any(0 < left - s["x1"] <= 40 for left, _ in s["fires"])


def back_off(s: dict) -> bool:
    """On a vent that has started to glow, with the next one lit too: step back off it, since it burns in 1.5 s."""
    under = [(a, b) for a, b in s["grates"] if a <= s["x1"] and b >= s["x0"]]
    lit_under = any(fa <= b and fb >= a for a, b in under for fa, fb in s["fires"])
    return lit_under and fire_ahead(s)


def decide(s: dict, prev: dict | None) -> tuple[bool, bool]:
    """(hold Right, hold jump)."""
    feet, front = s["feet"], s["x1"]
    pxs, pys = s["planks"]
    bxs, bys = s["beetles"]
    # A lit vent ahead: wait for it to go dark, on open ground or on a dark vent, which glows for 1.5 s before it
    # burns. A vent entered while dark is crossed at a run.
    if fire_ahead(s):
        return False, False
    plank = plank_under(s)
    if plank is not None:
        # Beetles pacing on the same plank: hop at them, running forward.
        if len(bxs) and np.any((bxs > front) & (bxs - front < 80) & (abs(bys - feet) < 40)):
            return True, True
        # Ride until the plank's right end meets ground or another plank at our height, then walk off.
        right = plank[1]
        # A ledge's open side has a 4-pixel dark rim, and the profile samples every 4th column: so up to 36 for
        # a lift's 24-pixel gap.
        far = s["cols"][(s["cols"] > right) & (abs(s["top"] - feet) <= 6)]
        if len(far) and far.min() - right <= 36:
            return True, False
        other = (pxs > right + 2) & (abs(pys - feet) <= 6)
        if np.any(other) and pxs[other].min() - right <= 12:
            return True, False
        return False, False
    rising = prev is not None and s["feet"] < prev["feet"]
    under = s["top"][(s["cols"] >= s["x0"]) & (s["cols"] <= s["x1"])]
    standing = len(under) and abs(int(under.min()) - feet) <= 6 and not rising
    if not standing:
        return True, rising
    # Beetles ahead on our level.
    if len(bxs) and np.any((bxs > front) & (bxs - front < 70) & (abs(bys - feet) < 40)):
        return True, True
    ahead = (s["cols"] > front) & (s["cols"] < front + 160)
    for c, t in zip(s["cols"][ahead], s["top"][ahead]):
        if feet - 4 <= t < NONE:
            continue  # level ground or a step down
        if t < NONE:  # a wall or a step up
            return True, c - front <= 30
        # A pit: a plank or lift in it means wait at the edge, otherwise jump.
        beyond = s["cols"][(s["cols"] > c) & (s["top"] < NONE)]
        pit_end = int(beyond.min()) if len(beyond) else SIZE
        in_pit = (pxs >= c - 8) & (pxs <= pit_end + 8) & (abs(pys - feet) <= 110)
        if np.any(in_pit):
            # Step on once a plank is level with the feet and starts within 30 pixels of the pit's edge, which may
            # already be under the runner: a lift stands 24 pixels out, and a plank comes right up to the edge.
            # A plank moves 4 pixels a step, so one that is not level yet could be leaving. Its top is the highest
            # of its top edge, below the rounded corners.
            edge = int(s["cols"][(s["cols"] >= s["x0"]) & (s["top"] == NONE)].min())
            near_edge = (pxs >= edge - 4) & (pxs <= edge + 30) & (abs(pys - feet) <= 8)
            flush = np.any(near_edge) and abs(int(pys[near_edge].min()) - feet) <= 2
            if c - front <= 8 and not flush:
                return False, False  # wait at the edge until the plank is level with us
            return True, False
        return True, c - front <= 10
    return True, False


@dataclass
class Oracle:
    """The decisions: given each frame as it arrives, and its number, the action to send, if any.

    It sees only frames and sends only actions, so the same decisions play in real time (play below)
    or as fast as a test can step the game. It keeps the last frame's reading and the keys it holds.
    """

    prev: dict | None = None
    held: set = field(default_factory=set)

    def act(self, seen: int, frame: np.ndarray) -> Action | None:
        """Press or release Right, Space and, to step back off a vent, Left, when what it wants to hold changes."""
        s = read(frame)
        want = set()
        if s is not None and back_off(s):
            want = {"ArrowLeft"}
        elif s is not None:
            right, jump = decide(s, self.prev)
            want = ({"ArrowRight"} if right else set()) | ({" "} if jump else set())
        self.prev = s
        if want == self.held:
            return None
        action = Action(keys_down=want - self.held, keys_up=self.held - want)
        self.held = want
        return action


def play(url: str, seed: int | None = None, verbose: bool = True) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="ledge-hop")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="ledge-hop-oracle"), environment) as session:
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
