"""Partial local stacks: the unit tests in JavaScript, and checks against the real compose file."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
COMPOSE_FILE = REPO_ROOT / "infra" / "docker" / "docker-compose.local.yml"
STACK_SCRIPT = REPO_ROOT / "scripts" / "stack.mjs"

REDIS_NODES = [f"redis-{index}" for index in range(1, 7)]

# The Chief Architect's definition of each partial stack, written out independently of the code.
EXPECTED_SERVICES = {
    "data": {"postgres", *REDIS_NODES, "redis-cluster-init"},
    "media": {*REDIS_NODES, "redis-cluster-init", "livekit-server", "livekit-sip"},
}
MARGIN_MB = 100

PLAN_SCRIPT = """
import { planStack } from './scripts/stack-lib.mjs';
let input = '';
for await (const chunk of process.stdin) input += chunk;
const { args, config } = JSON.parse(input);
console.log(JSON.stringify(planStack(args, config)));
"""


def compose() -> dict[str, Any]:
    document = yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def services() -> dict[str, dict[str, Any]]:
    declared: dict[str, dict[str, Any]] = compose()["services"]
    return declared


def plan(*args: str) -> dict[str, Any]:
    """Runs the real planning code from scripts/stack-lib.mjs on the real compose file."""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", PLAN_SCRIPT],
        cwd=REPO_ROOT,
        input=json.dumps({"args": list(args), "config": compose()}),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    planned: dict[str, Any] = json.loads(result.stdout)
    return planned


def megabytes(limit: str) -> int:
    assert limit.endswith("m"), f"memory limits are written in megabytes: {limit}"
    return int(limit[:-1])


def test_javascript_unit_tests_pass() -> None:
    result = subprocess.run(
        ["node", "--test", "tests/stack-lib.test.mjs"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("name", sorted(EXPECTED_SERVICES))
def test_partial_stack_starts_exactly_the_ruled_services(name: str) -> None:
    assert set(plan(name)["services"]) == EXPECTED_SERVICES[name]


@pytest.mark.parametrize("name", sorted(EXPECTED_SERVICES))
def test_floor_is_the_sum_of_the_compose_limits_plus_the_margin(name: str) -> None:
    declared = services()
    expected = (
        sum(megabytes(declared[service]["mem_limit"]) for service in EXPECTED_SERVICES[name]) + MARGIN_MB
    )
    assert plan(name)["floorMb"] == expected


def test_floor_values_on_the_current_compose_file() -> None:
    assert plan("data")["floorMb"] == 580
    assert plan("media")["floorMb"] == 772


def test_full_stack_keeps_its_fixed_floor() -> None:
    planned = plan()
    assert planned["floorMb"] == 1024
    assert planned["isPartial"] is False
    assert planned["services"] == []


@pytest.mark.parametrize("name", sorted(EXPECTED_SERVICES))
def test_partial_stack_contains_every_dependency_of_its_services(name: str) -> None:
    # Compose starts dependencies on its own, so a missing one would run outside the floor.
    declared = services()
    selected = EXPECTED_SERVICES[name]
    for service in selected:
        for dependency in declared[service].get("depends_on", {}):
            assert dependency in selected, f"{name}: {service} needs {dependency}, which is not in the stack"


@pytest.mark.parametrize("name", sorted(EXPECTED_SERVICES))
def test_partial_stack_uses_only_registry_images(name: str) -> None:
    # scripts/stack.mjs skips the image build for partial stacks.
    for service in EXPECTED_SERVICES[name]:
        assert "build" not in services()[service], f"{service} would need a build"


@pytest.mark.parametrize("name", sorted(EXPECTED_SERVICES))
def test_every_one_shot_job_is_either_awaited_or_run_separately(name: str) -> None:
    # A one-shot job has no health check. `compose up --wait` only understands one when another
    # selected service waits for it to complete; otherwise it must be listed as a separate job.
    declared = services()
    selected = EXPECTED_SERVICES[name]
    awaited = {
        dependency
        for service in selected
        for dependency, options in declared[service].get("depends_on", {}).items()
        if options["condition"] == "service_completed_successfully"
    }
    one_shots = {service for service in selected if "healthcheck" not in declared[service]}
    planned = plan(name)
    assert set(planned["jobs"]) == one_shots - awaited
    assert set(planned["upServices"]) == selected - set(planned["jobs"])


def test_every_long_running_service_has_a_health_check() -> None:
    # Partial stacks identify one-shot jobs by the absence of a health check.
    for name, service in services().items():
        if name != "redis-cluster-init":
            assert "healthcheck" in service, f"{name} has no health check"


def test_stack_script_passes_the_arguments_of_up_to_the_plan() -> None:
    text = STACK_SCRIPT.read_text(encoding="utf-8")
    assert "await up(rest)" in text
    assert re.search(r"enforceMemoryFloor\(plan\.floorMb\)", text)
