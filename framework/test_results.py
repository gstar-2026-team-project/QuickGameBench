"""The result a game publishes when it ends, carried into the records: meta.json and the Harbor verifier. The logging
endpoint's tests check the logs viewer (deploy/recordings/worker.test.mjs), and the games' own tests the result itself
(games/test_games.py)."""

import json
import subprocess
import sys
from pathlib import Path

from framework.browser import results

ROOT = Path(__file__).resolve().parent.parent
RESULT = {"score": 1, "performance": 0.0, "frames": 700,
          "milestones": {"piece_placed": 40, "row_cleared": 600, "two_rows_cleared_by_one_piece": None},
          "gameplay": {"bottom_row_cells": 3, "bottom_row_cells_max": 10}}


def test_the_published_result_is_carried_as_the_game_published_it():
    state = {"frame": 700, "score": 1, "done": True, "changed": True, "milestones": RESULT["milestones"],
             "gameplay": RESULT["gameplay"], "result": RESULT}
    carried = results(state)
    assert carried["result"] == RESULT and carried["performance"] == 0.0 and "reward" not in carried
    assert carried["milestones"] == RESULT["milestones"] and carried["gameplay"] == RESULT["gameplay"]
    unfinished = results({"frame": 3, "score": 0, "done": False, "milestones": {}})
    assert "result" not in unfinished and "performance" not in unfinished and "reward" not in unfinished


def _verify(tmp_path: Path, metas: list[dict]) -> dict:
    """Run the Harbor verifier on these recordings, with its paths moved into tmp_path."""
    tests, recordings, out = tmp_path / "tests", tmp_path / "recordings", tmp_path / "out"
    tests.mkdir(parents=True)
    source = (ROOT / "harbor" / "templates" / "verify.py").read_text()
    source = source.replace('Path("/recordings")', f"Path({str(recordings)!r})").replace('Path("/logs/verifier")', f"Path({str(out)!r})")
    (tests / "verify.py").write_text(source)
    for meta in metas:
        (recordings / meta["id"]).mkdir(parents=True)
        (recordings / meta["id"] / "meta.json").write_text(json.dumps(meta))
    subprocess.run([sys.executable, str(tests / "verify.py")], check=True, capture_output=True)
    return {"reward": json.loads((out / "reward.json").read_text()), "stats": json.loads((out / "stats.json").read_text())}


def test_the_verifier_scores_the_published_performance_and_only_the_first_game(tmp_path):
    meta = {"id": "a", "started": 1, "done": True, "score": 2, "frames": 700, "milestones": RESULT["milestones"]}
    # The performance the game's performance.js worked out, from its result.
    scored = _verify(tmp_path / "1", [{**meta, "result": {**RESULT, "score": 2, "performance": 0.25}}])
    assert scored["reward"] == {"reward": 0.25}
    assert scored["stats"]["result"]["performance"] == 0.25
    # Only the first game started counts, and an unfinished one earns 0.0.
    unfinished = {"id": "b", "started": 1, "done": False, "score": 2, "frames": 300, "milestones": RESULT["milestones"]}
    later = {**meta, "id": "c", "started": 2, "result": {**RESULT, "performance": 1.0}}
    first = _verify(tmp_path / "2", [later, unfinished])
    assert first["reward"] == {"reward": 0.0} and first["stats"]["games_started"] == 2 and first["stats"]["recording"] == "b"
