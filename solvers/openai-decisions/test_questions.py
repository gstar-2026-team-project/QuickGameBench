import json
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from questions import ACTION, ACTIONS, CELLS, IMAGE_SIZE, KEYS, QUESTIONS, WHERE, Player, png, probabilities, request, sample, system  # noqa: E402


def test_the_action_comes_first_and_the_cell_only_after_a_click_or_a_move():
    assert len(ACTIONS) == 48 and len(KEYS) == 43
    assert {"wait", "mouse_down", "mouse_up", "click", "move", "key_left", "key_space"} <= set(ACTIONS)
    assert "Escape" not in {key for key, _ in KEYS.values()}  # it pauses a local game
    assert [c["value"] for c in QUESTIONS[ACTION]["choices"]] == list(ACTIONS)
    for kind in ("click", "move"):
        assert QUESTIONS[kind]["name"] == WHERE and [c["value"] for c in QUESTIONS[kind]["choices"]] == list(CELLS)
    assert max(len(q["choices"]) for q in QUESTIONS.values()) <= 255  # the API's limit for a choice


def test_the_system_message_holds_what_stays_the_same_through_a_game():
    text = system("Clear 2 rows with one piece.")
    assert text.endswith("Clear 2 rows with one piece.")
    assert all(f"{name}: {description}" in text for name, description in ACTIONS.items())
    assert "x05_y05 x15_y05" in text and "x85_y95 x95_y95" in text  # the grid, row by row


def test_the_cells_are_a_10_by_10_grid_inside_the_frame():
    assert len(CELLS) == 100
    points = list(CELLS.values())
    assert min(min(p) for p in points) > 0 and max(max(p) for p in points) < 768
    assert CELLS["x15_y85"] == (115, 652) and CELLS["x95_y05"] == (729, 38)


def test_the_request_caches_the_system_message_and_nothing_after_it():
    image = png(np.zeros((768, 768, 3), np.uint8))
    for question in (ACTION, "click", "move"):
        body = request("gpt-6-luna", question, "the system message", image, image, "nothing", "not moved yet")
        system_message, user_message = body["input"]
        assert body["prompt_cache_options"] == {"mode": "explicit"}
        assert system_message["role"] == "system" and system_message["content"][-1]["prompt_cache_breakpoint"] == {"mode": "explicit"}
        assert [part["type"] for part in user_message["content"]] == ["input_text", "input_image", "input_text", "input_image", "input_text"]
        assert body["questions"] == [QUESTIONS[question]]
        json.dumps(body)  # it is sent as JSON


def test_frames_are_sent_at_half_size():
    image = png(np.zeros((768, 768, 3), np.uint8))
    assert int.from_bytes(image[16:20], "big") == int.from_bytes(image[20:24], "big") == IMAGE_SIZE


def test_a_refusal_gives_no_probabilities():
    choice = {"answers": [{"type": "choice", "name": "action", "choice": "wait",
                           "probabilities": [{"value": "wait", "probability": 0.75}, {"value": "click", "probability": 0.25}], "confidence": 0.7}]}
    assert probabilities(choice) == {"wait": 0.75, "click": 0.25}
    assert probabilities({"answers": [{"type": "refusal", "name": "where"}]}) == {}


def test_sampling_follows_the_probabilities():
    rng = random.Random(0)
    picks = [sample({"key_left": 0.75, "wait": 0.25, "not_an_option": 0.5}, ACTIONS, rng) for _ in range(2000)]
    assert set(picks) == {"key_left", "wait"}
    assert 0.7 < picks.count("key_left") / len(picks) < 0.8
    assert sample({}, ACTIONS, rng) is None


def test_a_key_is_held_until_another_choice():
    player = Player()
    assert player.action("key_left").keys_down == {"ArrowLeft"}
    assert player.action("key_left").is_empty()  # chosen again: still held
    assert player.holding() == "the left arrow key"
    switch = player.action("key_space")
    assert switch.keys_up == {"ArrowLeft"} and switch.keys_down == {" "}
    assert player.action("wait").keys_up == {" "} and player.holding() == "nothing"


def test_a_drag_holds_the_button_while_the_cursor_moves():
    player = Player()
    assert player.action("move", "x15_y15").mouse == (115, 115)
    assert player.action("mouse_down").mouse_down == {"left"}
    drag = player.action("move", "x55_y15")
    assert drag.mouse == (422, 115) and not drag.mouse_up
    assert player.holding() == "the left mouse button" and player.where() == "x 55%, y 15%"
    assert player.action("mouse_up").mouse_up == {"left"}


def test_a_click_presses_and_releases_in_one_frame():
    click = Player().action("click", "x95_y95")
    assert click.mouse == (729, 729) and click.mouse_down == click.mouse_up == {"left"}
