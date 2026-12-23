from dataclasses import dataclass, field

from framework.env import FRAME_SIZE

MOUSE_BUTTONS = frozenset({"left", "middle", "right"})


@dataclass
class Action:
    """Input for one frame: mouse location, mouse button down and up, and any keys, in any combination.

    Keys are named as in the browser's KeyboardEvent.key ("a", "ArrowLeft", " ", "Enter").
    An empty Action means no input this frame.
    """

    mouse: tuple[int, int] | None = None
    mouse_down: set[str] = field(default_factory=set)
    mouse_up: set[str] = field(default_factory=set)
    keys_down: set[str] = field(default_factory=set)
    keys_up: set[str] = field(default_factory=set)
    pointer_path: list[dict] = field(default_factory=list)

    def pointer_sample(self) -> list[dict]:
        if self.mouse is None and not (self.mouse_down or self.mouse_up):
            return []
        return [{"mouse": self.mouse, "mouse_down": sorted(self.mouse_down), "mouse_up": sorted(self.mouse_up)}]

    def __post_init__(self) -> None:
        if self.mouse is not None:
            x, y = self.mouse
            if not (0 <= x < FRAME_SIZE and 0 <= y < FRAME_SIZE):
                raise ValueError(f"mouse {self.mouse} is outside the {FRAME_SIZE}x{FRAME_SIZE} frame")
        unknown = (self.mouse_down | self.mouse_up) - MOUSE_BUTTONS
        if unknown:
            raise ValueError(f"unknown mouse buttons {sorted(unknown)}")

    def merge(self, later: "Action", *, collect_pointer: bool = False) -> "Action":
        """Use the latest position and optionally retain ordered samples for freehand input."""
        path = self.pointer_path
        if collect_pointer or path or later.pointer_path:
            path = (path or self.pointer_sample()) + (later.pointer_path or later.pointer_sample())
        return Action(
            pointer_path=path,
            mouse=later.mouse if later.mouse is not None else self.mouse,
            mouse_down=self.mouse_down | later.mouse_down,
            mouse_up=self.mouse_up | later.mouse_up,
            keys_down=self.keys_down | later.keys_down,
            keys_up=self.keys_up | later.keys_up,
        )

    def is_empty(self) -> bool:
        return self == Action()
