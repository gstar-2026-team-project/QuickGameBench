import asyncio
import base64
import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest


@pytest.fixture
def agent(monkeypatch):
    pytest.importorskip("openai_codex")
    folder = Path(__file__).parent

    def load(name):
        spec = importlib.util.spec_from_file_location(f"sdk_test_{name}", folder / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, spec.name, module)
        spec.loader.exec_module(module)
        monkeypatch.setitem(sys.modules, name, module)
        return module

    tools = load("game_tools")
    traces = load("traces")
    return SimpleNamespace(tools=tools, traces=traces, solver=load("solver"), mcp=load("mcp_server"))


def notification(method, **params):
    from openai_codex.models import Notification, UnknownNotification
    return Notification(method, UnknownNotification(params))


class Session:
    frame_index, done, brief, error = 0, False, "Game brief", None
    start_info = {"recording": "attempt"}

    def __init__(self):
        self.sent = []

    def act(self, action, notes=None):
        self.sent.append((action, notes))

    def latest_frame(self):
        return np.zeros((768, 768, 3), dtype=np.uint8)

    def wait_for_frame(self, after, timeout=None):
        self.frame_index = after + 1
        return self.frame_index

    def close(self):
        pass


def test_configuration_disables_inherited_servers_and_enables_only_game_tools(agent, tmp_path):
    config = agent.solver.configuration(tmp_path, ["--game", "clear-two"], ("other", "server.with.dots"))
    values = config.config_overrides
    assert 'mcp_servers."other".enabled=false' in values
    assert 'mcp_servers."server.with.dots".enabled=false' in values
    assert 'mcp_servers.game.enabled_tools=["act"]' in values
    assert 'features.shell_tool=false' in values
    assert 'forced_login_method="chatgpt"' in values
    assert 'hooks.enabled=false' in values


def test_the_game_server_gets_its_settings_as_arguments_not_environment(agent, tmp_path):
    arguments = agent.solver.game_arguments("http://game:8000", "circles", "gpt-6.2-sol", tmp_path)
    values = agent.solver.configuration(tmp_path, arguments).config_overrides
    assert f'mcp_servers.game.args={json.dumps([str(agent.solver.HERE / "mcp_server.py"), *arguments])}' in values
    assert not any(value.startswith("mcp_servers.game.env") for value in values)
    agent.mcp.configure(arguments)
    assert (agent.mcp.URL, agent.mcp.GAME) == ("http://game:8000", "circles")
    assert (agent.mcp.STATUS, agent.mcp.NOTES) == (str(tmp_path / "status.json"), str(tmp_path / "notes.jsonl"))
    assert agent.mcp.solver["main_model"] == "gpt-6.2-sol"
    assert agent.mcp.solver["config_string"] == f"effort=low image_size={agent.tools.IMAGE_SIZE}"


def test_the_model_is_an_argument(agent):
    defaults = agent.solver.arguments([])
    assert (defaults.server, defaults.game, defaults.model) == ("http://127.0.0.1:8000", "clear-two", None)
    given = agent.solver.arguments(["http://game:8000", "circles", "--model", "gpt-6.2-sol"])
    assert (given.server, given.game, given.model) == ("http://game:8000", "circles", "gpt-6.2-sol")


def test_preflight_rejects_missing_subscription_without_starting_game(agent, monkeypatch, tmp_path):
    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def initialize(self):
            pass

        async def account_read(self):
            return SimpleNamespace(account=None)

    monkeypatch.setattr(agent.solver, "AsyncCodexClient", lambda config: Client())
    with pytest.raises(RuntimeError, match="codex login"):
        asyncio.run(agent.solver.preflight(tmp_path))
    assert not (tmp_path / "status.json").exists()


def test_discovery_rejects_an_extra_tool(agent):
    class Client:
        async def request(self, *args, **kwargs):
            server = SimpleNamespace(name="game", tools={"act": {}, "shell": {}}, tools_error=None)
            return SimpleNamespace(data=[server], next_cursor=None)

    with pytest.raises(RuntimeError, match="Expected only"):
        asyncio.run(agent.solver.check_tools(Client(), "thread"))


def test_game_starts_on_first_tool_and_status_is_atomic(agent, monkeypatch, tmp_path):
    opened = []

    def connect(*args):
        opened.append(args)
        return Session()

    monkeypatch.setattr(agent.mcp, "RemoteSession", connect)
    monkeypatch.setattr(agent.mcp.threading, "Thread", lambda **kwargs: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(agent.mcp, "STATUS", str(tmp_path / "status.json"))
    assert opened == []
    asyncio.run(agent.mcp.act([]))
    asyncio.run(agent.mcp.act([]))
    assert len(opened) == 1
    assert opened[0][1]["name"] == "codex-agent-sdk"
    assert json.loads((tmp_path / "status.json").read_text())["tool_calls"] == 2
    assert not (tmp_path / "status.tmp").exists()


def test_notes_consume_complete_lines_once(agent, tmp_path):
    path = tmp_path / "notes.jsonl"
    path.write_bytes(b'"first"\n"sec')
    notes, offset = agent.mcp.read_notes(path, 0)
    assert notes == ["first"]
    with path.open("ab") as stream:
        stream.write(b'ond"\n')
    notes, offset = agent.mcp.read_notes(path, offset)
    assert notes == ["second"]
    assert agent.mcp.read_notes(path, offset) == ([], offset)


def test_actions_preserve_batches_cursor_scaling_and_release_controls(agent):
    session = Session()
    image, text = asyncio.run(agent.tools.GameTools(session).act([
        {"cursor": [100, 200], "keys_down": ["KeyA"], "mouse_down": ["left"]},
        {"frames": 4},
        {"keys_down": ["Space"], "keys_up": ["Space"]},
    ]))
    assert image.startswith(b"\x89PNG")
    assert "Applied 3 action(s) over 6 frame(s)" in text
    assert session.sent[0][0].mouse == (200, 400)
    assert session.sent[0][0].keys_down == {"a"}
    assert session.sent[1][0].keys_down == {" "}
    assert session.sent[-1][0].keys_up == {"a"}
    assert session.sent[-1][0].mouse_up == {"left"}


def test_the_first_input_waits_for_a_new_frame(agent):
    session = Session()
    sent_at = []
    session.act = lambda action, notes=None: sent_at.append(session.frame_index)
    asyncio.run(agent.tools.GameTools(session).act([{"cursor": [10, 10], "mouse_down": ["left"]}, {"cursor": [50, 50]}]))
    # The press, the move and the release each follow a new frame, so no two reach the server within one frame.
    assert sent_at == [1, 2, 3]


def test_an_act_that_starts_by_waiting_adds_no_frame(agent):
    session = Session()
    sent_at = []
    session.act = lambda action, notes=None: sent_at.append(session.frame_index)
    asyncio.run(agent.tools.GameTools(session).act([{"frames": 3}, {"keys_down": ["a"], "keys_up": ["a"]}]))
    assert sent_at == [3] and session.frame_index == 4


def test_screenshot_size_matches_coordinates_including_nondivisors(agent, monkeypatch):
    import struct

    image = np.arange(768 * 768 * 3, dtype=np.uint8).reshape(768, 768, 3)
    assert agent.tools.png(image) == agent.tools.png_encoding.encode(np.ascontiguousarray(image[::2, ::2]))
    monkeypatch.setattr(agent.tools, "IMAGE_SIZE", 512)
    monkeypatch.setattr(agent.tools, "SCALE", 768 / 512)
    assert struct.unpack(">II", agent.tools.png(image)[16:24]) == (512, 512)
    assert agent.tools._to_frame([256, 256]) == (384, 384)


def test_cancelled_action_releases_controls(agent, monkeypatch):
    session = Session()
    tools = agent.tools.GameTools(session)
    calls = 0

    async def next_frame():
        nonlocal calls
        calls += 1
        if calls == 2:  # the first call is the wait for a new frame before the first input
            raise asyncio.CancelledError()

    monkeypatch.setattr(tools, "_next_frame", next_frame)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(tools.act([{"keys_down": ["ArrowLeft"]}]))
    assert session.sent[-1][0].keys_up == {"ArrowLeft"}


class ClientEvents:
    def __init__(self):
        self.events = asyncio.Queue()
        self.interrupts = 0

    async def turn_start(self, *args):
        return SimpleNamespace(turn=SimpleNamespace(id="turn"))

    async def next_turn_notification(self, turn_id):
        return await self.events.get()

    async def turn_interrupt(self, *args):
        self.interrupts += 1
        await self.events.put(notification("turn/completed", turn={"status": "interrupted"}))


def test_completed_game_interrupts_sdk_and_finishes_event_stream(agent, tmp_path):
    async def run():
        client = ClientEvents()
        trace = SimpleNamespace(started=0, event=lambda *args: None)
        (tmp_path / "status.json").write_text(json.dumps({"done": True, "frame": 1}))
        status = await agent.solver.run_turn(client, "thread", trace, tmp_path)
        assert status["frame"] == 1
        assert client.interrupts == 1

    asyncio.run(run())


def test_early_agent_completion_is_told_to_keep_playing(agent, tmp_path):
    class Client(ClientEvents):
        def __init__(self):
            super().__init__()
            self.prompts = []

        async def turn_start(self, thread_id, prompt, *args):
            self.prompts.append(prompt)
            if len(self.prompts) == 2:  # the game ends during the second turn
                (tmp_path / "status.json").write_text(json.dumps({"done": True, "frame": 2}))
            return await super().turn_start()

    async def run():
        client = Client()
        await client.events.put(notification("turn/completed", turn={"status": "completed"}))
        trace = SimpleNamespace(started=0, event=lambda *args: None)
        status = await agent.solver.run_turn(client, "thread", trace, tmp_path)
        assert status["frame"] == 2
        assert client.prompts[1] == "The game is still running. Keep playing."
        assert client.interrupts == 1

    asyncio.run(run())


def test_runtime_failure_interrupts_remaining_work(agent, tmp_path):
    class FailingClient(ClientEvents):
        async def next_turn_notification(self, turn_id):
            raise RuntimeError("SDK transport closed")

    async def run():
        client = FailingClient()
        trace = SimpleNamespace(started=0, event=lambda *args: None)
        with pytest.raises(RuntimeError, match="transport closed"):
            await agent.solver.run_turn(client, "thread", trace, tmp_path)

    asyncio.run(run())


def test_cancellation_interrupts_sdk(agent, tmp_path):
    async def run():
        client = ClientEvents()
        trace = SimpleNamespace(started=0, event=lambda *args: None)
        task = asyncio.create_task(agent.solver.run_turn(client, "thread", trace, tmp_path))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert client.interrupts == 1

    asyncio.run(run())


def test_no_game_start_has_a_bounded_timeout(agent, monkeypatch, tmp_path):
    monkeypatch.setattr(agent.solver, "START_TIMEOUT", -1)
    with pytest.raises(TimeoutError, match="did not start"):
        asyncio.run(agent.solver.monitor_game(tmp_path / "missing.json"))


def test_game_transport_error_is_a_failure(agent, tmp_path):
    async def run():
        client = ClientEvents()
        trace = SimpleNamespace(started=0, event=lambda *args: None)
        (tmp_path / "status.json").write_text(json.dumps({"done": True, "error": "Game disconnected"}))
        with pytest.raises(RuntimeError, match="Game disconnected"):
            await agent.solver.run_turn(client, "thread", trace, tmp_path)

    asyncio.run(run())


def test_failed_attempt_preserves_diagnostics_and_canonical_rollout(agent, monkeypatch, tmp_path):
    monkeypatch.setattr(agent.traces, "RECORDINGS", tmp_path / "recordings")
    rollout = tmp_path / "custom-home" / "rollout-test.jsonl"
    rollout.parent.mkdir()
    rollout.write_text('{"type":"session_meta"}\n')
    trace = agent.traces.RunTrace("clear-two", "http://localhost", "Game instructions")
    thread = SimpleNamespace(model_dump=lambda **kwargs: {
        "id": "thread", "model": "test-model", "cliVersion": "0.172.0", "path": str(rollout),
    })
    trace.thread(thread)
    trace.meta["error"] = "SDK failed"
    trace.finish({"error": None, "done": False}, 1)
    meta = json.loads((trace.folder / "meta.json").read_text())
    assert meta["error"] == "SDK failed"
    assert meta["exit_code"] == 1
    assert (trace.folder / rollout.name).read_bytes() == rollout.read_bytes()


def test_duplicate_assistant_events_produce_one_note(agent, tmp_path):
    async def run():
        client = ClientEvents()
        for _ in range(2):
            await client.events.put(notification("item/completed", item={"type": "agentMessage", "id": "message", "text": "Move left"}))
        await client.events.put(notification("turn/completed", turn={"status": "completed"}))
        trace = SimpleNamespace(started=0, event=lambda *args: None)
        notes = tmp_path / "notes.jsonl"
        await agent.solver.consume_events(client, "turn", trace, notes)
        assert notes.read_text().splitlines() == ['"Move left"']

    asyncio.run(run())


def test_atif_keeps_images_call_associations_and_latest_usage(agent, monkeypatch, tmp_path):
    monkeypatch.setattr(agent.traces, "RECORDINGS", tmp_path / "recordings")
    trace = agent.traces.RunTrace("clear-two", "http://localhost", "Game instructions")
    png = agent.tools.png(np.zeros((8, 8, 3), dtype=np.uint8))
    payloads = [
        {"type": "turn_context", "payload": {"model": "test-model"}},
        {"type": "response_item", "payload": {"type": "function_call", "name": "mcp__game__act", "call_id": "call", "arguments": "{\"actions\": []}"}},
        {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "call", "output": [{"type": "input_image", "image_url": "data:image/png;base64," + base64.b64encode(png).decode()}]}},
    ]
    (trace.folder / "rollout-test.jsonl").write_text("".join(json.dumps(row) + "\n" for row in payloads))
    for count in (10, 20, 20):
        trace.event("thread/tokenUsage/updated", {"tokenUsage": {"total": {"inputTokens": count, "cachedInputTokens": 4, "outputTokens": 5}}})
    trace.finish({"recording": "game-recording"}, 0)
    assert (trace.folder / "trace.html").is_file()
    out = tmp_path / "atif"
    result = agent.traces.to_atif(trace.folder, out, "Game instructions")
    assert not (out / "session" / "trace.html").exists()
    assert not (out / "session" / "images").exists()
    assert result["agent"]["name"] == "codex-agent-sdk"
    assert result["final_metrics"]["total_prompt_tokens"] == 20
    assert result["final_metrics"]["total_cached_tokens"] == 4
    assert (out / "images/0001.png").read_bytes() == png
    step = result["steps"][1]
    assert step["tool_calls"][0]["tool_call_id"] == step["observation"]["results"][0]["source_call_id"]
    assert json.loads((tmp_path / "recordings/index.jsonl").read_text())["recording"] == "game-recording"


def test_the_trace_keeps_the_exact_instructions(agent, monkeypatch, tmp_path):
    monkeypatch.setattr(agent.traces, "RECORDINGS", tmp_path / "recordings")
    prompt = "The instructions this run was given."
    trace = agent.traces.RunTrace("clear-two", "http://localhost", prompt, "gpt-6.2-sol", "low", 384)
    (trace.folder / "rollout-test.jsonl").write_text("{}\n")
    trace.finish({}, 0)
    assert (trace.folder / "instructions.txt").read_text() == prompt
    meta = json.loads((trace.folder / "meta.json").read_text())
    assert (meta["requested_model"], meta["effort"], meta["image_size"]) == ("gpt-6.2-sol", "low", 384)
    # The trajectory's system message is what the run was given, whatever the instructions are now.
    trajectory = agent.traces.to_atif(trace.folder, tmp_path / "export", "different instructions")
    assert trajectory["steps"][0]["message"] == prompt
    assert (tmp_path / "export/session/instructions.txt").read_text() == prompt


def test_each_agent_step_starts_with_how_long_it_took(agent, tmp_path):
    folder = tmp_path / "run"
    folder.mkdir()
    rows = [
        {"timestamp": "2027-01-15T08:00:00.000Z", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "The game has started."}]}},
        {"timestamp": "2027-01-15T08:00:01.234Z", "type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "call", "input": "await act([])"}},
        {"timestamp": "2027-01-15T08:00:01.240Z", "type": "token_usage_record", "payload": {"usage": {"input_tokens": 10, "output_tokens": 120, "reasoning_output_tokens": 80}}},
        {"timestamp": "2027-01-15T08:00:01.746Z", "type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "call", "output": [{"type": "input_text", "text": "frame 30"}]}},
        {"timestamp": "2027-01-15T08:00:02.696Z", "type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Done."}]}},
    ]
    (folder / "rollout-test.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    steps = [step for step in agent.traces.to_atif(folder, tmp_path / "export", "instructions")["steps"] if step["source"] == "agent"]
    # The model takes from its input to the end of its reply, and act from there to the tool result. The reasoning
    # tokens are among the output tokens, and a reply whose usage was not recorded has neither.
    assert [step["message"] for step in steps] == ["<metadata>\nmodel 1.234 s\nact 0.512 s\noutput 120 tokens (including 80 thinking)\n</metadata>",
                                                   "Done.\n<metadata>\nmodel 0.950 s\n</metadata>"]
    assert [step["extra"] for step in steps] == [{"model_seconds": 1.234, "act_seconds": 0.512, "thinking_tokens": 80}, {"model_seconds": 0.95}]


def harbor_agent(monkeypatch):
    """agent.py, with Harbor's classes stubbed: Harbor is installed apart from this repository's environment."""
    from types import ModuleType
    names = ("harbor", "harbor.agents", "harbor.agents.base", "harbor.environments",
             "harbor.environments.base", "harbor.models", "harbor.models.agent", "harbor.models.agent.context")
    for name in names:
        module = ModuleType(name)
        module.__path__ = []
        monkeypatch.setitem(sys.modules, name, module)
    sys.modules["harbor.agents.base"].BaseAgent = object
    sys.modules["harbor.environments.base"].BaseEnvironment = object
    sys.modules["harbor.models.agent.context"].AgentContext = object
    spec = importlib.util.spec_from_file_location("sdk_test_agent", Path(__file__).parent / "agent.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


class Container:
    """A task's main container, recording what it is given."""

    def __init__(self):
        self.files, self.commands = [], []

    async def upload_dir(self, staged, remote):
        self.files = sorted(str(p.relative_to(staged)) for p in staged.rglob("*") if p.is_file())

    async def upload_file(self, source, remote):
        self.files.append(remote)

    async def exec(self, command, **kwargs):
        self.commands.append((command, kwargs))
        return SimpleNamespace(return_code=0, stderr="", stdout="")


def test_the_harbor_agent_stages_this_solver_and_runs_it_with_harbors_model(monkeypatch, tmp_path):
    module = harbor_agent(monkeypatch)
    monkeypatch.setattr(module, "AUTH", tmp_path / "auth.json")
    (tmp_path / "auth.json").write_text(json.dumps({"last_refresh": datetime.now(timezone.utc).isoformat()}))
    harbor = module.Agent()
    harbor.model_name = "openai/gpt-6.2-sol"
    container = Container()
    asyncio.run(harbor.setup(container))
    # The framework, this solver's folder without its tests, and the Codex login.
    assert "solvers/codex-agent-sdk/solver.py" in container.files and "framework/client.py" in container.files
    assert container.files[-1] == module.REMOTE_AUTH
    assert all(f.startswith(("framework/", "solvers/codex-agent-sdk/")) and "/test_" not in f for f in container.files[:-1])
    container.commands.clear()
    asyncio.run(harbor.run("play", container, None))
    command = container.commands[0][0]
    assert "python -u solver.py http://game:8000" in command and "--model gpt-6.2-sol 2>&1" in command
    # No environment variable is passed into the container: settings are arguments, and the login is a file.
    assert all("env" not in options for _, options in container.commands)


def fake_codex(tmp_path, monkeypatch, account):
    """A codex command on PATH whose app server answers every request, renewing the login when asked to."""
    script = tmp_path / "bin/codex"
    script.parent.mkdir()
    script.write_text(f"""#!{sys.executable}
import json, os, sys
for line in sys.stdin:
    message = json.loads(line)
    if message.get("method") == "account/read" and message["params"] == {{"refreshToken": True}}:
        open(os.path.expandvars("$CODEX_HOME/auth.json"), "w").write(json.dumps({{"last_refresh": "2026-12-01T00:00:00Z"}}))
    if "id" in message:
        print(json.dumps({{"id": message["id"], "result": {{"account": {account!r}}}}}), flush=True)
""")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(script.parent))


def test_a_login_renewed_within_a_day_goes_to_the_container_as_it_is(monkeypatch, tmp_path):
    module = harbor_agent(monkeypatch)
    monkeypatch.setattr(module, "AUTH", tmp_path / "auth.json")
    renewed = (datetime.now(timezone.utc) - timedelta(hours=23)).isoformat()
    (tmp_path / "auth.json").write_text(json.dumps({"last_refresh": renewed}))
    monkeypatch.setenv("PATH", str(tmp_path))  # no codex to run
    module.renew_login()
    assert json.loads((tmp_path / "auth.json").read_text()) == {"last_refresh": renewed}


def test_an_older_login_is_renewed_here_in_its_own_folder(monkeypatch, tmp_path):
    module = harbor_agent(monkeypatch)
    monkeypatch.setattr(module, "AUTH", tmp_path / "auth.json")
    (tmp_path / "auth.json").write_text(json.dumps({"last_refresh": "2026-11-20T07:43:27Z"}))
    fake_codex(tmp_path, monkeypatch, {"type": "chatgpt"})
    module.renew_login()
    assert json.loads((tmp_path / "auth.json").read_text()) == {"last_refresh": "2026-12-01T00:00:00Z"}


def test_a_login_that_cannot_be_renewed_stops_the_trial_before_it_starts(monkeypatch, tmp_path):
    module = harbor_agent(monkeypatch)
    monkeypatch.setattr(module, "AUTH", tmp_path / "auth.json")
    (tmp_path / "auth.json").write_text(json.dumps({"last_refresh": "2026-11-20T07:43:27Z"}))
    fake_codex(tmp_path, monkeypatch, None)
    with pytest.raises(RuntimeError, match="codex login"):
        module.renew_login()


def test_the_harbor_agent_records_the_effort_the_model_ran_at(monkeypatch, tmp_path):
    module = harbor_agent(monkeypatch)
    harbor = module.Agent()
    harbor.logs_dir = tmp_path
    (tmp_path / "session").mkdir()
    (tmp_path / "session/events.jsonl").write_text(json.dumps({"method": "turn/started", "params": {}}) + "\n")
    records = [{"type": "session_meta"}, {"type": "turn_context", "payload": {"model": "gpt-6.2-sol", "effort": "low"}}]
    (tmp_path / "session/rollout-test.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    context = SimpleNamespace(metadata=None)
    harbor.populate_context_post_run(context)
    assert context.metadata == {"effort": "low"}
