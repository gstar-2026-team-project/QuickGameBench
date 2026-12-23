# The slides' GIFs

[`slides.py`](slides.py) makes three GIFs for slides beside itself, in the homepage's light colors on white, at twice the homepage's size so a slide can show them large and still sharp.
Under each replay are its player and the latest thing it output or did, as it comes.

```sh
uv run python replays/assets/slides.py
```

It replays each game afresh, as [`framework/replay.py`](../../framework/replay.py) makes the homepage's replays, at 672 pixels and 12 frames a second, into a temporary folder that goes once the GIFs are written.
Its recordings, listed in `RECORDINGS` in `slides.py`, are games played on the site, from the logging endpoint, and Qwen4-35B-A3B-FP8's trial on the Harbor Hub, which it fetches with `harbor trial download`.
The leaderboard is the homepage itself, served from this checkout in a headless browser, so its GIF follows `leaderboard/rows.json` and `leaderboard/humans/rows.json` as they are here.
It draws its text in the Mac's own fonts, SF Pro and SF Mono, as the homepage's are on a Mac, takes about two minutes, and leaves only the GIFs, which `.gitignore` keeps out of the repository.

- `summit-rush-players.gif`, 1,448 by 1,926 pixels and about 45 MB: the first 20 seconds of Summit Rush, the games of [the homepage's replays](../website/README.md), in a grid of two rows of two with the top left empty, participant-c at the top right, over gpt-6.1-terra through `openai-skydive` and Qwen4-35B-A3B-FP8 through `local-inference`.
  All three come to the first bend at about 8 seconds, where Qwen runs off the road and stops for good at 262 m, Skydive stops and crawls along the road's edge to 408 m, and participant-c takes it and is at 755 m.
- `leaderboard.gif`, 2,144 by 754 pixels, 11 seconds and under 1 MB: the homepage's leaderboard, the human panel and the top five, each bar with its 95% confidence interval coming apart into a column for each game and going back together, as a click on a row does on the homepage, the bars shown for 3 seconds and the columns for 6.
- `skydive-failures.gif`, 1,448 by 2,000 pixels and about 12 MB: four failures of gpt-6.1-terra through `openai-skydive`, from its first sitting of the exam, the games its row on https://quickgamebench.com/leaderboard/ links to, 8 seconds of each, in a grid of two rows of two, each named by the skill its game asks for, with what it needed under it:

| Skill | Game | Seconds | What happens |
|---|---|---|---|
| Hand-eye coordination | Paddle Bounce | 20 to 28 | The racket follows the ball, and the ball lands beside it, twice. |
| Failure recovery | Summit Rush | 7 to 15 | It brakes into a bend, stops at 292 m, and stops twice more at the road's edge by 315 m. |
| Action chaining | Ledge Hop | 47 to 55 | It presses ▶ and Space together and lets go of Space a step later, so the hop is a short one that lands before a gap, and running on, it falls in. |
| Realtime thinking | Beam Up | 36 to 44 | Its beam lands between the sheep or beside one, three times, and takes none. |
