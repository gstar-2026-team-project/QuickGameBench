"""Tests for framework.viewer across server recordings, local solver traces, and Harbor jobs."""

import json
from pathlib import Path

from framework.viewer import render

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _make_recording(rec_dir: Path, game: str = "clear-two", rec_id: str = "rec-1") -> None:
    (rec_dir / "frames").mkdir(parents=True)
    (rec_dir / "frames" / "0.png").write_bytes(TINY_PNG)
    (rec_dir / "frames.jsonl").write_text(json.dumps({"frame": 0, "score": 0, "done": False}) + "\n")
    (rec_dir / "actions.jsonl").write_text(
        json.dumps({"frame": 1, "action": {"keys_down": ["ArrowLeft"]}, "notes": "move left"}) + "\n"
    )
    (rec_dir / "meta.json").write_text(
        json.dumps({
            "id": rec_id,
            "game": game,
            "score": 0,
            "frames": 24,
            "late_frames": 0,
            "milestones": {"key_pressed": 1},
            "result": {"score": 0, "performance": 0.0},
            "solver": {"name": "demo", "main_model": "m1"},
        })
    )


def _make_trace(run_dir: Path, rec_id: str | None = None) -> None:
    (run_dir / "images").mkdir(parents=True)
    (run_dir / "images" / "0001-earlier.png").write_bytes(TINY_PNG)
    (run_dir / "images" / "0001-screen.png").write_bytes(TINY_PNG)
    (run_dir / "images" / "planner-0001.png").write_bytes(TINY_PNG)
    (run_dir / "question.json").write_text(json.dumps({"model": "gpt-6-luna", "config": "test-cfg"}))
    (run_dir / "steps.jsonl").write_text(
        json.dumps({
            "step": 1,
            "earlier_frame": 0,
            "screen_frame": 6,
            "acted_frame": 12,
            "latency_s": 0.25,
            "holding": "nothing",
            "cursor": "x 45%, y 45%",
            "option": "click",
            "probabilities": {"click": 0.7, "wait": 0.3},
            "cell": "x45_y45",
            "where": {"x45_y45": 0.6, "x55_y45": 0.4},
            "planner_revision": 1,
            "planner_text": "strategy: click centers </script>",
        })
        + "\n"
    )
    (run_dir / "planner.jsonl").write_text(
        json.dumps({
            "turn": 1,
            "source_frame": 0,
            "answered_frame": 20,
            "latency_s": 1.2,
            "status": "accepted",
            "revision": 1,
            "advice": {"strategy": "click centers", "priority": "aim fast", "avoid": "keys"},
            "prompt": "Frame 0",
        })
        + "\n"
    )
    (run_dir / "meta.json").write_text(
        json.dumps({"game": "circles", "score": 1, "frames": 24, "cost_usd": 0.001, "recording": rec_id})
    )


def test_render_server_recording(tmp_path: Path):
    rec = tmp_path / "20261130-rec"
    _make_recording(rec)
    out = render(rec)
    assert out == rec / "viewer.html"
    html = out.read_text(encoding="utf-8")
    assert "frames/0.png" in html and "key_pressed" in html and "move left" in html


def test_render_local_trace_with_linked_recording_and_embed(tmp_path: Path):
    recs_root = tmp_path / "server_recs"
    _make_recording(recs_root / "rec-42", game="circles", rec_id="rec-42")
    run_dir = tmp_path / "run-1"
    _make_trace(run_dir, rec_id="rec-42")

    out = render(run_dir, recordings_root=recs_root)
    assert out == run_dir / "trace.html"
    html = out.read_text(encoding="utf-8")
    assert "images/0001-screen.png" in html
    assert "images/planner-0001.png" in html
    assert "key_pressed" in html  # pulled from linked server recording
    assert "<\\/script>" in html  # safely escaped

    portable = render(run_dir, tmp_path / "portable.html", embed_images=True, recordings_root=recs_root)
    assert "data:image/png;base64," in portable.read_text(encoding="utf-8")


def test_render_harbor_job(tmp_path: Path):
    job = tmp_path / "job-1"
    trial = job / "circles__abc"
    _make_trace(trial / "agent" / "run")
    _make_recording(trial / "verifier" / "recording", game="circles")
    (trial / "verifier" / "stats.json").write_text(
        json.dumps({"score": 2, "frames": 100, "milestones": {"clicked": 10}, "result": {"performance": 0.4}})
    )
    (job / "result.json").write_text(
        json.dumps({
            "started_at": "2026-11-30T10:00:00",
            "finished_at": "2026-11-30T10:01:00",
            "n_total_trials": 1,
            "stats": {
                "n_completed_trials": 1,
                "n_errored_trials": 0,
                "cost_usd": 0.01,
                "evals": {"demo": {"metrics": [{"mean": 0.4}], "reward_stats": {"reward": {"0.4": ["circles__abc"]}}}},
            },
        })
    )
    out = render(job / "result.json")
    assert out == job / "viewer.html"
    html = out.read_text(encoding="utf-8")
    assert "circles__abc/agent/run/images/0001-screen.png" in html
    assert "circles__abc/verifier/recording/frames/0.png" in html
    assert "Planner Turns" in html


def _make_atif_trace(base_dir: Path) -> None:
    (base_dir / "images").mkdir(parents=True)
    (base_dir / "images" / "0001.png").write_bytes(TINY_PNG)
    trajectory = {
        "schema_version": "ATIF-v1.8",
        "session_id": "sess-1",
        "agent": {"name": "demo-llm", "version": "1", "model_name": "demo-model"},
        "steps": [
            {"step_id": 1, "source": "system", "message": "Play the game."},
            {"step_id": 2, "source": "user", "message": [{"type": "text", "text": "The game has started."}]},
            {
                "step_id": 3,
                "source": "agent",
                "model_name": "demo-model",
                "message": "Moving left now.",
                "reasoning_content": "Piece should go left.",
                "tool_calls": [{"tool_call_id": "c1", "function_name": "act", "arguments": {"actions": [{"frames": 4}]}}],
                "observation": {
                    "results": [
                        {
                            "source_call_id": "c1",
                            "content": [
                                {"type": "text", "text": "Applied 1 action(s) over 4 frame(s). frame 12, score 5"},
                                {"type": "image", "source": {"media_type": "image/png", "path": "images/0001.png"}},
                            ],
                        }
                    ]
                },
                "metrics": {"prompt_tokens": 100, "completion_tokens": 20, "cached_tokens": 40},
            },
        ],
        "final_metrics": {"total_prompt_tokens": 100, "total_completion_tokens": 20, "total_cached_tokens": 40, "total_steps": 3},
    }
    (base_dir / "trajectory.json").write_text(json.dumps(trajectory))


def test_render_local_atif_trace_with_index_linked_recording(tmp_path: Path):
    recs_root = tmp_path / "server_recs"
    _make_recording(recs_root / "rec-99", game="clear-two", rec_id="rec-99")
    traces_root = tmp_path / "traces"
    run_dir = traces_root / "2026-11-30-18-00-00-abc123"
    _make_atif_trace(run_dir)
    (traces_root / "index.jsonl").write_text(json.dumps({"recording": "rec-99", "conversation": run_dir.name}) + "\n")

    out = render(run_dir, recordings_root=recs_root)
    assert out == run_dir / "trace.html"
    html = out.read_text(encoding="utf-8")
    assert "images/0001.png" in html
    assert "Piece should go left." in html
    assert "Moving left now." in html
    assert "Agent Turns" in html
    assert "key_pressed" in html  # pulled via index.jsonl -> linked server recording


def test_render_harbor_job_with_atif_trajectory(tmp_path: Path):
    job = tmp_path / "job-atif"
    trial = job / "clear-two__xyz"
    _make_atif_trace(trial / "agent")
    _make_recording(trial / "verifier" / "recording", game="clear-two")
    (trial / "verifier" / "stats.json").write_text(
        json.dumps({"score": 5, "frames": 48, "milestones": {"moved": 12}, "result": {"performance": 0.5}})
    )
    (job / "result.json").write_text(
        json.dumps({
            "n_total_trials": 1,
            "stats": {
                "n_completed_trials": 1,
                "n_errored_trials": 0,
                "evals": {"demo": {"metrics": [{"mean": 0.5}], "reward_stats": {"reward": {"0.5": ["clear-two__xyz"]}}}},
            },
        })
    )
    out = render(job)
    assert out == job / "viewer.html"
    html = out.read_text(encoding="utf-8")
    assert "clear-two__xyz/agent/images/0001.png" in html
    assert "clear-two__xyz/verifier/recording/frames/0.png" in html
    assert "Agent Turns" in html
