"""Drive Summit Rush from the visible road, roadside chevrons, traffic and speedometer."""
import sys
from pathlib import Path
from dataclasses import dataclass, field

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

# The camera from games/summit-rush/view.js: the horizon row, the focal length in pixels, the camera's height
# over the road and the road's half width.
HORIZON, FOCAL, CAMERA_HEIGHT, SETBACK, ROAD = 293, 590, 2.65, 7.8, 5.4
ROWS = np.arange(345, 651, 9)   # from about 30 m ahead to just above the speed panel
SHOULDER = (0.28, 0.53)         # the grey shoulder, in metres outside the asphalt's edge (it runs 0.23 to 0.58)
KEYS = {"ArrowUp", "ArrowLeft", "ArrowRight"}
# A game server keeps the frame before a key press or release, unless it kept one in the last 6 frames
# (framework/recording.py), and each of this game's frames is about 550 KB as a PNG. So the oracle changes its keys
# no more often than it must: a trial's frames made its archive 104 MB when it changed them three times as often, too
# big for the Harbor Hub, which refused it 46 times.
COOLDOWN = 6


def classes(pixels: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Asphalt (dark slate) and shoulder (mid grey) masks, with room for video compression."""
    r, g, b = (pixels[..., i].astype(int) for i in range(3))
    asphalt = (r < 100) & (g < 110) & (b < 120) & (b >= r - 4)
    shoulder = (r >= 125) & (r <= 192) & (g >= 135) & (g <= 200) & (b >= 135) & (b <= 202) & (np.abs(g - b) < 25)
    return asphalt, shoulder


def road_edges(frame: np.ndarray) -> list[tuple[int, int | None, int | None]]:
    """Per row: the first asphalt pixel with the shoulder just left of it, and the last with the shoulder just right
    of it, or None where that edge is off the screen or hidden."""
    asphalt, shoulder = classes(frame[ROWS])
    out = []
    for y, a, s in zip(ROWS, asphalt, shoulder):
        k = (y - HORIZON) / CAMERA_HEIGHT   # pixels per metre on this row, with the car on the ground
        near, far = int(SHOULDER[0] * k), max(int(SHOULDER[0] * k) + 2, int(SHOULDER[1] * k))
        n = len(a)
        cs = np.concatenate([[0], np.cumsum(s)])
        run = np.zeros(n + 1, int)
        run[1:] = np.cumsum(a)
        three = np.zeros(n, bool)       # three asphalt pixels from here on
        three[:n - 2] = run[3:] - run[:-3] == 3
        p = np.arange(far, n)
        grey = (cs[p - near] - cs[p - far]) / (far - near) >= 0.6
        lefts = p[grey & three[p] & ~a[p - 1]]
        q = np.arange(2, n - far)
        grey = (cs[q + far + 1] - cs[q + near + 1]) / (far - near) >= 0.6
        ends = np.zeros(n, bool)        # three asphalt pixels up to here
        ends[2:] = three[:n - 2]
        rights = q[grey & ends[q] & ~a[q + 1]]
        out.append((int(y), int(lefts[-1]) if len(lefts) else None, int(rights[0]) if len(rights) else None))
    return out


def lateral(frame: np.ndarray) -> float | None:
    """The car's distance from the middle of the road in metres, positive to the right, or None if the road is not seen.

    Each edge found gives the road's middle on its row, in metres from the screen's centre at that row's depth.
    Fit the road relative to the player's depth. A linear term accommodates the camera holding
    its orientation as the track bends away. Locate the orange coupe in the same frame."""
    rows = road_edges(frame)
    points = []
    for y, left, right in rows:
        k = (y - HORIZON) / CAMERA_HEIGHT
        middles = ([left + ROAD * k] if left is not None else []) + ([right + 1 - ROAD * k] if right is not None else [])
        points += [(FOCAL / k, (middle - 384) / k) for middle in middles]
    if len(points) < 4:
        return None
    depth, middle = np.array(points).T
    depth -= SETBACK
    terms = np.stack([np.ones_like(depth), depth, depth ** 2, depth ** 3], 1)
    keep = np.ones(len(depth), bool)
    for _ in range(3):  # drop rows that disagree, such as an edge seen beside a gate post
        fit, *_ = np.linalg.lstsq(terms[keep], middle[keep], rcond=None)
        miss = np.abs(terms @ fit - middle)
        keep = miss < max(0.15, 3 * float(np.median(miss[keep])))
        if keep.sum() < 4:
            return None
    r, g, b = frame[427:525, 180:588:2].astype(int).transpose(2,0,1)
    paint = (r > 110) & (r > 2.2*g) & (g > 1.35*b)
    columns = np.flatnonzero(paint.sum(axis=0) >= 6)
    if len(columns) < 8:
        return None
    car_x = 180 + columns[0] + columns[-1]
    return float((car_x-384)*SETBACK/FOCAL - fit[0])


# Templates are the ten visible dial digits, sampled from the game's bitmap font.
with np.load(Path(__file__).with_name("speed-digits.npz")) as atlas:
    DIGITS = {int(key): atlas[key] for key in atlas}


def dashboard_speed(frame):
    mask = frame[654:718, 599:710, 0] > 135
    offset = value = 0
    for _ in range(3):
        choices = []
        for digit, glyph in DIGITS.items():
            width = glyph.shape[1]
            region = mask[:glyph.shape[0], offset:offset+width]
            choices.append((np.count_nonzero(region != glyph) / glyph.size, digit, width))
        error, digit, width = min(choices)
        if error > 0.14:
            break
        value = value * 10 + digit
        offset += width + 1
        if not mask[:, offset:offset+15].any():
            break
    return value / 3.6


# Shaded blue bodywork distinguishes the traffic cars from trees and markings.
TRAFFIC_PAINT = np.zeros((256,256,256), dtype=bool)
for base in ((22,67,97),(51,107,134),(119,169,188)):
    for band in np.linspace(0,1,64):
        shine = max(0, 1 - abs(band - .28)*5.5)
        channels = np.array(base)*(.67+.33*(1-band)+.23*shine) + np.array([26,37,43])*shine + 4*(1-band)
        TRAFFIC_PAINT[tuple(np.minimum(255,np.floor(channels+.5)).astype(int))] = True


def traffic_lane(frame):
    """Identify a nearby blue car and locate it between the road edges."""
    pixels = frame[315:465:2, ::2]
    r, g, b = pixels.transpose(2,0,1)
    mask = TRAFFIC_PAINT[r,g,b]
    rows = np.flatnonzero(mask.sum(axis=1) >= 2)
    if not len(rows):
        return None
    last = rows[-1]
    y = 315 + 2 * last
    car_x = float(np.median(np.nonzero(mask[max(0,last-2):last+1])[1]) * 2)
    # The coloured bodywork sits a little above the road.
    road_y = round(HORIZON + (y - HORIZON) * 1.20)
    row = frame[road_y]
    curb = ((row[:,0] == 213) & (row[:,1] == 107)) | ((row[:,0] == 224) & (row[:,1] == 232))
    edges = np.flatnonzero(curb)
    if len(edges) < 2 or edges[-1] - edges[0] < 3*(road_y-HORIZON):
        return None
    scale = (edges[-1] - edges[0]) / 11
    return (car_x - (edges[0]+edges[-1])/2) / scale


@dataclass
class Oracle:
    held: set = field(default_factory=set)
    warning_at: float | None = None
    last_sign: float = -100
    pass_until: float = -1
    kept: int = -COOLDOWN   # the last frame the game server kept, by its rule, for one of these actions

    def act(self, seen, frame):
        # Read the progress bar and look for the nearby yellow roadside boards below the horizon.
        progress = np.count_nonzero(frame[737,241:532,1] > 205) * 2340 / 291
        sign = np.count_nonzero(np.all(frame[306] == [255,207,104], axis=1)) >= 6
        if sign:
            self.last_sign = progress
            if self.warning_at is None:
                self.warning_at = progress
        elif progress - self.last_sign > 72:
            self.warning_at = None
        braking = self.warning_at is not None and progress - self.warning_at >= 64
        want = set()
        # Gas off above 37 m/s and on again below 30: the hairpins take about 34, and a wide band changes the gas
        # about every 8 frames there rather than every 2.
        target = 37.0 if "ArrowUp" in self.held else 30.0
        if not braking or dashboard_speed(frame) < target:
            want.add("ArrowUp")
        lane = traffic_lane(frame)
        if lane is not None and abs(lane) < 1.55:
            self.pass_until = progress + 20
        elif lane is not None and lane > 1.8:
            self.pass_until = -1
        aim = 2.65 if progress <= self.pass_until else 0
        x = lateral(frame)
        if x is not None:
            if x < aim - 0.8:       # within 0.8 m of its aim the car keeps going, with 4.8 m of asphalt either side
                want.add("ArrowRight")
            elif x > aim + 0.8:
                want.add("ArrowLeft")
        down, up = want - self.held, self.held - want
        # Real-time frames can coalesce a release and a press. Send the whole key state again 3 frames after each frame
        # the server keeps, when it keeps no other, so that a lost edge cannot leave the car parked.
        if not (down or up) and seen - self.kept == 3:
            down, up = want, KEYS - want
        if (down or up) and seen - self.kept >= COOLDOWN:
            self.kept = seen
        self.held = want
        return Action(keys_down=down, keys_up=up) if down or up else None


def play(url: str, seed: int | None = None, verbose: bool = True) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="summit-rush")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="summit-rush-oracle"), environment) as session:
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
