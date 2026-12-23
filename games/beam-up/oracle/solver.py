"""A Beam Up solver with no LLM: flies the UFO over the nearest sheep, matches its pace, and holds the beam on it until
it is taken.

Goal of the game: beam up all 5 sheep, in three waves of 1, 2 and 2, within 45 s. The arrow keys fly a UFO at a fixed
height over a fenced pasture in hilly country, seen from above and in front, with momentum: its speed changes by at most
ACC a frame, up to SPEED. Holding Space shines its beam on a charge, which lifts every sheep in a circle of radius R
under the UFO, a lift taking LIFT frames. The sheep keep moving while they rise, the second wave's walking and the
third wave's bolting straight away from the UFO once it comes within FLEE, so the UFO has to move along with a sheep
until it is taken.

What it sees: the UFO by its blue hull, the only blue in the picture, the sheep by their wool, the only pale grey, the
score by the sheep on the bar along the top, and the charge on the gauge in the corner. The view is a parallel
projection that scrolls a little after the UFO, so a point drawn at a known height above the ground is over one point
of it: the hull's middle is drawn HULL_DY px above the UFO's underside, which is HEIGHT above the ground, and a sheep's
wool ends WOOL_DY px above its feet, a row that stays in sight while the hull hides the top of a sheep rising into it.
The ground's height comes from the game's own hills, worked out the same way.

How it flies: the UFO moves exactly as the game moves it for the keys held, so it keeps the flight its keys would give
for each of a few delays with which they might reach the game, corrects each by where it sees the hull, and trusts the
one that has needed the least correcting, which then also tells it where the UFO will be when its next keys arrive. It
steers for the speed that would bring the UFO onto the sheep as fast as it can still brake, plus the sheep's own speed,
and picks the keys whose effect comes nearest it: a key let go still counts on the frame it is let go.

How it follows the sheep: each sheep's track carries on at its speed, turning away from the fence within WARY of it as
the game turns it, a bolting sheep curving and a walking one turning a step a frame, and back off the fence should it
reach it,
and is pulled towards where its wool is seen. It knows each sheep's height above the ground, which the wool's place
alone cannot tell apart from distance, by counting the frames the beam, read off the gauge, shone with the sheep in its
circle: RISE a frame in the beam, and falling as the game drops it outside. A third-wave sheep is known to bolt the
frame the UFO comes within FLEE of it, straight away from the UFO at RUN a frame. It keeps a track for each sheep the
score says is in the pasture. Wool too big for one sheep is two that overlap, told apart by where their tracks are
drawn: the lower one is in front, so the wool's bottom row is its and the top row the other's. A sheep the frame's
side cuts off, while the view lags the UFO, is placed only in depth until it comes into view. The beam goes on, with
a full enough charge, once the UFO is over the sheep and moving with it, and stays on while the sheep is in its
circle, until the bar shows it taken.

It knows the game's view, hills, speeds and rules from beam-up.js, and only uses what every solver gets: 768x768 frames
from the interface, and key presses sent back.

Usage: uv run python games/beam-up/oracle/solver.py [server-url]
"""

import itertools
import math
import sys

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

# The view, from games/beam-up/beam-up.js: a parallel projection, S px to a unit, looking down at sine SIN_P, the point
# (0, 0, 0) drawn at (CX, CY) with the view unscrolled, and the view scrolled by round(x KX) px across and round(z KY)
# down, at most OX and OY, for the UFO over (x, z).
S, SIN_P, CX, CY = 1.15, 0.53, 384, 484
COS_P = math.sqrt(1 - SIN_P * SIN_P)
UFO_BOUND, OX, OY = 290, 20, 20
KX, KY = OX / UFO_BOUND, OY / UFO_BOUND
HUD_H = 52                              # the bar along the top
# The ground: hills [x, z, height, radius] summed at the points of a grid, and flat triangles between them.
HILLS = [
    [-150, -120, 36, 170], [160, 90, 30, 150], [-190, 190, 24, 120], [190, -180, 28, 130], [10, 40, -14, 110],
    [-300, -470, 95, 230], [110, -560, 120, 260], [400, -430, 80, 190],
    [-420, -150, 55, 160], [-430, 160, 40, 150], [430, 0, 50, 170], [420, 260, 35, 140], [0, 430, 30, 200],
]
GRID, GX, GZ, NX, NZ = 20, -400, -900, 41, 73
# The UFO, the beam and the sheep.
UFO_START = (0.0, 170.0)
SPEED, ACC = 12, 1                      # the UFO's top speed, and how much its speed changes, a frame
HEIGHT, R = 140, 44                     # its underside above the ground, and the beam's circle on the ground
BEAM_FRAMES, REFILL = 36, 3             # a full charge, in frames of shining, and what it refills a frame when off
SHEEP_H, LIFT, GRAVITY = 44, 24, 0.75   # a sheep is taken once its top, SHEEP_H above its feet, reaches the UFO
RISE = (HEIGHT - SHEEP_H) / LIFT
SHEEP_BOUND = 276                       # a sheep's middle stays inside this square
WARY, SWERVE = 60, 0.4                  # within WARY of the edge of that square, a sheep turns away from the fence
C16, S16 = 0.9238795325112867, 0.3826834323650898  # a walking sheep's turn a frame there, 22.5°
FLEE, CALM, RUN = 110, 140, 4           # the last wave's sheep bolt at RUN a frame once the UFO is within FLEE
WALK = 2.25                             # and walk at WALK a frame once it is CALM away, as the second wave's do
# How the UFO and the sheep are drawn, measured against the game's own state (test_beam_up_oracle.py checks the
# readings), in px down the picture from where the point under them is drawn, so negative for above it.
HULL_DY = -9.14                         # the middle of the hull's blue, from the middle of the UFO's underside
LEAN_X, LEAN_Y = 0.626, -0.142          # and how far that moves, across and down, as the UFO leans at full speed
WOOL_DY = -5.9                          # the wool's lowest row, from a sheep's feet
WOOL_TOP_DY = -47.4                     # and its top row, for a sheep the hull hides the bottom of
WOOL_MID_DY = -27.4                     # and the middle of its rows
WOOL_BACK = 1.8                         # the wool's middle across, behind the sheep's as it faces: its face is dark
ONE_SHEEP = (1700, 63, 51)              # more wool than one sheep has, in pixels, or wider or taller, in px
HALF_WIDTH = 26                         # about half a sheep's wool across, in px
NEW = 110                               # wool of a new sheep, grown in enough to track, in pixels
# The bar and the gauge.
PIPS = [34, 74, 100, 140, 166]          # the x of each sheep on the bar, white once taken
GAUGE_X, GAUGE_TOP, GAUGE_FOOT = 750, 66, 182
GLOW, LAMP = (0xFF, 0xF3, 0xA0), (0xFF, 0xD2, 0x4A)  # the bar while the beam shines, and while it is ready
WAVES = [1, 2, 2]                       # the sheep in each wave
WAVE_PAUSE, GROW = 12, 8                # a wave comes this long after the last is cleared, and grows in over GROW
# How it plays.
DELAYS = (0, 1, 2, 3)                   # the frames late its keys might reach the game, beyond the next frame
BRAKE = 0.6                             # the braking it plans for, a frame, below ACC so it never overshoots
GAIN = 0.3                              # and, close in, the speed towards the sheep for each unit away
START, MATCHED = 14, 2.0                # it turns the beam on within this of a sheep, moving with it to within this
HOLD = R + 4                            # and keeps it on while the sheep is within this
GATE = 38                               # px: a sheep moves less than this between the frames it sees
ARROWS = {"ArrowLeft": (-1, 0), "ArrowRight": (1, 0), "ArrowUp": (0, -1), "ArrowDown": (0, 1)}
KEY_SETS = [frozenset(k for k, bit in zip(ARROWS, (1, 2, 4, 8)) if i & bit) for i in range(16)]


def _heights() -> list[float]:
    out = []
    for j in range(NZ):
        for i in range(NX):
            x, z, h = GX + i * GRID, GZ + j * GRID, 0.0
            for hx, hz, a, r in HILLS:
                t = ((x - hx) * (x - hx) + (z - hz) * (z - hz)) / (r * r)
                if t < 1:
                    h += a * (1 - t) * (1 - t)
            out.append(h)
    return out


HEIGHTS = _heights()


def ground(x: float, z: float) -> float:
    """The ground's height at (x, z), as the game works it out."""
    fx, fz = (x - GX) / GRID, (z - GZ) / GRID
    i, j = min(NX - 2, max(0, math.floor(fx))), min(NZ - 2, max(0, math.floor(fz)))
    fx -= i
    fz -= j
    k = j * NX + i
    h00, h10, h01, h11 = HEIGHTS[k], HEIGHTS[k + 1], HEIGHTS[k + NX], HEIGHTS[k + NX + 1]
    if fx + fz <= 1:
        return h00 + (h10 - h00) * fx + (h01 - h00) * fz
    return h11 + (h01 - h11) * (1 - fx) + (h10 - h11) * (1 - fz)


def scroll(x: float, z: float) -> tuple[int, int]:
    """How far the view is scrolled, across and down, for the UFO over (x, z), rounded as JavaScript's Math.round
    rounds, halves up."""
    return min(OX, max(-OX, math.floor(x * KX + 0.5))), min(OY, max(-OY, math.floor(z * KY + 0.5)))


def drawn_at(x: float, y: float, z: float, view: tuple[int, int]) -> tuple[float, float]:
    """Where the point (x, y, z) is drawn, with the view scrolled by `view`."""
    return CX + S * x - view[0], CY - S * (y * COS_P - z * SIN_P) - view[1]


def over(px: float, py: float, above: float, view: tuple[int, int], z: float = 0.0) -> tuple[float, float]:
    """The point (x, z) of the ground under the point drawn at (px, py), `above` over the ground there: x from px
    alone, and z by going over the ground's height at the z found so far, until it settles."""
    x = (px - CX + view[0]) / S
    for _ in range(40):
        z0, z = z, (py - CY + view[1] + S * (ground(x, z) + above) * COS_P) / (S * SIN_P)
        if abs(z - z0) < 1e-3:
            break
    return x, z


def ufo_over(px: float, py: float, z: float = 0.0) -> tuple[float, float]:
    """The UFO's point on the ground, from the point of its underside drawn at (px, py): the view's scroll follows that
    point, so it is found together with it."""
    x = (px - CX) / (S - KX)
    for _ in range(8):
        view = scroll(x, z)
        x1, z1 = over(px, py, HEIGHT, view, z)
        if abs(x1 - x) < 1e-6 and abs(z1 - z) < 1e-6:
            break
        x, z = x1, z1
    return x1, z1


def fly(x: float, z: float, vx: float, vz: float, keys) -> tuple[float, float, float, float]:
    """The UFO a frame later with these keys held, as the game moves it."""
    kx = max(-1, min(1, sum(ARROWS[k][0] for k in keys if k in ARROWS)))
    kz = max(-1, min(1, sum(ARROWS[k][1] for k in keys if k in ARROWS)))
    tx = tz = 0.0
    if kx or kz:
        m = math.sqrt(kx * kx + kz * kz)
        tx, tz = kx / m * SPEED, kz / m * SPEED
    dx, dz = tx - vx, tz - vz
    dm = math.sqrt(dx * dx + dz * dz)
    if dm > ACC:
        dx *= ACC / dm
        dz *= ACC / dm
    vx += dx
    vz += dz
    x += vx
    z += vz
    if x < -UFO_BOUND or x > UFO_BOUND:
        x, vx = min(UFO_BOUND, max(-UFO_BOUND, x)), 0.0
    if z < -UFO_BOUND or z > UFO_BOUND:
        z, vz = min(UFO_BOUND, max(-UFO_BOUND, z)), 0.0
    return x, z, vx, vz


def wary(p: float) -> float:
    """How far a sheep at p, along one way across the pasture, is into the strip by the fence, from 0 to 1, with the
    sign that points back into the pasture, as the game works it out."""
    if p > SHEEP_BOUND - WARY:
        return -(p - SHEEP_BOUND + WARY) / WARY
    if p < WARY - SHEEP_BOUND:
        return (WARY - SHEEP_BOUND - p) / WARY
    return 0.0


def walk(x: float, v: float) -> tuple[float, float]:
    """A sheep's place and speed along one axis a frame later, turning back off the fence as the game turns it."""
    if (x + v > SHEEP_BOUND and v > 0) or (x + v < -SHEEP_BOUND and v < 0):
        v = -v
    return min(SHEEP_BOUND, max(-SHEEP_BOUND, x + v)), v


# ---- Reading the frame ----

def read_score(frame: np.ndarray) -> int:
    """The sheep taken, from the bar: each white once taken, dark until then."""
    return sum(1 for x in PIPS if frame[25, x - 2].min() >= 200)


def read_gauge(frame: np.ndarray) -> tuple[int, str]:
    """The beam's charge, in frames of shining, and whether it is shining, ready or recharging from empty."""
    column = frame[GAUGE_TOP:GAUGE_FOOT, GAUGE_X]
    filled = (column[:, 0] >= 120).nonzero()[0]
    level = GAUGE_TOP + int(filled[0]) if len(filled) else GAUGE_FOOT
    charge = round((GAUGE_FOOT - level) * BEAM_FRAMES / (GAUGE_FOOT - GAUGE_TOP))
    colour = tuple(int(c) for c in frame[GAUGE_FOOT - 1, GAUGE_X])
    state = "shining" if colour == GLOW else "ready" if colour == LAMP else "empty"
    return charge, state


def hull_mask(f: np.ndarray) -> np.ndarray:
    """The hull's blue: well bluer than red, and not in shadow."""
    r, g, b = f[..., 0].astype(np.int16), f[..., 1].astype(np.int16), f[..., 2].astype(np.int16)
    return (b > r + 40) & (b > 110) & (b >= g)


def grown(mask: np.ndarray, by: int) -> np.ndarray:
    """The mask and every pixel within `by` of it, across, down or both."""
    out = mask.copy()
    h, w = mask.shape
    for dy in range(-by, by + 1):
        for dx in range(-by, by + 1):
            to = (slice(max(0, dy), h + min(0, dy)), slice(max(0, dx), w + min(0, dx)))
            out[to] |= mask[max(0, -dy):h + min(0, -dy), max(0, -dx):w + min(0, -dx)]
    return out


def find_hull(frame: np.ndarray):
    """The hull's blue: its middle, its box (x0, y0, x1, y1), and the pixels within 2 and 4 px of it, over the region
    from `origin` it was measured in, or None. It is found on every third pixel first, then measured on all of them."""
    coarse = hull_mask(frame[HUD_H::3, ::3])
    ys, xs = coarse.nonzero()
    if len(xs) < 20:
        return None
    x0, x1 = max(0, 3 * int(xs.min()) - 9), min(768, 3 * int(xs.max()) + 10)
    y0, y1 = max(HUD_H, HUD_H + 3 * int(ys.min()) - 9), min(768, HUD_H + 3 * int(ys.max()) + 10)
    mask = hull_mask(frame[y0:y1, x0:x1])
    ys, xs = mask.nonzero()
    if len(xs) < 200:
        return None
    return {"middle": (xs.mean() + 0.5 + x0, ys.mean() + 0.5 + y0),
            "box": (x0 + int(xs.min()), y0 + int(ys.min()), x0 + int(xs.max()) + 1, y0 + int(ys.max()) + 1),
            "origin": (x0, y0), "near2": grown(mask, 2), "near4": grown(mask, 4)}


def find_wool(frame: np.ndarray, hull) -> list[dict]:
    """Each sheep's wool as drawn: pale grey pixels, never blue, the ones within 2 px of the hull left out, where its
    edge blends with the beam into something like wool; grouped by 6 px cells that touch (see wool_spot)."""
    sub = frame[HUD_H:]
    ys, xs = (sub[..., 2] >= 135).nonzero()
    if len(xs) == 0:
        return []
    px = sub[ys, xs].astype(np.int16)
    lo, hi = px.min(1), px.max(1)
    keep = (lo >= 135) & (hi - lo <= 75) & (px[:, 2] <= px[:, 0])
    ys, xs = ys[keep] + HUD_H, xs[keep]
    touch = np.zeros(len(xs), bool)
    if hull is not None and len(xs):
        x0, y0 = hull["origin"]
        h, w = hull["near2"].shape
        inside = (xs >= x0) & (xs < x0 + w) & (ys >= y0) & (ys < y0 + h)
        iy, ix = ys[inside] - y0, xs[inside] - x0
        drop = np.zeros(len(xs), bool)
        drop[inside] = hull["near2"][iy, ix]
        touch[inside] = hull["near4"][iy, ix]
        ys, xs, touch = ys[~drop], xs[~drop], touch[~drop]
    if len(xs) == 0:
        return []
    keys = (ys // 6) * 1000 + xs // 6
    cells, inverse = np.unique(keys, return_inverse=True)
    index = {k: i for i, k in enumerate(cells.tolist())}
    label = [-1] * len(cells)
    groups = 0
    for i, k in enumerate(cells.tolist()):
        if label[i] >= 0:
            continue
        label[i], todo = groups, [k]
        while todo:
            c = todo.pop()
            for d in (-1001, -1000, -999, -1, 1, 999, 1000, 1001):
                j = index.get(c + d)
                if j is not None and label[j] < 0:
                    label[j] = groups
                    todo.append(c + d)
        groups += 1
    labels = np.array(label)[inverse]
    out = []
    for g in range(groups):
        m = labels == g
        if m.sum() >= 25:
            out.append(wool_spot(xs[m], ys[m], touch[m]))
    return out


def wool_spot(xs: np.ndarray, ys: np.ndarray, touch: np.ndarray) -> dict:
    """A group of wool pixels: its middle across, its top and bottom rows, its width, its size, whether it touches the
    hull, whether the frame's side cuts it off, and the pixels themselves. A sheep cut off is taken to be HALF_WIDTH
    across from the edge of it in sight."""
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    cut = x0 == 0 or x1 == 768
    middle = x1 - HALF_WIDTH if x0 == 0 else x0 + HALF_WIDTH if x1 == 768 else float(xs.mean()) + 0.5
    return {"x": middle, "top": int(ys.min()), "bottom": int(ys.max()) + 1, "width": x1 - x0, "n": len(xs),
            "touch": bool(touch.any()), "cut": cut, "pixels": (xs, ys, touch)}


# ---- The UFO's flight ----

class Flight:
    """The UFO's flight as its keys would fly it if each set of keys reached the game `delay` frames after the frame
    after the one it answered, kept close to where the hull is seen."""

    def __init__(self, delay: int):
        self.delay = delay
        self.frame = 0
        self.x, self.z = UFO_START
        self.vx = self.vz = 0.0
        self.held: frozenset = frozenset()
        self.next = 0                 # the first of the keys sent not yet applied
        self.misfit = 0.0             # how much it has needed correcting, lately
        self.path: dict[int, tuple[float, float]] = {}

    def step(self, sent: list[tuple[int, frozenset]]) -> None:
        """One frame on, with the keys that reach the game on it: held keys, and any just pressed, which count even if
        let go on the same frame, so a key let go counts once more."""
        self.frame += 1
        active = self.held
        while self.next < len(sent) and sent[self.next][0] + 1 + self.delay <= self.frame:
            self.held = sent[self.next][1]
            active = active | self.held
            self.next += 1
        self.x, self.z, self.vx, self.vz = fly(self.x, self.z, self.vx, self.vz, active)
        self.path[self.frame] = (self.x, self.z)

    def correct(self, seen: tuple[float, float]) -> None:
        """Pulled towards where the hull shows the UFO, noting how far off it was."""
        ex, ez = seen[0] - self.x, seen[1] - self.z
        self.misfit = 0.85 * self.misfit + ex * ex + ez * ez
        self.x += 0.4 * ex
        self.z += 0.4 * ez
        self.vx += 0.12 * ex
        self.vz += 0.12 * ez

    def ahead(self, sent: list[tuple[int, frozenset]], frames: int) -> tuple[float, float, float, float, frozenset]:
        """The UFO, and the keys it holds, `frames` frames on with the keys already sent, this flight left as it is."""
        x, z, vx, vz, held, nxt = self.x, self.z, self.vx, self.vz, self.held, self.next
        for f in range(self.frame + 1, self.frame + frames + 1):
            active = held
            while nxt < len(sent) and sent[nxt][0] + 1 + self.delay <= f:
                held = sent[nxt][1]
                active = active | held
                nxt += 1
            x, z, vx, vz = fly(x, z, vx, vz, active)
        return x, z, vx, vz, held


# ---- The sheep ----

class Sheep:
    """A sheep's track: where it is on the ground, its speed, its height and how fast it is falling."""

    def __init__(self, x: float, z: float, frame: int):
        self.x, self.z, self.vx, self.vz = x, z, 0.0, 0.0
        self.h = self.vh = 0.0
        self.seen = frame             # the frame it was last seen
        self.running = False          # bolting from the UFO, in the last wave

    def step(self, ux: float, uz: float, beam: bool, wave: int) -> None:
        """One frame on, as the game moves it, with the UFO over (ux, uz) after its move."""
        if wave == 2:
            ex, ez = self.x - ux, self.z - uz
            d = math.hypot(ex, ez)
            if not self.running and d < FLEE and d > 0:
                self.running = True
                self.vx, self.vz = ex / d * RUN, ez / d * RUN
            elif self.running and d >= CALM:
                # Calm again, it walks on that way.
                self.running = False
                self.vx, self.vz = self.vx / RUN * WALK, self.vz / RUN * WALK
        # By the fence, a bolting sheep curves away from it, and a walking one heading out turns a step back in.
        ax, az = wary(self.x), wary(self.z)
        if ax or az:
            if self.running:
                rx, rz = self.vx / RUN + ax * SWERVE, self.vz / RUN + az * SWERVE
                length = math.hypot(rx, rz)
                if length > 0:
                    self.vx, self.vz = rx / length * RUN, rz / length * RUN
            elif self.vx * ax + self.vz * az < 0:
                turns = [(self.vx * C16 - self.vz * s, self.vx * s + self.vz * C16) for s in (S16, -S16)]
                self.vx, self.vz = max(turns, key=lambda v: v[0] * ax + v[1] * az)
        self.x, self.vx = walk(self.x, self.vx)
        self.z, self.vz = walk(self.z, self.vz)
        if beam and math.hypot(self.x - ux, self.z - uz) <= R:
            self.h, self.vh = self.h + RISE, 0.0
        elif self.h > 0:
            self.vh -= GRAVITY
            self.h += self.vh
            if self.h <= 0:
                self.h = self.vh = 0.0


class Oracle:
    """The decisions: given each frame as it arrives, and its number, the keys to press and release, if any.

    It sees only frames and sends only keys, so the same decisions play in real time (play below) or as fast as a test
    can step the game.
    """

    def __init__(self):
        self.keys: frozenset = frozenset()          # the keys it holds
        self.sent: list[tuple[int, frozenset]] = [(-1, frozenset())]  # each set of keys sent, and the frame answered
        self.flights = [Flight(d) for d in DELAYS]
        self.flight = self.flights[0]               # the one it trusts
        self.sheep: list[Sheep] = []
        self.target: Sheep | None = None
        self.score = 0
        self.charge, self.state = BEAM_FRAMES, "ready"
        self.born = -GROW                           # the frame the wave now in the pasture came, or will come
        self.last: int | None = None                # the frame it last acted on
        self.gap = 1                                # and how many frames apart it sees them

    def act(self, frame_index: int, frame: np.ndarray) -> Action | None:
        """The keys to press and release for this frame, if any change."""
        n = 1 if self.last is None else max(1, frame_index - self.last)
        if self.last is not None:
            self.gap = n
        self.last = frame_index

        # The UFO: each flight on to this frame, then corrected by the hull.
        for f in self.flights:
            while f.frame < frame_index:
                f.step(self.sent)
        hull = find_hull(frame)
        if hull is not None:
            v = self.flight
            px = hull["middle"][0] - LEAN_X * v.vx / SPEED
            py = hull["middle"][1] - HULL_DY - LEAN_Y * v.vz / SPEED
            seen = ufo_over(px, py, v.z)
            for f in self.flights:
                f.correct(seen)
            # Another flight is trusted once it has needed less than half the correcting: a sheep rising in front of
            # the hull moves its middle a little, which is no reason to change.
            best = min(self.flights, key=lambda f: f.misfit)
            if best.misfit < 0.5 * self.flight.misfit:
                self.flight = best
        ufo = self.flight

        # The score and the beam: how many of the frames since it last looked the beam shone, from the charge's change,
        # down 1 a frame shining and up REFILL a frame not, and the frames shining the last ones if it shines now, or
        # else the first ones.
        score = read_score(frame)
        charge, state = read_gauge(frame)
        shone = round((REFILL * n - (charge - self.charge)) / (REFILL + 1))
        if state == "shining":
            shone = min(n, max(1, shone))
        elif self.state == "shining":
            shone = min(n - 1, max(0, shone))
        else:
            shone = 0
        beams = [k >= n - shone if state == "shining" else k < shone for k in range(n)]
        self.charge, self.state = charge, state

        # The sheep: on to this frame, then each matched with its wool.
        wave = 0 if score < 1 else 1 if score < 3 else 2
        for k, f in enumerate(range(frame_index - n + 1, frame_index + 1)):
            ux, uz = ufo.path.get(f, (ufo.x, ufo.z))
            for s in self.sheep:
                s.step(ux, uz, beams[k], wave)
        for s in self.sheep:
            # A track the beam would have taken without the score counting it, or lifted and long out of sight, is not
            # where it thinks: it is found again from the wool.
            if s.h > HEIGHT - SHEEP_H + 2 * RISE or (s.h > 0 and frame_index - s.seen > 8):
                s.h = s.vh = 0.0
                s.seen = min(s.seen, frame_index - 4)
        if score > self.score:
            # Taken: the highest of the sheep, which are only ever taken at the top.
            for _ in range(score - self.score):
                if self.sheep:
                    self.sheep.remove(max(self.sheep, key=lambda s: (s.h, -math.hypot(s.x - ufo.x, s.z - ufo.z))))
            if score in (1, 3):
                self.born = frame_index + WAVE_PAUSE     # a wave cleared: the next comes after a pause
            self.score = score
        self.follow(frame_index, find_wool(frame, hull), hull, wave)
        if self.target not in self.sheep:
            self.target = None
        if self.target is None and self.sheep:
            self.target = min(self.sheep, key=lambda s: math.hypot(s.x - ufo.x, s.z - ufo.z))

        keys = self.steer(frame_index, wave)
        action = Action(keys_down=set(keys - self.keys), keys_up=set(self.keys - keys))
        if keys != self.keys:
            self.sent.append((frame_index, keys))
            self.keys = keys
            return action
        return None

    def follow(self, frame_index: int, wool: list[dict], hull, wave: int) -> None:
        """Matches each track with the wool nearest where it is drawn and pulls it there, keeping a track for each sheep
        in the pasture: wool no track explains starts one, or is a sheep lost a while and found again."""
        view = scroll(self.flight.x, self.flight.z)
        # A new wave's sheep grow in from 0.35 of their size, so their wool's rows are that much nearer their feet.
        size = 0.35 + 0.65 * min(1.0, max(0.0, (frame_index - self.born + 1) / GROW))
        feet = [drawn_at(s.x, ground(s.x, s.z) + s.h, s.z, view) for s in self.sheep]
        hull_bottom = hull["box"][3] if hull else -1
        hull_top = hull["box"][1] if hull else -1

        def spot(w):
            """Where the feet of the sheep this wool is are drawn: from the wool's bottom row, or, if the hull hides it,
            from its top row, or None if the hull hides both."""
            if w["touch"] and w["bottom"] <= hull_bottom + 2:
                return None if w["top"] > hull_top - 2 else (w["x"], w["top"] - WOOL_TOP_DY * size, w["n"], w["cut"])
            return w["x"], w["bottom"] - WOOL_DY * size, w["n"], w["cut"]

        # Wool too big for one sheep, with two tracks drawn in it, is two sheep that overlap. Each pixel goes to the
        # track whose wool's middle is drawn nearest it, which places each across; and one drawn lower than the other
        # is in front of it, so the lowest row is its, and the top row the one behind's.
        spots, owner = [], []
        for w in wool:
            xs, ys, touch = w["pixels"]
            inside = [k for k, (fx, fy) in enumerate(feet) if xs.min() - 8 <= fx <= xs.max() + 8
                      and w["top"] - 8 <= fy + WOOL_MID_DY * size <= w["bottom"] + 8]
            big = w["n"] > ONE_SHEEP[0] or w["width"] > ONE_SHEEP[1] or w["bottom"] - w["top"] > ONE_SHEEP[2]
            if len(inside) != 2 or not big:
                if spot(w):
                    spots.append(spot(w))
                    owner.append(None)
                continue
            back, front = sorted(inside, key=lambda k: feet[k][1])
            nearest = np.stack([(xs - feet[k][0]) ** 2 + (ys - feet[k][1] - WOOL_MID_DY * size) ** 2
                                for k in (back, front)]).argmin(0)
            parts = [wool_spot(xs[m], ys[m], touch[m]) if m.sum() >= 25 else None for m in (nearest == 0, nearest == 1)]
            if feet[front][1] - feet[back][1] > 12 and not w["touch"]:
                if parts[1]:
                    spots.append((parts[1]["x"], w["bottom"] - WOOL_DY * size, parts[1]["n"], w["cut"]))
                    owner.append(front)
                if parts[0]:
                    spots.append((parts[0]["x"], w["top"] - WOOL_TOP_DY * size, parts[0]["n"], w["cut"]))
                    owner.append(back)
            else:
                for k, part in zip((back, front), parts):
                    if part and spot(part):
                        spots.append(spot(part))
                        owner.append(k)

        # Each track with the wool drawn nearest it, within GATE, or with its share of wool it overlaps another in: of
        # all the ways to pair them, the one that pairs the most, and of those the nearest.
        near = [[-1] + [i for i, (px, py, *_) in enumerate(spots)
                        if owner[i] in (None, k) and math.hypot(px - fx, py - fy) < GATE]
                for k, (fx, fy) in enumerate(feet)]
        best, best_key = (), None
        for pick in itertools.product(*near):
            used = [i for i in pick if i >= 0]
            if len(used) != len(set(used)):
                continue
            apart = sum(math.hypot(spots[i][0] - f[0], spots[i][1] - f[1]) for i, f in zip(pick, feet) if i >= 0)
            key = (-len(used), apart)
            if best_key is None or key < best_key:
                best, best_key = pick, key
        for s, i in zip(self.sheep, best):
            if i < 0:
                continue
            px, py, _, cut = spots[i]
            speed = math.hypot(s.vx, s.vz)
            if speed > 0.5:
                px += WOOL_BACK * size * s.vx / speed
            x, z = over(px, py, s.h, view, s.z)
            gap = max(1, frame_index - s.seen)
            ex, ez = (0.0 if cut else x - s.x), z - s.z  # a sheep the frame's side cuts off is placed only in depth
            s.x, s.z = s.x + 0.5 * ex, s.z + 0.5 * ez
            if wave == 0:
                s.vx = s.vz = 0.0                    # the first wave's sheep stands still
            else:
                k = (0.5 if math.hypot(ex, ez) > 8 else 0.15) / gap
                s.vx += k * ex
                s.vz += k * ez
                v = math.hypot(s.vx, s.vz)
                if s.running and v > 0:              # bolting, it runs at RUN, only its way to be found
                    s.vx, s.vz = s.vx / v * RUN, s.vz / v * RUN
                elif v > RUN:                        # and no sheep is faster
                    s.vx, s.vz = s.vx / v * RUN, s.vz / v * RUN
            s.seen = frame_index

        # Wool no track explains: a sheep not yet tracked, or one lost a while and found again.
        ends = [sum(WAVES[:k + 1]) for k in range(len(WAVES))]
        live = 0 if frame_index < self.born else ends[wave] - self.score
        free = sorted((i for i in range(len(spots)) if i not in best and spots[i][2] > NEW), key=lambda i: -spots[i][2])
        for i in free:
            px, py, *_ = spots[i]
            x, z = over(px, py, 0.0, view, 0.0)
            if len(self.sheep) < live:
                self.sheep.append(Sheep(x, z, frame_index))
                continue
            lost = [s for s in self.sheep if frame_index - s.seen > 3]
            if lost:
                s = min(lost, key=lambda s: math.hypot(x - s.x, z - s.z))
                s.x, s.z, s.vx, s.vz, s.h, s.vh, s.seen, s.running = x, z, 0.0, 0.0, 0.0, 0.0, frame_index, False
        while len(self.sheep) > live:
            self.sheep.remove(min(self.sheep, key=lambda s: (s.h > 0, s.seen)))

    def steer(self, frame_index: int, wave: int) -> frozenset:
        """The keys to hold: the arrows that bring the UFO onto the target, and Space while the beam should shine."""
        ufo, t = self.flight, self.target
        due = ufo.delay                                    # frames until the keys sent now reach the game, less one
        ux, uz, vx, vz, held = ufo.ahead(self.sent, due)
        if t is None:
            tx, tz, tvx, tvz = 0.0, 0.0, 0.0, 0.0          # wait for the next wave over the middle
        else:
            ghost = Sheep(t.x, t.z, frame_index)
            ghost.vx, ghost.vz, ghost.running = t.vx, t.vz, t.running
            for _ in range(due + 1):
                ghost.step(ux, uz, False, wave)
            tx, tz, tvx, tvz = ghost.x, ghost.z, ghost.vx, ghost.vz
        ex, ez = tx - ux, tz - uz
        d = math.hypot(ex, ez)
        toward = min(SPEED, math.sqrt(2 * BRAKE * d), GAIN * d)
        wx, wz = (tvx + ex / d * toward, tvz + ez / d * toward) if d > 1e-9 else (tvx, tvz)
        arrows = self.choose(ux, uz, vx, vz, held, wx, wz)

        keys = set(arrows)
        if t is not None:
            # Where the UFO and the sheep are on the frame the beam would come on.
            nx, nz, nvx, nvz = fly(ux, uz, vx, vz, held | arrows)
            dist = math.hypot(tx - nx, tz - nz)
            if self.state == "shining" or (self.state == "ready" and " " in self.keys):
                # On, or on its way: kept on while the sheep is in the circle.
                if dist < HOLD:
                    keys.add(" ")
            elif self.state == "ready":
                need = math.ceil((HEIGHT - SHEEP_H - t.h) / RISE) + 4
                near = START + (16 if t.h > 0 else 0)   # a sheep falling back is caught again at once
                if self.charge >= min(BEAM_FRAMES, need) and dist < near and math.hypot(nvx - tvx, nvz - tvz) < MATCHED:
                    keys.add(" ")
        return frozenset(keys)

    def choose(self, x, z, vx, vz, held, wx, wz) -> frozenset:
        """The arrows to hold, nearest the wanted speed (wx, wz) over the frames until it next acts, and the frame
        after, where it can only add keys to them: the keys held until now still count on the frame they are let go."""
        held = frozenset(k for k in held if k in ARROWS)
        best, best_cost = frozenset(), math.inf
        for keys in KEY_SETS:
            cost, ax, az, avx, avz = 0.0, x, z, vx, vz
            active = held | keys
            for _ in range(self.gap):
                ax, az, avx, avz = fly(ax, az, avx, avz, active)
                cost += (avx - wx) ** 2 + (avz - wz) ** 2
                active = keys
            then = math.inf
            for more in KEY_SETS:
                nvx, nvz = fly(ax, az, avx, avz, keys | more)[2:]
                then = min(then, (nvx - wx) ** 2 + (nvz - wz) ** 2)
            cost += then + 1e-6 * len(keys ^ held)  # on a tie, the keys it holds, which a late frame cannot undo
            if cost < best_cost:
                best, best_cost = keys, cost
        return best


def play(url: str, verbose: bool = True, seed: int | None = None) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="beam-up")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="beam-up-oracle"), environment) as session:
        oracle = Oracle()
        seen = session.wait_for_frame(-1, timeout=60)
        while not session.done:
            # The frame and its number, read together: the oracle times the beam and the UFO's flight by the frames.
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
