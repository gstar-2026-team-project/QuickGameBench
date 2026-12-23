"""Standalone interactive HTML viewer for Harbor jobs, solver traces, and game recordings.

Auto-detects the input layout with zero solver-specific branching:
  1. Harbor job folder (or result.json)                 -> writes <job>/viewer.html (multi-trial tabs)
  2. Solver trace folder (steps.jsonl/trajectory.json)  -> writes <run>/trace.html (steps, heatmap, planner/agent turns)
  3. Server recording folder (frames.jsonl)             -> writes <rec>/viewer.html (universal frame + action timeline)

Usage:
  python -m framework.viewer <path-to-job-trace-or-recording> [--out FILE] [--embed-images]

Uses only the Python standard library and reads no environment variables.
"""

from __future__ import annotations

import argparse
import base64
import collections
import json
import re
import statistics
import sys
from pathlib import Path

RECORDINGS_DIR = Path.home() / ".realtime-framework" / "recordings"


def _read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _img_src(img_path: Path, out_dir: Path, embed: bool) -> str | None:
    if not img_path.is_file():
        return None
    if embed:
        return "data:image/png;base64," + base64.b64encode(img_path.read_bytes()).decode("ascii")
    try:
        return img_path.resolve().relative_to(out_dir.resolve()).as_posix()
    except ValueError:
        return img_path.resolve().as_uri()


def _pct(vals: list[int | float]) -> dict | None:
    if not vals:
        return None
    s = sorted(vals)
    return {
        "min": s[0],
        "p50": round(statistics.median(s)),
        "p95": s[min(len(s) - 1, int(0.95 * len(s)))],
        "max": s[-1],
        "n": len(s),
    }


def _load_agent_run(run_dir: Path, out_dir: Path, embed: bool) -> tuple[list[dict], list[dict], dict, dict]:
    """Load steps.jsonl, planner.jsonl, meta.json, and question.json from an agent run folder."""
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8")) if (run_dir / "meta.json").is_file() else {}
    question = json.loads((run_dir / "question.json").read_text(encoding="utf-8")) if (run_dir / "question.json").is_file() else {}

    agent_steps = []
    for idx, row in enumerate(_read_jsonl(run_dir / "steps.jsonl")):
        step_n = int(row.get("step", idx + 1))
        probs = row.get("probabilities") or {}
        top_actions = sorted(probs.items(), key=lambda kv: -kv[1])[:6]
        argmax_action = top_actions[0][0] if top_actions else None
        where = row.get("where") or {}
        top_where = sorted(where.items(), key=lambda kv: -kv[1])[:5]
        argmax_cell = top_where[0][0] if top_where else None
        acted = row.get("acted_frame")
        screen_f = row.get("screen_frame")
        agent_steps.append({
            "step": step_n,
            "earlier_frame": row.get("earlier_frame"),
            "screen_frame": screen_f,
            "acted_frame": acted,
            "frame_age": (acted - screen_f) if (acted is not None and screen_f is not None) else None,
            "latency_ms": round((row.get("latency_s") or 0) * 1000),
            "holding": row.get("holding", ""),
            "cursor": row.get("cursor", ""),
            "option": row.get("option"),
            "option_p": probs.get(row.get("option"), 0.0) if row.get("option") else 0.0,
            "argmax_action": argmax_action,
            "top_actions": [[k, round(float(v), 4)] for k, v in top_actions],
            "cell": row.get("cell"),
            "cell_p": where.get(row.get("cell"), 0.0) if row.get("cell") else 0.0,
            "argmax_cell": argmax_cell,
            "top_where": [[k, round(float(v), 4)] for k, v in top_where],
            "where_grid": {k: round(float(v), 4) for k, v in where.items() if v >= 0.005},
            "executed": row.get("executed", True),
            "dropped_reason": row.get("dropped_reason"),
            "planner_revision": row.get("planner_revision"),
            "planner_text": row.get("planner_text"),
            "screen_img": _img_src(run_dir / "images" / f"{step_n:04d}-screen.png", out_dir, embed),
            "earlier_img": _img_src(run_dir / "images" / f"{step_n:04d}-earlier.png", out_dir, embed),
        })

    planner_turns = []
    for idx, row in enumerate(_read_jsonl(run_dir / "planner.jsonl")):
        tn = int(row.get("turn", idx + 1))
        planner_turns.append({
            "turn": tn,
            "source_frame": row.get("source_frame"),
            "answered_frame": row.get("answered_frame"),
            "latency_ms": round((row.get("latency_s") or 0) * 1000),
            "status": row.get("status"),
            "revision": row.get("revision"),
            "advice": row.get("advice"),
            "error": row.get("error"),
            "prompt": row.get("prompt", ""),
            "img": _img_src(run_dir / "images" / f"planner-{tn:04d}.png", out_dir, embed),
        })

    return agent_steps, planner_turns, meta, question


def _extract_atif_content(content, base_dir: Path, out_dir: Path, embed: bool) -> tuple[str, list[str]]:
    """Extract concatenated text and resolved image sources from an ATIF message/observation block."""
    if isinstance(content, str):
        return content, []
    texts: list[str] = []
    imgs: list[str] = []
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text" and block.get("text"):
            texts.append(str(block["text"]))
        elif block.get("type") == "image":
            rel = (block.get("source") or {}).get("path")
            if isinstance(rel, str) and rel:
                src = _img_src(base_dir / rel, out_dir, embed)
                if src:
                    imgs.append(src)
    return "\n".join(texts).strip(), imgs


def _load_atif_turns(base_dir: Path, out_dir: Path, embed: bool) -> tuple[list[dict], dict]:
    """Load an ATIF trajectory.json into viewer conversation turns and summary metadata."""
    traj_path = base_dir / "trajectory.json"
    if not traj_path.is_file():
        return [], {}
    traj = json.loads(traj_path.read_text(encoding="utf-8"))
    agent_info = traj.get("agent") or {}
    final_metrics = traj.get("final_metrics") or {}
    meta: dict = {
        "model": agent_info.get("model_name"),
        "agent_name": agent_info.get("name"),
        "input_tokens": final_metrics.get("total_prompt_tokens"),
        "cached_tokens": final_metrics.get("total_cached_tokens"),
        "output_tokens": final_metrics.get("total_completion_tokens"),
    }

    turns: list[dict] = []
    last_img: str | None = None
    last_frame: int | None = None
    for step in traj.get("steps") or []:
        source = step.get("source")
        if source not in ("user", "agent"):
            continue
        msg_text, msg_imgs = _extract_atif_content(step.get("message"), base_dir, out_dir, embed)
        obs_texts: list[str] = []
        obs_imgs: list[str] = []
        for res in (step.get("observation") or {}).get("results") or []:
            t, ims = _extract_atif_content(res.get("content"), base_dir, out_dir, embed)
            if t:
                obs_texts.append(t)
            obs_imgs.extend(ims)
        obs_text = "\n\n".join(obs_texts).strip()
        own_imgs = obs_imgs or msg_imgs
        if own_imgs:
            last_img = own_imgs[-1]
        frame_match = re.search(r"\bframe\s+(\d+)\b", obs_text or msg_text)
        if frame_match:
            last_frame = int(frame_match.group(1))
        tool_calls = [
            {"name": tc.get("function_name", ""), "arguments": tc.get("arguments")}
            for tc in (step.get("tool_calls") or [])
            if isinstance(tc, dict)
        ]
        turns.append({
            "turn": len(turns) + 1,
            "step_id": step.get("step_id"),
            "source": source,
            "timestamp": step.get("timestamp") or "",
            "frame": last_frame,
            "model": step.get("model_name") or agent_info.get("model_name") or "",
            "message": msg_text,
            "reasoning": step.get("reasoning_content") or "",
            "tool_calls": tool_calls,
            "obs_text": obs_text,
            "metrics": step.get("metrics"),
            "img": last_img,
        })
    return turns, {k: v for k, v in meta.items() if v is not None}


def _find_recording_id(run_dir: Path, agent_meta: dict) -> str | None:
    """Resolve the linked server recording ID from meta.json or sibling index.jsonl."""
    rec_id = agent_meta.get("recording")
    if isinstance(rec_id, str) and rec_id:
        return rec_id
    for row in reversed(_read_jsonl(run_dir.parent / "index.jsonl")):
        if row.get("conversation") == run_dir.name or row.get("trace") == run_dir.name:
            rid = row.get("recording")
            if isinstance(rid, str) and rid:
                return rid
    return None


def _load_server_recording(rec_dir: Path, out_dir: Path, embed: bool) -> tuple[list[dict], dict]:
    """Load a server recording folder (meta.json, frames.jsonl, actions.jsonl, frames/*.png)."""
    if not rec_dir.is_dir():
        return [], {}
    meta = json.loads((rec_dir / "meta.json").read_text(encoding="utf-8")) if (rec_dir / "meta.json").is_file() else {}
    rec_frames_meta = _read_jsonl(rec_dir / "frames.jsonl")
    rec_actions = _read_jsonl(rec_dir / "actions.jsonl")
    actions_by_frame: dict[int, list[dict]] = collections.defaultdict(list)
    for act in rec_actions:
        actions_by_frame[int(act.get("frame", 0))].append(act)

    recording_frames = []
    for idx, fm in enumerate(rec_frames_meta):
        fnum = int(fm["frame"])
        next_f = int(rec_frames_meta[idx + 1]["frame"]) if idx + 1 < len(rec_frames_meta) else fnum + 1000
        img_src = _img_src(rec_dir / "frames" / f"{fnum}.png", out_dir, embed)
        if not img_src:
            continue
        window_actions = []
        for af in range(fnum, min(next_f, fnum + 60)):
            for a in actions_by_frame.get(af, []):
                window_actions.append({"frame": af, "action": a.get("action"), "notes": a.get("notes", "")})
        recording_frames.append({
            "frame": fnum,
            "score": fm.get("score", 0),
            "done": fm.get("done", False),
            "img": img_src,
            "actions": window_actions[:6],
        })
    return recording_frames, meta


def _summarize_steps(agent_steps: list[dict], conversation_turns: list[dict] | None = None) -> dict:
    lats_1 = [s["latency_ms"] for s in agent_steps if not s["cell"]]
    lats_2 = [s["latency_ms"] for s in agent_steps if s["cell"]]
    ages = [s["frame_age"] for s in agent_steps if s["frame_age"] is not None]
    opt_counts = collections.Counter(s["option"] for s in agent_steps if s["option"])
    if not opt_counts and conversation_turns:
        for turn in conversation_turns:
            for tc in turn.get("tool_calls") or []:
                if tc.get("name"):
                    opt_counts[tc["name"]] += 1
    argmax_hits = sum(1 for s in agent_steps if s["option"] and s["option"] == s["argmax_action"])
    where_steps = [s for s in agent_steps if s["cell"]]
    where_hits = sum(1 for s in where_steps if s["cell"] == s["argmax_cell"])
    return {
        "lat_1call": _pct(lats_1),
        "lat_2call": _pct(lats_2),
        "frame_age": _pct(ages),
        "action_counts": opt_counts.most_common(12),
        "argmax_action_rate": f"{argmax_hits}/{len(agent_steps)} ({100 * argmax_hits // len(agent_steps)}%)" if agent_steps else None,
        "argmax_where_rate": f"{where_hits}/{len(where_steps)} ({100 * where_hits // len(where_steps)}%)" if where_steps else None,
    }


def _build_trial_entry(
    trial_name: str,
    game: str,
    agent_steps: list[dict],
    planner_turns: list[dict],
    agent_meta: dict,
    recording_frames: list[dict],
    stats: dict,
    exception: dict | None = None,
    conversation_turns: list[dict] | None = None,
) -> dict:
    conv = conversation_turns or []
    result_block = stats.get("result") or {}
    perf = result_block.get("performance", stats.get("performance", 0))
    frames = stats.get("frames", agent_meta.get("frames", agent_meta.get("frame", recording_frames[-1]["frame"] if recording_frames else 0)))
    return {
        "trial": trial_name,
        "game": game,
        "score": stats.get("score", agent_meta.get("score", 0)),
        "performance": perf if perf is not None else 0,
        "frames": frames,
        "late_frames": stats.get("late_frames", 0),
        "milestones": stats.get("milestones") or {},
        "gameplay": stats.get("gameplay") or {},
        "latency_notes": stats.get("latency") or [],
        "agent_meta": agent_meta,
        "exception": exception,
        "stats_summary": _summarize_steps(agent_steps, conv),
        "agent_steps": agent_steps,
        "conversation_turns": conv,
        "planner_turns": planner_turns,
        "recording_frames": recording_frames,
    }


def _load_harbor_job(job_dir: Path, out_dir: Path, embed: bool) -> dict:
    result_path = job_dir / "result.json"
    res = json.loads(result_path.read_text(encoding="utf-8")) if result_path.is_file() else {}
    stats = res.get("stats") or {}
    evals = stats.get("evals") or {}
    eval_key = next(iter(evals.keys()), job_dir.name)
    eval_data = evals.get(eval_key) or {}

    trial_names = []
    for bucket in (eval_data.get("reward_stats") or {}).values():
        for names in bucket.values():
            trial_names.extend(names)
    if not trial_names:
        trial_names = sorted(p.name for p in job_dir.iterdir() if p.is_dir() and (p / "verifier").is_dir())
    trial_names = sorted(dict.fromkeys(trial_names))

    trials = []
    for name in trial_names:
        tdir = job_dir / name
        vstats = json.loads((tdir / "verifier" / "stats.json").read_text(encoding="utf-8")) if (tdir / "verifier" / "stats.json").is_file() else {}
        tres = json.loads((tdir / "result.json").read_text(encoding="utf-8")) if (tdir / "result.json").is_file() else {}
        agent_steps, planner_turns, agent_meta, _ = _load_agent_run(tdir / "agent" / "run", out_dir, embed)
        conversation_turns: list[dict] = []
        if not agent_steps:
            conversation_turns, atif_meta = _load_atif_turns(tdir / "agent", out_dir, embed)
            agent_meta = {**atif_meta, **agent_meta}
        recording_frames, rec_meta = _load_server_recording(tdir / "verifier" / "recording", out_dir, embed)
        merged_stats = {**rec_meta, **vstats}
        game = agent_meta.get("game") or rec_meta.get("game") or name.split("__")[0]
        trials.append(
            _build_trial_entry(
                trial_name=name,
                game=game,
                agent_steps=agent_steps,
                planner_turns=planner_turns,
                agent_meta=agent_meta,
                recording_frames=recording_frames,
                stats=merged_stats,
                exception=tres.get("exception_info"),
                conversation_turns=conversation_turns,
            )
        )

    mean_reward = (eval_data.get("metrics") or [{}])[0].get("mean", 0.0)
    return {
        "title": f"Gameplay Viewer — {job_dir.name}",
        "job_name": job_dir.name,
        "eval_key": eval_key,
        "started_at": (res.get("started_at") or "")[:19].replace("T", " "),
        "finished_at": (res.get("finished_at") or "")[:19].replace("T", " "),
        "n_total": res.get("n_total_trials", len(trials)),
        "n_completed": stats.get("n_completed_trials", len(trials)),
        "n_errors": stats.get("n_errored_trials", 0),
        "mean_reward": mean_reward,
        "cost_usd": stats.get("cost_usd"),
        "n_input_tokens": stats.get("n_input_tokens"),
        "n_cache_tokens": stats.get("n_cache_tokens"),
        "trials": trials,
    }


def _load_local_trace(run_dir: Path, out_dir: Path, embed: bool, recordings_root: Path = RECORDINGS_DIR) -> dict:
    agent_steps, planner_turns, agent_meta, question = _load_agent_run(run_dir, out_dir, embed)
    conversation_turns: list[dict] = []
    if not agent_steps:
        conversation_turns, atif_meta = _load_atif_turns(run_dir, out_dir, embed)
        agent_meta = {**atif_meta, **agent_meta}
    recording_frames: list[dict] = []
    rec_meta: dict = {}
    rec_id = _find_recording_id(run_dir, agent_meta)
    if rec_id:
        candidate = recordings_root / rec_id
        try:
            if candidate.is_dir():
                recording_frames, rec_meta = _load_server_recording(candidate, out_dir, embed)
        except OSError:
            pass

    game = agent_meta.get("game") or rec_meta.get("game") or "game"
    trial = _build_trial_entry(
        trial_name=run_dir.name,
        game=game,
        agent_steps=agent_steps,
        planner_turns=planner_turns,
        agent_meta=agent_meta,
        recording_frames=recording_frames,
        stats=rec_meta,
        conversation_turns=conversation_turns,
    )
    pu = agent_meta.get("planner_usage") or {}
    in_tok = (agent_meta.get("input_tokens") or 0) + (pu.get("inputTokens") or 0)
    cache_tok = (agent_meta.get("cached_tokens") or 0) + (pu.get("cachedInputTokens") or 0)
    eval_label = question.get("config") or question.get("model") or " / ".join(
        filter(None, [agent_meta.get("agent_name"), agent_meta.get("model"), f"effort={agent_meta['effort']}" if agent_meta.get("effort") else ""])
    ) or "local trace"
    return {
        "title": f"Trace Viewer — {game} ({run_dir.name})",
        "job_name": f"{game} / {run_dir.name}",
        "eval_key": eval_label,
        "started_at": run_dir.name[:19],
        "finished_at": "",
        "n_total": 1,
        "n_completed": 1,
        "n_errors": 0,
        "mean_reward": trial["performance"],
        "cost_usd": agent_meta.get("cost_usd"),
        "n_input_tokens": in_tok or None,
        "n_cache_tokens": cache_tok or None,
        "trials": [trial],
    }


def _load_local_recording(rec_dir: Path, out_dir: Path, embed: bool) -> dict:
    recording_frames, rec_meta = _load_server_recording(rec_dir, out_dir, embed)
    solver_info = rec_meta.get("solver") or {}
    solver_label = " / ".join(filter(None, [solver_info.get("name"), solver_info.get("main_model")])) or "recording"
    game = rec_meta.get("game") or "game"
    trial = _build_trial_entry(
        trial_name=rec_dir.name,
        game=game,
        agent_steps=[],
        planner_turns=[],
        agent_meta={},
        recording_frames=recording_frames,
        stats=rec_meta,
    )
    return {
        "title": f"Recording Viewer — {game} ({rec_dir.name})",
        "job_name": f"{game} / {rec_dir.name}",
        "eval_key": f"{solver_label}" + (f" • {solver_info['config_string']}" if solver_info.get("config_string") else ""),
        "started_at": rec_dir.name[:15],
        "finished_at": "",
        "n_total": 1,
        "n_completed": 1,
        "n_errors": 0,
        "mean_reward": trial["performance"],
        "cost_usd": None,
        "n_input_tokens": None,
        "n_cache_tokens": None,
        "trials": [trial],
    }


HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root {
    --bg: #0f1218;
    --panel: #171c26;
    --panel-2: #1e2533;
    --border: #2a3345;
    --text: #e6ecf5;
    --muted: #8f9bb3;
    --accent: #58a6ff;
    --green: #3fb950;
    --red: #f85149;
    --amber: #d29922;
    --purple: #bc8cff;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 18px 22px 40px;
    background: var(--bg); color: var(--text);
    font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  }
  header {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 12px; padding-bottom: 14px; border-bottom: 1px solid var(--border); margin-bottom: 16px;
  }
  h1 { margin: 0; font-size: 19px; font-weight: 600; }
  .sub { color: var(--muted); font-size: 12.5px; margin-top: 2px; }
  .job-pills { display: flex; flex-wrap: wrap; gap: 8px; }
  .pill {
    background: var(--panel); border: 1px solid var(--border); border-radius: 999px;
    padding: 4px 11px; font-size: 12px; color: var(--muted);
  }
  .pill strong { color: var(--text); }
  .tabs { display: flex; gap: 8px; margin-bottom: 14px; flex-wrap: wrap; align-items: center; }
  .tab {
    background: var(--panel); border: 1px solid var(--border); color: var(--muted);
    padding: 8px 16px; border-radius: 8px; cursor: pointer; font-weight: 600; font-size: 13.5px;
    display: flex; align-items: center; gap: 8px;
  }
  .tab.active { background: #1d2b44; border-color: var(--accent); color: var(--text); }
  .badge { font-size: 11px; padding: 1px 7px; border-radius: 999px; background: var(--panel-2); }
  .badge.good { background: rgba(63,185,80,.18); color: var(--green); }
  .badge.zero { background: rgba(248,81,73,.16); color: #ff8e88; }
  .mode-switch { margin-left: auto; display: flex; gap: 6px; flex-wrap: wrap; }
  .mode-btn {
    background: var(--panel); border: 1px solid var(--border); color: var(--muted);
    padding: 6px 12px; border-radius: 6px; cursor: pointer; font-size: 12.5px;
  }
  .mode-btn.active { background: var(--panel-2); border-color: var(--accent); color: var(--text); }

  .kpis {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 10px; margin-bottom: 14px;
  }
  .kpi { background: var(--panel); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }
  .kpi .label { font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); }
  .kpi .val { font-size: 18px; font-weight: 700; margin-top: 2px; }
  .kpi .hint { font-size: 11.5px; color: var(--muted); margin-top: 2px; }

  .milestones {
    display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 16px;
    background: var(--panel); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px;
  }
  .ms-title { width: 100%; font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin-bottom: 2px; }
  .ms { font-size: 11.5px; padding: 3px 8px; border-radius: 6px; border: 1px solid var(--border); color: var(--muted); background: var(--bg); }
  .ms.hit { background: rgba(63,185,80,.14); border-color: rgba(63,185,80,.45); color: #8be699; cursor: pointer; }
  .ms.hit:hover { background: rgba(63,185,80,.25); }

  .stage { display: grid; grid-template-columns: minmax(360px, 520px) 1fr; gap: 16px; align-items: start; }
  @media (max-width: 980px) { .stage { grid-template-columns: 1fr; } }

  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 14px; }
  .screen-wrap {
    position: relative; width: 100%; aspect-ratio: 1 / 1; background: #000;
    border-radius: 8px; overflow: hidden; border: 1px solid var(--border);
  }
  .screen-wrap img { width: 100%; height: 100%; display: block; image-rendering: pixelated; }
  .screen-wrap canvas { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
  .screen-caption { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; font-size: 12.5px; color: var(--muted); }
  .screen-caption strong { color: var(--text); }
  .earlier-row { display: flex; gap: 12px; align-items: center; margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--border); }
  .earlier-thumb { width: 112px; height: 112px; border-radius: 6px; overflow: hidden; border: 1px solid var(--border); flex-shrink: 0; background: #000; }
  .earlier-thumb img { width: 100%; height: 100%; display: block; image-rendering: pixelated; }
  .legend { display: flex; flex-wrap: wrap; gap: 10px; font-size: 11.5px; color: var(--muted); margin-top: 8px; }
  .dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 4px; vertical-align: middle; }

  .controls { margin-top: 14px; background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; }
  .scrubber-row { display: flex; align-items: center; gap: 10px; }
  .scrubber-row input[type=range] { flex: 1; accent-color: var(--accent); cursor: pointer; }
  .btn-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 10px; }
  button.ctl { background: var(--panel-2); border: 1px solid var(--border); color: var(--text); padding: 5px 11px; border-radius: 6px; cursor: pointer; font-size: 12.5px; }
  button.ctl:hover { border-color: var(--accent); }
  button.ctl.primary { background: #1f6feb; border-color: #388bfd; }
  select.ctl { background: var(--panel-2); border: 1px solid var(--border); color: var(--text); padding: 5px 8px; border-radius: 6px; font-size: 12.5px; }
  .kbd-hint { margin-left: auto; color: var(--muted); font-size: 11.5px; }

  .section-h { font-size: 11.5px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin: 0 0 8px; }
  .chosen-banner {
    display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
    padding: 10px 12px; border-radius: 8px; background: var(--panel-2); border: 1px solid var(--border); margin-bottom: 12px;
  }
  .chosen-action { font-size: 16px; font-weight: 700; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
  .tag { font-size: 11.5px; padding: 2px 8px; border-radius: 999px; font-weight: 600; }
  .tag.argmax { background: rgba(63,185,80,.18); color: var(--green); }
  .tag.tail { background: rgba(210,153,34,.2); color: #f0be4a; }
  .tag.dropped { background: rgba(248,81,73,.2); color: #ff8e88; }

  .bar-row { display: grid; grid-template-columns: 110px 1fr 52px; gap: 8px; align-items: center; margin-bottom: 6px; font-size: 12.5px; }
  .bar-name { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .bar-track { height: 10px; background: var(--bg); border-radius: 5px; overflow: hidden; border: 1px solid var(--border); }
  .bar-fill { height: 100%; background: var(--accent); border-radius: 4px; }
  .bar-fill.sampled { background: var(--amber); }
  .bar-fill.both { background: var(--green); }
  .bar-pct { text-align: right; color: var(--muted); font-variant-numeric: tabular-nums; }

  .planner-box {
    margin-top: 12px; padding: 10px 12px; border-radius: 8px;
    background: rgba(188,140,255,.08); border: 1px solid rgba(188,140,255,.35);
    font-size: 12.5px; white-space: pre-wrap;
  }
  .meta-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 10px; font-size: 12.5px; color: var(--muted); }
  .meta-grid strong { color: var(--text); }
  .dist-card { margin-top: 16px; }
  .step-table-wrap { max-height: 280px; overflow-y: auto; border: 1px solid var(--border); border-radius: 8px; margin-top: 10px; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th, td { padding: 6px 8px; text-align: left; border-bottom: 1px solid var(--border); }
  th { position: sticky; top: 0; background: var(--panel-2); color: var(--muted); font-weight: 600; }
  tr.step-row { cursor: pointer; }
  tr.step-row:hover { background: rgba(88,166,255,.08); }
  tr.step-row.current { background: rgba(88,166,255,.2); }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
  pre { background: var(--panel-2); border: 1px solid var(--border); border-radius: 6px; padding: 8px; overflow-x: auto; font-size: 11.5px; white-space: pre-wrap; }
</style>
</head>
<body>
<header>
  <div>
    <h1 id="job-name"></h1>
    <div class="sub" id="job-sub"></div>
  </div>
  <div class="job-pills" id="job-pills"></div>
</header>

<div class="tabs" id="tabs"></div>
<div class="kpis" id="kpis"></div>
<div class="milestones" id="milestones"></div>

<div class="stage">
  <div>
    <div class="card">
      <div class="screen-caption">
        <strong id="frame-title">Frame 0</strong>
        <span id="frame-sub"></span>
      </div>
      <div class="screen-wrap">
        <img id="screen-img" alt="game frame">
        <canvas id="overlay" width="384" height="384"></canvas>
      </div>
      <div class="legend" id="overlay-legend" style="display:none">
        <span><span class="dot" style="background:#3fb950"></span>Model top cell (argmax)</span>
        <span><span class="dot" style="background:#f85149"></span>Sampled cell (actual click/move)</span>
        <span><span class="dot" style="background:rgba(88,166,255,.55)"></span>10×10 probability heatmap</span>
      </div>
      <div class="earlier-row" id="earlier-row" style="display:none">
        <div class="earlier-thumb"><img id="earlier-img" alt="earlier frame"></div>
        <div>
          <div class="section-h" style="margin-bottom:4px">Earlier Frame (−0.25 s)</div>
          <div id="earlier-meta" class="sub"></div>
        </div>
      </div>
    </div>

    <div class="controls">
      <div class="scrubber-row">
        <span class="mono" id="idx-label" style="min-width:74px">1 / 1</span>
        <input type="range" id="scrubber" min="0" max="0" value="0">
        <span class="mono" id="time-label" style="min-width:58px; text-align:right">0.0s</span>
      </div>
      <div class="btn-row">
        <button class="ctl" id="btn-first">⏮</button>
        <button class="ctl" id="btn-prev">◀ Prev</button>
        <button class="ctl primary" id="btn-play">▶ Play</button>
        <button class="ctl" id="btn-next">Next ▶</button>
        <button class="ctl" id="btn-last">⏭</button>
        <select class="ctl" id="speed">
          <option value="900">0.5× slow</option>
          <option value="450" selected>1× normal</option>
          <option value="220">2× fast</option>
          <option value="100">4× turbo</option>
        </select>
        <label style="font-size:12px; color:var(--muted); display:flex; align-items:center; gap:5px; cursor:pointer">
          <input type="checkbox" id="toggle-overlay" checked> Show grid overlay
        </label>
        <span class="kbd-hint">Keys: ← / → step, Space play</span>
      </div>
    </div>
  </div>

  <div>
    <div class="card" id="detail-panel"></div>
    <div class="card dist-card">
      <div class="section-h">Action Distribution Across Episode</div>
      <div id="action-dist"></div>
      <div class="section-h" style="margin-top:14px">Timeline Steps (click any row to jump)</div>
      <div class="step-table-wrap">
        <table>
          <thead id="table-head"></thead>
          <tbody id="table-body"></tbody>
        </table>
      </div>
    </div>
  </div>
</div>

<script>
const DATA = __DATA_JSON__;

let currentTrialIdx = 0;
let currentMode = "agent"; // "agent", "conversation", "planner", or "recording"
let currentStepIdx = 0;
let timer = null;

function parseCell(cell) {
  const m = /^x(\d+)_y(\d+)$/.exec(cell || "");
  return m ? [parseInt(m[1], 10) / 100, parseInt(m[2], 10) / 100] : null;
}

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[c]));
}

function availableModes(trial) {
  const modes = [];
  if (trial.agent_steps.length) modes.push("agent");
  if ((trial.conversation_turns || []).length) modes.push("conversation");
  if (trial.planner_turns.length) modes.push("planner");
  if (trial.recording_frames.length) modes.push("recording");
  return modes;
}

function activeItems(trial) {
  if (currentMode === "agent" && trial.agent_steps.length) return trial.agent_steps;
  if (currentMode === "conversation" && (trial.conversation_turns || []).length) return trial.conversation_turns;
  if (currentMode === "planner" && trial.planner_turns.length) return trial.planner_turns;
  if (currentMode === "recording" && trial.recording_frames.length) return trial.recording_frames;
  for (const m of availableModes(trial)) {
    if (m === "agent") return trial.agent_steps;
    if (m === "conversation") return trial.conversation_turns;
    if (m === "planner") return trial.planner_turns;
    if (m === "recording") return trial.recording_frames;
  }
  return [];
}

function renderHeader() {
  document.getElementById("job-name").textContent = DATA.job_name;
  const times = DATA.finished_at ? ` • ${DATA.started_at} → ${DATA.finished_at}` : (DATA.started_at ? ` • ${DATA.started_at}` : "");
  document.getElementById("job-sub").textContent = `${DATA.eval_key}${times}`;
  const pills = [];
  if (DATA.n_total > 1) {
    pills.push(`<span class="pill">Mean perf: <strong>${DATA.mean_reward}</strong></span>`);
    pills.push(`<span class="pill">Trials: <strong>${DATA.n_completed}/${DATA.n_total}</strong> (${DATA.n_errors} errors)</span>`);
  }
  if (DATA.cost_usd != null) pills.push(`<span class="pill">Cost: <strong>$${Number(DATA.cost_usd).toFixed(4)}</strong></span>`);
  if (DATA.n_input_tokens != null) pills.push(`<span class="pill">Input tokens: <strong>${DATA.n_input_tokens.toLocaleString()}</strong> (${(DATA.n_cache_tokens||0).toLocaleString()} cached)</span>`);
  document.getElementById("job-pills").innerHTML = pills.join("");
}

function renderTabs() {
  const el = document.getElementById("tabs");
  const trial = DATA.trials[currentTrialIdx];
  const hasAgent = trial.agent_steps.length > 0;
  const hasConv = (trial.conversation_turns || []).length > 0;
  const hasPlanner = trial.planner_turns.length > 0;
  const hasRec = trial.recording_frames.length > 0;
  const modes = availableModes(trial);
  if (modes.length && !modes.includes(currentMode)) currentMode = modes[0];

  let html = DATA.trials.map((t, i) => {
    const cls = t.score > 0 ? "good" : "zero";
    return `<button class="tab ${i === currentTrialIdx ? "active" : ""}" onclick="selectTrial(${i})">
      ${escapeHtml(t.game.toUpperCase())}
      <span class="badge ${cls}">score ${t.score} • performance ${t.performance}</span>
    </button>`;
  }).join("");

  html += `<div class="mode-switch">
    ${hasAgent ? `<button class="mode-btn ${currentMode==="agent"?"active":""}" onclick="setMode('agent')">Model Steps (${trial.agent_steps.length})</button>` : ""}
    ${hasConv ? `<button class="mode-btn ${currentMode==="conversation"?"active":""}" onclick="setMode('conversation')">Agent Turns (${trial.conversation_turns.length})</button>` : ""}
    ${hasPlanner ? `<button class="mode-btn ${currentMode==="planner"?"active":""}" onclick="setMode('planner')">Planner Turns (${trial.planner_turns.length})</button>` : ""}
    ${hasRec ? `<button class="mode-btn ${currentMode==="recording"?"active":""}" onclick="setMode('recording')">Server Recording (${trial.recording_frames.length})</button>` : ""}
  </div>`;
  el.innerHTML = html;
}

function renderKPIs(t) {
  const s = t.stats_summary;
  const meta = t.agent_meta || {};
  const conv = t.conversation_turns || [];
  const cards = [
    { l: "Performance", v: t.performance, h: `Raw score: ${t.score}` },
    { l: "Duration", v: `${(t.frames / 24).toFixed(1)} s`, h: `${t.frames} frames` },
    { l: "Steps", v: t.agent_steps.length || conv.length || t.recording_frames.length, h: meta.cost_usd != null ? `Cost: $${Number(meta.cost_usd).toFixed(4)}` : `${t.late_frames} late frames` },
  ];
  if (conv.length) {
    const nCalls = conv.reduce((acc, c) => acc + (c.tool_calls || []).length, 0);
    cards.push({ l: "Tool Calls", v: nCalls, h: meta.model || "conversation turns" });
  }
  if (s.lat_1call || s.lat_2call) {
    cards.push({ l: "1-Call Latency", v: s.lat_1call ? `${s.lat_1call.p50} ms` : "—", h: s.lat_1call ? `p95 ${s.lat_1call.p95} ms • max ${s.lat_1call.max} ms` : "no 1-call steps" });
    cards.push({ l: "2-Call Latency", v: s.lat_2call ? `${s.lat_2call.p50} ms` : "—", h: s.lat_2call ? `p95 ${s.lat_2call.p95} ms • max ${s.lat_2call.max} ms` : "no click/move steps" });
  }
  if (s.frame_age) {
    cards.push({ l: "Frame Age", v: `${s.frame_age.p50} f`, h: `p95 ${s.frame_age.p95} f • max ${s.frame_age.max} f (${(s.frame_age.max/24).toFixed(2)}s)` });
  }
  if (s.argmax_action_rate) {
    cards.push({ l: "Argmax Picked", v: s.argmax_action_rate, h: s.argmax_where_rate ? `where argmax: ${s.argmax_where_rate}` : "action sampling vs top-1" });
  }
  if (t.planner_turns.length) {
    const acc = t.planner_turns.filter(p => p.status === "accepted").length;
    cards.push({ l: "Planner Turns", v: `${acc} / ${t.planner_turns.length}`, h: "accepted planner updates" });
  }
  document.getElementById("kpis").innerHTML = cards.map(c =>
    `<div class="kpi"><div class="label">${c.l}</div><div class="val">${c.v}</div><div class="hint">${c.h}</div></div>`
  ).join("");
}

function renderMilestones(t) {
  const entries = Object.entries(t.milestones || {});
  if (!entries.length) { document.getElementById("milestones").style.display = "none"; return; }
  document.getElementById("milestones").style.display = "flex";
  document.getElementById("milestones").innerHTML =
    `<div class="ms-title">Milestones (click green badges to jump to frame)</div>` +
    entries.map(([k, v]) => {
      if (v != null) {
        return `<span class="ms hit" onclick="jumpToFrame(${v})">✓ ${escapeHtml(k)} @ f${v} (${(v/24).toFixed(1)}s)</span>`;
      }
      return `<span class="ms">✗ ${escapeHtml(k)}</span>`;
    }).join("");
}

function renderActionDist(t) {
  const counts = t.stats_summary.action_counts || [];
  const el = document.getElementById("action-dist");
  if (!counts.length) { el.innerHTML = `<div class="sub">No model action counts recorded.</div>`; return; }
  const maxC = counts[0][1];
  el.innerHTML = counts.map(([name, c]) => {
    const pct = Math.round((c / maxC) * 100);
    return `<div class="bar-row">
      <div class="bar-name">${escapeHtml(name)}</div>
      <div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>
      <div class="bar-pct">${c}</div>
    </div>`;
  }).join("");
}

function renderTable(t) {
  const items = activeItems(t);
  const head = document.getElementById("table-head");
  const body = document.getElementById("table-body");
  if (currentMode === "agent" && t.agent_steps.length) {
    head.innerHTML = `<tr><th>#</th><th>Frame</th><th>Chosen</th><th>Top-1</th><th>Latency</th><th>Age</th></tr>`;
    body.innerHTML = items.map((s, i) => {
      const chosen = s.cell ? `${s.option} ${s.cell}` : (s.option || "—");
      const top1 = s.top_actions[0] ? `${s.top_actions[0][0]} (${(s.top_actions[0][1]*100).toFixed(0)}%)` : "—";
      const status = s.executed === false ? " ⚠" : "";
      return `<tr class="step-row ${i===currentStepIdx?"current":""}" id="row-${i}" onclick="goTo(${i})">
        <td class="mono">${s.step}</td>
        <td class="mono">f${s.acted_frame ?? s.screen_frame}</td>
        <td class="mono">${escapeHtml(chosen)}${status}</td>
        <td class="mono" style="color:var(--muted)">${escapeHtml(top1)}</td>
        <td class="mono">${s.latency_ms}ms</td>
        <td class="mono">${s.frame_age ?? "—"}f</td>
      </tr>`;
    }).join("");
  } else if (currentMode === "conversation" && (t.conversation_turns || []).length) {
    head.innerHTML = `<tr><th>#</th><th>Role</th><th>Frame</th><th>Tools</th><th>Summary</th></tr>`;
    body.innerHTML = items.map((c, i) => {
      const tools = (c.tool_calls || []).map(tc => tc.name).join(", ") || "—";
      const summary = (c.message || c.obs_text || c.reasoning || "").replace(/\s+/g, " ").slice(0, 85);
      return `<tr class="step-row ${i===currentStepIdx?"current":""}" id="row-${i}" onclick="goTo(${i})">
        <td class="mono">${c.turn}</td>
        <td class="mono">${escapeHtml(c.source)}</td>
        <td class="mono">${c.frame != null ? "f" + c.frame : "—"}</td>
        <td class="mono">${escapeHtml(tools)}</td>
        <td style="color:var(--muted)">${escapeHtml(summary)}</td>
      </tr>`;
    }).join("");
  } else if (currentMode === "planner" && t.planner_turns.length) {
    head.innerHTML = `<tr><th>Turn</th><th>Frames</th><th>Status</th><th>Latency</th><th>Priority / Note</th></tr>`;
    body.innerHTML = items.map((p, i) => {
      const summary = p.advice ? (p.advice.guidance || p.advice.goal || p.advice.priority || p.advice.strategy || Object.values(p.advice).find(Boolean) || "") : (p.error || p.status || "");
      return `<tr class="step-row ${i===currentStepIdx?"current":""}" id="row-${i}" onclick="goTo(${i})">
        <td class="mono">P${p.turn}${p.revision != null ? " (r"+p.revision+")" : ""}</td>
        <td class="mono">f${p.source_frame}→f${p.answered_frame}</td>
        <td class="mono">${escapeHtml(p.status)}</td>
        <td class="mono">${(p.latency_ms/1000).toFixed(2)}s</td>
        <td style="color:var(--muted)">${escapeHtml(summary).slice(0, 90)}</td>
      </tr>`;
    }).join("");
  } else {
    head.innerHTML = `<tr><th>#</th><th>Frame</th><th>Time</th><th>Score</th><th>Actions</th></tr>`;
    body.innerHTML = items.map((f, i) => {
      const actStr = f.actions.map(a => a.notes || JSON.stringify(a.action)).join(" | ").slice(0, 75);
      return `<tr class="step-row ${i===currentStepIdx?"current":""}" id="row-${i}" onclick="goTo(${i})">
        <td class="mono">${i+1}</td>
        <td class="mono">f${f.frame}</td>
        <td class="mono">${(f.frame/24).toFixed(1)}s</td>
        <td class="mono">${f.score}</td>
        <td style="color:var(--muted)">${escapeHtml(actStr)}</td>
      </tr>`;
    }).join("");
  }
}

function drawOverlay(step) {
  const canvas = document.getElementById("overlay");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const show = document.getElementById("toggle-overlay").checked;
  const hasWhere = currentMode === "agent" && step && step.where_grid && Object.keys(step.where_grid).length > 0;
  document.getElementById("overlay-legend").style.display = hasWhere ? "flex" : "none";
  if (!show || !hasWhere) return;

  const W = canvas.width, H = canvas.height, cellW = W / 10, cellH = H / 10;
  ctx.strokeStyle = "rgba(255,255,255,0.12)";
  ctx.lineWidth = 1;
  for (let i = 1; i < 10; i++) {
    ctx.beginPath(); ctx.moveTo(i * cellW, 0); ctx.lineTo(i * cellW, H); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(0, i * cellH); ctx.lineTo(W, i * cellH); ctx.stroke();
  }
  const maxP = Math.max(...Object.values(step.where_grid), 0.01);
  for (const [cell, p] of Object.entries(step.where_grid)) {
    const pos = parseCell(cell);
    if (!pos) continue;
    const x = Math.floor(pos[0] * 10) * cellW;
    const y = Math.floor(pos[1] * 10) * cellH;
    const alpha = Math.min(0.62, 0.1 + 0.55 * (p / maxP));
    ctx.fillStyle = `rgba(88, 166, 255, ${alpha.toFixed(2)})`;
    ctx.fillRect(x + 1, y + 1, cellW - 2, cellH - 2);
  }
  const am = parseCell(step.argmax_cell);
  if (am) {
    const cx = am[0] * W, cy = am[1] * H;
    ctx.strokeStyle = "#3fb950";
    ctx.lineWidth = 3;
    ctx.strokeRect(Math.floor(am[0] * 10) * cellW + 2, Math.floor(am[1] * 10) * cellH + 2, cellW - 4, cellH - 4);
    ctx.beginPath(); ctx.arc(cx, cy, 5, 0, Math.PI * 2); ctx.fillStyle = "#3fb950"; ctx.fill();
  }
  const sm = parseCell(step.cell);
  if (sm) {
    const cx = sm[0] * W, cy = sm[1] * H;
    ctx.strokeStyle = "#f85149";
    ctx.lineWidth = 2.5;
    ctx.beginPath(); ctx.arc(cx, cy, 11, 0, Math.PI * 2); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(cx - 15, cy); ctx.lineTo(cx + 15, cy); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(cx, cy - 15); ctx.lineTo(cx, cy + 15); ctx.stroke();
  }
}

function renderFrame() {
  const t = DATA.trials[currentTrialIdx];
  const items = activeItems(t);
  if (!items.length) {
    document.getElementById("detail-panel").innerHTML = `<div class="sub">No steps or turns recorded.</div>`;
    return;
  }
  currentStepIdx = Math.max(0, Math.min(items.length - 1, currentStepIdx));

  const scrubber = document.getElementById("scrubber");
  scrubber.max = Math.max(0, items.length - 1);
  scrubber.value = currentStepIdx;
  document.getElementById("idx-label").textContent = `${currentStepIdx + 1} / ${items.length}`;

  document.querySelectorAll("tr.step-row.current").forEach(r => r.classList.remove("current"));
  const curRow = document.getElementById(`row-${currentStepIdx}`);
  if (curRow) curRow.classList.add("current");

  const detail = document.getElementById("detail-panel");
  const earlierRow = document.getElementById("earlier-row");

  if (currentMode === "agent" && t.agent_steps.length) {
    const s = items[currentStepIdx];
    const f = s.screen_frame ?? 0;
    document.getElementById("time-label").textContent = `${(f / 24).toFixed(1)}s`;
    document.getElementById("frame-title").textContent = `Step ${s.step} — Screen frame ${s.screen_frame}`;
    document.getElementById("frame-sub").textContent = `Acted at f${s.acted_frame} (${s.latency_ms} ms, age ${s.frame_age}f)`;
    document.getElementById("screen-img").src = s.screen_img || "";
    if (s.earlier_img) {
      earlierRow.style.display = "flex";
      document.getElementById("earlier-img").src = s.earlier_img;
      document.getElementById("earlier-meta").textContent = `Frame ${s.earlier_frame} (${(s.earlier_frame/24).toFixed(2)}s) → Screen frame ${s.screen_frame} (${(s.screen_frame/24).toFixed(2)}s)`;
    } else {
      earlierRow.style.display = "none";
    }
    drawOverlay(s);

    const chosen = s.cell ? `${s.option} at ${s.cell}` : s.option;
    const isArgmax = s.option === s.argmax_action;
    const tagHtml = s.executed === false
      ? `<span class="tag dropped">DISCARDED: ${escapeHtml(s.dropped_reason)}</span>`
      : isArgmax
        ? `<span class="tag argmax">argmax (${(s.option_p*100).toFixed(1)}%)</span>`
        : `<span class="tag tail">tail sample (${(s.option_p*100).toFixed(1)}% vs top ${(s.top_actions[0]?.[1]*100||0).toFixed(1)}%)</span>`;

    const actionBars = s.top_actions.map(([k, p]) => {
      const cls = k === s.option && k === s.argmax_action ? "both" : k === s.option ? "sampled" : "";
      return `<div class="bar-row">
        <div class="bar-name">${escapeHtml(k)}${k === s.option ? " ★" : ""}</div>
        <div class="bar-track"><div class="bar-fill ${cls}" style="width:${Math.round(p*100)}%"></div></div>
        <div class="bar-pct">${(p*100).toFixed(1)}%</div>
      </div>`;
    }).join("");

    let whereHtml = "";
    if (s.top_where.length) {
      const wArgmax = s.cell === s.argmax_cell;
      const wTag = wArgmax
        ? `<span class="tag argmax">where argmax (${(s.cell_p*100).toFixed(1)}%)</span>`
        : `<span class="tag tail">sampled ${escapeHtml(s.cell)} (${(s.cell_p*100).toFixed(1)}%) ≠ top ${escapeHtml(s.argmax_cell)} (${(s.top_where[0][1]*100).toFixed(1)}%)</span>`;
      const whereBars = s.top_where.map(([k, p]) => {
        const cls = k === s.cell && k === s.argmax_cell ? "both" : k === s.cell ? "sampled" : "";
        return `<div class="bar-row">
          <div class="bar-name">${escapeHtml(k)}${k===s.cell?" ★":""}</div>
          <div class="bar-track"><div class="bar-fill ${cls}" style="width:${Math.round(p*100)}%"></div></div>
          <div class="bar-pct">${(p*100).toFixed(1)}%</div>
        </div>`;
      }).join("");
      whereHtml = `<div class="section-h" style="margin-top:14px">Where Probabilities (10×10 Grid) ${wTag}</div>${whereBars}`;
    }

    const plannerHtml = s.planner_text
      ? `<div class="planner-box"><div class="section-h" style="color:var(--purple); margin-bottom:4px">Active Planner Advice (rev ${s.planner_revision})</div>${escapeHtml(s.planner_text)}</div>`
      : "";

    detail.innerHTML = `
      <div class="section-h">Chosen Decision</div>
      <div class="chosen-banner"><span class="chosen-action">${escapeHtml(chosen)}</span>${tagHtml}</div>
      <div class="section-h">Top Action Probabilities</div>
      ${actionBars}
      ${whereHtml}
      <div class="meta-grid">
        <div>Holding: <strong>${escapeHtml(s.holding)}</strong></div>
        <div>Cursor: <strong>${escapeHtml(s.cursor)}</strong></div>
        <div>Latency: <strong>${s.latency_ms} ms</strong></div>
        <div>Frame Age: <strong>${s.frame_age} frames (${((s.frame_age||0)/24).toFixed(2)}s)</strong></div>
      </div>
      ${plannerHtml}
    `;
  } else if (currentMode === "conversation" && (t.conversation_turns || []).length) {
    const c = items[currentStepIdx];
    earlierRow.style.display = "none";
    document.getElementById("time-label").textContent = c.frame != null ? `${(c.frame / 24).toFixed(1)}s` : "—";
    document.getElementById("frame-title").textContent = `Turn ${c.turn} (${c.source})` + (c.frame != null ? ` — Frame ${c.frame}` : "");
    document.getElementById("frame-sub").textContent = c.model || c.timestamp || "";
    document.getElementById("screen-img").src = c.img || "";
    drawOverlay(null);
    const m = c.metrics;
    const tokTag = m ? `<span class="tag argmax">${(m.prompt_tokens||0).toLocaleString()} in (${(m.cached_tokens||0).toLocaleString()} cached) • ${(m.completion_tokens||0).toLocaleString()} out</span>` : "";
    const reasonHtml = c.reasoning
      ? `<div class="planner-box"><div class="section-h" style="color:var(--purple); margin-bottom:4px">Reasoning</div>${escapeHtml(c.reasoning)}</div>`
      : "";
    const msgHtml = c.message
      ? `<div class="section-h" style="margin-top:12px">Message</div><pre>${escapeHtml(c.message)}</pre>`
      : "";
    const toolsHtml = (c.tool_calls || []).length
      ? `<div class="section-h" style="margin-top:12px">Tool Calls (${c.tool_calls.length})</div>` +
        c.tool_calls.map(tc => `<div style="margin-bottom:8px"><div class="mono" style="color:var(--accent); margin-bottom:4px">${escapeHtml(tc.name)}</div><pre>${escapeHtml(JSON.stringify(tc.arguments, null, 2))}</pre></div>`).join("")
      : "";
    const obsHtml = c.obs_text
      ? `<div class="section-h" style="margin-top:12px">Observation</div><pre>${escapeHtml(c.obs_text)}</pre>`
      : "";
    detail.innerHTML = `
      <div class="section-h">Agent Conversation Turn ${c.turn}</div>
      <div class="chosen-banner"><span class="chosen-action">${escapeHtml(c.source)}</span>${tokTag}</div>
      ${reasonHtml}
      ${msgHtml}
      ${toolsHtml}
      ${obsHtml}
    `;
  } else if (currentMode === "planner" && t.planner_turns.length) {
    const p = items[currentStepIdx];
    earlierRow.style.display = "none";
    document.getElementById("time-label").textContent = `${((p.source_frame ?? 0) / 24).toFixed(1)}s`;
    document.getElementById("frame-title").textContent = `Planner Turn ${p.turn} — Source frame ${p.source_frame}`;
    document.getElementById("frame-sub").textContent = `Answered at f${p.answered_frame} (${(p.latency_ms/1000).toFixed(2)} s)`;
    document.getElementById("screen-img").src = p.img || "";
    drawOverlay(null);
    const statusCls = p.status === "accepted" ? "argmax" : (p.status === "stale" ? "tail" : "dropped");
    const advFields = p.advice
      ? Object.entries(p.advice).filter(([, v]) => v != null && v !== "").map(([k, v]) => `<strong>${escapeHtml(k)}:</strong> ${escapeHtml(v)}`).join("\n")
      : "";
    const advHtml = p.advice
      ? `<div class="planner-box"><div class="section-h" style="color:var(--purple); margin-bottom:4px">Advice${p.revision != null ? " (rev "+p.revision+")" : ""}</div>${advFields}</div>`
      : `<div class="sub">${escapeHtml(p.error || p.status)}</div>`;
    detail.innerHTML = `
      <div class="section-h">Planner Turn ${p.turn}</div>
      <div class="chosen-banner">
        <span class="chosen-action">f${p.source_frame} → f${p.answered_frame}</span>
        <span class="tag ${statusCls}">${escapeHtml(p.status)} (${(p.latency_ms/1000).toFixed(2)}s)</span>
      </div>
      ${advHtml}
      ${p.prompt ? `<details style="margin-top:12px"><summary class="sub" style="cursor:pointer">Planner turn prompt</summary><pre>${escapeHtml(p.prompt)}</pre></details>` : ""}
    `;
  } else {
    const f = items[currentStepIdx];
    earlierRow.style.display = "none";
    document.getElementById("time-label").textContent = `${(f.frame / 24).toFixed(1)}s`;
    document.getElementById("frame-title").textContent = `Server Recording — Frame ${f.frame}`;
    document.getElementById("frame-sub").textContent = `Score: ${f.score}${f.done ? " (DONE)" : ""}`;
    document.getElementById("screen-img").src = f.img;
    drawOverlay(null);
    const actsHtml = f.actions.length
      ? f.actions.map(a => `<div style="padding:6px 8px; background:var(--panel-2); border-radius:6px; margin-bottom:6px; font-size:12px">
          <div class="mono" style="color:var(--accent)">f${a.frame}: ${escapeHtml(JSON.stringify(a.action))}</div>
          ${a.notes ? `<div style="color:var(--muted); margin-top:2px">${escapeHtml(a.notes)}</div>` : ""}
        </div>`).join("")
      : `<div class="sub">No actions logged before next kept frame.</div>`;
    detail.innerHTML = `
      <div class="section-h">Server State at Frame ${f.frame}</div>
      <div class="chosen-banner"><span class="chosen-action">Score: ${f.score}</span></div>
      <div class="section-h">Actions Applied After This Frame</div>
      ${actsHtml}
    `;
  }
}

function selectTrial(i) { stopPlay(); currentTrialIdx = i; currentStepIdx = 0; renderAll(); }
function setMode(m) { stopPlay(); currentMode = m; currentStepIdx = 0; renderAll(); }
function goTo(i) { currentStepIdx = i; renderFrame(); }
function jumpToFrame(frameNum) {
  const t = DATA.trials[currentTrialIdx];
  const items = activeItems(t);
  let best = 0, bestDist = Infinity;
  items.forEach((it, idx) => {
    const f = currentMode === "agent" ? (it.acted_frame ?? it.screen_frame ?? 0)
      : currentMode === "conversation" ? (it.frame ?? 0)
      : currentMode === "planner" ? (it.source_frame ?? 0)
      : it.frame;
    const d = Math.abs(f - frameNum);
    if (d < bestDist) { bestDist = d; best = idx; }
  });
  goTo(best);
  const row = document.getElementById(`row-${best}`);
  if (row) row.scrollIntoView({ block: "center", behavior: "smooth" });
}
function stopPlay() {
  if (timer) { clearInterval(timer); timer = null; }
  document.getElementById("btn-play").textContent = "▶ Play";
}
function togglePlay() {
  if (timer) { stopPlay(); return; }
  const items = activeItems(DATA.trials[currentTrialIdx]);
  if (currentStepIdx >= items.length - 1) currentStepIdx = 0;
  document.getElementById("btn-play").textContent = "⏸ Pause";
  const delay = parseInt(document.getElementById("speed").value, 10);
  timer = setInterval(() => {
    const len = activeItems(DATA.trials[currentTrialIdx]).length;
    if (currentStepIdx >= len - 1) { stopPlay(); return; }
    currentStepIdx++;
    renderFrame();
  }, delay);
}

function renderAll() {
  const t = DATA.trials[currentTrialIdx];
  renderTabs();
  renderKPIs(t);
  renderMilestones(t);
  renderActionDist(t);
  renderTable(t);
  renderFrame();
}

document.getElementById("scrubber").addEventListener("input", e => { stopPlay(); goTo(parseInt(e.target.value, 10)); });
document.getElementById("btn-first").addEventListener("click", () => { stopPlay(); goTo(0); });
document.getElementById("btn-prev").addEventListener("click", () => { stopPlay(); goTo(currentStepIdx - 1); });
document.getElementById("btn-next").addEventListener("click", () => { stopPlay(); goTo(currentStepIdx + 1); });
document.getElementById("btn-last").addEventListener("click", () => { stopPlay(); goTo(activeItems(DATA.trials[currentTrialIdx]).length - 1); });
document.getElementById("btn-play").addEventListener("click", togglePlay);
document.getElementById("speed").addEventListener("change", () => { if (timer) { stopPlay(); togglePlay(); } });
document.getElementById("toggle-overlay").addEventListener("change", renderFrame);
document.addEventListener("keydown", e => {
  if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
  if (e.key === "ArrowLeft") { e.preventDefault(); stopPlay(); goTo(currentStepIdx - 1); }
  else if (e.key === "ArrowRight") { e.preventDefault(); stopPlay(); goTo(currentStepIdx + 1); }
  else if (e.key === " ") { e.preventDefault(); togglePlay(); }
});

renderHeader();
renderAll();
</script>
</body>
</html>
"""


def _detect_kind(path: Path) -> tuple[str, Path]:
    """Identify whether `path` is a Harbor job, a solver trace, or a server recording."""
    if path.is_file() and path.name == "result.json":
        return "job", path.parent
    if not path.is_dir():
        raise FileNotFoundError(f"path not found: {path}")
    if (path / "result.json").is_file() or any((p / "verifier").is_dir() for p in path.iterdir() if p.is_dir()):
        return "job", path
    if (path / "steps.jsonl").is_file() or (path / "question.json").is_file() or (path / "trajectory.json").is_file():
        return "trace", path
    if (path / "frames.jsonl").is_file() and (path / "frames").is_dir():
        return "recording", path
    raise ValueError(f"unrecognized recording/trace/job directory: {path}")


def render(
    path: Path | str,
    out_html: Path | str | None = None,
    *,
    embed_images: bool = False,
    recordings_root: Path = RECORDINGS_DIR,
) -> Path:
    """Render a Harbor job, solver trace, or server recording into an interactive HTML viewer."""
    kind, root = _detect_kind(Path(path).resolve())
    default_name = "trace.html" if kind == "trace" else "viewer.html"
    target = Path(out_html).resolve() if out_html else (root / default_name)

    if kind == "job":
        payload = _load_harbor_job(root, target.parent, embed_images)
    elif kind == "trace":
        payload = _load_local_trace(root, target.parent, embed_images, recordings_root=recordings_root)
    else:
        payload = _load_local_recording(root, target.parent, embed_images)

    html = HTML_TEMPLATE.replace("__TITLE__", payload["title"]).replace(
        "__DATA_JSON__", json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render a Harbor job, local solver trace, or game server recording to interactive HTML."
    )
    parser.add_argument("path", help="path to a Harbor job (or result.json), solver trace folder, or server recording")
    parser.add_argument("--out", help="output HTML file path (defaults to viewer.html or trace.html inside the folder)")
    parser.add_argument("--embed-images", action="store_true", help="inline PNGs as base64 data URLs")
    args = parser.parse_args(argv)
    written = render(Path(args.path), Path(args.out) if args.out else None, embed_images=args.embed_images)
    print(f"viewer: {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
