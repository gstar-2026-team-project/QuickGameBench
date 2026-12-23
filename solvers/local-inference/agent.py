"""This solver as a Harbor agent, for the tasks made by harbor/.

    harbor run -c solvers/local-inference/job.yaml

Harbor imports this module from the repository, installed once into Harbor's own environment with
`uv tool install harbor --with-editable .` from the top of the repo, so the command needs no
environment variable.
It copies the framework and this folder into the task's `main` container and runs solver.py against
the game at http://game:8000, unchanged, with Harbor's model (-m) as its --model, the job's
sglang_url as its --sglang and the job's chain, if it gives one, as its --chain. The model is not in
the container, which has one CPU and no GPU: it runs on the SGLang server at sglang_url, which the
container must reach. The solver needs no packages beyond the image's: it talks to the server with
the standard library.
An API key, for a server started with --api-key, is read from ~/.local-inference/api-key when that file
exists: it is copied into the container and its path given to solver.py.
Afterwards traces.py writes this solver's own trace, every turn, as Harbor's trajectory, and the
trial records the tokens and the tokens the game's session kept, and the reasoning effort the
prompt set, if it set one.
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
SGLANG = "http://172.17.0.1:30000"  # the SGLang server on the Docker host's bridge, when sglang_url is not given
API_KEY = Path.home() / ".local-inference" / "api-key"
REMOTE_API_KEY = "/root/.local-inference/api-key"
# The task's server has only its one game, so the game's name comes from the server itself.
GAME = f"python -c \"import json, urllib.request; print(json.load(urllib.request.urlopen('{SERVER}/api/games'))['games'][0])\""


class Agent(BaseAgent):
    def __init__(self, *args, sglang_url: str = SGLANG, chain: int | str = 1, **kwargs):
        super().__init__(*args, **kwargs)
        self.sglang_url = sglang_url
        self.chain = int(chain)  # the most actions a turn, which --ak gives as text

    @staticmethod
    def name() -> str:
        return "local-inference"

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
        if API_KEY.exists():
            await environment.exec(f"mkdir -p {Path(REMOTE_API_KEY).parent}", user="root")
            await environment.upload_file(API_KEY, REMOTE_API_KEY)
            await environment.exec(f"chmod 600 {REMOTE_API_KEY}", user="root")

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        model = f" --model {shlex.quote(self.model_name)}" if self.model_name else ""
        key = f" --api-key-file {REMOTE_API_KEY}" if API_KEY.exists() else ""
        chain = f" --chain {self.chain}" if self.chain != 1 else ""
        folder = f"{REMOTE}/solvers/{HERE.name}"
        command = (f"cd {folder} && python -u solver.py {SERVER} \"$({GAME})\" --sglang {shlex.quote(self.sglang_url)}{model}{key}{chain} "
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
        meta = self.logs_dir / "run" / "meta.json"  # traces.py --atif copies the run there
        effort = json.loads(meta.read_text()).get("effort") if meta.exists() else ""
        if effort:  # for the leaderboard, which reads it the same way for every agent
            context.metadata = {**(context.metadata or {}), "effort": effort}
