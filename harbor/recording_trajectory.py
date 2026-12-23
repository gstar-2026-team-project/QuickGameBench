"""Write a Harbor trajectory for each trial of a job that has none, from the game's own recording of the trial.

    uv run python harbor/recording_trajectory.py jobs/<job>

Harbor's oracle agent and the idle agent keep no record of their steps that the Hub can show, but the game server
records every action a solver sends, and the frame before it, and Harbor keeps that recording in the trial's
verifier/recording/.
This turns it into the trial's agent/trajectory.json, in ATIF as the solvers' own traces.py write theirs: first the
agent's script, in place of a model's system prompt, since it decides every action, then the game's brief and first
frame, then for each action the frame it followed and the action, as a call to act, and last the final frame and the
result, with the frames in agent/images/.
The idle agent never acts, so its trajectory is the first frame and the last.
The actions are scripted, so each agent step records no model call (llm_call_count 0).
Run it before uploading the job: an upload skips the trials the Hub already has, so it cannot add a trajectory later.
"""

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from harbor.models.trajectories.trajectory import Trajectory

FPS = 24
ROOT = Path(__file__).resolve().parent.parent
IDLE = "solvers.idle-agent.agent:Agent"


def script(trial: Path, game: str) -> str:
    """The oracle's script that played the trial: the task's own copy, else the repository's."""
    task = json.loads((trial / "config.json").read_text())["task"].get("path")
    for path in ([Path(task) / "solution" / "oracle" / "solver.py"] if task else []) + [ROOT / "games" / game / "oracle" / "solver.py"]:
        if path.exists():
            return path.read_text()
    return "(the oracle's script was not found)"


def describe(action: dict) -> str:
    """An action in words, such as "mouse (478, 680), left down, left up"."""
    parts = [f"mouse ({action['mouse'][0]}, {action['mouse'][1]})"] if action.get("mouse") else []
    parts += [f"{button} down" for button in action.get("mouse_down", [])] + [f"{button} up" for button in action.get("mouse_up", [])]
    parts += [f"{key!r} down" if key == " " else f"{key} down" for key in action.get("keys_down", [])]
    parts += [f"{key!r} up" if key == " " else f"{key} up" for key in action.get("keys_up", [])]
    return ", ".join(parts) or "nothing"


def write(trial: Path) -> str:
    """The trial's trajectory from its recording, or why there is none."""
    if (trial / "agent" / "trajectory.json").exists():
        return "has a trajectory already"
    recording = trial / "verifier" / "recording"
    if not (recording / "meta.json").exists():
        return "has no recording"
    meta = json.loads((recording / "meta.json").read_text())
    actions = [json.loads(line) for line in (recording / "actions.jsonl").read_text().splitlines() if line.strip()]
    kept = sorted(json.loads(line)["frame"] for line in (recording / "frames.jsonl").read_text().splitlines() if line.strip())
    out = trial / "agent"
    (out / "images").mkdir(parents=True, exist_ok=True)

    def when(frame: int) -> str:
        return datetime.fromtimestamp(meta["started"] + frame / FPS, timezone.utc).isoformat()

    def shown(frame: int, text: str) -> list[dict]:
        """Text, then the frame, copied beside the trajectory."""
        shutil.copyfile(recording / "frames" / f"{frame}.png", out / "images" / f"{frame}.png")
        return [{"type": "text", "text": text}, {"type": "image", "source": {"media_type": "image/png", "path": f"images/{frame}.png"}}]

    if json.loads((trial / "config.json").read_text())["agent"]["name"] == IDLE:
        name, code = "idle-agent", (ROOT / "solvers" / "idle-agent" / "solver.py").read_text().rstrip("\n")
        intro = "The idle agent's script, solvers/idle-agent/solver.py, which never acts"
    else:
        name, code = "oracle", script(trial, meta["game"]).rstrip("\n")
        intro = "The oracle's script, solution/oracle/solver.py, which decides every action"
    steps = [{"step_id": 1, "timestamp": when(0), "source": "system", "message": f"{intro}:\n\n```python\n{code}\n```"},
             {"step_id": 2, "timestamp": when(0), "source": "user", "message": shown(kept[0], f"brief:\n{meta.get('brief', '')}\n\nframe {kept[0]}:")}]
    last_shown = kept[0]
    for n, entry in enumerate(actions, 1):
        before = max((f for f in kept if f < entry["frame"]), default=kept[0])  # the frame the action followed
        if before != last_shown:
            steps.append({"step_id": len(steps) + 1, "timestamp": when(before), "source": "user", "message": shown(before, f"frame {before}:")})
            last_shown = before
        message = describe(entry.get("action") or {}) + (f"\n{entry['notes']}" if entry.get("notes") else "")
        steps.append({"step_id": len(steps) + 1, "timestamp": when(entry["frame"]), "source": "agent", "message": message, "llm_call_count": 0,
                      "tool_calls": [{"tool_call_id": f"act-{n}", "function_name": "act", "arguments": entry.get("action") or {}}]})
    result = meta.get("result") or {}
    end = kept[-1]
    steps.append({"step_id": len(steps) + 1, "timestamp": when(end), "source": "user",
                  "message": shown(end, f"frame {end}: the game {'ended' if meta.get('done') else 'stopped'} with score {meta.get('score')}"
                                        + (f" and performance {result['performance']}" if "performance" in result else "") + ".")})
    trajectory = {
        "schema_version": "ATIF-v1.8",
        "session_id": meta["id"],
        "agent": {"name": name, "version": "1.0.0"},
        "steps": steps,
        "final_metrics": {"total_steps": len(steps)},
    }
    Trajectory.model_validate(trajectory)  # as Harbor reads it
    (out / "trajectory.json").write_text(json.dumps(trajectory, indent=1, ensure_ascii=False))
    return f"{len(actions)} actions, {len(steps)} steps"


if __name__ == "__main__":
    job = Path(sys.argv[1])
    for trial in sorted(p for p in job.iterdir() if (p / "result.json").exists()):
        print(f"{trial.name}: {write(trial)}")
