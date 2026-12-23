"""Score every row's trials on the leaderboard again, after games' performance functions changed, from the results they recorded.

    uv run python harbor/rescore_rows.py

Each trial keeps the result its game published, with its score, milestones and gameplay, in its verifier's stats.json.
Its performance is worked out again from that by its game's games/<game>/performance.js as it is now, through
games/performance_of.mjs, and an unfinished game scores 0, as tests/verify.py scores it. The trial's stats.json is read
from jobs/ where the trial is there, and else from the trial's archive on the Harbor Hub.
Only performance changes: each row's in harbor/leaderboard-rows.yaml, the mean of its games', each the mean of its plays', and in
leaderboard/rows.json each row's and each of its games', with the rows ranked again. Each row keeps its trials, cost,
type, effort and Job link, and update_rows.py updates the Hub's rows to match. The Hub keeps each trial's reward as its
verifier graded it, so a game's cell on the Hub shows the old performance until the game is run again on its new task.
Run it from the top of the repo.
"""

import glob
import json
import os
import re
import subprocess
import tarfile
import urllib.request

import yaml

from exam_rows import RECORDINGS, scored as recorded
from leaderboard_rows import SITE_ONLY, game_of

HUB = "https://ofhuhcpkvzjlejydnvyd.supabase.co"
KEY = "sb_publishable_Z-vuQbpvpG-PStjbh4yE0Q_e-d3MTIH"  # The Hub's publishable key, which anyone may use to read public data.


def read(path: str):
    request = urllib.request.Request(f"{HUB}{path}", headers={"apikey": KEY})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def stats(trial_id: str, local: dict[str, str]) -> dict:
    """The trial's verifier/stats.json, from jobs/ or, streamed until it is found, from the trial's archive on the Hub."""
    if trial_id in local:
        return json.load(open(os.path.join(local[trial_id], "verifier", "stats.json")))
    request = urllib.request.Request(f"{HUB}/storage/v1/object/authenticated/results/trials/{trial_id}/trial.tar.gz",
                                     headers={"apikey": KEY, "Authorization": f"Bearer {KEY}"})
    with urllib.request.urlopen(request, timeout=300) as response, tarfile.open(fileobj=response, mode="r|gz") as archive:
        for member in archive:
            if member.name.endswith("verifier/stats.json"):
                return json.load(archive.extractfile(member))
    raise FileNotFoundError(f"trial {trial_id} has no verifier/stats.json on the Hub")


ROWS, SITE = "harbor/leaderboard-rows.yaml", "leaderboard/rows.json"
old = yaml.safe_load(open(ROWS))["rows"]
site = json.load(open(SITE))
# A row on the site only, as SITE_ONLY in leaderboard_rows.py allows, is scored again too: from the trials its games link
# to, or from their recordings, for a row from the exam (exam_rows.py).
from_exam = lambda row: all(result["trace"].startswith(RECORDINGS) for result in row["games"].values())
alone = {(row["agent"], row["model"]): [result["trace"].split("/")[-1] for result in row["games"].values()]
         for row in site["rows"] if row["agent"] in SITE_ONLY and not from_exam(row)}
exam = {(row["agent"], row["model"]): {game: result["trace"] for game, result in row["games"].items()}
        for row in site["rows"] if row["agent"] in SITE_ONLY and from_exam(row)}
ids = [trial_id for trial_ids in [row["trial_ids"] for row in old] + list(alone.values()) for trial_id in trial_ids]
# In batches, as one request for every row's trials, with several plays each, is longer than the Hub takes.
hub = {trial["id"]: trial for at in range(0, len(ids), 200) for trial in read(f"/rest/v1/trial?select=id,task_name&id=in.({','.join(ids[at:at + 200])})")}
local = {}
for path in glob.glob("jobs/*/*/result.json"):
    trial_dir = os.path.dirname(path)
    if os.path.exists(os.path.join(trial_dir, "verifier", "stats.json")):
        local[json.load(open(path)).get("id")] = trial_dir

# Every finished trial's result, as its game published it, and its game's function on it, all at once.
results = {}
for trial_ids in [row["trial_ids"] for row in old] + list(alone.values()):
    for trial_id in trial_ids:
        recorded = stats(trial_id, local)
        if recorded.get("finished"):
            published = recorded.get("result") or recorded
            results[trial_id] = {"game": game_of(hub[trial_id]["task_name"]),
                                 "result": {k: v for k, v in published.items() if k in ("score", "frames", "milestones", "latency", "gameplay")}}
lines = "".join(json.dumps(entry) + "\n" for entry in results.values())
out = subprocess.run(["node", "games/performance_of.mjs"], input=lines, capture_output=True, text=True, check=True).stdout.split()
performance = {trial_id: float(value) for trial_id, value in zip(results, out)}

def by_game(trial_ids: list[str]) -> dict[str, float]:
    """Each game's new performance: its trial's, or the mean of its plays' where the row has several."""
    plays: dict[str, list[float]] = {}
    for trial_id in trial_ids:
        plays.setdefault(game_of(hub[trial_id]["task_name"]), []).append(performance.get(trial_id, 0.0))
    return {game: sum(values) / len(values) for game, values in plays.items()}


# The rows file: each row's reward line, in place, so the rest of the file stays as it was.
blocks = open(ROWS).read().split("\n- metadata:")
new = {}
for i, row in enumerate(old, start=1):
    key = (row["metadata"]["agent"], row["metadata"]["model"])
    games = by_game(row["trial_ids"])
    new[key] = (round(sum(games.values()) / len(games), 3), games)
    blocks[i] = re.sub(r"^    reward: .*$", f"    reward: {new[key][0]}", blocks[i], count=1, flags=re.M)
    print(f"{key[0]:22} {key[1]:34} performance {row['metrics']['reward']} -> {new[key][0]}")
open(ROWS, "w").write("\n- metadata:".join(blocks))
for key, trial_ids in alone.items():
    games = by_game(trial_ids)
    new[key] = (round(sum(games.values()) / len(games), 3), games)
for key, pages in exam.items():
    scores = recorded(list(pages.values()))
    games = {game: scores[page] for game, page in pages.items()}
    new[key] = (round(sum(games.values()) / len(games), 3), games)

# The site's rows: each row's performance and its games', ranked again as leaderboard_rows.py ranks them.
for row in site["rows"]:
    mean, games = new[(row["agent"], row["model"])]
    row["performance"] = mean
    for game, value in games.items():
        row["games"][game]["performance"] = round(value, 3)
        for play in row["games"][game].get("plays", []):
            play["performance"] = round(performance.get(play["trace"].split("/")[-1], 0.0), 3)
order = list(new)  # the rows file's order, which leaderboard_rows.py ranks from, among rows with the same performance
site["rows"].sort(key=lambda row: (-row["performance"], order.index((row["agent"], row["model"]))))
for row in site["rows"]:
    row["rank"] = 1 + sum(other["performance"] > row["performance"] for other in site["rows"])
open(SITE, "w").write(json.dumps(site, indent=1) + "\n")
