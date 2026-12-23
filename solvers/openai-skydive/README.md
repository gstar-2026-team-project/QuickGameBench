# openai-skydive

Skydive, OpenAI's agent for the Mac, on gpt-6.1-terra, plays the games on the exam as a person does.
It cannot be scripted reliably, so it has no code and no Harbor task: a person sets it going.

## Run

1. Start Skydive.
2. Clear its memory, so it plays with nothing kept from earlier games.
3. Have it play the games on https://quickgamebench.com/exam/, under a name for the sitting, such as `Skydive-4`.

The exam gives the 20 games one after another, in an order the name fixes.
A reload skips to the next game, and the one it cut short scores 0, so it must not reload.
At the end the page's address, `?results=<sitting>`, names the sitting.
`harbor/exam_rows.py` writes Skydive's row, on the site's leaderboard alone, from its sittings, each a play of the games, as [`harbor/README.md`](../../harbor/README.md#dataset-and-leaderboard) says.
Its trace of a game is the game's recording, which the team view, https://quickgamebench.com/recordings/?all, lists with the team's passcode.
