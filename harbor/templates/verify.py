"""Write the performance from the game server's recordings, and keep the scored recording with the trial.

Harbor copies the `game` container's /recordings here after the solver's container has stopped.
Only the first game the solver started counts, so a solver cannot replay until it scores well.
The game reports a raw score in its own units, and when it finishes it publishes its result, with the performance its
own performance.js worked out from the rest of the result, from 0.0 to 1.0, and the recording keeps it.
/logs/verifier/reward.json gets that performance, under "reward" because Harbor calls it that (0.0 if the solver never started a game or left it unfinished),
stats.json the raw score, the number of games started, the scored game's frames and pauses, the milestones it reached
({id: the frame first reached, or null}), its latency and gameplay if the game reports them and the game's result,
and recording/ that game.
"""

import json
import shutil
from pathlib import Path

RECORDINGS = Path("/recordings")
OUT = Path("/logs/verifier")

games = sorted((json.loads(p.read_text()) for p in RECORDINGS.glob("*/meta.json")), key=lambda m: m["started"])
performance, stats = 0.0, {"games_started": len(games)}
if games:
    first = games[0]
    if first.get("done"):
        performance = float(first["result"]["performance"])
    pauses = [p for p in first.get("pauses", []) if p["paused"]]
    stats.update(score=first.get("score"), recording=first["id"], finished=bool(first.get("done")), frames=first.get("frames"),
                 late_frames=first.get("late_frames", 0), pauses=len(pauses), milestones=first.get("milestones"))
    for key in ("latency", "gameplay", "result"):
        if key in first:
            stats[key] = first[key]
    shutil.copytree(RECORDINGS / first["id"], OUT / "recording", dirs_exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)
# Harbor's protocol fixes the file and key: it calls the game's performance its "reward", and the Hub takes the first
# value in reward.json as that. Only the performance goes there.
(OUT / "reward.json").write_text(json.dumps({"reward": performance}))
(OUT / "stats.json").write_text(json.dumps(stats))
print(json.dumps({"performance": performance, **stats}))
