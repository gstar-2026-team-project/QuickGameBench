import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from game_tools import GameTools  # noqa: E402


class FakeSession:
    def __init__(self):
        self.sent = []

    def act(self, action, notes=None):
        self.sent.append((action, notes))


def test_the_agents_own_words_are_recorded_as_notes():
    session = FakeSession()
    tools = GameTools(session)
    tools.note("  The I piece goes in the well.  ")
    tools.note("   ")  # nothing to record
    assert [(a.is_empty(), n) for a, n in session.sent] == [(True, "The I piece goes in the well.")]


class StepSession(FakeSession):
    frame_index, done, brief = 0, False, ""

    def latest_frame(self):
        import numpy as np
        return np.zeros((8, 8, 3), dtype=np.uint8)

    def wait_for_frame(self, after, timeout=None):
        self.frame_index = after + 1
        return self.frame_index


def test_an_action_lasts_the_frames_it_names():
    import asyncio
    session = StepSession()
    _, text = asyncio.run(GameTools(session).act([{"keys_down": ["ArrowDown"], "frames": 5}, {"frames": 2}]))
    # The down on frame 1, the first new frame, held through frame 7, then released at the end of the act.
    assert [a.keys_down for a, _ in session.sent] == [{"ArrowDown"}, set()] and session.sent[-1][0].keys_up == {"ArrowDown"}
    assert text.startswith("Applied 2 action(s) over 7 frame(s). frame 9")


def test_the_first_input_waits_for_a_new_frame():
    import asyncio
    session = StepSession()
    sent_at = []
    session.act = lambda action, notes=None: sent_at.append(session.frame_index)
    asyncio.run(GameTools(session).act([{"cursor": [10, 10], "mouse_down": ["left"]}, {"cursor": [50, 50]}]))
    # The press, the move and the release each follow a new frame, so no two reach the server within one frame.
    assert sent_at == [1, 2, 3]


def test_an_act_that_starts_by_waiting_adds_no_frame():
    import asyncio
    session = StepSession()
    sent_at = []
    session.act = lambda action, notes=None: sent_at.append(session.frame_index)
    asyncio.run(GameTools(session).act([{"frames": 3}, {"keys_down": ["a"], "keys_up": ["a"]}]))
    assert sent_at == [3] and session.frame_index == 4


def test_an_act_takes_at_most_48_frames():
    import asyncio
    session = StepSession()
    asyncio.run(GameTools(session).act([{"frames": 40}, {"frames": 40}, {"keys_down": ["a"]}]))
    assert session.frame_index == 48 and session.sent == []


def test_an_empty_act_returns_the_latest_screen():
    import asyncio
    session = StepSession()
    session.frame_index = 30
    _, text = asyncio.run(GameTools(session).act([]))
    assert text.startswith("Applied 0 action(s) over 0 frame(s). frame 30") and session.sent == []


def test_acts_sent_together_run_one_after_the_other():
    import asyncio

    async def both():
        tools = GameTools(StepSession())
        return await asyncio.gather(tools.act([{"frames": 3}]), tools.act([{"frames": 2}]))

    (_, first), (_, second) = asyncio.run(both())
    assert first.startswith("Applied 1 action(s) over 3 frame(s). frame 3") and second.startswith("Applied 1 action(s) over 2 frame(s). frame 5")


def test_an_act_ends_with_every_key_and_button_released():
    import asyncio

    class Session(FakeSession):
        frame_index, done, brief = 0, False, ""

        def latest_frame(self):
            import numpy as np
            return np.zeros((8, 8, 3), dtype=np.uint8)

        def wait_for_frame(self, after, timeout=None):
            self.frame_index = after + 1
            return self.frame_index

    session = Session()
    asyncio.run(GameTools(session).act([{"keys_down": ["ArrowLeft"]}, {"keys_down": ["x"], "keys_up": ["x"]}, {"mouse_down": ["left"]}]))
    last = session.sent[-1][0]
    assert last.keys_up == {"ArrowLeft"} and last.mouse_up == {"left"}


HERE = Path(__file__).resolve().parent


def load(name, monkeypatch):
    """One of this folder's modules, by its path, since another folder's module of the same name can be on sys.path."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


def test_the_trace_keeps_the_exact_instructions(monkeypatch, tmp_path):
    traces = load("traces", monkeypatch)
    monkeypatch.setattr(traces, "RECORDINGS", tmp_path / "recordings")
    monkeypatch.setattr(traces, "CLAUDE_SESSIONS", tmp_path / "sessions")
    (tmp_path / "sessions/project").mkdir(parents=True)
    (tmp_path / "sessions/project/thread.jsonl").write_text("{}\n")
    prompt = "The instructions this run was given."
    folder = traces.save_claude_code("thread", "recording", 0, prompt)
    assert (folder / "instructions.txt").read_text() == prompt
    assert (folder / "trace.html").is_file()
    # The trajectory's system message is what the run was given, whatever the instructions are now.
    trajectory = traces.to_atif(folder, tmp_path / "export", "different instructions")
    assert trajectory["steps"][0]["message"] == prompt
    assert (tmp_path / "export/session/instructions.txt").read_text() == prompt
    assert not (tmp_path / "export/session/trace.html").exists()


def test_a_trace_without_instructions_uses_the_current_ones(monkeypatch, tmp_path):
    load("game_tools", monkeypatch)
    traces = load("traces", monkeypatch)
    folder = tmp_path / "older"
    folder.mkdir()
    (folder / "thread.jsonl").write_text("{}\n")
    assert traces.to_atif(folder, tmp_path / "given", "given instructions")["steps"][0]["message"] == "given instructions"
    assert traces.to_atif(folder, tmp_path / "current")["steps"][0]["message"] == sys.modules["game_tools"].instructions()


def test_each_agent_step_starts_with_how_long_it_took(monkeypatch, tmp_path):
    traces = load("traces", monkeypatch)
    folder = tmp_path / "run"
    folder.mkdir()
    first = {"output_tokens": 120, "output_tokens_details": {"thinking_tokens": 80}}
    second = {"output_tokens": 7, "output_tokens_details": {"thinking_tokens": 0}}
    rows = [
        {"type": "user", "timestamp": "2027-01-15T08:00:00.000Z", "message": {"role": "user", "content": [{"type": "text", "text": "The game has started."}]}},
        {"type": "assistant", "timestamp": "2027-01-15T08:00:01.200Z", "message": {"id": "first", "content": [{"type": "thinking", "thinking": "Move left."}], "usage": first}},
        {"type": "assistant", "timestamp": "2027-01-15T08:00:01.234Z", "message": {"id": "first", "content": [{"type": "tool_use", "id": "call", "name": "mcp__game__act", "input": {"actions": []}}], "usage": first}},
        {"type": "user", "timestamp": "2027-01-15T08:00:01.746Z", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call", "content": [{"type": "text", "text": "frame 30"}]}]}},
        {"type": "assistant", "timestamp": "2027-01-15T08:00:02.696Z", "message": {"id": "second", "content": [{"type": "text", "text": "Done."}], "usage": second}},
    ]
    (folder / "thread.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    steps = [step for step in traces.to_atif(folder, tmp_path / "export", "instructions")["steps"] if step["source"] == "agent"]
    # The model takes from its input to the end of its reply, and act from there to the tool result. The thinking
    # tokens are among the output tokens.
    assert [step["message"] for step in steps] == ["<metadata>\nmodel 1.234 s\nact 0.512 s\noutput 120 tokens (including 80 thinking)\n</metadata>",
                                                   "Done.\n<metadata>\nmodel 0.950 s\noutput 7 tokens (including 0 thinking)\n</metadata>"]
    assert [step["extra"] for step in steps] == [{"model_seconds": 1.234, "act_seconds": 0.512, "thinking_tokens": 80},
                                                 {"model_seconds": 0.95, "thinking_tokens": 0}]


def test_the_model_and_the_token_file_are_arguments(monkeypatch):
    import pytest
    pytest.importorskip("claude_agent_sdk")
    load("game_tools", monkeypatch)
    load("traces", monkeypatch)
    solver = load("solver", monkeypatch)
    defaults = solver.arguments([])
    assert (defaults.server, defaults.game, defaults.model, defaults.oauth_token_file) == ("http://127.0.0.1:8000", "clear-two", "claude-opus-5-5", None)
    given = solver.arguments(["http://game:8000", "circles", "--model", "claude-fable-5-1", "--oauth-token-file", "/root/token"])
    assert (given.server, given.game, given.model, given.oauth_token_file) == ("http://game:8000", "circles", "claude-fable-5-1", "/root/token")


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
    return load("agent", monkeypatch)


class Container:
    """A task's main container, recording what it is given."""

    def __init__(self):
        self.files, self.commands = [], []

    async def upload_dir(self, staged, remote):
        self.files = sorted(str(p.relative_to(staged)) for p in staged.rglob("*") if p.is_file())

    async def upload_file(self, source, remote):
        self.files.append(remote)

    async def exec(self, command, **kwargs):
        from types import SimpleNamespace
        self.commands.append((command, kwargs))
        return SimpleNamespace(return_code=0, stderr="", stdout="")


def test_the_harbor_agent_stages_this_solver_and_runs_it_with_harbors_model(monkeypatch, tmp_path):
    import asyncio
    module = harbor_agent(monkeypatch)
    monkeypatch.setattr(module, "TOKEN", tmp_path / "oauth-token")
    (tmp_path / "oauth-token").write_text("not a real token\n")
    agent = module.Agent()
    agent.model_name = "anthropic/claude-opus-5-5"
    container = Container()
    asyncio.run(agent.setup(container))
    # The framework, this solver's folder without its tests, and the token file.
    assert "solvers/claude-agent-sdk/solver.py" in container.files and "framework/client.py" in container.files
    assert container.files[-1] == module.REMOTE_TOKEN
    assert all(f.startswith(("framework/", "solvers/claude-agent-sdk/")) and "/test_" not in f for f in container.files[:-1])
    container.commands.clear()
    asyncio.run(agent.run("play", container, None))
    command, options = container.commands[0]
    assert 'python -u solver.py http://game:8000 "$(' in command
    assert f"--model claude-opus-5-5 --oauth-token-file {module.REMOTE_TOKEN} 2>&1" in command
    # No environment variable is passed into the container: settings are arguments, and the token is a file.
    assert all("env" not in options for _, options in container.commands)


def test_the_harbor_agent_needs_the_token_file_before_it_starts(monkeypatch, tmp_path):
    import asyncio
    import pytest
    module = harbor_agent(monkeypatch)
    monkeypatch.setattr(module, "TOKEN", tmp_path / "missing")
    container = Container()
    with pytest.raises(RuntimeError, match="claude setup-token"):
        asyncio.run(module.Agent().setup(container))
    assert container.files == [] and container.commands == []


def test_the_harbor_agent_records_the_effort_the_model_ran_at(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    module = harbor_agent(monkeypatch)
    agent = module.Agent()
    agent.logs_dir, agent.model_name = tmp_path, "claude-opus-5-5"
    (tmp_path / "session").mkdir()
    records = [{"type": "user"}, {"type": "api-request", "params": {"output_config": {"effort": "low"}}}]
    (tmp_path / "session/thread.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    context = SimpleNamespace(metadata=None)
    agent.populate_context_post_run(context)
    assert context.metadata == {"effort": "low"}


def test_the_harbor_agent_prices_a_model_the_sdk_does_not_know(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    module = harbor_agent(monkeypatch)
    agent = module.Agent()
    (tmp_path / "session").mkdir()
    (tmp_path / "solver.log").write_text("agent turn ended: success, about $0.0439 at API prices so far\n")
    usage = {"input_tokens": 1000, "output_tokens": 2000, "cache_read_input_tokens": 100000,
             "cache_creation": {"ephemeral_5m_input_tokens": 3000, "ephemeral_1h_input_tokens": 4000}}
    record = {"type": "assistant", "message": {"id": "one", "model": "claude-opus-5-6", "usage": usage}}
    # A response is in the log once for each of its blocks, and counts once.
    (tmp_path / "session/thread.jsonl").write_text((json.dumps(record) + "\n") * 2)
    for model, cost in (("anthropic/claude-opus-5-6", 0.111), ("claude-opus-5-5", 0.0439)):
        agent.logs_dir, agent.model_name = tmp_path, model
        context = SimpleNamespace(metadata=None)
        agent.populate_context_post_run(context)
        assert context.cost_usd == cost
