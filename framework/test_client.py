"""Tests for the client on its own, as a solver's container has it."""

import shutil
import subprocess
import sys
from pathlib import Path


def test_the_client_imports_without_the_games(tmp_path):
    """A solver's Harbor agent copies framework/ into its container, and no games/."""
    shutil.copytree(Path(__file__).parent, tmp_path / "framework", ignore=shutil.ignore_patterns("__pycache__"))
    done = subprocess.run([sys.executable, "-c", "import framework.client; print(framework.client.__file__)"],
                          cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert str(tmp_path.resolve()) in str(Path(done.stdout.strip()).resolve())
