"""Write the humans' leaderboard, leaderboard/humans/rows.json, from the panel's runs in leaderboard/humans/runs.json.

    uv run python leaderboard/humans/rows.py
    uv run python leaderboard/humans/rows.py --clear <game> [<game> ...]

The panel is the people the team asked to play every game, participant-a to participant-e, and runs.json is it: for each
of them, the run picked for each game, by its id on the logging endpoint (deploy/recordings/). Nothing else counts, so a
run is on the leaderboard only once it is written there by hand, and no one's name is kept anywhere.
Run it from the top of the repo after changing runs.json or a game's performance.js, and commit rows.json: the page shows
what rows.json holds and never reads the games itself.
Each run has its performance worked out again, by its game's performance.js as it is now, from the result its recording
keeps in meta.json, through games/performance_of.mjs, so a changed performance function scores every run. A run that did
not finish scores 0. A game's files open for anyone with its id, so this needs no passcode.
--clear drops a changed game's runs from runs.json, as games/CONTRIBUTING.md says to once the changed game is pushed,
since they were played on the old game: its column stays empty until runs of the new game are picked for it.
A row has the run picked for the person on each game, and the mean of those, as a solver's row averages over the games
it has. Rows with the same performance share a rank, and among them, whoever has more games comes first.
Above them, the average: on each game, the mean of everyone's run, and the mean of those.
"""

import argparse
import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENDPOINT = "https://recordings.quickgamebench.com"  # the logging endpoint, which lists every game with the team's passcode
PAGES = "https://quickgamebench.com/recordings/"  # where a game's recording is shown
RUNS = ROOT / "leaderboard" / "humans" / "runs.json"  # the panel: each participant's run of each game
OUT = ROOT / "leaderboard" / "humans" / "rows.json"
# Each renamed game's old name, which the games people played under it still have, to its name now (games/index.json).
RENAMED = json.loads((ROOT / "games" / "index.json").read_text()).get("renamed", {})


def fetched(path: str):
    """A JSON file of the logging endpoint, such as a game's /games/<id>/meta.json, which its id opens, or /games, every
    game, which needs the team's passcode, taken from RECORDINGS_PASSCODE when it is set."""
    passcode = os.environ.get("RECORDINGS_PASSCODE")
    # Without the passcode, the list is the games of the browser a request brings, and this brings none: no games.
    if path == "/games" and not passcode:
        raise SystemExit("the list of every game needs the team's passcode: set RECORDINGS_PASSCODE to it")
    # Cloudflare turns away Python's own User-Agent, as a bot's, before the endpoint sees the request. The passcode goes
    # in a header, never in the address, which logs keep.
    headers = {"User-Agent": "realtime-framework leaderboard/humans/rows.py", **({"Authorization": f"Bearer {passcode}"} if passcode else {})}
    request = urllib.request.Request(f"{ENDPOINT}{path}", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 403:
            raise SystemExit("RECORDINGS_PASSCODE is not the team's passcode") from error
        raise


def recording(game_id: str) -> str:
    """The address of a game's recording on the site, which its id opens for anyone."""
    return f"{PAGES}?id={game_id}"


def game_of(recording: str) -> str:
    """The id of the game that a recording's address on the site opens."""
    return urllib.parse.parse_qs(urllib.parse.urlsplit(recording).query)["id"][0]


def scored(ids: list[str]) -> dict[str, float]:
    """Each run's performance, by its game's performance.js as it is now on the result its recording keeps, and 0 for a
    run that did not finish."""
    metas = list(ThreadPoolExecutor(8).map(lambda game_id: fetched(f"/games/{game_id}/meta.json"), ids))
    finished = [{**meta, "milestones": meta.get("milestones") or {}} for meta in metas if meta.get("done")]  # none in a run from before games reported them
    lines = "".join(json.dumps({"game": RENAMED.get(meta["game"], meta["game"]), "result": {k: v for k, v in (meta.get("result") or meta).items()
                                                                                         if k in ("score", "frames", "milestones", "latency", "gameplay")}}) + "\n"
                    for meta in finished)
    out = subprocess.run(["node", str(ROOT / "games" / "performance_of.mjs")], input=lines, capture_output=True, text=True, check=True)
    performance = dict(zip((meta["id"] for meta in finished), map(float, out.stdout.split())))
    return {game_id: performance.get(game_id, 0.0) for game_id in ids}


def rows(runs: dict[str, dict[str, str]], performance: dict[str, float], games: list[str]) -> list[dict]:
    """The panel's rows, from each participant's runs of the games in games."""
    people = []
    for player, picked in runs.items():
        played = {game: {"performance": performance[picked[game]], "recording": recording(picked[game])} for game in games if game in picked}
        if played:
            people.append({"player": player, "browser": False, "games": played, "played": len(played),
                           "performance": round(sum(g["performance"] for g in played.values()) / len(played), 6)})
    people.sort(key=lambda row: (-row["performance"], -row["played"]))
    return [{"rank": 1 + sum(other["performance"] > row["performance"] for other in people), **row} for row in people]


def average(ranked: list[dict], games: list[str]) -> dict | None:
    """The row at the top: on each game, the mean of the performances of everyone who has a run of it, with how many
    people that is, and the mean of those, as any row's performance is the mean of its games."""
    means = {}
    for game in games:
        runs = [row["games"][game]["performance"] for row in ranked if game in row["games"]]
        if runs:
            means[game] = {"performance": round(sum(runs) / len(runs), 6), "people": len(runs)}
    if not means:
        return None
    return {"performance": round(sum(mean["performance"] for mean in means.values()) / len(means), 6), "played": len(means), "games": means}


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the humans' leaderboard from the panel's runs in runs.json.")
    parser.add_argument("--clear", nargs="+", default=[], metavar="GAME", help="drop these changed games' runs from runs.json")
    games = json.loads((ROOT / "games" / "index.json").read_text())["games"]
    clear = parser.parse_args().clear
    if unknown := [game for game in clear if game not in games]:
        parser.error(f"not in games/index.json: {', '.join(unknown)}")
    runs = json.loads(RUNS.read_text())
    if clear:
        runs = {player: {game: run for game, run in picked.items() if game not in clear} for player, picked in runs.items()}
        RUNS.write_text(json.dumps(runs, indent=1) + "\n")
    ids = sorted({run for picked in runs.values() for game, run in picked.items() if game in games})
    columns = [{"name": game, "title": json.loads((ROOT / "games" / game / "game.json").read_text())["title"]} for game in games]
    ranked = rows(runs, scored(ids), games)
    site = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "games": columns, "average": average(ranked, games), "rows": ranked}
    OUT.write_text(json.dumps(site, indent=1) + "\n")
    print(f"{OUT.name}: {len(site['rows'])} people, from {len(ids)} runs")


if __name__ == "__main__":
    main()
