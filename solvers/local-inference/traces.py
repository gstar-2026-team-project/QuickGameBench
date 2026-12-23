"""Save this solver's trace in its recordings/ folder: every turn of the game, as the model was asked and what it wrote.

Each run gets one folder, named by the run's time in UTC and a short random hash:
  solvers/local-inference/recordings/YYYY-MM-DD-HH-MM-SS-<hash>/
    instructions.txt  the instructions the model was given, with the game's brief
    turns.jsonl       one line per turn, with the time to the millisecond: the frame it was asked about and the frame its
                      output arrived at, the seconds it took, split into comms, prefill and decode as the server timed
                      them, the text sent, the model's output, its tokens and each token's log-prob
    images/           the frame each turn was asked about, NNNN.png
    meta.json         the run's model, settings and outcome: turns, tokens and the game recording, and the
                      reasoning effort the prompt set, if it set one
recordings/index.jsonl has one line per run: game recording, trace folder.

`python traces.py --atif <out>` also writes the newest run as Harbor's ATIF trajectory, for the Harbor agent in
agent.py: <out>/trajectory.json, with the run's folder copied to <out>/run/, its frames at half size, since a game
has hundreds and the game's recording has them whole.
The conversation is the game's one sequence: the instructions, then each turn's frame and status line as a user step,
and the model's output as an agent step, before a <metadata> block the model never saw, from metadata().
"""

import datetime
import json
import secrets
import shutil
import struct
import sys
import time
import zlib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the repository root, for `framework`

from framework import png  # noqa: E402
from framework.viewer import render as render_trace  # noqa: E402

RECORDINGS = Path(__file__).resolve().parent / "recordings"


def timestamp() -> str:
    """The time now in UTC, to the millisecond."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Run:
    def __init__(self, started: float, model: str, config: str, instructions: str, effort: str = ""):
        stamp = time.strftime("%Y-%m-%d-%H-%M-%S", time.gmtime(started))
        self.folder = RECORDINGS / f"{stamp}-{secrets.token_hex(3)}"
        (self.folder / "images").mkdir(parents=True)
        (self.folder / "instructions.txt").write_text(instructions, encoding="utf-8")
        self.settings = {"model": model, "config": config, "effort": effort}
        self.turns = 0
        self.lines = open(self.folder / "turns.jsonl", "a")

    def turn(self, record: dict, image: bytes) -> None:
        """Record one turn, with the frame it was asked about saved as a file."""
        self.turns += 1
        name = f"images/{self.turns:04d}.png"
        (self.folder / name).write_bytes(image)
        self.lines.write(json.dumps({"at": timestamp(), "turn": self.turns, "image": name, **record}) + "\n")
        self.lines.flush()

    def finish(self, recording: str | None, outcome: dict) -> Path:
        self.lines.close()
        (self.folder / "meta.json").write_text(json.dumps({**self.settings, **outcome, "recording": recording}, indent=1))
        with open(RECORDINGS / "index.jsonl", "a") as f:
            f.write(json.dumps({"recording": recording, "trace": self.folder.name}) + "\n")
        try:
            to_atif(self.folder, self.folder)
            render_trace(self.folder)
        except Exception:
            pass
        return self.folder


def half(data: bytes) -> bytes:
    """A frame as this solver saves it, an RGB PNG with no row filters (framework/png.py), at half its width and height."""
    width, height = struct.unpack(">II", data[16:24])
    chunks, at = [], 8
    while at < len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        if kind == b"IDAT":
            chunks.append(data[at + 8:at + 8 + length])
        at += 12 + length
    rows = np.frombuffer(zlib.decompress(b"".join(chunks)), np.uint8).reshape(height, 1 + width * 3)
    return png.encode(np.ascontiguousarray(rows[:, 1:].reshape(height, width, 3)[::2, ::2]))


def metadata(turn: dict) -> tuple[str, dict]:
    """The <metadata> block at the end of a turn's agent step, which the model never sees, and the same numbers for the step's
    extra: the turn's seconds, split into comms, prefill and decode as the server timed them, its output tokens, and
    the frame it was asked about and the frame its output arrived at, each on its own line, as in
    <metadata>
    model 0.414 s (0.036 comms, 0.171 prefill, 0.207 decode)
    output 22 tokens
    asked at frame 0
    out at frame 8
    </metadata>"""
    split = f"({turn['comms_seconds']:.3f} comms, {turn['prefill_seconds']:.3f} prefill, {turn['decode_seconds']:.3f} decode)"
    line = (f"<metadata>\nmodel {turn['seconds']:.3f} s {split}\noutput {turn['completion_tokens']} tokens\n"
            f"asked at frame {turn['asked']}\nout at frame {turn['arrived']}\n</metadata>")
    extra = {"model_seconds": turn["seconds"], **{key: turn[key] for key in ("comms_seconds", "prefill_seconds", "decode_seconds")},
             "asked_frame": turn["asked"], "arrived_frame": turn["arrived"]}
    return line, extra


def to_atif(run: Path, out: Path) -> dict:
    """Write one run as an ATIF trajectory: the instructions, then each turn's frame and status line, and its output."""
    if out.resolve() != run.resolve():
        shutil.copytree(run, out / "run", dirs_exist_ok=True, ignore=shutil.ignore_patterns("images"))
        (out / "run" / "images").mkdir(exist_ok=True)
        for image in sorted((run / "images").glob("*.png")):
            (out / "run" / "images" / image.name).write_bytes(half(image.read_bytes()))
        prefix = "run/"
    else:
        prefix = ""
    meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
    steps = [{"step_id": 1, "source": "system", "message": (run / "instructions.txt").read_text(encoding="utf-8")}]
    for line in (run / "turns.jsonl").read_text().splitlines():
        turn = json.loads(line)
        steps.append({"step_id": len(steps) + 1, "timestamp": turn["at"], "source": "user", "message": [
            {"type": "text", "text": turn["status"]},
            {"type": "image", "source": {"media_type": "image/png", "path": prefix + turn["image"]}}]})
        note, extra = metadata(turn)
        steps.append({"step_id": len(steps) + 1, "timestamp": turn["at"], "source": "agent", "model_name": meta.get("model"),
                      "message": f"{turn['output'].strip()}\n{note}".strip(),
                      "metrics": {"prompt_tokens": turn["prompt_tokens"], "completion_tokens": turn["completion_tokens"],
                                  "cached_tokens": turn["cached_tokens"]}, "extra": extra})
    agent_steps = [s for s in steps if s["source"] == "agent"]
    trajectory = {
        "schema_version": "ATIF-v1.8",
        "session_id": run.name,
        "agent": {"name": "local-inference", "version": "1", "model_name": meta.get("model")},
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
