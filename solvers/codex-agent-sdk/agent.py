"""This solver as a Harbor agent, for the tasks made by harbor/.

    harbor run -c solvers/codex-agent-sdk/job.yaml

Harbor imports this module from the repository, installed once into Harbor's own environment with
`uv tool install harbor --with-editable .` from the top of the repo, so the command needs no
environment variable.
It copies the framework and this folder into the task's `main` container, installs the SDK and MCP
package, and runs solver.py against the game at http://game:8000, unchanged, with Harbor's model (-m)
as its --model. Afterwards traces.py writes this solver's own trace, the conversation, as Harbor's
trajectory, and the trial's agent metadata records the effort the model actually ran at.
It signs Codex in with a login of its own in ~/.codex-harbor, never your usual ~/.codex one, since a
container that refreshes a shared login can sign the original out. Make it once with
`mkdir -p ~/.codex-harbor && CODEX_HOME=~/.codex-harbor codex login`.
It renews that login here, with your codex command, once it is a day old, so no container has to.
A container keeps its renewal in its own copy, which goes when the trial ends, and the renewal retires
the refresh token left in ~/.codex-harbor: later trials could not sign in until you logged in again.
"""

import asyncio
import fcntl
import json
import shlex
import shutil
import subprocess
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REMOTE = "/opt/realtime"
SERVER = "http://game:8000"
SDK = "openai-codex==0.177.4"
MCP = "mcp==2.3.0"
AUTH = Path.home() / ".codex-harbor" / "auth.json"
REMOTE_AUTH = "/root/.codex/auth.json"
RENEW_AFTER = timedelta(days=1)  # a login renewed more recently goes to the container as it is
# The task's server has only its one game, so the game's name comes from the server itself.
GAME = f"python -c \"import json, urllib.request; print(json.load(urllib.request.urlopen('{SERVER}/api/games'))['games'][0])\""


def session_effort(session: Path) -> str:
    """The reasoning effort the model actually ran at, from the turn context in Codex's session rollout."""
    for path in sorted(session.glob("rollout-*.jsonl")):
        for line in path.read_text().splitlines():
            record = json.loads(line)
            if record.get("type") == "turn_context":
                return record["payload"].get("effort", "")
    return ""


def renew_login() -> None:
    """Renew the login in AUTH once it is RENEW_AFTER old, through `codex app-server` asked to refresh its token."""
    with open(AUTH.parent / "renew.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # trials that set up together renew it once
        renewed = json.loads(AUTH.read_text()).get("last_refresh")
        if renewed and datetime.now(timezone.utc) - datetime.fromisoformat(renewed) < RENEW_AFTER:
            return
        codex = shutil.which("codex")
        if not codex:
            raise RuntimeError(f"no codex command to renew the Codex login in {AUTH.parent} with")
        # CODEX_HOME is the only way to point codex at a login folder. It gets this and HOME, and nothing of this process's own.
        server = subprocess.Popen([codex, "app-server", "--listen", "stdio://"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, env={"CODEX_HOME": str(AUTH.parent), "HOME": str(Path.home())})
        timer = threading.Timer(60, server.kill)  # a server that never answers is stopped
        timer.start()

        def ask(message: dict) -> dict:
            server.stdin.write(json.dumps(message) + "\n")
            server.stdin.flush()
            for line in server.stdout:
                reply = json.loads(line)
                if reply.get("id") == message["id"]:
                    return reply
            return {"error": "codex app-server stopped without an answer"}

        try:
            ask({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "realtime_codex_agent_sdk", "version": "1"}}})
            server.stdin.write(json.dumps({"method": "initialized"}) + "\n")
            reply = ask({"id": 2, "method": "account/read", "params": {"refreshToken": True}})
        except (OSError, ValueError) as error:  # the server stopped, or wrote something other than JSON
            reply = {"error": str(error)}
        finally:
            timer.cancel()
            server.kill()
            server.wait()
        if reply.get("error") or not (reply.get("result") or {}).get("account") or json.loads(AUTH.read_text()).get("last_refresh") == renewed:
            raise RuntimeError(f"could not renew the Codex login in {AUTH.parent}: run `CODEX_HOME={AUTH.parent} codex login` again")


class Agent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "codex-agent-sdk"

    def version(self) -> str | None:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        return commit or None

    async def setup(self, environment: BaseEnvironment) -> None:
        if not AUTH.exists():
            raise RuntimeError(f"no Codex login at {AUTH}: create {AUTH.parent}, then run `CODEX_HOME={AUTH.parent} codex login`")
        await asyncio.to_thread(renew_login)
        with tempfile.TemporaryDirectory() as tmp:
            staged = Path(tmp) / "realtime"
            ignore = shutil.ignore_patterns("__pycache__", "recordings", "traces", "test_*.py")
            shutil.copytree(ROOT / "framework", staged / "framework", ignore=ignore)
            shutil.copytree(HERE, staged / "solvers" / HERE.name, ignore=ignore)
            await environment.upload_dir(staged, REMOTE)
        install = ("apt-get update -qq && apt-get install -y -qq --no-install-recommends nodejs > /dev/null"
                   f" && pip install --no-cache-dir -q {SDK} {MCP} && mkdir -p /root/.codex")
        result = await environment.exec(install, user="root")
        if result.return_code:
            raise RuntimeError(f"installing the Codex SDK failed: {result.stderr or result.stdout}")
        await environment.upload_file(AUTH, REMOTE_AUTH)
        await environment.exec(f"chmod 600 {REMOTE_AUTH}", user="root")

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        model = f" --model {shlex.quote(self.model_name.split('/')[-1])}" if self.model_name else ""  # Harbor model names may carry a provider prefix
        folder = f"{REMOTE}/solvers/{HERE.name}"
        command = f"cd {folder} && python -u solver.py {SERVER} \"$({GAME})\"{model} 2>&1 | tee /logs/agent/solver.log"
        result = await environment.exec("bash -o pipefail -c " + shlex.quote(command))
        exported = await environment.exec(f"cd {folder} && python traces.py --atif /logs/agent > /logs/agent/traces.log 2>&1")
        if result.return_code:
            raise RuntimeError(f"Codex SDK solver failed with exit code {result.return_code}; see solver.log and traces.log")
        if exported.return_code:
            raise RuntimeError("Codex SDK trace export failed; see traces.log")

    def populate_context_post_run(self, context: AgentContext) -> None:
        trajectory = self.logs_dir / "trajectory.json"
        if trajectory.exists():
            totals = json.loads(trajectory.read_text()).get("final_metrics", {})
            context.n_input_tokens = totals.get("total_prompt_tokens")
            context.n_cache_tokens = totals.get("total_cached_tokens")
            context.n_output_tokens = totals.get("total_completion_tokens")
        effort = session_effort(self.logs_dir / "session")  # traces.py --atif copies the session rollout there
        if effort:  # for the leaderboard, which reads it the same way for every agent
            context.metadata = {**(context.metadata or {}), "effort": effort}
