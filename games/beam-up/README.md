# Beam Up

A seeded tracking game.
A UFO flies over a fenced pasture in rolling low-poly country, seen from above at an angle, and the player beams up 5 sheep that come in three waves of 1, 2 and 2, within 45 s.
The arrow keys or WASD fly the UFO, which has momentum, and holding Space shines its beam on a charge that lasts 1.5 s and recharges in 0.5 s.
The beam lifts every sheep in its circle on the ground, and the sheep keep moving while they rise, so the UFO has to move along with a sheep for the second its lift takes.
The first sheep stands still, the next two walk, and the last two bolt from the UFO as it comes near.
The owner chose three waves, 1, 2 and 2, fewer than the four or five `REQUIREMENTS.md` suggests, with each a step harder than the last.
Its rules are in [`beam-up.js`](beam-up.js) and [`game.json`](game.json), and the brief is the only text a player gets.

It tests following something that moves on its own, as it moves.
A walking sheep turns every second or two, and a bolting one runs off faster, so either leaves the beam within a second unless the UFO follows it, and the UFO's momentum means following it is a matter of starting and stopping early.
A person watches the sheep and the beam and corrects as they go, while a player that looks every few seconds sees each sheep where it was, and its beam goes off each time it stops to look, which drops the sheep it was lifting.
Simulated players on seeds 0 to 199 show what each pace allows.
A person sees each frame a reaction time late, knows the keys they have pressed since, carries each sheep on at the speed they saw it move, and steers the UFO at the nearest, braking in time, with Space held from once the sheep is well inside the circle until it leaves it.
A slow player looks, thinks with nothing held, then plays a 2 s act, the most one act of the Claude Code solver may take, planned from what it saw, each sheep's heading read exactly and carried on in a straight line:

| Player | All 5 taken | Sheep taken | Time to take all 5 |
|---|---|---|---|
| A person reacting in 0.21 s | 200 of 200 | 5 | 15 s |
| A person reacting in 0.29 s | 200 of 200 | 5 | 16 s |
| The same, holding Space all game | 200 of 200 | 5 | 19 s |
| A person reacting in 0.42 s | 200 of 200 | 5 | 18 s |
| A person reacting in 0.58 s | 195 of 200 | 5.0 | 27 s |
| A person reacting in 1 s | 35 of 200 | 3.3 | 38 s |
| Thinks 1 s, then plays 2 s | 0 of 200 | 2.6 | |
| Thinks 2 s, then plays 2 s | 0 of 200 | 1.5 | |
| Thinks 3 s, then plays 2 s | 0 of 200 | 1.1 | |
| Thinks 4.5 s, then plays 2 s | 0 of 200 | 1.0 | |

A tool call with a few seconds of thinking takes about 100 frames, so a model plays as the last rows do: it takes the sheep that stands still, which is worth only 0.01, and hardly any other.
Holding Space all game works, but slowly: the beam runs out every 1.5 s and is off for the 0.5 s it takes to recharge, which drops the sheep it was lifting.

## Rules

Distances are in units on the ground, 1.15 px each across the frame.
- One step is 1/24 s, and an episode ends after 45 s (1080 steps), or as soon as the 5th sheep is taken.
- The pasture is the square from -300 to 300 each way, fenced, and a sheep's centre stays within 276 of its middle each way.
  The ground rises and falls in low hills, the same in every game, and the UFO flies 140 above the ground under it, over the hills and the dips alike, so the hills change nothing in the rules.
- The UFO starts over (0, 170), towards the front.
  The arrow keys or WASD fly it towards the way of the keys held, two at once along the diagonal, at up to 12 a step.
  Its speed changes by at most 1 a step, so it reaches full speed in 12 steps (0.5 s) and takes as long to stop.
  A key counts on the step it is pressed, and on the step it is let go.
  Its point on the ground stays within 290 of the middle each way.
- Space held shines the beam, on a charge of 36 steps when full, one a step.
  While the beam is off, the charge refills 3 a step, so 12 steps from empty.
  Once the charge runs out, the beam stays off until the charge is full again, even with Space held.
- Each step the beam shines, it lifts every sheep whose centre is within 44 of the UFO's point on the ground by 4, so a sheep kept in it 24 steps (1 s) rises 96, its top reaches the UFO, and it is taken.
  A sheep out of the beam, or under a beam that goes off, falls back, faster by 0.75 each step, and the beam lifts it again from the height it has fallen to.
- The first wave's sheep stands still, even in the beam.
- The second wave's sheep walk at 2.25 a step on one of 16 headings, and at every turn, 30 to 54 steps apart, pick a new one, 22.5° to 90° either way, or, on the ground, stop and graze until the next, with a chance of 0.1.
  A sheep the beam lifts walks on in the air, even one that was grazing.
- The last wave's sheep walk the same way, turning every 26 to 46 steps and never grazing, until the UFO's point on the ground comes within 110 of one.
  Then it bolts: it runs on at 4 a step, the way that was away from the UFO as it came within 110, on the ground or in the air, until the UFO is 140 away, and walks on that way.
  It keeps the way it bolted even if the UFO passes it, turning only to keep off the fence.
- Sheep keep off the fence, so a sheep is seldom caught against it or in a corner.
  Within 60 of the edge of its square, a bolting sheep turns its way back towards the pasture by up to 0.4 a step, the more the nearer the edge, and a walking one heading out turns 22.5° a step back in.
  Should one reach the edge all the same, it turns back off it.
  Chased from behind by the UFO, the last wave's sheep spend 0.1% of their time at the edge, where they spent 3.7% when they only turned back off it.
- Sheep on the ground closer than 44 are pushed apart, half each.
- A wave's sheep appear inside the square from -250 to 250, at least 170 from the UFO's point on the ground and 90 from each other.
  The first wave's sheep is there from the start, and each next wave comes 12 steps (0.5 s) after the last sheep of the one before is taken.
- Nothing ends the episode early but taking the 5th sheep, and a sheep dropped costs only the time to lift it again.
- Everyone plays seed 5, set in `game.json`.

## What a player sees

Low-poly country on a sunny day, after the owner's reference picture of a UFO over a town, with a green field in place of the streets: a pasture mown in stripes inside a wooden fence, low hills, and trees in a meadow round it.
The view looks down at about 32° with a parallel projection, and scrolls after the UFO by whole pixels, up to 20 each way, so the whole pasture, every sheep, and the UFO with its circle on the ground stay in view wherever it is.
The UFO is a blue saucer with a red dome and a ring of lamps that run round its rim, and it leans the way it flies.
Its shadow on the ground is the beam's circle, so the player sees where the beam will land.
While the beam shines, a cone of yellow light runs down from the UFO's underside to the circle, which glows, and a sheep in it is lit yellow as it rises.
Every sheep has a shadow straight below it, which marks where it is over the ground as it rises, and its legs step as it walks, stretch as it runs and kick as it is lifted.
A sheep taken flashes the UFO's lamps and its underside, and a new wave's sheep grow in over 8 steps.
The bar along the top gives the 5 sheep in their waves, white once taken and dark until then, and the time left.
A gauge in the top right corner gives the beam's charge as a bar, pale while the beam shines, yellow while it can shine, and dark yellow while it recharges from empty.
At the end, a card says "ALL SHEEP TAKEN" or "TIME UP".
Every pixel's colour is computed in the script, at twice the size each way and averaged down, from + - * / and `Math.sqrt` alone, so every browser draws the same frame, and text is the Nunito font baked into the script as pixels.
The UFO's hull is the only blue in the picture, and the sheep's wool the only pale grey on the ground, which the oracle looks for.

## Performance

The score is the sheep taken, so 5 when all three waves are cleared.
Performance is 0.01 for one sheep, the first, which stands still, then 0.03 for two, 0.1 for three and 0.3 for four, and 1 for all five.
So the sheep that stands still, which a slow player can take, earns only 0.01, and nearly all of the credit is for the last two, which bolt.
Doing nothing scores 0: no sheep is ever lifted.
Players that never look score almost nothing over seeds 0 to 199: ones that hold Space all game and stay where they start, sweep the pasture in rows, fly a random way, changed every second, or fly to a random spot every 4.5 s.
A player that takes the sheep by the oracle's rule reaches 1.

Evaluation uses only this.

## Milestones

In order: the beam lifting a sheep off the ground, the first sheep taken, which clears the first wave, three, which clears the second, and all 5, the goal.
The goal is reached as the 5th sheep is taken, exactly when the performance becomes 1.
Doing nothing reaches none of them.

## Gameplay

The result's `gameplay` gives the sheep `taken`, the `lifts`, the times the beam lifted a sheep off the ground, the `drops`, the times a lifted sheep fell back to the ground, the `beams`, the times the beam came on, the `empty_beams`, the times it went off having taken no sheep, the `key_presses` of the game's keys, and the `raw_score`, the same as the sheep taken.
They tell a player that cannot find the sheep, with few lifts, from one that finds them but cannot follow them, with many drops and empty beams.

## Oracle

[`oracle/solver.py`](oracle/solver.py) plays from the frames alone and sends only keys.
It finds the UFO by its blue hull and the sheep by their pale wool, and places each on the ground through the game's parallel view and its hills, worked out the same way as the game does.
It reads the score from the bar and the beam's charge from the gauge.
The UFO moves exactly as the game moves it for the keys held, so the oracle keeps the flight its keys would give for each delay with which they might reach the game, corrects each by where it sees the hull, and trusts the one that needs the least correcting.
It knows each sheep's height by counting the frames the beam shone on it, and that a sheep of the last wave bolts straight away from the UFO once the UFO comes within 110.
It steers for the sheep's speed plus the speed that brings the UFO onto the sheep as fast as it can still brake, turns the beam on once the UFO is over the sheep and moving with it, and keeps it on until the bar shows the sheep taken.
It beams up all 5 sheep on seeds 0 to 39 in 10 to 17 s of the 45, and still does when it sees every other frame and its keys arrive 2 frames late.
