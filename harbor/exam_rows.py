"""Write an agent's row on the site's leaderboard, leaderboard/rows.json, from the games it played in one sitting of the
exam, https://quickgamebench.com/exam/: for an agent with no Harbor task, as Skydive, which cannot be scripted reliably,
has none.

    uv run python harbor/exam_rows.py <agent> <model> <name entered on the exam> <sitting id, or its start> [--and]
    uv run python harbor/exam_rows.py openai-skydive gpt-6.1-terra Skydive ef6cb2f1
    uv run python harbor/exam_rows.py openai-skydive gpt-6.1-terra Skydive-2 b64d6912 --and

The games are read from the logging endpoint, https://recordings.quickgamebench.com, through
leaderboard/humans/rows.py's fetched. Each game counts once, its first attempt in the sitting, since reloading the exam
is not allowed: a game a reload cut short scores 0, as an unfinished game does on Harbor. Each finished game has its
performance worked out again by its game's performance.js as it is now, from the result its recording keeps, through
games/performance_of.mjs, as rescore_rows.py does for every row. Each game links to its recording on the site,
https://quickgamebench.com/recordings/?id=<id>, with its actions, as its trace, and the row to the team view, where its
games are listed. Listing them needs the team's passcode, in RECORDINGS_PASSCODE, as rows.py does.
The row takes the place of the agent's own, and the rows are ranked again as leaderboard_rows.py ranks them. With --and,
the sitting is another play of the games, kept beside the row's plays so far rather than in their place, as replace_rows.py's
--and keeps a job's: each game then lists its plays, each with its trace, and its performance is their mean, linking to
the first, as leaderboard_rows.py writes a game with several plays. The agent
belongs in SITE_ONLY in leaderboard_rows.py, so the row is on the site alone, and the scripts that write rows.json keep it.
"""

import importlib.util
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "leaderboard" / "rows.json"
_humans = importlib.util.spec_from_file_location("humans_rows", ROOT / "leaderboard" / "humans" / "rows.py")
humans = importlib.util.module_from_spec(_humans)
_humans.loader.exec_module(humans)
RECORDINGS = humans.PAGES  # the site's page of recordings, which each game of a row from the exam links to


def scored(recordings: list[str]) -> dict[str, float]:
    """Each recording's performance, by its address on the site: its game's performance.js as it is now on the result it
    keeps, and 0 for a game that did not finish."""
    metas = list(ThreadPoolExecutor(8).map(lambda page: humans.fetched(f"/games/{humans.game_of(page)}/meta.json"), recordings))
    finished = [(page, meta) for page, meta in zip(recordings, metas) if meta.get("done")]
    lines = "".join(json.dumps({"game": meta["game"], "result": {k: v for k, v in (meta.get("result") or meta).items()
                                                                 if k in ("score", "frames", "milestones", "latency", "gameplay")}}) + "\n"
                    for _, meta in finished)
    out = subprocess.run(["node", str(ROOT / "games" / "performance_of.mjs")], input=lines, capture_output=True, text=True, check=True).stdout.split()
    performance = {page: float(value) for (page, _), value in zip(finished, out)}
    return {page: performance.get(page, 0.0) for page in recordings}


def main() -> None:
    keep = "--and" in sys.argv[1:]
    agent, model, name, sitting = [arg for arg in sys.argv[1:] if arg != "--and"][:4]
    played = [game for game in humans.fetched("/games") if game.get("username") == name]
    metas = list(ThreadPoolExecutor(8).map(lambda game: humans.fetched(f"/games/{game['id']}/meta.json"), played))
    first = {}  # each game's first attempt in the sitting
    for meta in sorted((m for m in metas if str(m.get("exam", "")).startswith(sitting)), key=lambda m: m["started"]):
        first.setdefault(humans.RENAMED.get(meta["game"], meta["game"]), meta)
    if not first:
        sys.exit(f"no games of {name} in a sitting starting {sitting}")
    order = json.loads((ROOT / "games" / "index.json").read_text())["games"]
    pages = {game: humans.recording(first[game]["id"]) for game in order if game in first}
    performance = scored(list(pages.values()))
    sat = {game: {"performance": round(performance[page], 3), "trace": page} for game, page in pages.items()}
    site = json.loads(SITE.read_text())
    # Each game's plays: the row's so far, with --and, and the sitting's.
    before = next((r["games"] for r in site["rows"] if r["agent"] == agent), {}) if keep else {}
    plays = {}
    for game in order:
        kept = before[game].get("plays", [before[game]]) if game in before else []
        each = [{k: v for k, v in played.items() if k in ("performance", "trace")} for played in kept] + ([sat[game]] if game in sat else [])
        if each:
            plays[game] = each
    means = {game: sum(play["performance"] for play in each) / len(each) for game, each in plays.items()}
    games = {game: each[0] if len(each) == 1 else {"performance": round(means[game], 3), "trace": each[0]["trace"], "plays": each}
             for game, each in plays.items()}
    row = {"agent": agent, "model": model, "type": "reasoning", "trials": f"{RECORDINGS}?all",
           "performance": round(sum(means.values()) / len(means), 3), "cost": None, "games": games}
    # Ranked by performance, rows with the same performance sharing a rank, as leaderboard_rows.py ranks them.
    rows = sorted([r for r in site["rows"] if r["agent"] != agent] + [row], key=lambda r: -r["performance"])
    for r in rows:
        r["rank"] = 1 + sum(other["performance"] > r["performance"] for other in rows)
    SITE.write_text(json.dumps({**site, "rows": rows}, indent=1) + "\n")
    for game, result in games.items():
        meta = first.get(game, {})
        print(f"{game:15} {result['performance']:5}  {', '.join(str(play['performance']) for play in result.get('plays', [result])):18}"
              f"{'' if meta.get('done') else 'cut short, so 0  '}{sat[game]['trace'] if game in sat else 'not in this sitting'}")
    print(f"{agent} {model}: {row['performance']} over {len(games)} games, rank {next(r['rank'] for r in rows if r['agent'] == agent)} of {len(rows)}")


if __name__ == "__main__":
    main()
