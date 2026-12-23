import asyncio
import tempfile
from pathlib import Path

import pytest

from framework import recording

# Keep games played by the tests out of the real recordings folder.
recording.RECORDINGS_DIR = Path(tempfile.mkdtemp(prefix="test-recordings-"))


def pytest_configure(config):
    config.addinivalue_line("markers", "browser: needs headless Chromium or Chrome, skipped without one")


def _browser_available() -> bool:
    from framework.browser import launch_browser

    async def probe():
        pw, browser = await launch_browser()
        await browser.close()
        await pw.stop()

    try:
        asyncio.run(probe())
        return True
    except Exception:
        return False


def pytest_collection_modifyitems(config, items):
    needing = [item for item in items if item.get_closest_marker("browser")]
    if needing and not _browser_available():
        for item in needing:
            item.add_marker(pytest.mark.skip(reason="no headless Chromium or Chrome available"))
