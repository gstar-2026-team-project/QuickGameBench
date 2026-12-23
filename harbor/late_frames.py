"""How close a job's games ran to real time: each trial's late frames and the frame rate it actually ran at.

    uv run python harbor/late_frames.py jobs/<job> [jobs/<job> ...]

The game server steps a game once per tick, 24 times a second, and never drops a frame, so when it falls behind,
the game runs slower than real time and the solver gets more time than the benchmark allows.
A trial ran in real time when hardly any of its frames were late, as on the leaderboard's earlier runs: 0 to 2%.
"""

import json
import sys
from pathlib import Path

for job in map(Path, sys.argv[1:]):
    frames = late = 0
    for meta_path in sorted(job.glob("*/verifier/recording/meta.json")):
        meta = json.loads(meta_path.read_text())
        n, n_late = meta.get("frames") or 0, meta.get("late_frames") or 0
        fps = n / (meta["ended"] - meta["started"]) if meta.get("ended") and meta.get("started") else float("nan")
        frames, late = frames + n, late + n_late
        print(f"{meta_path.parents[2].name:28} {n:5} frames, {n_late / max(n, 1):4.0%} late, {fps:4.1f} fps")
    print(f"{job.name}: {late / max(frames, 1):.0%} of {frames} frames late\n")
