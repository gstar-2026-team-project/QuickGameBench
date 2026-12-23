# Sheepdog

A seeded herding game.
Eight sheep graze on the far side of a field from a pen in one of its corners, and the player sends a dog, which the sheep run from, to drive them through a funnel of fences into the pen.
The mouse alone plays it: a click sends the dog there.
Its rules are in [`sheepdog.js`](sheepdog.js) and [`game.json`](game.json), and the brief is the only text a player gets.

It tests steering things that move on their own: predicting how the flock will run from where the dog stands, and keeping the dog behind it rather than in front.
The dog walks to a point and stops, and the sheep stop once they are out of its reach, but once the dog has stood still 1.25 s, the sheep it has driven out of their zone bolt, each its own way, faster within half a second.
A person keeps the dog moving, sending it again every second or so, and never lets them bolt, while a player that looks every few seconds, as current agent harnesses do, leaves the dog standing between looks.
The oracle's rule, reading the game's state over 500 seeds, shows what each pace allows:

| Looks | Sends each time | All eight penned |
|---|---|---|
| Every second | One click | 500 of 500 |
| Every 1.5 s | One click | 500 of 500 |
| Every second, with a 2 s pause every 6 s | One click | 67 of 500 |
| Every 3 s | One click, behind the flock | 0 of 500 |
| Every 3 s | Clicks round the flock, then one behind it | 122 of 500 |
| Every 3.3 s | Clicks round the flock, then one behind it | 43 of 500 |
| Every 4.5 s | Clicks round the flock, then one behind it | 6 of 500 |
| Every 4.5 s | The same, but 30 pixels too far behind | 0 of 500 |
| Every 4.5 s | One click, behind the flock | 0 of 500 |

With sheep that strayed at 0.6 pixels a step after 1 s, the planned clicks every 4.5 s penned nearly every sheep, and Sonnet 5.5 penned all eight.
With the sheep bolting after 1.75 s, faster within a second, Sonnet 5.5 looked about every 3.3 s and penned all eight with 6 frames to spare, so the dog may now stand only 1.25 s.

## Rules

Everything is whole steps and whole-number arithmetic, in 1/256 pixels, so every machine computes the same run.
- One step is 1/24 s, and an episode ends after 60 s (1440 steps), or as soon as all eight sheep are penned.
- The field is 672 pixels square.
  The pen is in one of its four corners, as the seed says, and the rules are the same in each: every place below is from the pen's corner, along the field's two edges that meet there.
- Two fences make a funnel: one from (162, 54) to the edge at (270, 0), and one from (54, 162) to the edge at (0, 270).
  Between their inner ends, the gate posts, the gate faces the field's centre, 153 pixels wide.
  The pen is everything behind the fences and the gate.
- The sheep graze in a zone 96 pixels in radius whose centre the seed places in the half of the field away from the pen, at least 800 pixels from the corner counting along both edges, and at least 130 pixels from every edge.
  They start within 80 pixels of its centre, at least 34 apart.
- The dog starts in front of the gate, at (200, 200), more than 160 pixels from every sheep.
  A left click on the field sends it there: it walks straight there at 6 pixels a step and stops.
  A click off the field does nothing.
- A sheep within 160 pixels of the dog flees at 2.5 pixels a step, straight away from the dog and a third as much toward the middle of the other sheep within 96 pixels of it, so a flock keeps together as it runs.
  A calm sheep within 64 pixels of fleeing ones goes along, at half their mean speed.
  Any other sheep in the zone wanders at 0.3 pixels a step, on one of 16 headings that it changes every 2 to 4 s and turns back at the zone's edge, and a sheep outside the zone grazes in place.
  Once the dog has stood still for 30 steps (1.25 s), counting from its first click, a calm sheep outside the zone strays instead, on a heading of its own that it changes every 2 to 4 s, until the dog moves again.
  It starts from standing and speeds up evenly over 12 steps (0.5 s) to 4 pixels a step, faster than a sheep runs from the dog.
  So a sheep reaches the pen only by chance as it strays, or when the dog drives it there.
- Sheep closer than 28 pixels are pushed apart, half each.
  A sheep's centre stays 17 pixels from a fence and 14 from the field's edge: against a fence it keeps only the part of its motion along it, so it slides rather than sticks.
- A sheep whose centre crosses the gate's line is penned for good, and walks to a place of its own in the pen.
- Everyone plays seed 5, set in `game.json`.

## What a player sees

A field at dusk in a few colours: dark grass with tufts, weathered wooden fences with posts, a straw floor in the pen, cream sheep, a brown dog, and amber for a penned sheep.
The HUD gives the sheep in the pen, as "Sheep in N of 8", and the seconds left.
Each sheep faces the way it last moved, and its legs step while it moves.
The dog faces the way it walks, and a small cross marks where it was sent until it gets there.
Animals cast shadows and are drawn from the back of the field to the front.
At the end, a panel gives the sheep in the pen.
Text is the Nunito font baked into the script as pixels, and every shape is opaque whole-pixel rows, drawn into a pixel buffer.
The wool, the dog's coat and the straw have colours nothing else uses, which the oracle looks for.

## Performance

The score is the sheep penned, so 8 when all eight are.
Performance is 0.01 for penning the first sheep, then by the sheep penned 0.01 for 2 or 3, 0.02 for 4, 0.03 for 5, 0.1 for 6 and 0.3 for 7, and 1 for all eight.
Sonnet 5.5 penned 1 and 4 sheep in two local runs of this version, which this rule puts at 0.01 and 0.02, so a few sheep penned by luck are worth little.
Doing nothing scores 0: the sheep wander in their zone, far from the pen.
Scripts that do not look at the sheep score 0 or nearly, over 1000 seeds:

| Player | Performance |
|---|---|
| Clicks anywhere at random, every second | 0 |
| Clicks anywhere at random, every 4.5 s | 0 |
| Sends the dog to each corner of the field in turn | 0 |
| Sends the dog between the centre and each corner in turn | 0 |
| Sends the dog round the field's edge | 0 |
| Sweeps the field in rows, or in columns | 0 |
| Herds by the oracle's rule | 1 |

Evaluation uses only this.

## Milestones

In order: the dog moving, a first sheep penned, four, and all eight, the goal.
The goal is reached as the last sheep is penned, exactly when the performance becomes 1.
Doing nothing reaches none of them.

## Gameplay

The result's `gameplay` gives the sheep `penned`, the `dog_moves`, the clicks that sent the dog, the `sheep_penned_by_30s`, and the `raw_score`, the same as the sheep penned.
They tell a player that herds well but slowly, with few sheep by 30 s and all by the end, from one that cannot herd, with many moves and few sheep.

## Oracle

[`oracle/solver.py`](oracle/solver.py) finds the pen's corner by its straw, the free sheep by their wool and the dog by its coat, and works from the pen's corner.
Each frame it sends the dog to one point: behind the flock's middle, on the line away from the pen, while the flock is together, or behind the sheep farthest from the others, on the line away from the flock, while one strays.
When that point is round the far side of the flock, it walks the dog round on a circle just out of the sheep's reach instead of through them.
It needs only the wool's pixels, not single sheep: their middle, and the wool farthest from it.
It pens every sheep on every seed tested, all four corners among them, in 12 to 44 s, and the same rule reading the game's state pens all eight on 1000 seeds out of 1000, in at most 59 s.
