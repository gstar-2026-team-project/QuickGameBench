"""Tests of the Butter Pan oracle's own logic, in pure Python: the physics, choosing the arrows, whole games against a
stand-in for the game, and reading the frame, drawn the way the game draws."""

import importlib.util
import math
import random
from pathlib import Path

import numpy as np
import pytest

from framework import Action

# Loaded under its own name, since other games' oracles are also solver.py.
_spec = importlib.util.spec_from_file_location("butter_pan_oracle", Path(__file__).resolve().parent / "solver.py")
oracle = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oracle)

CX, CY, R, GX, GY = 384, 404, 256, 128, 148
FLOOR = oracle.FLOOR
STARTS = {5: (399, 426), 0: (362, 375), 1: (386, 443), 2: (403, 390)}  # where the butter starts, by seed


def js_round(v: float) -> int:
    return math.floor(v + 0.5)


# ---------- the physics ----------

def test_the_physics_is_the_games():
    # Seed 5's start, then ArrowRight held for 16 frames, then ArrowUp for 2, as the game in a browser played them.
    state = (399.0, 426.0, 0.0, 0.0, 0.0, 0.0)
    for frame in range(1, 19):
        *state, hit = oracle.advance(*state, *((1.0, 0.0) if frame <= 16 else (0.0, -1.0)))
        assert hit == (frame >= 16), frame  # the game reached its wall_reached milestone on frame 16
        if frame == 10:
            assert state == pytest.approx([508.9819621248263, 426, 496.16639151725093, 0, 0.9970717003051818, 0],
                                          abs=1e-9)
        if frame == 16:
            assert state == pytest.approx([636.1786116825767, 424.3702677902914, 3.4063170865860073, -55.75799327232522,
                                           0.9999115730113401, 0], abs=1e-9)
    assert state == pytest.approx([636.7092919421736, 416.1249233434797, 6.484223596996844, -140.6054065488788,
                                   0.311375687465248, -0.6885967760854023], abs=1e-9)


def test_the_floor_has_the_games_cells():
    assert oracle.FLOOR_CELLS == 12892
    # The butter coats the spot it starts on: 493 cells at seed 5's start.
    assert int((FLOOR & oracle.coat_mask(399, 426, 399, 426)).sum()) == 493


# ---------- choosing the arrows ----------

def test_holds_the_arrows_that_bring_the_velocity_closest_to_the_one_wanted():
    at_rest = (CX, CY, 0.0, 0.0, 0.0, 0.0)
    assert oracle.choose(at_rest, lambda x, y: (800, 0)) == {"ArrowRight"}
    assert oracle.choose(at_rest, lambda x, y: (-500, -500)) == {"ArrowLeft", "ArrowUp"}
    assert oracle.choose(at_rest, lambda x, y: (0, 0)) == set()
    sliding_right = (CX, CY, 600.0, 0.0, 1.0, 0.0)
    assert oracle.choose(sliding_right, lambda x, y: (0, 0)) == {"ArrowLeft"}
    assert oracle.nearest((1.0, 0.2)) == {"ArrowRight"}
    assert oracle.nearest((-0.7, 0.8)) == {"ArrowLeft", "ArrowDown"}


def test_wants_to_go_round_the_spiral_and_to_the_bare_floor():
    vx, vy = oracle.on_spiral(CX + 100, CY, 100, 1)
    assert vx == pytest.approx(0) and vy > 0  # on it: straight round, the way the angle grows
    vx, vy = oracle.on_spiral(CX + 150, CY, 100, -1)
    assert vx < 0 and vy < 0  # outside it: round the other way, and in
    vx, vy = oracle.toward(CX, CY, CX, CY - 300)
    assert vx == pytest.approx(0) and vy == pytest.approx(-oracle.CHASE_TOP)


def test_asks_for_the_whole_of_the_arrows_held_when_they_change_and_every_so_often():
    player = oracle.Oracle()
    everything = {"ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"}
    assert player._press(frozenset(), 0) is None
    assert player._press(frozenset({"ArrowRight", "ArrowDown"}), 1) == \
        Action(keys_down={"ArrowRight", "ArrowDown"}, keys_up={"ArrowLeft", "ArrowUp"})
    down = Action(keys_down={"ArrowDown"}, keys_up=everything - {"ArrowDown"})
    assert player._press(frozenset({"ArrowDown"}), 2) == down
    assert player._press(frozenset({"ArrowDown"}), 3) is None
    # Asked for again, should two actions have reached the game together, merged.
    assert player._press(frozenset({"ArrowDown"}), 2 + oracle.AGAIN) == down
    # Each is on its way until a frame shows it has reached the game; of three, the first is taken to have.
    assert player.game == {"ArrowRight", "ArrowDown"} and player.pending == [{"ArrowDown"}, {"ArrowDown"}]


def test_follows_the_tilt_whichever_frame_its_arrows_reach_the_game_on():
    # Two actions on their way, over two frames: each may reach the game on either, or not yet, never before the one
    # sent before it, and two together merge, so the game counts the arrows of either and holds those of both.
    player = oracle.Oracle()
    player.index, player.state, player.game = 0, (CX, CY, 0.0, 0.0, 0.0, 0.0), frozenset()
    right, up = frozenset({"ArrowRight"}), frozenset({"ArrowUp"})
    player.pending = [right, up]
    f, d = oracle.TILT_F, 1 / math.sqrt(2)
    expected = [
        ((d * f * (1 - f), -d * f * (1 - f)), frozenset(), []),  # both on the first frame
        ((f * (1 - f), -f), up, []),                              # one on each
        ((d * f, -d * f), frozenset(), []),                       # both on the second
        ((f * (2 - f), 0.0), right, [up]),                        # the first on the first, the second not yet
        ((f, 0.0), right, [up]),                                  # the first on the second, the second not yet
        ((0.0, 0.0), frozenset(), [right, up]),                   # neither yet
    ]
    paths = player._paths(2)
    assert [(p[4:6], p[7], p[8]) for p in paths] == [(pytest.approx(t, abs=1e-12), g, w) for t, g, w in expected]


def test_takes_the_butter_to_where_it_is_seen():
    seen = oracle.Seen(True, FLOOR, FLOOR, butter=(500.0, 300.0), slack=0.5)
    assert oracle.onto_seen(500.2, 299.6, seen) == (500.2, 299.6)
    assert oracle.onto_seen(503.0, 290.0, seen) == (500.5, 299.5)
    seen = oracle.Seen(True, FLOOR, FLOOR, ray=(1.0, 0.0), beyond=200)
    assert oracle.onto_seen(CX + 150, CY + 5, seen) == (CX + 200, CY + 1)  # out to where it can be, onto the line
    assert oracle.onto_seen(CX + 240, CY - 0.5, seen) == (CX + 240, CY - 0.5)


# ---------- whole games, against a stand-in for the game ----------

class StandIn:
    """The game as far as the oracle's decisions go: its physics, its buttering, and what it shows, as a Seen."""

    def __init__(self, start: tuple[int, int]):
        self.x, self.y = float(start[0]), float(start[1])
        self.vx = self.vy = self.tx = self.ty = 0.0
        self.held: set[str] = set()
        self.lit: set[str] = set()
        self.frame = 0
        self.wall: int | None = None  # the frame it first met the wall
        self.covered = FLOOR & oracle.coat_mask(self.x, self.y, self.x, self.y)

    @property
    def share(self) -> float:
        return float(self.covered.sum()) / oracle.FLOOR_CELLS

    @property
    def done(self) -> bool:
        return self.share >= 1 or self.frame >= 960  # 40 s

    def step(self, action: Action) -> np.ndarray:
        """Returns the cells it newly butters."""
        down = set(action.keys_down) & set(oracle.ARROWS)
        self.held = (self.held | down) - set(action.keys_up)
        self.lit = self.held | down
        x, y = self.x, self.y
        self.x, self.y, self.vx, self.vy, self.tx, self.ty, hit = oracle.advance(
            self.x, self.y, self.vx, self.vy, self.tx, self.ty, *oracle.tilt_for(self.lit))
        self.frame += 1
        if hit and self.wall is None:
            self.wall = self.frame
        new = FLOOR & ~self.covered & oracle.coat_mask(x, y, self.x, self.y)
        self.covered |= new
        return new

    def see(self, slack: float = 0.5, blur: random.Random | None = None,
            blind_from: float | None = None) -> "oracle.Seen":
        """What the oracle sees: the butter to the nearest pixel, or, with `blur`, anywhere within `slack` of it,
        or, from `blind_from` px out from the centre, only its direction."""
        seen = oracle.Seen(self.share < 1, self.covered.copy(), FLOOR)
        r = math.hypot(self.x - CX, self.y - CY)
        if blind_from is not None and r > blind_from:
            seen.ray, seen.beyond = ((self.x - CX) / r, (self.y - CY) / r), blind_from
        elif blur is not None:
            seen.butter = (self.x + blur.uniform(-slack, slack), self.y + blur.uniform(-slack, slack))
            seen.slack = slack
        else:
            seen.butter = (float(js_round(self.x)), float(js_round(self.y)))
        return seen


def play_stand_in(start, missed=(), late=(), drawn: bool = False, **seeing) -> StandIn:
    """A whole game against the stand-in, from what it shows or, `drawn`, from its frames. The oracle never sees the
    frames numbered in `missed`, and its actions on those in `late` reach the game a frame late, merged with the
    next."""
    game, player, pending = (DrawnStandIn if drawn else StandIn)(start), oracle.Oracle(), []
    while not game.done:
        if game.frame not in missed:
            action = player.act(game.frame, game.draw()) if drawn else player.respond(game.frame, game.see(**seeing))
            if action is not None:
                pending.append((game.frame + (2 if game.frame in late else 1), action))
        now = Action()
        for at, action in pending:
            if at == game.frame + 1:
                now = now.merge(action)
        pending = [(at, action) for at, action in pending if at > game.frame + 1]
        game.step(now)
    return game


@pytest.mark.parametrize("seed", sorted(STARTS))
def test_butters_the_whole_pan(seed):
    game = play_stand_in(STARTS[seed])
    assert game.share == 1 and game.frame <= 300 and game.wall is not None


def test_butters_the_whole_pan_when_it_misses_frames_and_its_arrows_arrive_late():
    game = play_stand_in(STARTS[5], missed=set(range(5, 960, 3)) | set(range(100, 110)), late=set(range(7, 960, 4)))
    assert game.share == 1 and game.frame <= 400


def test_butters_the_whole_pan_when_it_sees_the_butter_less_well():
    game = play_stand_in(STARTS[0], slack=2.0, blur=random.Random(1))
    assert game.share == 1 and game.frame <= 400
    game = play_stand_in(STARTS[1], blind_from=200)  # near the wall only its direction
    assert game.share == 1 and game.frame <= 400


# ---------- reading the frame, as the game draws it ----------

# Colours from games/butter-pan/butter-pan.js: bare and buttered steel, and the same under the hint's glow, the pool
# over buttered steel, the pat's top and sides, the gauge's dot and ground, the keys, the wall and the end card.
BARE, BUTTER, BARE_GLOW, BUTTER_GLOW = (76, 80, 88), (181, 143, 64), (65, 204, 213), (91, 219, 207)
POOL, TOP, SIDE, WALL = (144, 98, 24), (255, 218, 112), (196, 135, 36), (52, 55, 61)
HUD, CARD_EDGE = (33, 23, 15), (240, 178, 50)
TILTS = [(0.0, 0.0), (0.6385372451246226, 0.6385372451246226), (-0.576617031910172, -0.576617031910172), (0.9, -0.3)]


def test_projects_as_the_game_draws():
    # Points of the floor, and up from it, and back, as the game's project() and unproject() gave them in a browser.
    for tilt, points, back in [
        (TILTS[1], [(538, 494, 0, 534.662478538738, 474.52478593686067),
                    (200, 300, 10, 206.0583098563242, 265.65392533379526),
                    (600, 500, 30, 601.5306666972242, 472.18311770024565)], (94.21982099694111, 684.2889817862524)),
        (TILTS[2], [(538, 494, 0, 535.2673047953873, 415.1298398203718),
                    (200, 300, 10, 201.3895472611405, 332.71160384648897),
                    (600, 500, 30, 590.5406553084698, 387.2952483703976)], (95.37847627380131, 684.4386193708713))]:
        v = oracle.view_for(tilt)
        for x, y, h, sx, sy in points:
            assert oracle.to_screen(v, x, y, h) == pytest.approx((sx, sy), abs=1e-9)
            assert oracle.to_floor(v, sx, sy, h) == pytest.approx((x, y), abs=1e-9)
        assert oracle.to_floor(v, 100.5, 600.5) == pytest.approx(back, abs=1e-9)


def draw(covered: np.ndarray, tilt: tuple[float, float], butter: tuple[float, float] | None, share: float,
         glow: np.ndarray | None = None, ended: bool = False) -> np.ndarray:
    """A frame as the game draws it, in plain colours: the floor in 3D, each cell bare or buttered, or with the hint's
    glow on the cells in `glow`, the wall round it, the pool and the pat, and the bar along the top, and the card the
    game ends on if it has."""
    v = oracle.view_for(tilt)
    frame = np.full((768, 768, 3), 15, np.uint8)
    frame[:59] = HUD
    top, left = 59, 80
    sx = np.arange(left, 690, dtype=np.float32) + 0.5
    sy = np.arange(top, 700, dtype=np.float32)[:, None] + 0.5
    u = (sx - OX_) * np.float32(v.iA)  # the floor's x, less the centre's, depends on the column alone
    dv = (sy - OY_) * np.float32(v.iCv) + np.float32(v.kB) * (sx - OX_)
    x, y = np.broadcast_to(u + CX, dv.shape), dv + CY
    r2, ut, vt = u * u + dv * dv, u + np.float32(v.dU * 24.25), dv + np.float32(v.dV * 24.25)
    floor = (r2 < R * R) & (ut * ut + vt * vt < np.float32(281.6 ** 2))
    # Each pixel as one of a palette: the cells' colours, then the wall's, then the stove's.
    palette = np.concatenate([np.where(covered[..., None], BUTTER, BARE).reshape(-1, 3), [WALL, (15, 15, 15)]])
    palette = palette.astype(np.uint8)
    if glow is not None:
        palette[:-2][glow.ravel()] = np.where(covered[glow][:, None], BUTTER_GLOW, BARE_GLOW)
    k = np.clip((dv + R) // 4, 0, 127).astype(np.int32) * 128 + np.clip((u + R) // 4, 0, 127).astype(np.int32)
    k = np.where(floor, k, np.where(r2 < 290 ** 2, 128 * 128, 128 * 128 + 1))
    region = frame[top:700, left:690]
    region[:] = palette[k]
    w, d, h, pool_r, most = oracle.butter_look(share)
    if butter is not None:
        bx, by = butter
        sx0, sy0 = oracle.to_screen(v, bx, by)
        r = int(pool_r) + 4
        box = (slice(int(sy0) - r - top, int(sy0) + r - top), slice(int(sx0) - r - left, int(sx0) + r - left))
        pool = floor[box] & ((x[box] - bx) ** 2 + (y[box] - by) ** 2 <= pool_r ** 2)
        region[box][pool] = np.round(0.9 * np.array(POOL) + 0.1 * region[box][pool])
    if butter is not None and share < 1:
        # The pat, pulled in from the wall to `most`: its box's outline in its side's colour, and its top on that.
        dist = math.hypot(bx - CX, by - CY)
        cx, cy = (CX + (bx - CX) * most / dist, CY + (by - CY) * most / dist) if dist > most else (bx, by)
        hull = oracle.pat_hull(v, (cx, cy), w, d, h)
        px, py = oracle.to_screen(v, cx, cy)
        box = (slice(int(py) - 60 - top, int(py) + 60 - top), slice(int(px) - 60 - left, int(px) + 60 - left))
        bsx, bsy = np.broadcast_to(sx, x.shape)[box], np.broadcast_to(sy, x.shape)[box]
        region[box][oracle.inside(hull, bsx, bsy)] = SIDE
        tx, ty = oracle.to_floor(v, bsx, bsy, h)
        region[box][(np.abs(tx - cx) <= w / 2) & (np.abs(ty - cy) <= d / 2)] = TOP
    if ended:
        frame[OY_ - 70:OY_ + 70, CX - 230:CX + 230] = CARD_EDGE
        frame[OY_ - 66:OY_ + 66, CX - 226:CX + 226] = (31, 22, 16)
    return frame


OX_, OY_ = 384, 380  # where the floor's centre is drawn


def blocks(seed: int = 0) -> np.ndarray:
    """A floor buttered in blocks of 6 x 6 cells, about half of them."""
    rng = np.random.default_rng(seed)
    return FLOOR & np.repeat(np.repeat(rng.random((22, 22)) < 0.5, 6, axis=0), 6, axis=1)[:128, :128]


def test_reads_which_cells_are_buttered_at_any_tilt():
    covered = blocks()
    # A cell at the rim is read just inside it, which in these blocks may be in the cell next to it; in the game the
    # film of butter runs smoothly between the cells' centres. So the rim's cells are checked where those round them
    # are the same.
    padded = np.pad(covered, 1, mode="edge")
    same = np.all([padded[1 + dj:129 + dj, 1 + di:129 + di] == covered for dj in (-1, 0, 1) for di in (-1, 0, 1)],
                  axis=0)
    agree = same | (np.hypot(oracle.CELL_X - CX, oracle.CELL_Y - CY) <= oracle.RIM_SAMPLE)
    for tilt in TILTS:
        seen = oracle.read_frame(draw(covered, tilt, None, 0.5), tilt, 0.5)
        check = seen.visible & agree
        assert seen.buttered[check].tolist() == covered[check].tolist()
        assert seen.visible.sum() > 0.9 * oracle.FLOOR_CELLS
        hidden = FLOOR & ~seen.visible
        if tilt[1] < 0:  # the near side up: the near rim hides some of the near floor, and only that
            assert hidden[100:].any() and not hidden[:64].any()
        else:
            assert not hidden.any()


def test_reads_the_bare_cells_under_the_hint():
    covered = FLOOR.copy()
    covered[40:42, 30:32] = False
    glow = np.zeros_like(FLOOR)
    glow[37:45, 27:35] = True  # the glow round the bare cells, over the buttered ones next to them too
    seen = oracle.read_frame(draw(covered, TILTS[0], None, 0.995, glow), TILTS[0], 0.995)
    bare = seen.visible & ~seen.buttered
    assert bare[40:42, 30:32].all() and not (bare & ~glow).any()


def test_reads_where_the_butter_is_from_its_pat():
    covered = blocks(1)
    for tilt in TILTS:
        for butter, share in [((399.0, 426.0), 0.04), ((300.4, 512.6), 0.5), ((500.5, 300.3), 0.9)]:
            seen = oracle.read_frame(draw(covered, tilt, butter, share), tilt, share)
            assert seen.shown and seen.butter == pytest.approx(butter, abs=1.0) and seen.slack == 1.0, (tilt, butter)


def test_reads_where_the_butter_is_from_its_pool_where_the_pat_is_pulled_in_from_the_wall():
    covered = blocks(2)
    for tilt in TILTS[:3]:
        for angle in range(10, 360, 40):
            for r, share in [(240.0, 0.3), (253.0, 0.6)]:
                butter = (CX + r * math.cos(math.radians(angle)), CY + r * math.sin(math.radians(angle)))
                seen = oracle.read_frame(draw(covered, tilt, butter, share), tilt, share)
                if seen.butter is None:  # the pool hidden by the near rim: then the direction at least
                    assert seen.ray == pytest.approx(((butter[0] - CX) / r, (butter[1] - CY) / r), abs=0.02)
                    continue
                assert seen.butter == pytest.approx(butter, abs=seen.slack), (tilt, angle, r, share)


def test_finds_the_butter_by_its_pool_once_the_pat_is_too_small_to_see():
    covered = FLOOR.copy()
    covered[10, 60] = False
    butter = (330.0, 420.0)
    frame = draw(covered, TILTS[1], butter, 0.9999)
    assert oracle.pat_top(frame) is None
    seen = oracle.read_frame(frame, TILTS[1], 0.9999, guess=(334.0, 417.0))
    assert seen.shown and seen.butter == pytest.approx(butter, abs=seen.slack)


def test_sees_the_card_the_game_ends_on():
    assert oracle.read_frame(draw(FLOOR, TILTS[1], (CX, CY), 0.5), TILTS[1], 0.5).shown
    assert not oracle.read_frame(draw(FLOOR, TILTS[0], None, 1.0, ended=True), TILTS[0], 1.0).shown


def test_tells_the_tilt_a_frame_is_drawn_for_by_how_well_it_fits():
    covered, butter = blocks(3), (420.0, 380.0)
    top = None
    for tilt in TILTS[1:]:
        frame = draw(covered, tilt, butter, 0.5)
        top = oracle.pat_top(frame)
        cells = np.nonzero(FLOOR & ((oracle.CELL_X - butter[0]) ** 2 + (oracle.CELL_Y - butter[1]) ** 2 > 100 ** 2))
        right = oracle.misfit(frame, tilt, butter, 0.5, top, cells, covered[cells])
        for off in ((0.2, 0.0), (0.0, -0.2), (0.44, 0.44)):
            wrong = oracle.misfit(frame, (tilt[0] + off[0], tilt[1] + off[1]), butter, 0.5, top, cells, covered[cells])
            assert wrong > right + 20, (tilt, off)
        assert oracle.find_tilt(frame, covered, top) == pytest.approx(tilt, abs=0.05)


class DrawnStandIn(StandIn):
    """The stand-in, drawn: the floor in 3D, the butter and the bar along the top, in plain colours."""

    def draw(self) -> np.ndarray:
        return draw(self.covered, (self.tx, self.ty), (self.x, self.y), self.share)


def test_butters_the_whole_pan_from_the_frames_alone():
    game = play_stand_in(STARTS[5], drawn=True)
    assert game.share == 1 and game.frame <= 300


def test_butters_the_whole_pan_from_the_frames_alone_when_it_misses_frames_and_its_arrows_arrive_late():
    game = play_stand_in(STARTS[0], missed=set(range(5, 960, 4)), late=set(range(7, 960, 5)), drawn=True)
    assert game.share == 1 and game.frame <= 360
