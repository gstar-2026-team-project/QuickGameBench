"""An Orchard Slash solver with no LLM: tracks the fruit and the bombs in the frames and plans each swipe around the bomb.

It finds the fruit and the bombs by the colours of their peels and of the bomb's red X, follows each one from
frame to frame, and fits its flight, which is a parabola under the game's gravity, so it can tell where
everything will be. For a final-stage volley it plans one held swipe from one outer fruit round the far side of the
middle fruit, away from the bomb that guards the inside of the bend, to the other. It simulates the blade, which
uses 36-pixel pointer samples, against the predicted flights, and presses only for a plan that clears the bomb
by a margin. A clean swipe through three fruit wins at once.
It uses only what every solver gets: frames, and actions sent back.

Usage: uv run python games/orchard-slash/oracle/solver.py [server-url]
"""

import math
import sys
from dataclasses import dataclass, field

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

# Rules from games/orchard-slash/orchard-slash.js.
TOP = 84                      # the HUD's bottom edge: nothing is drawn above it
GRAVITY = 1.25                # pixels per step, added to the fall speed every step
SPEED = 36                    # spacing of the oracle's pointer samples
FRUIT_R, BOMB_R = 32, 26      # a cut within 32 px of a fruit's centre slices it, within 26 px of a bomb's centre hits it
GAP = 48                      # a middle fruit flies 46 to 50 px beyond its bomb, away from the other two
VOLLEY_EVERY = 69             # steps between volleys, the first launched on step 1
SIZE = 768

# Reading the frames: one pixel in three each way, and where each mask's centroid sits from the object's centre.
STRIDE = 3
OFFSET = {0: (-1.6, 4.0), 1: (-0.3, -0.7), 2: (-1.1, 4.7), 3: (-3.1, 3.5), 4: (-0.25, 1.9)}
EXTENT = {0: (-33, 31, -25, 33), 1: (-33, 32, -27, 25), 2: (-25, 24, -26, 33), 3: (-28, 26, -24, 33), 4: (-14, 14, -12, 15)}  # left, right, top, bottom
FRUIT_SAMPLES, FRUIT_WIDTH, BOMB_SAMPLES = 60, 36, 25   # a whole fruit, not a half, a stem or a leaf
BOMB = 4
BLADE = (248, 241, 214)       # the colour of the blade's cross

# Planning: the room a plan keeps inside each fruit's reach and outside each bomb's, whether its actions land on
# time or up to two steps late, and how many steps ahead a press may be planned.
MARGIN, SHIFTS, HORIZON = 6, (0, 1, 2), 40


def masks(frame: np.ndarray) -> list[np.ndarray]:
    """Orange, lemon, pear and plum peel, and the bomb's red X, sampled below the HUD, with room for video noise."""
    px = frame[TOP::STRIDE, ::STRIDE].astype(np.int16)
    r, g, b = px[..., 0], px[..., 1], px[..., 2]
    chroma = px.max(axis=2) - px.min(axis=2)
    return [
        (chroma > 110) & (r - g > 70) & (g - b > 22),
        (chroma > 110) & (r - g >= 6) & (r - g <= 70) & (g - b > 95),
        (chroma > 104) & (g - r > 5) & (r - b > 55),
        (r - g > 38) & (b - g > 37) & (g < 82) & (r < 218),
        (r > 211) & (g > 39) & (g < 105) & (b - g > 5) & (np.abs(b - 91) < 28),
    ]


def patches(mask: np.ndarray) -> list[np.ndarray]:
    """The connected patches of a sampled mask, each as an array of (row, column) samples."""
    ys, xs = np.nonzero(mask)
    remaining = set(zip(ys.tolist(), xs.tolist()))
    found = []
    while remaining:
        stack = [remaining.pop()]
        members = []
        while stack:
            y, x = stack.pop()
            members.append((y, x))
            for q in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if q in remaining:
                    remaining.remove(q)
                    stack.append(q)
        found.append(np.array(members))
    return found


@dataclass(frozen=True)
class Seen:
    kind: int       # 0 to 3 a fruit, 4 a bomb
    x: float
    y: float


def centre(patch: np.ndarray, kind: int) -> Seen:
    """Where a patch's object is: from its centroid, or, when the frame's edge cuts it off, from its far edge."""
    rows, cols = patch[:, 0], patch[:, 1]
    left, right, top, bottom = EXTENT[kind]
    if cols.min() == 0:
        x = cols.max() * STRIDE - right
    elif cols.max() * STRIDE >= SIZE - STRIDE:
        x = cols.min() * STRIDE - left
    else:
        x = cols.mean() * STRIDE - OFFSET[kind][0]
    if TOP + rows.max() * STRIDE >= SIZE - STRIDE:
        y = TOP + rows.min() * STRIDE - top
    else:
        y = TOP + rows.mean() * STRIDE - OFFSET[kind][1]
    return Seen(kind, x, y)


def detect(frame: np.ndarray) -> list[Seen]:
    """The whole fruit and the bombs in a frame, at their centres. Halves, stems and leaves are too small to count."""
    sampled = masks(frame)
    bombs = [centre(patch, BOMB) for patch in patches(sampled[BOMB]) if len(patch) >= BOMB_SAMPLES]
    found = list(bombs)
    for kind in range(4):
        mask = sampled[kind]
        if kind == 0 and bombs:  # the bomb's coral rim looks like orange peel
            rows, cols = np.mgrid[0:mask.shape[0], 0:mask.shape[1]]
            for b in bombs:
                mask = mask & ((cols * STRIDE - b.x) ** 2 + (TOP + rows * STRIDE - b.y) ** 2 > 32 ** 2)
        for patch in patches(mask):
            width = (patch[:, 1].max() - patch[:, 1].min() + 1) * STRIDE
            if len(patch) >= FRUIT_SAMPLES and width >= FRUIT_WIDTH:
                found.append(centre(patch, kind))
    return found


@dataclass
class Track:
    """One object followed from frame to frame. Its flight: x moves steadily, and y falls by GRAVITY more each step."""

    kind: int
    born: int
    points: list = field(default_factory=list)   # (frame, x, y)
    last: tuple = (0, 0.0, 0.0)
    fitted: tuple | None = None
    cache: dict = field(default_factory=dict)

    def add(self, t: int, x: float, y: float) -> None:
        self.last = (t, x, y)
        self.points.append((t, x, y))
        self.fitted, self.cache = None, {}

    def fit(self) -> tuple | None:
        """x = a + b t and y = c + d t + GRAVITY t^2 / 2 by least squares, t from the first point; None until there are 3."""
        if self.fitted is None and len(self.points) >= 3:
            p = np.array(self.points, dtype=float)
            t = p[:, 0] - p[0, 0]
            design = np.stack([np.ones_like(t), t], axis=1)
            (a, b), *_ = np.linalg.lstsq(design, p[:, 1], rcond=None)
            (c, d), *_ = np.linalg.lstsq(design, p[:, 2] - GRAVITY * t * t / 2, rcond=None)
            self.fitted = (p[0, 0], a, b, c, d)
        return self.fitted

    def at(self, t: float) -> tuple[float, float]:
        if t not in self.cache:
            f = self.fit()
            if f is None:
                self.cache[t] = self.last[1], self.last[2]
            else:
                t0, a, b, c, d = f
                dt = t - t0
                self.cache[t] = a + b * dt, c + d * dt + GRAVITY * dt * dt / 2
        return self.cache[t]


class Lockstep:
    """A middle fruit, which flies exactly as its bomb does, GAP pixels beyond it."""

    def __init__(self, bomb: Track, side: int):
        self.bomb, self.side = bomb, side

    def at(self, t: float) -> tuple[float, float]:
        x, y = self.bomb.at(t)
        return x, y + self.side * GAP


def distance(x0: float, y0: float, x1: float, y1: float, x: float, y: float) -> float:
    """From (x, y) to the segment, as the game measures a cut."""
    dx, dy = x1 - x0, y1 - y0
    length = dx * dx + dy * dy
    t = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / length)) if length else 0.0
    return math.hypot(x0 + t * dx - x, y0 + t * dy - y)


def glide(cursor: tuple[int, int], to: tuple[int, int]) -> tuple[int, int]:
    """One step of the blade toward a point, at the oracle's chosen pace."""
    dx, dy = to[0] - cursor[0], to[1] - cursor[1]
    d = math.hypot(dx, dy)
    if d <= SPEED:
        return to
    return cursor[0] + math.trunc(dx * SPEED / d), cursor[1] + math.trunc(dy * SPEED / d)


def point(x: float, y: float) -> tuple[int, int]:
    """The nearest pixel on the canvas, as the game reads the pointer."""
    return min(SIZE - 1, max(0, round(x))), min(SIZE - 1, max(0, round(y)))


@dataclass
class Plan:
    press: int                     # the step the press applies on, with the blade already at start
    start: tuple[int, int]
    waypoints: list                # sent one after another, each the step after the blade reaches the one before
    shape: tuple                   # which way it goes, and for three fruit, how wide and how far beyond the middle one
    volley: int = -1
    margin: float = 0.0
    schedule: list = field(default_factory=list)   # filled in by simulate


def simulate(plan: Plan, fruit: list, bombs: list, others: list) -> float | None:
    """Play the plan's blade against the predicted flights: the smallest margin it keeps, or None if it misses a fruit.

    The blade rests a step after the press, so that the press and the first move never arrive as one action, then
    goes to each waypoint in turn. Each step's cut is tested against where things were drawn the frame before, as
    the game does, and also a step or two later, in case the actions land late. The schedule it fills in is
    (step, action, where the blade must be first, or None)."""
    cursor, step = plan.start, plan.press + 1
    schedule = [(plan.press, Action(mouse=plan.start, mouse_down={"left"}), None)]
    segments = []
    goal = None
    for w in plan.waypoints:
        step += 1
        schedule.append((step, Action(mouse=w), goal))
        while True:
            after = glide(cursor, w)
            segments.append((step, cursor, after))
            cursor = after
            if cursor == w:
                break
            step += 1
        goal = w
    schedule.append((step + 1, Action(mouse_up={"left"}), goal))
    plan.schedule = schedule
    # The margin from each fruit is how near the whole path comes to it, and from each bomb and anything of
    # another volley, how near the path comes before the last fruit is cut.
    margin = math.inf
    for shift in SHIFTS:
        closest = [math.inf] * len(fruit)
        cut = False
        for s, (x0, y0), (x1, y1) in segments:
            t = s - 1 + shift
            for i, f in enumerate(fruit):
                closest[i] = min(closest[i], distance(x0, y0, x1, y1, *f.at(t)))
            if not cut:
                for b in bombs:
                    margin = min(margin, distance(x0, y0, x1, y1, *b.at(t)) - BOMB_R)
                for o in others:
                    margin = min(margin, distance(x0, y0, x1, y1, *o.at(t)) - (BOMB_R if o.kind == BOMB else FRUIT_R))
                cut = all(c <= FRUIT_R for c in closest)
        if not cut:
            return None
        margin = min(margin, *(FRUIT_R - c for c in closest))
    return margin


def blade_at(frame: np.ndarray, x: int, y: int) -> bool:
    """Whether the frame shows the blade's cross, 9 pixels each way, centred on (x, y)."""
    arms = [(x + d, y) for d in range(-4, 5)] + [(x, y + d) for d in range(-4, 5)]
    arms = [(i, j) for i, j in arms if 0 <= i < SIZE and TOP <= j < SIZE]
    return len(arms) >= 9 and all(np.abs(frame[j, i].astype(int) - BLADE).max() <= 24 for i, j in arms)


def arrive(frm: tuple[float, float], to: tuple[float, float], step: int) -> int:
    """The step by which the blade, setting off after this one, gets from one point to the other."""
    return step + max(1, math.ceil(math.hypot(to[0] - frm[0], to[1] - frm[1]) / SPEED))


# Swipes round a middle fruit: which way, the half-width of the pass beyond it and how far beyond its centre.
AROUND = [(way, k, f) for way in (0, 1) for k in (24, 40, 56) for f in (0, 10, 20)]
STRAIGHT = [(0,), (1,)]


def candidate(press: int, fruit: list, middle_side: int, shape: tuple) -> Plan:
    """A swipe pressed on a step. With a bomb (middle_side not 0), from one outer fruit round the far side of the middle
    one to the other; without one, straight through, from beside the first fruit to beyond the last."""
    order = fruit[::-1] if shape[0] else fruit
    first, last = order[0], order[-1]
    way = 1 if last.at(press)[0] >= first.at(press)[0] else -1
    if not middle_side:
        fx, fy = first.at(press)
        start = point(fx - way * 30, fy)
        end = last.at(arrive(start, last.at(press), press) + 1)
        return Plan(press, start, [point(end[0] + way * 40, end[1])], shape)
    _, k, f = shape
    middle = order[1]
    start = point(*first.at(press))
    t1 = arrive(start, middle.at(press), press)
    for _ in range(2):  # where the middle fruit will be when the blade gets there
        mx, my = middle.at(t1)
        w1 = point(mx - way * k, my + middle_side * f)
        t1 = arrive(start, w1, press)
    mx, my = middle.at(t1 + round(2 * k / SPEED))
    w2 = point(mx + way * k, my + middle_side * f)
    t2 = arrive(w1, w2, t1)
    cx, cy = last.at(arrive(w2, last.at(t2), t2))
    d = math.hypot(cx - w2[0], cy - w2[1]) or 1
    w3 = point(cx + (cx - w2[0]) * 24 / d, cy + (cy - w2[1]) * 24 / d)
    return Plan(press, start, [w1, w2, w3], shape)


@dataclass
class Oracle:
    """The decisions: given each frame as it arrives, and its number, the action to send, if any.

    It sees only frames and sends only actions, so the same decisions play in real time (play below)
    or as fast as a test can step the game. It keeps the tracks it follows, where it put the blade,
    and what is left of the swipe it is making.
    """

    tracks: list = field(default_factory=list)
    cursor: tuple | None = None        # where the blade is, by the game's rule for moving it
    target: tuple | None = None
    plan: Plan | None = None           # the swipe being lined up
    swipe: list = field(default_factory=list)   # what is still to send of the swipe under way, as in Plan.schedule
    done_volley: int = -1              # the last volley swiped

    def follow(self, t: int, frame: np.ndarray) -> None:
        """Match what the frame shows to the tracks, start new ones and drop those not seen for a few steps."""
        unmatched = list(self.tracks)
        for s in detect(frame):
            best, gate = None, 30.0
            for track in unmatched:
                if track.kind != s.kind:
                    continue
                if track.fit() is None:  # not yet fitted: it keeps to its column, and rises or falls at most 45 px a step
                    lt, lx, ly = track.last
                    near = abs(s.x - lx) <= 8 + 2 * (t - lt) and abs(s.y - ly) <= 45 * (t - lt)
                    d = abs(s.x - lx) if near else math.inf
                else:
                    px, py = track.at(t)
                    d = math.hypot(s.x - px, s.y - py)
                if d < gate:
                    best, gate = track, d
            if best is None:
                best = Track(s.kind, t)
                self.tracks.append(best)
            else:
                unmatched.remove(best)
            best.add(t, s.x, s.y)
        self.tracks = [k for k in self.tracks if t - k.last[0] <= 4]

    def volley(self, t: int) -> tuple[int, list, list, list] | None:
        """The current volley's fruit and bomb tracks once all are in sight for 5 frames, and the other objects about.

        Volleys go up every VOLLEY_EVERY steps: wait until objects from every launch height have entered view."""
        index = (t - 1) // VOLLEY_EVERY
        if index < 0 or index == self.done_volley or (t - 1) % VOLLEY_EVERY < 14:
            return None
        launched = 1 + index * VOLLEY_EVERY
        mine = [k for k in self.tracks if k.born >= launched]
        others = [k for k in self.tracks if k.born < launched and k.fit() is not None]
        fruit = sorted((k for k in mine if k.kind != BOMB), key=lambda k: k.at(t)[0])
        bombs = [k for k in mine if k.kind == BOMB]
        if not 1 <= len(fruit) <= 3 or len(bombs) > 1 or any(len(k.points) < 5 for k in fruit + bombs):
            return None
        return index, fruit, bombs, others

    def choose(self, t: int, index: int, fruit: list, bombs: list, others: list) -> Plan | None:
        """The plan with the widest margin among presses from the next step on, if it clears the margins.

        The first search for a volley tries every shape over the next HORIZON steps, and later ones only refine
        the plan it found, a step or two either way, so a frame costs little once a plan is lined up."""
        side = 0
        if len(fruit) == 3 and not bombs:
            side = 1 if fruit[1].at(t)[1] > (fruit[0].at(t)[1] + fruit[2].at(t)[1]) / 2 else -1
        elif len(fruit) == 3 and bombs:
            bomb = bombs[0]
            bx, by = bomb.at(t)
            middle = min(fruit, key=lambda k: abs(k.at(t)[0] - bx))
            outer = [k for k in fruit if k is not middle]
            # The middle fruit is beyond the bomb from the outer two: on the side its own patch shows, or failing that,
            # away from the outer fruit.
            my = middle.at(t)[1]
            side = 1 if (my > by if abs(my - by) > 12 else by > sum(k.at(t)[1] for k in outer) / 2) else -1
            fruit = [outer[0], Lockstep(bomb, side), outer[1]]
        searches = [(AROUND if side else STRAIGHT, range(t + 1, t + HORIZON))]
        if self.plan is not None and self.plan.volley == index:
            searches.insert(0, ([self.plan.shape], range(max(t + 1, self.plan.press - 2), self.plan.press + 3)))
        for shapes, presses in searches:
            best = None
            for press in presses:
                for shape in shapes:
                    plan = candidate(press, fruit, side, shape)
                    if self.cursor is not None and arrive(self.cursor, plan.start, t) > press:
                        continue  # the blade could not be there in time
                    margin = simulate(plan, fruit, bombs, others)
                    if margin is not None and margin >= MARGIN and (best is None or margin > best.margin):
                        plan.margin, plan.volley = margin, index
                        best = plan
            if best is not None:
                return best
        return None

    def act(self, seen: int, frame: np.ndarray) -> Action | None:
        """Follow the frame, then carry out the swipe under way, or plan one and move the blade to where it starts."""
        self.follow(seen, frame)
        step = seen + 1  # the step this action applies on
        if self.swipe:
            due, action, goal = self.swipe[0]
            # A waypoint goes once the frame shows the blade at the one before, or two steps after it should have.
            if step < due or goal is not None and step < due + 2 and not blade_at(frame, *goal):
                return self.moved(None)
            # A late action goes now, and the rest of the swipe waits as long.
            self.swipe = [(s + step - due, a, g) for s, a, g in self.swipe[1:]]
            return self.moved(action)
        current = self.volley(seen)
        if current is None:
            return self.moved(None)
        index, fruit, bombs, others = current
        plan = self.plan = self.choose(seen, index, fruit, bombs, others)
        if plan is None:
            return self.moved(None)
        if plan.press == step:
            self.done_volley, self.plan = index, None
            self.swipe = plan.schedule[1:]
            return self.moved(plan.schedule[0][1])
        return self.moved(Action(mouse=plan.start) if self.target != plan.start else None)

    def moved(self, action: Action | None) -> Action | None:
        """Keep track of the blade at the oracle's chosen pace, for this action applied on the next step."""
        if action is not None and action.mouse is not None:
            if self.cursor is None:
                self.cursor = action.mouse
            self.target = action.mouse
        if self.target is not None:
            next_point = glide(self.cursor, self.target)
            if next_point != self.cursor or (action is not None and action.mouse is not None):
                action = action or Action()
                action.mouse = next_point
            self.cursor = next_point
        return action


def play(url: str, seed: int | None = None, verbose: bool = True) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="orchard-slash")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="orchard-slash-oracle"), environment) as session:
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
