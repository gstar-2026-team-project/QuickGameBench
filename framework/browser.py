"""Drive a browser game in headless Chrome through its window.realtimeEnv contract.

A game page in step mode (index.html?mode=step) exposes, once it has loaded its game.json:
  realtimeEnv.reset(seed) -> {frame, score, done, milestones}
  realtimeEnv.step(action) -> {frame, score, done, milestones}, plus, once done, the game's own result:
                              {score, performance, frames, milestones, latency?, gameplay?}
  realtimeEnv.frameRGB() -> base64 of the 768x768 RGB frame
  realtimeEnv.frameDelta() -> optional: only the rectangle that changed since the last call,
                              {x, y, w, h, rgb} or null
"""

import asyncio
import base64
import json
import secrets
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np
from playwright.async_api import Browser, Page, async_playwright
from websockets.asyncio.server import serve

from framework.action import Action
from framework.env import FRAME_SIZE

GAMES_DIR = Path(__file__).resolve().parent.parent / "games"

# Only read the pixels back when the game says the picture changed, and then only the part
# that changed if the game supports it.
_PIXEL_WORKER = """onconnect = ({ports: [port]}) => {
  port.onmessage = ({data: url}) => {
    const socket = new WebSocket(url);
    socket.onopen = () => port.postMessage({ready: true});
    socket.onmessage = ({data}) => port.postMessage({action: data});
    socket.onerror = () => port.postMessage({error: true});
    socket.onclose = () => close();
    port.onmessage = ({data}) => {
      if (data.error) { socket.close(4001, "Game step failed"); return; }
      socket.send(data.state);
      if (data.pixels) socket.send(data.pixels);
    };
  };
};"""


_STEP = """a => {
  const env = window.realtimeEnv;
  const s = env.step(a);
  if (s.changed === false) return [s, null];
  return [s, env.frameDelta ? env.frameDelta() : { x: 0, y: 0, w: env.size, h: env.size, rgb: env.frameRGB() }];
}"""


# What a game's state reports about the episode beyond its score, carried into every result: the recordings and the
# Harbor verifier, never to the player. milestones: {id: the frame first reached, or None}; latency and gameplay:
# optional, per game; result: the result the game publishes once done (games/REQUIREMENTS.md), with its performance.
RESULT_FIELDS = ("milestones", "latency", "gameplay", "result")

# The game reads its game.json beside its page in step mode, and the page is opened as a file.
CHROME_ARGS = ["--allow-file-access-from-files"]


def results(state: dict) -> dict:
    """The fields of a game's state that go into its results, those it has, and the published result's performance,
    as the game computed it, at the top level too."""
    out = {k: state[k] for k in RESULT_FIELDS if state.get(k) is not None}
    if "result" in out:
        out["performance"] = out["result"]["performance"]
    return out


def game_names() -> list[str]:
    return sorted(p.name for p in GAMES_DIR.iterdir() if (p / "index.html").exists())


def renamed() -> dict[str, str]:
    """Each renamed game's old name, which its older recordings still have, to its name now (games/index.json).
    Read only when a game is opened, since a solver's container has framework/ for its client but no games/."""
    return json.loads((GAMES_DIR / "index.json").read_text()).get("renamed", {})


def action_to_json(action: Action) -> dict:
    data = asdict(action)
    if not action.pointer_path:
        del data["pointer_path"]
    return {k: (sorted(v) if isinstance(v, set) else v) for k, v in data.items()}


def _decode(b64: str, w: int = FRAME_SIZE, h: int = FRAME_SIZE) -> np.ndarray:
    return np.frombuffer(base64.b64decode(b64), dtype=np.uint8).reshape(h, w, 3)


async def launch_browser(channel: str | None = None):
    """Start Playwright and headless Chromium.

    channel picks an installed browser (for example "chrome"). Otherwise
    Playwright's own Chromium is used, then installed Chrome; if neither is there, Playwright's
    Chromium is downloaded once (uv sync installs only Python packages, not the browser).
    """
    pw = await async_playwright().start()
    if channel:
        return pw, await pw.chromium.launch(channel=channel, args=CHROME_ARGS)
    for attempt in ({}, {"channel": "chrome"}):
        try:
            return pw, await pw.chromium.launch(**attempt, args=CHROME_ARGS)
        except Exception:
            pass
    print("Downloading Chromium for Playwright (one time)...", file=sys.stderr)
    subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
    return pw, await pw.chromium.launch(args=CHROME_ARGS)


class BrowserGame:
    """One running game in its own page."""

    def __init__(self, page: Page):
        self.page = page
        self.frame: np.ndarray | None = None
        self.pixel_socket = None

    @classmethod
    async def open(cls, browser: Browser, game: str) -> "BrowserGame":
        game = renamed().get(game, game)
        if game not in game_names():
            raise ValueError(f"unknown game {game!r}; available: {game_names()}")
        # A fresh context per game: no state or cached code shared between players.
        context = await browser.new_context(viewport={"width": FRAME_SIZE, "height": FRAME_SIZE})
        page = await context.new_page()
        await page.goto((GAMES_DIR / game / "index.html").as_uri() + "?mode=step&output=rgb")
        await page.wait_for_function("() => window.realtimeEnv !== undefined")
        return cls(page)

    async def _connect_pixels(self):
        """Connect the file-backed game page to its engine for lossless binary frame readback."""
        if not await self.page.evaluate("() => !!window.realtimeEnv.frameDeltaBytes && typeof SharedWorker === 'function'"):
            return
        token = secrets.token_hex(24)
        connected = asyncio.get_running_loop().create_future()

        async def accept(socket):
            if socket.request.path != "/" + token or connected.done():
                return
            connected.set_result(socket)
            await socket.wait_closed()

        server = await serve(accept, "127.0.0.1", 0, compression=None, max_size=FRAME_SIZE**2 * 3)
        try:
            port = server.sockets[0].getsockname()[1]
            await self.page.evaluate("""([url, source]) => new Promise((ok, fail) => {
              // A worker carries the raw frames without duplicating them as page network events
              // in the browser automation connection.
              const script = URL.createObjectURL(new Blob([source], {type: "text/javascript"}));
              const worker = new SharedWorker(script);
              const port = worker.port;
              port.onmessage = ({data}) => {
                if (data.ready) { URL.revokeObjectURL(script); ok(); return; }
                if (data.error) { fail(new Error("Could not open the local frame socket")); return; }
                try {
                  const env = window.realtimeEnv;
                  const state = env.step(JSON.parse(data.action));
                  const d = state.changed === false ? null : env.frameDeltaBytes();
                  const meta = d ? {x: d.x, y: d.y, w: d.w, h: d.h} : null;
                  port.postMessage({state: JSON.stringify([state, meta]), pixels: d?.rgb});
                } catch (error) { port.postMessage({error: true}); }
              };
              worker.onerror = () => fail(new Error("Could not start the local frame worker"));
              port.postMessage(url);
            })""", [f"ws://127.0.0.1:{port}/{token}", _PIXEL_WORKER])
            self.pixel_socket = await connected
        finally:
            # Keep the accepted page connection and stop listening for new ones.
            server.close(close_connections=self.pixel_socket is None)

    async def reset(self, seed: int) -> tuple[np.ndarray, dict]:
        if self.pixel_socket is None or self.pixel_socket.close_code is not None:
            self.pixel_socket = None
            await asyncio.wait_for(self._connect_pixels(), timeout=10)
        state = await self.page.evaluate("s => window.realtimeEnv.reset(s)", seed)
        self.frame = _decode(await self.page.evaluate("() => window.realtimeEnv.frameRGB()"))
        # Prime frameDelta so the next call reports changes relative to this frame.
        await self.page.evaluate("() => window.realtimeEnv.frameDelta && window.realtimeEnv.frameDelta()")
        return self.frame, state

    async def step(self, action: Action) -> tuple[np.ndarray, dict]:
        if self.pixel_socket is None:
            state, delta = await self.page.evaluate(_STEP, action_to_json(action))
        else:
            await self.pixel_socket.send(json.dumps(action_to_json(action)))
            state, delta = json.loads(await asyncio.wait_for(self.pixel_socket.recv(), timeout=5))
        if delta is not None:
            x, y, w, h = delta["x"], delta["y"], delta["w"], delta["h"]
            self.frame = self.frame.copy()
            if "rgb" in delta:
                pixels = _decode(delta["rgb"], w, h)
            else:
                data = await asyncio.wait_for(self.pixel_socket.recv(), timeout=5)
                pixels = np.frombuffer(data, dtype=np.uint8).reshape(h, w, 3)
            self.frame[y:y + h, x:x + w] = pixels
        return self.frame, state

    async def close(self) -> None:
        await self.page.context.close()
