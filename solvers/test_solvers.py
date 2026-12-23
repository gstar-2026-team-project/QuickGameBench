"""Checks every solver in solvers/ against the requirements in README.md that a test can check.

Every check is the same for every solver. Each solver's own tests, in its folder, check what is particular to it.
"""

import ast
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
SOLVERS = sorted(d.name for d in HERE.iterdir() if (d / "solver.py").exists())


def test_every_folder_with_code_is_a_solver():
    folders = sorted(d.name for d in HERE.iterdir() if d.is_dir() and any(d.glob("*.py")))
    assert folders == SOLVERS


@pytest.mark.parametrize("solver", SOLVERS)
def test_the_solver_has_its_files(solver):
    for name in ("solver.py", "agent.py", "job.yaml", "README.md"):
        assert (HERE / solver / name).is_file(), name


@pytest.mark.parametrize("solver", SOLVERS)
def test_its_harbor_agent_is_the_class_agent(solver):
    tree = ast.parse((HERE / solver / "agent.py").read_text())
    assert "Agent" in [node.name for node in tree.body if isinstance(node, ast.ClassDef)]


@pytest.mark.parametrize("solver", SOLVERS)
def test_its_job_runs_its_own_agent_on_the_tasks(solver):
    job = yaml.safe_load((HERE / solver / "job.yaml").read_text())
    assert job["agents"] and all(agent["import_path"] == f"solvers.{solver}.agent:Agent" for agent in job["agents"])
    assert [dataset["path"] for dataset in job["datasets"]] == ["tasks"]


@pytest.mark.parametrize("solver", SOLVERS)
def test_it_reads_no_environment_variables(solver):
    for path in (HERE / solver).glob("*.py"):
        text = path.read_text()
        assert "os.environ" not in text and "getenv" not in text, path.name


@pytest.mark.parametrize("solver", SOLVERS)
def test_it_names_no_other_solver(solver):
    others = [other for other in SOLVERS if other != solver]
    for path in (HERE / solver).iterdir():
        if path.suffix in (".py", ".yaml", ".md"):
            text = path.read_text()
            assert not [other for other in others if other in text], path.name
