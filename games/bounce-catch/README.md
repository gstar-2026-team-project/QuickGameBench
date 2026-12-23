# Bounce Catch

A seeded trajectory-prediction game.
Five waves of one ball each are fired from the top of a court and fall under gravity, bouncing off the side walls, down to the floor, where the player moves a basket to catch them.
A missed ball's wave repeats with a new ball, so the time limit is the only pressure.
The mouse alone plays it: the basket moves toward the pointer's x position.
Its rules are in [`bounce-catch.js`](bounce-catch.js) and [`game.json`](game.json), and the brief is the only text a player gets.

It tests intuitive physics: predicting where a moving object will land, bounces included, as it flies.
A ball is fired the moment the launcher is ready, with no aim shown beforehand, and flies for 4 s.
A person watches it fly and moves in time, but a player that answers in a few seconds sees each ball too late.
A slow player with perfect physics, that looks once every L seconds and works out the landing of the ball in flight exactly, and whose move arrives L seconds after it looks, shows what that pace allows, over seeds 0 to 499:

| Looks every | Balls caught |
|---|---|
| 0.5 s, moving 0.25 s later | 5 |
| 1 s to 1.5 s | 5 |
| 2 s | 4.96 |
| 3 s | 1.5 |
| 4.5 s | 1.0 |

A player that answers in 4.5 s sees a ball only once it is in the air, and it lands before the move arrives.
Its catches are luck, as good as moving to a random spot.

## Rules

Everything is whole steps and whole pixels, so every machine computes the same run.
- One step is 1/24 s, and an episode ends once all five waves are cleared, or after 60 s (1440 steps).
- The waves' balls make 0, 1, 1, 2 and 2 wall bounces.
  A caught ball clears its wave, and a missed one's wave repeats with a new ball.
- The first ball is fired at step 12 (0.5 s), and each next one 24 steps (1 s) after the last lands, so one ball is in the air at a time.
  The launcher's lights fill until it fires, and its barrel swings the way the ball flies only as it fires.
- A ball flies for exactly 96 steps (4 s).
- A ball is thrown down and across, and gravity speeds its fall: after the share s of its flight it has fallen the share 0.5 s + 0.5 s² of the way from y = 120 to the floor at y = 684, so it starts at half its mean falling speed and lands at one and a half times it.
  It moves sideways at a constant speed between the walls, bouncing off them, with no loss of speed.
  A ball with no bounce heads straight for its landing, and one with bounces sets off either way, as the seed says.
- Its landing is drawn from the seed, uniformly over the floor, never on a wall and more than 88 pixels (a basket and a ball) from where the basket's centre is as it fires, so the basket always has to move to catch it.
- The basket is 64 pixels wide and starts in the middle.
  Each step it moves toward the mouse's last x position, at most 12 pixels, so it crosses the court in about 2.2 s.
- A ball is caught when its centre lands within 32 pixels of the basket's centre, inside the basket.
- Everyone plays seed 5, set in `game.json`.

## What a player sees

A quiet court in a few colours: a dark room, amber balls and a teal basket.
The HUD gives the seconds left at the top right, since the 60 s limit is the only pressure.
A row of lights on the launcher fills until it fires, and its barrel swings the way the ball flies and kicks back as it fires.
A flying ball spins the way it rolls.
Its shadow on the floor widens as it comes down.
It squashes for 3 steps against a wall it strikes, the wall lights there, and sparks fly back into the court.
A caught ball makes the basket dip and spring back with a burst of sparks, and stays in it, dimmed.
A missed ball raises dust, hops twice off the floor in grey and rolls on the way it was going.
The basket's rim leans the way it moves.
Five dots under the floor show each wave as cleared or still to come.
At the end, a panel gives the balls caught.
Every effect is a fixed table of whole pixels by age in steps, so it changes nothing in the rules and every browser draws the same frame.
Text is the Nunito font baked into the script as pixels, and every shape is opaque whole-pixel rows, drawn into a pixel buffer.
The balls alone use the two amber colours, which the oracle looks for: sparks, dust and caught balls have colours of their own.

## Performance

The score is the waves cleared, so 5 when all five are cleared, and a miss costs only time.
Performance is 0.01 for the first catch, then 0.03, 0.1 and 0.3 for clearing 2, 3 and 4 waves, and 1 for clearing all five.
Doing nothing scores 0: every ball lands away from the basket.
Guessing scores little: a basket parked anywhere catches at most one ball, one fired while it was still on its way there, which earns 0.01, and a basket sent to a random spot every 4.5 s catches only by luck.
Evaluation uses only this.

## Milestones

In order: the basket moving, a first catch, three caught, and all five waves cleared, the goal.
The goal is reached when the fifth ball is caught, which ends the episode, exactly when the performance becomes 1.
Doing nothing reaches none of them.

## Gameplay

The result's `gameplay` gives the balls `caught` and `missed`, the `near_misses`, misses whose centre landed within 64 pixels of the basket's edge, the `mean_landing_error_px`, the mean distance from a landing to the basket's edge, 0 for a catch, and the `raw_score`, the same as the waves cleared.
They tell a player that predicts badly, with large errors, from one that predicts well but moves the basket too late, with near misses.

## Oracle

[`oracle/solver.py`](oracle/solver.py) finds each flying ball by its amber colours and follows it from frame to frame.
Every ball falls the same curve in the same 4 s, so it takes the frames a ball has left from the rows it has fallen, and its sideways speed from the columns moved since its last bounce, then unfolds the walls to predict where it reaches the floor, and points the mouse at the landing of the ball that lands first.
It clears all five waves on every seed tested.
