import base64
import json
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from decisions import ACTION, ACTIONS, CELLS, IMAGE_SIZE, KEYS, QUESTIONS, WHERE, Player, png, request, sample  # noqa: E402


def test_the_action_comes_first_and_the_cell_only_after_a_click_or_a_move():
    assert len(ACTIONS) == 48 and len(KEYS) == 43
    assert {"wait", "mouse_down", "mouse_up", "click", "move", "key_left", "key_space"} <= set(ACTIONS)
    assert "Escape" not in {key for key, _ in KEYS.values()}  # it pauses a local game
    assert list(QUESTIONS[ACTION][ACTION]["criteria"]) == list(ACTIONS)
    for kind in ("click", "move"):
        assert list(QUESTIONS[kind][WHERE]["criteria"]) == list(CELLS)
    assert max(len(q[name]["criteria"]) for q in QUESTIONS.values() for name in q) <= 255  # System One's limit for a Choice


def test_the_cells_are_a_10_by_10_grid_inside_the_frame():
    assert len(CELLS) == 100
    points = list(CELLS.values())
    assert min(min(p) for p in points) > 0 and max(max(p) for p in points) < 768
    assert CELLS["x15_y85"] == (115, 652) and CELLS["x95_y05"] == (729, 38)


def test_the_request_refers_to_both_images_in_its_state_in_order():
    earlier, screen = png(np.zeros((768, 768, 3), np.uint8)), png(np.full((768, 768, 3), 255, np.uint8))
    for question in (ACTION, "click", "move"):
        body = request("baselabs/mammoth-1", question, "Clear 2 rows.", earlier, screen, "nothing", "not moved yet")
        assert list(body["state"]) == ["brief", "earlier", "screen", "holding", "cursor"]  # the placeholders in media's order
        assert body["state"]["earlier"] == "<image:1>" and body["state"]["screen"] == "<image:2>"
        assert [base64.b64decode(m["data"].removeprefix("data:image/png;base64,")) for m in body["media"]] == [earlier, screen]
        assert body["state"]["brief"] == "Clear 2 rows." and body["questions"] == QUESTIONS[question]
        json.dumps(body)  # it is sent as JSON


def test_frames_are_sent_at_half_size():
    image = png(np.zeros((768, 768, 3), np.uint8))
    width, height = int.from_bytes(image[16:20], "big"), int.from_bytes(image[20:24], "big")
    assert width == height == IMAGE_SIZE == 384


def test_sampling_follows_the_probabilities():
    rng = random.Random(0)
    picks = [sample({"key_left": 0.75, "wait": 0.25, "not_an_option": 0.5}, ACTIONS, rng) for _ in range(2000)]
    assert set(picks) == {"key_left", "wait"}
    assert 0.7 < picks.count("key_left") / len(picks) < 0.8
    assert sample({}, ACTIONS, rng) is None
    assert sample({"x15_y85": 1.0}, CELLS, rng) == "x15_y85"


def test_a_key_is_held_until_another_choice():
    player = Player()
    down = player.action("key_left")
    assert down.keys_down == {"ArrowLeft"} and not down.keys_up
    assert player.action("key_left").is_empty()  # chosen again: still held
    assert player.holding() == "the left arrow key"
    switch = player.action("key_space")
    assert switch.keys_up == {"ArrowLeft"} and switch.keys_down == {" "}
    assert player.action("wait").keys_up == {" "}
    assert player.holding() == "nothing"


def test_a_drag_holds_the_button_while_the_cursor_moves():
    player = Player()
    assert player.action("move", "x15_y15").mouse == (115, 115)
    assert player.action("mouse_down").mouse_down == {"left"}
    drag = player.action("move", "x55_y15")
    assert drag.mouse == (422, 115) and not drag.mouse_up
    assert player.holding() == "the left mouse button" and player.where() == "x 55%, y 15%"
    assert player.action("mouse_up").mouse_up == {"left"}
    assert player.action("mouse_up").is_empty()  # already released


def test_a_click_presses_and_releases_in_one_frame():
    click = Player().action("click", "x95_y95")
    assert click.mouse == (729, 729) and click.mouse_down == click.mouse_up == {"left"}
