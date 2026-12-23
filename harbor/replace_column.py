"""Clear the columns of games that changed on the leaderboard, and fill them again from jobs run on their new tasks.

    uv run python harbor/replace_column.py harbor/leaderboard-rows.yaml clear-two \
        clear-two-rev8-oracle:oracle clear-two-rev8-idle:idle-agent clear-two-rev8-claude-agent-sdk:claude-agent-sdk

The games are one or several, joined by commas, such as butter-pan,circles. Each argument after them is <job in jobs/>:<agent name>,
a job run on the games' new tasks alone, as games/CONTRIBUTING.md asks of a changed game: the oracle, the idle agent and one Claude Code
or Codex run. Run it from the top of the repo, after uploading the jobs.
Every row in the rows file loses its trials of the games, which were played on their old versions, and each job's trials join the row
of their agent and model, which must already be on the leaderboard. Each row's performance and cost are worked out again from the trials it
then has: the trials it kept from the Hub, where the other solvers' jobs are, and the new ones from jobs/, with the cost worked out
as leaderboard_rows.py does. A row keeps its type, effort and Job link, unless the job it links to has none of its trials left,
when it links to the job that has the most of them.
A trial a row keeps has its latency from the rows file, and a new one its own, worked out as leaderboard_rows.py works it out.
It writes the rows file and leaderboard/rows.json again, as leaderboard_rows.py does, and update_rows.py updates the Hub's rows to match.

With --add before the rows file, the games have not changed: more solvers were run on their current tasks, and only the rows the jobs
fill lose their trials of the games, while every other row keeps its own.

    uv run python harbor/replace_column.py --add harbor/leaderboard-rows.yaml paddle-bounce rtx-paddle-bounce-qwen4:local-inference
"""

import glob
import json
import os
import sys
import urllib.request
from collections import Counter
from pathlib import Path

import yaml

from api_prices import cost_usd
from latency_rows import trial_latency
from leaderboard_rows import RECORDED, SHOWN, game_of, seconds, trial_cost, write

HUB = "https://ofhuhcpkvzjlejydnvyd.supabase.co"
KEY = "sb_publishable_Z-vuQbpvpG-PStjbh4yE0Q_e-d3MTIH"  # The Hub's publishable key, which anyone may use to read public data.


def read(path: str):
    request = urllib.request.Request(f"{HUB}{path}", headers={"apikey": KEY})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


adding = sys.argv[1] == "--add"
args = sys.argv[2:] if adding else sys.argv[1:]
rows_file, games, specs = args[0], set(args[1].split(",")), args[2:]
rows = []
old = yaml.safe_load(open(rows_file))["rows"]
ids = [trial_id for row in old for trial_id in row["trial_ids"]]
# In batches, as one request for every row's trials, with several plays each, is longer than the Hub takes.
fields = "id,job_id,task_name,rewards,agent_execution_started_at,agent_execution_finished_at,trial_model(cost_usd,n_input_tokens,n_cache_tokens,n_output_tokens)"
hub = {trial["id"]: trial for at in range(0, len(ids), 200)
       for trial in read(f"/rest/v1/trial?select={fields}&id=in.({','.join(ids[at:at + 200])})")}
for row in old:
    metadata = row["metadata"]
    model, trials, latency = metadata["model"], [], row.get("latency") or {}
    for trial in (hub[trial_id] for trial_id in row["trial_ids"]):
        if game_of(trial["task_name"]) in games and not adding:
            continue
        used = trial["trial_model"][0] if trial["trial_model"] else {}
        cost = used.get("cost_usd")
        if cost is None:  # as trial_cost() in leaderboard_rows.py: an agent with no model costs nothing, and a model its tokens at API prices
            ran = seconds(trial["agent_execution_started_at"], trial["agent_execution_finished_at"])  # and its time on the team's GPU, if that costs less
            cost = (cost_usd(RECORDED.get(model, model), used.get("n_input_tokens") or 0, used.get("n_cache_tokens") or 0,
                             used.get("n_output_tokens") or 0, ran) if model else 0.0)
        trials.append((float(trial["rewards"]["reward"]), cost, trial["id"], metadata["effort"], game_of(trial["task_name"]), trial["job_id"],
                       latency.get(trial["id"])))
    rows.append({"agent": metadata["agent"], "label": metadata["job"]["label"], "type": metadata["type"], "model": model,
                 "job_id": metadata["job"]["url"].split("/")[-1], "trials": trials})

filled = set()  # with --add, the rows and games whose old trials the jobs have already replaced
for spec in specs:
    job, agent = spec.split(":")
    job_id = json.load(open(f"jobs/{job}/result.json"))["id"]
    for path in sorted(glob.glob(f"jobs/{job}/*/result.json")):
        result = json.load(open(path))
        model = result.get("config", {}).get("agent", {}).get("model_name") or ""
        game = game_of(result["task_name"])
        if game not in games:
            sys.exit(f"{job} has a trial of {game}, which is not among {', '.join(sorted(games))}")
        row = next((row for row in rows if (row["agent"], row["model"]) == (agent, SHOWN.get(model, model))), None)
        if row is None:
            sys.exit(f"{agent} {model}: no row on the leaderboard to put {job}'s trial in")
        if adding and (id(row), game) not in filled:
            filled.add((id(row), game))
            row["trials"] = [t for t in row["trials"] if t[4] != game]
        performance = json.load(open(os.path.join(os.path.dirname(path), "verifier", "reward.json")))["reward"]
        effort = ((result.get("agent_result") or {}).get("metadata") or {}).get("effort") or ""
        latency = trial_latency(Path(path).parent / "agent") if model else None  # an agent with no model asks none
        row["trials"].append((performance, trial_cost(result, model), result["id"], effort, game, job_id, latency))

for row in rows:
    jobs = Counter(t[5] for t in row["trials"])
    if row["job_id"] not in jobs:
        row["job_id"] = jobs.most_common(1)[0][0]

write(rows_file, rows)
