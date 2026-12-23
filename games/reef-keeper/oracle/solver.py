"""Tap the warning badge's shark using only pixels from the game stream."""
import sys

import numpy as np
from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig


def find_shark(frame):
    """Read the coral warning above an approaching shark in the decoded image."""
    region = frame[72:635:2, ::2].astype(np.int16)
    r, g, b = region[:, :, 0], region[:, :, 1], region[:, :, 2]
    mask = (r > 205) & (g < 125) & (b > g + 20) & (b < 170)
    # Locate one badge at a time when sharks arrive on opposite sides.
    integral = np.pad(mask, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    counts = integral[12:,16:] - integral[:-12,16:] - integral[12:,:-16] + integral[:-12,:-16]
    y, x = np.unravel_index(counts.argmax(), counts.shape)
    if counts[y, x] < 45:
        return None
    return int(x+8)*2, int(y+6)*2 + 72 + 37


class Oracle:
    def __init__(self):
        self.last_scan = -3

    def act(self, seen, frame):
        if frame is None or seen - self.last_scan < 3:
            return None
        self.last_scan = seen
        point = find_shark(frame)
        if point is not None:
            return Action(mouse=point, mouse_down={"left"}, mouse_up={"left"})
        return None


def play(url: str, seed: int | None = None, verbose: bool = True) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="reef-keeper")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="reef-keeper-oracle"), environment) as session:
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
