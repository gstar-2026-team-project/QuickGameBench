# Balloon Guard

Move with Up and Down.
Fire with Space.
Dodge incoming rocks.

The basket carries two arrows.
After the second shot, both arrows reload together in 1.5 seconds, including across wave changes and retries.
The gold bar under the arrows shows reload progress.

Pop every balloon in a wave to clear it.
A balloon that escapes brings back the entire group, including balloons already popped on that attempt.
The same 60-second clock and three-heart supply carry through every wave and retry.

An escaped carrier climbs behind the basket and waits on the lowest free rung.
The rail has four rungs, and the raccoons stay through wave clears and retries.
Once all four rungs are occupied, further escapes still restart the wave.
A raccoon raises its paw when you pass its rung, then swipes at that height one third of a second later.
Keep moving to slip past it.
After a miss it waits for your next pass.
Losing a heart to a swipe or a rock clears all four rungs, including raccoons still climbing.

| Wave | Balloons, in arrival order | Who throws rocks |
|---|---|---|
| 1 | One near | None |
| 2 | One near, one far | None |
| 3 | One far | The far carrier |
| 4 | Two far | Both carriers |
| 5 | One near, two far | All three carriers |

Each armed carrier can throw once per attempt.
Carriers take turns, with one rock in flight at a time.
A rock aims at the basket's height when thrown and travels seven horizontal pixels per tick at 24 ticks per second, along a straight or gently curved path.
Each hit costs one heart.
Clearing wave five, losing the last heart, or reaching 60 seconds ends the run immediately.

## Scoring

**Score** counts cleared waves, from 0 to 5.
**Performance** is 0.01 for popping the first balloon, then 0.02, 0.03, 0.1 and 0.3 for clearing one, two, three and four waves, and 1.0 for all five.
An idle run earns zero, clearing four waves earns 0.3, and clearing all five earns 1.0 with any number of hearts left.
Popping part of a wave earns no additional credit, including on a retry.
