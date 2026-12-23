# Sinking Floor

A seeded survival game.
A miner stands on a 9 by 9 floor of stone tiles over lava, where five waves of patterns mark tiles that crack and fall, and the player keeps the miner on solid stone through all five within 60 seconds.
A fall starts the wave again, so the time limit is the only pressure.
The keyboard alone plays it: the arrow keys or W, A, S and D move the miner one tile.
Its rules are in [`sinking-floor.js`](sinking-floor.js) and [`game.json`](game.json), and the brief is the only text a player gets.
It comes from `environments/sinking-floor/` in the [realtime-interface](https://github.com/gstar-2026-team-project/realtime-interface) repository, at commit a03da7e.

## Rules

Everything is whole steps and whole pixels, so every machine computes the same run.
- One step is 1/24 s, and an episode ends once the fifth wave is survived, or after 60 s (1440 steps), however many times the miner falls.
- The floor is 9 by 9 tiles of 72 pixels, between a top HUD and a bottom legend, and the miner starts on the middle tile.
- An arrow key or W, A, S or D moves the miner one tile in 4 steps.
  A held key keeps walking, and taps made during a move wait in a queue of up to 4, oldest first, before the held key.
  The board's edge blocks a move, and a fall clears the queue.
- Each tile goes through these states:

| State | Looks | Lasts | Then |
|---|---|---|---|
| Solid | grey stone | until a pattern marks it | marked |
| Marked (still solid) | dark stone with hairline cracks and a shrinking bar | 48 steps (2 s) | cracked, if a crack is allowed |
| Cracked | orange stone with glowing cracks and a fuse, flashing in its last 8 steps | 24 steps (1 s) | falling |
| Falling | the slab breaking up over lava | 8 steps | gone |
| Gone | a hole of lava | 150 steps at the start, down to 101 at 60 s | rising |
| Rising | a slab growing back | 6 steps | solid |

- A pattern is marked on the floor 2 s before it cracks.
- There are five waves of four patterns each, marked 36 steps (1.5 s) apart, the first at step 24:

| Wave | Patterns |
|---|---|
| 1 | chase, row, chase, column |
| 2 | row, chase+, column, chase+ |
| 3 | ring, chase+, ring, chase+ |
| 4 | cross, chase+, cross, chase 3 by 3 |
| 5 | ring, chase 3 by 3, cross, checkerboard |

- A pattern picks its tiles when it is marked, from the seed and from where the miner stands then:

| Pattern | Tiles |
|---|---|
| Chase | the miner's tile |
| Chase+ | the miner's tile and each of its 4 neighbours with a chance of one half |
| Chase 3 by 3 | the miner's tile and the 8 around it |
| Row, column | a whole row or column |
| Ring | a square ring 1 to 4 tiles from the middle |
| Cross | the miner's row and column |
| Checkerboard | every other tile |

- A wave is survived once its last pattern's tiles have fallen, 80 steps after it is marked, with the miner standing.
  The next wave's first pattern is marked 24 steps (1 s) later.
- A fall starts the wave again: its marks are cleared, and its first pattern is marked 60 steps after the fall, once the miner is back and its safe moment is over.
  Tiles already cracked still fall.
- What is marked is what cracks, so the miner never sees a trap that is not one.
  If a new pattern's marks would leave the miner no tile that no pattern marks, walkable over tiles that have not fallen within 40 steps after any move in progress, its marks nearest the miner, its own tile last, are dropped until there is one, and a chase that loses the miner's own tile is dropped whole, so no stray marks are left.
  The checkerboard comes last, since a floor with every other tile gone leaves the miner on an island until the holes rise.
- Only solid tiles crack, and a pattern never leaves fewer than 14 solid tiles.
  If its cracks would leave a miner standing on solid stone no way to an uncracked tile, walking over tiles that have not fallen at 4 steps a tile and arriving 8 steps before the fall, after any move in progress, the freshly cracked tiles nearest the miner, its own last, turn solid again until there is one.
- The miner falls when it stands on a falling tile or a hole, on its own tile as it falls or at the end of a move onto a hole.
  A fall never ends the episode.
  After 24 steps the miner comes back on the solid tile furthest from any tile that is not solid, counting up to 3 tiles, then nearest the middle.
  For 36 steps after that, patterns spare that tile and its 4 neighbours, and the wave starts again only after them.
- Everyone plays seed 5, set in `game.json`.

## What a player sees

The HUD says STAY ON STONE and ARROWS / WASD move, shows five dots for the waves, filled when survived and ringed while played, and the seconds left, with a bar filling under it as the 60 s pass.
The legend at the bottom gives the three colours: grey is safe, dark cracks in 2 s and orange falls in 1 s.
A marked tile darkens while its hairline cracks grow, a cracked tile glows orange while its fuse shrinks, and a falling tile breaks up into the lava.
The miner looks worried under an exclamation mark while its tile is marked or cracked, sinks into the lava when it falls, and wears a golden ring for a moment after it comes back.
At the end, a panel says "All waves survived" or "Time's up", over the waves survived.
Text is the Nunito font baked into the script as pixels, and every shape is opaque whole-pixel rows, drawn into a pixel buffer, so every browser draws the same frame.

## Performance

The score is the waves survived, from 0 to 5.
Performance is 0.01 for stepping off a tile marked to crack, or cracked, then 0.02, 0.03, 0.1 and 0.3 for surviving 1, 2, 3 and 4 waves, and 1 for surviving all five.
Doing nothing scores 0: the first wave's first chase drops an idle miner at step 96, and each restart of the wave drops it again 132 steps later, 11 times on seed 5.
Evaluation uses only this.

## Fairness and pace

No position leaves a careful player with no way out.
A player that sees the board late, leaves its tile as soon as it is marked or cracked by the shortest way to the nearest solid, unmarked tile, around cracked tiles where it can, and waits after each press to see the move, shows what each pace allows, over seeds 1 to 200:

| Sees the board | All five waves |
|---|---|
| 0.25 s late | 200 of 200 |
| 0.5 s late | 196 of 200 |
| 1 s late | 188 of 200 |
| every 1.5 s, moving 1.5 s later | 0 |
| every 4.5 s, moving 4.5 s later | 0 |

A player that answers in 4.5 s, the time a model takes, is too late for the chases that mark its own tile, and a miner that wanders at random falls into the holes and survives no wave.
`test_sinking_floor.py` checks the 0.25 s player and the 4.5 s player.

## Milestones

In order: a move to another tile, a step off a tile that is marked or cracked, the first wave survived, three waves, and all five, the goal.
The goal is reached exactly when the performance becomes 1, and ends the episode.
Doing nothing reaches none of them.

## Oracle

[`oracle/solver.py`](oracle/solver.py) plays from the frames alone.
It comes from `solvers/sinking-floor-rule-based-agent/` in realtime-interface.
It reads each tile as grey, dark, orange or lava from the colour of its four corners, and finds the miner by its blue tunic.
When the miner's tile is marked or cracked, it taps the arrow key towards the best tile it can walk to: solid stone, away from the other marked and cracked tiles, close, and near the middle.
On safe stone it waits, and after each tap it waits until it sees the miner move.
On seed 5, and on seeds 1 to 11, it survives all five waves.
