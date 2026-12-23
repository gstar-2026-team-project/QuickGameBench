"""Save this solver's conversation in its recordings/ folder: the client's side of each game.

Each run gets one folder, named by the run's time in UTC and a short hash of the session id:
  solvers/claude-agent-sdk/recordings/YYYY-MM-DD-HH-MM-SS-<hash>/
holding exact copies of the files Claude Code stored for that session, and instructions.txt, the
exact instructions the agent was given.
recordings/index.jsonl has one line per run: game recording, conversation folder.

`python traces.py --atif <out>` also writes the newest run as Harbor's ATIF trajectory, for the Harbor
agent in agent.py: <out>/trajectory.json, the images the model saw in <out>/images/, and
the session files in <out>/session/.
Each agent step's message starts with how long it took and how many of its output tokens were thinking, as
framework/metadata.py writes it, an item a line:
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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the repository root, for `framework`

from framework.metadata import add_metadata  # noqa: E402
from framework.viewer import render as render_trace  # noqa: E402

RECORDINGS = Path(__file__).resolve().parent / "recordings"
CLAUDE_SESSIONS = Path.home() / ".claude" / "projects"


def save_claude_code(session_id: str, recording: str | None, started: float, prompt: str) -> Path | None:
    """Copy the Claude Code session file, and its folder of tool results and subagents if any."""
    found = sorted(CLAUDE_SESSIONS.glob(f"*/{session_id}.jsonl"))
    if not found:
        return None
    stamp = time.strftime("%Y-%m-%d-%H-%M-%S", time.gmtime(started))
    run = RECORDINGS / f"{stamp}-{hashlib.sha1(session_id.encode()).hexdigest()[:6]}"
    run.mkdir(parents=True, exist_ok=True)
    shutil.copy2(found[0], run / found[0].name)
    extra = found[0].with_suffix("")  # <session>/ holds tool results and subagent transcripts
    if extra.is_dir():
        shutil.copytree(extra, run / extra.name, dirs_exist_ok=True)
    (run / "instructions.txt").write_text(prompt, encoding="utf-8")
    with open(RECORDINGS / "index.jsonl", "a") as f:
        f.write(json.dumps({"recording": recording, "conversation": run.name}) + "\n")
    try:
        to_atif(run, run, prompt)
        render_trace(run)
    except Exception:
        pass
    return run


def to_atif(run: Path, out: Path, system_prompt: str | None = None) -> dict:
    """Write one run's conversation as an ATIF trajectory: what the model saw, said and did, step by step."""
    saved = run / "instructions.txt"
    if saved.exists():
        system_prompt = saved.read_text(encoding="utf-8")
    elif system_prompt is None:
        from game_tools import instructions
        system_prompt = instructions()  # traces saved before instructions.txt was kept
    session = next(run.glob("*.jsonl"))
    (out / "images").mkdir(parents=True, exist_ok=True)
    if out.resolve() != run.resolve():
        ignore = shutil.ignore_patterns("images", "trajectory.json", "trace.html")
        shutil.copytree(run, out / "session", dirs_exist_ok=True, ignore=ignore)
    images = 0

    def parts(content) -> list[dict]:
        nonlocal images
        result = []
        for block in content if isinstance(content, list) else [{"type": "text", "text": str(content)}]:
            if block.get("type") == "text" and not block["text"].startswith("[Image: source:"):
                result.append({"type": "text", "text": block["text"]})
            elif block.get("type") == "image" and block.get("source", {}).get("type") == "base64":
                images += 1
                name = f"images/{images:04d}.png"
                (out / name).write_bytes(base64.b64decode(block["source"]["data"]))
                result.append({"type": "image", "source": {"media_type": block["source"]["media_type"], "path": name}})
        return result

    steps = [{"step_id": 1, "source": "system", "message": system_prompt}]
    by_message: dict[str, dict] = {}  # Claude Code stores each block of a reply as its own line
    by_call: dict[str, dict] = {}
    times: dict[int, dict] = {}  # agent step id -> when its input came, its reply ended and its last tool result came, and its thinking tokens
    latest_input = None  # when the latest user message or tool result came
    model = None
    for line in session.read_text().splitlines():
        entry = json.loads(line)
        message = entry.get("message") or {}
        if entry.get("type") == "user":
            latest_input = entry.get("timestamp") or latest_input
        if entry.get("type") == "assistant":
            model = message.get("model") or model
            step = by_message.get(message.get("id"))
            if step is None:
                usage = message.get("usage") or {}
                cached = usage.get("cache_read_input_tokens", 0)
                step = by_message[message.get("id")] = {
                    "step_id": len(steps) + 1, "timestamp": entry.get("timestamp"), "source": "agent", "model_name": model, "message": "",
                    "metrics": {"prompt_tokens": usage.get("input_tokens", 0) + cached + usage.get("cache_creation_input_tokens", 0),
                                "completion_tokens": usage.get("output_tokens", 0), "cached_tokens": cached},
                }
                steps.append(step)
                times[step["step_id"]] = {"asked": latest_input, "thinking": (usage.get("output_tokens_details") or {}).get("thinking_tokens")}
            times[step["step_id"]]["replied"] = entry.get("timestamp")  # each block of the reply is stored as it ends
            for block in message.get("content", []):
                if block["type"] == "text":
                    step["message"] = (step["message"] + "\n" + block["text"]).strip()
                elif block["type"] == "thinking" and block.get("thinking"):
                    step["reasoning_content"] = block["thinking"]
                elif block["type"] == "tool_use":
                    step.setdefault("tool_calls", []).append({"tool_call_id": block["id"], "function_name": block["name"].split("__")[-1], "arguments": block["input"]})
                    by_call[block["id"]] = step
        elif entry.get("type") == "user" and isinstance(message.get("content"), list):
            results = [b for b in message["content"] if b.get("type") == "tool_result"]
            for result in results:
                step = by_call.get(result["tool_use_id"])
                if step is not None:
                    step.setdefault("observation", {"results": []})["results"].append({"source_call_id": result["tool_use_id"], "content": parts(result["content"])})
                    times[step["step_id"]]["answered"] = entry.get("timestamp")
            if not results:
                content = parts(message["content"])
                if content:
                    steps.append({"step_id": len(steps) + 1, "timestamp": entry.get("timestamp"), "source": "user", "message": content})
    for step in steps:
        if step["step_id"] in times:
            add_metadata(step, **times[step["step_id"]], output=step["metrics"]["completion_tokens"])
    agent_steps = [s for s in steps if s["source"] == "agent"]
    trajectory = {
        "schema_version": "ATIF-v1.8",
        "session_id": session.stem,
        "agent": {"name": "claude-agent-sdk", "version": "1", "model_name": model},
        "steps": steps,
        "final_metrics": {
            "total_prompt_tokens": sum(s["metrics"]["prompt_tokens"] for s in agent_steps),
            "total_completion_tokens": sum(s["metrics"]["completion_tokens"] for s in agent_steps),
            "total_cached_tokens": sum(s["metrics"]["cached_tokens"] for s in agent_steps),
            "total_steps": len(steps),
        },
    }
    (out / "trajectory.json").write_text(json.dumps(trajectory, indent=1))
    return trajectory


if __name__ == "__main__" and sys.argv[1:2] == ["--atif"]:
    newest = max((d for d in RECORDINGS.iterdir() if d.is_dir()), key=lambda d: d.name)
    t = to_atif(newest, Path(sys.argv[2]))
    print(f"{len(t['steps'])} steps from {newest.name}")
