# Cup Shuffle

A seeded object-tracking game.
In each of five rounds a coin shows under one of three identical cups, the cups are swapped, and the player clicks the cup hiding the coin.
A click on the lifted cup starts each round's shuffle, or it starts on its own after a short wait, and a click on a cup picks it, so the game plays with clicks alone.
Its rules are in [`cup-shuffle.js`](cup-shuffle.js) and [`game.json`](game.json), and the brief is the only text a player gets.

It tests tracking an object through motion, which people do easily by eye.
Every shuffle runs on its own at about a second a swap, so a player that sees one frame every few seconds, as current agent harnesses do, misses most swaps and can only guess.

## Rules

Everything is whole steps and whole pixels, so every machine computes the same run.
- One step is 1/24 s, and an episode ends after the fifth round, within 48.3 s (1160 steps) since every wait has a limit, or after 60 s (1440 steps) at most.
- The cups stand in a row, with centres at x 192, 384 and 576, 140 pixels wide.
- The first round opens with the cup over the coin lifting, so the coin shows, and each later round opens with the coin where the last one left it, its cup still lifted, so the coin never jumps.
  The round waits for a click on the lifted cup, anywhere over its width between y 200 and 660, the coin included, for 5 s (120 steps) in the first round and 2 s (48 steps) in the others.
  At the click, or when the wait runs out, the cup comes down over 8 steps, and the shuffle begins: its swaps follow one another with no rest.
- A swap moves two cups over each other's places in a fixed number of steps.
  The cup on the left always goes over the top and the other underneath, rising and dipping 170 pixels, so the boxes around the cups never come within 9 pixels of each other and no cup ever hides another.
- Each swap's pair is drawn uniformly from the three pairs, so the coin ends under each cup equally often.
- The rounds:

  | Round | Swaps | Steps per swap |
  |---|---|---|
  | 1 | 1 | 28 (1.17 s) |
  | 2 | 2 | 27 (1.13 s) |
  | 3 | 3 | 26 (1.08 s) |
  | 4 | 4 | 24 (1 s) |
  | 5 | 6 | 22 (0.92 s) |

- The game reads no keys, and clicks away from the lifted cup before a shuffle, or during one, do nothing.
- After the last swap the player has 2 s (48 steps) to click a cup: a click anywhere over a cup's width, between y 200 and 660, picks it.
  A right pick scores 1, a wrong pick costs 1, and no pick scores 0.
- The picked cup lifts, then the coin's cup if it was another, and after 36 steps the next round opens with the coin's cup still up.
- Everyone plays seed 5, set in `game.json`.

## What a player sees

A card table under a lamp, in a few colours: a dark room, green felt lit in the middle, terracotta cups, an amber coin, teal for a right pick and a muted red for a wrong one.
Each cup is shaded as a cylinder lit from the upper left, in eight upright slices, with a highlight, two cream bands, its base as an ellipse on top and a darker rim, and the coin has an edge that shows its thickness.
The HUD gives the round, and no timer, since the rounds set the pace.
While the game waits for a click on the lifted cup, "Click the lifted cup to start" shows under the table over a thin bar that drains over the wait, and while it waits for a pick, a thick bar drains over the 2 s.
A moving cup leans back against its motion.
Each cup has a shadow on the felt that narrows as the cup lifts, and the coin's cup bounces when it comes down.
A right pick throws sparks off the coin, and a wrong pick shakes the empty cup.
Five dots under the table show each round as right, wrong, unpicked or still to come.
At the end, a panel gives the coins found.
The coin is drawn only while its cup is lifted, so from the first swap to the pick every frame is the same wherever the coin is: only the cups' motion tells where it went.
Every effect is a fixed table of whole pixels by age in steps, text is the Nunito font baked into the script as pixels, and every shape is opaque whole-pixel rows, drawn into a pixel buffer.

## Performance

The score is the right picks less the wrong picks, never below 0, so 5 when all five rounds are picked right.
Performance is 1.0 once the right picks have led the wrong ones by 3, the goal, so a player can get one round wrong, or leave two unpicked, and still reach 1.0.
Short of that, it is 0.03 or 0.1 for ending with a score of 1 or 2, and 0.01 for having found a coin at all.
Doing nothing scores 0: every shuffle starts on its own, but no round is picked.
The point lost for a wrong pick makes guessing lower the score on average, since a guess is right one time in three.
Simulated players over 1000 seeds:

| Player | Seeds ending 3 or more ahead |
|---|---|
| A person, following every swap | 1000 |
| Every second, clicks a random cup | 29 |
| Starts every round, then clicks a random cup | 43 |
| The same, but stops picking once three ahead | 56 |
| Every 4.5 s, clicks a random cup | 0 |
| Sees one frame a second, tracks the swaps it sees, picks when sure | 1000 |
| Sees one frame every 2, 3 or 4.5 s, tracks the swaps it sees, picks when sure | 0 |

A player that misses even one swap of a shuffle knows nothing of where the coin went, since each swap's pair is drawn uniformly.
So a player that looks every second or so follows rounds 1 to 3, whose swaps take longer than a second, which is enough for 1.0.
An agent that looks every few seconds follows none, and has often missed the 2 s to pick before it looks again.
Evaluation uses only this.

## Milestones

In order: a swap starting, a first coin found, and the right picks three more than the wrong ones, the goal.
The goal is reached at the right pick that first makes the score 3, when the performance becomes 1.
A later wrong pick can still take the score back below 3, but the performance stays 1.
Doing nothing reaches only the first, since every shuffle starts on its own.

## Gameplay

The result's `gameplay` gives the right picks in rounds 1 to 4, `tier1_correct`, and in round 5, `tier2_correct`, the `rounds_reached`, the `wrong_picks`, the `timeouts`, rounds with no pick, the `clicks`, the `click_starts`, shuffles started by a click rather than on their own, and the `raw_score`, before the clamp at 0.
They tell a player that cannot follow the cups, with wrong picks in rounds 1 to 4, from one that follows them but runs out of time, with few rounds reached or timeouts.

## Oracle

[`oracle/solver.py`](oracle/solver.py) finds the three cups by their colours and follows each from frame to frame, matching each cup to where one was the frame before.
The cup over the coin is the one nearest the coin whenever the coin shows.
It clicks the lifted cup while the game asks for that and clicks the coin's cup while the pick bar drains.
It finds every coin on every seed tested.
