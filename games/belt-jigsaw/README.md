# Belt Jigsaw

A seeded jigsaw on a conveyor belt.
A picture drawn from the seed is cut into nine pieces that come round on a belt that runs, slows and stops at random, and the player selects each piece as it passes and, within 1.5 s, puts it in its place in a 3 by 3 frame, matching it against the half-size picture.
The mouse alone plays it: a click selects a piece on the belt, and a click on the frame puts it down.
Its rules are in [`belt-jigsaw.js`](belt-jigsaw.js) and [`game.json`](game.json), and the brief is the only text a player gets.

It tests fitting parts into a whole, matching a piece to its place in a picture shown at another size, while the pieces keep moving.
A person sees a piece light up when they click it and puts it in its place a moment later.
A player that sees the game seconds late, as a model that thinks between looks does, cannot: its selection has run out before it sees it, and it cannot tell which piece a click will hit, since the belt's speed and the order the feeder lets pieces out are random.
Guessing is no way round that, since a wrong piece knocks a placed one out.

## Rules

Everything is whole steps and whole pixels, so every machine computes the same run.
- One step is 1/24 s, and an episode ends after 60 s (1440 steps), or as soon as every piece is placed.
- The picture is 384 pixels square, drawn from the seed: a time of day (day, dusk or night), a horizon with hills, a river, and nine objects, one in each of the nine pieces.
  In each column the sky's object and the horizon's lean to opposite sides, so the tall ones rarely overlap.
  The top row holds three of a sun or moon, a cloud, birds, a balloon and a kite, the middle row three of a house, pines, a tree, a windmill, a barn and a tent on the horizon, and the bottom row three of flowers, rocks, a fence, a pond, a mushroom and a hay bale.
  So no two pieces are alike and none is plain.
- Piece n, from 0 to 8, is the picture's 128-pixel square in row n / 3 and column n mod 3, and belongs in the same place in the frame.
- The half-size picture on the right is every second pixel of the picture, so each of its 64-pixel tiles is its piece halved exactly.
- The pieces start in a seeded order: the first four on the belt, 160 pixels apart, and the other five in the feeder at its right end.
- The belt runs left by itself, from the feeder's mouth at x 696 to its left end at x 48, in spells.
  Each spell it picks one of 0, 2, 4, 6, 8 and 10 pixels a step at random, eases to it by 1 pixel a step each step, and holds it for 24 to 60 steps (1 to 2.5 s), or 12 to 24 steps (0.5 to 1 s) for a stop.
  So it runs at about 130 pixels a second on average, stands still about a sixteenth of the time, and never runs faster than 240.
- A piece that passes the left end drops into the return pipe and back into the feeder at once.
  The feeder lets a piece out once the last piece on the belt is 160 pixels from its mouth, one it holds picked at random, so the order the pieces come round in is new each time.
  A gap left by a piece taken travels on until it passes the end.
- The belt's speed and the feeder's picks come from their own seeded stream, so the picture of a seed is the same as before they were added.
- A left click on a piece on the belt selects it, and a bright outline marks it, with a bar under it that runs out in 1.5 s (36 steps), when the piece is let go.
  A click on another piece selects that one instead, a click on the selected one lets it go, and a selected piece that drops off the end is let go.
  A click hits the pieces where they are drawn on that step.
- A left click on an empty place in the frame puts the selected piece there, and it leaves the belt.
  In its own place it locks in.
  In any other place it goes back to the feeder, the place stays empty, and the piece placed last, if any, is knocked out of the frame and back to the feeder with it.
  So a mistake costs time and a piece to place again, never the chance of a whole picture.
- No key does anything.
- Everyone plays seed 5, set in `game.json`.

## What a player sees

A dark workbench in a few colours, so the picture is what stands out.
The HUD gives the pieces in the frame and the seconds left.
The frame on the left has a dark place for each piece, and the half-size picture is at the top right.
The belt along the bottom has rails, treads and chevrons that run with it, pointing left, so its speed and its stops show, and each piece casts a shadow on it.
At its right end a feeder shows a bar for each piece in it, at its left end the pieces drop into a dark slot, and a return pipe runs under the belt back to the feeder, with arrows pointing right.
The selected piece has a bright outline and a bar under it that shrinks to nothing as the selection runs out.
A placement lights its place for half a second, teal when the piece fits and red when it does not, and a piece knocked out lights its place red too.
At the end, a panel gives the pieces placed.
Text is the Nunito font baked into the script as pixels, and every shape is opaque whole-pixel rows, drawn into a pixel buffer.

## Performance

The score is the pieces in the frame, 9 when every piece is placed.
Performance is 0.01 for putting the first piece in its place, then by the pieces in the frame at the end 0.01 for 2 to 4, 0.02 for 5, 0.03 for 6, 0.1 for 7 and 0.3 for 8, and 1 for the whole picture, so a piece or two placed by luck is worth little.
Having had five pieces in the frame at once counts as 5, even if some were knocked out later.
Doing nothing scores 0.

Simulated players, on the rules loaded from [`belt-jigsaw.js`](belt-jigsaw.js), over seeds 0 to 299 and on seed 5.
The late players see the game a number of steps late, with the belt's current speed, and predict the belt by sampling its random spells and the feeder's picks.
After each click they wait to see what it did, so they put a piece in its place only once they see it selected.
The 4.5 s planners are a model that thinks 4.5 s (108 steps) between looks: every 2 s they plan 2 s of clicks from what they saw 4.5 s before, each a click on the belt and then on a place, by sampling the belt's future 100 times.
The careful one clicks a pair only when it gains on average, and the guesser always clicks its best guess.

| Player | Seeds at 1.0 |
|---|---|
| Never acts | 0% |
| Clicks anywhere at random, every second | 0% |
| The same every 4.5 s | 0% |
| A random belt click, then a random place, every second | 0% |
| The same every 4.5 s | 0% |
| Sees the game 0.25 s late (6 steps), as a person reacts | 100% |
| Sees the game 1 s late (24 steps) | 100% |
| Plans from 4.5 s late, careful | 0% |
| Plans from 4.5 s late, guessing | 0% |
| Plans from 4.5 s late, careful, also told the belt's spell | 1.7% |

The player 0.25 s late places all nine in about 5 s, and the one 1 s late in about 27 s.
The planners place a first piece by guessing, since a wrong piece with none placed knocks nothing out, and seldom keep a second: on average 1.2 to 1.6 pieces end in the frame.

Evaluation uses only this.

## Milestones

In order: a piece selected, a first piece placed, five in the frame at once, and all nine, the goal.
The goal is reached as the last piece locks in, exactly when the performance becomes 1.
Doing nothing reaches none of them.

## Gameplay

The result's `gameplay` gives the pieces `placed`, those in the frame, the `wrong_placements`, the `pieces_selected`, the `pieces_recycled`, pieces that dropped off the end, and the `raw_score`, the score.
They tell a player that misplaces pieces, with wrong placements, from one that runs out of time, with few pieces selected and many recycled.

## Oracle

[`oracle/solver.py`](oracle/solver.py) halves each belt piece in view to every second pixel and finds the tile of the half-size picture it equals.
It finds the pieces wholly in view by the runs of 128 columns across the belt's middle that are none of the belt's own colours, and the belt's speed by how far they moved since the frame before.
Each frame it does one thing: if the frame shows a piece selected, by its bright outline, it puts that piece in its place, and otherwise it selects a wanted piece clear of both ends of the belt, aiming at its centre where it will be when the click lands.
It places every piece on every seed tested, in 5 to 9 s.
