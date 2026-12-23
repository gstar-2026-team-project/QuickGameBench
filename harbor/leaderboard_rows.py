"""Write leaderboard rows from finished jobs.

    uv run python harbor/leaderboard_rows.py harbor/leaderboard-rows.yaml oracle:oracle:oracle:script idle:idle-agent:idle:script \
        codex:codex-agent-sdk:codex-agent-sdk:reasoning jev:jev-decisions:jev-decisions:decision

Each argument is <job in jobs/>:<agent name>:<job label>:<type>. Run it from the top of the repo, after uploading the jobs.
The job can be several joined by +, such as rev9-codex+bastion-codex when a task joined the dataset after the others were run:
each row then takes its trials from all of them, and its Job link is the first.
The type is what decides the agent's actions: script, reasoning (an LLM) or decision (a decision model). It is given with the job, like the
agent's name, since Harbor's own oracle agent records nothing of its own.
A row is one agent and model over every task: its type, its mean performance, its total cost and the thinking effort it ran at.
Each trial's performance is in Harbor's verifier/reward.json under "reward", the name Harbor's protocol fixes,
and the row's metric keeps that name for the leaderboard's metrics.reward. The cost is the trial's
own cost_usd where the agent records one, and otherwise its tokens at the API prices in api_prices.py, or, for an open model the team
runs on its own GPU, the lower of its tokens at a provider's API price and the time the agent ran at the GPU's price there.
A model run with no cost and no price gets no cost, and an agent with no model costs nothing.
The effort is the one the model actually ran at, which can differ from the one the solver asked for.
Each solver's own Harbor agent reads it from its session log and records it in the trial's agent metadata,
so it is read here the same way for every agent, and an agent with no model has none.
It also writes the same rows, ranked, to leaderboard/rows.json for the site's leaderboard page, which reads them from there rather
than from the Hub, which is slow, and shows each game's performance as well.
There each agent links to the row's trials in its first job, and each game's performance to its trial's trace on the Hub.
Each trial's latency, its model's mean seconds from a request to its complete response, which latency_rows.py works out, goes
into the row in both files, so each game shows it and each row the mean of its games'.
Every game in games/index.json gets a column, so a game a row has not run yet shows as "-".
A row can have several trials of a game, its plays, as replace_rows.py's --and gives it: the game's performance, cost and
latency are then the means of its plays', so the row's cost is still that of playing every game once, and
leaderboard/rows.json lists the game's plays, each with its trace, with the game itself linking to the first.
"""

import glob
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from api_prices import cost_usd
from latency_rows import mean_latency, trial_latency, yaml_block

# A model's name on the leaderboard, where it is not the name its trials record: Thinking Machines' models go by the lab's
# short name, though their Hugging Face ids start with thinkingmachines/, and Nemotron 3 Nano Omni by a shorter name than
# its release's. A row's cost and link to its trials use the recorded name, found from the one shown, so no name shown here
# may be one that other trials record.
SHOWN = {"thinkingmachines/Inkling-2-Mini": "tml/Inkling-2-Mini",
         "nvidia/Nemotron-3-Nano-Omni-30B-A3B-Reasoning-BF16": "nvidia/Nemotron-3-Nano",
         "Qwen/Qwen4-35B-A3B-qgb-grpo-s8": "qgb/Qwen4-A3B-GRPO"}
RECORDED = {shown: model for model, shown in SHOWN.items()}
# The agents whose rows are on the site's leaderboard only, leaderboard/rows.json, and not on the Hub's: openai-skydive's,
# Skydive's, which has no Harbor task and plays the exam (exam_rows.py), and no other's. The rows file, which is the Hub's
# rows, leaves them out, and the scripts that write leaderboard/rows.json from it keep them as they are.
SITE_ONLY = {"openai-skydive"}
# The longest name the leaderboard shows, Qwen/Qwen4-35B-A3B-FP8's: a longer one needs a shorter name in SHOWN.
LONGEST = len("Qwen/Qwen4-35B-A3B-FP8")

HUB = "https://hub.harborframework.com/jobs/"
SITE = "leaderboard/rows.json"
TRIALS = "https://hub.harborframework.com/orgs/gstar-2026-team-project/jobs/{}/trials"
TRACE = TRIALS + "/{}"
# Each renamed game's old name, which the Hub's tasks and trials made under it still have, to its name now (games/index.json).
RENAMED = json.load(open("games/index.json")).get("renamed", {})


def game_of(task_name: str) -> str:
    """The game a trial played, by its task's name, such as gstar-2026-team-project/circles, under the game's name now."""
    game = task_name.split("/")[-1]
    return RENAMED.get(game, game)


def seconds(started_at: str | None, finished_at: str | None) -> float:
    """The seconds between two of Harbor's times, or 0 for a step that did not run."""
    if not (started_at and finished_at):
        return 0.0
    return (datetime.fromisoformat(finished_at) - datetime.fromisoformat(started_at)).total_seconds()


def trial_cost(result: dict, model: str) -> float | None:
    agent = result.get("agent_result") or {}
    if agent.get("cost_usd") is not None:
        return agent["cost_usd"]
    if not model:
        return 0.0
    ran = result.get("agent_execution") or {}
    return cost_usd(model, agent.get("n_input_tokens") or 0, agent.get("n_cache_tokens") or 0, agent.get("n_output_tokens") or 0,
                    seconds(ran.get("started_at"), ran.get("finished_at")))


def trials_url(job_id: str, model: str) -> str:
    """The job's trials on the Hub, filtered by model. The Hub's agent filter matches no trial of an installed agent,
    whose trials record its import path, and an agent with no model gets the job's whole list, as it ran alone."""
    return TRIALS.format(job_id) + (f"?model={quote(model)}" if model else "")


def mean(values) -> float:
    values = list(values)
    return sum(values) / len(values)


def plays_of(trials: list[tuple]) -> dict[str, list[tuple]]:
    """A row's trials by game, in the row's order: one play of each, or several."""
    games: dict[str, list[tuple]] = {}
    for trial in trials:
        games.setdefault(trial[4], []).append(trial)
    return games


def site_game(plays: list[tuple]) -> dict:
    """A game in a row of leaderboard/rows.json: its play's performance, trace and latency, or the means of several plays', with each."""
    def entry(performance: float, play: tuple, latency: float | None) -> dict:
        return {"performance": round(performance, 3), "trace": TRACE.format(play[5], play[2]), **({"latency": latency} if latency is not None else {})}
    game = entry(mean(play[0] for play in plays), plays[0], mean_latency(play[6] for play in plays))
    return game if len(plays) == 1 else {**game, "plays": [entry(play[0], play, play[6]) for play in plays]}


def write(path: str, rows: list[dict]) -> None:
    """Write the rows to the rows file at path and, ranked, to leaderboard/rows.json. A row has its agent, label, type and model, the
    job_id its Job links to, and its trials, each (performance, cost, trial id, effort, game, job id, latency), the latency None for a
    trial with none. replace_column.py and replace_rows.py write them too. A row of an agent in SITE_ONLY goes to
    leaderboard/rows.json alone, and one already there stays when the rows written do not have it."""
    lines = ["# Rows of the leaderboard in leaderboard.yaml, written by leaderboard_rows.py and replace_column.py.", "rows:"]
    site_rows = []
    for row in rows:
        agent, label, kind, model, job_id, trials = (row[key] for key in ("agent", "label", "type", "model", "job_id", "trials"))
        if len(model) > LONGEST:
            raise ValueError(f"{model} is longer than the {LONGEST} characters the leaderboard shows: give it a shorter name in SHOWN")
        games = plays_of(trials)
        performance = round(mean(mean(play[0] for play in plays) for plays in games.values()), 3)
        costs = [t[1] for t in trials]
        effort = "/".join(sorted({t[3] for t in trials if t[3]}))  # one value unless the trials differ
        hub_lines = len(lines)
        lines += ["- metadata:", f"    agent: {agent}", f'    type: "{kind}"', f'    model: "{model}"', f'    effort: "{effort}"', "    job:", f"      url: {HUB}{job_id}", f"      label: {label}",
                  "  metrics:", f"    reward: {performance}"]  # Harbor's metric name for the performance
        shown = None
        if None not in costs:
            total = round(sum(mean(play[1] for play in plays) for plays in games.values()), 4)
            shown = f"${total:.2f}" if total == 0 or total >= 0.01 else f"${total:.3f}"  # so a tiny cost does not show as $0.00
            lines += [f"    total_cost_usd: {total}", f'    display_cost: "{shown}"']
        lines += ["  trial_ids:"] + [f"  - {t[2]}" for t in trials] + yaml_block([t[2] for t in trials], {t[2]: t[6] for t in trials})
        if agent in SITE_ONLY:
            del lines[hub_lines:]
        latency = mean_latency(mean_latency(play[6] for play in plays) for plays in games.values())
        site_rows.append({"agent": agent, "model": model, "type": kind, "trials": trials_url(job_id, RECORDED.get(model, model)), "performance": performance, "cost": shown,
                          **({"latency": latency} if latency is not None else {}),
                          "games": {game: site_game(plays) for game, plays in games.items()}})
    open(path, "w").write("\n".join(lines) + "\n")
    written = {(row["agent"], row["model"]) for row in site_rows}
    if os.path.exists(SITE):
        site_rows += [row for row in json.load(open(SITE))["rows"] if row["agent"] in SITE_ONLY and (row["agent"], row["model"]) not in written]

    # Ranked by performance as on the Hub, rows with the same performance sharing a rank.
    site_rows.sort(key=lambda row: -row["performance"])
    for row in site_rows:
        row["rank"] = 1 + sum(other["performance"] > row["performance"] for other in site_rows)
    games = json.load(open("games/index.json"))["games"]  # every game, so a game no row has run yet shows as "-"
    site = {"games": [{"name": game, "title": json.load(open(f"games/{game}/game.json"))["title"]} for game in games], "rows": site_rows}
    open(SITE, "w").write(json.dumps(site, indent=1) + "\n")


if __name__ == "__main__":
    rows = []
    for spec in sys.argv[2:]:
        jobs, agent, label, kind = spec.split(":")
        job_ids = {job: json.load(open(f"jobs/{job}/result.json"))["id"] for job in jobs.split("+")}
        job_id = job_ids[jobs.split("+")[0]]
        by_model: dict[str, list] = {}
        for path in sorted(p for job in jobs.split("+") for p in glob.glob(f"jobs/{job}/*/result.json")):
            result = json.load(open(path))
            model = result.get("config", {}).get("agent", {}).get("model_name") or ""
            performance = json.load(open(os.path.join(os.path.dirname(path), "verifier", "reward.json")))["reward"]
            effort = ((result.get("agent_result") or {}).get("metadata") or {}).get("effort") or ""
            game = game_of(result["task_name"])
            latency = trial_latency(Path(path).parent / "agent") if model else None  # an agent with no model asks none
            by_model.setdefault(model, []).append((performance, trial_cost(result, model), result["id"], effort, game, job_ids[path.split("/")[1]], latency))
        rows += [{"agent": agent, "label": label, "type": kind, "model": SHOWN.get(model, model), "job_id": job_id, "trials": trials}
                 for model, trials in sorted(by_model.items())]
    write(sys.argv[1], rows)
