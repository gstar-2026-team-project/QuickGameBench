"""This solver as a Harbor agent, for the tasks made by harbor/.

    harbor run -c solvers/local-decisions/job.yaml

Harbor imports this module from the repository, installed once into Harbor's own environment with
`uv tool install harbor --with-editable .` from the top of the repo, so the command needs no
environment variable.
It copies the framework and this folder into the task's `main` container and runs solver.py against
the game at http://game:8000, unchanged, with Harbor's model (-m) as its --model and the job's
decisions_url as its --decisions. The model is not in the container, which has one CPU and no GPU: it
runs on the decision server at decisions_url, which the container must reach. The solver needs no
packages beyond the image's: it talks to the server with the standard library. Afterwards traces.py
writes this solver's own trace, every question and answer, as Harbor's trajectory, and the trial
records the tokens. It records no cost: the leaderboard costs the lower of its tokens at Baseten's price and the GPU's time.
"""

import json
import shlex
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
DECISIONS = "http://172.17.0.1:8100"  # the decision server on the Docker host's bridge, when decisions_url is not given
# The task's server has only its one game, so the game's name comes from the server itself.
GAME = f"python -c \"import json, urllib.request; print(json.load(urllib.request.urlopen('{SERVER}/api/games'))['games'][0])\""


class Agent(BaseAgent):
    def __init__(self, *args, decisions_url: str = DECISIONS, **kwargs):
        super().__init__(*args, **kwargs)
        self.decisions_url = decisions_url

    @staticmethod
    def name() -> str:
        return "local-decisions"

    def version(self) -> str | None:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        return commit or None

    async def setup(self, environment: BaseEnvironment) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            staged = Path(tmp) / "realtime"
            ignore = shutil.ignore_patterns("__pycache__", "recordings", "test_*.py")
            shutil.copytree(ROOT / "framework", staged / "framework", ignore=ignore)
            shutil.copytree(HERE, staged / "solvers" / HERE.name, ignore=ignore)
            await environment.upload_dir(staged, REMOTE)

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        model = f" --model {shlex.quote(self.model_name)}" if self.model_name else ""
        folder = f"{REMOTE}/solvers/{HERE.name}"
        command = (f"cd {folder} && python -u solver.py {SERVER} \"$({GAME})\" --decisions {shlex.quote(self.decisions_url)}{model} "
                   "2>&1 | tee /logs/agent/solver.log")
        result = await environment.exec("bash -o pipefail -c " + shlex.quote(command))
        await environment.exec(f"cd {folder} && python traces.py --atif /logs/agent > /logs/agent/traces.log 2>&1")
        if result.return_code:  # a server that could not be reached, or that failed, is an error, not a game played badly
            raise RuntimeError(f"the solver failed with exit code {result.return_code}; see solver.log")

    def populate_context_post_run(self, context: AgentContext) -> None:
        trajectory = self.logs_dir / "trajectory.json"
        if trajectory.exists():
            totals = json.loads(trajectory.read_text()).get("final_metrics", {})
            context.n_input_tokens = totals.get("total_prompt_tokens")
            context.n_cache_tokens = totals.get("total_cached_tokens")
            context.n_output_tokens = totals.get("total_completion_tokens")
