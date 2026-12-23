"""Upload a job again as a new job, when its first upload is stuck, as harbor/README.md says under "Uploading a job again".

    uv run python harbor/reupload_job.py jobs/<job> [<new name>]   # copy it to jobs/<new name>, or jobs/<job>-reupload
    uv run python harbor/reupload_job.py --rows jobs/<new name>    # after the upload, point the leaderboard files at it

The copy has every file of the job but the .harbor-upload/ folders, its upload archives, which prepare_upload.py builds again.
It gets its new name, a new job id and a new id for each trial, since the Hub knows a job and a trial by its id and would take
the copy for the old one. Its reupload.json pairs each old id with its new one.
With --rows, each old id in harbor/leaderboard-rows.yaml and leaderboard/rows.json becomes the new one, so the rows keep their
trials, performance and cost, and link to the new job.
"""

import json
import shutil
import sys
import uuid
from pathlib import Path

ROWS = ("harbor/leaderboard-rows.yaml", "leaderboard/rows.json")


def copy(src: Path, name: str) -> None:
    dst = src.parent / name
    if dst.exists():
        sys.exit(f"{dst} is already there")
    old_name = json.loads((src / "config.json").read_text())["job_name"]
    ids = {json.loads((src / "result.json").read_text())["id"]: str(uuid.uuid4())}
    for result in sorted(src.glob("*/result.json")):
        ids[json.loads(result.read_text())["id"]] = str(uuid.uuid4())
    names = {f'"job_name": "{old_name}"': f'"job_name": "{name}"'}
    for old in {src.name, old_name}:
        names[f'"jobs/{old}"'] = f'"jobs/{name}"'
        names[f"/jobs/{old}/"] = f"/jobs/{name}/"
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".harbor-upload"))
    files = [dst / "config.json", dst / "result.json"]
    files += [p.parent / f for p in sorted(dst.glob("*/result.json")) for f in ("config.json", "result.json")]
    for path in files:
        text = path.read_text()
        for old, new in {**ids, **names}.items():
            text = text.replace(old, new)
        json.loads(text)
        path.write_text(text)
    left = [str(p) for p in dst.rglob("*.json") if p.is_file() and any(old in p.read_text(errors="ignore") for old in ids)]
    if left:
        sys.exit(f"old ids still in {left}")
    (dst / "reupload.json").write_text(json.dumps({"from": src.name, "ids": ids}, indent=1) + "\n")
    print(f"{dst}: job {ids[next(iter(ids))]}, {len(ids) - 1} trials with new ids, in place of {src.name}")


def rows(dst: Path) -> None:
    ids = json.loads((dst / "reupload.json").read_text())["ids"]
    for name in ROWS:
        path = Path(name)
        text = path.read_text()
        count = sum(text.count(old) for old in ids)
        for old, new in ids.items():
            text = text.replace(old, new)
        path.write_text(text)
        print(f"{name}: {count} old ids replaced")


if __name__ == "__main__":
    if sys.argv[1] == "--rows":
        rows(Path(sys.argv[2]))
    else:
        src = Path(sys.argv[1].rstrip("/"))
        copy(src, sys.argv[2] if len(sys.argv) > 2 else f"{src.name}-reupload")
