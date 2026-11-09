"""CI on GitHub and the local runner stay the same list of steps, in the same order."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
CI_LOCAL_SCRIPT = REPO_ROOT / "scripts" / "ci_local.py"

EXPECTED_ORDER = (
    "install",
    "lint-python",
    "lint-js",
    "types-python",
    "types-ts",
    "test-python",
    "test-js",
    "test-database",
    "contract-lock",
    "contract-drift",
    "production-mock-gate",
)


def load_ci_local() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ci_local", CI_LOCAL_SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolves annotations through sys.modules, so the module must be registered.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def workflow_steps() -> list[dict[str, Any]]:
    workflow = yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["ci"]["steps"]
    assert isinstance(steps, list)
    return steps


def test_workflow_runs_exactly_the_local_steps_in_order() -> None:
    commands = [step["run"] for step in workflow_steps() if "run" in step]
    assert commands == [f"python3 scripts/ci_local.py --step {name}" for name in EXPECTED_ORDER]


def test_local_runner_has_the_same_steps_in_the_same_order() -> None:
    assert load_ci_local().STEP_NAMES == EXPECTED_ORDER


def test_workflow_step_names_match_the_step_they_run() -> None:
    for step in workflow_steps():
        if "run" in step:
            assert step["run"].endswith(f"--step {step['name']}")


def test_every_action_is_pinned_to_a_full_commit_hash() -> None:
    for step in workflow_steps():
        if "uses" not in step:
            continue
        _, _, reference = str(step["uses"]).partition("@")
        assert len(reference) == 40, f"{step['uses']} is not pinned to a commit hash"
        assert all(character in "0123456789abcdef" for character in reference)


def test_memory_floor_has_no_off_switch() -> None:
    # FR-14 is binding, so neither runner may offer a way to start a heavy step below the floor.
    scripts = (CI_LOCAL_SCRIPT, REPO_ROOT / "scripts" / "stack.mjs", REPO_ROOT / "scripts" / "stack-lib.mjs")
    for script in scripts:
        assert "SKIP_MEMORY" not in script.read_text(encoding="utf-8"), f"{script.name} can skip FR-14"


def test_gate_step_runs_the_gate_script_through_the_project_environment() -> None:
    module = load_ci_local()
    step = next(item for item in module.STEPS if item.name == "production-mock-gate")
    commands = [command.args for command in step.commands]
    assert any(
        args[-1] == "scripts/production_mock_gate.py" and args[:3] == module.UV_RUN for args in commands
    )


def test_voice_tests_exclude_performance_timing_as_a_gate() -> None:
    module = load_ci_local()
    step = next(item for item in module.STEPS if item.name == "test-python")
    voice = [command for command in step.commands if command.cwd == "apps/voice-orchestrator"]
    assert voice, "the voice-orchestrator tests must be part of test-python"
    assert all("not performance" in command.args for command in voice)


def test_database_project_is_type_checked_with_its_test_path() -> None:
    module = load_ci_local()
    step = next(item for item in module.STEPS if item.name == "types-python")
    database = [command for command in step.commands if command.cwd == "packages/database"]
    assert database, "packages/database must be part of types-python"
    assert all(("MYPYPATH", "tests") in command.env for command in database)


def test_database_step_reports_not_run_when_the_stack_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    module = load_ci_local()
    step = next(item for item in module.STEPS if item.name == "test-database")
    monkeypatch.setattr(
        module,
        "run_command",
        lambda _command: pytest.fail("the step must not run its commands without the stack"),
    )
    monkeypatch.setattr(module.socket, "create_connection", _refuse_connection)
    assert module.run_step(step) == "NOT RUN"


def _refuse_connection(*_args: object, **_kwargs: object) -> None:
    raise OSError("connection refused")
