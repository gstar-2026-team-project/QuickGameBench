# Recordings

The game server (`server.py`) records every game it runs.
Locally they go to `~/.realtime-framework/recordings/`, outside the repository, and the server's `--recordings` sets another folder.
In a Harbor task the engine writes them to `/recordings` in its container.

People's games on GitHub Pages have no game server, so the player records them itself, in this same format, and streams each game's seed and actions to the logging endpoint at https://recordings.quickgamebench.com as it is played.
The endpoint keeps the seed and actions alone and does nothing with a game once it is stored, so its frames are drawn only when someone renders it, below.
The endpoint is a Cloudflare Worker, [`deploy/recordings/`](../deploy/recordings/), which keeps each game as a folder in the Cloudflare R2 bucket `realtime-framework-games`, as [deploy/README.md](../deploy/README.md) describes.
It has no pages: the site's page of recordings, https://quickgamebench.com/recordings/ ([`recordings/index.html`](../recordings/index.html)), asks it for the games and shows them.
- A game's recording, https://quickgamebench.com/recordings/?id=<id>, opens for anyone with its address: its id, which ends in a random part, is all it needs.
  It shows without the browser the game was played in, which would show every other game played there, but to that browser and the team.
- The list on the page is the games played in the visitor's own browser, by the random id the player keeps there and sends with every game, below.
  The site's page brings that id to the endpoint, as `?player=<id>`, from the browser it is opened in, and the end of a game leads to the game's recording there, as the exam's table leads to each of its games.
  With `?all`, the list is the team's view: every game, each with the first 8 characters of its browser's id, once the page is given the team's passcode, which the endpoint checks, and which the page asks for every time it is opened and keeps nowhere.
  Only that list needs the passcode.
  The endpoint's own address, https://recordings.quickgamebench.com, is not a website, and the addresses of the pages it once had send a browser on to the site's list or game.
- With `?username=<name>` in the page's address, the page also sends that name, at most 32 characters, as `username`.
  No name counts on the humans' leaderboard, whose runs are picked by hand, as [`leaderboard/humans/README.md`](../leaderboard/humans/README.md) says.
- The exam, https://quickgamebench.com/exam/, plays every game in turn under the name its player enters, and with `?exam=<id>` its page also sends the sitting's id as `exam`.
  Once the sitting is over, its page's address is its end's, `https://quickgamebench.com/exam/?results=<id>`, which opens its games and their recordings in any browser, as the endpoint shows a sitting's games to anyone who brings its id, without the browser they were played in.
  A run played there can be picked for the humans' leaderboard as one played anywhere else can, and Skydive's are not on it.
- The page for a game lists every action taken in it, each at its time, the milestones it reached, and each note's latency if the game reports it, with links to download its `meta.json` and `actions.jsonl`.
- The endpoint keeps only people's games, of any game, so a new game needs no redeploy, with numbers where numbers belong, within size limits that it enforces before reading a whole upload, from at most 20 games a minute per address, and lists them at `/games`, each with its id, game, time received, score, performance, length, player id and name, which the site's page lists, with times in the viewer's own time zone.
- The player sends the game's start, then each second a part with the actions since the last, and then its end, with every action and what the game ended on, a few tens of kilobytes in all.
  The start answers with the game's id and a key that every part and the end must bring.
  The endpoint answers each of them as soon as it has read it, and checks the key and stores what it brought after answering, so saving a game takes one small request.
  It takes at most 120 parts a minute from one address, each 64 KB at most, as a second of actions is a few KB, and 60 lists of games a minute.
  Pages loaded before the player sent only actions still send frames, with a whole game or a streamed one, and the endpoint keeps their actions and drops the frames.
- The player sends no frames, and the endpoint draws none: the games are deterministic, so a game's seed and actions redraw every frame.
  To see a game's frames, render it with `framework.replay`, below, on a computer with the repository, from its page's address or from a folder holding the `meta.json` and `actions.jsonl` its page downloads.
  The site's team view shows that command on each game's page.
  It renders the game as it is in the checkout and checks the score it ends on, so a game changed since it was played is rendered from a checkout of the version it was played on.
  Games stored before 20 December 2026 keep the frames they came with, or that the endpoint drew for them on Cloudflare from 15 December, in the bucket, where they stay, neither shown nor served.
- The game keeps time while its page is out of view, as a game cannot be paused: the player steps it on a timer as well as on the browser's animation frames, which a hidden page does not get, and catches up on the steps a page the browser froze missed.
- A page closed during a game, or while it is being saved, sends what it still has as the game's end, and the endpoint puts the game together from the parts it has.
  A game that had not ended is marked as `left`, with no performance, and the lists show it as left early.
  A game whose page never sent its end, such as one in a browser that crashed, is never listed.
- Every file of a game is written once and never changed: `private.json`, a streamed game's parts in `parts/<n>.json`, then the actions, then `meta.json`, and last its index entry, `all/<id>`, holding the game's line in the list, so a game is listed only once it is complete.
- Deploy it with `(cd deploy/recordings && npx cf deploy)`, as [deploy/README.md](../deploy/README.md) describes.
- `?log=off` in the page's address turns logging off, and `?log=<url>` sends games to a local endpoint, on `localhost` or `127.0.0.1`, and to no other, so a link cannot send a person's games, their browser's id or the team's passcode anywhere else.
  The site's page of recordings and the exam take `?log=` the same way.

The repository keeps none, apart from the actions of the homepage's replays in [`replays/website/`](../replays/website/README.md): runs worth sharing are uploaded to the Harbor Hub, where each trial keeps its recording in `verifier/recording/`.
The [leaderboard](https://hub.harborframework.com/datasets/gstar-2026-team-project/quick-game-bench?tab=leaderboard) links to the runs it ranks.

## Viewing

On the Harbor Hub: a trial's verifier tab lists `recording/`, with the kept frames as PNG files.
Locally, the game server writes an interactive `viewer.html` into each finished recording folder (skipped under `--engine-only`), and any recording, solver trace, or Harbor job folder can be rendered manually with:

```sh
python -m framework.viewer <path-to-recording-trace-or-job>
```

Any recording, a Harbor trial's, a logged game's page or a folder with the `meta.json` and `actions.jsonl` that page downloads can also be played again, every frame redrawn from its seed and actions and checked against any frames it kept and the score it ended on, as a GIF, or a WebP for a path ending in `.webp`, that plays in real time:

```sh
uv run python -m framework.replay <recording-trial-or-page> <out.gif>
```

## Format

Each recording is a folder, `<id>/`, where the id is the start time in UTC, the game and a random suffix.

| File | Contents |
|---|---|
| `meta.json` | Game, solver, the game's brief, seed, start and end time (Unix seconds), score, number of frames, frames that ran late, frame format and size, `milestones`, the frame each of the game's milestones was first reached or null, the game's `latency` and `gameplay` if it reports them, for a finished game `result`, the result the game published when it ended (`score`, `performance`, `frames`, `milestones`, and `latency` and `gameplay` where it reports them, see [games/REQUIREMENTS.md](../games/REQUIREMENTS.md#result)), with its `performance`, from the game's `performance.js`, also on its own (recordings made before games stopped defining a reward also have a `reward`), `pauses`: `{"frame": n, "paused": true or false}` for each pause and resume, where frame `n` is the first frame paused, or playing again, and for a person's game whose page was closed before it ended, `left`: true. |
| `actions.jsonl` | One line per non-empty action or note: `{"frame": n, "action": {...}, "notes": "..."}`, where frame `n` is the frame the action produced. Notes come from the solver and never reach the game. |
| `frames.jsonl` | One line per kept frame: `{"frame": n, "score": ..., "done": ...}`. A person's game has none, and no `frames/` either: the endpoint gives only its meta and actions. |
| `frames/<n>.png` | The kept frames, exactly as the game drew them, as indexed-colour PNG when a frame has at most 256 colours, as the games' flat drawings do: about 3–4 KB each. |

A frame is kept when it is the last one on screen before an action applies, which is what the player saw when acting, unless another frame was kept shortly before: within 6 frames for a key or mouse-button press or release, and within 18 frames for a cursor move.
An action recorded at frame `n` keeps frame `n - 1`.
Frame 0, the start before any input, is always kept, and does not delay the next.
While the game is playing, a frame is also kept when none has been, frame 0 included, for 10 seconds, 240 frames, though no action came.
The frame a finished game ends on, with `done` true, is always kept.
Escape, which pauses and resumes every game, always keeps its frame, whatever the cooldown, and so does a step, which plays one frame while paused.
A step appears in `pauses` as playing for that one frame.
Frame numbers count every frame sent, paused or not, so to replay a game, skip the paused frames listed in `pauses`.
So a minute of play keeps at most 240 frames besides the first and the last, and a game with no actions keeps frame 0, one every 10 seconds and the frame it ends on.
The games are deterministic, so the seed and the actions are enough to regenerate every frame exactly.
