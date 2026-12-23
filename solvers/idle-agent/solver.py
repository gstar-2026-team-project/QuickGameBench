"""A solver that does nothing: it starts the game, watches it to the end and never acts.

It is the baseline every other solver should beat, the score a game gives on its own.

Usage: uv run python solvers/idle-agent/solver.py [server-url] [game]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the repository root, for `framework`

from framework.client import EnvironmentConfig, RemoteSession, SolverConfig  # noqa: E402


def main() -> None:
    url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    game = sys.argv[2] if len(sys.argv) > 2 else "clear-two"
    solver = SolverConfig(name="idle-agent", main_model="", config_string="no actions")
    with RemoteSession(url, solver, EnvironmentConfig(game=game)) as session:
        seen = -1
        while not session.done:
            seen = session.wait_for_frame(seen)
        print(f"{game}: game over after {seen + 1} frames, with no actions")


if __name__ == "__main__":
    main()
