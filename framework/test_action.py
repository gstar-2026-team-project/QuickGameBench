import pytest

from framework import FRAME_SIZE, Action


def test_action_validation_and_merge():
    with pytest.raises(ValueError):
        Action(mouse=(FRAME_SIZE, 0))
    with pytest.raises(ValueError):
        Action(mouse_down={"back"})
    merged = Action(mouse=(1, 1), keys_down={"a"}).merge(Action(mouse=(2, 2), keys_down={"b"}))
    assert merged == Action(mouse=(2, 2), keys_down={"a", "b"})
    assert Action().is_empty()

