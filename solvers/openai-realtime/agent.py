"""This solver as a Harbor agent, for the tasks made by harbor/.

    harbor run -c solvers/openai-realtime/job.yaml

Harbor imports this module from the repository, installed once into Harbor's own environment with
`uv tool install harbor --with-editable .` from the top of the repo, so the command needs no
environment variable.
It copies the framework and this folder into the task's `main` container and runs solver.py against
the game at http://game:8000, unchanged, with Harbor's model (-m) as its --model. It needs no packages
beyond the image's: it talks to the Realtime API with websockets, which the image has for the client.
Afterwards traces.py writes this solver's own trace, the session's conversation, as Harbor's
trajectory. The trial records the tokens, the cache reads and the cost, and its agent metadata the
reasoning effort the session ran at.
It signs in with the OpenAI API key saved once in ~/.openai-realtime/api-key: the file is copied into
the container and its path given to solver.py.
"""

import json
import re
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
API_KEY = Path.home() / ".openai-realtime" / "api-key"
REMOTE_API_KEY = "/root/.openai-realtime/api-key"
# The task's server has only its one game, so the game's name comes from the server itself.
GAME = f"python -c \"import json, urllib.request; print(json.load(urllib.request.urlopen('{SERVER}/api/games'))['games'][0])\""


def session_effort(run: Path) -> str:
    """The reasoning effort the session actually ran at, from the API's confirmation of its settings in the run's events."""
    events = run / "events.jsonl"
    for line in events.read_text().splitlines() if events.exists() else []:
        event = json.loads(line).get("received") or {}
        if event.get("type") == "session.updated":
            return (event["session"].get("reasoning") or {}).get("effort", "")
    return ""


class Agent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "openai-realtime"

    def version(self) -> str | None:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        return commit or None

    async def setup(self, environment: BaseEnvironment) -> None:
        if not API_KEY.exists():
            raise RuntimeError(f"no OpenAI API key at {API_KEY}: create {API_KEY.parent}, then save the key in {API_KEY}")
        with tempfile.TemporaryDirectory() as tmp:
            staged = Path(tmp) / "realtime"
            ignore = shutil.ignore_patterns("__pycache__", "recordings", "test_*.py")
            shutil.copytree(ROOT / "framework", staged / "framework", ignore=ignore)
            shutil.copytree(HERE, staged / "solvers" / HERE.name, ignore=ignore)
            await environment.upload_dir(staged, REMOTE)
        await environment.exec(f"mkdir -p {Path(REMOTE_API_KEY).parent}", user="root")
        await environment.upload_file(API_KEY, REMOTE_API_KEY)
        await environment.exec(f"chmod 600 {REMOTE_API_KEY}", user="root")

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        model = f" --model {shlex.quote(self.model_name.split('/')[-1])}" if self.model_name else ""  # Harbor model names may carry a provider prefix
        folder = f"{REMOTE}/solvers/{HERE.name}"
        command = f"cd {folder} && python -u solver.py {SERVER} \"$({GAME})\"{model} --api-key-file {REMOTE_API_KEY} 2>&1 | tee /logs/agent/solver.log"
        result = await environment.exec("bash -o pipefail -c " + shlex.quote(command))
        await environment.exec(f"cd {folder} && python traces.py --atif /logs/agent > /logs/agent/traces.log 2>&1")
        if result.return_code:  # a session the API refused, or that failed, is an error, not a game played badly
            raise RuntimeError(f"the solver failed with exit code {result.return_code}; see solver.log")

    def populate_context_post_run(self, context: AgentContext) -> None:
        trajectory = self.logs_dir / "trajectory.json"
        if trajectory.exists():
            totals = json.loads(trajectory.read_text()).get("final_metrics", {})
            context.n_input_tokens = totals.get("total_prompt_tokens")
            context.n_cache_tokens = totals.get("total_cached_tokens")
            context.n_output_tokens = totals.get("total_completion_tokens")
        log = self.logs_dir / "solver.log"
        if log.exists():  # the tokens at OpenAI's prices, cache reads included, which the solver prints at the end
            costs = re.findall(r"\$([0-9.]+) at OpenAI's price", log.read_text())
            if costs:
                context.cost_usd = float(costs[-1])
        effort = session_effort(self.logs_dir / "run")  # traces.py --atif copies the run there
        if effort:  # for the leaderboard, which reads it the same way for every agent
            context.metadata = {**(context.metadata or {}), "effort": effort}
