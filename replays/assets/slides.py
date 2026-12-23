"""The slides' GIFs: replays drawn as the homepage draws them, in its light colors on white, each with its player under
it and, in a box under that, the latest thing it output or did, as it comes. They are drawn at twice the homepage's
size, so a slide can show them large and still sharp.

    uv run python replays/assets/slides.py

writes, beside this script:

- summit-rush-players.gif: the first 20 seconds of Summit Rush, played by gpt-6.1-terra through openai-skydive, by
  Qwen4-35B-A3B-FP8 through local-inference and by a person, in a grid of two rows of two, the person's at the top
  right, over the two models', and the top left left empty. All three come to the first bend in them, and the GIF's
  size grows with its length. They start together, and a second after the 20 seconds, start again.
- skydive-failures.gif: four of Skydive's failures, each 8 seconds of one of its games named by what the game asks of a
  player, in a grid of two rows of two. Each plays its own 8 seconds, all together, and again.
- leaderboard.gif: the homepage's leaderboard, the human panel and the top five, each row's bar coming apart into its
  games and back together, again and again, as a click on a row does on the homepage.

It replays each game afresh from its recording (README.md), a game's address on the logging endpoint or a trial on the
Harbor Hub, as framework/replay.py makes the homepage's replays, at 672 pixels and 12 frames a second, into a folder
that goes once the GIFs are written, so the GIFs are all it leaves. Each GIF has one palette of 255 colors for every
frame, the page's own and the rest from its frames every second, so each frame after the first holds only what
changed, and the 256th marks what did not. The leaderboard is the homepage itself, from this repository's own files,
in a headless browser, with leaderboard/rows.json as it is here.
"""

import asyncio
import functools
import io
import json
import re
import subprocess
import tempfile
import threading
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont

from framework.browser import launch_browser
from framework.replay import fetch_logged, outputs, write_replay

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
GAME_FPS = 24  # the games' own rate, which the frames of the outputs and actions count in
FPS = 12  # the GIFs', half the games', as the homepage's Summit Rush replays are
HOLD = 1  # seconds the last frames stay before they all start again

# Each replay's recording: a game's address on the logging endpoint, or, for a model's, its trial on the Harbor Hub.
LOGGED = "https://recordings.quickgamebench.com/games/"
RECORDINGS = {
    "summit-rush-skydive": LOGGED + "20261215-112327-summit-rush-58d9cc",
    "summit-rush-qwen": "8aa9f692-dd44-4ffa-8c82-147f8027aee2",
    "summit-rush-human": LOGGED + "20261215-231807-summit-rush-51d436",
    "paddle-bounce-skydive": LOGGED + "20261215-111519-paddle-bounce-4a9792",
    "ledge-hop-skydive": LOGGED + "20261215-111715-ledge-hop-7b19ef",
    "beam-up-skydive": LOGGED + "20261215-111353-beam-up-da2e83",
}

# The homepage's light colors (index.html, ?style=light), on white rather than its grey.
PAGE, LINE, FG, MUTED = "#ffffff", "#dde1e7", "#1c2029", "#5f6877"
VALUE = {"zero": "#c8322f", "partial": "#8a6a00", "full": "#18804a"}

# Its sizes, at X pixels to its CSS pixel, with the replays 336 CSS pixels wide: the figure, its caption and its console.
X = 2
SIZE, PAD, GAP_X, GAP_Y = 336 * X, 16 * X, 20 * X, 28 * X
NAME_LINE, SMALL_LINE, NUMBER_LINE, CODE_LINE = 24.8 * X, 18.6 * X, 27.9 * X, 15.95 * X  # at line-height 1.55, and 1.45 for code
CAPTION = 12 * X + NAME_LINE + 2 * X  # margin, the name and the row gap, over the lines under it
BOX = 46 * X  # two lines of code with padding and border


def box_top(lines: int) -> int:
    """How far under a card's top its console's box is, with lines under its name: its replay, its caption and the
    box's margin."""
    return round(SIZE + CAPTION + lines * SMALL_LINE) + 12 * X


def font(path: str, size: int, weight: str) -> ImageFont.FreeTypeFont:
    """The system's own sans-serif or monospace, as the homepage's ui-sans-serif and ui-monospace are on a Mac."""
    face = ImageFont.truetype(path, size)
    face.set_variation_by_name(weight)
    return face


SANS, MONO = "/System/Library/Fonts/SFNS.ttf", "/System/Library/Fonts/SFNSMono.ttf"
NAME, SMALL, NUMBER, CODE = font(SANS, 16 * X, "Bold"), font(MONO, 12 * X, "Regular"), font(MONO, 18 * X, "Semibold"), font(MONO, 11 * X, "Regular")
# The console's characters stand the font's own advance apart, 0.618 of its size, which hinting rounds at small sizes
# (6.8 pixels to 7 at 11), so its lines break where the homepage's do.
ADVANCE = font(MONO, 1100, "Regular").getlength("0") / 1100 * 11 * X

# An action as a line of text, as the homepage says it (index.html's actionText): press ▲, click left at 340, 210.
ARROWS = {"ArrowLeft": "◀", "ArrowRight": "▶", "ArrowUp": "▲", "ArrowDown": "▼", " ": "Space"}


def action_text(a: dict) -> str:
    keys = lambda verb, names: [f"{verb} {' '.join(ARROWS.get(k, k) for k in names)}"] if names else []
    at = f" at {', '.join(map(str, a['mouse']))}" if a.get("mouse") else ""
    clicked = a.get("mouse_down") or a.get("mouse_up")
    return ", ".join([*keys("press", a.get("keys_down")), *keys("release", a.get("keys_up")),
                      *([f"click {', '.join(a['mouse_down'])}{at}"] if a.get("mouse_down") else []),
                      *([f"let go {', '.join(a['mouse_up'])}{at}"] if a.get("mouse_up") else []),
                      *([f"move to {', '.join(map(str, a['mouse']))}"] if a.get("mouse") and not clicked else [])])


@dataclass
class Replay:
    webp: Path
    log: list[tuple[int, str]]  # what its player output or did, by frame


def render(name: str, source: str, scratch: Path) -> tuple[Path, list[tuple[int, str]]]:
    """A recording replayed into a WebP, with what its player output, a model's from its trial's trace, or did, a
    player's that keeps no outputs, Skydive's or a person's, from its actions."""
    folder = scratch / name
    if source.startswith("https://"):
        recording = fetch_logged(source, folder)
        rows = [json.loads(line) for line in (recording / "actions.jsonl").read_text().splitlines() if line]
        log = [(r["frame"], action_text(r["action"])) for r in rows]
    else:
        subprocess.run(["harbor", "trial", "download", source, "-o", str(folder)], check=True, capture_output=True)
        trial = next(folder.iterdir())
        recording, log = trial / "verifier" / "recording", [(o["frame"], o["text"]) for o in outputs(trial)]
    asyncio.run(write_replay(recording, scratch / f"{name}.webp", SIZE, FPS))
    print(f"{name}: replayed from {source}", flush=True)
    return scratch / f"{name}.webp", log


def render_all(scratch: Path) -> dict[str, Replay]:
    """Every replay, three at a time, each in a process of its own: in one process, a replay's browser misses its
    steps' deadline while another's frames are encoded."""
    with ProcessPoolExecutor(3) as pool:
        made = {name: pool.submit(render, name, source, scratch) for name, source in RECORDINGS.items()}
        return {name: Replay(*future.result()) for name, future in made.items()}


@dataclass
class Card:
    replay: str  # its name in RECORDINGS
    name: str
    small: str
    value: str | None = None  # the game's performance, at the right
    start: float = 0  # the second of the game it starts at


def frames(path: Path) -> Iterator[tuple[float, Image.Image]]:
    """Each frame of a replay with the second it comes at."""
    with Image.open(path) as image:
        for i in range(image.n_frames):
            image.seek(i)
            image.load()
            yield image.info["timestamp"] / 1000, image.convert("RGB")


class Player:
    """A card's replay and log, read forward to any second."""

    def __init__(self, replay: Replay):
        self.frames, self.log, self.shown = frames(replay.webp), replay.log, 0
        self.frame, self.next = None, next(self.frames)

    def at(self, second: float) -> tuple[Image.Image, tuple[int, str] | None]:
        # A WebP's frames come at whole milliseconds, a third of them rounded up from the 1/12 s they are due at.
        while self.next and self.next[0] <= second + 0.001:
            self.frame = self.next[1]
            self.next = next(self.frames, None)
        while self.shown < len(self.log) and self.log[self.shown][0] <= second * GAME_FPS + 1e-6:
            self.shown += 1
        return self.frame, self.log[self.shown - 1] if self.shown else None


def baseline(top: float, line_height: float, face: ImageFont.FreeTypeFont) -> float:
    """Where a line's text stands in a line box, as a browser centres it."""
    ascent, descent = face.getmetrics()
    return top + (line_height - ascent - descent) / 2 + ascent


def wrapped(text: str, width: float, most: int = 2) -> list[str]:
    """Text as the console shows it: its own lines, broken at spaces where they no longer fit, and anywhere in a word
    too long for a line, at most two, the last ending in an ellipsis if there is more."""
    out = []
    for paragraph in text.split("\n"):
        line = ""
        for word in re.findall(r"\S+\s*|\s+", paragraph):
            if len((line + word).rstrip()) * ADVANCE <= width:
                line += word
                continue
            if line.strip():
                out.append(line.rstrip())
            while len(word.rstrip()) * ADVANCE > width:
                cut = int(width // ADVANCE)
                out.append(word[:cut])
                word = word[cut:]
            line = word
        out.append(line.rstrip())
    if len(out) > most:
        last = out[most - 1]
        while last and len(last + "…") * ADVANCE > width:
            last = last[:-1]
        out = [*out[:most - 1], last.rstrip() + "…"]
    return out


def rounded(size: tuple[int, int], radius: float) -> Image.Image:
    """A mask of a rounded rectangle, its edges smoothed."""
    scale = 4
    mask = Image.new("L", (size[0] * scale, size[1] * scale), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1), radius * scale, fill=255)
    return mask.resize(size, Image.Resampling.LANCZOS)


FRAME_MASK, FRAME_RING = rounded((SIZE, SIZE), 10 * X), rounded((SIZE + 2 * X, SIZE + 2 * X), 11 * X)


def balanced(text: str) -> list[str]:
    """The line under a card's name, or, if it is too long for one line, two, broken at the space that makes them most
    even, as CSS's text-wrap: balance breaks it."""
    if SMALL.getlength(text) <= SIZE:
        return [text]
    words = text.split(" ")
    halves = [(" ".join(words[:i]), " ".join(words[i:])) for i in range(1, len(words))]
    return list(min(halves, key=lambda pair: max(SMALL.getlength(line) for line in pair)))


def draw_card(canvas: Image.Image, x: int, y: int, card: Card, lines: int) -> None:
    """A card's still parts: the ring round its replay, its caption, with room for lines under its name, and its
    console's box."""
    canvas.paste(LINE, (x - X, y - X), FRAME_RING)
    draw = ImageDraw.Draw(canvas)
    top = y + SIZE + 12 * X
    draw.text((x, baseline(top, NAME_LINE, NAME)), card.name, fill=FG, font=NAME, anchor="ls")
    for i, line in enumerate(balanced(card.small)):
        draw.text((x, baseline(top + NAME_LINE + 2 * X + i * SMALL_LINE, SMALL_LINE, SMALL)), line, fill=MUTED, font=SMALL, anchor="ls")
    if card.value:
        value = float(card.value)
        color = VALUE["zero" if value == 0 else "full" if value >= 1 else "partial"]
        middle = top + (NAME_LINE + 2 * X + lines * SMALL_LINE - NUMBER_LINE) / 2
        draw.text((x + SIZE, baseline(middle, NUMBER_LINE, NUMBER)), card.value, fill=color, font=NUMBER, anchor="rs")
    box = y + box_top(lines)
    draw.rounded_rectangle((x, box, x + SIZE - 1, box + BOX - 1), 8 * X, fill=PAGE, outline=LINE, width=X)


@functools.cache
def console(latest: tuple[int, str]) -> Image.Image:
    """The inside of a console's box, clear of its border and its rounded corners: the latest output or action, with
    the second of the game it came at, each character at the font's own advance."""
    inside = Image.new("RGB", (SIZE - 18 * X, BOX - 2 * X), PAGE)
    draw = ImageDraw.Draw(inside)

    def write(left: float, top: float, text: str, fill: str) -> None:
        for i, character in enumerate(text):
            draw.text((left + i * ADVANCE, baseline(top, CODE_LINE, CODE)), character, fill=fill, font=CODE, anchor="ls")

    # The box's padding is 10 CSS pixels across and 6 down, and the time's column 4.2 em, 8 from the code.
    write(2 * X, 6 * X, f"{latest[0] / GAME_FPS:.1f} s", MUTED)
    code = 2 * X + 4.2 * 11 * X + 8 * X
    for i, line in enumerate(wrapped(latest[1], SIZE - 22 * X - 4.2 * 11 * X - 8 * X)):
        write(code, 6 * X + i * CODE_LINE, line, FG)
    return inside


def draw_console(canvas: Image.Image, x: int, y: int, lines: int, latest: tuple[int, str] | None) -> None:
    if latest:
        canvas.paste(console(latest), (x + 9 * X, y + box_top(lines) + X))


class Nearest:
    """Each pixel as the index of its nearest color in a palette, exactly. Pillow's own mapping goes through a coarse
    cache, which gave the page's white a near-white of Summit Rush's snow."""

    def __init__(self, colors: list[tuple[int, int, int]]):
        self.colors, self.palette = np.array(colors, dtype=np.int32), [c for rgb in colors for c in rgb]
        self.index = np.full(1 << 24, 255, dtype=np.uint8)  # by 0xRRGGBB, 255 until worked out, as no color has it

    def __call__(self, image: Image.Image) -> Image.Image:
        rgb = np.asarray(image, dtype=np.uint32)
        keys = rgb[..., 0] << 16 | rgb[..., 1] << 8 | rgb[..., 2]
        new = np.unique(keys[self.index[keys] == 255])
        for chunk in np.array_split(new, len(new) // 20000 + 1) if len(new) else []:
            seen = np.stack([chunk >> 16, chunk >> 8 & 255, chunk & 255], axis=1).astype(np.int32)
            self.index[chunk] = ((seen[:, None, :] - self.colors[None]) ** 2).sum(axis=2).argmin(axis=1)
        out = Image.frombytes("P", image.size, self.index[keys].tobytes())
        out.putpalette(self.palette)
        return out


def write_gif(out: Path, cards: dict[tuple[int, int], Card], replays: dict[str, Replay], columns: int, rows: int,
              seconds: float, hold: float) -> None:
    """Cards at their (row, column) in a grid, each from its own start, for seconds, the last frame held for hold
    more, and again. Every card has room for as many lines under its name as the one with most, so their boxes line up."""
    lines = max(len(balanced(card.small)) for card in cards.values())
    card_height = box_top(lines) + BOX
    width, height = PAD * 2 + columns * SIZE + (columns - 1) * GAP_X, PAD * 2 + rows * card_height + (rows - 1) * GAP_Y
    at = {cell: (PAD + cell[1] * (SIZE + GAP_X), PAD + cell[0] * (card_height + GAP_Y)) for cell in cards}
    still = Image.new("RGB", (width, height), PAGE)
    for cell, card in cards.items():
        draw_card(still, *at[cell], card, lines)
    count = round(seconds * FPS)
    times = [k / FPS for k in range(count)] + ([seconds] if hold else [])

    def drawn() -> Iterator[Image.Image]:
        players = {cell: Player(replays[card.replay]) for cell, card in cards.items()}
        for t in times:
            canvas = still.copy()
            for cell, card in cards.items():
                frame, latest = players[cell].at(card.start + t)
                canvas.paste(frame, at[cell], FRAME_MASK)
                draw_console(canvas, *at[cell], lines, latest)
            yield canvas

    nearest = palette([image.reduce(X) for k, image in enumerate(drawn()) if k % FPS == 0])
    # Each frame shows until the next is due, in hundredths of a second, rounded where they add up, as framework/replay.py does.
    ends = [*times[1:], seconds + hold]
    save(out, (nearest(image) for image in drawn()), [(round(end * 100) - round(start * 100)) * 10 for start, end in zip(times, ends)])


def palette(samples: list[Image.Image]) -> Nearest:
    """One palette for a GIF's every frame: the page's own colors, each with three steps from it to white for the edges
    of its text, and the rest from samples of its frames, with a 256th color left for what a frame keeps from the last."""
    page = [ImageColor.getrgb(color) for color in (PAGE, LINE, FG, MUTED, *VALUE.values())]
    own = page + [tuple(round(c + (255 - c) * step / 4) for c in rgb) for rgb in page[1:] for step in (1, 2, 3)]
    sheet = Image.new("RGB", (samples[0].width, sum(image.height for image in samples)))
    for k, image in enumerate(samples):
        sheet.paste(image, (0, k * image.height))
    rest = sheet.quantize(colors=255 - len(own), method=Image.Quantize.MEDIANCUT).getpalette()[:3 * (255 - len(own))]
    return Nearest([*zip(rest[0::3], rest[1::3], rest[2::3]), *own])


def save(out: Path, images: Iterator[Image.Image], durations: list[int]) -> None:
    """A GIF of images, each for its milliseconds, that plays again and again."""
    first = next(images)
    first.save(out, save_all=True, append_images=images, duration=durations, loop=0, optimize=True)
    print(f"{out.relative_to(ROOT)}: {first.width} by {first.height}, {len(durations)} frames, {sum(durations) / 1000:.2f} s, {out.stat().st_size / 1e6:.1f} MB")


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass


# The leaderboard's rows, the human panel and the top five, their bars shown together for TOGETHER ms and apart, a
# column for each game, for APART ms, the longer to read. Its bars come apart in STEP-millisecond frames, for OPENING
# ms, as long as the homepage's transitions take, 500 ms and 15 more for each game, and go back together for CLOSING
# ms, after which their intervals fade in for FADE ms, as the homepage's do 900 ms after a click.
ROWS_SHOWN, TOGETHER, APART, STEP, OPENING, CLOSING, FADE = 6, 3000, 6000, 40, 800, 900, 300
SPLIT = """apart => {
  for (const track of document.querySelectorAll("#chart .track.parts")) {
    track.classList.toggle("open", apart);
    track.classList.toggle("closing", apart === false);
  }
  document.body.offsetWidth;
  // Only the transitions this starts: the bars' growing and their intervals' showing as the page loads stay among the
  // page's animations once done, and set back to its moment, the bars would grow again with no intervals.
  window.moving = document.getAnimations().filter(animation => animation instanceof CSSTransition);
  for (const animation of window.moving) animation.pause();
}"""


async def leaderboard_frames(url: str) -> list[tuple[Image.Image, int]]:
    """The homepage's leaderboard in its light colors on white, at X pixels to its CSS pixel, its rows' bars together,
    coming apart into their games, apart, and going back together, each frame with its milliseconds. Its own
    transitions move it, paused and set to each frame's moment, so every frame is the same each time."""
    pw, browser = await launch_browser()
    try:
        page = await browser.new_page(viewport={"width": 1200, "height": 900}, device_scale_factor=X)
        await page.goto(f"{url}?style=light")
        await page.wait_for_selector("#chart .row")
        await page.add_style_tag(content=f':root[data-style="light"] {{ --bg: {PAGE}; --panel: {PAGE}; }} #leaderboard .wrap {{ padding: 16px 24px; }}')
        # The whole ranking, as the summary leaves some of the top five out, cut to its first rows.
        await page.click("#toggle")
        await page.mouse.move(0, 0)
        await page.wait_for_timeout(100)
        await page.evaluate(f"""() => {{
          for (const animation of document.getAnimations()) animation.finish();
          for (const row of [...document.querySelectorAll("#chart .row")].slice({ROWS_SHOWN})) row.remove();
        }}""")
        box = page.locator("#leaderboard .wrap")

        async def shot(at: int | None = None) -> Image.Image:
            if at is not None:
                await page.evaluate(f"for (const animation of window.moving) animation.currentTime = {at}")
            return Image.open(io.BytesIO(await box.screenshot())).convert("RGB")

        frames = [(await shot(), TOGETHER)]
        for apart, length, hold in ((True, OPENING, APART), (False, CLOSING, None), (None, FADE, None)):
            # Apart, back together with the bar out of sight under its pieces, then the bar in their place.
            await page.evaluate(SPLIT, apart)
            frames += [(await shot(at), STEP) for at in range(0, length, STEP)]
            await page.evaluate("for (const animation of window.moving) animation.finish()")
            if hold:
                frames.append((await shot(), hold))
        return frames
    finally:
        await browser.close()
        await pw.stop()


def write_leaderboard(out: Path) -> None:
    """The leaderboard's GIF, from the homepage served from this repository, as GitHub Pages serves it."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        frames = asyncio.run(leaderboard_frames(f"http://127.0.0.1:{server.server_port}/"))
    finally:
        server.shutdown()
    nearest = palette([image.reduce(X) for image, _ in frames])
    save(out, (nearest(image) for image, _ in frames), [ms for _, ms in frames])


def main() -> None:
    players = {
        (0, 1): Card("summit-rush-human", "Human", "in the browser", "1.0"),
        (1, 0): Card("summit-rush-skydive", "gpt-6.1-terra", "openai-skydive", "0.1"),
        (1, 1): Card("summit-rush-qwen", "Qwen4-35B-A3B-FP8", "local-inference", "0.01"),
    }
    # Skydive's games on its first sitting of the exam, the leaderboard's, each from a moment it fails (README.md).
    failures = {
        (0, 0): Card("paddle-bounce-skydive", "Hand-eye coordination", "Paddle Bounce: track the trajectory of the ball", start=20),
        (0, 1): Card("summit-rush-skydive", "Failure recovery", "Summit Rush: stuck at 0 km/h by a bend", start=7),
        (1, 0): Card("ledge-hop-skydive", "Action chaining", "Ledge Hop: needed to combine keys at appropriate times", start=47),
        (1, 1): Card("beam-up-skydive", "Realtime thinking", "Beam Up: could have thought of going in front of the sheep", start=36),
    }
    with tempfile.TemporaryDirectory() as scratch:
        replays = render_all(Path(scratch))
        write_gif(HERE / "summit-rush-players.gif", players, replays, 2, 2, 20, HOLD)
        write_gif(HERE / "skydive-failures.gif", failures, replays, 2, 2, 8, 0)
    write_leaderboard(HERE / "leaderboard.gif")


if __name__ == "__main__":
    main()
