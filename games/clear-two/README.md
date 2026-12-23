# Clear Two

A falling-block game with one goal: clear 2 rows with a single piece within 1 minute.
The keyboard only: the left and right arrows move, the down arrow drops faster while held, and Space rotates.
Its rules are in [`game.json`](game.json), and the brief is the only text a player gets.

## Performance

The score is the most rows cleared by one piece: 0, 1 or 2.
Performance is 0.01 for locking a piece at least one column left or right of where it appeared, then 0.02, 0.03 and 0.1 for a row with 7, 8 and 9 of its 10 cells filled, 0.1 also for a row cleared, 0.3 for two rows with 9 cells filled at the same time, and 1.0 once one piece clears 2 rows, the goal.
Evaluation uses only this.

## What the game reports

Beside the score, the result has the frame each milestone in `game.json` was first reached, from `piece_placed` to the goal, `two_rows_cleared_by_one_piece`.
Its gameplay is `bottom_row_cells`, the cells filled in the bottom row, `bottom_row_cells_max`, the most it ever had, `mouse_presses`, `key_presses`, `game_key_presses`, the presses of the keys Clear Two reads, `read_keys_used`, how many of those keys were used, and `click_share`, the share of presses that were clicks, null with none.
The game defines no reward: defining one is the trainer's responsibility alone, and it may draw on these.
