"""Steer from visible fish colors and the catch meter in the rendered frame."""
import sys

import numpy as np


def target(frame):
    # Gaps in the HUD meter distinguish five, two and one remaining goal slots.
    stage = 0 if frame[692, 569, 0] < 32 else 1 if frame[692, 625, 0] < 32 else 2
    r, g, b = frame[128:620:3, ::3, :3].astype(np.int16).transpose(2, 0, 1)
    gold = (r > 205) & (g > 102) & (g < 210) & (b < 55)
    py, px = np.nonzero(gold)
    if not len(px):
        return None
    hx, hy = np.median(px), np.median(py)
    if stage == 0:
        # A minnow has a bright silver belly and turquoise back directly above it.
        back = (g > 139) & (g - r > 66) & (b < g + 4)
        belly = (r > 148) & (abs(r - g) < 54) & (abs(r - b) < 54)
        mask = belly & (np.roll(back, 1, axis=0) | np.roll(back, 2, axis=0))
        radius = 9
    elif stage == 1:
        mask = (b > 165) & (b - g > 90) & (b - r > 95) & (r > 65)
        radius = 15
    else:
        mask = (r > 92) & (r - g > 65) & (r - b > 28) & (b > g + 8)
        radius = 22
    # Reject isolated coral highlights. Fish markings cover several samples.
    neighbors = sum(np.roll(mask, shift, axis).astype(np.uint8)
                    for shift in (-1, 1) for axis in (0, 1))
    ys, xs = np.nonzero(mask & (neighbors >= (1 if stage == 0 else 2)))
    if not len(xs):
        return None
    closest = np.argmin((xs - hx) ** 2 + (ys - hy) ** 2)
    nearby = (xs - xs[closest]) ** 2 + (ys - ys[closest]) ** 2 <= radius ** 2
    return int(xs[nearby].mean() * 3), int(ys[nearby].mean() * 3 + 128)


class Oracle:
    def act(self, frame_index, frame):
        from framework import Action
        if frame is not None:
            point = target(frame)
            if point:
                return Action(mouse=point)
        return None


def play(url, seed=None):
    from framework.client import EnvironmentConfig, RemoteSession, SolverConfig
    config = EnvironmentConfig(game="tide-turn")
    if seed is not None:
        config["seed"] = seed
    with RemoteSession(url, SolverConfig(name="tide-turn-oracle"), config) as session:
        oracle = Oracle()
        seen = -1
        while not session.done:
            seen = session.wait_for_frame(seen, timeout=60)
            action = oracle.act(seen, session.latest_frame())
            if action:
                session.act(action)
        return session


if __name__ == "__main__":
    play(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000")
