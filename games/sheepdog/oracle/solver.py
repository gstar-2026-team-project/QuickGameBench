"""A Sheepdog solver with no LLM: finds the sheep and the dog in the frames and herds the flock into the pen.

It finds the pen's corner by its straw, the free sheep by their wool colours and the dog by its coat, and works in
that corner's coordinates, with the pen at the top left. Each frame it sends the dog to one point:
- While the flock is gathered, behind its middle on the line away from the pen, so the flock runs toward the gate and
  the funnel's fences slide it in.
- While a sheep strays far from the others, behind that sheep on the line away from the flock's middle, so it runs
  back to them.
- While that point is round the far side of the flock, along a circle just out of the sheep's reach, so the dog goes
  round them rather than through them.
It works from the pixels of the wool, not single sheep: their middle, and the wool farthest from it, are all it needs.
It uses only what every solver gets: frames, and actions sent back.

Usage: uv run python games/sheepdog/oracle/solver.py [server-url]
"""

import math
import sys
from dataclasses import dataclass, field

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

# Layout and colours from games/sheepdog/sheepdog.js.
F, FIELD_X, FIELD_Y = 672, 48, 80
WOOL = [(0xE9, 0xE4, 0xD4), (0xF7, 0xF3, 0xE8), (0xBD, 0xB6, 0xA3)]
COAT = [(0x7A, 0x52, 0x36)]
STRAW = [(0x3E, 0x37, 0x26), (0x4B, 0x43, 0x30)]
SCARE = 160                     # a sheep runs from the dog within this
SHEEP_R = 14
GOAL = (60.0, 60.0)             # deep in the pen, in the pen's corner's coordinates
COLLECT, BEHIND, DRIVE, MARGIN, TURN, STEP = 50, 40, 50, 20, 0.6, 0.7


def mask(frame: np.ndarray, colours) -> np.ndarray:
    m = np.zeros(frame.shape[:2], bool)
    for c in colours:
        m |= (frame == c).all(axis=-1)
    return m


def find_corner(frame: np.ndarray) -> int:
    """The pen's corner: bit 0 set when it is on the right, bit 1 when at the bottom."""
    straw = mask(frame[FIELD_Y:FIELD_Y + F, FIELD_X:FIELD_X + F], STRAW)
    counts = [straw[:120, :120].sum(), straw[:120, -120:].sum(), straw[-120:, :120].sum(), straw[-120:, -120:].sum()]
    return int(np.argmax(counts))


@dataclass
class Oracle:
    """The decisions: given each frame as it arrives, and its number, the action to send, if any.

    It sees only frames and sends only actions, so the same decisions play in real time (play below)
    or as fast as a test can step the game.
    """

    corner: int | None = None
    one_sheep: float | None = None  # the wool pixels of one sheep, from the first frame
    last: tuple[float, float] | None = None

    def to_field(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        fx, fy = x - FIELD_X, y - FIELD_Y
        return (F - fx if self.corner & 1 else fx), (F - fy if self.corner & 2 else fy)

    def to_screen(self, u: float, v: float) -> tuple[int, int]:
        x = FIELD_X + (F - u if self.corner & 1 else u)
        y = FIELD_Y + (F - v if self.corner & 2 else v)
        return min(767, max(0, int(round(x)))), min(767, max(0, int(round(y))))

    def act(self, seen: int, frame: np.ndarray) -> Action | None:
        if self.corner is None:
            self.corner = find_corner(frame)
        wool = mask(frame, WOOL)
        wool[:FIELD_Y - 8] = False                       # the HUD
        ys, xs = np.nonzero(wool)
        if len(xs) == 0:
            return None
        if self.one_sheep is None:
            self.one_sheep = len(xs) / 8
        n = max(1, round(len(xs) / self.one_sheep))
        us, vs = self.to_field(xs.astype(float), ys.astype(float))
        c = (us.mean(), vs.mean())
        d = np.hypot(us - c[0], vs - c[1])
        i = int(np.argmax(d))
        # The farthest wool is a sheep's edge: that sheep's middle is a sheep's radius nearer the flock's middle.
        spread = max(0.0, d[i] - SHEEP_R)
        far = (c[0] + (us[i] - c[0]) * spread / d[i], c[1] + (vs[i] - c[1]) * spread / d[i]) if d[i] > 0 else c
        coat = mask(frame, COAT)
        cy, cx = np.nonzero(coat)
        dog = self.to_field(cx.mean(), cy.mean()) if len(cx) else c

        def unit(a, b):
            dist = math.hypot(a[0] - b[0], a[1] - b[1]) or 1.0
            return (a[0] - b[0]) / dist, (a[1] - b[1]) / dist

        if spread > COLLECT + 6 * math.sqrt(n):
            u = unit(far, c)
            target = (far[0] + u[0] * BEHIND, far[1] + u[1] * BEHIND)
        else:
            u = unit(c, GOAL)
            target = (c[0] + u[0] * (spread + DRIVE), c[1] + u[1] * (spread + DRIVE))
        ring = spread + SCARE + MARGIN
        a0 = math.atan2(dog[1] - c[1], dog[0] - c[0])
        a1 = math.atan2(target[1] - c[1], target[0] - c[0])
        da = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
        if abs(da) > TURN and math.hypot(dog[0] - c[0], dog[1] - c[1]) < ring + 40:
            a = a0 + math.copysign(min(abs(da), STEP), da)
            target = (c[0] + math.cos(a) * ring, c[1] + math.sin(a) * ring)
        target = (min(F, max(0.0, target[0])), min(F, max(0.0, target[1])))
        if self.last and math.hypot(target[0] - self.last[0], target[1] - self.last[1]) < 4:
            return None
        self.last = target
        return Action(mouse=self.to_screen(*target), mouse_down={"left"})


def play(url: str, seed: int | None = None, verbose: bool = True) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="sheepdog")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="sheepdog-oracle"), environment) as session:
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
