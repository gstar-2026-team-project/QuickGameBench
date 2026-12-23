"""Checks that a trial's latency is read from its trajectory, written again from its log when the trajectory is older, and
kept by every script that writes the rows again: leaderboard_rows.py, replace_column.py, replace_rows.py and rescore_rows.py.

The scripts run on a small checkout of their own in a temporary folder, with two games and two agents, and the Hub's
answers made up from the rows they were given.
"""

import io
import json
import runpy
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest
import yaml

from latency_rows import mean_latency, trial_latency

HARBOR = Path(__file__).resolve().parent
ROWS, SITE = "harbor/leaderboard-rows.yaml", "leaderboard/rows.json"


def agent_folder(folder: Path, seconds: list[float], name: str = "some-solver") -> Path:
    """A trial's agent/ folder whose trajectory has an agent step for each request, with its seconds noted."""
    folder.mkdir(parents=True, exist_ok=True)
    steps = [{"step_id": 1, "source": "system", "message": "Play."}]
    for value in seconds:
        steps += [{"step_id": len(steps) + 1, "source": "user", "message": "screen"},
                  {"step_id": len(steps) + 2, "source": "agent", "message": "act", "extra": {"model_seconds": value}}]
    (folder / "trajectory.json").write_text(json.dumps({"agent": {"name": name}, "steps": steps}))
    return folder


def test_a_trials_latency_is_the_mean_of_its_requests():
    assert mean_latency([1.0, None, 2.0]) == 1.5 and mean_latency([None]) is None


def test_it_is_read_from_the_seconds_each_agent_step_notes(tmp_path):
    assert trial_latency(agent_folder(tmp_path / "timed", [0.25, 0.5, 0.3])) == 0.35
    assert trial_latency(agent_folder(tmp_path / "untimed", [])) is None  # no request ended, such as a game over before the first reply
    assert trial_latency(tmp_path / "none") is None  # no trajectory, as an idle agent's


def test_an_older_trajectory_is_written_again_from_the_solvers_own_log(tmp_path):
    """A local-decisions trajectory from before its traces.py noted the seconds, with its run/ beside it."""
    agent = agent_folder(tmp_path / "agent", [], "local-decisions")
    run = agent / "run"
    run.mkdir()
    (run / "question.json").write_text(json.dumps({"model": "baselabs/mammoth-1", "brief": "Clear 2 rows.",
                                                   "action": {"instructions": "Which action?", "options": {"wait": "No new input", "click": "Click"}},
                                                   "where": {"instructions": {"click": "Where?"}, "options": ["x05_y05"]}}))
    usage = {"input_tokens": 900, "output_tokens": 0}
    steps = [{"step": 1, "option": "wait", "cell": None, "probabilities": {"wait": 1.0}, "where": {}, "action_usage": usage, "where_usage": None,
              "asked_at": "2026-12-13T19:03:25.753Z", "action_answered_at": "2026-12-13T19:03:26.088Z", "where_answered_at": None},
             {"step": 2, "option": "click", "cell": "x05_y05", "probabilities": {"click": 1.0}, "where": {"x05_y05": 1.0}, "action_usage": usage,
              "where_usage": usage, "asked_at": "2026-12-13T19:03:26.200Z", "action_answered_at": "2026-12-13T19:03:26.500Z",
              "where_answered_at": "2026-12-13T19:03:26.850Z"}]
    common = {"acted_frame": 8, "latency_s": 0.3, "model": "baselabs/mammoth-1", "earlier_frame": 0, "screen_frame": 6, "holding": "nothing",
              "cursor": "not moved yet"}
    (run / "steps.jsonl").write_text("".join(json.dumps({**step, **common}) + "\n" for step in steps))
    assert trial_latency(agent) == round((0.335 + 0.3 + 0.35) / 3, 3)


# ---------- a checkout of its own, with jobs, games and the Hub's answers ----------

def trial(job: Path, game: str, trial_id: str, model: str, performance: float, seconds: list[float] | None) -> None:
    folder = job / f"{game}__{trial_id}"
    (folder / "verifier").mkdir(parents=True)
    (folder / "result.json").write_text(json.dumps({"id": trial_id, "task_name": f"org/{game}", "config": {"agent": {"model_name": model}},
                                                    "agent_result": {"cost_usd": 0.01, "metadata": {"effort": "low"}}}))
    (folder / "verifier" / "reward.json").write_text(json.dumps({"reward": performance}))
    (folder / "verifier" / "stats.json").write_text(json.dumps({"finished": True, "result": {"score": 1}}))
    if seconds is not None:
        agent_folder(folder / "agent", seconds)


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """Jobs for a model's row and a script's, and the Hub, which answers for every trial in jobs/ as it recorded it."""
    for game in ("alpha", "beta"):
        (tmp_path / "games" / game).mkdir(parents=True)
        (tmp_path / "games" / game / "game.json").write_text(json.dumps({"title": game.title()}))
    (tmp_path / "games" / "index.json").write_text(json.dumps({"games": ["alpha", "beta"]}))
    (tmp_path / "harbor").mkdir()
    (tmp_path / "leaderboard").mkdir()
    jobs = {"run": ("model", [("alpha", "t-a", 0.5, [1.0, 2.0]), ("beta", "t-b", 0.1, [0.2, 0.4])]),
            "script": ("", [("alpha", "s-a", 1.0, None), ("beta", "s-b", 1.0, None)]),
            "again": ("model", [("beta", "t-b2", 0.2, [0.6])]),
            "rerun": ("model", [("alpha", "t-a3", 0.3, [3.0]), ("beta", "t-b3", 0.3, [0.4])])}
    hub = {}
    for name, (model, trials) in jobs.items():
        job = tmp_path / "jobs" / name
        job.mkdir(parents=True)
        (job / "result.json").write_text(json.dumps({"id": f"job-{name}"}))
        for game, trial_id, performance, seconds in trials:
            trial(job, game, trial_id, model, performance, seconds)
            hub[trial_id] = {"id": trial_id, "job_id": f"job-{name}", "task_name": f"org/{game}", "rewards": {"reward": performance},
                             "agent_execution_started_at": None, "agent_execution_finished_at": None, "trial_model": [{"cost_usd": 0.01}]}

    def urlopen(request, timeout=None):
        ids = request.full_url.split("id=in.(")[1].rstrip(")").split(",")
        return io.BytesIO(json.dumps([hub[trial_id] for trial_id in ids]).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(HARBOR))
    return tmp_path


def run(monkeypatch, script: str, *args: str) -> None:
    monkeypatch.setattr(sys, "argv", [script, *args])
    runpy.run_path(str(HARBOR / script), run_name="__main__")


def latencies() -> dict:
    """Each row's latency and its games' in leaderboard/rows.json, and its trials' in the rows file."""
    site = {row["agent"]: (row.get("latency"), {game: result.get("latency") for game, result in row["games"].items()})
            for row in json.load(open(SITE))["rows"]}
    rows = {row["metadata"]["agent"]: row.get("latency") for row in yaml.safe_load(open(ROWS))["rows"]}
    return {"site": site, "rows": rows}


def test_every_rewrite_of_the_rows_keeps_the_latency(checkout, monkeypatch):
    run(monkeypatch, "leaderboard_rows.py", ROWS, "run:solver:run:reasoning", "script:oracle:oracle:script")
    assert latencies() == {"site": {"solver": (0.9, {"alpha": 1.5, "beta": 0.3}), "oracle": (None, {"alpha": None, "beta": None})},
                           "rows": {"solver": {"t-a": 1.5, "t-b": 0.3}, "oracle": None}}

    # A game cleared and filled again: the row keeps its other trial's latency and takes the new trial's.
    run(monkeypatch, "replace_column.py", ROWS, "beta", "again:solver")
    assert latencies()["site"]["solver"] == (1.05, {"alpha": 1.5, "beta": 0.6})
    assert latencies()["rows"]["solver"] == {"t-a": 1.5, "t-b2": 0.6}

    # Its performance worked out again, with nothing else changed.
    before = latencies()
    with monkeypatch.context() as node:  # games/performance_of.mjs, which gives every trial 0.75
        node.setattr(subprocess, "run", lambda *a, input="", **k: subprocess.CompletedProcess(a, 0, stdout="0.75\n" * len(input.splitlines())))
        run(monkeypatch, "rescore_rows.py")
    assert json.load(open(SITE))["rows"][0]["performance"] == 0.75 and latencies() == before

    # The solver run again: its row takes the new trials' latency, and every other row keeps its own.
    run(monkeypatch, "replace_rows.py", ROWS, "solver", "rerun")
    assert latencies()["site"]["solver"] == (1.7, {"alpha": 3.0, "beta": 0.4})
    assert latencies()["rows"]["solver"] == {"t-a3": 3.0, "t-b3": 0.4}


def test_latency_rows_writes_what_leaderboard_rows_writes(checkout, monkeypatch):
    """Given the rows without their latency, latency_rows.py puts it in where leaderboard_rows.py would, and again changes nothing."""
    run(monkeypatch, "leaderboard_rows.py", ROWS, "run:solver:run:reasoning", "script:oracle:oracle:script")
    written = (open(ROWS).read(), open(SITE).read())
    site = json.load(open(SITE))
    for row in site["rows"]:
        row.pop("latency", None)
        for result in row["games"].values():
            result.pop("latency", None)
    open(SITE, "w").write(json.dumps(site, indent=1) + "\n")
    open(ROWS, "w").write("\n".join(line for line in written[0].splitlines() if "latency" not in line and not line.startswith("    t-")) + "\n")
    for _ in range(2):
        run(monkeypatch, "latency_rows.py")
        assert (open(ROWS).read(), open(SITE).read()) == written


def test_a_game_played_several_times_shows_the_mean_of_its_plays(checkout, monkeypatch):
    """Two plays of both games, the first with its beta played again in its place: means for the row, its cost that of playing
    every game once, each play listed on the site, and all of it kept by the scripts that write the rows again."""
    run(monkeypatch, "leaderboard_rows.py", ROWS, "run:solver:run:reasoning", "script:oracle:oracle:script")
    run(monkeypatch, "replace_rows.py", ROWS, "solver", "run", "again", "--and", "rerun")
    row = next(row for row in yaml.safe_load(open(ROWS))["rows"] if row["metadata"]["agent"] == "solver")
    assert row["trial_ids"] == ["t-a", "t-a3", "t-b2", "t-b3"] and row["metadata"]["job"]["url"].endswith("/job-run")
    assert row["metrics"] == {"reward": 0.325, "total_cost_usd": 0.02, "display_cost": "$0.02"}
    shown = next(row for row in json.load(open(SITE))["rows"] if row["agent"] == "solver")
    assert (shown["performance"], shown["cost"], shown["latency"]) == (0.325, "$0.02", 1.375)
    alpha = shown["games"]["alpha"]
    assert (alpha["performance"], alpha["latency"]) == (0.4, 2.25) and alpha["trace"] == alpha["plays"][0]["trace"]
    assert [(play["performance"], play["latency"], play["trace"].split("/")[-1]) for play in alpha["plays"]] == [(0.5, 1.5, "t-a"), (0.3, 3.0, "t-a3")]
    assert "plays" not in next(row for row in json.load(open(SITE))["rows"] if row["agent"] == "oracle")["games"]["alpha"]

    written = (open(ROWS).read(), open(SITE).read())
    run(monkeypatch, "replace_rows.py", ROWS, "oracle", "script")  # another solver run again
    assert (open(ROWS).read(), open(SITE).read()) == written
    run(monkeypatch, "latency_rows.py")
    assert (open(ROWS).read(), open(SITE).read()) == written
    with monkeypatch.context() as node:  # alpha's plays rescored to 1 and 0, and every other trial to 0.5
        node.setattr(subprocess, "run", lambda *a, input="", **k: subprocess.CompletedProcess(a, 0, stdout="1\n0\n" + "0.5\n" * (len(input.splitlines()) - 2)))
        run(monkeypatch, "rescore_rows.py")
    rescored = next(row for row in json.load(open(SITE))["rows"] if row["agent"] == "solver")
    assert rescored["performance"] == 0.5 and [play["performance"] for play in rescored["games"]["alpha"]["plays"]] == [1.0, 0.0]
