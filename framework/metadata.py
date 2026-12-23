"""The <metadata> block at the end of each agent step's message in a model solver's ATIF trajectory, an item a line,
such as
<metadata>
model 1.234 s
act 0.512 s
output 120 tokens (including 80 thinking)
</metadata>

A solver's traces.py adds it once the run is over, from the solver's own log, so the model never sees it. It holds what
that log has of: the seconds from the step's input to the end of its reply (model), and from there to its last tool
result (act), from timestamps to the millisecond, and the reply's output tokens, with how many of them were thinking.
The same numbers are in the step's extra. The Harbor Hub shows the block as it is, while it rounds the times between
steps to tenths of a second and shows the output tokens without the thinking among them. framework/replay.py leaves
the block out of the model's output.
"""

from datetime import datetime


def _seconds(at: str | float | None) -> float | None:
    """A time as seconds since the epoch, from an ISO 8601 timestamp, as the logs keep them, or from such seconds."""
    if at is None or at == "":
        return None
    if isinstance(at, (int, float)):
        return float(at)
    return datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp()


def add_metadata(step: dict, asked: str | float | None = None, replied: str | float | None = None,
                 answered: str | float | None = None, output: int | None = None, thinking: int | None = None) -> None:
    """Note on an agent step when its input came (asked), its reply ended (replied) and its last tool result came
    (answered), and its output tokens with the thinking among them, as far as they are known."""
    at = {"asked": _seconds(asked), "replied": _seconds(replied), "answered": _seconds(answered)}
    extra, notes = {}, []
    if at["asked"] is not None and at["replied"] is not None:
        extra["model_seconds"] = round(at["replied"] - at["asked"], 3)
        notes.append(f"model {extra['model_seconds']:.3f} s")
    if at["replied"] is not None and at["answered"] is not None:
        extra["act_seconds"] = round(at["answered"] - at["replied"], 3)
        notes.append(f"act {extra['act_seconds']:.3f} s")
    if output is not None:
        notes.append(f"output {output} tokens" + (f" (including {thinking} thinking)" if thinking is not None else ""))
    if thinking is not None:
        extra["thinking_tokens"] = thinking
    if extra:
        step["extra"] = {**(step.get("extra") or {}), **extra}
    if notes and isinstance(step.get("message", ""), str):
        lines = "\n".join(notes)
        # After the step's own message, so the Hub's preview of a step shows what the model did first.
        step["message"] = f"{step.get('message', '')}\n<metadata>\n{lines}\n</metadata>".strip()
