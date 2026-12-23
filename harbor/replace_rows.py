"""Replace a solver's rows on the leaderboard with the trials of jobs that ran it again, and keep every other row.

    uv run python harbor/replace_rows.py harbor/leaderboard-rows.yaml claude-agent-sdk \
        rev29-claude-agent-sdk rev29-claude-agent-sdk-ledge-hop --keep prism-vault

The solver's rows for the models the jobs ran lose their trials and take the jobs' instead, a later job's trial of a game in place of an
earlier job's, and link to the first job that ran their model. A game named with --keep, joined by commas, changed on the leaderboard
after the jobs ran, so its column holds trials of a newer version: those rows keep their trial of it, and the jobs' trial of it is left out.
With --and between jobs, the jobs after it are another play of the games, kept beside the ones before rather than in their place, so each
game has several trials and shows their mean, as leaderboard_rows.py says. A trial that was never graded is left out, and named:

    uv run python harbor/replace_rows.py harbor/leaderboard-rows.yaml local-inference \
        rev81-r1-local-inference rev81-r1-local-inference-tetris --and rev81-r2-local-inference --and rev81-r3-local-inference

With --and before the first job, the rows' own trials on the leaderboard are the first play, which need not be in jobs/, and
the jobs are more plays beside them, and the rows keep their Job link:

    uv run python harbor/replace_rows.py harbor/leaderboard-rows.yaml claude-agent-sdk \
        --and rev81-r2-claude-agent-sdk --and rev81-r3-claude-agent-sdk

Every other row keeps its trials, read from the Hub as replace_column.py reads them, with their latency from the rows file, and each
row's performance and cost are worked out again as leaderboard_rows.py does, as is each new trial's latency. It writes the rows file
and leaderboard/rows.json, and update_rows.py then updates the Hub's rows.
Run it from the top of the repo, after uploading the jobs, as solvers/README.md says under "Running one solver again".
"""

import glob
import json
import os
import sys
import urllib.request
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


args = sys.argv[1:]
keep = set()
if "--keep" in args:
    at = args.index("--keep")
    keep = set(args[at + 1].split(","))
    del args[at:at + 2]
rows_file, agent, jobs = args[0], args[1], args[2:]
beside = jobs[:1] == ["--and"]  # the rows' own trials are the first play, and the jobs more

# The jobs' trials by model, then by play and game, a later job's in place of an earlier one's in the same play.
new: dict[str, dict[tuple[int, str], tuple]] = {}
first_job: dict[str, str] = {}
play = 0
for job in jobs:
    if job == "--and":
        play += 1
        continue
    job_id = json.load(open(f"jobs/{job}/result.json"))["id"]
    for path in sorted(glob.glob(f"jobs/{job}/*/result.json")):
        result = json.load(open(path))
        recorded = result.get("config", {}).get("agent", {}).get("model_name") or ""
        game = game_of(result["task_name"])
        if game in keep:
            continue
        graded = os.path.join(os.path.dirname(path), "verifier", "reward.json")
        if not os.path.exists(graded):  # the trial failed before it was graded, and a later job's takes its place
            print(f"{job}: {game} has no performance, left out")
            continue
        performance = json.load(open(graded))["reward"]
        effort = ((result.get("agent_result") or {}).get("metadata") or {}).get("effort") or ""
        latency = trial_latency(Path(path).parent / "agent") if recorded else None  # an agent with no model asks none
        new.setdefault(SHOWN.get(recorded, recorded), {})[(play, game)] = (performance, trial_cost(result, recorded), result["id"], effort, game, job_id, latency)
        first_job.setdefault(SHOWN.get(recorded, recorded), job_id)  # each model's row links to the first job that ran it

old = yaml.safe_load(open(rows_file))["rows"]
ids = [trial_id for row in old for trial_id in row["trial_ids"]]
# In batches, as one request for every row's trials, with several plays each, is longer than the Hub takes.
fields = "id,job_id,task_name,rewards,agent_execution_started_at,agent_execution_finished_at,trial_model(cost_usd,n_input_tokens,n_cache_tokens,n_output_tokens)"
hub = {trial["id"]: trial for at in range(0, len(ids), 200)
       for trial in read(f"/rest/v1/trial?select={fields}&id=in.({','.join(ids[at:at + 200])})")}
rows, replaced = [], set()
for row in old:
    metadata = row["metadata"]
    model, latency = metadata["model"], row.get("latency") or {}
    trials = []
    for trial in (hub[trial_id] for trial_id in row["trial_ids"]):
        used = trial["trial_model"][0] if trial["trial_model"] else {}
        cost = used.get("cost_usd")
        if cost is None:  # as trial_cost() in leaderboard_rows.py: an agent with no model costs nothing, and a model its tokens at API prices
            ran = seconds(trial["agent_execution_started_at"], trial["agent_execution_finished_at"])  # and its time on the team's GPU, if that costs less
            cost = (cost_usd(RECORDED.get(model, model), used.get("n_input_tokens") or 0, used.get("n_cache_tokens") or 0,
                             used.get("n_output_tokens") or 0, ran) if model else 0.0)
        trials.append((float(trial["rewards"]["reward"]), cost, trial["id"], metadata["effort"], game_of(trial["task_name"]), trial["job_id"],
                       latency.get(trial["id"])))
    job_id = metadata["job"]["url"].split("/")[-1]
    if metadata["agent"] == agent and model in new:
        trials = sorted([t for t in trials if beside or t[4] in keep] + list(new[model].values()), key=lambda t: t[4])
        job_id = job_id if beside else first_job[model]
        replaced.add(model)
    rows.append({"agent": metadata["agent"], "label": metadata["job"]["label"], "type": metadata["type"], "model": model,
                 "job_id": job_id, "trials": trials})

missing = set(new) - replaced
if missing:
    sys.exit(f"{agent}: no row on the leaderboard for {', '.join(sorted(missing))}, which leaderboard_rows.py adds")
write(rows_file, rows)
for model in sorted(replaced):
    row = next(row for row in rows if (row["agent"], row["model"]) == (agent, model))
    print(f"{agent} {model}: {len(row['trials'])} trials, performance {round(sum(t[0] for t in row['trials']) / len(row['trials']), 3)}")
