"""Prism Vault's performance rises with each gate opened, from 0.01 for the first to 1.0 for all five."""

import asyncio

import pytest

from framework.browser import BrowserGame, launch_browser


@pytest.mark.browser
def test_course_introduces_shooting_then_barriers_then_guarded_targets():
    async def play():
        pw, browser = await launch_browser()
        try:
            game = await BrowserGame.open(browser, "prism-vault")
            return await game.page.evaluate("""() => [1, 2, 5].map(seed => {
                const sim = new PrismVault.Game(seed);
                for (let i = 0; i < 180; i++) sim.step({});
                return [sim.health, sim.lockHp, sim.rooms.slice(0, 3).map(r => r.type),
                    sim.rooms.map(r => r.encounters.length),
                    sim.rooms.slice(3).every(r => r.encounters[0].lane === r.lane)];
            })""")
        finally:
            await browser.close()
            await pw.stop()

    assert asyncio.run(play()) == [[3, 2, [None, "high", "low"], [0, 0, 0, 1, 2], True]] * 3


@pytest.mark.browser
def test_one_opened_gate_earns_0_001():
    async def play():
        pw, browser = await launch_browser()
        try:
            game = await BrowserGame.open(browser, "prism-vault")
            return await game.page.evaluate("""() => {
                const env = window.realtimeEnv;
                env.reset(5);
                let state = env.step({keys_down:['ArrowLeft'], keys_up:['ArrowLeft']});
                for (let i = 0; i < 10; i++) state = env.step({});
                state = env.step({keys_down:[' ']});
                while (!state.done && state.score === 0) state = env.step({});
                while (!state.done) state = env.step({keys_up:[' ']});
                return state.result;
            }""")
        finally:
            await browser.close()
            await pw.stop()

    result = asyncio.run(play())
    assert result["score"] == 1
    assert result["performance"] == 0.01  # gate 1, by performance.js
    # Taking three successive high beams ends the run before the clock expires.
    assert result["frames"] < 1440
    assert result["milestones"]["gate_1"] > 0
    assert all(result["milestones"][f"gate_{number}"] is None for number in range(2, 6))



@pytest.mark.browser
def test_repeated_barriers_and_guard_aim():
    async def play():
        pw, browser = await launch_browser()
        try:
            game = await BrowserGame.open(browser, "prism-vault")
            return await game.page.evaluate("""() => {
                const health = [1, 2].map(room => {
                    const sim = new PrismVault.Game(5);
                    sim.room = room;
                    sim.enterGate();
                    let passes = 0;
                    while (!sim.done && passes < 3) {
                        const impact = sim.plan.impact;
                        const keys = [];
                        if (room === 1 && sim.age >= impact - 1 && sim.age < sim.plan.open)
                            keys.push("ArrowDown");
                        if (room === 2 && sim.age === impact - 10) keys.push("ArrowUp");
                        if (sim.age === sim.plan.open) passes++;
                        sim.step({keys_down: keys, keys_up: keys.filter(k => k === "ArrowUp")});
                    }
                    return [passes, sim.health];
                });
                const guardHit = sidestep => {
                    const sim = new PrismVault.Game(5);
                    sim.room = 3;
                    sim.enterGate();
                    const guard = sim.actors[0], start = guard.chaseX;
                    sim.step({keys_down:["ArrowRight"], keys_up:["ArrowRight"]});
                    while (sim.encounterTick < guard.aimAt) sim.step({});
                    const aimed = guard.chaseX;
                    if (sidestep) sim.step({keys_down:["ArrowLeft"], keys_up:["ArrowLeft"]});
                    while (sim.encounterTick <= guard.contact) sim.step({});
                    return [start !== aimed, guard.chaseX === aimed, sim.health];
                };
                return [health, guardHit(false), guardHit(true)];
            }""")
        finally:
            await browser.close()
            await pw.stop()

    assert asyncio.run(play()) == [[[3, 3], [3, 3]], [True, True, 2], [True, True, 3]]


@pytest.mark.browser
def test_three_shots_and_automatic_reload():
    async def play():
        pw, browser = await launch_browser()
        try:
            game = await BrowserGame.open(browser, "prism-vault")
            return await game.page.evaluate("""() => {
                const sim = new PrismVault.Game(2);
                const shots = [];
                sim.step({keys_down:[' ']});
                shots.push(sim.ammo);
                while (sim.frame < 23) {
                    const previous = sim.ammo;
                    sim.step({});
                    if (sim.ammo < previous) shots.push(sim.ammo);
                }
                sim.step({keys_up:[' ']});
                const ready = 22 + PrismVault.RELOAD_FRAMES;
                while (sim.frame < ready - 1) sim.step({});
                shots.push(sim.ammo);
                sim.step({});
                shots.push(sim.ammo);
                return shots;
            }""")
        finally:
            await browser.close()
            await pw.stop()

    assert asyncio.run(play()) == [2, 1, 0, 0, 3]


@pytest.mark.browser
def test_timeout_with_a_last_frame_shot():
    async def play():
        pw, browser = await launch_browser()
        try:
            game = await BrowserGame.open(browser, "prism-vault")
            return await game.page.evaluate("""() => {
                const env = window.realtimeEnv;
                env.reset(2);
                let s = env.step({keys_down:['ArrowDown']});
                while (!s.done && s.frame < 1439) s = env.step({});
                const before = [s.frame, s.done];
                const end = env.step({keys_up:['ArrowDown'], keys_down:[' ']});
                const frozen = env.step({});
                return [before, end.result, frozen.result];
            }""")
        finally:
            await browser.close()
            await pw.stop()

    before, terminal, frozen = asyncio.run(play())
    assert before == [1439, False]
    assert terminal == frozen
    assert terminal["frames"] == 1440
    assert terminal["score"] == terminal["performance"] == 0


@pytest.mark.browser
def test_engine_receives_the_same_pixels_as_the_visible_canvas():
    async def compare_frames():
        pw, browser = await launch_browser()
        try:
            engine = await BrowserGame.open(browser, "prism-vault")
            await engine.reset(5)
            assert engine.pixel_socket is not None
            return await engine.page.evaluate("""async () => {
                const engine = window.realtimeEnv;
                const display = document.createElement('iframe');
                display.src = 'index.html?mode=step';
                document.body.append(display);
                await new Promise(ok => display.onload = ok);
                while (!display.contentWindow.realtimeEnv) await new Promise(ok => setTimeout(ok, 1));
                const visible = display.contentWindow.realtimeEnv;
                engine.reset(5);
                visible.reset(5);
                engine.frameDelta();
                visible.frameDelta();
                const canvas = display.contentDocument.querySelector('canvas');
                for (let i = 0; i < 65; i++) {
                    const action = i === 0 ? {keys_down:['ArrowLeft'], keys_up:['ArrowLeft']} :
                        i === 11 ? {keys_down:[' ']} : {};
                    const a = engine.step(action), b = visible.step(action);
                    if (JSON.stringify(a) !== JSON.stringify(b)) return false;
                    const d = engine.frameDeltaBytes(), v = visible.frameDelta();
                    if (!d || !v) { if (d !== v) return false; continue; }
                    if (d.x !== v.x || d.y !== v.y || d.w !== v.w || d.h !== v.h) return false;
                    const data = canvas.getContext('2d').getImageData(d.x, d.y, d.w, d.h).data;
                    for (let j = 0, k = 0; j < data.length; j += 4)
                        for (let c = 0; c < 3; c++) if (data[j+c] !== d.rgb[k++]) return false;
                }
                return true;
            }""")
        finally:
            await browser.close()
            await pw.stop()

    assert asyncio.run(compare_frames())
