# Juggle Desk

A divided-attention game.
Two tasks run side by side: on the right the player clicks lamps that each stay lit for about 2 s, and on the left steps a robot out from under falling crates.
The goal is 20 lamps within 40 seconds.
The keyboard moves the robot and the mouse clicks the lamps, so each hand has its own panel.
Its rules are in [`juggle-desk.js`](juggle-desk.js) and [`game.json`](game.json), and the brief is the only text a player gets.
It comes from `environments/juggle-desk/` in the [realtime-interface](https://github.com/gstar-2026-team-project/realtime-interface) repository, and has been changed since.

It tests reacting within about a second to things that change faster than a slow player looks.
A lamp is lit for 2 s at most, and a crate falls in the robot's lane three times in five and reaches it in about 2 s.
A person sees a lamp light and clicks it, and sees a crate coming and steps aside.
A player that looks only every few seconds finds every lamp it saw already dark, and is hit by the crates that fell while it was not looking.
Guessing does not pay either, since a click on a dark lamp takes a lamp back.

## Rules

All motion is whole pixels per step, and each panel draws from its own seeded mulberry32 stream, so the game is exact on every machine.
- One step is 1/24 s, and an episode ends once the score reaches 20 lamps, or after 40 s (960 steps).
- The score is the lamps clicked, less one for each failure, and never goes below 0.
  No failure ends the episode: it only takes back a lamp, if there is one.
- DODGE, the left panel: crates fall in five lanes onto a robot, which starts in the middle lane.
  Each press of A or D, in either case, or of the left or right arrow, steps the robot one lane at once, up to the edge lanes.
  The first crate appears at step 18.
  Each new crate falls in the robot's lane at that moment three times in five, and otherwise in any of the five lanes.
  In the last third of the shift a second crate falls with each one, in another lane, so two of the five lanes are blocked at once.
  A crate whose bottom passes the robot's top in the robot's lane breaks on it, a failure, and one that reaches the ground in another lane counts as dodged.
- LIGHTS, the right panel: six lamps in two columns, which start at 2 s (step 48).
  Each new lamp is a dark one picked at random, from those dark for more than 6 steps, and none lights while there is none.
  A left click anywhere on a lit lamp turns it off and adds a lamp to the score.
  A left click on a dark lamp is a failure, unless the lamp went dark in the last 6 steps, so a late click or a double click costs nothing.
  A click off the lamps does nothing, and a lamp left to go dark costs only itself.
- The pace rises at a third of the shift (step 320) and at two thirds (step 640), and crates come further apart for the first 6 s:

| Steps | Time | New crate every | Crate falls per step | New lamp every | A lamp lasts |
|---|---|---|---|---|---|
| 0 to 143 | 0 to 6 s | 34 to 40 steps | 10 px | 26 to 45 steps, from step 48 | 48 steps |
| 144 to 319 | 6 to 13.3 s | 22 to 28 steps | 10 px | 26 to 45 steps | 48 steps |
| 320 to 639 | 13.3 to 26.7 s | 20 to 26 steps | 11 px | 24 to 43 steps | 46 steps |
| 640 to 959 | 26.7 to 40 s | 18 to 24 steps, two at once | 12 px | 22 to 41 steps | 44 steps |

- A crate takes 52 steps (2.2 s) to fall from the top to the robot at the start, and 43 steps (1.8 s) in the last third.
- Other keys, such as Space, do nothing.
- Everyone plays seed 5, set in `game.json`.

## What a player sees

Two large rounded panels fill the canvas, DODGE on the left and LIGHTS on the right, with no words during play: the only text is the letters on two keycaps and the seconds left.
- DODGE shows five warehouse lanes, wooden crates with landing shadows, red under the robot's lane, and a teal robot.
  Under the lanes, two keycaps, A with a left arrow and D with a right arrow, light up gold on each press.
  Its bottom strip shows a clock and the seconds left.
- LIGHTS shows six lamps.
  A lit lamp glows amber with a green timer bar under it, and turns orange with a red bar in its last half second.
  Its bottom strip shows a row of 20 small lamps, one lit for each lamp in the score.
- A panel's border turns red when a crate is close above the robot, or a lamp is about to go dark.
- A failure shows red for half a second: a crate that hits the robot breaks into splinters with a red flash behind the robot, a click on a dark lamp turns it red with a white cross, and the small lamp it took back shows red.
- The end card says "All 20 lamps!" or "Time's up".

Text is the Nunito font baked into the script as pixels, and every shape is opaque whole-pixel rows, so every browser draws the same frame.

## Performance

The score is the lamps clicked, less one for each crate that hit the robot and each click on a dark lamp, never below 0, so 20 at the goal.
Performance is 0.01 for clicking the first lit lamp, then 0.03 and 0.1 once the score has reached 5 and 10 lamps.
Once it has reached 15, it is 0.3, rising evenly with the score at the end to 1.0 for 20, the goal: 0.44 for 16, 0.58 for 17, 0.72 for 18 and 0.86 for 19, and 0.3 for 15 or fewer.
Doing nothing scores 0: no lamp is clicked, and on seed 5 crates hit the robot all through the 40 s.
Evaluation uses only this.

Simulated players, on the rules taken from [`juggle-desk.js`](juggle-desk.js), over seeds 0 to 499 and on seed 5.
A player at a lag knows the rules and acts on the state it saw that many steps ago, and after each input waits until it can see the effect.
It steps the robot aside when a crate will reach it, and clicks the lit lamp with the least time left, if that lamp will still be lit when the click lands.
The agent plans follow an agent's harness, which shows one frame about every 4.5 s (108 steps) and then takes a list of inputs lasting up to 2 s (48 steps): they click lamps without knowing which are lit, and move the robot to and fro.

| Player | Seeds at 1.0 |
|---|---|
| A person, 6 steps (0.25 s) behind | 500 of 500 |
| The same, with at most one click every 0.5 s | 500 of 500 |
| A person, 12 steps behind, one hand at a time | 500 of 500 |
| A person, 24 steps (1 s) behind | 500 of 500 |
| A person, 36 steps (1.5 s) behind | 48 of 500 |
| 60 steps (2.5 s) behind | 0 of 500 |
| 108 steps (4.5 s) behind | 0 of 500 |
| 108 steps behind, clicking the lamps it saw lit | 0 of 500 |
| Agent plan: a random lamp every 2 steps | 0 of 500 |
| Agent plan: a random lamp every 6 steps | 0 of 500 |
| Agent plan: a random lamp every 12 steps | 0 of 500 |
| Agent plan: round all six lamps, one every 4 steps | 0 of 500 |
| Agent plan: one random lamp each time | 0 of 500 |
| A random click and key every 4.5 s | 0 of 500 |
| Doing nothing | 0 of 500 |

## Milestones

In order: a crate landed beside the robot, a lamp clicked, then a score of 5, 10, 15 and 20 lamps, the goal.
A player who never acts reaches at most the first.

## Oracle

[`oracle/solver.py`](oracle/solver.py) is a rule-based pixel solver, and plays from the frames.
It reads the robot's lane from its teal near the ground, the lowest crate in each lane from the crate colours down the lane, which lamps are lit from their glass, and how long each has left from its timer bar.
When the crate over the robot comes within 60 pixels, it taps A or D towards the nearest lane that stays clear long enough to reach, and in the same action it clicks the lit lamp with the shortest timer.
All it remembers is the lamps it clicked in the last 12 frames, which it does not click again, since in real time the frame it sees may not show its click yet.
It reaches 20 lamps on seed 5 at step 762, about 32 s, and on seeds 1 to 4 by step 725.
