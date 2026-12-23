"""Check that the site's leaderboard page, leaderboard/rows.json in this checkout, shows what the leaderboard on the Harbor Hub shows.

    uv run python harbor/check_leaderboard_page.py

It reads the Hub's leaderboard and each row's trials with the harbor CLI, which must be signed in, and each trial's job, game,
performance and model from the Hub's public API, and checks the page's rows against them: the same rows, each with the same rank, type,
performance and cost, and a link to the trials of its job, and on each game the same performance, linked to the trace
of the row's trial of that game, or of each of its plays where the row has several, with a column for every game the Hub has. A row's link must filter by the model the Hub records for its trials,
the name the Hub's trials page filters on, so that it lists them, and by no model when the Hub records none.
A row of an agent in SITE_ONLY in leaderboard_rows.py is on the page alone, and each row below it ranks one lower there than on the Hub.
It prints each difference and exits with 1 if there is any.
"""

import json
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlparse

from leaderboard_rows import SITE_ONLY, game_of

HUB = "https://ofhuhcpkvzjlejydnvyd.supabase.co"
KEY = "sb_publishable_Z-vuQbpvpG-PStjbh4yE0Q_e-d3MTIH"  # The Hub's publishable key, which anyone may use to read public data.
BOARD = "gstar-2026-team-project/realtime-games/framework"
PAGE = "leaderboard/rows.json"


def read(path: str):
    request = urllib.request.Request(f"{HUB}{path}", headers={"apikey": KEY})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def described(job_id: str, model: str) -> str:
    return f"job {job_id}" + (f" for {model}" if model else "")


def link(url: str) -> str:
    """The job a trials link on the page opens, and the model it filters by, or the trial a trace link opens."""
    parts = urlparse(url).path.split("/")
    if len(parts) > 6:
        return f"trial {parts[6]} in job {parts[4]}"
    return described(parts[4], parse_qs(urlparse(url).query).get("model", [""])[0])


# The dataset is private, so its leaderboard is read with the harbor CLI, which is signed in: the ranked rows, then each row's
# trials. The trials themselves are public, and are read in batches, as one request cannot name them all.
def harbor(*args: str) -> str:
    return subprocess.run(["harbor", "hub", "leaderboard", *args], capture_output=True, text=True, check=True).stdout


hub_rows = json.loads(harbor("show", BOARD, "--json"))["rows"]
with ThreadPoolExecutor(4) as pool:
    listed = pool.map(lambda row: harbor("row", "trial", "list", row["id"], "--quiet").split(), hub_rows)
    row_trials = [{"row_id": row["id"], "trial_id": trial_id} for row, trial_ids in zip(hub_rows, listed) for trial_id in trial_ids]
ids = [entry["trial_id"] for entry in row_trials]
trials = {trial["id"]: trial for at in range(0, len(ids), 200)
          for trial in read(f"/rest/v1/trial?select=id,job_id,task_name,rewards,trial_model(model(name))&id=in.({','.join(ids[at:at + 200])})")}
for trial in trials.values():
    trial["model"] = next((entry["model"]["name"] for entry in trial["trial_model"] if entry.get("model")), "")

# Each row as the field it shows and its value, the same way for the Hub and for the page.
site = json.load(open(PAGE))
alone = [row for row in site["rows"] if row["agent"] in SITE_ONLY]
hub = {}
for row in hub_rows:
    metadata, metrics = row["metadata"], row["metrics"]
    job_id = metadata["job"]["url"].split("/")[-1]
    row_trials_here = [trials[entry["trial_id"]] for entry in row_trials if entry["row_id"] == row["id"]]
    models = {trial["model"] for trial in row_trials_here if trial["job_id"] == job_id}
    fields = {"rank": row["rank"] + sum(other["performance"] > metrics["reward"] for other in alone), "type": metadata["type"],
              "performance": metrics["reward"], "cost": metrics.get("display_cost"),
              "link": described(job_id, models.pop()) if len(models) == 1 else f"job {job_id}, which has none of the row's trials or several models"}
    plays: dict[str, list[dict]] = {}
    for trial in row_trials_here:
        plays.setdefault(game_of(trial["task_name"]), []).append(trial)
    for game, played in plays.items():
        fields[f"{game} performance"] = round(sum(trial["rewards"]["reward"] for trial in played) / len(played), 3)
        fields[f"{game} link"] = ", ".join(sorted(f"trial {trial['id']} in job {trial['job_id']}" for trial in played))
        if len(played) > 1:
            fields[f"{game} plays"] = sorted(round(trial["rewards"]["reward"], 3) for trial in played)
    hub[(metadata["agent"], metadata["model"])] = fields

shown = {}
for row in site["rows"]:
    if row in alone:
        continue
    fields = {"rank": row["rank"], "type": row["type"], "performance": row["performance"], "cost": row["cost"], "link": link(row["trials"])}
    for game, result in row["games"].items():
        fields[f"{game} performance"] = result["performance"]
        played = result.get("plays", [result])
        fields[f"{game} link"] = ", ".join(sorted(link(play["trace"]) for play in played))
        if len(played) > 1:
            fields[f"{game} plays"] = sorted(play["performance"] for play in played)
            if result["trace"] not in [play["trace"] for play in played]:
                fields[f"{game} link"] += f", and the game itself {link(result['trace'])}"
    shown[(row["agent"], row["model"])] = fields

differences = []
for key in sorted(hub.keys() | shown.keys()):
    name = " ".join(part for part in key if part)
    if key not in shown or key not in hub:
        differences.append(f"{name}: {'only on the Hub' if key in hub else 'only on the page'}")
        continue
    for field in sorted(hub[key].keys() | shown[key].keys()):
        if shown[key].get(field) != hub[key].get(field):
            differences.append(f"{name}: {field} is {shown[key].get(field)} on the page and {hub[key].get(field)} on the Hub")
# The page has a column for every game, and one that no row has run yet shows only "-": every game on the Hub needs its column.
games = sorted({field.split()[0] for fields in hub.values() for field in fields if field.endswith(" performance")})
missing = [game for game in games if game not in {column["name"] for column in site["games"]}]
if missing:
    differences.append(f"games: no column on the page for {', '.join(missing)}, which the Hub has")

for difference in differences:
    print(difference)
print(f"{PAGE} {'differs from' if differences else 'agrees with'} the Hub's leaderboard, {len(hub)} rows.")
sys.exit(1 if differences else 0)
