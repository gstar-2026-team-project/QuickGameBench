# The homepage's replays

The Sample replays on https://quickgamebench.com/: whole games, every frame, played once at their own speed, redrawn by `framework/replay.py` from each recording's seed and actions as 336-pixel WebP files.
Summit Rush's are made with `--fps 12`, half the game's rate, as its scenery makes a WebP of every frame about twice the size of the others, and Paddle Bounce's have every frame.
Beside each replay is what its player did, which the homepage shows as the replay plays: for a model, `<replay>.outputs.json`, what it output, from its trace, at the frame each came out at, and for a player that keeps no outputs, Skydive or a person, `<replay>.actions.jsonl`, its recording's own `actions.jsonl`.

| Replay | Player and game | Recording |
|---|---|---|
| `summit-rush-skydive` | gpt-6.1-terra through `openai-skydive`, on the exam: 1,253 m of 2,340, performance 0.1 | [On the site](https://quickgamebench.com/recordings/?id=20261215-112327-summit-rush-58d9cc) |
| `summit-rush-qwen` | Qwen4-35B-A3B-FP8 through `local-inference`: 262 m of 2,340, performance 0.01 | [On the Hub](https://hub.harborframework.com/orgs/gstar-2026-team-project/jobs/5f57db78-0293-4bb3-a669-5fda6b30b7f6/trials/8aa9f692-dd44-4ffa-8c82-147f8027aee2) |
| `summit-rush-human` | participant-c, of the human panel: the summit in 53 seconds, performance 1.0 | [On the site](https://quickgamebench.com/recordings/?id=20261215-231807-summit-rush-51d436) |
| `paddle-bounce-skydive` | gpt-6.1-terra through `openai-skydive`, on the exam: two bounces in a row, performance 0.03 | [On the site](https://quickgamebench.com/recordings/?id=20261215-111519-paddle-bounce-4a9792) |
| `paddle-bounce-qwen` | Qwen4-35B-A3B-FP8 through `local-inference`: no bounce, performance 0.0 | [On the Hub](https://hub.harborframework.com/orgs/gstar-2026-team-project/jobs/b44fb0d2-6457-4cd4-8ed2-8d4b4cef098e/trials/0fb5ffd3-59c5-4708-b8ea-bececb5efbc8) |
| `paddle-bounce-human` | participant-b, of the human panel: five bounces in a row in 9 seconds, performance 1.0 | [On the site](https://quickgamebench.com/recordings/?id=20261215-234635-paddle-bounce-1af5f6) |

## Making one again

```sh
# A model's game, from its trial on the Harbor Hub, with what it output
harbor trial download 8aa9f692-dd44-4ffa-8c82-147f8027aee2 -o trials
uv run python -m framework.replay trials/<trial> replays/website/summit-rush-qwen.webp --size 336 --fps 12 --outputs replays/website/summit-rush-qwen.outputs.json
# A game played on the site, a person's or Skydive's, from the logging endpoint, with its actions copied beside it
uv run python -m framework.replay https://recordings.quickgamebench.com/games/20261215-231807-summit-rush-51d436 replays/website/summit-rush-human.webp --size 336 --fps 12
curl -A replays https://recordings.quickgamebench.com/games/20261215-231807-summit-rush-51d436/actions.jsonl -o replays/website/summit-rush-human.actions.jsonl
```

A replay stops when the game has changed since it was played, so a changed game's replays are made again from games played on it as it is now.
[The slides' GIFs](../assets/README.md) replay the same games, so a game replaced here is replaced in `RECORDINGS` in [`../assets/slides.py`](../assets/slides.py) too.
