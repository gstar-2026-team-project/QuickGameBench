"""Check recovery, reload and the terminal result in the released frame interface."""
import pytest
from framework.browser import BrowserGame, launch_browser
import asyncio


@pytest.mark.browser
def test_two_arrow_reload_and_partial_wave_credit():
    async def run():
        pw, browser = await launch_browser()
        try:
            game = await BrowserGame.open(browser, "balloon-guard")
            return await game.page.evaluate("""() => {
                const env = window.realtimeEnv;
                const tip = (250 * 768 + 609) * 3;
                const tap = {keys_down:[" "],keys_up:[" "]};
                const launches = [];
                env.reset(5);
                for(let i=0; i<38; i++){
                    env.step(tap);
                    if(atob(env.frameRGB()).slice(tip, tip+3) === String.fromCharCode(255,244,219)) launches.push(i);
                }
                let s = env.reset(1);
                while(!s.done) s=env.step(s.frame===76 ? tap : {});
                return [launches, s.result, s.reason, env.step(tap).result];
            }""")
        finally:
            await browser.close()
            await pw.stop()
    launches, result, reason, frozen = asyncio.run(run())
    assert launches == [0, 1, 37]
    assert reason == "TIME UP" and result == frozen
    assert result["frames"] == 1440 and result["score"] == 1 and result["performance"] == 0.02  # one wave cleared, by performance.js
