# Butter Pan

Butter Pan: tilt a round frying pan so a melting pat of butter slides round it and coats the whole floor within 40 seconds.
The arrow keys, or the left mouse button, tilt the pan: a click towards the point clicked, like an arrow, and a drag the way of the drag, which follows them with a lag, and the butter slides downhill, along the wall when it meets it, coating the floor along its path.
It follows the [frypan-butter](https://x282665.com/games/frypan-butter/) game, with its round pan only, seen in 3D from the front and above as the reference shows it, after a reference picture the owner gave: a steel pan with a handle on a black stove top, on a wooden counter.
Its rules are in [`butter-pan.js`](butter-pan.js) and [`game.json`](game.json), and the brief is the only text a player gets.

## Rules

The motion uses only arithmetic and square roots, with its exponential factors written out as constants, so the game is exact on every machine.
The picture is too: the game works out every pixel's opaque colour in its own buffer, smoothing its own edges, rather than leaving any drawing to the browser, as the reference does with three.js and WebGL, whose pixels differ from one machine to the next.
- One step is 1/24 s, and an episode ends when the whole floor is buttered or after 40 s (960 steps).
- The floor is a circle of radius 256 px, centred at (384, 404), buttered in 4×4 px cells.
  The cells with their centre on the floor count, 12,892 of them.
- The arrow keys held set the tilt the pan heads for: the sum of their directions, brought to a length of at most 1, so opposite arrows cancel and a diagonal is as strong as one arrow.
  A press counts on its own step even if the release comes in the same step.
  Other keys do nothing.
- The left mouse button does the same, and while it is held the arrow keys wait until it is released.
  A click works like an arrow towards the point clicked: while the pointer stays within 8 px of where it was pressed, the pan heads for full tilt from the butter towards that point on the floor, fixed when pressed, and towards nothing when the point is within 4 px of the butter.
  So a press and release in the same step is one step of full tilt, the same nudge as tapping an arrow, and a press held still keeps tilting the pan that way, as an arrow held does.
  Once the pointer moves more than 8 px from where it was pressed, the press is a drag until its release, as in the reference: the pan heads for the tilt from the point pressed to the pointer, 128 px for full tilt, brought to a length of at most 1.
  Other mouse buttons do nothing.
- Each step the pan's tilt closes 44% of the gap to that, 1 − e^(−14/24), as the reference's tilt follows at 14 a second.
- The butter is one blob, which moves in 5 steps of 1/120 s each step.
  Full tilt accelerates it at 2156 px/s², the reference's 8 units/s² with the pan's 0.95 units as 256 px, and its drag keeps e^(−2.6/120) of its speed each 1/120 s, so it tops out near 830 px/s.
- Its centre stays within 253 px of the pan's centre.
  At the wall it loses the speed it had into the wall, with a bounce of 0.05, and keeps the rest, so it slides along the rim.
- Each step, every floor cell whose centre is within 50 px of the line the blob moved along is buttered for good.
  The spot it starts on is buttered at the start, about 3% of the floor.
- It starts within 40 px of the pan's centre, picked by the seed with mulberry32.
- Everyone plays seed 5, set in `game.json`.

## What a player sees

The pan in 3D, from the front and above at 0.88 rad, as the reference's camera sees it, with its handle towards the player.
It tilts as the butter is steered, up to 0.32 rad, so the side the butter flows to goes down, and its wall, lip and handle move with it.
Bare floor is grey steel and buttered floor amber, each with a sheen that moves with the tilt, and the edge of the butter is smooth, from the distance to the butter's path.
The pat of butter is a block on a darker pool of melted butter, and shrinks as the floor is buttered, as in the reference, until it is gone with the last cell.
Once 99% of the floor is buttered, 2 s later the bare spots glow cyan, so the last of them can be found.
The bar along the top shows the share buttered and the time left, as a clock, and the pan's own tilt shows which way the butter is heading.
The end card says only "Pan buttered" or "Time up".
Text is the Nunito font baked into the script as pixels, as in Juggle Desk.

## Performance

The score is the share of the floor's cells buttered, in whole percent, rounded down.
Performance is 0.01 once the butter has slid 4 px from where it started or a quarter of the floor is buttered, then 0.02, 0.03, 0.1 and 0.3 once half, three quarters, 90% and 99% of the floor are buttered, and 1.0 once the whole floor is buttered, a score of 100.
So the whole pan is what counts, and short of it even 99% earns only 0.3.

| Score | Performance |
|---|---|
| Under 25, the butter not slid 4 px | 0.0 |
| Under 25, the butter slid 4 px | 0.01 |
| 25 to 49 | 0.01 |
| 50 to 74 | 0.02 |
| 75 to 89 | 0.03 |
| 90 to 98 | 0.1 |
| 99 | 0.3 |
| 100 | 1.0 |

Doing nothing leaves only the start spot buttered, a score of 3, so it gets 0.0.
Evaluation uses only this.

## Milestones

In order: the butter slid 4 px from where it started, it reached the wall, and 25%, 50%, 75%, 90%, 99% and all of the floor were buttered, the goal.
Doing nothing reaches none of them.

## Oracle

[`oracle/solver.py`](oracle/solver.py) plays from the frames alone, with the arrow keys.
It finds the butter from the top of the pat, taken back to the floor through the 3D view at the tilt it tracks from its own keys, and from the edge of the pool when the pat is pulled in from the wall or too small to see.
It reads each floor cell at its projected centre as bare or buttered, under the hint too.
It first slides the butter out to the wall and once round it, which butters the outer ring, then follows a spiral in to the middle, 80 px a turn, and last steers to the nearest bare cell until none is left.
To steer, it simulates the game's motion for each of the 9 ways to hold the arrows, 3 frames ahead, and holds the one that brings the butter's velocity closest to the one it wants.
Each action names every arrow to hold and is sent again every 8 frames.
When frames are missed or actions land late, it keeps the timeline of key changes that best fits the frame, so it needs nothing on screen to show the keys or the tilt.
On seeds 0 to 9 it butters the whole pan in 245 to 257 steps, about 10.5 s, and in real time in about 10.3 s.
