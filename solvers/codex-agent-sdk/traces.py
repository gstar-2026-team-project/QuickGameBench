"""SDK events, session rollout, and Harbor ATIF export for codex-agent-sdk.

Each agent step's message in the ATIF trajectory starts with how long it took and how many of its output tokens were
reasoning, as framework/metadata.py writes it, an item a line:
<metadata>
model 1.234 s
act 0.512 s
output 120 tokens (including 80 thinking)
</metadata>
"""

import base64
import hashlib
import json
import shutil
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the repository root, for `framework`

from framework.metadata import add_metadata  # noqa: E402
from framework.viewer import render as render_trace  # noqa: E402

RECORDINGS = Path(__file__).resolve().parent / "recordings"


class RunTrace:
    def __init__(self, game: str, url: str, prompt: str, model: str | None = None, effort: str = "", image_size: int | None = None):
        import openai_codex

        self.started = time.monotonic()
        stamp = time.strftime("%Y-%m-%d-%H-%M-%S", time.gmtime())
        self.folder = RECORDINGS / f"{stamp}-{uuid.uuid4().hex[:6]}"
        self.folder.mkdir(parents=True)
        self.rollout = None
        self.meta = {
            "agent": "codex-agent-sdk", "sdk_version": openai_codex.__version__,
            "game": game, "server": url, "started": time.time(),
            "requested_model": model or "codex default",
            "effort": effort,
            "image_size": image_size,
            "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        }
        (self.folder / "instructions.txt").write_text(prompt, encoding="utf-8")
        self.events = (self.folder / "events.jsonl").open("a")

    def event(self, method: str, params: dict) -> None:
        self.events.write(json.dumps({"timestamp": time.time(), "method": method, "params": params}) + "\n")
        self.events.flush()
        if method == "thread/tokenUsage/updated":
            self.meta["usage"] = params["tokenUsage"]["total"]

    def thread(self, thread) -> None:
        data = thread.model_dump(mode="json", by_alias=True)
        self.meta["thread_id"] = data["id"]
        self.meta["model"] = data.get("model") or self.meta.get("model")
        self.meta["runtime_version"] = data["cliVersion"]
        if data.get("path"):
            self.rollout = Path(data["path"])

    def save_rollout(self) -> None:
        if self.rollout is not None and self.rollout.is_file():
            shutil.copy2(self.rollout, self.folder / self.rollout.name)

    def finish(self, status: dict, exit_code: int) -> None:
        self.save_rollout()
        self.events.close()
        self.meta.update({key: value for key, value in status.items() if value is not None})
        self.meta.update(exit_code=exit_code, ended=time.time())
        (self.folder / "meta.json").write_text(json.dumps(self.meta, indent=2))
        with (RECORDINGS / "index.jsonl").open("a") as stream:
            stream.write(json.dumps({"recording": status.get("recording"), "conversation": self.folder.name}) + "\n")
        try:
            to_atif(self.folder, self.folder, "")
            render_trace(self.folder)
        except Exception:
            pass


def to_atif(run: Path, out: Path, system_prompt: str = "") -> dict:
    """Write one run's conversation as an ATIF trajectory: what the model saw, said and did, step by step."""
    if (run / "instructions.txt").exists():
        system_prompt = (run / "instructions.txt").read_text(encoding="utf-8")
    (out / "images").mkdir(parents=True, exist_ok=True)
    if out.resolve() != run.resolve():
        ignore = shutil.ignore_patterns("images", "trajectory.json", "trace.html")
        shutil.copytree(run, out / "session", dirs_exist_ok=True, ignore=ignore)
    rollout = next(run.glob("rollout-*.jsonl"), None)
    if rollout is None:
        raise FileNotFoundError("No session rollout was saved; partial diagnostics are in session/.")
    images = 0

    def parts(content: list[dict]) -> list[dict]:
        nonlocal images
        result = []
        for block in content:
            if block.get("type") in ("input_text", "output_text") and block.get("text"):
                result.append({"type": "text", "text": block["text"]})
            elif block.get("type") == "input_image" and block.get("image_url", "").startswith("data:"):
                header, data = block["image_url"].split(",", 1)
                images += 1
                name = f"images/{images:04d}.png"
                (out / name).write_bytes(base64.b64decode(data))
                result.append({"type": "image", "source": {"media_type": header[5:].split(";")[0], "path": name}})
        return result

    steps = [{"step_id": 1, "source": "system", "message": system_prompt}]
    by_call: dict[str, dict] = {}
    current = None  # the agent step of the model response being read; a token usage record ends it
    times: dict[int, dict] = {}  # agent step id -> when its input came, its reply ended and its last tool result came, and its reasoning tokens
    latest_input = None  # when the latest user message or tool result came
    model = None
    for line in rollout.read_text().splitlines():
        entry = json.loads(line)
        kind, payload = entry.get("type"), entry.get("payload") or {}
        if kind == "turn_context":
            model = payload.get("model") or model
        elif kind == "token_usage_record" and current is not None:
            usage = payload.get("usage") or {}
            current["metrics"] = {"prompt_tokens": usage.get("input_tokens", 0), "completion_tokens": usage.get("output_tokens", 0),
                                  "cached_tokens": usage.get("cached_input_tokens", 0)}
            times[current["step_id"]]["thinking"] = usage.get("reasoning_output_tokens")  # part of the output tokens
            current = None
        elif kind != "response_item":
            continue
        elif payload.get("type") == "message" and payload.get("role") == "user":
            latest_input = entry.get("timestamp") or latest_input
            content = parts(payload.get("content", []))
            if content and not content[0].get("text", "").startswith("<environment_context>"):
                steps.append({"step_id": len(steps) + 1, "timestamp": entry.get("timestamp"), "source": "user", "message": content})
        elif payload.get("type") in ("message", "custom_tool_call", "function_call") and payload.get("role", "assistant") == "assistant":
            if current is None:
                current = {"step_id": len(steps) + 1, "timestamp": entry.get("timestamp"), "source": "agent", "model_name": model, "message": ""}
                steps.append(current)
                times[current["step_id"]] = {"asked": latest_input}
            times[current["step_id"]]["replied"] = entry.get("timestamp")
            if payload["type"] == "message":
                text = "\n".join(p["text"] for p in parts(payload.get("content", [])) if p["type"] == "text")
                current["message"] = (current["message"] + "\n" + text).strip()
            else:
                arguments = {"code": payload["input"]} if payload["type"] == "custom_tool_call" else json.loads(payload.get("arguments") or "{}")
                current.setdefault("tool_calls", []).append({"tool_call_id": payload["call_id"], "function_name": payload["name"], "arguments": arguments})
                by_call[payload["call_id"]] = current
        elif payload.get("type") in ("custom_tool_call_output", "function_call_output"):
            latest_input = entry.get("timestamp") or latest_input
            step = by_call.get(payload.get("call_id"))
            output = payload.get("output")
            content = parts(output) if isinstance(output, list) else [{"type": "text", "text": str(output)}]
            if step is not None:
                step.setdefault("observation", {"results": []})["results"].append({"source_call_id": payload["call_id"], "content": content})
                times[step["step_id"]]["answered"] = entry.get("timestamp")
    for step in steps:
        if step["step_id"] in times:
            add_metadata(step, **times[step["step_id"]], output=(step.get("metrics") or {}).get("completion_tokens"))
    agent_steps = [s for s in steps if s["source"] == "agent" and "metrics" in s]
    trajectory = {
        "schema_version": "ATIF-v1.8",
        "session_id": rollout.stem.removeprefix("rollout-"),
        "agent": {"name": "codex-agent-sdk", "version": "1", "model_name": model},
        "steps": steps,
        "final_metrics": {
            "total_prompt_tokens": sum(s["metrics"]["prompt_tokens"] for s in agent_steps),
            "total_completion_tokens": sum(s["metrics"]["completion_tokens"] for s in agent_steps),
            "total_cached_tokens": sum(s["metrics"]["cached_tokens"] for s in agent_steps),
            "total_steps": len(steps),
        },
    }
    meta_path = run / "meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text())
        trajectory["agent"]["model_name"] = meta.get("model") or model
        trajectory["agent"]["version"] = meta.get("sdk_version", "1")
        usage = meta.get("usage")
        if usage is not None:
            trajectory["final_metrics"].update(
                total_prompt_tokens=usage.get("inputTokens", 0),
                total_completion_tokens=usage.get("outputTokens", 0),
                total_cached_tokens=usage.get("cachedInputTokens", 0),
            )
    (out / "trajectory.json").write_text(json.dumps(trajectory, indent=1))
    return trajectory


if __name__ == "__main__" and sys.argv[1:2] == ["--atif"]:
    newest = max((d for d in RECORDINGS.iterdir() if d.is_dir()), key=lambda d: d.name)
    t = to_atif(newest, Path(sys.argv[2]), (newest / "instructions.txt").read_text())
    print(f"{len(t['steps'])} steps from {newest.name}")
