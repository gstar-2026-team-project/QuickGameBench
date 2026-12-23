"""Watch for an envelope crossing the basket's firing line."""

import sys

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig


class Oracle:
    def __init__(self):
        self.background = None
        self.rock_background = None
        self.previous = []
        self.next_shot = 0

    def act(self, frame_index, frame):
        # Track the actual stones near the rail and estimate where they will cross.
        distance = np.abs(frame[140:645, 712].astype(int) - (255, 225, 146)).max(axis=1)
        # The five-row sight stays together even when video compression shifts its color.
        basket = 142 + int(np.argmin(np.convolve(distance, np.ones(5), mode="valid")))
        band = frame[88:655:2, 558:680:2].astype(np.int16)
        if self.rock_background is None:
            self.rock_background = band.copy()
        red, green, blue = band.transpose(2, 0, 1)
        glint = (red > 98) & (red < 180) & (green > 192) & (blue > 215) & (blue - red > 60)
        moving_glint = glint & (np.abs(band - self.rock_background).max(axis=2) > 35)
        rock_rows, rock_cols = np.nonzero(moving_glint)
        rocks = []
        impacts = []
        for column in np.unique(rock_cols):
            if column - 1 in rock_cols:
                continue
            near = (rock_cols >= column) & (rock_cols <= column + 3)
            x = 561 + 2 * column
            y = 92 + 2 * float(np.median(rock_rows[near]))
            rocks.append((x, y))
            matches = [(px, py) for px, py in self.previous if 3 <= x - px <= 25]
            if matches and x >= 578:
                px, py = min(matches, key=lambda p: abs(p[1] - y))
                impacts.append(y + (y - py) * (680 - x) / (x - px))
        self.previous = rocks
        # Find the foremost descending envelope and lead it by arrow flight time.
        strip = frame[88:665:3, 120:555:3].astype(np.int16)
        if self.background is None:
            self.background = strip.copy()
        r, g, b = strip.transpose(2, 0, 1)
        envelope = ((g > r + 40) & (b > r + 20)) | ((r > g + 75) & (r > b + 85))
        moving = np.max(np.abs(strip - self.background), axis=2) > 45
        targets = []
        for left, right in ((0, 42), (42, 82), (110, strip.shape[1])):
            ys, xs = np.nonzero((envelope & moving)[:, left:right])
            if len(xs) < 18:
                continue
            x = 120 + 3 * (left + np.median(xs))
            y = 88 + 3 * np.median(ys)
            flight = max(1, int(np.ceil((660 - 51 - x) / 30)))
            targets.append((y, flight))
        aim = 250
        fire = False
        if targets:
            y, flight = max(targets)
            aim = y + 3.3 * flight
            fire = abs(aim - basket) <= 16
        if any(abs(hit - basket) <= 42 for hit in impacts):
            aim = basket + (55 if basket < 390 else -55)
        taps = set()
        if abs(aim - basket) > 7:
            taps.add("ArrowDown" if aim > basket else "ArrowUp")
        if fire and frame_index >= self.next_shot:
            taps.add(" ")
            self.next_shot = frame_index + flight + 3
        return Action(keys_down=taps, keys_up=taps) if taps else None


def play(url, seed=None, verbose=True):
    environment = EnvironmentConfig(game="balloon-guard")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="balloon-guard-oracle"), environment) as session:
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
