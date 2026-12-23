# Agent instructions

## Markdown

In Markdown files, start each sentence on a new line.
Sentences in the same paragraph stay in the same block, with no blank line between them.
Do not use semicolons in prose.

## Games

Before changing anything in `games/`, read "Adding or updating a game" in `games/CONTRIBUTING.md` and the whole of `games/REQUIREMENTS.md`, its Design section included, and read both again before reporting.
Give a subagent that changes a game the same files to read, since it knows only what its brief tells it.
End the report with each step's number and what was done for it, or why it was skipped.

## Harbor

Upload every job to the Harbor Hub as soon as it finishes, publicly and under `--org gstar-2026-team-project`, without asking the owner first.
Update the leaderboard from it the same way, without asking: the Hub's rows, `harbor/leaderboard-rows.yaml` and `leaderboard/rows.json`, committed and pushed.

## Reporting

When a change affects anything that can be opened in a browser, end the report with the full URL of every affected page: on GitHub Pages, on the local server and on the Harbor Hub.
Give each URL as a complete link, not a path, so it can be opened directly.
