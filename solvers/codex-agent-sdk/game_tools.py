"""The game tool of codex-agent-sdk: act, and see the screen afterwards.

Nothing here is specific to a game. The only game-specific text an agent gets is the game's own
brief, passed on with the first screen. It plays through one tool:
  act   a list of actions as framework/DESIGN.md defines them (cursor location, key and mouse button
        down and up), each lasting the frames it names, 1 if none, then the frame afterwards
"""

import asyncio
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the repository root, for `framework`

from framework import FPS, FRAME_SIZE, Action  # noqa: E402
from framework import png as png_encoding  # noqa: E402
from framework.client import EnvironmentConfig, RemoteSession, SolverConfig  # noqa: E402,F401

IMAGE_SIZE = 384  # frames are 768x768, shown downscaled for speed
SCALE = FRAME_SIZE / IMAGE_SIZE  # image pixels -> frame pixels
MAX_FRAMES = 48  # the frames one act can take, 2 s
EFFORT = "low"  # the reasoning effort, set here and not from the environment

INSTRUCTIONS = """You are playing a video game in real time.

The game runs at {fps} frames per second and does not wait for you.
While you think, frames go by: a tool call with a few seconds of thinking costs about 100 frames.
So the screen you see is already old when your actions arrive.

How to play well:
- Read the game's brief, which comes with the first screen. It gives the goal and the key controls.
- Think briefly, then commit. Make each act do what you can predict from this screen, and end it where you need to see what happened (for example, where something landed) before the next step.
  Carry each step out from start to finish: for example, moving something into place, or a press, a drag and its release.
  If several things on screen need input and none depends on another, handle them all in one act, in order.
- Stop the input once a step is done: a key or button still held keeps acting on whatever comes next.
- Allow for the delay. Each result gives the frame number, so you can tell how many frames passed while you planned.
- Timing is in frames. An action lasts the frames it names, 1 if none: its input applies on the first frame, and the next action on the frame after the last.
  So {{"keys_down": ["a"], "frames": 10}} holds a for 10 frames, and {{"frames": 5}} waits 5 frames.
  An act can last up to {max_frames} frames (2 s). That is a limit, not a target.
  If something new will appear within a few frames of your last input, end the act by waiting for it, so the returned screen shows it.
- A key or mouse button stays held from its down to its up, and anything still held when an act ends is released. A down and an up in the same action is a tap.

The screen is a {size}x{size} image. Cursor positions are in its pixels, with (0, 0) at the top left.

Tool:
- act: a list of actions, applied in order, then the screen afterwards, with the frame number.
  An empty list acts on nothing and returns the latest screen.
  An action has any of these fields, all optional:
    cursor      [x, y], the mouse position in image pixels
    keys_down   keys pressed this frame
    keys_up     keys released this frame
    mouse_down  mouse buttons pressed this frame: "left", "middle" or "right"
    mouse_up    mouse buttons released this frame
    frames      how many frames the action lasts, from 1 (the default) to {max_frames}
  Any key can be used, named as a browser names it (KeyboardEvent.key): for example "a", "Z", "7", " " for Space, "Enter", "Shift", "Escape", "ArrowLeft".

Play until act says the episode is over, even if the goal looks out of reach. Use only this tool."""

KEYS = {"type": "array", "items": {"type": "string"}}
BUTTONS = {"type": "array", "items": {"type": "string", "enum": ["left", "middle", "right"]}}
ACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "cursor": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2, "description": "Mouse position [x, y] in image pixels"},
        "keys_down": {**KEYS, "description": "Keys pressed this frame (any KeyboardEvent.key name)"},
        "keys_up": {**KEYS, "description": "Keys released this frame"},
        "mouse_down": {**BUTTONS, "description": "Mouse buttons pressed this frame"},
        "mouse_up": {**BUTTONS, "description": "Mouse buttons released this frame"},
        "frames": {"type": "integer", "minimum": 1, "maximum": MAX_FRAMES, "description": "How many frames the action lasts, 1 if left out: its input applies on the first, and held keys and buttons stay held"},
    },
    "additionalProperties": False,
}
ACT_SCHEMA = {
    "type": "object",
    "properties": {
        "actions": {"type": "array", "maxItems": MAX_FRAMES, "items": ACTION_SCHEMA, "description": f"Actions in order, at most {MAX_FRAMES} frames in all"},
    },
    "required": ["actions"],
}


def instructions() -> str:
    return INSTRUCTIONS.format(fps=FPS, size=IMAGE_SIZE, max_frames=MAX_FRAMES)


def png(rgb: np.ndarray) -> bytes:
    rows = np.arange(IMAGE_SIZE) * rgb.shape[0] // IMAGE_SIZE
    columns = np.arange(IMAGE_SIZE) * rgb.shape[1] // IMAGE_SIZE
    return png_encoding.encode(np.ascontiguousarray(rgb[rows[:, None], columns]))


def _to_frame(xy) -> tuple[int, int]:
    x, y = (min(FRAME_SIZE - 1, max(0, round(float(v) * SCALE))) for v in xy)
    return x, y


# Names models often use for keys, mapped to the browser's KeyboardEvent.key names the games receive.
KEY_ALIASES = {"space": " ", "spacebar": " ", "esc": "Escape", "return": "Enter", "left": "ArrowLeft", "right": "ArrowRight",
               "up": "ArrowUp", "down": "ArrowDown", "del": "Delete", "ctrl": "Control"}


def key_name(key: str) -> str:
    """A key as the browser names it: "Space" and "Spacebar" become " ", "KeyA" becomes "a", "Digit7" becomes "7"."""
    if len(key) == 4 and key.startswith("Key") and key[3].isalpha():
        return key[3].lower()
    if len(key) == 6 and key.startswith("Digit") and key[5].isdigit():
        return key[5]
    return KEY_ALIASES.get(key.lower(), key) if len(key) > 1 else key


def to_action(data: dict[str, Any]) -> Action:
    """The interface action for one frame, with the cursor scaled from image to frame pixels."""
    return Action(
        mouse=_to_frame(data["cursor"]) if data.get("cursor") else None,
        keys_down={key_name(k) for k in data.get("keys_down") or []},
        keys_up={key_name(k) for k in data.get("keys_up") or []},
        mouse_down=set(data.get("mouse_down") or []),
        mouse_up=set(data.get("mouse_up") or []),
    )


class GameTools:
    """act over a RemoteSession, returning (png bytes, status text)."""

    def __init__(self, session: RemoteSession):
        self.session = session
        self._told = False  # whether the game's brief has been passed on
        # Acts run one at a time: one sent alongside another starts once the other is done.
        self._turn = asyncio.Lock()

    def observation(self, note: str = "") -> tuple[bytes, str]:
        s = self.session
        status = f"frame {s.frame_index} ({s.frame_index / FPS:.1f} s)"
        if s.done:
            status += ". The episode is over; stop playing."
        text = f"{note} {status}".strip()
        if not self._told:
            self._told = True
            if s.brief:
                text = f"Game brief:\n{s.brief}\n{text}"
        return png(s.latest_frame()), text

    async def _next_frame(self) -> None:
        # Inputs sent within the same frame would merge, so wait for a new frame before the next one.
        await asyncio.to_thread(self.session.wait_for_frame, self.session.frame_index, 2.0)  # the next frame

    def note(self, text: str) -> None:
        """Record the agent's own words (any text it writes besides tool calls) as notes at the current frame."""
        if text.strip():
            self.session.act(Action(), notes=text.strip())

    async def act(self, actions: list[dict[str, Any]]) -> tuple[bytes, str]:
        async with self._turn:
            return await self._act(actions)

    async def _act(self, actions: list[dict[str, Any]]) -> tuple[bytes, str]:
        applied = used = 0  # actions done, and the frames they took
        keys: set[str] = set()  # held at this point of the act
        buttons: set[str] = set()
        try:
            for data in actions:
                if self.session.done or used >= MAX_FRAMES:
                    break
                action = to_action(data)
                keys = (keys - action.keys_up) | (action.keys_down - action.keys_up)
                buttons = (buttons - action.mouse_up) | (action.mouse_down - action.mouse_up)
                if not action.is_empty():
                    if not applied:
                        # A call comes at any moment between frames. Sent at once, its first input could reach the server
                        # just after it stepped a frame that has not reached us yet, and merge with the next input, sent
                        # when that frame arrives. So it waits for a new frame, as every later input does.
                        await self._next_frame()
                    self.session.act(action)
                frames = min(max(1, int(data.get("frames") or 1)), MAX_FRAMES - used)
                for _ in range(frames):  # the input applies on the first frame, and what is held stays held for the rest
                    if self.session.done:
                        break
                    await self._next_frame()
                used += frames
                applied += 1
        finally:
            if (keys or buttons) and not self.session.done:
                self.session.act(Action(keys_up=keys, mouse_up=buttons))
                await self._next_frame()
        return self.observation(f"Applied {applied} action(s) over {used} frame(s).")
