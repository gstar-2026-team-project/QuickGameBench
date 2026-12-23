"""Make the pictures that links to the site show on LinkedIn, Slack, X and the like.

    uv run python preview/card.py

preview/card.png, the homepage's, has the site's icon, its name, the homepage's question and its address, in the
homepage's colors. preview/exam.png is the exam's entrance page, as a small window shows it. Both have the 1200×630
pixels those sites ask for, and each page names its own in og:image. Their font is the system's, so make them on a Mac.
"""

import asyncio
import functools
import http.server
import threading
from pathlib import Path

from framework.browser import launch_browser

HERE = Path(__file__).resolve().parent
WIDTH, HEIGHT = 1200, 630

HTML = """<!doctype html>
<meta charset="utf-8">
<style>
  * { box-sizing: border-box; margin: 0; }
  body { width: 1200px; height: 630px; padding: 0 96px; background: #12141c; color: #e7eaef;
         font-family: ui-sans-serif, system-ui, -apple-system, sans-serif; }
  .name { display: flex; align-items: center; gap: 24px; padding-top: 196px; }
  .name svg { width: 88px; height: 88px; }
  h1 { font-size: 80px; line-height: 1.2; font-weight: 700; letter-spacing: -0.025em; }
  p { margin-top: 34px; font-size: 40px; line-height: 50px; color: #c5cad3; text-wrap: balance; }
  footer { position: absolute; left: 96px; right: 96px; top: 511px; padding-top: 24px; border-top: 1px solid #2a2e3b;
           font-size: 24px; color: #98a1ae; }
</style>
<div class="name">
  <svg viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="#6ea2ff"/><path
    d="M6.9 7.5v17l11.8-8.5zM15.4 7.5v17l11.8-8.5z" fill="#12141c"/></svg>
  <h1>QuickGameBench</h1>
</div>
<p>Can AI match human performance on short realtime browser games?</p>
<footer>quickgamebench.com</footer>
"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


async def main():
    site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=HERE.parent))
    threading.Thread(target=site.serve_forever, daemon=True).start()
    pw, browser = await launch_browser()
    try:
        page = await browser.new_page(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1)
        await page.set_content(HTML)
        await page.screenshot(path=HERE / "card.png")
        # Half the size at twice the scale, so the page's text can be read in a small preview.
        page = await browser.new_page(viewport={"width": WIDTH // 2, "height": HEIGHT // 2}, device_scale_factor=2)
        await page.goto(f"http://127.0.0.1:{site.server_port}/exam/", wait_until="networkidle")
        await page.locator("#start").wait_for()
        await page.screenshot(path=HERE / "exam.png")
    finally:
        await browser.close()
        await pw.stop()
        site.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
