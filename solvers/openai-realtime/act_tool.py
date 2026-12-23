"""The game tool of openai-realtime: act, and see the screen afterwards.

Nothing here is specific to a game. The only game-specific text an agent gets is the game's own
brief, passed on with the first screen. It plays through one tool:
  act   a short string of actions, such as "click 120 340; wait 6", each standing for an action as
        framework/DESIGN.md defines them (cursor location, key and mouse button down and up) and lasting
        the frames it names, 1 if none, then the frame afterwards. A string is far fewer tokens than the
        same actions as JSON, and the model writes every token before the act can start.
"""

import asyncio
import re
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

INSTRUCTIONS = """You are playing a video game in real time.
Reply with the act call alone. Never write text, not even a word before the call: every word delays your actions.

The game runs at {fps} frames per second and does not wait for you.
While you think, frames go by: each reply takes most of a second, so most of {fps} frames pass before its actions arrive.
So the screen you see is already old when your actions arrive.

How to play well:
- Read the game's brief, which comes with the first screen. It gives the goal and the key controls.
- Think briefly, then commit. Make each act do what you can predict from this screen, and end it where you need to see what happened (for example, where something landed) before the next step.
  Carry each step out from start to finish: for example, moving something into place, or a press, a drag and its release.
  If several things on screen need input and none depends on another, handle them all in one act, in order.
- Stop the input once a step is done: a key or button still held keeps acting on whatever comes next.
- Allow for the delay. Each result gives the frame number, so you can tell how many frames passed while you planned.
- Timing is in frames. An action lasts the frames it names, 1 if none: its input applies on the first frame, and the next action on the frame after the last.
  So "hold a 10" holds a for 10 frames, and "wait 5" waits 5 frames.
  An act can last up to {max_frames} frames (2 s). That is a limit, not a target.
  If something new will appear within a few frames of your last input, end the act by waiting for it, so the returned screen shows it.
- A key or mouse button stays held from its down to its up, and anything still held when an act ends is released.

The screen is a {size}x{size} image. Cursor positions are in its pixels, with (0, 0) at the top left.

Tool:
- act: a string of actions separated by ";", applied in order, then the screen afterwards, with the frame number.
  An empty string acts on nothing and returns the latest screen.
  Each action is one of these:
    click X Y   move the cursor to (X, Y) and click the left mouse button there
    move X Y    move the cursor to (X, Y), dragging if a mouse button is held
    down K      press K and keep it held
    up K        release K
    tap K       press and release K
    hold K F    hold K for F frames, then release it
    wait F      send nothing for F frames
  Any other action lasts 1 frame, or F frames if it ends with a number F, as in "move 200 100 4".
  K is a key as a browser names it (KeyboardEvent.key), such as a, Z, 7, space, Enter, Shift, Escape or ArrowLeft, or a mouse button: mouse (the left one), mouse_middle or mouse_right.
  For example, "click 120 340; wait 6" clicks and waits 6 frames, and "move 100 100; down mouse; move 200 100 4; up mouse" drags from (100, 100) to (200, 100).
  Write only actions in the string: an action it cannot read is left out, and the result says which.

Play until act says the episode is over, even if the goal looks out of reach. Use only this tool."""

ACT_SCHEMA = {
    "type": "object",
    "properties": {
        "actions": {"type": "string", "description": 'Actions in order, separated by ";", such as "click 120 340; wait 6"'},
    },
    "required": ["actions"],
}
BUTTON_NAMES = {"mouse": "left", "mouse_left": "left", "mouse_middle": "middle", "mouse_right": "right"}
VERBS = "click, move, down, up, tap, hold or wait"
# Keys the browser names with a word (KeyboardEvent.key), by their names in lower case: any other key is one character.
NAMED_KEYS = {name.lower(): name for name in [
    "Enter", "Shift", "Control", "Alt", "Meta", "Escape", "Tab", "Backspace", "Delete", "Insert", "CapsLock", "Home", "End",
    "PageUp", "PageDown", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", *(f"F{n}" for n in range(1, 13))]}


def instructions() -> str:
    return INSTRUCTIONS.format(fps=FPS, size=IMAGE_SIZE, max_frames=MAX_FRAMES)


def _number(word: str, step: str) -> float:
    try:
        return float(word)
    except ValueError:
        raise ValueError(f'"{step}": {word} is not a number') from None


def _frames(words: list[str], step: str) -> dict[str, int]:
    """The frames field for the optional count that ends an action."""
    if len(words) > 1:
        raise ValueError(f'"{step}" has too many arguments')
    return {"frames": round(_number(words[0], step))} if words else {}


def _press(key: str, down: bool, up: bool, step: str) -> dict[str, list[str]]:
    """The fields that press, release or tap one key or mouse button."""
    if button := BUTTON_NAMES.get(key.lower()):
        return {**({"mouse_down": [button]} if down else {}), **({"mouse_up": [button]} if up else {})}
    name = key_name(key)
    name = name if len(name) == 1 else NAMED_KEYS.get(name.lower())
    if name is None:
        raise ValueError(f'"{step}": {key} is not a key')  # such as "down Arrow", meant as ArrowDown
    return {**({"keys_down": [name]} if down else {}), **({"keys_up": [name]} if up else {})}


def _read(step: str) -> list[dict[str, Any]]:
    """The fields to_action reads for one action: one set, or two for a hold."""
    verb, *words = re.sub(r"[(),\[\]]", " ", step).split()  # "click(120, 340)" reads as "click 120 340"
    verb = {"release": "up"}.get(verb.lower(), verb.lower())  # the model often writes release for up
    if verb == "hold" and len(words) == 1:  # and hold with no frame count for down
        verb = "down"
    if verb in ("click", "move"):
        if len(words) < 2:
            raise ValueError(f'"{step}" needs X and Y')
        action = {"cursor": [_number(words[0], step), _number(words[1], step)], **_frames(words[2:], step)}
        return [action | {"mouse_down": ["left"], "mouse_up": ["left"]} if verb == "click" else action]
    if verb in ("down", "up", "tap"):
        if not words:
            raise ValueError(f'"{step}" needs a key or mouse button')
        return [{**_press(words[0], verb != "up", verb != "down", step), **_frames(words[1:], step)}]
    if verb == "hold":
        if len(words) != 2:
            raise ValueError(f'"{step}" needs a key or mouse button and a frame count')
        return [{**_press(words[0], True, False, step), **_frames(words[1:], step)}, _press(words[0], False, True, step)]
    if verb == "wait":
        if len(words) != 1:
            raise ValueError(f'"{step}" needs a frame count')
        return [_frames(words, step)]
    raise ValueError(f'"{step}": an action starts with {VERBS}')


def parse(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """The actions a string such as "click 120 340; wait 6" stands for, as the fields to_action reads, and what is wrong
    with each action that cannot be read. Those are left out and the rest applied, so one bad action does not cost a reply."""
    actions, problems = [], []
    for step in (s.strip() for s in re.split(r"[;\n]", text)):
        if step:
            try:
                actions += _read(step)
            except ValueError as e:
                problems.append(str(e))
    return actions, problems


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
