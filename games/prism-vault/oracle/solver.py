"""Follow the visible target's health bar to its lane and fire from that lane."""

import sys

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig


class Oracle:
    def __init__(self):
        self.held = set()
        self.duck_until = -1

    def act(self, frame_index, frame):
        # Both kinds of target have a rectangular gold border around their HP.
        strip = frame[278:340, 220:550]
        border = np.all(strip == (239, 200, 135), axis=2)
        rows, columns = np.where(border)
        desired = set()
        if columns.size >= 200:
            center = (int(np.min(columns)) + int(np.max(columns))) / 2 + 220
            aim = 166 if center < 353 else 602 if center > 415 else 384
            # Observe the runner's floor shadow again on every frame. TCP can
            # deliver consecutive solver actions during a single game step.
            shadow = np.all(frame[606:617] == (59, 38, 46), axis=2)
            _, feet = np.where(shadow)
            if feet.size > 20:
                distance = aim - np.median(feet)
                if abs(distance) <= 12:
                    desired.add(" ")
                elif abs(distance) > 60:
                    desired.add("ArrowRight" if distance > 0 else "ArrowLeft")
        # A high beam stretches across the corridor. An incoming guard pulse
        # can pass behind the runner, so stay down briefly after it disappears.
        corridor = frame[392:525:2, 80:688:2]
        beam = np.count_nonzero(np.all(corridor == (255, 116, 162), axis=2))
        pulse = np.count_nonzero(np.all(corridor == (235, 118, 236), axis=2))
        if beam > 60 or pulse >= 4:
            self.duck_until = frame_index + 8
        if frame_index <= self.duck_until:
            desired.discard(" ")
            desired.add("ArrowDown")
        down, up = desired - self.held, self.held - desired
        self.held = desired
        if down or up:
            return Action(keys_down=down, keys_up=up)
        return None


def play(url, seed=None, verbose=True):
    environment = EnvironmentConfig(game="prism-vault")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="prism-vault-oracle"), environment) as session:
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
