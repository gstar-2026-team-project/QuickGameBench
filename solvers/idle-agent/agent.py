"""This solver as a Harbor agent, for the tasks made by harbor/.

    harbor run -c solvers/idle-agent/job.yaml

Harbor imports this module from the repository, installed once into Harbor's own environment with
`uv tool install harbor --with-editable .` from the top of the repo, so the command needs no
environment variable.
It copies the framework and this folder into the task's `main` container and runs solver.py
against the game at http://game:8000, unchanged. It needs no packages beyond the image's and no
sign-in, and it keeps no trace, since it never decides anything.
"""

import shutil
import subprocess
import tempfile
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REMOTE = "/opt/realtime"
SERVER = "http://game:8000"
# The task's server has only its one game, so the game's name comes from the server itself.
GAME = f"python -c \"import json, urllib.request; print(json.load(urllib.request.urlopen('{SERVER}/api/games'))['games'][0])\""


class Agent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "idle-agent"

    def version(self) -> str | None:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        return commit or None

    async def setup(self, environment: BaseEnvironment) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            staged = Path(tmp) / "realtime"
            ignore = shutil.ignore_patterns("__pycache__", "test_*.py")
            shutil.copytree(ROOT / "framework", staged / "framework", ignore=ignore)
            shutil.copytree(HERE, staged / "solvers" / HERE.name, ignore=ignore)
            await environment.upload_dir(staged, REMOTE)

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        folder = f"{REMOTE}/solvers/{HERE.name}"
        await environment.exec(f"cd {folder} && python -u solver.py {SERVER} \"$({GAME})\" 2>&1 | tee /logs/agent/solver.log")

    def populate_context_post_run(self, context: AgentContext) -> None:
        pass
