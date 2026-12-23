"""A Juggle Desk solver with no LLM: steps the robot out from under crates and clicks the lamp with the least time left.

It reads, from each frame, the robot's lane and the lowest crate in each lane of the DODGE panel, and which lamps of
the LIGHTS panel are lit and how long their timer bars are. When the crate in the robot's lane comes close, it taps A
or D towards the nearest lane that stays clear long enough to reach, and in the same action it clicks the lit lamp with
the shortest timer. All it remembers is the lamps it clicked in the last half second, which it does not click again,
since in real time the frame it sees may not show its click yet, and a click on a dark lamp takes a lamp back.
It uses only what every solver gets: frames, and actions sent back.

Usage: uv run python games/juggle-desk/oracle/solver.py [server-url]
"""

import sys
from dataclasses import dataclass, field

import numpy as np

from framework import Action
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig

# Layout from games/juggle-desk/juggle-desk.js, in canvas pixels unless it says body pixels.
BODIES = [(12, 44), (392, 44)]   # the top-left corner of each panel's body: DODGE (left), LIGHTS (right)
LANE_X0, LANE_W, LANES = 34, 64, 5
ROBOT_ROWS = (616, 656)          # rows where only the robot is teal
CRATE_TOP_Y, GROUND_Y = 70, 660  # rows a crate can be seen in
HIT_LINE = 578                   # a crate's bottom, in body pixels, where it hits the robot
LAMP, LAMP_BAR = 128, 118
LAMPS = [(392 + 36 + 164 * (i % 2), 44 + 60 + 200 * (i // 2)) for i in range(6)]   # each lamp's top-left corner

# Colours, matched within a tolerance so that video frames read the same.
ROBOT, CRATE, CRATE_LID = (91, 224, 200), (200, 132, 58), (224, 160, 80)
TIMER_GREEN, TIMER_RED = (47, 208, 106), (255, 59, 59)

# Dodging: step aside once the crate overhead is this close, through lanes whose crates are further than this per lane.
DANGER, CLEARANCE = 60, 14
# A lamp clicked is not clicked again for this many frames.
CLICKED = 12


def near(pixels: np.ndarray, rgb: tuple[int, int, int], tolerance: int = 40) -> np.ndarray:
    """Which pixels are within `tolerance` of a colour on every channel."""
    return np.all(np.abs(pixels.astype(int) - np.array(rgb)) <= tolerance, axis=-1)


@dataclass
class Observation:
    lane: int | None = None                                  # the robot's lane
    crates: list[int | None] = field(default_factory=list)   # per lane, the lowest crate's bottom in body pixels
    lamps: list[int] = field(default_factory=list)           # per lamp, its timer bar's length in pixels, 0 when unlit


def observe(frame: np.ndarray) -> Observation:
    """Frame -> what the solver needs from both panels."""
    obs = Observation()

    # DODGE: the robot's teal near the ground, and the crate colours down the middle of each lane.
    rows = frame[ROBOT_ROWS[0]:ROBOT_ROWS[1], LANE_X0:LANE_X0 + LANES * LANE_W]
    robot = np.nonzero(near(rows, ROBOT, 30).any(axis=0))[0]
    if len(robot):
        obs.lane = int(np.clip(round((robot.mean() - 32) / LANE_W), 0, LANES - 1))
    for lane in range(LANES):
        column = frame[CRATE_TOP_Y:GROUND_Y, LANE_X0 + lane * LANE_W + 20]
        ys = np.nonzero(near(column, CRATE, 30) | near(column, CRATE_LID, 30))[0]
        # The crate's colour ends 4 pixels above its bottom.
        obs.crates.append(int(ys.max()) + CRATE_TOP_Y - BODIES[0][1] + 4 if len(ys) else None)

    # LIGHTS: a lamp is lit when its glass is amber or orange, and its timer bar shows how long is left.
    for x, y in LAMPS:
        glass = frame[y + 90, x + 40]
        if glass[0] > 200 and glass[2] < 120:
            bar = frame[y + LAMP + 9, x + 5:x + 5 + LAMP_BAR]
            obs.lamps.append(int((near(bar, TIMER_GREEN) | near(bar, TIMER_RED)).sum()) or LAMP_BAR)
        else:
            obs.lamps.append(0)
    return obs


@dataclass
class Oracle:
    """The decisions: given each frame as it arrives, and its number, the action to send, if any.

    It sees only frames and sends only actions, so the same decisions play in real time (play below)
    or as fast as a test can step the game. It keeps only the frame it last clicked each lamp.
    """

    clicked: dict[int, int] = field(default_factory=dict)   # lamp: the frame it was last clicked

    def act(self, seen: int, frame: np.ndarray) -> Action | None:
        """A tap of A or D to dodge, a click on a lamp, both or nothing."""
        obs = observe(frame)
        tap = []
        if obs.lane is not None:
            gap = [HIT_LINE - c if c is not None else 999 for c in obs.crates]   # pixels before each lane's crate hits
            if gap[obs.lane] <= DANGER:
                for dist in range(1, LANES):
                    moves = [d for d in (-1, 1) if 0 <= obs.lane + d * dist < LANES
                             and all(gap[obs.lane + d * i] > CLEARANCE * (i + 1) for i in range(1, dist + 1))]
                    if moves:
                        tap = ["a" if moves[0] < 0 else "d"]
                        break
        click = None
        lit = [(bar, i) for i, bar in enumerate(obs.lamps) if bar and seen - self.clicked.get(i, -CLICKED) >= CLICKED]
        if lit:
            i = min(lit)[1]
            self.clicked[i] = seen
            x, y = LAMPS[i]
            click = (x + LAMP // 2, y + LAMP // 2)
        if not tap and click is None:
            return None
        buttons = {"left"} if click else set()
        return Action(mouse=click, mouse_down=buttons, mouse_up=buttons, keys_down=set(tap), keys_up=set(tap))


def play(url: str, seed: int | None = None, verbose: bool = True) -> RemoteSession:
    """Play one game in real time; by default the server picks the seed."""
    environment = EnvironmentConfig(game="juggle-desk")
    if seed is not None:
        environment["seed"] = seed
    with RemoteSession(url, SolverConfig(name="juggle-desk-oracle"), environment) as session:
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
