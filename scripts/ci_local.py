#!/usr/bin/env python3
"""Runs every CI step locally, one at a time, in the same order as .github/workflows/ci.yml.

The repository has no git remote, so this script is how CI is proven. The workflow calls
this script one step at a time, so the two cannot disagree about what a step does.

Usage:
    python scripts/ci_local.py              run every step in order
    python scripts/ci_local.py --step NAME  run one step
    python scripts/ci_local.py --list       print the step names

This script uses only the standard library, so it runs on any recent Python without an
environment of its own. Each step runs its tools through uv or corepack.

The test-database step needs the local Docker `data` partial stack. When the stack is not
up the step is reported as NOT RUN, in plain words, and never as passed.
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

UV_RUN = ("uv", "run", "--frozen")
TURBO = ("corepack", "pnpm", "exec", "turbo", "run")

# FR-14: before each heavy step, require this much free memory. Below it, wait once and
# re-check, and stop if there is still too little rather than push the machine into swap.
MEMORY_FLOOR_MB = 1024
MEMORY_RECHECK_WAIT_SECONDS = 30


@dataclass(frozen=True)
class Command:
    args: tuple[str, ...]
    cwd: str = "."
    # Extra environment for this command, as pairs so the dataclass stays hashable.
    env: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Step:
    name: str
    description: str
    commands: tuple[Command, ...]
    heavy: bool = False
    # Returns a reason the step cannot run, or None when it can. A step that cannot run is
    # reported as NOT RUN, never as passed.
    precondition: Callable[[], str | None] | None = None


PYTHON_PROJECTS = (
    "apps/api-gateway",
    "apps/voice-orchestrator",
    "packages/shared-schemas/tools",
    "packages/shared-schemas/python",
)
# The billing package's tests import helper modules from its tests directory, so mypy needs it on the path.
DATABASE_PROJECT = "packages/database"
PYTEST_PROJECTS = (
    "apps/api-gateway",
    "apps/voice-orchestrator",
    "packages/shared-schemas/tools",
    # Only the tests that need no database run here; the rest are in the test-database step.
    DATABASE_PROJECT,
)
# Timing on a shared machine is not a gate: the verifier's latency measurement runs on request only.
PYTEST_EXTRA_ARGS = {"apps/voice-orchestrator": ("-m", "not performance")}
DATA_STACK_PORTS = ((5432, "PostgreSQL"), (7001, "Redis Cluster"))
STACK_CONNECT_TIMEOUT_SECONDS = 1.0


def _mypy_commands() -> tuple[Command, ...]:
    db_path = str(REPO_ROOT / "packages" / "database")
    db_needed = {"apps/api-gateway", "apps/voice-orchestrator"}
    commands = [
        Command(
            (*UV_RUN, "mypy", "--config-file", str(REPO_ROOT / "pyproject.toml"), "."),
            project,
            env=(("MYPYPATH", db_path),) if project in db_needed else (),
        )
        for project in PYTHON_PROJECTS
    ]
    commands.append(
        Command(
            (*UV_RUN, "mypy", "--config-file", str(REPO_ROOT / "pyproject.toml"), "."),
            DATABASE_PROJECT,
            env=(("MYPYPATH", "tests"),),
        )
    )
    commands.append(
        Command((*UV_RUN, "mypy", "--config-file", str(REPO_ROOT / "pyproject.toml"), "scripts", "tests"))
    )
    return tuple(commands)


def _pytest_commands() -> tuple[Command, ...]:
    commands = [
        Command((*UV_RUN, "pytest", "-q", *PYTEST_EXTRA_ARGS.get(project, ())), project)
        for project in PYTEST_PROJECTS
    ]
    # tests/adversarial/part2 holds only stack attacks, which this no-stack run deselects anyway. Its
    # conftest puts apps/api-gateway first on the import path for that gateway's `mocks` package, which
    # would hide the voice orchestrator's `mocks` from attacks 4 and 5 in the same process (SC-289).
    # The Red-Team runs it on its own: see tests/adversarial/part2/conftest.py.
    commands.append(Command((*UV_RUN, "pytest", "-q", "tests", "--ignore=tests/adversarial/part2")))
    return tuple(commands)


def _data_stack_unavailable() -> str | None:
    """Why the database tests cannot run here, or None when the data partial stack is up."""
    missing = []
    for port, name in DATA_STACK_PORTS:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=STACK_CONNECT_TIMEOUT_SECONDS):
                pass
        except OSError:
            missing.append(f"{name} on 127.0.0.1:{port}")
    if missing:
        return (
            f"needs the local Docker data partial stack (corepack pnpm stack:up data); "
            f"not reachable: {', '.join(missing)}"
        )
    return None


STEPS: tuple[Step, ...] = (
    Step(
        "install",
        "Install the locked Python and JavaScript dependencies",
        (
            Command(("uv", "sync", "--frozen", "--all-packages")),
            Command(("corepack", "pnpm", "install", "--frozen-lockfile")),
            # Turbo needs a `pnpm` binary on PATH. This puts corepack's shim in node_modules/.bin,
            # which stays local to the project (no global install). The root `postinstall` does
            # the same on a fresh install, but it does not run when the install is already current.
            Command(("corepack", "enable", "pnpm", "--install-directory", "node_modules/.bin")),
        ),
        heavy=True,
    ),
    Step(
        "lint-python",
        "Ruff lint and format check",
        (
            Command((*UV_RUN, "ruff", "check", ".")),
            Command((*UV_RUN, "ruff", "format", "--check", ".")),
        ),
    ),
    Step(
        "lint-js", "ESLint in every JavaScript package", (Command((*TURBO, "lint", "--force")),), heavy=True
    ),
    Step("types-python", "mypy strict, one project at a time", _mypy_commands(), heavy=True),
    Step(
        "types-ts",
        "tsc in every JavaScript package",
        (Command((*TURBO, "typecheck", "--force")),),
        heavy=True,
    ),
    Step("test-python", "pytest, one project at a time", _pytest_commands(), heavy=True),
    Step(
        "test-js", "vitest in every JavaScript package", (Command((*TURBO, "test", "--force")),), heavy=True
    ),
    Step(
        "test-database",
        "Database and billing tests on the real data partial stack (needs Docker)",
        (
            Command((*UV_RUN, "pytest", "-m", "stack", "-q"), DATABASE_PROJECT),
            Command((*UV_RUN, "pytest", "-m", "stack", "-q"), "apps/api-gateway"),
        ),
        heavy=True,
        precondition=_data_stack_unavailable,
    ),
    Step(
        "contract-lock",
        "Contract files match packages/shared-schemas/tools/schemas.lock.json",
        (Command((*UV_RUN, "python", "packages/shared-schemas/tools/lock.py", "--check")),),
    ),
    Step(
        "contract-drift",
        "Committed generated code matches the contracts",
        (Command((*UV_RUN, "python", "packages/shared-schemas/tools/generate.py", "--check")),),
    ),
    Step(
        "production-mock-gate",
        "Production builds refuse mock providers",
        (Command((*UV_RUN, "python", "scripts/production_mock_gate.py")),),
    ),
)
STEP_NAMES = tuple(step.name for step in STEPS)


def free_memory_mb() -> int | None:
    """Available physical memory in MB, or None where it cannot be determined."""
    # Read into a variable so that type checkers do not treat either branch as unreachable,
    # which they would otherwise do differently on Windows and on Linux.
    platform_name: str = sys.platform
    if platform_name == "win32":
        return _windows_free_memory_mb()
    try:
        for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except OSError:
        return None
    return None


def _windows_free_memory_mb() -> int | None:
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = (
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        )

    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined,unused-ignore]
        return None
    return int(status.ullAvailPhys) // (1024 * 1024)


def enforce_memory_floor(step: Step) -> bool:
    """Apply FR-14 before a heavy step. Returns False if the step must not start. No off switch."""
    available = free_memory_mb()
    if available is None or available >= MEMORY_FLOOR_MB:
        return True
    print(
        f"[{step.name}] only {available} MB free (need {MEMORY_FLOOR_MB} MB), "
        f"waiting {MEMORY_RECHECK_WAIT_SECONDS}s to re-check"
    )
    time.sleep(MEMORY_RECHECK_WAIT_SECONDS)
    available = free_memory_mb()
    if available is None or available >= MEMORY_FLOOR_MB:
        return True
    print(f"[{step.name}] stopped: only {available} MB free (FR-14). Free some memory and run CI again.")
    return False


def resolve_executable(name: str) -> str:
    """Find a tool on PATH. On Windows this finds the `.cmd` shim for `corepack`."""
    return shutil.which(name) or name


def run_command(command: Command) -> int:
    executable = resolve_executable(command.args[0])
    cwd = REPO_ROOT / command.cwd
    env_note = " ".join(f"{name}={value}" for name, value in command.env)
    prefix = f"{env_note} " if env_note else ""
    print(f"$ ({command.cwd}) {prefix}{' '.join(command.args)}", flush=True)
    environment = {**os.environ, **dict(command.env)}
    return subprocess.run([executable, *command.args[1:]], cwd=cwd, env=environment, check=False).returncode


def run_step(step: Step) -> str:
    """Run one step. Returns one of PASS, NOT RUN, FAILED or STOPPED."""
    print(f"\n=== {step.name}: {step.description}", flush=True)
    if step.precondition is not None:
        reason = step.precondition()
        if reason is not None:
            print(f"[{step.name}] NOT RUN: {reason}", flush=True)
            return "NOT RUN"
    if step.heavy and not enforce_memory_floor(step):
        return "STOPPED"
    for command in step.commands:
        code = run_command(command)
        if code != 0:
            print(f"[{step.name}] failed with exit code {code}", flush=True)
            return "FAILED"
    return "PASS"


def print_summary(results: Sequence[tuple[str, str, float]]) -> None:
    print("\n=== CI summary")
    for name, outcome, seconds in results:
        print(f"{name:<24} {outcome:<14} {seconds:8.1f}s")


def run_all() -> int:
    results: list[tuple[str, str, float]] = []
    exit_code = 0
    for step in STEPS:
        started = time.monotonic()
        outcome = run_step(step)
        results.append((step.name, outcome, time.monotonic() - started))
        if outcome in {"FAILED", "STOPPED"}:
            exit_code = 1
            break
    print_summary(results)
    return exit_code


def apply_ci_environment() -> None:
    """Keep tool prompts and telemetry out of CI runs, locally and on GitHub."""
    os.environ.setdefault("COREPACK_ENABLE_DOWNLOAD_PROMPT", "0")
    os.environ.setdefault("TURBO_TELEMETRY_DISABLED", "1")
    os.environ.setdefault("NEXT_TELEMETRY_DISABLED", "1")


def main(argv: Sequence[str] | None = None) -> int:
    apply_ci_environment()
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--step", choices=STEP_NAMES, help="run one step")
    parser.add_argument("--list", action="store_true", help="print the step names in order")
    arguments = parser.parse_args(argv)

    if arguments.list:
        print("\n".join(STEP_NAMES))
        return 0
    if arguments.step:
        step = next(item for item in STEPS if item.name == arguments.step)
        outcome = run_step(step)
        print(f"{step.name}: {outcome}")
        return 1 if outcome in {"FAILED", "STOPPED"} else 0
    return run_all()


if __name__ == "__main__":
    raise SystemExit(main())
