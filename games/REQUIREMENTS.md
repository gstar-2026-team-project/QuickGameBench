# Game requirements

What every game in `games/` must meet.
The design of a game is covered by the [game creation guide](https://docs.google.com/document/d/1rWp63kcodHQyGeAg80uFKnPCWS9S5iXYweyq30ujaDs/edit?tab=t.0), [`README.md`](README.md) shows how the games fit together, and [`CONTRIBUTING.md`](CONTRIBUTING.md#adding-or-updating-a-game) how to add or update one.

## The game

- **Realtime:** the game advances every step, whether or not the player acts.
- **Ends within a minute:** an episode ends on its own, with a time limit of at most 60 seconds, so a player who never acts still finishes.
- **Verifiable:** the game reports a raw score in its own units, such as rows cleared or notes hit, computed from the game state alone.
- Every result's performance is from 0.0 to 1.0.
- **No reward:** the game defines no reward, since a reward beside the performance was confusing.
  Defining the reward is the trainer's responsibility alone.
  The game still reports its metadata, its milestones and, where it has them, its latency and gameplay, for the trainer to draw on.
- The game never shows its performance, as a number or a percentage, while playing or when it ends, and neither does the player.
  The player's end screen says only that the game is over, with no raw score either.
  Outside the player, the homepage's game window shows a person their performance once the game is over, in its place among the human panel and the AI systems.
- A player who never acts gets a performance of 0.0.
- It has a `README.md`: what the game is and its performance rule.
  Markdown files are never copied into the game's Harbor task, so no agent reads it.
- It has an oracle, `oracle/solver.py`: a scripted solver that plays through the interface and reaches a performance of 1.0.
  It becomes the oracle of the game's Harbor task.
  On the Hub, each of its trials shows its steps, which `harbor/recording_trajectory.py` writes from the trial's recording before the job is uploaded.
  After uploading, visit a trial's page, `https://hub.harborframework.com/orgs/gstar-2026-team-project/jobs/<job>/trials/<trial>`, and check that it shows the steps rather than "This agent doesn’t record its steps in a format Harbor can read."
  If it says that, the trajectory was not written before the upload, and uploading the job again does not fix it, since an upload skips the trials the Hub already has: run the oracle again, write the new job's trajectories, and upload that job.
  Its decisions are a class, `Oracle`, whose `act(frame_index, frame)` returns the action to send, if any, so tests can step the game as fast as it runs, and its `play(url)` plays a game server in real time.
- Its brief, in `game.json`, is the only game-specific text any player gets, a person or an agent alike: the objective and the key controls, one idea per line, at most 3 lines of at most 10 words each.
  That is a limit, not a target: the shorter the better, and a brief that fits in one or two lines stays that short.
  Briefs written when the limit was 5 lines, listed in `test_games.py`, stay as they are until their game next changes, and then meet it.
  It never states the performance rule, or any formula or threshold behind it, as the `brief` row below says.
  The game sends no other text, and the details are discovered in the game ([game creation guide](https://docs.google.com/document/d/1rWp63kcodHQyGeAg80uFKnPCWS9S5iXYweyq30ujaDs/edit)).

## Design

The aim is games that people do well at and agents do not: a human's performance minus an agent's is as large as it can be.
So a game is designed for the person playing it.

- **People can reach 1.0:** a person who has learned the game can reach a performance of 1.0, not only the oracle.
  The game never leaves the player with no way out, such as a position on Sinking Floor where every move loses.
  Its randomness never makes the goal much harder to reach, as Clear Two limits the S and Z pieces.
- **Waves:** a game in waves or stages has a short sequence of them, about four or five, each a little harder than the last, such as Orchard Slash's one fruit, two, two with a bomb, three, and three with a bomb.
  A failed wave can repeat, or cost the player something such as a life, as long as no single mistake costs a perfect score.
- **No single mistake costs a perfect score:** a hazard can set the player back or cost them time or a life, but after any one mistake the player can still reach a performance of 1.0, as in Reef Keeper, whose goal needs only one of its three fish safe.
- **No text a person would not read:** the frame shows no fine print, no labels or names that play does not need, such as the game's own title, no caption that flashes by too briefly to read, such as "Nice", and no numbers on things that need none, such as lamps or circles to click.
  A hint drawn on the board must help a person as much as an agent, and is left out when it mostly helps an agent, such as "aim above the carrier shield".
- **Only what helps the player:** every number and indicator on the screen matches the game's current goal and helps the player act.
  So no counter left over from an old rule, such as "10/60" after Orchard Slash's goal became five waves, no tally or timer the player does not need, such as Summit Rush's "x/4 clean", and no indicator twice, such as two sets of hearts.
  Progress toward the goal may show, in the game's own units and never as its performance, such as the distance Summit Rush's driver has cleared.
- **Plain words:** any words, in the brief or on the screen, are everyday ones: "small fish" rather than "minnows", and "red fish" rather than "grouper".
- **What matters is plain to see:** the player can tell what is happening without reading anything.
  A loss of health shows clearly as it happens, a hazard such as a hole is drawn so it cannot be missed, and a move of two tiles shows as two steps rather than one slide.

## Files

| File | Required | Contents |
|---|---|---|
| `index.html` | yes | A page with one `<canvas id="screen" width="768" height="768">`, the shared `../result.js`, then `performance.js`, and the game's script. |
| `game.json` | yes | What the game says about itself, below. |
| `performance.js` | yes | How well the game went, for evaluation: the game's own function, as particular to the game as it needs to be, that turns the result of a finished game into a performance from 0.0 to 1.0. It sets `RealtimeResult.performance = result => ...`, where `result` has the result's `score`, `frames` and `milestones`, and its `latency` and `gameplay` where the game reports them, and it uses nothing else. It opens with a comment that says in words how it works out the performance, which the game's Harbor task page shows. Every result the game publishes has its performance from it, and the Harbor task's verifier, the leaderboard, the player and the recordings report it. |
| `thumbnail.webp` | yes | A frame from the middle of the oracle's game, at half size, which the list of games shows beside the game. `uv run python games/thumbnails.py <game>` makes it. |
| any other files | no | Scripts, images and fonts the game needs, loaded by relative paths. |

The game runs from these files alone, with the shared [`result.js`](result.js) beside them: no network requests beyond its own files, no build step, nothing loaded from other sites.
It is listed in `games/index.json`.
[`test_games.py`](test_games.py) checks every game against the rules here that a test can check, and a test beside each game, such as `test_clear_two.py`, checks what is particular to it, such as that its goal can be reached.

`game.json` has:

| Field | Required | Contents |
|---|---|---|
| `title` | yes | The game's name. |
| `brief` | yes | The only game-specific text any player gets: shown to people before they start, and given to agents when the game starts, the same text. The objective and the key controls, one idea per line: at most 3 lines of at most 10 words each, and as short as it can be, since the limit is not a target and fewer lines and words are better. `[Key]` marks a key, which the player draws as a key cap. It never states how a game is scored or graded: no performance rule, no formula, power, baseline or share, no threshold short of the goal that still earns something, no points or credit for any action, no time bonus, and not the words "performance" or "reward". Those are for evaluation, not for playing, and they live in `performance.js` and `score_not_for_agent_use` and in the game's README, which the Harbor task's page and the leaderboard draw on. Say what to do, not how it is marked: "Coat the whole pan with butter before time runs out", and never "1.0 for the whole pan, otherwise (coverage − 90%)²" or "Covering 90% earns partial credit". When a rule changes, the brief stays as it is unless the objective or the controls changed. |
| `description_not_for_agent_use`, `controls_not_for_agent_use`, `score_not_for_agent_use` | yes | One sentence each, shown on the game's Harbor task page. |
| `tags` | yes | What a person needs to play it, each `true` or `false`: `needs_keyboard`, the goal cannot be reached without the keyboard, `needs_mouse`, nor without a mouse, and `plays_on_phone`, it can be played to its goal with one finger on a phone's touchscreen, where the player turns a tap into a click and a drag into moves of the pointer. A game with keys and the pointer for the same thing, as Butter Pan has, needs neither. The player has no on-screen keys, so a game that needs the keyboard never plays on a phone, and one that draws its own buttons for the pointer, as Prism Vault does, does not need the keyboard. |
| `milestones` | yes | Fixed checkpoints of progress toward the goal, from easiest to the goal itself, which is last: a list of `{"id": ..., "description": ...}`, with a short id and one short sentence each. Each is computed by the game from its own state, so a result shows how far a player got even with a score of 0. They are about progress in the game, not hints, and are reported only in results, never shown during play. A player who never acts reaches none of them except perhaps the first, and the oracle reaches all of them, the goal no earlier than any other. |
| `seed` | no | The seed people and the game's Harbor task always play, so everyone gets the same game. Without it, people get a random seed and the task seed 0. |

`game.json` has no `reward`: the trainer alone defines the reward, from the metadata the game reports.

## Frames

- The game draws on the 768×768 canvas, and that canvas is the frame every player sees.
- One step advances the game by exactly 1/24 s of game time.
- Every browser draws exactly the same pixels for the same state.
  So the browser never decides a pixel's colour: the game draws opaque shapes on whole pixels, or works out each pixel's final opaque colour itself, smooth edges and blends included, with its own arithmetic, as Butter Pan does, and brings its own font as pixels (Clear Two has a built-in 5×7 pixel font).
  System fonts, the canvas's own anti-aliased lines and curves, its alpha blending, images it scales and WebGL can all differ between a Mac and Linux.

## Actions

The game receives one action per step, in this shape:

```json
{"mouse": [x, y] | null, "mouse_down": ["left"], "mouse_up": [], "keys_down": ["ArrowLeft"], "keys_up": ["ArrowLeft"]}
```

- `mouse` is the pointer position in canvas pixels, or `null` if it did not move.
- `mouse_down` and `mouse_up` list buttons pressed and released this step: `left`, `middle`, `right`.
- `keys_down` and `keys_up` list keys pressed and released this step, named as in the browser's `KeyboardEvent.key` (`" "` is Space).
- A game uses whatever subset of input it needs.
- A press and its release can arrive in the same step, so a press takes effect even if the key is already up again.
- Escape is reserved: the framework never passes it to the game.
  People cannot pause, since the player never sends it, and the player keeps a game running while its page is out of view.
  A local game server still pauses and resumes on it, for developing and debugging games: while paused it simply stops stepping the game, so games need no pause code, and a step message plays one frame.
  A Harbor task's engine never pauses.

## The step-mode contract

Opened as `index.html?mode=step`, the game does not run its own clock.
Instead it defines `window.realtimeEnv`, which the framework calls from headless Chrome:

| Member | Returns | Meaning |
|---|---|---|
| `fps` | `24` | |
| `size` | `768` | |
| `reset(seed)` | state | Start a new episode with this seed and draw its first frame. It returns no text: the framework gives every player the game's brief. |
| `step(action)` | state | Apply one action, advance 1/24 s and draw the frame. |
| `frameRGB()` | string | The whole frame as base64 RGB bytes (768 × 768 × 3). |
| `frameDelta()` | object or `null` | Optional. Only the rectangle that changed since the last call, `{x, y, w, h, rgb}`, or `null` if nothing changed. |

The state is `{frame, score, done, changed, milestones}`, optionally `latency` and `gameplay`, and `result` once done:
- `frame`: the number of steps since `reset`.
- `score`: the episode's raw score so far.
  The game's own code does not turn it into a performance: its `performance.js` does that, from the result, once the game is over.
- `done`: `true` once the episode is over.
  After that, steps change nothing.
- `changed`: `false` if the frame is identical to the previous one, so the framework can skip reading pixels.
- `milestones`: `{id: frame}` for every milestone in `game.json`, in the same order, where `frame` is the frame it was first reached, or `null`.
  All are `null` at `reset`, and once reached a milestone stays reached.
- `latency`: optional, a list of the game's own timing records, such as Circles's, one per note: `{"note": n, "kind": "circle" or "drag", "appeared": frame, "hit": frame, "frames": hit − appeared, "completed": frame}`.
  `appeared` is the frame from which a press on the note counts, `hit` the frame of the hitting click or, for a drag, of the press on its start circle that began it, and `completed`, for a drag only, the frame it was done.
  Each is `null` until it happens, and `hit`, `frames` and `completed` stay `null` for a missed note.
- `gameplay`: optional, any other numbers about the play worth reporting, `{name: number or null}`, such as Clear Two's `bottom_row_cells`, the cells filled in the bottom row, `bottom_row_cells_max`, the most it ever had, counted before any clear, `mouse_presses`, `key_presses`, `game_key_presses`, the presses of the keys it reads, `read_keys_used`, how many of those keys were used, and `click_share`, the share of presses that were clicks, null with none, Circles' `first_hit_frames`, the frames from the first note showing to its hit, and Summit Rush's `finish_seconds`, null until the finish.
- `result`: the game's result, below, from the step that ends the episode on.

### Result

Required: when the episode completes, the game publishes its result, for the framework and RL trainers, so a trainer reads it straight from the game.
These rules come from the [game creation guide](https://docs.google.com/document/d/1rWp63kcodHQyGeAg80uFKnPCWS9S5iXYweyq30ujaDs/edit?tab=t.0).
From the step whose state has `done` true, the state has `result`, and before that it has none.
It stays the same on later steps, until the next `reset`.
It has these fields:
- `score`: the final raw score.
- `performance`: the game's `performance.js` applied to the rest of the result.
- `frames`: the number of steps the episode took, the state's `frame`.
- `milestones`: `{id: frame or null}`, as in the state.
- `latency` and `gameplay`: as in the state, where the game reports them.

It has no `reward`.
The trainer alone defines the reward, from the score, the milestones, the latency and the gameplay.
So the performance follows exactly from the result's own fields, by the game's `performance.js`, which stays its only source.
The game loads its `game.json` in step mode before it defines `realtimeEnv`, so `reset` and `step` stay synchronous, and the shared [`result.js`](result.js) does the loading and computes the result.
The result is for machines only: people playing see none of it, not even the performance, since the player's end screen says only that the game is over.

The framework carries `milestones`, `latency`, `gameplay` and `result`, with the result's `performance` also on its own, into every record: the recording's `meta.json`, the Harbor verifier's `stats.json` and the logs viewer.
None of it reaches a solver: the server's end message says only that the game is over.
The verifier scores a game by the performance in its result.

A game prepares everything before it starts, so play never waits on it: from the start of loading its page until it defines `realtimeEnv`, and its first `reset`, take at most 200 ms together.
After that, every `step`, the first included, takes at most 10 ms, about a quarter of the 41.7 ms a frame has.
Reading pixels out of the browser is the expensive part, which is why `changed` and `frameDelta()` exist.
Games may also expose `frameDeltaBytes()` with the same rectangle and an RGB `Uint8Array`.
Both delta methods advance the same frame history, including when the engine primes it after reset.
The headless engine requests `mode=step&output=rgb`.
A game that renders into its own pixel buffer can omit presenting that buffer to a canvas in this mode.
For these games the browser driver can send actions and receive lossless RGB rectangles over a private loopback connection, keeping bulk pixels off the browser automation channel.

## Determinism

- The same seed and the same actions give the same frames, on any machine.
- The game uses a seeded random generator (Clear Two uses mulberry32), never `Math.random()`.
- It never reads the clock (`Date`, `performance.now()`) in step mode.
  Time is the step count.
- To check, compare `/api/frame-hashes/<game>?seed=5` on two local servers, for example on a Mac and on Linux: the checksums must match.

## Human play

- Opened without `?mode=step` from a web server, the page loads the player in its place, `../player.js`, which then runs the game in step mode.
  So `games/<game>/` is where people play it.
  The player streams it from the server or, on GitHub Pages, runs it in the browser.
- Opened as a local file, the game may run directly with its own 24 fps clock, for development.
