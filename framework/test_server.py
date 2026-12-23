"""The game server: its protocol, recordings and engine-only mode, played with Clear Two."""

import json
import time

import numpy as np
import pytest
from starlette.testclient import TestClient

from framework.browser import GAMES_DIR
from framework.server import HEADER, create_app


def test_an_engine_only_server_serves_only_the_interface_and_one_game(monkeypatch):
    """In a Harbor task the solver must not reach the game's source or replay the game."""
    import pytest
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    from framework import server

    monkeypatch.setattr(server, "ENGINE_ONLY", True)
    client = TestClient(server.create_app())
    assert client.get("/api/games").status_code == 200
    for path in ("/games/clear-two/clear-two.js", "/games/", "/games/clear-two/", "/api/frame-hashes/clear-two", "/api/performance/any"):
        assert client.get(path).status_code == 404, path
    monkeypatch.setattr(server, "_games_started", 1)  # as if a game had been played
    with client.websocket_connect("/ws/clear-two") as ws:
        ws.send_text(json.dumps({"type": "hello", "solver": {"name": "test"}, "environment": {"game": "clear-two"}}))
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
    assert closed.value.code == 4409



def test_each_game_is_played_at_its_own_folder():
    """/games/<name> is the game's own page, which a person plays through the player, as on GitHub Pages."""
    client = TestClient(create_app())
    page = client.get("/games/clear-two")  # redirected to /games/clear-two/
    assert page.status_code == 200 and str(page.url).endswith("/games/clear-two/") and "clear-two.js" in page.text
    assert client.get("/games/nosuchgame/").status_code == 404


@pytest.mark.browser
def test_server_streams_raw_frames_and_takes_actions():
    with TestClient(create_app()) as client, client.websocket_connect("/ws/clear-two") as ws:
        ws.send_text(json.dumps({"type": "hello", "solver": {"name": "test"}, "environment": {"game": "clear-two"}}))
        start = json.loads(ws.receive_text())
        assert start["fps"] == 24 and start["width"] == 768 and start["format"] == "rgb24"
        frames = {}
        for i in range(36):
            message = ws.receive_bytes()
            index, done, _paused, _work = HEADER.unpack_from(message)
            assert index == i  # every frame arrives, in order
            assert len(message) == HEADER.size + 768 * 768 * 3
            frames[i] = np.frombuffer(message, np.uint8, offset=HEADER.size).reshape(768, 768, 3)
            assert not done
            if i == 6:
                ws.send_text(json.dumps({"keys_down": ["ArrowLeft"], "keys_up": ["ArrowLeft"]}))
        # Within the first second only the key press changes the picture: every piece can move left where it appears.
        assert np.abs(frames[5].astype(int) - frames[4].astype(int)).mean() < 0.5
        assert np.abs(frames[20].astype(int) - frames[5].astype(int)).mean() > 0.5  # a one-cell move changes about 1%


@pytest.mark.browser
def test_no_score_reaches_the_player_during_the_game_or_after_it(tmp_path, monkeypatch):
    """No frame carries the score, nor does the end message: the game is graded from its recording, and only a local
    server, never a Harbor task's engine, gives the performance, by the recording."""
    from framework import recording, server

    monkeypatch.setattr(recording, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(server, "FPS", 10_000)  # the game's whole minute in a few seconds
    with TestClient(server.create_app()) as client, client.websocket_connect("/ws/clear-two") as ws:
        ws.send_text(json.dumps({"type": "hello", "solver": {"name": "test"}, "environment": {"game": "clear-two"}}))
        ws.receive_text()
        while (message := ws.receive()).get("text") is None:
            assert len(message["bytes"]) == HEADER.size + 768 * 768 * 3
        end = json.loads(message["text"])
        assert set(end) == {"type", "frames", "late_frames", "recording"}
        assert client.get(f"/api/performance/{end['recording']}").json() == {"performance": 0}  # a player who never acts


@pytest.mark.browser
def test_the_frame_before_an_action_is_kept_6_frames_apart_for_presses_and_18_for_moves():
    from framework.recording import RECORDINGS_DIR

    with TestClient(create_app()) as client, client.websocket_connect("/ws/clear-two") as ws:
        ws.send_text(json.dumps({"type": "hello", "solver": {"name": "test"}, "environment": {"game": "clear-two"}}))
        rec = json.loads(ws.receive_text())["recording"]
        for i in range(50):
            ws.receive_bytes()
            if i in (2, 3, 5, 10, 20):  # presses: the second and third fall within 6 frames of the first, the others do not
                ws.send_text(json.dumps({"keys_down": ["ArrowLeft"], "keys_up": ["ArrowLeft"]}))
            if i in (15, 45):  # cursor moves: the first within 18 frames of a kept frame, the second not
                ws.send_text(json.dumps({"mouse": [i, i]}))
        for _ in range(3):
            ws.receive_bytes()
    # The server writes the recording as the connection closes: wait for its meta.json to carry the result.
    folder = RECORDINGS_DIR / rec
    for _ in range(100):
        if "ended" in json.loads((folder / "meta.json").read_text()):
            break
        time.sleep(0.05)
    actions = [json.loads(line)["frame"] for line in (folder / "actions.jsonl").read_text().splitlines()]
    kept = [json.loads(line)["frame"] for line in (folder / "frames.jsonl").read_text().splitlines()]
    assert len(actions) == 7 and kept == [0, actions[0] - 1, actions[3] - 1, actions[5] - 1, actions[6] - 1]  # the start, then just before them
    assert actions[2] - actions[0] < 6 <= actions[3] - actions[0]
    assert sorted(int(p.stem) for p in (folder / "frames").glob("*.png")) == kept
    assert (folder / "frames" / f"{kept[1]}.png").read_bytes().startswith(b"\x89PNG")
    # The recording carries the game's milestones: in 2 seconds of left presses, only pressing a key and moving left.
    milestones = json.loads((folder / "meta.json").read_text())["milestones"]
    reached = {"key_pressed", "moved_left"}
    assert all(milestones[m] is not None for m in reached) and all(f is None for m, f in milestones.items() if m not in reached)


@pytest.mark.browser
def test_notes_are_recorded_but_never_reach_the_game():
    from framework.recording import RECORDINGS_DIR

    with TestClient(create_app()) as client, client.websocket_connect("/ws/clear-two") as ws:
        ws.send_text(json.dumps({"type": "hello", "solver": {"name": "test"}, "environment": {"game": "clear-two"}}))
        rec = json.loads(ws.receive_text())["recording"]
        ws.receive_bytes()
        ws.send_text(json.dumps({"notes": "plan: drop the first piece on the left"}))
        for _ in range(6):
            ws.receive_bytes()
    lines = [json.loads(line) for line in (RECORDINGS_DIR / rec / "actions.jsonl").read_text().splitlines()]
    assert lines and lines[0]["notes"] == "plan: drop the first piece on the left"
    assert lines[0]["action"] == {}  # the game received nothing


@pytest.mark.browser
def test_a_session_must_say_who_is_playing():
    from starlette.websockets import WebSocketDisconnect

    with TestClient(create_app()) as client, client.websocket_connect("/ws/clear-two") as ws:
        ws.send_text(json.dumps({"keys_down": [" "]}))  # an action instead of the session config
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
        assert closed.value.code == 4400


@pytest.mark.browser
def test_a_given_seed_is_used_and_recorded():
    from framework.recording import RECORDINGS_DIR

    with TestClient(create_app()) as client, client.websocket_connect("/ws/clear-two") as ws:
        ws.send_text(json.dumps({"type": "hello", "solver": {"name": "test"}, "environment": {"game": "clear-two", "seed": 7}}))
        rec = json.loads(ws.receive_text())["recording"]
        ws.receive_bytes()
    meta = json.loads((RECORDINGS_DIR / rec / "meta.json").read_text())
    assert meta["seed"] == 7 and meta["solver"] == {"name": "test"}


@pytest.mark.browser
def test_the_games_start_message_reaches_the_solver_and_the_recording():
    from framework.recording import RECORDINGS_DIR

    with TestClient(create_app()) as client, client.websocket_connect("/ws/clear-two") as ws:
        ws.send_text(json.dumps({"type": "hello", "solver": {"name": "test"}, "environment": {"game": "clear-two"}}))
        start = json.loads(ws.receive_text())
        ws.receive_bytes()
    brief = json.loads((GAMES_DIR / "clear-two" / "game.json").read_text())["brief"]
    assert start["brief"] == brief and "message" not in start, "the brief, the same text a person reads, and nothing else"
    assert json.loads((RECORDINGS_DIR / start["recording"] / "meta.json").read_text())["brief"] == brief


@pytest.mark.browser
def test_escape_pauses_any_game_and_is_recorded():
    """The server, not the game, pauses: it stops stepping the game, and the pause uses no game time."""
    from framework.recording import RECORDINGS_DIR

    def play(pause: bool):
        frames, flags = [], []
        with TestClient(create_app()) as client, client.websocket_connect("/ws/clear-two") as ws:
            ws.send_text(json.dumps({"type": "hello", "solver": {"name": "test"}, "environment": {"game": "clear-two", "seed": 4}}))
            rec = json.loads(ws.receive_text())["recording"]
            for i in range(40 if pause else 30):
                message = ws.receive_bytes()
                index, _done, paused, _work = HEADER.unpack_from(message)
                assert index == i  # the index counts every frame, paused or not
                frames.append(np.frombuffer(message, np.uint8, offset=HEADER.size).reshape(768, 768, 3).copy())
                flags.append(paused)
                if pause and i in (3, 13):  # pause, then resume ten frames later, well within a second
                    ws.send_text(json.dumps({"keys_down": ["Escape"], "keys_up": ["Escape"]}))
        return rec, frames, flags

    rec, frames, flags = play(True)
    _, plain, _ = play(False)
    assert flags.index(1) == 4 and flags[4:14] == [1] * 10 and not any(flags[14:])
    assert all(np.array_equal(frames[4], f) for f in frames[4:14])  # nothing moves while paused
    assert np.array_equal(frames[-1], plain[-1])  # ten paused frames, and the game is where it would be without them

    folder = RECORDINGS_DIR / rec
    for _ in range(100):
        meta = json.loads((folder / "meta.json").read_text())
        if "ended" in meta:
            break
        time.sleep(0.05)
    kept = [json.loads(line)["frame"] for line in (folder / "frames.jsonl").read_text().splitlines()]
    assert kept == [0, 3, 13]  # the start, and both kept whatever the cooldown
    assert meta["pauses"] == [{"frame": 4, "paused": True}, {"frame": 14, "paused": False}]


@pytest.mark.browser
def test_a_step_advances_one_frame_while_paused():
    """Paused, a step message plays exactly one frame, with the presses since, and the game stays paused."""

    with TestClient(create_app()) as client, client.websocket_connect("/ws/clear-two") as ws:
        ws.send_text(json.dumps({"type": "hello", "solver": {"name": "test"}, "environment": {"game": "clear-two", "seed": 4}}))
        ws.receive_text()
        frames, flags = [], []
        for i in range(30):
            message = ws.receive_bytes()
            _index, _done, paused, _work = HEADER.unpack_from(message)
            frames.append(np.frombuffer(message, np.uint8, offset=HEADER.size).reshape(768, 768, 3).copy())
            flags.append(paused)
            if i == 3:
                ws.send_text(json.dumps({"keys_down": ["Escape"], "keys_up": ["Escape"]}))
            if i == 10:  # a press while paused, then a step: the piece moves left once
                ws.send_text(json.dumps({"keys_down": ["ArrowLeft"], "keys_up": ["ArrowLeft"]}))
                ws.send_text(json.dumps({"type": "step"}))
    assert all(flags[4:])  # still paused after the step
    assert np.array_equal(frames[5], frames[10])  # nothing moves while paused
    assert np.abs(frames[12].astype(int) - frames[10].astype(int)).mean() > 0.5  # the step moved the piece
    assert all(np.array_equal(frames[12], f) for f in frames[12:])  # and nothing after it


@pytest.mark.browser
def test_a_harbor_engine_never_pauses(monkeypatch):
    """In a Harbor task, Escape does nothing, so a solver cannot stop the clock."""
    from framework import server

    monkeypatch.setattr(server, "ENGINE_ONLY", True)
    monkeypatch.setattr(server, "_games_started", 0)
    with TestClient(server.create_app()) as client, client.websocket_connect("/ws/clear-two") as ws:
        ws.send_text(json.dumps({"type": "hello", "solver": {"name": "test"}, "environment": {"game": "clear-two"}}))
        ws.receive_text()
        flags = []
        for i in range(12):
            flags.append(HEADER.unpack_from(ws.receive_bytes())[2])
            if i == 2:
                ws.send_text(json.dumps({"keys_down": ["Escape"], "keys_up": ["Escape"]}))
                ws.send_text(json.dumps({"type": "step"}))
    assert not any(flags)


def test_with_no_action_a_frame_is_kept_every_10_seconds(tmp_path, monkeypatch):
    from framework import recording

    monkeypatch.setattr(recording, "RECORDINGS_DIR", tmp_path)
    recorder = recording.Recorder("clear-two", 0, {})
    frame = np.zeros((768, 768, 3), np.uint8)
    recorder.keep(0, frame, 0, False, cooldown=False)
    assert not recorder.idle(239) and recorder.idle(240)  # 10 seconds after the start
    recorder.keep(100, frame, 0, False)  # a kept frame starts the 10 seconds again
    assert not recorder.idle(339) and recorder.idle(340)
    recorder.close()
