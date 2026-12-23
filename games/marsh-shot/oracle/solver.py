"""Play Marsh Shot using the bird plumage in successive public RGB frames."""
import sys

import numpy as np
from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig


def duck_position(frame: np.ndarray, previous: np.ndarray) -> tuple[int, int] | None:
    """Find a moving patch of copper plumage in two public RGB observations."""
    stride = max(1, frame.shape[1] // 256)
    height = frame.shape[0] * 620 // 768
    current = frame[:height:stride, ::stride].astype(np.int16)
    prior = previous[:height:stride, ::stride].astype(np.int16)
    red, green, blue = current.transpose(2, 0, 1)
    changed = np.abs(current - prior).max(axis=2) > 35
    copper = (red > 145) & (red > green + 45) & (green > blue + 18)
    ys, xs = np.nonzero(changed & copper)
    if len(xs) < 5:
        return None
    # The densest local group is one bird even when two fly on opposite sides.
    block = max(4, frame.shape[1] // (32 * stride))
    columns = (current.shape[1]+block-1)//block
    ids = (ys//block)*columns + xs//block
    peak = int(np.bincount(ids).argmax())
    cluster = (abs(xs//block-peak%columns) <= 1) & (abs(ys//block-peak//columns) <= 1)
    return int(np.median(xs[cluster])*stride), int(np.median(ys[cluster])*stride)


class Oracle:
    def __init__(self):
        self.previous = None
        self.next_tap = 0

    def act(self, seen, frame):
        if frame is None:
            return None
        previous, self.previous = self.previous, frame
        if previous is None or seen < self.next_tap:
            return None
        point = duck_position(frame, previous)
        if point is not None:
            self.next_tap = seen + 6
            return Action(mouse=point, mouse_down={"left"}, mouse_up={"left"})
        return None


def play(url: str, seed: int | None = None, verbose: bool = True) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="marsh-shot")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="marsh-shot-oracle"), environment) as session:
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
