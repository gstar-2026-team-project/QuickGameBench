# Ledge Hop

A seeded side-scrolling platformer.
A runner runs right over gaps, steps, moving planks, lifts, low roofs, beetles and fire vents to reach a golden flag within 60 seconds.
The keyboard only: the left and right arrows run, and Space or the up arrow jumps.
Its rules are in [`ledge-hop.js`](ledge-hop.js) and [`game.json`](game.json), and the brief is the only text a player gets.
It comes from `environments/ledge-hop/` in the [realtime-interface](https://github.com/gstar-2026-team-project/realtime-interface) repository, at commit a03da7e, and has fire vents and a 60-second limit since.

## Rules

Every position and speed is whole pixels per step, so the game is exact integer arithmetic on every machine.
- One step is 1/24 s, and an episode ends at the flag or after 60 s (1440 steps).
- The level is 126 columns of 48 pixels, with the runner starting in column 2 and the flag in column 118.
  After 8 flat columns, with a fire vent in column 6, comes a fixed order of 8 challenge slots, in the table below.
  Before every second slot stand fire vents, in turn a pair, a single vent, a pair and a single vent, 7 vents in all with the first.
  The seed picks which challenge fills a slot where there is a choice, never the one the slot before had, and varies some heights and run-ups.
- The runner is a 30 by 42 pixel box.
  It moves 10 pixels per step while ArrowRight or ArrowLeft is held, and stands still with both.
- Space or ArrowUp jumps, with a launch speed of 30 pixels per step, gravity of 4 per step and falls of at most 24 per step: about two tiles up and three across.
  Letting go of the jump key cuts the rise to 16 per step, so a tap gives a lower jump, which still clears a one-tile step.
  A jump pressed up to 3 steps before landing still counts.
- A key counts in the step it is pressed, even if it is released in the same step.
- Planks move 4 pixels per step along a faint rail and rest for 12 steps (half a second) at each end.
  They carry a runner standing on them, and hold from above only.
- Beetles are 36 by 30 pixels and walk back and forth along their own stretch.
  Landing on one from above squashes it and bounces the runner up.
- A fire vent is a grate in flat ground.
  It is quiet for 24 to 48 steps (1 to 2 s), glows for 36 steps (1.5 s), then burns for 48 to 96 steps (2 to 4 s), and again, each length drawn at random from the vents' own seeded generator.
  Its flame is 36 pixels wide and 168 tall, taller than any jump, so the runner can only run through while the vent is quiet or glowing.
  A pair's vents stand a tile apart, with room to wait between them, and no vent is near a beetle's walk or a checkpoint.
- Touching a beetle other than from above, touching a burning flame or falling into a pit costs a life: after 18 steps (0.75 s) the runner starts again at the last checkpoint flag it passed, or at the start, and every beetle comes back to its place.
- Three checkpoint flags stand on solid ground away from beetles and fire, near columns 30, 60 and 90.
- The runner reaches the flag once its right side reaches column 118.

| Slot | Challenge, with the seed choosing where there is an "or" |
|---|---|
| 1 | A one-tile gap, its far side a tile higher half the time |
| 2 | The first beetle, at 2 pixels per step, on a ten-tile flat run with five tiles of run-up before its patrol |
| 3 | A two-tile gap, or a step down of one or two tiles |
| 4 | A beetle at 3 pixels per step, or a five-tile pit with a two-brick island in the middle |
| 5 | A plank crossing a five-tile pit, or a beetle at 2 pixels per step walking under a low roof |
| 6 | Two beetles at 3 pixels per step, or a lift, a plank that rises or falls two tiles between two ledges |
| 7 | A four-tile-wide plank carrying a beetle across a seven-tile pit, or two planks that meet over an eight-tile pit |
| 8 | The fastest beetle, at 5 pixels per step, on a flat run |

A roof leaves two tiles of clear height above the beetle's run, so jumps under it are cut short.
The runner can hop over the beetle before the roof, or squash it with a small hop.
Everyone plays seed 5, set in `game.json`.

## What a player sees

The camera follows the runner, so a little under a screen of the level ahead is visible and the rest has to be met as it comes.
The HUD shows a progress bar to the flag with the checkpoints and the runner's place, and the time left.
There is no other text until the end, when a panel says "Flag reached!" or "Time's up".
A pit is black from the top of its lower bank all the way down, so it reads as a hole in the ground.
A quiet vent is a dark grate in the grass, a glowing one turns orange with small flames that grow, and a burning one is a tall column of orange and yellow flame.
Planks are orange with a dark outline, bricks are red-brown and beetles are red.
Grass ledges have a dark green rim on top and at open edges, so every platform edge stands out against the sky and hills.
Text is the Nunito font baked into the script as pixels, and every shape is opaque whole-pixel rows, drawn into a pixel buffer, so every browser draws the same frame.
The sky and sun, and one stretch of the repeating mountains and hills, are drawn once before the first frame and copied after that, to the same pixels.

## Why it suits people and not slow agents

When a flame dies, the vent stays safe for at least 60 steps (2.5 s), 24 quiet and 36 glowing, and crossing it takes 8.
So a person can wait for the flame to go out and then run, even reacting a whole second late.
An agent that sees one frame every few seconds, and stands still while it thinks, cannot tell when a vent will burn, since every spell's length is random and a vent's cycle of 4.5 to 7.5 s is about as long as the agent's blind stretch.
Running through blindly gets past a vent a little under half the time, so past a pair about a fifth of the time, and a burn sends the runner back to the last checkpoint.

Simulated players on the rules, run in Node over seeds 1 to 100, show the gap.
Each knows the rules, predicts beetles and planks exactly, and plans its keys by trying many short plans on a copy of the game.
The person sees the game 6, 24 or 30 steps late, replans every 4 steps, and crosses a vent only when what it saw makes that safe: in practice, once it has seen the flame go out and no glow since.
One of them also misjudges a tenth of its jumps, pressing 3 steps late.
The agent sees one frame, stands still for 30 to 90 steps while it thinks, then plays up to 48 steps of keys planned from that frame, about one look every 108 steps (4.5 s), and either runs through vents blindly or runs when the frame it saw showed no flame.
The random player presses random keys for up to 2 s, about every 4.5 s.

| Player | Share of seeds at 1.0 |
|---|---|
| Person, 6 steps late (0.25 s) | 100% |
| Person, 24 steps late (1 s) | 100% |
| Person, 30 steps late, a tenth of jumps 3 steps late | 100% |
| Agent, one look every 4.5 s, running through blindly | 0% |
| Agent, one look every 4.5 s, running when last seen not burning | 0% |
| Random keys every 4.5 s | 0% |
| Idle | 0% |

The slowest finishes are 38 s for the person 6 steps late, 44 s at 24 steps and 53 s at 30 steps with misjudged jumps, all within the 60 s limit.
No agent run reached the flag.
On the old 40-second game, without fire, an earlier version of the same agent got about 0.66 of the trail on 5 seeds, and Claude and Codex agents got 0.09 to 0.55, so the simulated agent is likely stronger than real ones.

## Performance

The score is the furthest the runner has got toward the flag, in pixels from where it starts, and it never goes down, so a fall costs time, not score.
It counts the runner's left side, and once the runner reaches the flag it is the whole trail, 5559 pixels.
Performance is 0.01 for crossing the first gap, then 0.03 and 0.1 for passing checkpoints 1 and 2.
Past checkpoint 3, it is 0.3, rising evenly with the score from 4503 pixels, where checkpoint 3 stands on seed 5, to 1.0 at the flag, so it is 1.0 only at the flag, and doing nothing scores 0.
Claude Sonnet 5.5 got 40% of the trail on a local run, well short of checkpoint 3, which this rule puts at 0.1 at most, while people who reach the flag get 1.0.
Evaluation uses only this.

## Milestones

In order: across the first gap, past the first beetle, past each of the three checkpoint flags, then the golden flag, the goal.
The first two are reached at the end of the first and second challenge slots.

## Oracle

[`oracle/solver.py`](oracle/solver.py) plays from the frames alone.
It finds the runner by its blue shirt, the ground ahead by the grass, brick, plank and grate colours, and planks, beetles and fire by their own colours.
It holds Right, and jumps at gap edges, walls and beetles.
It stops 40 pixels short of a vent that glows or burns, on open ground or on a dark vent, and runs on once it is dark, since a dark vent glows for 1.5 s before it burns.
If the vent under it starts to glow while the next one is lit, it steps back.
At a pit with a plank or a lift in it, it waits at the edge until the plank is level with its feet and close, rides it, and walks off once the plank's end meets a ledge or another plank.
It reaches the flag on seed 5 in 1106 steps, about 46 s, with no falls, also with its actions landing two steps late.
