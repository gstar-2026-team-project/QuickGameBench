"""Save this solver's trace in its recordings/ folder: every question the model was asked and every answer.

Each run gets one folder, named by the run's time in UTC and a short random hash:
  solvers/openai-decisions/recordings/YYYY-MM-DD-HH-MM-SS-<hash>/
    question.json   the model, the settings, the system message every request starts with, and the questions:
                    the action every step asks, and where, which a click or a move asks next
    steps.jsonl     one line per step: the frames it saw, what was held, the action's probabilities and the
                    action sampled, for a click or a move the cell's probabilities and the cell sampled, each
                    request's token usage, with its cache reads and writes, and when the model was asked and
                    when each answer came back, to the millisecond
    images/         the two images each step sent, NNNN-earlier.png and NNNN-screen.png
    meta.json       the run's outcome: steps and tokens, and the game recording
recordings/index.jsonl has one line per run: game recording, trace folder.

`python traces.py --atif <out>` also writes the newest run as Harbor's ATIF trajectory, for the Harbor
agent in agent.py: <out>/trajectory.json, with the run's folder copied to <out>/run/.
Each request stands alone, with no history appended, so each is a user step with the whole prompt as the model
got it: the system message, the user message with the two frames, and the question with its options. Each
answer is an agent step. There is no separate system step.
"""

import json
import secrets
import shutil
import sys
import time
from pathlib import Path

from questions import QUESTIONS
from framework.metadata import add_metadata
from framework.viewer import render as render_trace

RECORDINGS = Path(__file__).resolve().parent / "recordings"


class Run:
    def __init__(self, started: float, model: str, config: str, system_text: str):
        stamp = time.strftime("%Y-%m-%d-%H-%M-%S", time.gmtime(started))
        self.folder = RECORDINGS / f"{stamp}-{secrets.token_hex(3)}"
        (self.folder / "images").mkdir(parents=True)
        question = {"model": model, "config": config, "system": system_text, "questions": QUESTIONS}
        (self.folder / "question.json").write_text(json.dumps(question, indent=1, ensure_ascii=False))
        self.steps = open(self.folder / "steps.jsonl", "a")

    def step(self, record: dict, earlier: bytes, screen: bytes) -> None:
        n = record["step"]
        (self.folder / "images" / f"{n:04d}-earlier.png").write_bytes(earlier)
        (self.folder / "images" / f"{n:04d}-screen.png").write_bytes(screen)
        self.steps.write(json.dumps(record) + "\n")
        self.steps.flush()

    def finish(self, recording: str | None, outcome: dict) -> Path:
        self.steps.close()
        (self.folder / "meta.json").write_text(json.dumps({**outcome, "recording": recording}, indent=1))
        with open(RECORDINGS / "index.jsonl", "a") as f:
            f.write(json.dumps({"recording": recording, "trace": self.folder.name}) + "\n")
        try:
            render_trace(self.folder)
        except Exception:
            pass
        return self.folder


def top(probabilities: dict[str, float], n: int = 5) -> str:
    return ", ".join(f"{name} {p:.3f}" for name, p in sorted(probabilities.items(), key=lambda kv: -kv[1])[:n])


def to_atif(run: Path, out: Path) -> dict:
    """Write one run as an ATIF trajectory: each request's whole prompt, then the model's answer."""
    shutil.copytree(run, out / "run", dirs_exist_ok=True)
    question = json.loads((run / "question.json").read_text())
    steps = []

    def prompt(record: dict, asked: dict) -> list[dict]:
        """One request as the model got it: the system message, the user message with the two frames, then the question."""
        def image(name: str) -> dict:
            return {"type": "image", "source": {"media_type": "image/png", "path": f"run/images/{record['step']:04d}-{name}.png"}}
        options = ", ".join(str(choice["value"]) for choice in asked["choices"])
        return [{"type": "text", "text": f"System message:\n{question['system']}\n\nUser message:\nearlier (frame {record['earlier_frame']}):"}, image("earlier"),
                {"type": "text", "text": f"screen (frame {record['screen_frame']}):"}, image("screen"),
                {"type": "text", "text": f"holding: {record['holding']}\ncursor: {record['cursor']}\n\n"
                                         f"Question ({asked['name']}): {asked['instructions']}\nOptions: {options}"}]

    def add(source: str, timestamp: str, message, usage: dict | None = None, model: str | None = None, asked: str | None = None) -> None:
        step = {"step_id": len(steps) + 1, "timestamp": timestamp, "source": source, "message": message}
        if source == "agent":
            step["model_name"] = model
            step["metrics"] = {"prompt_tokens": usage.get("input_tokens", 0), "completion_tokens": usage.get("output_tokens", 0),
                               "cached_tokens": (usage.get("input_tokens_details") or {}).get("cached_tokens", 0)}
            # The model answers with no tool call: the solver applies the answer itself, so there is no act time.
            add_metadata(step, asked, timestamp, output=usage.get("output_tokens"),
                         thinking=(usage.get("output_tokens_details") or {}).get("reasoning_tokens"))
        steps.append(step)

    for line in (run / "steps.jsonl").read_text().splitlines():
        record = json.loads(line)
        option, cell = record["option"], record["cell"]
        applied = f"\n{option}{f' at {cell}' if cell else ''} applied at frame {record['acted_frame']}, {record['latency_s']:.2f} s after asking"
        add("user", record["asked_at"], prompt(record, question["questions"]["action"]))
        add("agent", record["action_answered_at"], f"{option} (probability {record['probabilities'].get(option, 0):.3f})\n"
            f"top: {top(record['probabilities'])}" + ("" if cell else applied), record["action_usage"], record["model"], record["asked_at"])
        if cell:
            add("user", record["action_answered_at"], prompt(record, question["questions"][option]))
            add("agent", record["where_answered_at"], f"{cell} (probability {record['where'].get(cell, 0):.3f})\n"
                f"top: {top(record['where'])}" + applied, record["where_usage"], record["model"], record["action_answered_at"])
    agent_steps = [s for s in steps if s["source"] == "agent"]
    trajectory = {
        "schema_version": "ATIF-v1.8",
        "session_id": run.name,
        "agent": {"name": "openai-decisions", "version": "1", "model_name": question["model"]},
        "steps": steps,
        "final_metrics": {
            "total_prompt_tokens": sum(s["metrics"]["prompt_tokens"] for s in agent_steps),
            "total_completion_tokens": sum(s["metrics"]["completion_tokens"] for s in agent_steps),
            "total_cached_tokens": sum(s["metrics"]["cached_tokens"] for s in agent_steps),
            "total_steps": len(steps),
        },
    }
    (out / "trajectory.json").write_text(json.dumps(trajectory, indent=1, ensure_ascii=False))
    return trajectory


if __name__ == "__main__" and sys.argv[1:2] == ["--atif"]:
    newest = max((d for d in RECORDINGS.iterdir() if d.is_dir()), key=lambda d: d.name)
    t = to_atif(newest, Path(sys.argv[2]))
    print(f"{len(t['steps'])} steps from {newest.name}")
