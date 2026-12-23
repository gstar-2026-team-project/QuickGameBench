"""The Clear Two game, driven in step mode through headless Chrome."""

import asyncio

import pytest

from framework.browser import GAMES_DIR, launch_browser

pytestmark = pytest.mark.browser


def test_clearing_two_rows_with_one_piece_wins():
    async def play():
        pw, browser = await launch_browser()
        try:
            page = await browser.new_page(viewport={"width": 768, "height": 768})
            await page.goto((GAMES_DIR / "clear-two" / "index.html").as_uri() + "?mode=step&debug=1")
            await page.wait_for_function("() => window.realtimeEnv !== undefined")
            # Two bottom rows full except column 0, then an upright I piece above the gap.
            await page.evaluate("""() => {
                const t = window.clearTwo;
                for (const y of [18, 19]) t.board[y] = t.board[y].map((_, x) => (x === 0 ? null : "#888"));
                t.piece = { name: "I", rot: 1, x: -2, y: 0 };
            }""")
            state = await page.evaluate("() => window.realtimeEnv.step({ keys_down: ['ArrowDown'] })")  # hold ArrowDown
            for _ in range(60):
                if state["done"]:
                    break
                state = await page.evaluate("() => window.realtimeEnv.step({})")
            return state
        finally:
            await browser.close()
            await pw.stop()

    state = asyncio.run(play())
    assert state["score"] == 2 and state["done"]
    # The bottom row had 9 cells, then 10 as the piece locked, and after the clear the I piece's top cell fell into it.
    assert state["gameplay"]["bottom_row_cells"] == 1 and state["gameplay"]["bottom_row_cells_max"] == 10 and state["gameplay"]["mouse_presses"] == 0
    assert state["result"]["gameplay"] == state["gameplay"] and state["result"]["performance"] == 1


def test_a_tap_of_the_down_arrow_drops_one_row_and_holding_it_one_a_frame():
    async def play():
        pw, browser = await launch_browser()
        try:
            page = await browser.new_page()
            await page.goto((GAMES_DIR / "clear-two" / "index.html").as_uri() + "?mode=step&debug=1")
            await page.wait_for_function("() => window.realtimeEnv !== undefined")
            return await page.evaluate("""() => {
                const t = window.clearTwo, E = window.realtimeEnv, rows = [];
                const tap = () => { E.step({ keys_down: ['ArrowDown'] }); E.step({ keys_up: ['ArrowDown'] }); };
                E.reset(0);
                const y0 = t.piece.y;
                tap(); rows.push(t.piece.y - y0);  // one tap
                tap(); tap(); rows.push(t.piece.y - y0);  // three taps
                E.reset(0);
                E.step({ keys_down: ['ArrowDown'] }); rows.push(t.piece.y - y0);  // the press frame
                for (let i = 0; i < 4; i++) E.step({}); rows.push(t.piece.y - y0);  // four more frames held
                return rows;
            }""")
        finally:
            await browser.close()
            await pw.stop()

    one_tap, three_taps, pressed, held = asyncio.run(play())
    assert (one_tap, three_taps) == (1, 3), "a tap is one press: it moves the piece one row, as a tap of an arrow moves it one column"
    assert (pressed, held) == (1, 5), "the press moves one row, then each frame held drops one more"


def test_the_bottom_row_is_reported_as_gameplay():
    async def play():
        pw, browser = await launch_browser()
        try:
            page = await browser.new_page()
            await page.goto((GAMES_DIR / "clear-two" / "index.html").as_uri() + "?mode=step&debug=1")
            await page.wait_for_function("() => window.realtimeEnv !== undefined")
            at_reset = await page.evaluate("() => window.realtimeEnv.reset(0).gameplay")
            # A flat O piece dropped straight down fills 2 cells of the bottom row.
            after = await page.evaluate("""() => {
                const t = window.clearTwo;
                t.piece = { name: "O", rot: 0, x: 3, y: 0 };
                let s = window.realtimeEnv.step({ keys_down: ['ArrowDown'] });
                for (let i = 0; i < 60 && t.board[19].every(c => !c); i++) s = window.realtimeEnv.step({});
                return s.gameplay;
            }""")
            return at_reset, after
        finally:
            await browser.close()
            await pw.stop()

    at_reset, after = asyncio.run(play())
    assert at_reset == {"bottom_row_cells": 0, "bottom_row_cells_max": 0, "mouse_presses": 0, "key_presses": 0, "game_key_presses": 0, "read_keys_used": 0, "click_share": None}
    assert after == {"bottom_row_cells": 2, "bottom_row_cells_max": 2, "mouse_presses": 0, "key_presses": 1, "game_key_presses": 1, "read_keys_used": 1, "click_share": 0}


def test_no_s_or_z_piece_among_the_first_ten_and_any_four_in_a_row_hold_at_most_one():
    async def sequences():
        pw, browser = await launch_browser()
        try:
            page = await browser.new_page()
            await page.goto((GAMES_DIR / "clear-two" / "index.html").as_uri() + "?mode=step&debug=1")
            await page.wait_for_function("() => window.realtimeEnv !== undefined")
            return await page.evaluate("""() => Array.from({ length: 30 }, (_, seed) => {
                window.realtimeEnv.reset(seed);
                const t = window.clearTwo;
                const pieces = [t.piece.name, ...t.queue];
                while (pieces.length < 100) pieces.push(t.nextName());
                return pieces;
            })""")
        finally:
            await browser.close()
            await pw.stop()

    for pieces in asyncio.run(sequences()):
        hard = [name in ("S", "Z") for name in pieces]
        assert not any(hard[:10])
        assert all(sum(hard[i:i + 4]) <= 1 for i in range(len(hard) - 3))
        assert sum(hard) > 10  # they still come, just spread out
