# Summit Rush

Drive 2.34 km along a seeded alpine course past five bends and eighteen slower cars.
Four occupy the centre, including two between bends 1 and 2.
The other fourteen are staggered along the two sides.
Hold Up for gas, release it to brake, and steer using Left and Right.
Release steering after a lane change to straighten up.
Holding only gas keeps the car and camera facing ahead as the road curves away.
Yellow roadside chevrons mark approaching bends.
Steering inward with gas recovers a stopped car from the shoulder.
Turns 2, 3 and 5 are 135Â° hairpins.
The deadline is 60 seconds.

## Score and performance

Raw score is the distance travelled in metres on the 2,340 m course.
The HUD displays whole metres, such as `1,170 / 2,340 m`.
Finish time is recorded separately when the car crosses the line.

Performance is 0.01 for passing the start gate, 16 m in, and 0.1 for passing the gate 790 m in.
Past the gate 1,550 m in, it is 0.3, rising evenly with the distance driven to 1.0 at the finish line, 2,340 m in, the goal.
The sections below cover the earliest entry and latest exit across seeds.

| Course section | Distance | Performance at exit |
| --- | --- | ---: |
| Start through the approach to bend 3 | 0 to 1,110 m | 0.100 |
| Bend 3 | 1,110 to 1,285 m | 0.100 |
| Straight to bend 4 | 1,285 to 1,560 m | 0.309 |
| Bend 4 | 1,560 to 1,760 m | 0.486 |
| Straight to bend 5 | 1,760 to 2,000 m | 0.699 |
| Bend 5 | 2,000 to 2,175 m | 0.854 |
| Finish straight | 2,175 to 2,340 m | 1.000 |

Credit for the distance past the gate 1,550 m in counts on a timeout too.
An idle run earns 0 and a finish on any frame through the deadline earns 1.
Results retain full precision until display.

## Oracle

The oracle estimates lateral position from the road edges, reads the speedometer and roadside chevrons, and uses the silhouettes of blue cars to choose a passing lane.
It reads only game frames and uses the advertised keys.
It changes its keys no more often than it must, so that a game server keeps few frames of its trial: gas off above 37 m/s and on again below 30 in the hairpins, and steering only once the car is 0.8 m off its line.
Its digit templates contain the speedometer's ten bitmap glyphs.
The raster font license is in OFL.txt.
