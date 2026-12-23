# Circles

An osu-style game with five notes, each shown again somewhere else until it is hit: two circles marked CLICK to click as their rings close, and three marked DRAG, whose ball is dragged along a path with arrows: a long straight one, one with a right-angled corner to go round, and an S, the last two shown a little at a time as their ball is dragged, and a drag let go of before its end shown again elsewhere.
The mouse only: the cursor and the left button.
Its rules are in [`game.json`](game.json), and the brief is the only text a player gets.

## Notes

Only one note is on screen at a time, a quarter of a second after the one before it is hit.
Its ring closes 2 seconds after it shows, or 2.75 seconds for the first note, which is bigger, and a press up to 1.25 seconds later still counts.
A drag must then be done within 2 beats, 1.5 seconds, or 3 beats for the bent drag and the S.
A note not hit by then shows again, at least 160 px from where it was, with as long to hit it as before, so the first note always has longer than the others.
The game ends half a second after all five are hit, or after 30 seconds.

| Note | What to do |
|---|---|
| 1 and 2 | Click the circle. |
| 3 | Drag the ball 300 to 360 px in a straight line, by any path. |
| 4 | Drag the ball along two legs of 180 to 240 px at a right angle. The ball follows the cursor along the path, and onto the second leg only once it is within its radius of the corner, so a drag straight across leaves the path. |
| 5 | Drag the ball along an S, two half circles of radius 120 turning opposite ways. The ball follows the cursor round the half it is on, at most a quarter turn a frame, so a drag straight across leaves it behind. |

Notes 4 and 5 show their path only 144 px ahead of the farthest their ball has been, so at first only a little past the start circle, with no end circle.
The rest shows as the ball is dragged along, and the end circle once the path reaches it.
Pressing alone shows no more.
Letting go before the end, or moving the cursor more than 110 px from the ball on the bent path or the S, loses the note: it shows again somewhere else, with its path hidden again.

## Performance

The score is the number of notes hit: 0 to 5.
Performance is 0.01 for hitting the first note, then 0.03 and 0.1 for 2 and 3 notes.
With 4 notes hit, it is 0.3, and 0.175 more for each of these that note 5 reached: its drag started (`fifth_pressed`), its ball dragged out of its start circle (`fifth_dragged`), and its path shown as far as its end circle (`fifth_end_shown`), so 0.475, 0.65 or 0.825.
It is 1.0 once all 5 are hit.
Evaluation uses only this.

## What the game reports

Beside the score, the result has the frame each milestone in `game.json` was first reached, from `clicked` to the goal, `all_notes_hit`, and a latency record for each note.
Its gameplay is `first_hit_frames`, the frames from note 1 showing to its hit, `first_press_distance`, the mean distance in pixels of the pressed notes' first presses from their centres, and `aimed_notes`, the sum over the notes of 1 for a first press within 100 px of the centre, 0.75 within 150, 0.5 within 200 and 0.25 within 300.
The game defines no reward: defining one is the trainer's responsibility alone, and it may draw on these.
