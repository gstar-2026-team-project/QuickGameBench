"""The games as the model sees them: the prompt, from each game's brief alone, and the actions it may take.

The prompt, the actions, their parsing and the regular expression sampling is held to are grpo-sample-games' prompt.py,
word for word (https://github.com/gstar-2026-team-project/grpo-sample-games), so the model plays here as it plays there.
Only two things differ, unless the model is let chain actions, writing several a turn, which grpo-sample-games does not. The brief comes from the game server, which reads the same game.json. And the turns are text,
laid out as the model's chat template lays out a turn without thinking, which the SGLang server tokenizes into the same
tokens grpo-sample-games' Prompter writes for Qwen3.5, since every place two pieces meet is a special token. Inkling 2,
which grpo-sample-games does not run, gets the same prompt in its own template.
"""

import re
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the repository root, for `framework`

from framework import Action  # noqa: E402
from framework.env import FPS, FRAME_SIZE as SIZE  # noqa: E402

# Every game gets the same prompt and actions, a computer's own input: nothing tells the model in advance which keys or
# buttons a game reads, or what they do. The keys are those of the Kaggle Generalist Gaming Agent environment
# (gga/protocol.py: printable ASCII and its NAMED_KEYS, Chromium's US layout), one name each: a key that types a
# character is that character as typed without Shift, and every other key is its name in Playwright's US layout. Its .code
# style names for character keys (KeyA, Digit1, Comma) are the same keys, and so are ShiftLeft, ControlLeft, AltLeft and
# MetaLeft, which it treats as the plain names, so they are left out. The right-hand modifiers are separate keys. Each
# name maps to the KeyboardEvent.key the games read.
_CHARACTERS = "`1234567890-=qwertyuiop[]\\asdfghjkl;'zxcvbnm,./"
_SHIFTED = dict(zip(_CHARACTERS, '~!@#$%^&*()_+QWERTYUIOP{}|ASDFGHJKL:"ZXCVBNM<>?'))
_SHIFTED.update({f"Numpad{i}": str(i) for i in range(10)} | {"NumpadDecimal": "."})  # the numpad as Playwright types it
_NAMED = {
    "Escape": "Escape", **{f"F{i}": f"F{i}" for i in range(1, 13)}, "PrintScreen": "PrintScreen",
    "ScrollLock": "ScrollLock", "Pause": "Pause", "Tab": "Tab", "CapsLock": "CapsLock", "Shift": "Shift",
    "Control": "Control", "Alt": "Alt", "AltGraph": "AltGraph", "Meta": "Meta", "ShiftRight": "Shift",
    "ControlRight": "Control", "AltRight": "Alt", "MetaRight": "Meta", "ContextMenu": "ContextMenu",
    "Space": " ", "Enter": "Enter", "Backspace": "Backspace", "Insert": "Insert", "Delete": "Delete", "Home": "Home",
    "End": "End", "PageUp": "PageUp", "PageDown": "PageDown", "ArrowUp": "ArrowUp", "ArrowDown": "ArrowDown",
    "ArrowLeft": "ArrowLeft", "ArrowRight": "ArrowRight", "NumLock": "NumLock",
    "Numpad0": "Insert", "Numpad1": "End", "Numpad2": "ArrowDown", "Numpad3": "PageDown", "Numpad4": "ArrowLeft",
    "Numpad5": "Clear", "Numpad6": "ArrowRight", "Numpad7": "Home", "Numpad8": "ArrowUp", "Numpad9": "PageUp",
    "NumpadDecimal": "Delete", "NumpadAdd": "+", "NumpadSubtract": "-", "NumpadMultiply": "*", "NumpadDivide": "/",
    "NumpadEnter": "Enter",
    "AudioVolumeUp": "AudioVolumeUp", "AudioVolumeDown": "AudioVolumeDown", "AudioVolumeMute": "AudioVolumeMute",
    "MediaPlayPause": "MediaPlayPause", "MediaTrackNext": "MediaTrackNext", "MediaTrackPrevious": "MediaTrackPrevious"}
KEY_NAMES = [*_NAMED, *_CHARACTERS]  # in the prompt's order
BUTTONS = ("left", "right", "middle")
MAX_COUNT = 10  # the most times one turn does its action: any more are dropped
SHIFT = "\0shift"  # Playwright's own Shift, which any Shift key's press sets and any Shift key's release clears
POINTER = "\0pointer"  # the pointer, as "\0pointer X Y", once it has moved
MAX_KEYS = 8  # keys held at once, as the Kaggle environment allows (protocol.py, MAX_KEYS)
_NUMPAD = {f"Numpad{i}" for i in range(10)} | {"NumpadDecimal"}

SYSTEM = "You are a helpful assistant."
# The tutorial's layout (huikang-lab/grpo-tutorial, TEMPLATE in the user turn): the first user turn is these
# instructions, then the first frame and its status line. The game's brief, verbatim, is the only game-specific text.
# The examples use Space, the first button and one fixed point, the same for every mouse action so that together they
# show no movement.
_KEY, _BUTTON, _X, _Y = "Space", BUTTONS[0], 100, 200
# What a turn is: when its input starts and what to write. grpo-sample-games' turn is one action. A chained turn is
# several, its example a tap and a wait, which show no movement either.
_ONE = ("Your action starts as soon as you have written it, and your next turn comes once it is done. ",
        "Each turn, write one action and how many times to do it, each tag once, and nothing else, in this form: "
        "<action>ACTION</action><count>N</count>. Only an action that can be done now can be written.\n\n")


def _chained(chain: int) -> tuple[str, str]:
    return ("Your actions start as soon as you have written them, and your next turn comes once they are done. ",
            f"Each turn, write 1 to {chain} actions, each with how many times to do it, one after another and nothing "
            "else, each in this form: <action>ACTION</action><count>N</count>, as in "
            f"<action>tap {_KEY}</action><count>1</count><action>wait</action><count>2</count>. They are done in the "
            "order written. Only an action that can be done once those before it are done can be written, and one that "
            "cannot is skipped.\n\n")


def _instructions(turn: str, write: str) -> str:
    return (
        f"You are playing a game in real time, at {FPS} frames a second. "
        "The game keeps running while you write. " + turn +
        "Before each turn, you see the newest frame, then a line with its number, the seconds since the game started, the "
        f'keys and buttons held down and where the pointer is, as in "Frame {5 * FPS}. 5.00 s. Holding: Shift | {_BUTTON}. '
        f'Pointer: {_X} {_Y}.", with "Holding: nothing." when nothing is, and "Pointer: none." until the pointer first '
        "moves.\n\n"
        "Game brief:\n{brief}\n\n" + write +
        "ACTION is one of these, each shown with an example:\n"
        f"tap KEY, as in <action>tap {_KEY}</action><count>1</count>\n"
        f"press KEY, as in <action>press {_KEY}</action><count>1</count>\n"
        f"release KEY, as in <action>release {_KEY}</action><count>1</count>\n"
        f"move X Y, as in <action>move {_X} {_Y}</action><count>1</count>\n"
        f"click BUTTON X Y, as in <action>click {_BUTTON} {_X} {_Y}</action><count>1</count>\n"
        f"press BUTTON X Y, as in <action>press {_BUTTON} {_X} {_Y}</action><count>1</count>\n"
        f"release BUTTON, as in <action>release {_BUTTON}</action><count>1</count>\n"
        "wait, as in <action>wait</action><count>1</count>\n\n"
        "A wait sends no input. "
        "Tap, press or click only what is not held down, and release only what is held down. "
        f"At most {MAX_KEYS} keys can be held down at once, a tapped key included.\n\n"
        f"N is how many times to do the action in a row, at least 1: at most {MAX_COUNT} are done, and any more are dropped. "
        "BUTTON is " + ", ".join(BUTTONS[:-1]) + " or " + BUTTONS[-1] + ". "
        f"X is the number of pixels from the frame's left edge, and Y from its top, each from 0 to {SIZE - 1}. "
        "Write numbers in digits, with no leading zeros.\n\n"
        "KEY is one of these, written as shown: " + " | ".join(KEY_NAMES))


INSTRUCTIONS = _instructions(*_ONE)


def instructions(brief: str, chain: int = 1) -> str:
    """The instructions with the game's brief, for turns of one action, grpo-sample-games' word for word, or of up to
    chain actions."""
    return (INSTRUCTIONS if chain == 1 else _instructions(*_chained(chain))).format(brief=brief)


# Each model family's chat template, as its processor renders a system turn, then a user turn of text, a frame and more
# text, and the start of the model's turn without thinking, after which the model writes its action. Qwen's starts with
# an empty thinking block: Qwen3.5's has blank lines in it, and Qwen4's, whose template starts with the reasoning effort,
# here off, as a system turn of its own before the system text, has none. Inkling 2's template sets its thinking effort,
# here none, in a system turn after the system text, gives the text, the frame and the text after it a message each, and
# starts the model's turn with its text, so it does not think. Nemotron 3 Nano Omni's template is Qwen4's without the
# effort turn, with thinking off, and its frame is <image>, which its template keeps where the text puts it.
VISION = "<|vision_start|><|image_pad|><|vision_end|>"  # one frame, which the server expands to the frame's tokens
END = "<|im_end|>"
_QWEN = {"user": "<|im_start|>user\n", "frame": f"\n{VISION}\n", "turn": f"\n<|im_start|>user\n{VISION}\n", "end": (END,)}
_NEMOTRON = {**_QWEN, "frame": "\n<image>\n", "turn": "\n<|im_start|>user\n<image>\n"}
_INKLING_TEXT = "<|message_user|><|content_text|>"
# Its processor's image token, which SGLang's own Inkling renderer writes as -101, the id its processor counts as a frame
_INKLING_FRAME = "<|message_user|><|content_image|><|unused_200054|><|end_message|>"
_INKLING = {"user": _INKLING_TEXT, "frame": "<|end_message|>" + _INKLING_FRAME + _INKLING_TEXT,
            "turn": _INKLING_FRAME + _INKLING_TEXT, "end": ("<|end_message|>", "<|content_model_end_sampling|>")}


class Chat(NamedTuple):
    head: str  # the system turns, before the first user turn
    user: str  # the start of the first user turn, before the instructions
    frame: str  # from the end of the instructions to the start of the status line, the frame between
    turn: str  # a later user turn, after the model's last output, up to its status line
    tail: str  # the end of a user turn and the start of the model's
    end: tuple[str, ...]  # the tokens that end the model's turn, in order, the last the one its sampling ends with
    effort: str  # the reasoning effort the system turns set, if they set one
    # For a server that counts a frame by an id no text tokenizes to, the frame's token in the text and that id: the turn
    # is then sent as its tokens, with the one for the other.
    placeholder: tuple[int, int] | None = None


CHATS = {
    "Qwen/Qwen3.5-": Chat(head=f"<|im_start|>system\n{SYSTEM}{END}\n", tail=END + "\n<|im_start|>assistant\n<think>\n\n</think>\n\n",
                          effort="", **_QWEN),
    "Qwen/Qwen4-": Chat(head=f"<|im_start|>system\nReasoning effort is set to off.{END}\n<|im_start|>system\n{SYSTEM}{END}\n",
                        tail=END + "\n<|im_start|>assistant\n<think></think>", effort="off", **_QWEN),
    "thinkingmachines/Inkling-2-": Chat(head=f"<|message_system|><|content_text|>{SYSTEM}<|end_message|>"
                                        "<|message_system|><|content_text|>Thinking effort level: 0<|end_message|>",
                                        tail="<|end_message|><|message_model|><|content_text|>", effort="none",
                                        placeholder=(200054, -101), **_INKLING),
    "nvidia/Nemotron-3-Nano-Omni-": Chat(head=f"<|im_start|>system\n{SYSTEM}{END}\n", tail=END + "\n<|im_start|>assistant\n<think></think>",
                                         effort="off", **_NEMOTRON),
}


def chat(model: str) -> Chat:
    """The chat template of the model's family, by the model's name on Hugging Face."""
    family = next((f for f in CHATS if model.startswith(f)), None)
    if family is None:
        raise ValueError(f"no chat template for {model}: there is one for " + " and ".join(f + "*" for f in CHATS))
    return CHATS[family]


def first(chat: Chat, brief: str, frame: int, held: frozenset[str], chain: int = 1) -> str:
    """The system text and the first user turn: the instructions, the first frame and its status line, up to where the
    model's output starts."""
    return chat.head + chat.user + instructions(brief, chain) + chat.frame + status(frame, held) + chat.tail


def later(chat: Chat, frame: int, held: frozenset[str], ended: str) -> str:
    """A later user turn, a frame and its status line, after the model's last output, which ended with the token ended.
    The output is closed first with the tokens that end a turn after that one, all of them for an output that stopped at
    </count>, as grpo-sample-games' rollout closes it with <|im_end|>."""
    closing = chat.end[chat.end.index(ended) + 1:] if ended in chat.end else chat.end
    return "".join(closing) + chat.turn + status(frame, held) + chat.tail


def _number(text: str) -> int | None:
    """A whole number written in ASCII digits, without leading zeros."""
    return int(text) if re.fullmatch(r"0|[1-9][0-9]*", text) else None


def _point(args: list[str]) -> tuple[int, int] | None:
    if len(args) != 2:
        return None
    x, y = _number(args[0]), _number(args[1])
    return (x, y) if x is not None and y is not None and x < SIZE and y < SIZE else None


def _keys(held: frozenset[str] | set[str]) -> set[str]:
    """The keys held down, by the prompt's names. A held key is kept as its name and the value it went down as, a tab
    between them, as the Kaggle environment keeps it (inputs.py, _sent)."""
    return {entry.split("\t")[0] for entry in held if "\t" in entry}


def _emitted(name: str, held: frozenset[str] | set[str]) -> str:
    """What the browser reports for a key, given what is held, as Playwright's US layout (which the Kaggle environment
    drives) has it: with Shift, a character key types its Shift character, and a numpad key its digit or, for
    NumpadDecimal, ".". Caps Lock changes nothing, as in Playwright."""
    if name in _NUMPAD:  # Playwright reads Shift from its own state (_pressedModifiers)
        shifted = SHIFT in held
    else:  # Kaggle sends a character key's Shift character itself when any Shift key is held (inputs.py, _press)
        shifted = bool(_keys(held) & {"Shift", "ShiftRight"})
    return _SHIFTED[name] if shifted and name in _SHIFTED else _NAMED.get(name, name)


def parse_action(text: str, held: frozenset[str]) -> tuple[list[Action], frozenset[str]] | None:
    """A turn's action, at the start of its output (after a </think>, if one is there), as the input of the frames it
    takes, and what is held down after it.

    held is the state before the turn: the keys and buttons held down, Playwright's Shift and the pointer. The output
    is the action and its count. None if the action is not
    well-formed: a tag missing, an action, key or button not written exactly as the prompt shows it, a count below 1
    or a number not in plain digits, a point outside the frame, or input no keyboard or mouse could make: pressing what
    is held, releasing what is not, a click with its button held, or more than MAX_KEYS keys down at once. Sampling is
    held to action_regex, so an output of the server's is never one of these.
    """
    shifts = ("Shift", "ShiftRight")
    m = re.match(r"\s*<action>([^<>]*)</action>\s*<count>([^<>]*)</count>", text.rsplit("</think>", 1)[-1])
    count = _number(m.group(2)) if m else None
    if count is None or count < 1:
        return None
    count = min(count, MAX_COUNT)  # the rest are dropped
    action = m.group(1)
    verb, _, arg = action.partition(" ")
    now = set(held)
    if action == "wait":
        one = [Action()]
    elif verb in ("tap", "press", "release") and arg in KEY_NAMES:
        if (verb in ("tap", "press") and arg in _keys(now)) or (verb == "release" and arg not in _keys(now)):
            return None
        if verb == "release":  # it comes up as the value it went down as, as the Kaggle environment releases it
            entry = next(e for e in now if e.split("\t")[0] == arg)
            now.remove(entry)
            # Kaggle releases under the name it pressed (inputs.py, _sent): a shifted character as itself, and a numpad
            # key by its name, which Playwright reads with Shift as it is at release.
            one = [Action(keys_up={_emitted(arg, now) if arg in _NUMPAD else entry.split("\t")[1]})]
            if arg in shifts:
                now.discard(SHIFT)
        else:
            if len(_keys(now)) + 1 > MAX_KEYS:  # a tap holds its key for a frame too
                return None
            key = _emitted(arg, now)
            one = [Action(keys_down={key})] + ([Action(keys_up={key})] if verb == "tap" else [])
            if verb == "press":
                now.add(f"{arg}\t{key}")
            if arg in shifts:
                now.add(SHIFT)
                if verb == "tap":
                    now.discard(SHIFT)
    elif verb == "release" and arg in BUTTONS:  # where the pointer is, as the Kaggle environment lifts a button
        if arg not in now:
            return None
        one = [Action(mouse_up={arg})]
        now.remove(arg)
    elif verb in ("click", "press") and (words := arg.split(" "))[0] in BUTTONS and (point := _point(words[1:])):
        button = words[0]
        if button in now:
            return None
        one = {"click": [Action(mouse=point, mouse_down={button}), Action(mouse_up={button})],
               "press": [Action(mouse=point, mouse_down={button})]}[verb]
        if verb == "press":
            now.add(button)
        now = {e for e in now if not e.startswith(POINTER)} | {f"{POINTER} {point[0]} {point[1]}"}
    elif verb == "move" and (point := _point(arg.split(" "))):
        one = [Action(mouse=point)]
        now = {e for e in now if not e.startswith(POINTER)} | {f"{POINTER} {point[0]} {point[1]}"}
    else:
        return None
    if count > 1 and verb in ("press", "release"):  # a second press or release of the same key or button is impossible
        return None
    return one * count, frozenset(now)


_PAIR = re.compile(r"\s*<action>[^<>]*</action>\s*<count>[^<>]*</count>")


def parse_actions(text: str, held: frozenset[str], chain: int = 1) -> tuple[list[Action], frozenset[str], int] | None:
    """A turn's actions, up to chain of them, one after another at the start of its output, as the input of the frames
    they take, what is held down after them, and how many were skipped.

    Each action is read by parse_action with what is held once those before it are done, and one it rejects is skipped.
    None if the output starts with no action. With a chain of 1 it is parse_action, as a skipped action is the turn's
    only one.
    """
    text, at, actions, skipped = text.rsplit("</think>", 1)[-1], 0, [], 0
    for _ in range(chain):
        m = _PAIR.match(text, at)
        if m is None:
            break
        at, parsed = m.end(), parse_action(m.group(0), held)
        if parsed is None:
            skipped += 1
        else:
            actions, held = actions + parsed[0], parsed[1]
    if not at or (chain == 1 and skipped):
        return None
    return actions, held, skipped


# A point's coordinate, 0 to SIZE - 1 in plain digits, and a count, 1 to MAX_COUNT: more would be dropped.
assert SIZE == 768 and MAX_COUNT == 10
_COORD = "(?:0|[1-9][0-9]?|[1-6][0-9]{2}|7[0-5][0-9]|76[0-7])"
_COUNTS = "(?:10|[1-9])"
_SPECIAL = set(r"\.^$|?*+()[]{}/")


def _literal(text: str) -> str:
    return "".join("\\" + c if c in _SPECIAL else c for c in text)


def action_regex(held: frozenset[str]) -> str:
    """The outputs sampling may produce given what is held: an action that can be done now, and its count, as
    parse_action reads them, and nothing after. Each action is tried with parse_action itself, so the two never disagree;
    a press or a release takes only a count of 1."""
    def can(action: str, count: int = 1) -> bool:
        return parse_action(f"<action>{action}</action><count>{count}</count>", held) is not None
    options = ["wait</action><count>" + _COUNTS, f"move {_COORD} {_COORD}</action><count>" + _COUNTS]
    for key in KEY_NAMES:
        for verb in ("tap", "press", "release"):
            if can(f"{verb} {key}"):
                options.append(_literal(f"{verb} {key}") + "</action><count>" + (_COUNTS if can(f"{verb} {key}", 2) else "1"))
    for button in BUTTONS:
        if can(f"click {button} 0 0"):
            options.append(f"click {button} {_COORD} {_COORD}</action><count>" + _COUNTS)
            options.append(f"press {button} {_COORD} {_COORD}</action><count>1")
        if can(f"release {button}"):
            options.append(f"release {button}</action><count>1")
    return "<action>(?:" + "|".join(options) + ")</count>"


# Any action written as the prompt shows it, whatever is held: a press or a release takes only a count of 1.
_KEYS = "(?:" + "|".join(_literal(key) for key in KEY_NAMES) + ")"
_BUTTONS = "(?:" + "|".join(BUTTONS) + ")"
_ANY = ("<action>(?:wait</action><count>" + _COUNTS + f"|move {_COORD} {_COORD}</action><count>" + _COUNTS
        + f"|tap {_KEYS}</action><count>" + _COUNTS + f"|(?:press|release) {_KEYS}</action><count>1"
        + f"|click {_BUTTONS} {_COORD} {_COORD}</action><count>" + _COUNTS
        + f"|press {_BUTTONS} {_COORD} {_COORD}</action><count>1|release {_BUTTONS}</action><count>1)</count>")


def chain_regex(held: frozenset[str], chain: int = 1) -> str:
    """The outputs sampling may produce for a turn of up to chain actions: the first one that can be done now, as
    action_regex has it, then up to chain - 1 more, each any action. Held to what can be done once those before it are,
    the expression would grow with every key a chain can press, so parse_actions skips those that cannot be."""
    return action_regex(held) + (f"(?:{_ANY}){{0,{chain - 1}}}" if chain > 1 else "")


def status(frame: int, held: frozenset[str]) -> str:
    """The status line after a frame: its number and the game seconds since the start, as the Kaggle observation's frame
    and elapsed_s, then what is held down, keys and buttons by the names the prompt uses and with its separator."""
    pointer = next((e.split(" ", 1)[1] for e in held if e.startswith(POINTER)), "none")
    return f"Frame {frame}. {frame / FPS:.2f} s. {holding(held)}. Pointer: {pointer}."


def holding(held: frozenset[str]) -> str:
    """What is held down, keys and buttons by the names the prompt uses and with its separator."""
    names = [k for k in KEY_NAMES if k in _keys(held)] + [b for b in BUTTONS if b in held]
    return "Holding: " + (" | ".join(names) if names else "nothing")
