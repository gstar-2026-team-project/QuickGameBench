# Reef Keeper

Protect the three clownfish for 43 seconds by tapping the approaching sharks.
Its twelve waves come in three stages of four.
Waves 1 to 4 send one plain shark each, waves 5 to 8 one shark each, where waves 5 and 7 send a shark marked 2, and waves 9 to 12 send pairs from opposite sides, one of them marked 2.
A shark marked 2 needs two taps.
A missed pulse takes one second to recharge.

## Score

Score counts defense points, up to 16.
Each fully repelled shark earns one point.
If a fish survives to frame 1,032, the school earns all 16 points, including after one or two bites.
Losing the third fish ends the game with the points earned so far.
The result also gives the actual numbers of sharks repelled and fish surviving.

## Performance

Performance is 0.01 for sending the first shark away, then 0.1 and 0.3 for a fish still safe when wave 5, the first shark marked 2, and wave 9, the first pair, come, and 1.0 for a fish safe until the tide turns, the goal.
So each stage cleared with a fish left counts, and the last stage, the pairs, earns a flat 0.3 until the goal, since the game records no progress inside it.
An idle run loses its three fish to the first three sharks and earns 0.

## Milestones

In order: the first shark sent away, wave 5 reached with a fish safe, wave 9 reached with a fish safe, and the tide finished with at least one fish, the goal, at frame 1,032.
Every shark of the waves before has been sent away or has caught its fish by the time the next wave comes.
Doing nothing reaches none of them.
