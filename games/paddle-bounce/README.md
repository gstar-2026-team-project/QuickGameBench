# Paddle Bounce

Paddle Bounce: hold a table tennis racket under a spinning ball, seen from straight above, so it bounces off the racket 5 times in a row within 45 seconds.
The pointer holds the racket by its handle, or the arrow keys move it, and it follows with a lag.
The ball bounces each time it comes down on the blade, and its spin curves its flight to a new spot.
The view follows the Miniclip paddle game the owner gave: the racket seen from straight above, its handle to the lower right, and the ball growing as it rises towards the camera, with its shadow marking the spot below it.
It is drawn in Butter Pan's way, over a table tennis table on a wooden floor.
Its rules are in [`paddle-bounce.js`](paddle-bounce.js) and [`game.json`](game.json), and the brief is the only text a player gets.

## Rules

The motion uses only arithmetic and square roots, and the ball's flight is worked out exactly from each launch, so the game is exact on every machine.
The picture is too: the game works out every pixel's opaque colour in its own buffer, smoothing its own edges, and turns the ball with Cayley's rational form of a rotation rather than sines and cosines.
- One step is 1/24 s, and an episode ends when the ball has bounced 5 times in a row or after 45 s (1080 steps).
- The pointer holds the racket by the middle of its handle, so the blade's centre heads for the point 146 px up and to the left of where the pointer was last moved to.
  Each arrow held, or pressed even if released within the same step, moves that point 25 px a step its way, the sum of their directions brought to a length of at most 1.
  The racket closes half the gap to that point each step, at most 64 px, and its blade's centre stays within x 70 to 698 and y 120 to 730.
  The buttons and the other keys do nothing.
- The blade is an egg-shaped oval along the handle, 168 px across, 96 px from its centre to its top and 88 px to the handle.
- A new ball appears 1000 px above the table at a spot picked by the seed, hangs there for 0.5 s, then drops, with gravity 2400 px/s².
  It spins 44° to 53° a step about a level axis, and the air's push on that spin makes it drift 80 to 150 px sideways as it falls, the faster it spins the further.
  It comes down at least 200 px from the blade's centre, more than twice the blade's reach, so a player who never acts never bounces it.
- When the ball comes down to the blade's height with its centre over the blade, it bounces.
  It keeps BOUNCE = √0.77 of its speed, so it rises to 77% of the height it fell from, as the ITTF's rules ask of a table: "a uniform bounce of about 23cm when a standard ball is dropped on to it from a height of 30cm".
  Nothing pushes it up, so each bounce is lower and quicker than the last: 770 px, 593, 457 and 352 above the blade from a new ball.
- Each bounce sends the ball to a new spot 130 to 230 px away, inside x 170 to 598 and y 210 to 610.
  Its way is the kick of the spin it came down with, as the blade grips its underside, plus a way picked by the seed.
  It leaves with sidespin, 28° to 44° a step about an axis mostly upright, which curves its flight to one side, by up to about 80 px off the straight line, and it is launched so that it still lands on its spot.
- A ball that comes down beside the blade falls past it to the table, 60 px below, bounces lower and lower and rolls, and the count of bounces in a row goes back to 0.
  1.25 s after it passed the blade a new ball appears.
- Everyone plays seed 5, set in `game.json`.

## What a player sees

The racket from straight above, its red rubber blade with a thin wooden edge and a flared throat into its wooden handle, and its soft shadow on the blue table below.
The camera is 2200 px above the blade, so the ball is drawn larger and further from the middle the higher it is, up to 1.8 times its size as a new ball hangs.
Its shadow lies straight below it, on the blade or on the table, wider and fainter the higher it is, so it marks the spot the racket has to be under.
The ball is orange, with a printed band and two logos and two dots that turn with its spin, so the spin shows whichever way its axis lies.
The bar along the top shows the bounces in a row as five small balls, one lit for each bounce, and the time left, as a clock.
The end card says only "Five in a row" or "Time up".
Text is the Nunito font baked into the script as pixels, as in Butter Pan.

## Performance

The score is the most bounces in a row in the episode, up to 5.
Performance is 0.01 for the first bounce, then 0.03, 0.1 and 0.3 for 2, 3 and 4 bounces in a row, and 1.0 for 5, the goal.

| Score | Performance |
|---|---|
| 0 | 0.0 |
| 1 | 0.01 |
| 2 | 0.03 |
| 3 | 0.1 |
| 4 | 0.3 |
| 5 | 1.0 |

Doing nothing never bounces the ball, so it gets 0.0.
Evaluation uses only this.

## Milestones

In order: the first bounce, and 2, 3, 4 and 5 bounces in a row, the goal.
Doing nothing reaches none of them.

## Oracle

[`oracle/solver.py`](oracle/solver.py) plays from the frames alone, with the pointer.
It finds the ball by its orange, the only saturated orange in the picture, and its size gives its height: a ball drawn s times its size is at Z_CAM (1 − 1/s), over the point C + (drawn − C) / s of the blade's plane.
From the ball's points since it last turned upward it fits, by least squares, a parabola in height under the known gravity and, as the spin curves it, a parabola across the table once it has 8 points, and a straight line before.
It moves the pointer so that the blade's centre is where that path is when the ball comes down, holding the handle 146 px below and to the right of it.
On seeds 0 to 9 it bounces the first ball 5 times in a row by step 162, about 6.8 s, also when it sees only every second frame and its moves arrive 2 frames late.
