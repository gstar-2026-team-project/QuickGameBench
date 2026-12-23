"""Replays: a game played on the server, then redrawn from its seed and actions as a GIF and as a WebP."""

import asyncio
import io
import json
import shutil
import time
import urllib.request

import pytest
from PIL import Image, ImageSequence
from starlette.testclient import TestClient


def _played(tmp_path, monkeypatch):
    """A game of Clear Two played on the server, and its recording's folder and meta.json once it is written."""
    from framework import recording, server

    monkeypatch.setattr(recording, "RECORDINGS_DIR", tmp_path)
    with TestClient(server.create_app()) as client, client.websocket_connect("/ws/clear-two") as ws:
        ws.send_text(json.dumps({"type": "hello", "solver": {"name": "test"}, "environment": {"game": "clear-two", "seed": 3}}))
        rec = json.loads(ws.receive_text())["recording"]
        for i in range(60):
            ws.receive_bytes()
            if i in (5, 20, 40):
                ws.send_text(json.dumps({"keys_down": ["ArrowLeft"], "keys_up": ["ArrowLeft"]}))
            if i == 30:
                ws.send_text(json.dumps({"keys_down": [" "], "keys_up": [" "]}))
    # The server writes the recording as the connection closes: wait for its meta.json to carry the frames.
    folder = tmp_path / rec
    for _ in range(100):
        meta = json.loads((folder / "meta.json").read_text())
        if "frames" in meta:
            break
        time.sleep(0.05)
    return folder, meta


@pytest.mark.browser
def test_a_replay_redraws_every_kept_frame_and_plays_once_in_the_games_own_time(tmp_path, monkeypatch):
    """The games are deterministic, so the seed and actions redraw each frame the server kept, pixel for pixel, and
    the frames together last as long as the game did, played once."""
    from framework.replay import write_replay

    folder, meta = _played(tmp_path, monkeypatch)
    kept = len((folder / "frames.jsonl").read_text().splitlines())
    assert kept >= 4, "the start and the frames before the actions"

    for out, tick in ((tmp_path / "replay.gif", 10), (tmp_path / "replay.webp", 1)):
        result = asyncio.run(write_replay(folder, out, size=192))
        assert result["checked"] == kept and result["frames"] == meta["frames"] + 1
        image = Image.open(out)
        assert image.size == (192, 192)
        assert image.info.get("loop", 1) == 1, "played once, never looped: a WebP's loop count of 1, or a GIF's none"
        total = 0
        for frame in ImageSequence.Iterator(image):
            frame.load()  # a WebP says how long a frame shows only once it is decoded
            total += frame.info["duration"]
        assert abs(total - result["frames"] * 1000 / 24) <= tick, "the frames last as long as the game did"


@pytest.mark.browser
def test_a_game_kept_as_its_seed_and_actions_alone_replays_checked_by_its_score(tmp_path, monkeypatch):
    """A person's game keeps only its meta.json and actions.jsonl, the files its page downloads: it replays all the same,
    and the score it ended on is the check, so a game that ended on another stops."""
    from framework.replay import ReplayMismatch, write_replay

    folder, meta = _played(tmp_path, monkeypatch)
    (folder / "frames.jsonl").unlink()
    shutil.rmtree(folder / "frames")
    result = asyncio.run(write_replay(folder, tmp_path / "replay.webp", size=96))
    assert result["checked"] == 0 and result["frames"] == meta["frames"] + 1
    (folder / "meta.json").write_text(json.dumps({**meta, "score": meta["score"] + 1}))
    with pytest.raises(ReplayMismatch):
        asyncio.run(write_replay(folder, tmp_path / "again.webp", size=96))


def test_a_logged_game_is_fetched_by_its_id_from_its_address_or_its_page_on_the_site(tmp_path, monkeypatch):
    """A logged game's files, its meta.json and actions.jsonl, come from its address on the logging endpoint, or from its
    page on the site, from the endpoint the page names, by its id alone."""
    from framework.replay import fetch_logged

    files, asked = {"meta.json": b'{"game": "clear-two"}', "actions.jsonl": b'{"frame": 5, "action": {}}\n'}, []

    def urlopen(request, timeout):
        asked.append(request.full_url)
        return io.BytesIO(files[request.full_url.rsplit("/", 1)[1]])

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    out = fetch_logged("https://recordings.quickgamebench.com/games/a-game", tmp_path)
    assert sorted(path.name for path in out.iterdir()) == ["actions.jsonl", "meta.json"]
    assert asked == [f"https://recordings.quickgamebench.com/games/a-game/{name}" for name in ("meta.json", "actions.jsonl")]
    asked.clear()
    fetch_logged("https://quickgamebench.com/recordings/?all&id=a-game&log=http://localhost:8787/&t=40", tmp_path / "again")
    assert asked == [f"http://localhost:8787/games/a-game/{name}" for name in ("meta.json", "actions.jsonl")]


def test_a_models_outputs_come_at_the_frame_of_the_game_they_came_out_at(tmp_path):
    """From a Harbor trial's trace: each agent step's reply and tool calls, at the frame on screen when it came out,
    output before the game started at frame 0, and a solver's own timing note left out."""
    from framework.replay import outputs

    (tmp_path / "verifier" / "recording").mkdir(parents=True)
    (tmp_path / "agent").mkdir()
    (tmp_path / "verifier" / "recording" / "meta.json").write_text(json.dumps({"started": 1_800_000_000.0}))
    (tmp_path / "agent" / "trajectory.json").write_text(json.dumps({"steps": [
        {"source": "system", "message": "You are playing a video game in real time."},
        {"source": "agent", "timestamp": "2027-01-15T08:00:00.000Z", "message": "", "tool_calls": [{"arguments": {"code": "start()"}}]},
        {"source": "agent", "timestamp": "2027-01-15T08:00:02.500Z", "message": "<action>press ArrowLeft</action>\n(asked at frame 40, out at frame 59)"},
        {"source": "agent", "timestamp": "2027-01-15T08:00:03.000Z", "tool_calls": [{"function_name": "act", "arguments": {"actions": [{"keys_down": ["Enter"]}]}}]},
        {"source": "agent", "timestamp": "2027-01-15T08:00:04.000Z", "message": "<metadata>model 0.950 s, act 0.512 s</metadata>\nAim left",
         "tool_calls": [{"function_name": "act", "arguments": {"actions": []}}]},
        {"source": "agent", "timestamp": "2027-01-15T08:00:05.000Z", "message": "<metadata>model 1.234 s</metadata>"},
        {"source": "agent", "timestamp": "2027-01-15T08:00:06.000Z",
         "message": "<metadata>\nmodel 0.403 s (0.067 comms, 0.295 prefill, 0.042 decode)\noutput 18 tokens\nasked at frame 0\n"
                    "out at frame 8\n</metadata>\n<action>click left 0 0</action><count>1</count>"},
    ]}))
    # 1_800_000_000 is 2027-01-15T08:00:00Z: the first step is 0 s in, the second 2.5 s, the third 3 s and the fourth 4 s.
    assert outputs(tmp_path) == [
        {"frame": 0, "text": "start()"},
        {"frame": 60, "text": "<action>press ArrowLeft</action>"},
        {"frame": 72, "text": 'act({"actions": [{"keys_down": ["Enter"]}]})'},
        {"frame": 96, "text": 'Aim left\nact({"actions": []})'},
        {"frame": 144, "text": "<action>click left 0 0</action><count>1</count>"},
    ]
