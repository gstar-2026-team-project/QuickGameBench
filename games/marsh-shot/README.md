# Marsh Shot

Click to shoot down the birds.
The round lasts 40 seconds.
Clear all five waves to win.

| Wave | Birds | Points for clearing | Total score |
| --- | --- | ---: | ---: |
| 1 | One slow, gliding bird | 5 | 5 |
| 2 | One fast | 10 | 15 |
| 3 | Two fast | 20 | 35 |
| 4 | One very fast | 25 | 60 |
| 5 | One very fast and one fast | 40 | 100 |

Each attempt lasts five seconds and gives you three shots.
Both birds in a pair must fall in the same attempt.
If a bird survives the third shot or the five seconds expire, the wave restarts immediately with the same flight paths, all birds and three fresh shots.
The round clock keeps running.
The screen shows the clock, the wave and the shots left, never the score.

## Scoring

**Score** counts points from completed waves.
Finishing a wave awards its points once.
Hitting just one bird in a pair earns zero additional points.
A retry preserves every point from earlier waves.

**Performance** is 0.01 for clearing wave 1, then 0.03, 0.1 and 0.3 for clearing waves 2, 3 and 4, and 1 for all five.
An idle run earns 0, clearing the first three waves earns 0.1, and a full clear earns 1.

The game records when each wave was cleared.
The oracle tracks moving copper plumage in consecutive RGB observations.
