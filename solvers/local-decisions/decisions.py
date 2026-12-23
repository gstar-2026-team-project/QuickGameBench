"""What local-decisions asks the decision model at each step, and how its answers become input.

It follows the decision-model harness of Generalist Gaming Agents (https://generalistgaming.org/?show=decision):
the model gets the game's brief and two frames, an earlier one and the screen now, and gives a
probability for every option, and the harness samples one from them.
Here each step asks in two parts, so no request lists every action:
  the action, ACTIONS below, in every step:
    wait          no new input
    key_*         hold a key until the next choice: a to z, 0 to 9, the arrows, Space, Enter and Shift
    mouse_down    press the left mouse button and hold it, mouse_up to release it
    click         click somewhere, or move to move the cursor there, dragging if the button is held
  then, only after click or move, where, CELLS below: the centre of a cell of a GRID x GRID grid over the screen.
Escape is left out: the framework uses it to pause.

The questions are the ones Jev is asked on the leaderboard, word for word, so the models answer the same questions.
Nothing here is specific to a game. The only game-specific text the model gets is the game's own brief.
"""

import base64
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the repository root, for `framework`

from framework import FPS, FRAME_SIZE, Action  # noqa: E402
from framework import png as png_encoding  # noqa: E402

IMAGE_SIZE = 384  # frames are 768x768, sent at half size, as Jev gets them
EARLIER = 6  # the earlier frame is this many frames before the screen, 0.25 s
GRID = 10  # clicks and cursor moves go to the centres of a 10x10 grid over the screen
ACTION, WHERE = "action", "where"  # the names of the two questions

# Each key option: its browser name (KeyboardEvent.key) and what the model is told it is.
ARROWS = {"left": ("ArrowLeft", "the left arrow key"), "right": ("ArrowRight", "the right arrow key"),
          "up": ("ArrowUp", "the up arrow key"), "down": ("ArrowDown", "the down arrow key")}
KEYS = {
    **{f"key_{c}": (c, f"the {c.upper()} key") for c in "abcdefghijklmnopqrstuvwxyz"},
    **{f"key_{d}": (d, f"the {d} key") for d in "0123456789"},
    **{f"key_{name}": key for name, key in ARROWS.items()},
    "key_space": (" ", "the Space bar"),
    "key_enter": ("Enter", "the Enter key"),
    "key_shift": ("Shift", "the Shift key"),
}
ACTIONS = {
    "wait": "Give no new input.",
    **{name: f"Hold {description}." for name, (_, description) in KEYS.items()},
    "mouse_down": "Press the left mouse button where the cursor is, and hold it.",
    "mouse_up": "Release the left mouse button.",
    "click": "Click the left mouse button somewhere on the screen.",
    "move": "Move the mouse cursor somewhere on the screen, dragging if the button is held.",
}
# Each cell, named by where its centre is in percent of the screen, as x05_y95, and that point in frame pixels.
CELLS = {f"x{round((column + 0.5) * 100 / GRID):02d}_y{round((row + 0.5) * 100 / GRID):02d}":
         (int((column + 0.5) * FRAME_SIZE / GRID), int((row + 0.5) * FRAME_SIZE / GRID))
         for row in range(GRID) for column in range(GRID)}

CONTEXT = f"""You are playing a video game in real time. `brief` gives its goal and controls.
`screen` is the screen now, and `earlier` the screen {EARLIER / FPS:g} s before it.
`holding` is what you hold now, and `cursor` where the mouse cursor is, in percent of the screen from the top left."""
ACTION_INSTRUCTIONS = f"""{CONTEXT}
Choose your input for this moment. The game does not wait for you.
A key you choose stays held until your next choice. The left mouse button stays held from mouse_down to mouse_up.
A click presses and releases it at once. Where to click or move is chosen next."""
WHERE_INSTRUCTIONS = {
    kind: f"""{CONTEXT}
{what}
Each option is the centre of a cell of a {GRID}x{GRID} grid over the screen, x percent across from the left and y percent down from the top."""
    for kind, what in (("click", "You are clicking the left mouse button now. Where on the screen?"),
                       ("move", "You are moving the mouse cursor now, dragging if the button is held. Where to on the screen?"))
}
QUESTIONS = {
    ACTION: {ACTION: {"type": "choice", "instructions": ACTION_INSTRUCTIONS, "criteria": ACTIONS}},
    # the cells are named by their position, so they need no description
    **{kind: {WHERE: {"type": "choice", "instructions": text, "criteria": {name: None for name in CELLS}}} for kind, text in WHERE_INSTRUCTIONS.items()},
}


def png(rgb: np.ndarray) -> bytes:
    step = max(1, rgb.shape[0] // IMAGE_SIZE)
    return png_encoding.encode(np.ascontiguousarray(rgb[::step, ::step]))


def _image(image: bytes) -> dict:
    return {"type": "image", "data": "data:image/png;base64," + base64.b64encode(image).decode("ascii")}


def request(model: str, question: str, brief: str, earlier: bytes, screen: bytes, holding: str, cursor: str) -> dict:
    """A System One request: the brief and the two frames as the state, and one of QUESTIONS, ACTION, "click" or "move".

    The images go in `media`, and the state refers to each by its place there, <image:1> and <image:2>, in the order
    the state names them, as OneJev's requests and the model's training rows do."""
    return {
        "model": model,
        "state": {"brief": brief, "earlier": "<image:1>", "screen": "<image:2>", "holding": holding, "cursor": cursor},
        "questions": QUESTIONS[question],
        "media": [_image(earlier), _image(screen)],
    }


def sample(probabilities: dict[str, float], options, rng: random.Random) -> str | None:
    """One of the options, drawn with the probabilities the model gave, None if it gave none of them."""
    names = [name for name, p in probabilities.items() if name in options and p > 0]
    if not names:
        return None
    return rng.choices(names, weights=[probabilities[name] for name in names])[0]


class Player:
    """What is held between choices: a key until the next choice, the left mouse button from mouse_down to mouse_up."""

    def __init__(self):
        self.key: str | None = None  # the browser name of the key held
        self.button = False
        self.cursor: tuple[int, int] | None = None  # in frame pixels, None until the first click or move

    def holding(self) -> str:
        held = [description for key, description in KEYS.values() if key == self.key] + (["the left mouse button"] if self.button else [])
        return " and ".join(held) or "nothing"

    def where(self) -> str:
        if self.cursor is None:
            return "not moved yet"
        x, y = (v / FRAME_SIZE for v in self.cursor)
        return f"x {x:.0%}, y {y:.0%}"

    def action(self, option: str, cell: str | None = None) -> Action:
        """The input for one choice, with the cell a click or move goes to.
        Choosing the held key again keeps it held, and any other choice releases it."""
        key = KEYS[option][0] if option in KEYS else None
        keys_up = {self.key} if self.key and self.key != key else set()
        keys_down = {key} if key and key != self.key else set()
        self.key = key
        mouse, mouse_down, mouse_up = None, set(), set()
        if option == "mouse_down" and not self.button:
            mouse_down, self.button = {"left"}, True
        elif option == "mouse_up" and self.button:
            mouse_up, self.button = {"left"}, False
        elif option in ("click", "move") and cell in CELLS:
            mouse = self.cursor = CELLS[cell]
            if option == "click":  # a press and a release in the same frame
                mouse_down, mouse_up, self.button = {"left"}, {"left"}, False
        return Action(mouse=mouse, mouse_down=mouse_down, mouse_up=mouse_up, keys_down=keys_down, keys_up=keys_up)
