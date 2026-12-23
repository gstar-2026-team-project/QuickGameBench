"""A Butter Pan solver with no LLM: slides the butter once round the wall, spirals it inward, then chases bare floor.

Goal of the game: butter the whole floor of a round pan within 40 s. The arrow keys tilt the pan, which follows them
with a lag, and the butter, a blob, slides downhill and butters every floor cell within 50 px of its path. The plan:
1. Rim: tilt towards the wall and along it, so the butter slides once round the wall and butters the ring along it.
2. Spiral: lead it round a spiral, 80 px a turn, from inside that ring to near the centre.
3. Clean-up: steer it to the bare floor nearest where it is heading, until none is left.

It knows the game's physics, so it follows the butter's position and velocity and the pan's tilt from frame to frame,
and checks them against what it sees, which also bridges frames it misses. Each frame it predicts, for each of the 9
ways to hold the arrows, the butter's velocity a few frames on, and holds the way that brings it closest to the
velocity it wants.

What it sees is a Seen: where the butter is on the floor, and which floor cells are buttered. Only read_frame and its
helpers know how the game draws: the pan in 3D, turned by the tilt, which the oracle knows from the arrows it holds,
so it knows the projection and takes what it sees back to the floor. Each action it sends says the whole of the arrows
to hold. When it cannot be sure on which frame they took effect, as when it missed frames or two actions reached the
game together, merged, it tries the tilt for each way they may have, and goes by the one under which the frame fits
best: the buttered floor where it was, the wall where the floor ends, and the butter where the physics puts it. Should
nothing fit for a few frames, it finds the tilt afresh by fitting the floor alone. The butter is under the pat,
a box whose top is the only bright yellow, except near the wall, where the pat is drawn pulled inward along the line
from the pan's centre, and as the last of the floor is buttered, when the pat shrinks to nothing: then it is at the
centre of its pool, a dark amber disc, partly hidden by the pat and the wall, whose edge is fitted. Each cell is read
at its centre, away from the pat and the near rim.

It only uses what every solver gets: 768x768 frames from the interface, and key presses and releases sent back.

Usage: uv run python games/butter-pan/oracle/solver.py [server-url]
"""

import math
import sys
from dataclasses import dataclass

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

# The pan and the butter's physics from games/butter-pan/butter-pan.js, in floor pixels and seconds.
CX, CY = 384, 404                  # the pan's centre
R, LIMIT, COAT = 256, 253, 50      # the floor's radius, the farthest the butter's centre goes, how far it butters
CELL, N = 4, 128                   # the floor is buttered in 4x4 cells, on a 128x128 grid
GX, GY = CX - R, CY - R            # the grid's top-left corner
FPS, SUBSTEPS, DT = 24, 5, 1 / 120  # frames a second, and the butter moves in 5 steps of 1/120 s a frame
GRAVITY = 2156                     # px/s² at full tilt
DAMP_F = 0.9785663694822792        # the share of its speed kept each 1/120 s
TILT_F = 0.4419648542299529        # the share of the gap to the tilt the arrows ask for that the tilt closes each frame
BOUNCE = 0.05
ARROWS = {"ArrowLeft": (-1, 0), "ArrowRight": (1, 0), "ArrowUp": (0, -1), "ArrowDown": (0, 1)}

# The plan, in px, seconds and radians.
RIM_LEAN = math.radians(25)        # along the wall, the tilt aimed this far out from straight along it
RIM_OVERLAP = 0.3                  # how far the lap round the wall goes past where it met the wall
SPIRAL_FROM, SPIRAL_TO, PITCH = 245, 30, 80  # the spiral's radius at its start and end, and how much it shrinks a turn
SPIRAL_TOP, SPIRAL_GRIP = 700, 900  # its speed, at most this, and at most what turning at this many px/s² allows
PULL, PULL_TOP = 3.0, 300          # its speed towards the spiral: this many px/s for each px off it, at most PULL_TOP
LEAD = 0.15                        # the clean-up looks for the bare floor nearest where the butter will be this soon
CHASE_GAIN, CHASE_LOW, CHASE_TOP = 4.0, 250, 800  # its speed: this many px/s for each px to go, between LOW and TOP
HORIZON = 3                        # frames ahead each way to hold the arrows is judged by
MAX_NUDGE = 250                    # px/s, the most the velocity is changed by on a frame to match what is seen
MAX_TRIES = 8                      # the frames, after missed ones, at which newly asked arrows are tried as taking over
AGAIN = 8                          # frames after which the arrows held are asked for again, should a press be lost
FIT_CLEAR = 100                    # px from the butter beyond which the floor is taken not to have changed in a frame
FIT_RIM = 225                      # px from the pan's centre within which the floor is never hidden by the rim
FIT_CELLS = 400                    # the most cells a tilt is checked by
MISFIT = 16                        # the most a frame can misfit what is known and be taken as it is
LOST = 3                           # frames in a row that fit nothing known, after which the tilt is found afresh
TILT_CELLS = 600                   # the cells the tilt is found afresh by

# The floor cells, by [j, i], and the centres of all cells.
_offsets = np.arange(N) * CELL + 2 - R
FLOOR = _offsets[None, :] ** 2 + _offsets[:, None] ** 2 <= R * R
FLOOR_CELLS = int(FLOOR.sum())
CELL_X = np.broadcast_to(GX + 2 + CELL * np.arange(N)[None, :], (N, N)).astype(float)
CELL_Y = np.broadcast_to(GY + 2 + CELL * np.arange(N)[:, None], (N, N)).astype(float)


def tilt_for(keys) -> tuple[float, float]:
    """The tilt these arrows ask for: the sum of their directions, brought to a length of at most 1."""
    x = sum(ARROWS[k][0] for k in keys)
    y = sum(ARROWS[k][1] for k in keys)
    m = math.sqrt(x * x + y * y)
    return (x / m, y / m) if m > 1 else (float(x), float(y))


# The 9 ways to hold the arrows, never two opposite ones, and the tilt each asks for.
_ACROSS, _DOWN = {-1: {"ArrowLeft"}, 0: set(), 1: {"ArrowRight"}}, {-1: {"ArrowUp"}, 0: set(), 1: {"ArrowDown"}}
COMBOS = [frozenset(_ACROSS[sx] | _DOWN[sy]) for sx in (-1, 0, 1) for sy in (-1, 0, 1)]
COMBO_TILT = [tilt_for(keys) for keys in COMBOS]


def js_round(v: float) -> int:
    """Math.round: halves round up."""
    return math.floor(v + 0.5)


# ---------- the game's physics ----------

def advance(x, y, vx, vy, tx, ty, ux, uy):
    """One frame, as the game steps it: the tilt closes on (ux, uy), then the butter moves in 5 steps, stopped by the
    wall. Returns the new x, y, vx, vy, tx, ty and whether it met the wall."""
    tx += (ux - tx) * TILT_F
    ty += (uy - ty) * TILT_F
    hit = False
    for _ in range(SUBSTEPS):
        vx = (vx + tx * GRAVITY * DT) * DAMP_F
        vy = (vy + ty * GRAVITY * DT) * DAMP_F
        nx, ny = x + vx * DT, y + vy * DT
        dx, dy = nx - CX, ny - CY
        d2 = dx * dx + dy * dy
        if d2 > LIMIT * LIMIT:
            d = math.sqrt(d2)
            ox, oy = dx / d, dy / d
            nx, ny = CX + ox * LIMIT, CY + oy * LIMIT
            vn = vx * ox + vy * oy
            if vn > 0:
                vx -= (1 + BOUNCE) * vn * ox
                vy -= (1 + BOUNCE) * vn * oy
            hit = True
        x, y = nx, ny
    return x, y, vx, vy, tx, ty, hit


def coat_mask(ax: float, ay: float, bx: float, by: float, reach: float = COAT) -> np.ndarray:
    """The cells whose centre is within `reach` of the segment from (ax, ay) to (bx, by), by [j, i]."""
    vx, vy = bx - ax, by - ay
    len2 = vx * vx + vy * vy
    t = np.clip(((CELL_X - ax) * vx + (CELL_Y - ay) * vy) / len2, 0, 1) if len2 > 0 else 0.0
    ex, ey = ax + t * vx - CELL_X, ay + t * vy - CELL_Y
    return ex * ex + ey * ey <= reach * reach


# ---------- what the oracle sees ----------

@dataclass
class Seen:
    """All the oracle goes by from one frame, in floor pixels: everything after read_frame works from this alone."""
    shown: bool                      # the game goes on: it shows its card once it is over
    buttered: np.ndarray             # by [j, i]: the floor cells seen buttered
    visible: np.ndarray              # by [j, i]: the floor cells that can be seen
    butter: tuple[float, float] | None = None  # where the butter is, to within `slack` px across and down
    slack: float = 0.5
    ray: tuple[float, float] | None = None     # or, when only that is seen, its direction from the pan's centre,
    beyond: float = 0.0                        # and the least it can be from the centre


def onto_seen(x: float, y: float, seen: Seen) -> tuple[float, float]:
    """The nearest point to (x, y) at which what is seen says the butter can be."""
    if seen.butter is not None:
        bx, by = seen.butter
        return min(max(x, bx - seen.slack), bx + seen.slack), min(max(y, by - seen.slack), by + seen.slack)
    if seen.ray is not None:
        ux, uy = seen.ray
        along = (x - CX) * ux + (y - CY) * uy
        across = (x - CX) * -uy + (y - CY) * ux
        across = min(max(across, -1.0), 1.0)  # the direction is good to about a pixel at the wall
        along = min(max(along, seen.beyond), LIMIT)
        return CX + ux * along - uy * across, CY + uy * along + ux * across
    return x, y


# ---------- reading the frame: the only part that knows how the game draws ----------

# The game draws the pan in 3D, seen from the front and above in an orthographic projection that turns with the tilt,
# as view() in butter-pan.js: a point x, y of the floor, h px above it, is drawn at
#   sx = OX + A (x - CX) + Hx h,   sy = OY + Bu (x - CX) + Cv (y - CY) + Hh h,
# for the tilt rounded to 1/1024. Pixel (i, j) has its centre at (i + 0.5, j + 0.5).
OX, OY = 384, 380                  # where the floor's centre is drawn
SIN_E, COS_E = 0.7707388788989693, 0.6371511441985802  # the camera's angle below level, 0.88 rad
TILT_TAN, TILT_STEPS = 0.33138940522423466, 1024       # the pan turns atan(tilt tan 0.32); the tilt is drawn to 1/1024
WALL_R, WALL_H = 281.6, 24.25      # the top of the pan's wall: the near rim hides the floor behind it
HUD_H = 59                         # the bar along the top, which the pan never reaches
PAN_BOX = (HUD_H, 700, 100, 668)   # rows and columns of the frame the floor and the pat can be in
RIM_SAMPLE = 252.5                 # the farthest out a cell is sampled, so the pixels round it are all floor
PAT_LEAST = 12                     # the fewest pixels of the pat's top it is gone by
CARD_EDGE = (240, 178, 50)         # the border of the card the game ends on
# Points of the floor's plane just beyond its edge, on the far side and the flanks, where the wall shows, never butter:
# where they are drawn tells the tilt even when the floor shows nothing to tell it by.
_ring = np.radians(np.arange(-200.0, 21.0, 2.0))
RING_X, RING_Y = CX + 259 * np.cos(_ring), CY + 259 * np.sin(_ring)


@dataclass(frozen=True)
class View:
    """The projection for one tilt, and back from the screen to the floor's plane."""
    A: float
    Hx: float
    Bu: float
    Cv: float
    Hh: float
    iA: float
    iCv: float
    kB: float
    dU: float  # the floor's plane and the plane h px above it meet a line of sight h (dU, dV) apart
    dV: float


def view_for(tilt: tuple[float, float]) -> View:
    """The view the game draws for this tilt."""
    qx, qy = js_round(tilt[0] * TILT_STEPS) / TILT_STEPS, js_round(tilt[1] * TILT_STEPS) / TILT_STEPS
    tx, ty = qx * TILT_TAN, qy * TILT_TAN
    cc = 1 / math.sqrt(1 + tx * tx)
    sc = -tx * cc
    ca = 1 / math.sqrt(1 + ty * ty)
    sa = ty * ca
    k, cv = SIN_E * sa - COS_E * ca, SIN_E * ca + COS_E * sa
    a, hx, bu, hh = cc, -sc, sc * k, cc * k
    ia, icv = 1 / a, 1 / cv
    kb = -bu * ia * icv
    return View(a, hx, bu, cv, hh, ia, icv, kb, -hx * ia, -(hh * icv + kb * hx))


def to_screen(v: View, x, y, h=0.0):
    """Where the point x, y of the floor, h px above it, is drawn."""
    return OX + v.A * (x - CX) + v.Hx * h, OY + v.Bu * (x - CX) + v.Cv * (y - CY) + v.Hh * h


def to_floor(v: View, sx, sy, h=0.0):
    """The point of the plane h px above the floor drawn at sx, sy on screen, in floor px."""
    u = (sx - OX - v.Hx * h) * v.iA
    return u + CX, (sy - OY - v.Hh * h - v.Bu * u) * v.iCv + CY


def butter_look(share: float) -> tuple[float, float, float, float, float]:
    """The pat's width, depth and height, the pool's radius, and the farthest from the pan's centre the pat stands,
    when this share of the floor is buttered, as butterLook() makes them."""
    u = max(0.0, (share - 0.05) / 0.95)
    left = math.sqrt(max(0.0, 1 - u))
    w, d, h = 80.84 * left, 56.59 * left, 32.34 * left * (1 - 0.4 * (1 - left))
    return w, d, h, 48 * (1 - 0.14 * u * u * (3 - 2 * u)), R - math.sqrt(w * w + d * d) / 2


def read_frame(frame: np.ndarray, tilt: tuple[float, float], share: float = 0.04,
               guess: tuple[float, float] | None = None, top: tuple[float, float] | None = None) -> Seen:
    """What the oracle sees in a frame drawn for `tilt`. `share`, of the floor buttered, sizes the pat and the pool,
    and the pool is looked for near `guess`, where the butter is expected, when the pat is too small to go by. `top`
    is the middle of the pat's top on screen, if already found."""
    v = view_for(tilt)
    w, d, h, pool_r, most = butter_look(share)
    top = top if top is not None else pat_top(frame)
    pat = to_floor(v, *top, h) if top is not None else None
    hull = pat_hull(v, pat, w, d, h) if pat is not None else None
    buttered, visible = read_cells(frame, v, hull)
    seen = Seen(not ended(frame), buttered, visible, slack=1.0)
    if pat is None:
        # The pat shrinks to nothing as the last of the floor is buttered, but its pool stays.
        if guess is not None:
            at = find_pool(frame, v, pool_r, hull, near=guess)
            if at is not None:
                seen.butter, seen.slack = at, 1.5
        return seen
    dx, dy = pat[0] - CX, pat[1] - CY
    dist = math.hypot(dx, dy)
    if dist < most - 1.5:
        seen.butter = pat  # standing on it
        return seen
    # Perhaps pulled in from the wall: the butter is on the line through the pat, from `most` out to the wall.
    ray = (dx / dist, dy / dist)
    at = find_pool(frame, v, pool_r, hull, ray=ray, most=most)
    if at is not None:
        seen.butter, seen.slack = at, 1.5
    else:
        seen.ray, seen.beyond = ray, most - 1.5
    return seen


def ended(frame: np.ndarray) -> bool:
    """Whether the game shows the card it ends on, by its amber border either side of the pan's centre."""
    return all(tuple(frame[y, x]) == CARD_EDGE for x, y in ((OX - 228, OY), (OX + 227, OY), (OX, OY - 68)))


def pat_top(frame: np.ndarray) -> tuple[float, float] | None:
    """The middle of the pat's top on screen, the only bright yellow there. It is drawn as high above the floor as the
    pat is tall, so the pat stands at to_floor(view, *top, height). None if there is no pat to go by, too small once
    the last of the floor is being buttered, or only the card the game ends on."""
    y0, y1, x0, x1 = PAN_BOX
    region = frame[y0:y1, x0:x1].astype(np.int16)
    ys, xs = np.nonzero((region[..., 0] >= 235) & (region[..., 0] - region[..., 2] >= 30))
    if len(xs) < PAT_LEAST or xs.max() - xs.min() > 160 or ys.max() - ys.min() > 160:
        return None
    return x0 + 0.5 + xs.mean(), y0 + 0.5 + ys.mean()


def find_tilt(frame: np.ndarray, buttered: np.ndarray, top: tuple[float, float] | None) -> tuple[float, float]:
    """The tilt the frame is drawn for, found afresh: the one under which the floor's cells read most as `buttered`
    says, by cells spread over the floor, clear of the pat's top on screen, `top`, and of the rim, on finer and finer
    grids. A tilt a little off reads a little of the floor wrong, so the count falls the nearer the tilt is; last, by
    the cells on the edges of the buttered floor, which a tilt only a little off reads wrong. The wall just beyond the
    floor's edge, never buttered, counts too."""
    inside = FLOOR & ((CELL_X - CX) ** 2 + (CELL_Y - CY) ** 2 < FIT_RIM ** 2)
    edge = np.zeros_like(buttered)
    edge[1:] |= buttered[1:] != buttered[:-1]
    edge[:-1] |= buttered[:-1] != buttered[1:]
    edge[:, 1:] |= buttered[:, 1:] != buttered[:, :-1]
    edge[:, :-1] |= buttered[:, :-1] != buttered[:, 1:]
    best = (0.0, 0.0)
    for cells, step, stages in ((inside, 0.25, 3), (inside & edge, 0.01, 1)):
        pick = np.nonzero(cells)
        pick = tuple(a[np.linspace(0, len(a) - 1, TILT_CELLS).astype(int)] for a in pick)
        x = np.concatenate([CELL_X[pick], RING_X]) - CX
        y = np.concatenate([CELL_Y[pick], RING_Y]) - CY
        want = np.concatenate([buttered[pick], np.zeros(len(RING_X), bool)])
        for _ in range(stages):
            grid = [(best[0] + i * step, best[1] + j * step) for i in range(-4, 5) for j in range(-4, 5)]
            grid = [g for g in grid if g[0] * g[0] + g[1] * g[1] <= 1.0001]
            views = [view_for(g) for g in grid]
            a = np.array([[v.A, v.Bu, v.Cv] for v in views])
            sx, sy = OX + a[:, :1] * x, OY + a[:, 1:2] * x + a[:, 2:] * y
            wrong = (~bare_colour(colour_at(frame, sx, sy))) != want
            if top is not None:
                wrong &= (sx - top[0]) ** 2 + (sy - top[1]) ** 2 > 75 ** 2
            best = grid[int(np.argmin(wrong.sum(axis=1)))]
            step /= 4
    return best


def pat_stands(x: float, y: float, most: float) -> tuple[float, float]:
    """Where the pat stands for the butter at x, y: on it, but no farther than `most` from the pan's centre."""
    dist = math.hypot(x - CX, y - CY)
    return (CX + (x - CX) * most / dist, CY + (y - CY) * most / dist) if dist > most else (x, y)


def misfit(frame: np.ndarray, tilt: tuple[float, float], at: tuple[float, float], share: float,
           top: tuple[float, float] | None, cells: tuple[np.ndarray, np.ndarray], buttered: np.ndarray) -> float:
    """How badly a frame fits being drawn for `tilt` with the butter at `at`: how many of `cells`, by (j, i), read
    otherwise than `buttered` says, and how far, beyond what reading it can be off by, the pat is from where it
    stands for the butter there. The cells are best on the edges of the buttered floor, where a wrong tilt shows."""
    v = view_for(tilt)
    js, is_ = cells
    sx, sy = to_screen(v, CELL_X[js, is_], CELL_Y[js, is_])
    wrong = int(((~bare_colour(colour_at(frame, sx, sy))) != buttered).sum())
    wrong += 0.5 * int((~bare_colour(colour_at(frame, *to_screen(v, RING_X, RING_Y)))).sum())  # the wall read as butter
    if top is None:
        return wrong
    w, d, h, pool_r, most = butter_look(share)
    px, py = to_floor(v, *top, h)
    ex, ey = pat_stands(*at, most)
    return wrong + 3 * max(0.0, math.hypot(px - ex, py - ey) - 1.5)


def pat_hull(v: View, centre: tuple[float, float], w: float, d: float, h: float) -> np.ndarray | None:
    """The pat's outline on screen, the convex hull of its box's corners, as its edges (nx, ny, c): a point is inside
    by nx sx + ny sy + c."""
    cx, cy = centre
    corners = [to_screen(v, cx + sx * w / 2, cy + sy * d / 2, hh) for sx in (-1, 1) for sy in (-1, 1) for hh in (0, h)]
    points = sorted(set(corners))
    cross = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])  # noqa: E731
    lower, upper = [], []
    for q in points:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], q) <= 0:
            lower.pop()
        lower.append(q)
    for q in reversed(points):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], q) <= 0:
            upper.pop()
        upper.append(q)
    hull = lower[:-1] + upper[:-1]
    if len(hull) < 3:
        return None  # no pat left to speak of
    edges = []
    for a, b in zip(hull, hull[1:] + hull[:1]):
        ex, ey = b[0] - a[0], b[1] - a[1]
        length = math.hypot(ex, ey)
        edges.append((-ey / length, ex / length, (ey * a[0] - ex * a[1]) / length))
    return np.array(edges)


def inside(hull: np.ndarray, sx, sy, margin: float = 0.0):
    """Which points on screen are inside the hull, or within `margin` px of it."""
    return np.min(hull[:, :1, None] * np.ravel(sx)[None] + hull[:, 1:2, None] * np.ravel(sy)[None] + hull[:, 2:, None],
                  axis=0)[0].reshape(np.shape(sx)) > -margin


def floor_shows(v: View, x, y, edge: float, rim: float):
    """Which points of the floor are drawn whole: within the floor's edge by `edge` px, and not hidden by the near
    rim, where the line of sight crosses the wall's top, by `rim` px."""
    u, w = x - CX, y - CY
    ut, wt = u + v.dU * WALL_H, w + v.dV * WALL_H
    return (u * u + w * w < (R - edge) ** 2) & (ut * ut + wt * wt < (WALL_R - rim) ** 2)


def bare_colour(rgb: np.ndarray) -> np.ndarray:
    """Bare floor: grey, red below blue; and once the last bare cells are marked, the cyan glow round them, strongest
    on them and the cells next to them, which is what tells them apart: buttered floor tinted by it stays red above
    blue by more than 100 less."""
    r, g, b = rgb[..., 0].astype(float), rgb[..., 1].astype(float), rgb[..., 2].astype(float)
    return ((r - b < 50) & (g < 120)) | (r - b < -100)


def colour_at(frame: np.ndarray, sx: np.ndarray, sy: np.ndarray) -> np.ndarray:
    """The colour at points on screen, from the four pixels round each, weighted by nearness: the film's edge is
    smooth, so this reads a cell at its very centre, not at the centre of the pixel it falls in."""
    x, y = np.clip(sx - 0.5, 0, 766), np.clip(sy - 0.5, 0, 766)
    i, j = x.astype(int), y.astype(int)
    fx, fy = (x - i)[..., None], (y - j)[..., None]
    top = frame[j, i] * (1 - fx) + frame[j, i + 1] * fx
    bottom = frame[j + 1, i] * (1 - fx) + frame[j + 1, i + 1] * fx
    return top * (1 - fy) + bottom * fy


def read_cells(frame: np.ndarray, v: View, hull: np.ndarray | None) -> tuple[np.ndarray, np.ndarray]:
    """Which floor cells are buttered, and which can be seen, from the pixel drawn at each cell's centre, or, at the
    rim, just inside it. The pat hides the cells behind it, and the near rim those behind it when the near side is
    up. The melted pool shows only on buttered floor, and reads as buttered."""
    x, y = CELL_X - CX, CELL_Y - CY
    r = np.hypot(x, y)
    pull = np.minimum(1.0, RIM_SAMPLE / np.maximum(r, 1e-6))
    x, y = CX + x * pull, CY + y * pull
    sx, sy = to_screen(v, x, y)
    px = colour_at(frame, sx, sy)
    visible = FLOOR & floor_shows(v, x, y, 2.5, 3.6)
    if hull is not None:
        visible &= ~inside(hull, sx, sy, 3.0)
    return visible & ~bare_colour(px), visible


def find_pool(frame: np.ndarray, v: View, radius: float, hull: np.ndarray | None,
              ray: tuple[float, float] | None = None, most: float = 0.0,
              near: tuple[float, float] | None = None) -> tuple[float, float] | None:
    """The butter's position from its pool, a dark amber disc of `radius` round it on the floor, which the pat and the
    wall may partly hide: from where its pixels meet those of bare or buttered floor, the centre of the circle that
    best fits them. Either on the line from the pan's centre along `ray`, from `most` out to the wall, where the pat is
    drawn pulled in from the wall, or near `near`. None if too little of its edge shows."""
    reach = radius + 10
    if ray is not None:
        rho = np.arange(most - 2, LIMIT + 0.25, 0.25)
        ends = [(CX + ray[0] * q, CY + ray[1] * q) for q in (rho[0], rho[-1])]
    else:
        ends = [near]
    corners = [to_screen(v, x + ex, y + ey) for x, y in ends for ex in (-reach, reach) for ey in (-reach, reach)]
    x0, x1 = max(0, int(min(c[0] for c in corners))), min(767, int(max(c[0] for c in corners)) + 1)
    y0, y1 = max(HUD_H, int(min(c[1] for c in corners))), min(767, int(max(c[1] for c in corners)) + 1)
    window = frame[y0:y1 + 1, x0:x1 + 1].astype(np.int16)
    sy, sx = np.mgrid[y0:y1 + 1, x0:x1 + 1] + 0.5
    fx, fy = to_floor(v, sx, sy)
    ok = floor_shows(v, fx, fy, 2.0, 2.0)
    if hull is not None:
        ok &= ~inside(hull, sx, sy, 1.5)
    red, blue = window[..., 0], window[..., 2]
    pool = ok & (blue < 42) & (red - blue > 50)
    free = ok & ~pool
    # The edge: half-way between each pool pixel and a free pixel beside it, across or down.
    ja, ia = np.nonzero((pool[:, :-1] & free[:, 1:]) | (free[:, :-1] & pool[:, 1:]))
    jd, id_ = np.nonzero((pool[:-1] & free[1:]) | (free[:-1] & pool[1:]))
    ex = np.concatenate([fx[ja, ia] + fx[ja, ia + 1], fx[jd, id_] + fx[jd + 1, id_]]) / 2
    ey = np.concatenate([fy[ja, ia] + fy[ja, ia + 1], fy[jd, id_] + fy[jd + 1, id_]]) / 2
    if len(ex) < 12:
        return None
    if ray is not None:
        cx, cy = CX + ray[0] * rho, CY + ray[1] * rho
        off = np.abs(np.hypot(ex[None] - cx[:, None], ey[None] - cy[:, None]) - radius).mean(axis=1)
        k = int(np.argmin(off))
        return (float(cx[k]), float(cy[k])) if off[k] <= 2.0 else None
    # Near a point: from there, by Gauss-Newton on the distances to the edge, setting aside points far off it.
    cx, cy = near
    keep = np.ones(len(ex), bool)
    for step in range(12):
        dx, dy = ex[keep] - cx, ey[keep] - cy
        dist = np.maximum(np.hypot(dx, dy), 1e-6)
        res, jx, jy = dist - radius, -dx / dist, -dy / dist
        m = np.array([[jx @ jx, jx @ jy], [jx @ jy, jy @ jy]])
        if np.linalg.cond(m) > 50 or keep.sum() < 12:
            return None
        sx_, sy_ = np.linalg.solve(m, -np.array([jx @ res, jy @ res]))
        cx, cy = cx + sx_, cy + sy_
        if step >= 4:
            keep = np.abs(np.hypot(ex - cx, ey - cy) - radius) < 3
    off = np.abs(np.hypot(ex[keep] - cx, ey[keep] - cy) - radius).mean()
    return (float(cx), float(cy)) if off <= 1.5 and math.hypot(cx - near[0], cy - near[1]) < 30 else None


# ---------- choosing the arrows ----------

def choose(state: tuple, wanted) -> frozenset[str]:
    """The way to hold the arrows whose velocity HORIZON frames on is closest to wanted(x, y), where it is by then."""
    best, best_cost = COMBOS[0], math.inf
    for keys, (ux, uy) in zip(COMBOS, COMBO_TILT):
        x, y, vx, vy, tx, ty = state
        for _ in range(HORIZON):
            x, y, vx, vy, tx, ty, _ = advance(x, y, vx, vy, tx, ty, ux, uy)
        wx, wy = wanted(x, y)
        cost = (vx - wx) ** 2 + (vy - wy) ** 2
        if cost < best_cost:
            best, best_cost = keys, cost
    return best


def nearest(direction: tuple[float, float]) -> frozenset[str]:
    """The way to hold the arrows that tilts the pan closest to this direction."""
    return max(zip(COMBOS, COMBO_TILT), key=lambda c: c[1][0] * direction[0] + c[1][1] * direction[1])[0]


def on_spiral(x: float, y: float, goal: float, spin: int) -> tuple[float, float]:
    """The velocity wanted at (x, y) to circle the pan's centre, `spin` being the way its angle grows, closing on the
    radius `goal`: round, at a speed it can turn at, and in or out by how far off it is."""
    ex, ey = x - CX, y - CY
    r = math.hypot(ex, ey) or 1e-6
    ox, oy = ex / r, ey / r
    speed = min(SPIRAL_TOP, math.sqrt(SPIRAL_GRIP * max(r, goal)))
    radial = min(max(PULL * (goal - r), -PULL_TOP), PULL_TOP)
    return -spin * oy * speed + ox * radial, spin * ox * speed + oy * radial


def toward(x: float, y: float, gx: float, gy: float) -> tuple[float, float]:
    """The velocity wanted at (x, y) to reach (gx, gy): straight at it, slower the nearer it is."""
    ex, ey = gx - x, gy - y
    dist = math.hypot(ex, ey) or 1e-6
    speed = min(max(CHASE_GAIN * dist, CHASE_LOW), CHASE_TOP)
    return ex / dist * speed, ey / dist * speed


def wrap(a: float) -> float:
    """An angle brought to between -pi and pi."""
    return (a + math.pi) % (2 * math.pi) - math.pi


class Oracle:
    """The decisions: given each frame as it arrives, and its number, the action to send, if any.

    It sees only frames and sends only actions, so the same decisions play in real time (play below)
    or as fast as a test can step the game.
    """

    def __init__(self) -> None:
        self.index: int | None = None     # the number of the last frame seen
        self.state = (0.0,) * 6           # the butter's x, y, vx, vy and the pan's tilt x, y, as followed
        self.covered = np.zeros((N, N), bool)  # by [j, i]: the floor cells taken to be buttered
        self.held: frozenset[str] = frozenset()  # the arrows asked to be held
        self.game: frozenset[str] = frozenset()  # the arrows the game is taken to hold after the last frame seen
        self.pending: list[frozenset[str]] = []  # actions sent and not yet taken to have reached it, oldest first
        self.asked_at = 0                 # the frame they were last asked for
        self.unfit = 0                    # frames in a row that fit nothing known
        self.free = 0                     # frames for which the velocity may change by any amount to match what is seen
        self.phase = "rim"
        self.spin = 1                     # which way round the pan it goes: the way the angle grows
        self.angle: float | None = None   # the butter's direction from the pan's centre on the last frame
        self.swept: float | None = None   # the angle it has gone round in this phase, from the wall in the rim phase
        self.target: tuple[int, int] | None = None  # the clean-up's bare cell, by (j, i)

    def act(self, index: int, frame: np.ndarray) -> Action | None:
        if self.index is not None and index <= self.index:
            return None  # seen already
        share, top = float(self.covered.sum()) / FLOOR_CELLS, pat_top(frame)
        if self.index is None:
            return self.respond(index, read_frame(frame, self.state[4:6], share, top=top))  # at rest, untilted
        # The frame is drawn for the tilt, which depends on the frames the actions sent reached the game on: each way
        # is tried, and the one the frame fits best kept, the likeliest of equals. Should none fit, each way to hold
        # the arrows over the frames since is tried, and the arrows are asked for again.
        steps = index - self.index
        paths = self._paths(steps)
        cells = self._fit_cells(paths[0][:2])
        fits = [misfit(frame, p[4:6], p[:2], share, top, cells, self.covered[cells]) for p in paths]
        if min(fits) > MISFIT:
            more = self._held_paths(steps)
            paths, fits = paths + more, fits + [misfit(frame, p[4:6], p[:2], share, top, cells, self.covered[cells])
                                                for p in more]
            self.asked_at = index - AGAIN
        k = int(np.argmin(fits))
        self.unfit = self.unfit + 1 if fits[k] > MISFIT else 0
        if self.unfit >= LOST:
            # Lost: the tilt found afresh from the floor, the butter where it is seen for it, and the velocity left
            # to follow what is seen.
            tilt = find_tilt(frame, self.covered, top)
            seen = read_frame(frame, tilt, share, paths[k][:2], top)
            path = (*paths[k][:4], *tilt, paths[k][6], self.game, [])
            self.unfit, self.free = 0, 4
            return self.respond(index, seen, path, False)
        seen = read_frame(frame, paths[k][4:6], share, paths[k][:2], top)
        return self.respond(index, seen, paths[k], fits[k] <= MISFIT)

    def _fit_cells(self, at: tuple[float, float]) -> tuple[np.ndarray, np.ndarray]:
        """Cells to tell tilts apart by: on the edges of the buttered floor as remembered, where a wrong tilt shows,
        clear of the butter, which may have buttered more, of its pat, which may hide them, and of the rim."""
        c = self.covered
        edge = np.zeros_like(c)
        edge[1:] |= c[1:] != c[:-1]
        edge[:-1] |= c[:-1] != c[1:]
        edge[:, 1:] |= c[:, 1:] != c[:, :-1]
        edge[:, :-1] |= c[:, :-1] != c[:, 1:]
        x, y = at
        keep = edge & ((CELL_X - CX) ** 2 + (CELL_Y - CY) ** 2 < FIT_RIM ** 2) & \
            ((CELL_X - x) ** 2 + (CELL_Y - y) ** 2 > FIT_CLEAR ** 2)
        js, is_ = np.nonzero(keep)
        if len(js) > FIT_CELLS:
            pick = np.linspace(0, len(js) - 1, FIT_CELLS).astype(int)
            js, is_ = js[pick], is_[pick]
        return js, is_

    def _held_paths(self, steps: int) -> list[tuple]:
        """Where the butter and the tilt would be `steps` frames on had each of the 9 ways to hold the arrows counted
        on all of them, as _paths gives them."""
        paths = []
        for keys, (ux, uy) in zip(COMBOS, COMBO_TILT):
            x, y, vx, vy, tx, ty = self.state
            hit = False
            for _ in range(steps):
                x, y, vx, vy, tx, ty, wall = advance(x, y, vx, vy, tx, ty, ux, uy)
                hit = hit or wall
            paths.append((x, y, vx, vy, tx, ty, hit, keys, []))
        return paths

    def respond(self, index: int, seen: Seen, path: tuple | None = None, fits: bool = True) -> Action | None:
        """The action for what is seen on frame `index`, and `path`, where the butter and the tilt are taken to be, if
        already settled. Should the frame not fit what is known, what it shows of the floor is not taken in."""
        if self.index is not None and index <= self.index:
            return None  # seen already
        if not seen.shown:
            return None  # the game is over
        first = self.index is None
        if first and seen.butter is None:
            return None
        before = self.state
        hit = self._follow(index, seen, path)
        # The cells out of sight keep what was last seen of them, and those the butter has just passed are buttered.
        visible = seen.visible if fits else np.zeros_like(seen.visible)
        if not first:
            x, y = self.state[:2]
            self.covered |= FLOOR & ~visible & coat_mask(before[0], before[1], x, y, COAT - 6)
        self.covered = np.where(visible, seen.buttered, self.covered)
        return self._press(self._decide(hit), index)

    def _paths(self, steps: int) -> list[tuple]:
        """Where the butter and the tilt may be `steps` frames on, for each way the actions sent and not yet known to
        have reached the game may have reached it: (x, y, vx, vy, tx, ty, whether it met the wall, the arrows the
        game then holds, the actions still to reach it). An action reaches it on a frame, or not yet, never before
        one sent earlier. On a frame one reaches it, the game counts its arrows and holds them; on a frame two reach
        it together, merged, it counts the arrows of either and holds those of both; on other frames it counts the
        arrows it holds. The likeliest first: each on the first frame it can."""
        sent, last = self.pending, min(steps, MAX_TRIES)
        frames = list(range(1, last + 1))
        if not sent:
            ways = [()]
        elif len(sent) == 1:
            ways = [(a,) for a in frames] + [(None,)]
        else:
            ways = [(a, b) for a in frames for b in frames if b >= a] + [(a, None) for a in frames] + [(None, None)]
        paths = []
        for way in ways:
            x, y, vx, vy, tx, ty = self.state
            game, hit = self.game, False
            for s in range(1, steps + 1):
                now = [keys for keys, at in zip(sent, way) if at == s]
                counted = game
                if now:
                    counted, game = frozenset().union(*now), frozenset.intersection(*now)
                x, y, vx, vy, tx, ty, wall = advance(x, y, vx, vy, tx, ty, *tilt_for(counted))
                hit = hit or wall
            paths.append((x, y, vx, vy, tx, ty, hit, game, [keys for keys, at in zip(sent, way) if at is None]))
        return paths

    def _follow(self, index: int, seen: Seen, path: tuple | None) -> bool:
        """Carry the butter's position and velocity and the pan's tilt forward by the physics to this frame, by `path`
        or the path that best matches where the butter is seen, and check them against it. Returns whether the
        butter met the wall."""
        if self.index is None:
            self.state = (*map(float, seen.butter), *self.state[2:])
            self.index = index
            return False
        steps = index - self.index
        self.index = index
        if path is None:
            path = min(self._paths(steps), key=lambda p: math.dist(onto_seen(p[0], p[1], seen), p[:2]))
        x, y, vx, vy, tx, ty, hit, self.game, self.pending = path
        # Brought to where it is seen, and the velocity takes some of the correction: a velocity off by e moves the
        # butter about e / 23 px a frame.
        nx, ny = onto_seen(x, y, seen)
        dvx, dvy = (nx - x) * 23 / steps, (ny - y) * 23 / steps
        scale = 1.0 if self.free else min(1.0, MAX_NUDGE / (math.hypot(dvx, dvy) or 1))
        self.free = max(0, self.free - 1)
        self.state = (nx, ny, vx + dvx * scale, vy + dvy * scale, tx, ty)
        return hit

    def _decide(self, hit: bool) -> frozenset[str]:
        """The arrows to hold, by the plan: once round the wall, the spiral, then the clean-up."""
        x, y = self.state[:2]
        angle = math.atan2(y - CY, x - CX)
        if self.angle is not None and self.swept is not None:
            self.swept += self.spin * wrap(angle - self.angle)
        self.angle = angle
        if self.phase == "rim":
            keys = self._rim(hit)
            if keys is not None:
                return keys
            self.phase, self.swept = "spiral", 0.0
        if self.phase == "spiral":
            goal = SPIRAL_FROM - PITCH * self.swept / (2 * math.pi)
            if goal >= SPIRAL_TO:
                return choose(self.state, lambda px, py: on_spiral(px, py, goal, self.spin))
            self.phase = "clean"
        return self._clean()

    def _rim(self, hit: bool) -> frozenset[str] | None:
        """Straight out to the wall, then along it, leaning into it, until it has gone round once: None after that."""
        x, y = self.state[:2]
        r = math.hypot(x - CX, y - CY)
        out = ((x - CX) / r, (y - CY) / r) if r > 1e-6 else (1.0, 0.0)
        if self.swept is None:
            if not hit and r < LIMIT - 0.5:
                return nearest(out)
            self.swept = 0.0  # at the wall
        if self.swept >= 2 * math.pi + RIM_OVERLAP:
            return None
        along = (-self.spin * out[1], self.spin * out[0])
        c, s = math.cos(RIM_LEAN), math.sin(RIM_LEAN)
        return nearest((along[0] * c + out[0] * s, along[1] * c + out[1] * s))

    def _clean(self) -> frozenset[str]:
        """To the bare cell nearest where the butter is heading, and on to the next once it is buttered."""
        x, y, vx, vy = self.state[:4]
        bare = FLOOR & ~self.covered
        if not bare.any():
            return frozenset()
        if self.target is None or not bare[self.target]:
            js, is_ = np.nonzero(bare)
            qx, qy = x + vx * LEAD, y + vy * LEAD
            k = int(np.argmin((CELL_X[js, is_] - qx) ** 2 + (CELL_Y[js, is_] - qy) ** 2))
            self.target = (int(js[k]), int(is_[k]))
        gx, gy = float(CELL_X[self.target]), float(CELL_Y[self.target])
        return choose(self.state, lambda px, py: toward(px, py, gx, gy))

    def _press(self, keys: frozenset[str], index: int) -> Action | None:
        """Ask for these arrows to be held, and all others not, when that changes, and again every AGAIN frames: each
        action says the whole of it, so that should two reach the game on the same frame, merged, the next sets it
        right."""
        if keys == self.held and index - self.asked_at < AGAIN:
            return None
        self.held, self.asked_at = keys, index
        self.pending.append(keys)
        if len(self.pending) > 2:  # long since sent: taken to have reached the game
            self.game = self.pending.pop(0)
        return Action(keys_down=set(keys), keys_up=set(ARROWS) - keys)


def play(url: str, verbose: bool = True, seed: int | None = None) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="butter-pan")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="butter-pan-oracle"), environment) as session:
        oracle = Oracle()
        seen = session.wait_for_frame(-1, timeout=60)
        while not session.done:
            # The frame and its number, read together: the oracle counts the frames between those it sees.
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
