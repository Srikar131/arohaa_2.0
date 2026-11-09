#!/usr/bin/env python3
"""The production mock gate (ADR-009, SC-117, FR-09, FR-10).

Fails if a production env file enables mocks, if a production image contains a mock, or if a class
tagged MOCK_PROVIDER_NOT_FOR_PROD is importable from production code paths. It also proves the
provider gate refuses every mock, and prints the full list of mocks in place for the Red-Team
and the founder package.

Run through CI with `python scripts/ci_local.py --step production-mock-gate`, or directly with
`uv run --frozen python scripts/production_mock_gate.py`. Image inspection needs Docker and locally
built production images. Without them that check says NOT CHECKED in plain words, and the rest of
the gate still decides the result. `--require-images` makes a missing image a failure.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "packages" / "shared-schemas" / "python"))

TAG = "MOCK_PROVIDER_NOT_FOR_PROD"
MOCK_APPS = ("api-gateway", "voice-orchestrator")
GATE_MODULE = REPO_ROOT / "packages" / "shared-schemas" / "python" / "arohha_contracts" / "provider_gate.py"
PRODUCTION_ROOTS = ("apps", "packages")
SKIPPED_DIRS = frozenset(
    {
        "mocks",
        "tests",
        "ts-tests",
        ".git",
        ".venv",
        "node_modules",
        ".next",
        ".turbo",
        "dist",
        "build",
        "coverage",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".secrets",
        "worktrees",
    }
)
# These hold developer secrets or generated credentials. They are never opened (standing rule 7).
NEVER_READ_ENV_FILES = frozenset({".env", ".env.local", ".env.local-stack"})
ENV_FILE_NAME = re.compile(r"^\.env([._-].*)?$|\.env$|^env\.|[._-]env[._-]", re.IGNORECASE)
PRODUCTION_ENV_NAME = re.compile(r"(^|[._-])prod(uction)?([._-]|$)", re.IGNORECASE)
MOCK_MODULE_STRING = re.compile(r"^mocks(\.[A-Za-z_][A-Za-z0-9_]*)+$")
PRODUCTION_IMAGES = ("arohha-api-gateway:production", "arohha-voice-worker:production")
HELPER_BASE_CLASSES = frozenset({"Protocol", "Enum", "StrEnum", "IntEnum", "NamedTuple", "TypedDict"})


@dataclass(frozen=True)
class Problem:
    check: str
    detail: str


@dataclass(frozen=True)
class MockClass:
    """One top-level class in a mocks package, as read from the file."""

    app: str
    file: Path
    name: str
    tagged: bool
    is_adapter: bool


def walk_files(root: Path, *, skip_dirs: frozenset[str] = SKIPPED_DIRS) -> Iterator[Path]:
    """Every file under ``root``, skipping generated and secret directories, in a stable order."""
    for path in sorted(root.iterdir()):
        if path.is_dir():
            if path.name not in skip_dirs:
                yield from walk_files(path, skip_dirs=skip_dirs)
        else:
            yield path


# ---------------------------------------------------------------------------------------------------
# 1. Production env files never enable mocks.
# ---------------------------------------------------------------------------------------------------


def parse_env_file(text: str) -> dict[str, str]:
    """KEY=VALUE lines. Unquoted values lose trailing comments."""
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.removeprefix("export ").partition("=")
        name = name.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        else:
            value = value.split(" #", 1)[0].strip()
        values[name] = value
    return values


def is_production_env_file(path: Path, values: dict[str, str]) -> bool:
    return bool(PRODUCTION_ENV_NAME.search(path.name)) or values.get("APP_ENV") == "production"


def production_env_problems(root: Path) -> tuple[list[Problem], list[Path]]:
    """Check every production env file under the repository."""
    problems: list[Problem] = []
    production_files: list[Path] = []
    for path in walk_files(root):
        if path.name in NEVER_READ_ENV_FILES or not ENV_FILE_NAME.search(path.name):
            continue
        if not path.is_file():
            continue
        try:
            values = parse_env_file(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        if not is_production_env_file(path, values):
            continue
        production_files.append(path)
        relative = path.relative_to(root).as_posix()
        allow = values.get("ALLOW_MOCK_PROVIDERS")
        if allow != "false":
            problems.append(
                Problem(
                    "production env", f"{relative}: ALLOW_MOCK_PROVIDERS is {allow!r}, it must be 'false'"
                )
            )
        for name, value in values.items():
            if name.startswith("PROVIDER_") and "mock" in value.lower():
                problems.append(Problem("production env", f"{relative}: {name}={value!r} selects a mock"))
    return problems, production_files


# ---------------------------------------------------------------------------------------------------
# 2. Production code paths cannot import a mock.
# ---------------------------------------------------------------------------------------------------


def is_mock_module(name: str) -> bool:
    return name == "mocks" or name.startswith("mocks.")


def _literal_argument(call: ast.Call) -> str | None:
    if call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
        return call.args[0].value
    return None


def _call_name(call: ast.Call) -> str:
    target = call.func
    if isinstance(target, ast.Attribute):
        return target.attr
    if isinstance(target, ast.Name):
        return target.id
    return ""


def _tagged_class_attribute(node: ast.ClassDef) -> bool:
    """True if the class body assigns the tag: ``MOCK_PROVIDER_NOT_FOR_PROD = True``."""
    for statement in node.body:
        target = None
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
        elif isinstance(statement, ast.AnnAssign):
            target = statement.target
        if isinstance(target, ast.Name) and target.id == TAG:
            return True
    return False


def static_import_problems(root: Path) -> tuple[list[Problem], int]:
    """Scan production code for anything that could load a mock."""
    problems: list[Problem] = []
    scanned = 0
    for top in PRODUCTION_ROOTS:
        if not (root / top).is_dir():
            continue
        for path in walk_files(root / top):
            if path.suffix != ".py":
                continue
            scanned += 1
            relative = path.relative_to(root).as_posix()
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            is_gate_module = path.resolve() == GATE_MODULE.resolve()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if is_mock_module(alias.name):
                            problems.append(Problem("static import", f"{relative}: imports {alias.name}"))
                elif isinstance(node, ast.ImportFrom):
                    if node.module and is_mock_module(node.module):
                        problems.append(Problem("static import", f"{relative}: imports from {node.module}"))
                    # SC-262: "from . import mocks" has module None; the alias names the mock.
                    for alias in node.names:
                        if is_mock_module(alias.name):
                            problems.append(Problem("static import", f"{relative}: imports {alias.name}"))
                elif isinstance(node, ast.Call) and _call_name(node) in {"import_module", "__import__"}:
                    argument = _literal_argument(node)
                    if argument is not None and is_mock_module(argument):
                        problems.append(
                            Problem("static import", f"{relative}: imports {argument} dynamically")
                        )
                elif isinstance(node, ast.ClassDef) and _tagged_class_attribute(node):
                    problems.append(
                        Problem(
                            "tagged class", f"{relative}: class {node.name} carries {TAG} in production code"
                        )
                    )
                elif (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and not is_gate_module
                    and MOCK_MODULE_STRING.match(node.value)
                ):
                    problems.append(Problem("static import", f"{relative}: names mock module {node.value!r}"))
    return problems, scanned


# ---------------------------------------------------------------------------------------------------
# 3. Every mock class is tagged, and every adapter is catalogued.
# ---------------------------------------------------------------------------------------------------


def _is_helper_class(node: ast.ClassDef) -> bool:
    """Data-only and error classes cannot be used as a provider, so they carry no tag."""
    for decorator in node.decorator_list:
        name = (
            decorator.func.id
            if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Name)
            else getattr(decorator, "id", "")
        )
        if name == "dataclass":
            return True
    for base in node.bases:
        base_name = base.id if isinstance(base, ast.Name) else getattr(base, "attr", "")
        if base_name in HELPER_BASE_CLASSES or base_name.endswith(("Error", "Exception")):
            return True
    return False


def mock_module_files(root: Path, app: str) -> list[Path]:
    directory = root / "apps" / app / "mocks"
    return sorted(path for path in directory.glob("*.py")) if directory.is_dir() else []


def enumerate_mock_classes(root: Path) -> tuple[list[MockClass], list[Problem]]:
    """Every class in every mocks module. Behaviour classes must be tagged; modules say so too."""
    classes: list[MockClass] = []
    problems: list[Problem] = []
    for app in MOCK_APPS:
        for path in mock_module_files(root, app):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            relative = path.relative_to(root).as_posix()
            if TAG not in (ast.get_docstring(tree) or ""):
                problems.append(Problem("mock tag", f"{relative}: module docstring does not carry {TAG}"))
            for node in tree.body:
                if not isinstance(node, ast.ClassDef) or _is_helper_class(node):
                    continue
                tagged = _tagged_class_attribute(node)
                is_adapter = any(
                    isinstance(statement, ast.AnnAssign | ast.Assign)
                    and any(
                        isinstance(target, ast.Name) and target.id == "adapter_name"
                        for target in (
                            [statement.target] if isinstance(statement, ast.AnnAssign) else statement.targets
                        )
                    )
                    for statement in node.body
                )
                classes.append(MockClass(app, path, node.name, tagged, is_adapter))
                if not tagged:
                    problems.append(
                        Problem("mock tag", f"{relative}: class {node.name} does not carry {TAG}")
                    )
    return classes, problems


def catalog_problems(root: Path, classes: Sequence[MockClass]) -> list[Problem]:
    """The gate's catalog and the files on disk must agree exactly."""
    from arohha_contracts.provider_gate import all_mock_adapters

    problems: list[Problem] = []
    adapters = list(all_mock_adapters())
    catalogued = {(spec.app, spec.class_name) for spec in adapters}
    for spec in adapters:
        module_path = root / "apps" / spec.app / Path(*spec.module.split(".")).with_suffix(".py")
        if not module_path.is_file():
            problems.append(Problem("catalog", f"{spec.qualified_name}: {module_path} does not exist"))
            continue
        if not any(item.app == spec.app and item.name == spec.class_name and item.tagged for item in classes):
            problems.append(Problem("catalog", f"{spec.qualified_name}: no tagged class with that name"))
    for item in classes:
        if item.is_adapter and (item.app, item.name) not in catalogued:
            problems.append(
                Problem(
                    "catalog",
                    f"{item.file.relative_to(root).as_posix()}: adapter {item.name} is not catalogued",
                )
            )
    return problems


# ---------------------------------------------------------------------------------------------------
# 4. The gate refuses every mock.
# ---------------------------------------------------------------------------------------------------


def gate_refusal_problems() -> list[Problem]:
    from arohha_contracts.provider_gate import (
        MockProviderRefusedError,
        all_mock_adapters,
        get_provider,
        provider_variable,
    )

    problems: list[Problem] = []
    environments = (
        {"APP_ENV": "production", "ALLOW_MOCK_PROVIDERS": "true"},
        {"APP_ENV": "production", "ALLOW_MOCK_PROVIDERS": "false"},
        {"APP_ENV": "development", "ALLOW_MOCK_PROVIDERS": "false"},
        {"APP_ENV": "development", "ALLOW_MOCK_PROVIDERS": "True"},
        {"APP_ENV": "development"},
    )
    for spec in all_mock_adapters():
        for environment in environments:
            environ = {**environment, provider_variable(spec.port): spec.name}
            try:
                get_provider(spec.port, environ=environ)
            except MockProviderRefusedError as error:
                if spec.class_name not in str(error):
                    problems.append(Problem("gate", f"{spec.class_name}: refusal does not name the mock"))
            else:
                problems.append(Problem("gate", f"{spec.class_name}: not refused with {environment}"))
    return problems


# ---------------------------------------------------------------------------------------------------
# 5. Production images contain no mock.
# ---------------------------------------------------------------------------------------------------

IMAGE_INSPECTION_SCRIPT = """
import importlib, json, os
tag = 'MOCK_PROVIDER_NOT_FOR_PROD'
allowed_tag_files = ('arohha_contracts/provider_gate.py', 'arohha_contracts/providers.py')
mock_dirs, tagged_files = [], []
for root in ('/srv/app', '/srv/venv/lib'):
    for directory, subdirs, files in os.walk(root):
        for name in subdirs:
            if name == 'mocks':
                mock_dirs.append(os.path.join(directory, name))
        for name in files:
            path = os.path.join(directory, name)
            if name.endswith('.py') and not path.endswith(allowed_tag_files):
                try:
                    if tag in open(path, encoding='utf-8', errors='ignore').read():
                        tagged_files.append(path)
                except OSError:
                    pass
try:
    importlib.import_module('mocks')
    import_result = 'imported'
except ModuleNotFoundError as error:
    import_result = 'ModuleNotFoundError'
report = {'mock_dirs': mock_dirs, 'tagged_files': tagged_files, 'import_mocks': import_result}
print('IMAGE_REPORT ' + json.dumps(report))
"""


def docker_available() -> bool:
    docker = shutil.which("docker")
    if docker is None:
        return False
    try:
        result = subprocess.run(
            [docker, "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def image_present(docker: str, image: str) -> bool:
    result = subprocess.run(
        [docker, "image", "inspect", image], capture_output=True, text=True, timeout=30, check=False
    )
    return result.returncode == 0


def image_problems(docker: str, image: str) -> list[Problem]:
    """Run the inspection inside the image, with no network and a memory limit (FR-14)."""
    result = subprocess.run(
        [
            docker,
            "run",
            "--rm",
            "--network",
            "none",
            "--memory",
            "256m",
            "--memory-swap",
            "256m",
            "--entrypoint",
            "python",
            image,
            "-c",
            IMAGE_INSPECTION_SCRIPT,
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if result.returncode != 0:
        return [Problem("image", f"{image}: inspection failed: {result.stderr.strip()[-400:]}")]
    report_lines = [line for line in result.stdout.splitlines() if line.startswith("IMAGE_REPORT ")]
    if not report_lines:
        return [Problem("image", f"{image}: inspection produced no report")]
    report = json.loads(report_lines[-1].removeprefix("IMAGE_REPORT "))
    problems = [Problem("image", f"{image}: mock directory {path}") for path in report["mock_dirs"]]
    problems += [Problem("image", f"{image}: file carries {TAG}: {path}") for path in report["tagged_files"]]
    if report["import_mocks"] != "ModuleNotFoundError":
        problems.append(Problem("image", f"{image}: `import mocks` did not raise ModuleNotFoundError"))
    return problems


# ---------------------------------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------------------------------


def print_inventory(root: Path, classes: Sequence[MockClass]) -> None:
    """The full list of mocks in place, for the Red-Team and the founder package (Doc 13 rule 3)."""
    from arohha_contracts.provider_gate import all_mock_adapters

    print("\nMocks in place (every one is refused in production, none is production-ready):")
    print(f"  {'app':<20} {'port':<20} {'adapter':<15} class")
    adapters = sorted(all_mock_adapters(), key=lambda spec: (spec.app, spec.port.value, spec.name))
    for spec in adapters:
        print(f"  {spec.app:<20} {spec.port.value:<20} {spec.name:<15} {spec.class_name} ({spec.module})")
    helpers = [item for item in classes if not item.is_adapter]
    print(f"Tagged helper classes in mocks packages: {len(helpers)}")
    for item in helpers:
        print(f"  {item.app:<20} {item.name} ({item.file.relative_to(root).as_posix()})")


def report_section(title: str, problems: Sequence[Problem], detail: str) -> None:
    status = "PASS" if not problems else "FAIL"
    print(f"[{status}] {title}: {detail}")
    for problem in problems:
        print(f"    {problem.check}: {problem.detail}")


def run_gate(root: Path, *, require_images: bool) -> int:
    print("=== PRODUCTION MOCK GATE")
    all_problems: list[Problem] = []

    env_problems, production_env_files = production_env_problems(root)
    names = ", ".join(path.relative_to(root).as_posix() for path in production_env_files) or "none found"
    report_section("production env files disable mocks", env_problems, f"checked {names}")
    all_problems += env_problems

    static_problems, scanned = static_import_problems(root)
    report_section(
        "no production code path can import a mock", static_problems, f"{scanned} Python files scanned"
    )
    all_problems += static_problems

    classes, tag_problems = enumerate_mock_classes(root)
    report_section(
        "every mock class is tagged", tag_problems, f"{len(classes)} behaviour classes in mocks packages"
    )
    all_problems += tag_problems

    cat_problems = catalog_problems(root, classes)
    report_section(
        "the gate catalog matches the mock files", cat_problems, "every adapter is catalogued and tagged"
    )
    all_problems += cat_problems

    refusal_problems = gate_refusal_problems()
    report_section(
        "the gate refuses every mock",
        refusal_problems,
        "production, and any ALLOW_MOCK_PROVIDERS other than the exact string 'true'",
    )
    all_problems += refusal_problems

    print_inventory(root, classes)

    docker = shutil.which("docker")
    image_problem_list: list[Problem] = []
    images_checked: list[str] = []
    images_missing: list[str] = []
    if docker is not None and docker_available():
        for image in PRODUCTION_IMAGES:
            if image_present(docker, image):
                image_problem_list += image_problems(docker, image)
                images_checked.append(image)
            else:
                images_missing.append(image)
    else:
        images_missing = list(PRODUCTION_IMAGES)
    if images_checked:
        report_section(
            "production images contain no mock", image_problem_list, f"inspected {', '.join(images_checked)}"
        )
    all_problems += image_problem_list
    if images_missing:
        verdict = "NOT CHECKED"
        if require_images:
            all_problems += [Problem("image", f"{image}: not built") for image in images_missing]
            verdict = "FAIL (--require-images)"
        print(
            f"[{verdict}] production images: {', '.join(images_missing)} not present locally. "
            "Build them with docker build --target production (one at a time, heavy-step lock)."
        )

    if all_problems:
        print(f"\nPRODUCTION MOCK GATE: FAILED ({len(all_problems)} problem(s))")
        return 1
    print("\nPRODUCTION MOCK GATE: PASSED")
    return 0


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repository root to check")
    parser.add_argument(
        "--require-images", action="store_true", help="fail when a production image is not built locally"
    )
    arguments = parser.parse_args(list(argv) if argv is not None else None)
    return run_gate(arguments.root, require_images=arguments.require_images)


if __name__ == "__main__":
    raise SystemExit(main())
