"""Update the leaderboard's rows on the Harbor Hub in place from harbor/leaderboard-rows.yaml: each row's metadata and
metrics, and its trials replaced, so every row keeps its id.

    harbor hub leaderboard row export gstar-2026-team-project/realtime-games/framework --all -o rows-export.yaml
    uv run python harbor/update_rows.py rows-export.yaml                      # what would change
    uv run python harbor/update_rows.py rows-export.yaml --apply              # change it
    uv run python harbor/update_rows.py rows-export.yaml --only oracle --apply

Run it from the top of the repo, after leaderboard_rows.py, with a fresh export, since an update must name the row's
last update. A Hub row is matched by its agent and model, and a row the Hub does not have yet is created with
`harbor hub leaderboard row create`, as the README says.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

export, apply = yaml.safe_load(open(sys.argv[1])), "--apply" in sys.argv
only = set(sys.argv[sys.argv.index("--only") + 1].split(",")) if "--only" in sys.argv else None
new = {(r["metadata"]["agent"], r["metadata"]["model"]): r for r in yaml.safe_load(open("harbor/leaderboard-rows.yaml"))["rows"]}
on_hub = {(r["metadata"]["agent"], r["metadata"]["model"]) for r in export["rows"]}
for key in sorted(new.keys() - on_hub):
    print(f"{' '.join(filter(None, key))}: not on the Hub, create it with harbor hub leaderboard row create")
out = Path(tempfile.mkdtemp(prefix="row-updates-"))
for row in export["rows"]:
    key = (row["metadata"]["agent"], row["metadata"]["model"])
    if (only is not None and key[0] not in only) or key not in new:
        if key not in new:
            print(f"{' '.join(filter(None, key))}: on the Hub but not in leaderboard-rows.yaml, left as it is")
        continue
    target = new[key]
    metrics = {k: target["metrics"][k] for k in ("reward", "total_cost_usd", "display_cost") if k in target["metrics"]}
    update = {**{k: v for k, v in row.items() if k not in ("metrics", "metadata")}, "metadata": target["metadata"], "metrics": metrics,
              "leaderboard_id": export["leaderboard_id"]}
    (out / f"{row['id']}.yaml").write_text(yaml.safe_dump(update, sort_keys=False))
    (out / f"{row['id']}.trials.yaml").write_text(yaml.safe_dump({"trial_ids": target["trial_ids"]}))
    print(f"{key[0]:18} {key[1]:18} performance {row['metrics']['reward']} -> {metrics['reward']}, "
          f"cost {row['metrics'].get('display_cost')} -> {metrics.get('display_cost')}, {len(target['trial_ids'])} trials")
    if apply:
        subprocess.run(["harbor", "hub", "leaderboard", "row", "update", row["id"], "-c", str(out / f"{row['id']}.yaml")], check=True, capture_output=True, text=True)
        subprocess.run(["harbor", "hub", "leaderboard", "row", "trial", "set", row["id"], "--trial-ids-file", str(out / f"{row['id']}.trials.yaml")],
                       check=True, capture_output=True, text=True)
