"""Make each game's thumbnail, games/<game>/thumbnail.webp, which the list of games shows beside it.

    uv run python games/thumbnails.py            # every game
    uv run python games/thumbnails.py clear-two     # one game

The game's oracle plays its own seed, sped up as in the tests, and the thumbnail is the frame halfway through that
game, at half size, so it shows the game being played. The browser encodes it, since it has a WebP encoder and
Python's standard library has none.
"""

import argparse
import asyncio
import base64
import importlib.util
import json

import numpy as np

from framework import Action
from framework.browser import GAMES_DIR, BrowserGame, game_names, launch_browser

SIZE = 384  # half the frame
EVERY = 12  # frames between the frames kept, the middle one of which becomes the thumbnail
QUALITY = 0.85

# Half-size RGB bytes, in base64, as a WebP data URL.
ENCODE = """([rgb, size, quality]) => {
  const bytes = Uint8Array.from(atob(rgb), c => c.charCodeAt(0));
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d"), image = ctx.createImageData(size, size);
  for (let i = 0, j = 0; i < bytes.length; i += 3, j += 4) image.data.set([bytes[i], bytes[i + 1], bytes[i + 2], 255], j);
  ctx.putImageData(image, 0, 0);
  return canvas.toDataURL("image/webp", quality);
}"""


def oracle(game: str):
    spec = importlib.util.spec_from_file_location(f"{game}_oracle", GAMES_DIR / game / "oracle" / "solver.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Oracle()


def half(frame: np.ndarray) -> np.ndarray:
    """The frame at half size, each pixel the mean of 2×2."""
    return frame.reshape(SIZE, 2, SIZE, 2, 3).mean(axis=(1, 3)).round().astype(np.uint8)


async def make(browser, game: str) -> int:
    seed = json.loads((GAMES_DIR / game / "game.json").read_text()).get("seed", 0)
    played = await BrowserGame.open(browser, game)
    try:
        frame, state = await played.reset(seed)
        player, index, kept = oracle(game), 0, [half(frame)]
        while not state["done"]:
            frame, state = await played.step(player.act(index, frame) or Action())
            index += 1
            if index % EVERY == 0:
                kept.append(half(frame))
        rgb = base64.b64encode(kept[len(kept) // 2].tobytes()).decode()
        url = await played.page.evaluate(ENCODE, [rgb, SIZE, QUALITY])
    finally:
        await played.close()
    assert url.startswith("data:image/webp;base64,"), "the browser made no WebP"
    data = base64.b64decode(url.split(",", 1)[1])
    (GAMES_DIR / game / "thumbnail.webp").write_bytes(data)
    return len(data)


async def main(games: list[str]):
    pw, browser = await launch_browser()
    try:
        for game in games:
            print(f"{game}: {await make(browser, game) / 1024:.0f} KB")
    finally:
        await browser.close()
        await pw.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("games", nargs="*", help="the games to make thumbnails for (default: every game)")
    asyncio.run(main(parser.parse_args().games or game_names()))
