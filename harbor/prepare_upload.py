"""Build each trial's and the job's upload archive in .harbor-upload/, so `harbor upload` sends them as they are.

    python3 harbor/prepare_upload.py jobs/<job> [limit in MB, 35 if left out]

Run it before a job's first upload, as harbor/README.md says under "Uploading". Every file stays in the job's folder.
Only the archives sent to the Harbor Hub leave out:
- a recording's frames in artifacts/recordings/ that are byte for byte the verifier's, in verifier/recording/frames,
  with a frames.txt saying so in their place;
- in a trial whose archive would still pass the limit, the verifier's frames too, listed in frames-not-uploaded.txt at
  the archive's root. The trajectory's own images, in agent/, are always kept, since the Hub shows them in its steps;
- in the job's archive, which has every trial again, every PNG and every other file over 1 MB, such as the session
  logs of claude-agent-sdk and codex-agent-sdk, which carry the screenshots again, listed in its frames-not-uploaded.txt.
Each archive gets an empty .tus-urls.json beside it, which is how harbor upload knows to send an archive it finds as it
is. An archive already there is left alone, since an upload that failed must be retried with the same bytes.
The job's archive is named as harbor upload names it, job-<revision>.tar.gz, from a hash of the trials' ids, so the
job's trials have to be final first: harbor upload builds an archive of every file in its place when the name differs.
"""

import hashlib
import io
import json
import sys
import tarfile
from pathlib import Path

# What harbor upload puts in a trial's archive and in a job's, as harbor/upload/uploader.py lists them.
TRIAL = ("config.json", "lock.json", "result.json", "analysis.md", "agent", "user-agent", "user-agent-inputs", "verifier",
         "artifacts", "trial.log", "exception.txt")
JOB = ("config.json", "lock.json", "result.json", "analysis.md", "job.log")
KEPT = "Every one of them is kept in the job's folder on the machine that ran it."
# A file over this size is left out of the job's archive as well as every PNG: on 2026-12-14 the job archives of
# claude-agent-sdk and codex-agent-sdk, 157 and 172 MB with their session logs, got 546 from the Hub's complete step.
JOB_FILE_LIMIT = 1_000_000


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def note(tar: tarfile.TarFile, arcname: str, text: str) -> None:
    data = text.encode()
    info = tarfile.TarInfo(arcname)
    info.size, info.mode = len(data), 0o644
    tar.addfile(info, io.BytesIO(data))


def add(tar: tarfile.TarFile, trial: Path, prefix: str, skip: set[str]) -> None:
    """A trial's files as harbor upload adds them, but for those in skip, named from the trial's folder."""
    for name in TRIAL:
        if (trial / name).exists():
            tar.add(trial / name, arcname=prefix + name,
                    filter=lambda info: None if info.name[len(prefix):] in skip else info)


def duplicates(trial: Path) -> tuple[set[str], dict[str, str]]:
    """The artifact recordings' frame folders whose every frame is the verifier's, and a note to put in each's place."""
    verifier = trial / "verifier" / "recording" / "frames"
    skip, notes = set(), {}
    if not verifier.is_dir():
        return skip, notes
    for frames in sorted((trial / "artifacts" / "recordings").glob("*/frames")):
        pngs = sorted(frames.glob("*.png"))
        if pngs and all((verifier / p.name).is_file() and digest(p) == digest(verifier / p.name) for p in pngs):
            folder = frames.relative_to(trial).as_posix()
            skip.add(folder)
            notes[folder.rsplit("/", 1)[0] + "/frames.txt"] = (
                "This recording's frames are byte for byte the same as the verifier's, in verifier/recording/frames,\n"
                "so they were left out here to keep the trial under the Harbor Hub's upload limit.\n")
    return skip, notes


def trial_archive(trial: Path, limit: int) -> str:
    out = trial / ".harbor-upload" / "trial.tar.gz"
    if out.exists():
        return f"{trial.name}: kept its archive, {out.stat().st_size / 1e6:.1f} MB"
    out.parent.mkdir(exist_ok=True)
    skip, notes = duplicates(trial)
    verifier = sorted(p.relative_to(trial).as_posix() for p in (trial / "verifier" / "recording" / "frames").glob("*.png"))
    for drop in (False, True):
        left = set(verifier) if drop else set()
        with tarfile.open(out, "w:gz") as tar:
            add(tar, trial, "", skip | left)
            for arcname, text in notes.items():
                note(tar, arcname, text)
            if left:
                note(tar, "frames-not-uploaded.txt", "These files were left out of this upload to fit under the Harbor Hub's "
                     "upload limit. " + KEPT + "\n\n" + "\n".join(sorted(left)) + "\n")
        if out.stat().st_size <= limit:
            break
    (out.parent / "trial.tar.gz.tus-urls.json").write_text("{}")
    return (f"{trial.name}: {out.stat().st_size / 1e6:.1f} MB, {len(skip)} duplicate frame folder(s) left out"
            + (f", {len(verifier)} verifier frames left out" if drop else ""))


def revision(job: Path) -> str:
    """The revision harbor upload names the job's archive by: a hash of its trials' ids, sorted and joined by commas."""
    ids = sorted(json.loads((d / "result.json").read_text())["id"] for d in job.iterdir()
                 if d.is_dir() and (d / "result.json").exists())
    return hashlib.sha256(",".join(ids).encode()).hexdigest()


def job_archive(job: Path) -> str:
    out = job / ".harbor-upload" / f"job-{revision(job)}.tar.gz"
    if out.exists():
        return f"job: kept its archive, {out.stat().st_size / 1e6:.1f} MB"
    out.parent.mkdir(exist_ok=True)
    left = []
    with tarfile.open(out, "w:gz") as tar:
        for name in JOB:
            if (job / name).exists():
                tar.add(job / name, arcname=f"{job.name}/{name}")
        for trial in sorted(d for d in job.iterdir() if d.is_dir() and (d / "result.json").exists()):
            files = [p for p in trial.rglob("*") if p.is_file() and ".harbor-upload" not in p.parts]
            skip = {p.relative_to(trial).as_posix() for p in files if p.suffix == ".png" or p.stat().st_size > JOB_FILE_LIMIT}
            left += [f"{trial.name}/{p}" for p in sorted(skip)]
            add(tar, trial, f"{job.name}/{trial.name}/", skip)
        note(tar, f"{job.name}/frames-not-uploaded.txt", "Every PNG and every other file over 1 MB was left out of the "
             "job's archive, since each trial's own archive has them. " + KEPT + "\n\n" + "\n".join(left) + "\n")
    out.with_name(out.name + ".tus-urls.json").write_text("{}")
    return f"job: {out.stat().st_size / 1e6:.1f} MB, {len(left)} files left out"


if __name__ == "__main__":
    job = Path(sys.argv[1])
    limit = int(float(sys.argv[2]) * 1e6) if len(sys.argv) > 2 else 35_000_000
    for trial in sorted(d for d in job.iterdir() if d.is_dir() and (d / "result.json").exists()):
        print(trial_archive(trial, limit))
    print(job_archive(job))
