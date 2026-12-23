"""Save this solver's trace in its recordings/ folder: every event of the Realtime session, as it was sent and received.

Each run gets one folder, named by the run's time in UTC and a short random hash:
  solvers/openai-realtime/recordings/YYYY-MM-DD-HH-MM-SS-<hash>/
    instructions.txt  the exact instructions the session was given
    events.jsonl      one line per event, sent or received, with the time to the millisecond: every event but the
                      streamed deltas, whose whole text the matching done event repeats. An image sent is saved in
                      images/ and named there in place of its data.
    images/           every screen sent, NNNN.png
    meta.json         the run's model, settings and outcome: replies, token usage and cost, and the game recording
recordings/index.jsonl has one line per run: game recording, trace folder.

`python traces.py --atif <out>` also writes the newest run as Harbor's ATIF trajectory, for the Harbor agent in
agent.py: <out>/trajectory.json, with the run's folder copied to <out>/run/.
The conversation is the session's: the instructions, then each user message as it was added, and each reply as an
agent step with its calls, whose outputs are their observations. A screen deleted later stays in the trajectory.
"""

import base64
import datetime
import json
import secrets
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the repository root, for `framework`

from framework.metadata import add_metadata  # noqa: E402
from framework.viewer import render as render_trace  # noqa: E402

RECORDINGS = Path(__file__).resolve().parent / "recordings"


def timestamp() -> str:
    """The time now in UTC, to the millisecond."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Run:
    def __init__(self, started: float, model: str, config: str, instructions: str):
        stamp = time.strftime("%Y-%m-%d-%H-%M-%S", time.gmtime(started))
        self.folder = RECORDINGS / f"{stamp}-{secrets.token_hex(3)}"
        (self.folder / "images").mkdir(parents=True)
        (self.folder / "instructions.txt").write_text(instructions, encoding="utf-8")
        self.settings = {"model": model, "config": config}
        self.images = 0
        self.events = open(self.folder / "events.jsonl", "a")

    def event(self, direction: str, event: dict) -> None:
        """Record one event, "sent" or "received", with each image it sends saved as a file."""
        item = event.get("item") or {}
        if any(part.get("type") == "input_image" for part in item.get("content") or []):
            content = []
            for part in item["content"]:
                if part.get("type") == "input_image" and part.get("image_url", "").startswith("data:"):
                    self.images += 1
                    name = f"images/{self.images:04d}.png"
                    (self.folder / name).write_bytes(base64.b64decode(part["image_url"].split(",", 1)[1]))
                    part = {**part, "image_url": name}
                content.append(part)
            event = {**event, "item": {**item, "content": content}}
        self.events.write(json.dumps({"at": timestamp(), direction: event}) + "\n")
        self.events.flush()

    def finish(self, recording: str | None, outcome: dict) -> Path:
        self.events.close()
        (self.folder / "meta.json").write_text(json.dumps({**self.settings, **outcome, "recording": recording}, indent=1))
        with open(RECORDINGS / "index.jsonl", "a") as f:
            f.write(json.dumps({"recording": recording, "trace": self.folder.name}) + "\n")
        try:
            to_atif(self.folder, self.folder)
            render_trace(self.folder)
        except Exception:
            pass
        return self.folder


def to_atif(run: Path, out: Path) -> dict:
    """Write one run as an ATIF trajectory: what the model was given, what it replied and what each call returned."""
    if out.resolve() != run.resolve():
        shutil.copytree(run, out / "run", dirs_exist_ok=True)
        prefix = "run/"
    else:
        prefix = ""
    meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
    steps = [{"step_id": 1, "source": "system", "message": (run / "instructions.txt").read_text(encoding="utf-8")}]
    by_call: dict[str, dict] = {}
    times: dict[int, dict] = {}  # agent step id -> when its reply was asked for, ended and had its last call's output sent
    requested = None  # when the latest response.create was sent
    for line in (run / "events.jsonl").read_text().splitlines():
        record = json.loads(line)
        event = record.get("sent") or record.get("received")
        item = event.get("item") or {}
        if "sent" in record and event["type"] == "response.create":
            requested = record["at"]
        elif "sent" in record and event["type"] == "conversation.item.create" and item.get("type") == "message":
            content = []
            for part in item["content"]:
                if part["type"] == "input_text":
                    content.append({"type": "text", "text": part["text"]})
                elif part["type"] == "input_image":
                    content.append({"type": "image", "source": {"media_type": "image/png", "path": prefix + part["image_url"]}})
            steps.append({"step_id": len(steps) + 1, "timestamp": record["at"], "source": "user", "message": content})
        elif "sent" in record and event["type"] == "conversation.item.create" and item.get("type") == "function_call_output":
            step = by_call.get(item["call_id"])
            if step is not None:
                result = {"source_call_id": item["call_id"], "content": [{"type": "text", "text": item["output"]}]}
                step.setdefault("observation", {"results": []})["results"].append(result)
                times[step["step_id"]]["answered"] = record["at"]
        elif "received" in record and event["type"] == "response.done":
            response = event["response"]
            usage = response.get("usage") or {}
            step = {"step_id": len(steps) + 1, "timestamp": record["at"], "source": "agent", "model_name": meta.get("model"), "message": "",
                    "metrics": {"prompt_tokens": usage.get("input_tokens", 0), "completion_tokens": usage.get("output_tokens", 0),
                                "cached_tokens": (usage.get("input_token_details") or {}).get("cached_tokens", 0)}}
            for output in response.get("output") or []:
                if output["type"] == "message":
                    text = "\n".join(part.get("text", "") for part in output.get("content") or [])
                    step["message"] = (step["message"] + "\n" + text).strip()
                elif output["type"] == "function_call":
                    try:
                        arguments = json.loads(output["arguments"])
                    except ValueError:
                        arguments = output["arguments"]
                    step.setdefault("tool_calls", []).append({"tool_call_id": output["call_id"], "function_name": output["name"], "arguments": arguments})
                    by_call[output["call_id"]] = step
            if response["status"] != "completed":
                step["message"] = (step["message"] + f"\n(reply {response['status']})").strip()
            steps.append(step)
            times[step["step_id"]] = {"asked": requested, "replied": record["at"], "output": usage.get("output_tokens"),
                                      "thinking": (usage.get("output_token_details") or {}).get("reasoning_tokens")}
    for step in steps:
        if step["step_id"] in times:
            add_metadata(step, **times[step["step_id"]])
    agent_steps = [s for s in steps if s["source"] == "agent"]
    trajectory = {
        "schema_version": "ATIF-v1.8",
        "session_id": run.name,
        "agent": {"name": "openai-realtime", "version": "1", "model_name": meta.get("model")},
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
