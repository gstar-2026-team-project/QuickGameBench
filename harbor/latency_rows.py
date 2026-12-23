"""Give every leaderboard row its latency, on each game and overall, from its trials.

    uv run python harbor/latency_rows.py
    uv run python harbor/latency_rows.py --cache <scratch>/trials     # keep what it reads from the Hub, to run it again

A trial's latency is the model's response time: the seconds from sending each request to the model to receiving its
complete response, averaged over the trial's requests. Each solver's traces.py notes it on every agent step of the trial's
agent/trajectory.json, as extra.model_seconds, which framework/metadata.py describes, from the solver's own log, so it is
read here the same way for every solver. A trial whose trajectory was written before its solver's traces.py noted it is
written again by that traces.py's to_atif, from the log the trial saved beside it, in agent/session/ or agent/run/.
A row's latency on a game is its trial's, or the mean of its plays' where it has several, and its latency the mean of its games'. A row with no model, a script, has none,
and so has a trial with no timed request, such as one whose game ended before the model's first reply.
It writes each trial's latency into the row's latency, by trial id, in harbor/leaderboard-rows.yaml, which keeps the rest
of the file as it is, so that leaderboard_rows.py, replace_column.py and replace_rows.py keep it when they write the rows
again. In leaderboard/rows.json each game gets its latency and each row the mean. The trial is read from jobs/ where it is
there, and else from its archive on the Harbor Hub, as rescore_rows.py reads it. Run it from the top of the repo.
"""

import glob
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from itertools import takewhile
from pathlib import Path

import yaml

HUB = "https://ofhuhcpkvzjlejydnvyd.supabase.co"
KEY = "sb_publishable_Z-vuQbpvpG-PStjbh4yE0Q_e-d3MTIH"  # The Hub's publishable key, which anyone may use to read public data.
SOLVERS = Path(__file__).resolve().parents[1] / "solvers"
ROWS, SITE = "harbor/leaderboard-rows.yaml", "leaderboard/rows.json"
# Run in the solver's own folder, as its Harbor agent runs traces.py, with the saved log and a folder to write to.
REWRITE = "import sys; from pathlib import Path; from traces import to_atif; to_atif(Path(sys.argv[1]), Path(sys.argv[2]))"


def model_seconds(trajectory: dict) -> list[float]:
    """Each request's seconds, as the solver noted them on its agent steps."""
    return [step["extra"]["model_seconds"] for step in trajectory.get("steps", [])
            if step.get("source") == "agent" and (step.get("extra") or {}).get("model_seconds") is not None]


def trial_latency(agent: Path) -> float | None:
    """A trial's mean seconds from a request to the model to its complete response, from the trial's agent/ folder, or None."""
    path = agent / "trajectory.json"
    if not path.exists():
        return None
    trajectory = json.loads(path.read_text())
    times = model_seconds(trajectory)
    solver = (trajectory.get("agent") or {}).get("name")
    traces = SOLVERS / solver / "traces.py" if solver in {folder.name for folder in SOLVERS.iterdir()} else None
    saved = next((agent / name for name in ("session", "run") if (agent / name).is_dir()), None)
    if not times and traces is not None and traces.exists() and saved is not None:  # written before its traces.py noted the times
        with tempfile.TemporaryDirectory() as out:
            done = subprocess.run([sys.executable, "-c", REWRITE, str(saved.resolve()), out], cwd=traces.parent, capture_output=True, text=True)
            if done.returncode:
                print(f"{agent}: {traces.relative_to(SOLVERS.parent)} could not write its trajectory again: "
                      f"{(done.stderr.strip().splitlines() or ['no error'])[-1]}", file=sys.stderr)
                return None
            times = model_seconds(json.loads((Path(out) / "trajectory.json").read_text()))
    return round(sum(times) / len(times), 3) if times else None


def mean_latency(latencies) -> float | None:
    """A row's latency: the mean of its games', leaving out a game with none."""
    known = [value for value in latencies if value is not None]
    return round(sum(known) / len(known), 3) if known else None


def from_hub(trial_id: str, into: Path) -> Path:
    """The trial's agent/ folder from its archive on the Hub, streamed until the folder ends, without its images."""
    request = urllib.request.Request(f"{HUB}/storage/v1/object/authenticated/results/trials/{trial_id}/trial.tar.gz",
                                     headers={"apikey": KEY, "Authorization": f"Bearer {KEY}"})
    seen = False
    with urllib.request.urlopen(request, timeout=300) as response, tarfile.open(fileobj=response, mode="r|gz") as archive:
        for member in archive:
            parts = member.name.split("/")
            if parts[0] != "agent":
                if seen:
                    break
                continue
            seen = True
            if not member.isfile() or ".." in parts or member.name.endswith(".png"):
                continue
            target = into.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.extractfile(member).read())
    (into / "agent" / "complete").touch()
    return into / "agent"


def latency_of(trial_id: str, local: dict[str, str], cache: Path | None) -> float | None:
    if trial_id in local:
        return trial_latency(Path(local[trial_id]) / "agent")
    if cache is not None:
        if not (cache / trial_id / "agent" / "complete").exists():
            from_hub(trial_id, cache / trial_id)
        return trial_latency(cache / trial_id / "agent")
    with tempfile.TemporaryDirectory() as folder:
        return trial_latency(from_hub(trial_id, Path(folder)))


def game_latency(result: dict, latencies: dict[str, float | None]) -> dict:
    """A game of a row of the site with its latency, and each of its plays with its own where it has several."""
    of = lambda entry: latencies.get(entry["trace"].split("/")[-1])
    if "plays" not in result:
        return with_latency(result, of(result), "trace")
    plays = [with_latency(play, of(play), "trace") for play in result["plays"]]
    return with_latency({**result, "plays": plays}, mean_latency(of(play) for play in plays), "trace")


def with_latency(entry: dict, latency: float | None, after: str) -> dict:
    """The entry with its latency after the key it follows, as leaderboard_rows.py writes it, or without one if it has none."""
    out = {}
    for key, value in entry.items():
        if key != "latency":
            out[key] = value
        if key == after and latency is not None:
            out["latency"] = latency
    return out


def yaml_block(trial_ids: list[str], latencies: dict[str, float | None]) -> list[str]:
    """A row's latency in the rows file, each trial's by its id, as leaderboard_rows.py writes it."""
    timed = [trial_id for trial_id in trial_ids if latencies.get(trial_id) is not None]
    return ["  latency:"] + [f"    {trial_id}: {latencies[trial_id]}" for trial_id in timed] if timed else []


if __name__ == "__main__":
    cache = Path(sys.argv[sys.argv.index("--cache") + 1]) if "--cache" in sys.argv else None
    rows = yaml.safe_load(open(ROWS))["rows"]
    local = {}
    for path in glob.glob("jobs/*/*/result.json"):
        try:
            local[json.load(open(path)).get("id")] = os.path.dirname(path)
        except (OSError, ValueError):
            continue
    timed = [trial_id for row in rows if row["metadata"]["model"] for trial_id in row["trial_ids"]]
    with ThreadPoolExecutor(8) as pool:
        latencies = dict(zip(timed, pool.map(lambda trial_id: latency_of(trial_id, local, cache), timed)))

    # The rows file: each row's latency after its trials, in place of any it had, so the rest of the file stays as it was.
    blocks = open(ROWS).read().rstrip("\n").split("\n- metadata:")
    for i, row in enumerate(rows, start=1):
        lines = blocks[i].split("\n")
        at = lines.index("  trial_ids:") + 1 + len(row["trial_ids"])
        end = at
        if at < len(lines) and lines[at] == "  latency:":
            end += 1 + len(list(takewhile(lambda line: line.startswith("    "), lines[at + 1:])))
        blocks[i] = "\n".join(lines[:at] + yaml_block(row["trial_ids"], latencies) + lines[end:])
        if row["metadata"]["model"]:
            missing = [trial_id for trial_id in row["trial_ids"] if latencies.get(trial_id) is None]
            print(f"{row['metadata']['agent']:18} {row['metadata']['model']:24} latency {mean_latency(latencies[t] for t in row['trial_ids'])} s"
                  + (f", none for {', '.join(missing)}" if missing else ""))
    open(ROWS, "w").write("\n- metadata:".join(blocks) + "\n")

    # The site's rows: each game's latency, its trial's, and each row's, the mean of its games'.
    site = json.load(open(SITE))
    for n, row in enumerate(site["rows"]):
        games = {game: game_latency(result, latencies) for game, result in row["games"].items()}
        site["rows"][n] = with_latency({**row, "games": games}, mean_latency(result.get("latency") for result in games.values()), "cost")
    open(SITE, "w").write(json.dumps(site, indent=1) + "\n")
