"""Check the opening scout and the points retained on a wave retry."""
import asyncio

import pytest

from framework.browser import BrowserGame, launch_browser


@pytest.mark.browser
def test_opening_requires_alignment_and_banks_five_points():
    async def play():
        pw, browser = await launch_browser()
        try:
            game = await BrowserGame.open(browser, "star-corridor")
            return await game.page.evaluate("""() => [false, true].map(align => {
                const env = window.realtimeEnv;
                env.reset(5);
                if (align) {
                    for (let i = 0; i < 4; i++) env.step({keys_down:['ArrowUp']});
                }
                let state = env.step({keys_down:[' '], keys_up:['ArrowUp']});
                while (!state.done) state = env.step({});
                return state.result;
            })""")
        finally:
            await browser.close()
            await pw.stop()

    idle_lane, aligned = asyncio.run(play())
    assert idle_lane["frames"] == aligned["frames"] == 1440
    assert idle_lane["score"] == idle_lane["performance"] == 0
    assert idle_lane["gameplay"]["waves_cleared"] == 0
    assert aligned["score"] == 5
    assert aligned["performance"] == 0.01  # wave 1 cleared, by performance.js
    assert aligned["gameplay"]["waves_cleared"] == 1
    assert aligned["milestones"]["wave_1"] > 0
    assert aligned["milestones"]["wave_2"] is None
