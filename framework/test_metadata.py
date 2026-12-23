from framework.metadata import add_metadata


def test_the_line_has_what_is_known_and_extra_the_same_numbers():
    step = {"message": "Aim left"}
    add_metadata(step, "2027-01-15T08:00:00.000Z", "2027-01-15T08:00:01.234Z", "2027-01-15T08:00:01.746Z", output=120, thinking=80)
    assert step["message"] == "Aim left\n<metadata>\nmodel 1.234 s\nact 0.512 s\noutput 120 tokens (including 80 thinking)\n</metadata>"
    assert step["extra"] == {"model_seconds": 1.234, "act_seconds": 0.512, "thinking_tokens": 80}


def test_a_step_with_no_tool_call_or_no_thinking_count_leaves_them_out():
    step = {"message": ""}
    add_metadata(step, 1_800_000_000.0, 1_800_000_000.95, output=7)  # times as seconds since the epoch work too
    assert step["message"] == "<metadata>\nmodel 0.950 s\noutput 7 tokens\n</metadata>"
    assert step["extra"] == {"model_seconds": 0.95}


def test_nothing_known_leaves_the_step_as_it_is():
    step = {"message": "Done."}
    add_metadata(step, None, "2027-01-15T08:00:01.234Z")
    assert step == {"message": "Done."}
