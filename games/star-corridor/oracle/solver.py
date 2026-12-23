"""Track bright target cores and lead their observed motion with the drag control."""
import sys

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig


class Oracle:
    def __init__(self):
        self.previous = []
        self.last_frame = 0
        self.aim = 384
        self.pointer = None

    def act(self, frame_index, frame):
        # Each target carries a small cream-colored core. Group its pixels by height.
        strip = frame[97:677]
        ys, xs = np.where(strip[:, :, 0] == 255)
        ok = (strip[ys, xs, 1] == 240) & (strip[ys, xs, 2] == 186)
        ys, xs = ys[ok] + 97, xs[ok]
        cores = []
        for group in np.split(np.arange(len(ys)), np.flatnonzero(np.diff(ys) > 5) + 1):
            if group.size >= 4:
                cores.append((float(np.median(xs[group])), float(np.median(ys[group]))))
        visible = [(x, y) for x, y in cores if x > 38]
        if visible:
            x, y = min(visible, key=lambda p: abs(p[1] - self.aim))
            vx = vy = 0
            if self.previous:
                px, py = min(self.previous, key=lambda p: (p[0]-x)**2 + (p[1]-y)**2)
                elapsed = max(1, frame_index - self.last_frame)
                if abs(px-x) + abs(py-y) < 55 * elapsed:
                    vx, vy = (x-px)/elapsed, (y-py)/elapsed
            flight = max(0, (x-65) / max(10, 29-vx))
            self.aim = int(np.clip(y + vy * flight, 114, 657))
        self.previous, self.last_frame = cores, frame_index
        pointer = (34, self.aim)
        if pointer == self.pointer:
            return None
        action = Action(mouse=pointer, mouse_down={"left"} if self.pointer is None else set())
        self.pointer = pointer
        return action


def play(url, seed=None, verbose=True):
    environment = EnvironmentConfig(game="star-corridor")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="star-corridor-oracle"), environment) as session:
        oracle = Oracle()
        seen = session.wait_for_frame(-1, timeout=60)
        while not session.done:
            action = oracle.act(seen, session.latest_frame())
            if action:
                session.act(action)
            seen = session.wait_for_frame(seen, timeout=5)
        if verbose:
            print(f"game over after {session.frame_index} frames")
        return session


if __name__ == "__main__":
    play(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000")
