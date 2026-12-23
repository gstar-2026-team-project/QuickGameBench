"""Test one game, at the end of adding or updating it: the shared rules in test_games.py for this game alone, and the
game's own tests beside it. Changing one game needs no other game run.

    uv run python games/check.py <game>

A test skipped, such as for want of a browser, fails the check, since it tested nothing.
"""

import sys
from pathlib import Path

import pytest

GAMES_DIR = Path(__file__).parent


class OneGame:
    """Keeps the shared tests of this game, and those about all the games at once, such as the list of games."""

    def __init__(self, game: str):
        self.game, self.skipped = game, 0

    def pytest_collection_modifyitems(self, config, items):
        params = lambda item: getattr(item, "callspec", None) and item.callspec.params or {}
        others = [item for item in items if params(item).get("game", self.game) != self.game]
        config.hook.pytest_deselected(items=others)
        items[:] = [item for item in items if item not in others]

    def pytest_terminal_summary(self, terminalreporter):
        self.skipped = len(terminalreporter.stats.get("skipped", []))


def main(game: str) -> int:
    if not (GAMES_DIR / game / "index.html").exists():
        print(f"no game {game!r} in {GAMES_DIR}")
        return 2
    one = OneGame(game)
    code = pytest.main([str(GAMES_DIR / "test_games.py"), str(GAMES_DIR / game), "-q", "-rs"], plugins=[one])
    if code == 0 and one.skipped:
        print(f"{one.skipped} skipped: a skipped test tested nothing")
        return 1
    return int(code)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
