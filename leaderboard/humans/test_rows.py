"""The humans' leaderboard, rows.py: rows from the panel's runs, picked by hand in runs.json, and nothing else."""

import importlib.util
import json
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("humans_rows", Path(__file__).with_name("rows.py"))
rows = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rows)


def test_each_row_is_a_participants_picked_runs_and_the_average_their_mean():
    runs = {"participant-a": {"circles": "run-a1", "beam-up": "run-a2"}, "participant-b": {"circles": "run-b1"}}
    ranked = rows.rows(runs, {"run-a1": 1.0, "run-a2": 0.5, "run-b1": 0.25}, ["beam-up", "circles"])
    assert [(row["rank"], row["player"], row["played"], row["performance"]) for row in ranked] == [(1, "participant-a", 2, 0.75), (2, "participant-b", 1, 0.25)]
    assert ranked[0]["games"]["circles"] == {"performance": 1.0, "recording": "https://quickgamebench.com/recordings/?id=run-a1"}
    assert rows.average(ranked, ["beam-up", "circles"]) == {"performance": 0.5625, "played": 2, "games": {
        "beam-up": {"performance": 0.5, "people": 1}, "circles": {"performance": 0.625, "people": 2}}}
    assert rows.game_of(ranked[0]["games"]["circles"]["recording"]) == "run-a1"


def test_clearing_a_changed_game_drops_its_runs_and_nothing_else(tmp_path, monkeypatch):
    runs = {"participant-a": {"circles": "run-a1", "beam-up": "run-a2"}, "participant-b": {"circles": "run-b1"}}
    (tmp_path / "runs.json").write_text(json.dumps(runs))
    monkeypatch.setattr(rows, "RUNS", tmp_path / "runs.json")
    monkeypatch.setattr(rows, "OUT", tmp_path / "rows.json")
    monkeypatch.setattr(rows, "scored", lambda ids: dict.fromkeys(ids, 1.0))  # each run's performance, without the endpoint
    monkeypatch.setattr(sys, "argv", ["rows.py", "--clear", "circles"])
    rows.main()
    assert json.loads((tmp_path / "runs.json").read_text()) == {"participant-a": {"beam-up": "run-a2"}, "participant-b": {}}
    written = json.loads((tmp_path / "rows.json").read_text())
    assert [(row["player"], list(row["games"])) for row in written["rows"]] == [("participant-a", ["beam-up"])]
    assert written["average"]["games"] == {"beam-up": {"performance": 1.0, "people": 1}}
