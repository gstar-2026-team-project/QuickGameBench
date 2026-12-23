# Orchard Slash

A seeded fruit-slicing game.
Volleys of fruit are thrown up over an orchard and fall back, and the player holds the left mouse button and drags a blade through them, steering round red-X bombs.
A single finger also controls the blade on a touchscreen.
Its rules are in [`orchard-slash.js`](orchard-slash.js) and [`game.json`](game.json), and the brief introduces the controls.
It comes from `environments/orchard-slash/` in the [realtime-interface](https://github.com/gstar-2026-team-project/realtime-interface) repository.
Its art and the code that draws it come from the same repository's `environments/shared-art/`: [`storybook.js`](storybook.js) composes the frame, [`font/serif.js`](font/serif.js) is the Crimson Text font as pixels, under the licence in [`font/OFL.txt`](font/OFL.txt), and [`vendor/fast-png.js`](vendor/fast-png.js) decodes the images, a bundle of fast-png 7.0.1, iobuffer 6.0.1 and pako 2.2.0, under the licences beside it.
[`assets/sheets.js`](assets/sheets.js) holds the orchard backdrop and the sprites as PNG data, so the page needs no separate image files.

## Rules

Positions are whole sixteenths of a pixel, so the game is exact on every machine.
- One step is 1/24 s, and a round ends after 60 s (1440 steps), or at once on a win.
- A volley launches every 69 steps from step 1. The stages are one fruit, two, two with a bomb, three, then three with a bomb.
  Each stage repeats with a fresh layout until one held swipe cuts every fruit without touching a bomb.
  The stage counter shows the swipe needed to clear it.
  A bomb that spoils the attempt prompts a retry.
- Each fruit is an orange, a lemon, a pear or a plum, at random, which makes no difference to the rules.
- Everything falls by 1.25 pixels a step faster every step, and leaves once it falls below the canvas.
- Each volley has a seeded centre, launch height and sideways drift of up to 2 pixels a step.
  The peaks cycle low, middle and high (around y = 520, 385 and 245, each give or take 38), never higher than y = 152.
  In a volley of three, the outer fruit fly a little faster and a little slower than the middle one.
- The middle fruit of three starts 155 pixels below or above the others, so its arc runs about that far below or above theirs, and the bomb flies with it, 46 to 50 pixels from it toward the other two, inside the bend.
- A press places the blade immediately. Drag with the left button or a finger to cut along the full path through release.
  The blade follows each pointer sample, including bends within a frame.
- Each step, the line the blade moved along is tested against everything as it was last drawn.
  It slices a fruit within 32 pixels of the fruit's centre and hits a bomb within 26 pixels of the bomb's centre, and the fuse is harmless.
  Several things on one line are cut in order along it.
- Harvest points recorded for analysis:

| Event | Points |
|---|---|
| A fruit sliced | +1 |
| A further fruit of the same volley, on the same stroke, within 10 steps of the last one | +1 bonus |
| A bomb hit | −3 |

- Harvest points stay at or above zero.
  A release, a bomb or a fruit of another volley ends a chain of bonuses.
- A clean final-stage triple wins: all three fruit of one Stage 5 volley sliced on one held stroke that touches no bomb.
  A bomb anywhere on that stroke spoils it, even on the very line that cuts the third fruit.
- Everyone plays seed 5, set in `game.json`.

## What a player sees

Above the orchard, the HUD shows the stage, its swipe instruction and the time remaining.
The fruit and the bombs, an octagonal sign with a red X and a lit fuse, fly over it.
The blade is a small cross, and its cuts leave a short cyan trail.
A sliced fruit falls apart in two halves, and a bomb hit produces a burst.
The results card shows “You win!” or “Time's up.” and the number of stages cleared.
The art is painted at the canvas's own resolution, and `storybook.js` copies it into the frame with its own integer arithmetic, soft edges included, rather than the browser's drawing, so every browser shows exactly the same pixels.

## Performance

Score counts completed waves, from zero to five.
Performance is 0.01 for clearing the single-fruit wave, then 0.03, 0.1 and 0.3 for clearing waves 2, 3 and 4, and 1.0 for all five.
A miss or bomb leaves earlier clears intact.
The game ends with a win or timeout and the number of stages cleared.
The game also records the current stage, cleared stages, harvest points, fruit cuts, bonuses and bombs.

## Milestones

Each milestone records the frame on which its stage was cleared.
Clearing the fifth wave ends play immediately.

## Oracle

[`oracle/solver.py`](oracle/solver.py) plays from the frames alone.
It finds the fruit by the colours of their peels and the bombs by their red X, follows each from frame to frame, and fits its flight, a parabola under the game's gravity.
A middle fruit is partly behind its bomb, so it places that fruit 48 pixels beyond the bomb, with which it flies in step.
It plans straight swipes through singles and pairs, and steers from one outer fruit round the far side of the middle one to the other, away from the bomb.
It simulates its own deliberately spaced 36-pixel inputs against the predicted flights and picks the press, the direction and the detour that keep the widest margin from each fruit's edge and the bomb, even if its actions land up to two steps late.
It rests a step after the press, and sends each later turn once the frame shows the blade's cross where the last one ended.
