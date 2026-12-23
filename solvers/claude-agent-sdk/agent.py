"""This solver as a Harbor agent, for the tasks made by harbor/.

    harbor run -c solvers/claude-agent-sdk/job.yaml

Harbor imports this module from the repository, installed once into Harbor's own environment with
`uv tool install harbor --with-editable .` from the top of the repo, so the command needs no
environment variable.
It copies the framework and this folder into the task's `main` container, installs the Claude Agent
SDK (which brings Claude Code), and runs solver.py against the game at http://game:8000, unchanged,
with Harbor's model (-m) as its --model. Afterwards traces.py writes this solver's own trace, the
conversation, as Harbor's trajectory, and the trial's agent metadata records the effort the model
actually ran at.
It signs Claude Code in with the OAuth token from `claude setup-token`, saved once in
~/.claude-harbor/oauth-token: the file is copied into the container and its path given to solver.py.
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
SDK = "claude-agent-sdk==0.2.182"
TOKEN = Path.home() / ".claude-harbor" / "oauth-token"
REMOTE_TOKEN = "/root/.claude-harbor/oauth-token"
WHEELS = Path.home() / ".claude-harbor" / "wheels"  # the SDK and its dependencies, for each Python and machine a task runs
REMOTE_WHEELS = "/tmp/claude-agent-sdk-wheels"
# Models newer than the pinned SDK, which it prices as Sonnet: USD per million tokens of input, 5-minute cache writes, 1-hour
# cache writes, cache reads and output, from https://platform.claude.com/docs/en/about-claude/pricing on 2026-12-22.
PRICES = {"claude-opus-5-6": (4.00, 5.00, 8.00, 0.20, 20.00), "claude-sonnet-5-6": (2.00, 2.50, 4.00, 0.10, 10.00)}
# The task's server has only its one game, so the game's name comes from the server itself.
GAME = f"python -c \"import json, urllib.request; print(json.load(urllib.request.urlopen('{SERVER}/api/games'))['games'][0])\""


def session_effort(session: Path) -> str:
    """The thinking effort the model actually ran at, from the API requests in Claude Code's session log."""
    for path in sorted(session.glob("*.jsonl")):
        for line in path.read_text().splitlines():
            record = json.loads(line)
            if record.get("type") == "api-request":
                return record["params"].get("output_config", {}).get("effort", "")
    return ""


def session_cost(session: Path, model: str) -> float | None:
    """The cost of a model in PRICES, from the tokens of each of its responses in Claude Code's session log, or None for another."""
    if model not in PRICES:
        return None
    usage = {}  # by response, as the log repeats a response's usage on each of its blocks
    for path in sorted(session.glob("*.jsonl")):
        for line in path.read_text().splitlines():
            message = json.loads(line).get("message")
            if isinstance(message, dict) and message.get("model") == model and message.get("usage"):
                usage[message["id"]] = message["usage"]
    if not usage:
        return None
    total = 0.0
    for used in usage.values():
        writes = used.get("cache_creation") or {}
        tokens = (used.get("input_tokens"), writes.get("ephemeral_5m_input_tokens"), writes.get("ephemeral_1h_input_tokens"),
                  used.get("cache_read_input_tokens"), used.get("output_tokens"))
        total += sum((count or 0) * price for count, price in zip(tokens, PRICES[model]))
    return round(total / 1e6, 4)


class Agent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "claude-agent-sdk"

    def version(self) -> str | None:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        return commit or None

    async def setup(self, environment: BaseEnvironment) -> None:
        if not TOKEN.exists():
            raise RuntimeError(f"no Claude OAuth token at {TOKEN}: create {TOKEN.parent}, then save the token `claude setup-token` prints in {TOKEN}")
        with tempfile.TemporaryDirectory() as tmp:
            staged = Path(tmp) / "realtime"
            ignore = shutil.ignore_patterns("__pycache__", "recordings", "traces", "test_*.py")
            shutil.copytree(ROOT / "framework", staged / "framework", ignore=ignore)
            shutil.copytree(HERE, staged / "solvers" / HERE.name, ignore=ignore)
            await environment.upload_dir(staged, REMOTE)
        result = await environment.exec(f"{await self.install_command(environment)} && mkdir -p {Path(REMOTE_TOKEN).parent}", user="root")
        if result.return_code:
            raise RuntimeError(f"installing {SDK} failed: {result.stderr or result.stdout}")
        await environment.upload_file(TOKEN, REMOTE_TOKEN)
        await environment.exec(f"chmod 600 {REMOTE_TOKEN}", user="root")

    async def install_command(self, environment: BaseEnvironment) -> str:
        """The command that installs the SDK in the container: from wheels downloaded here and uploaded, when they can be.

        The SDK's wheel is about 180 MB, and a container's own network can be far slower than the host's: on
        OrbStack's bridge network it ran at 0.3 MB/s, so pip inside the container ran past the setup timeout. The
        wheels for the container's Python and machine are downloaded once into WHEELS and kept, and pip in the
        container installs from them with no network. If they cannot be downloaded, pip fetches the SDK as before.
        """
        probe = await environment.exec("python -c \"import platform, sys; print(f'{sys.version_info[0]}.{sys.version_info[1]} {platform.machine()}')\"")
        try:
            version, machine = (probe.stdout or "").split()
        except ValueError:
            return f"pip install --no-cache-dir -q {SDK}"
        folder = WHEELS / f"{SDK.replace('==', '-')}-py{version}-{machine}"
        if not (folder / "complete").exists():
            shutil.rmtree(folder, ignore_errors=True)
            # pip takes each platform tag as given, so every manylinux tag Debian bookworm's glibc 2.36 runs is listed.
            tags = [f"manylinux_2_{minor}_{machine}" for minor in range(17, 37)] + [f"manylinux2014_{machine}", f"linux_{machine}"]
            download = subprocess.run(["uvx", "pip", "download", "-q", "-d", str(folder), "--only-binary=:all:", "--python-version", version,
                                       *(arg for tag in tags for arg in ("--platform", tag)), SDK], capture_output=True, text=True)
            if download.returncode:
                return f"pip install --no-cache-dir -q {SDK}"
            (folder / "complete").touch()
        await environment.upload_dir(folder, REMOTE_WHEELS)
        return f"pip install --no-cache-dir -q --no-index --find-links {REMOTE_WHEELS} {SDK}"

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        model = f" --model {shlex.quote(self.model_name.split('/')[-1])}" if self.model_name else ""  # Harbor model names may carry a provider prefix
        folder = f"{REMOTE}/solvers/{HERE.name}"
        await environment.exec(f"cd {folder} && python -u solver.py {SERVER} \"$({GAME})\"{model} --oauth-token-file {REMOTE_TOKEN} 2>&1 | tee /logs/agent/solver.log")
        await environment.exec(f"cd {folder} && python traces.py --atif /logs/agent > /logs/agent/traces.log 2>&1")

    def populate_context_post_run(self, context: AgentContext) -> None:
        trajectory = self.logs_dir / "trajectory.json"
        if trajectory.exists():
            totals = json.loads(trajectory.read_text()).get("final_metrics", {})
            context.n_input_tokens = totals.get("total_prompt_tokens")
            context.n_cache_tokens = totals.get("total_cached_tokens")
            context.n_output_tokens = totals.get("total_completion_tokens")
        log = self.logs_dir / "solver.log"
        if log.exists():  # the SDK's own estimate at API prices, the last one printed
            costs = re.findall(r"about \$([0-9.]+) at API prices", log.read_text())
            if costs:
                context.cost_usd = float(costs[-1])
        cost = session_cost(self.logs_dir / "session", (self.model_name or "").split("/")[-1])
        if cost is not None:  # in place of the SDK's estimate, which does not know the model's price
            context.cost_usd = cost
        effort = session_effort(self.logs_dir / "session")  # traces.py --atif copies the session log there
        if effort:  # for the leaderboard, which reads it the same way for every agent
            context.metadata = {**(context.metadata or {}), "effort": effort}
