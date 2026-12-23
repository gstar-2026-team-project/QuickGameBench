# Tide Turn

Swim as the yellow fish in a single-screen reef.
Move the pointer or drag a finger to steer.
Your fish swims toward the last pointer position and eats smaller fish on contact once you have steered.
A round lasts up to 45 seconds at 24 steps per second.

## The food chain

Catch any five of the seven small fish to outgrow the striped fish.
Catch two striped fish to outgrow the red fish.
Pursue the same red fish that threatened you and eat it to win.
The fish retain their colors and markings as the player grows.
Larger neighbors can chase and smaller neighbors flee at close range.
When you outgrow the red fish it breaks away for 14 steps, leaving a short wake.
You can catch it as soon as that burst ends.
Extra prey leave room to miss a catch.

After the second small fish, the red fish faces your projected path and beats its tail for half a second.
It makes one 30-step rush along that heading, then resumes its nearby chase.

The fifth small fish starts the shark patrol.
A shadow and a label mark the entry side for 24 steps (one second).
One shark crosses the reef on a straight, seed-chosen course and leaves.
The next warning follows three to five seconds of clear water.
Catching the red fish wins immediately, including if the shark overlaps on that step.

Start with three hearts.
A hit by a larger fish or a passing shark costs one heart.
The pale wake marks 58 steps of protection.
Growth and credited bites survive a hit.
Losing the last heart or reaching the time limit ends the round with the bites already earned.
A catch on the last step counts.

## Results

| Field | Rule |
| --- | --- |
| Score | Number of goal bites, from 0 through 8.
Only the current species earns credit.
Each fish can be eaten once. |
| Performance | 0.01 for eating the first small fish, then 0.03 for the second, 0.1 for outgrowing the striped fish and 0.3 for outgrowing the red fish.
Catching the red fish gives 1.0. |

The game's `performance.js` turns the result into a performance, and the shared `result.js` in the parent directory publishes the full-precision result on the terminal step.
The result records the frames of the first bite, the second-bite rush warning, both growth transitions and the red fish catch.
These make it possible to locate the role changes in a replay.

## Play and verification

Open the game from the framework player and press Enter to start.
The benchmark uses seed 5.
Run `uv run python games/check.py tide-turn` from the framework root for the game and shared checks.
The pixel oracle steers using the visible meter and the fish in the frame.
