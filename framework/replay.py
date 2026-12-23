"""Replay a recorded game from its seed and actions, every frame of it, as a GIF or WebP that plays it once in real time.

    uv run python -m framework.replay <recording> <out.gif or out.webp> [--size 384] [--fps 24] [--outputs out.json]

<recording> is a recording's folder (framework/RECORDINGS.md), such as one holding the meta.json and actions.jsonl
that a logged game's page downloads, a Harbor trial's folder, whose scored game is in verifier/recording/, or a logged
game's address, on the logging endpoint, https://recordings.quickgamebench.com/games/<id>, or its page on the site,
https://quickgamebench.com/recordings/?id=<id>, whose files are fetched first: its id is all a game needs to be fetched.

The games are deterministic (games/REQUIREMENTS.md), so a recording's seed and actions redraw every frame of its game
exactly, as the game server stepped it (server.py): frame 0 is the reset, and each frame n after it one step with the
action recorded at n, or none. Escape never reaches the game, and while paused the game is not stepped and its frame
stays: releases and cursor moves wait for the resume, and presses for a step, as the server and the player hold them.
Every frame the recording kept is checked against the replay, and so is the score the game ended on, so the replay of
a game that has changed since it was played stops rather than show a game that never happened. People's games keep no
frames, only their seed and actions, so for them the score is the check. The game replayed is the one in this
checkout, so a game changed since it was played replays from a checkout of the version it was played on.

It has every frame at --fps 24, the game's own rate, or fewer at a lower rate, each shown for as long as it was on
screen, so the game plays in its own time, once, and stays on its last frame: it never loops. A GIF's frames
share one palette of 256 colors, made from the recording's kept frames, so each frame after the first holds only what
changed. A WebP keeps every color and is about a third the size, which suits the site: the homepage's replays are WebP.

For a Harbor trial, --outputs also writes what the solver's model output over the game, from its trace,
agent/trajectory.json: each reply and each tool call it made, at the frame of the game it came out at, so a page can
show them as the replay plays.
"""

import argparse
import asyncio
import json
import re
import tempfile
import urllib.parse
import urllib.request
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image

from framework.action import Action
from framework.browser import BrowserGame, launch_browser
from framework.env import FPS, FRAME_SIZE
from framework.server import PAUSE, action_from_json


LOGGED = "https://recordings.quickgamebench.com"  # the logging endpoint, where people's games are kept


class ReplayMismatch(Exception):
    """A frame the recording kept differs from the replay's: the game is not the one that was played."""


def recording_of(source: str, scratch: Path) -> Path:
    """The folder of the recording a source names: a recording's own folder, a Harbor trial's, or, fetched into
    scratch, a logged game's address on the logging endpoint or its page on the site."""
    if source.startswith(("http://", "https://")):
        return fetch_logged(source, scratch)
    path = Path(source)
    if (path / "verifier" / "recording" / "meta.json").is_file():
        return path / "verifier" / "recording"
    if (path / "meta.json").is_file():
        return path
    raise SystemExit(f"{source} is not a recording, a Harbor trial or a logged game's page")


def fetch_logged(page: str, scratch: Path) -> Path:
    """A logged game's files from the logging endpoint (framework/RECORDINGS.md), in the recording format: its meta.json
    and actions.jsonl. page is the game's address on the endpoint, https://recordings.quickgamebench.com/games/<id>, or
    its page on the site, https://quickgamebench.com/recordings/?id=<id>, which names its endpoint with ?log= if not that
    one. A game's id is all the endpoint needs to give its files, and it keeps no frames, so the score is the check."""
    address, _, query = page.partition("?")
    asked = urllib.parse.parse_qs(query)
    if "id" in asked:  # the site's page of the game
        address = f"{asked.get('log', [LOGGED])[0].rstrip('/')}/games/{asked['id'][0]}"
    address = address.rstrip("/")
    out = scratch / address.rsplit("/", 1)[1]
    out.mkdir(parents=True, exist_ok=True)
    for name in ("meta.json", "actions.jsonl"):
        # Named, as the endpoint's own domain turns away Python's default user agent.
        request = urllib.request.Request(f"{address}/{name}", headers={"User-Agent": "realtime-framework replay"})
        (out / name).write_bytes(urllib.request.urlopen(request, timeout=60).read())
    return out


def load(recording: Path) -> tuple[dict, dict[int, Action]]:
    """A recording's meta.json, and its actions by the frame each produced. A note with no action is no input."""
    meta = json.loads((recording / "meta.json").read_text())
    actions = {}
    for line in (recording / "actions.jsonl").read_text().splitlines():
        record = json.loads(line)
        if record.get("action"):
            actions[record["frame"]] = action_from_json(record["action"])
    return meta, actions


async def replay(game: str, seed: int, actions: dict[int, Action], frames: int, pauses: list[dict] = ()) -> AsyncIterator[tuple[int, np.ndarray, dict]]:
    """Each frame of a game, 0 to frames, as an RGB array with the game's state, from its seed and the actions by the frame each produced,
    stepped as the server steps a game it plays (server.py), pauses included: {"frame": n, "paused": ...} each, as in
    a recording's meta.json."""
    changes: dict[int, list[bool]] = {}
    for change in pauses:
        changes.setdefault(change["frame"], []).append(change["paused"])
    pw, browser = await launch_browser()
    try:
        played = await BrowserGame.open(browser, game)
        frame, state = await played.reset(seed)
        yield 0, frame, state
        paused = False
        held_back = Action()  # releases and cursor moves made while paused, given to the game when it resumes
        step_input = Action()  # presses made while paused, given to the game only by a step
        for n in range(1, frames + 1):
            action = actions.get(n, Action())
            # A pause or resume is Escape with its change recorded, as a Harbor task's engine ignores Escape; a step,
            # one frame of play while paused, is recorded as playing at n and paused again at n + 1.
            toggle = PAUSE in action.keys_down and bool(changes.get(n))
            step = paused and not toggle and changes.get(n) == [False]
            if toggle:
                paused = not paused
            action = replace(action, keys_down=action.keys_down - {PAUSE}, keys_up=action.keys_up - {PAUSE})
            if paused:
                held_back = held_back.merge(Action(mouse=action.mouse, mouse_up=action.mouse_up, keys_up=action.keys_up,
                                                   pointer_path=[{**p, "mouse_down": []} for p in action.pointer_path]))
                step_input = step_input.merge(Action(mouse_down=action.mouse_down, keys_down=action.keys_down,
                                                     pointer_path=action.pointer_path))
                if step:
                    step_action = held_back.merge(step_input)
                    step_action.pointer_path = step_input.pointer_path
                    frame, state = await played.step(step_action)
                    held_back = step_input = Action()
            else:
                frame, state = await played.step(held_back.merge(action))
                held_back = step_input = Action()
            yield n, frame, state
    finally:
        await browser.close()
        await pw.stop()


def outputs(trial: Path) -> list[dict]:
    """What a Harbor trial's model output over its game, from the trace, agent/trajectory.json, in Harbor's ATIF format:
    each agent step's reply and the code or input of each tool call it made, as {"frame": n, "text": ...}, n the frame
    of the scored game on screen when it came out, from the step's time and the time the game started, at 24 a second.
    Output before the game started is at frame 0."""
    started = json.loads((trial / "verifier" / "recording" / "meta.json").read_text())["started"]
    found = []
    for step in json.loads((trial / "agent" / "trajectory.json").read_text()).get("steps", []):
        if step.get("source") != "agent" or not step.get("timestamp"):
            continue
        # A solver's own note of when it asked and answered, as the model solvers add at the end, and once added at the
        # start, on one line or on several, is not the model's.
        parts = [re.sub(r"^<metadata>.*?</metadata>\n?|\n?<metadata>.*?</metadata>$|\n?\(asked at frame \d+, out at frame \d+\)$", "", (step.get("message") or "").strip(),
                        flags=re.DOTALL)]
        for call in step.get("tool_calls") or []:
            arguments = call.get("arguments") or {}
            parts.append(arguments["code"] if isinstance(arguments.get("code"), str) else f"{call.get('function_name')}({json.dumps(arguments)})")
        text = "\n".join(part.strip() for part in parts if part.strip())
        if text:
            at = datetime.fromisoformat(step["timestamp"].replace("Z", "+00:00")).timestamp()
            found.append({"frame": max(0, round((at - started) * FPS)), "text": text})
    return sorted(found, key=lambda output: output["frame"])


def _image(rgb: np.ndarray, size: int) -> Image.Image:
    """A frame at size by size, each pixel the mean of those it covers."""
    image = Image.fromarray(rgb)
    return image if size == FRAME_SIZE else image.resize((size, size), Image.Resampling.BOX)


def _palette(recording: Path, first: np.ndarray, size: int) -> Image.Image:
    """One palette of 256 colors for every frame, from the colors of the recording's kept frames, which run through
    the whole game, and of the replay's first frame."""
    kept = [np.asarray(Image.open(path).convert("RGB")) for path in sorted((recording / "frames").glob("*.png"))]
    sample = np.concatenate([np.asarray(_image(rgb, size)) for rgb in [first, *kept]], axis=0)
    return Image.fromarray(sample).quantize(colors=256, method=Image.Quantize.MEDIANCUT)


async def write_replay(recording: Path, out: Path, size: int = 384, fps: int = FPS) -> dict:
    """Replay a recording into a GIF or, for an out ending in .webp, a WebP, checking each frame it kept, and say
    what was written."""
    webp = out.suffix.lower() == ".webp"
    meta, actions = load(recording)
    listed = recording / "frames.jsonl"  # a person's game has none
    kept = {json.loads(line)["frame"] for line in listed.read_text().splitlines()} if listed.is_file() else set()
    images, times, palette, checked = [], [], None, 0
    state = {}
    async for n, frame, state in replay(meta["game"], meta["seed"], actions, meta["frames"], meta.get("pauses") or []):
        if n in kept and (recording / "frames" / f"{n}.png").is_file():
            seen = np.asarray(Image.open(recording / "frames" / f"{n}.png").convert("RGB"))
            if not np.array_equal(seen, frame):
                differ = int(np.any(seen != frame, axis=2).sum())
                raise ReplayMismatch(f"frame {n} of {recording} differs from its replay in {differ} pixels: "
                                     f"the game has changed since it was played, or the recording is not of this game")
            checked += 1
        if palette is None and not webp:
            palette = _palette(recording, frame, size)
        # At fps below the game's, a frame goes in when the clock reaches its next 1/fps.
        if n == 0 or (n * fps) // FPS != ((n - 1) * fps) // FPS:
            image = _image(frame, size)
            images.append(image if webp else image.quantize(palette=palette, dither=Image.Dither.NONE))
            times.append(n / FPS)
    if isinstance(meta.get("score"), (int, float)) and abs(state.get("score", 0) - meta["score"]) > 1e-9:
        raise ReplayMismatch(f"the replay of {recording} ends on a score of {state.get('score')}, and the game on {meta['score']}: "
                             f"the game has changed since it was played, or the recording is not of this game")
    # Each frame shows until the next is due, and the last for its own 1/24 s, after which it stays, in whole
    # milliseconds for a WebP and hundredths of a second for a GIF, rounded where they add up, so the game keeps its own time.
    tick = 1000 if webp else 100
    ends = [*times[1:], (meta["frames"] + 1) / FPS]
    durations = [(round(end * tick) - round(start * tick)) * 1000 // tick for start, end in zip(times, ends)]
    out.parent.mkdir(parents=True, exist_ok=True)
    # Played once: a WebP with a loop count of 1, and a GIF with none, which browsers play once.
    extra = {"quality": 70, "method": 4, "loop": 1} if webp else {}
    images[0].save(out, save_all=True, append_images=images[1:], duration=durations, **extra)
    return {"game": meta["game"], "frames": meta["frames"] + 1, "out_frames": len(images), "checked": checked,
            "seconds": round((meta["frames"] + 1) / FPS, 2), "bytes": out.stat().st_size}


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay a recorded game, every frame of it, as a GIF or WebP that plays it once in real time.")
    parser.add_argument("recording", help="a recording's folder, a Harbor trial's folder, or a logged game's page")
    parser.add_argument("out", type=Path, help="the GIF to write, or a WebP for a path ending in .webp")
    parser.add_argument("--size", type=int, default=384, help="its width and height in pixels (default: 384, half the game's)")
    parser.add_argument("--fps", type=int, default=FPS, help=f"its frames a second, at most the game's {FPS} (default: {FPS}, every frame)")
    parser.add_argument("--outputs", type=Path, help="for a Harbor trial, also write what its model output, by frame, as JSON")
    args = parser.parse_args()
    if not 1 <= args.fps <= FPS:
        parser.error(f"--fps is from 1 to {FPS}")
    if args.outputs and not (Path(args.recording) / "agent" / "trajectory.json").is_file():
        parser.error("--outputs needs a Harbor trial's folder, whose trace is agent/trajectory.json")
    with tempfile.TemporaryDirectory() as scratch:
        result = asyncio.run(write_replay(recording_of(args.recording, Path(scratch)), args.out, args.size, args.fps))
    if args.outputs:
        found = outputs(Path(args.recording))
        args.outputs.write_text(json.dumps(found, indent=1) + "\n")
        print(f"{args.outputs}: {len(found)} outputs of the model")
    print(f"{args.out}: {result['game']}, {result['frames']} frames, {result['seconds']} s, "
          f"{result['out_frames']} in {args.out.suffix[1:].upper()}, {result['checked']} kept frames and the score checked against the recording, {result['bytes'] / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
