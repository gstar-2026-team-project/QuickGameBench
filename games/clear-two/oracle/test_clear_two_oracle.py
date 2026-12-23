import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from solver import COLS, ROWS, WELL, plan, rotated  # noqa: E402


def board_with_ready_rows(n: int) -> list[list[str | None]]:
    """n bottom rows full except the well column."""
    board = [[None] * COLS for _ in range(ROWS)]
    for r in range(ROWS - n, ROWS):
        board[r] = ["J"] * COLS
        board[r][WELL] = None
    return board


def test_drops_an_upright_i_into_the_well_when_three_rows_are_ready():
    rot, x = plan(board_with_ready_rows(3), "I")
    cells = [(cx + x, cy) for cx, cy in rotated("I", rot)]
    assert {cx for cx, _ in cells} == {WELL}


def test_keeps_the_well_open_otherwise():
    rot, x = plan(board_with_ready_rows(1), "O")
    cells = [(cx + x, cy) for cx, cy in rotated("O", rot)]
    assert all(cx != WELL for cx, _ in cells)
