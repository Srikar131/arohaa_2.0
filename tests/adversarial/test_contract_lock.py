"""Contracts: the frozen schemas and the lock (CLAUDE.md "contracts first", Doc 13:11, SC-088).

Question from the brief: can a contract change without CI failing? CI runs exactly two
contract steps (scripts/ci_local.py): ``lock.py --check`` and ``generate.py --check``. These
tests run those same two commands against a throwaway copy of packages/shared-schemas in
pytest's temporary directory, so nothing in the repository changes.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SHARED_SCHEMAS = REPO_ROOT / "packages" / "shared-schemas"
IGNORE = shutil.ignore_patterns(
    "__pycache__", "node_modules", ".turbo", "dist", ".pytest_cache", ".mypy_cache"
)


@pytest.fixture
def contract_copy(tmp_path: Path) -> Path:
    target = tmp_path / "shared-schemas"
    shutil.copytree(SHARED_SCHEMAS, target, ignore=IGNORE)
    return target


def _run(copy_root: Path, script: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(copy_root / "tools" / script), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )


def test_the_copy_starts_clean(contract_copy: Path) -> None:
    lock = _run(contract_copy, "lock.py", "--check")
    drift = _run(contract_copy, "generate.py", "--check")
    assert lock.returncode == 0, lock.stderr
    assert drift.returncode == 0, drift.stderr


def test_a_changed_contract_fails_the_lock_step(contract_copy: Path) -> None:
    contract = contract_copy / "json" / "compiled-maps.v2.json"
    contract.write_text(contract.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    lock = _run(contract_copy, "lock.py", "--check")
    assert lock.returncode == 1
    assert "compiled-maps.v2.json" in lock.stderr


def test_an_added_contract_fails_the_lock_step(contract_copy: Path) -> None:
    (contract_copy / "json" / "extra.v1.json").write_text("{}\n", encoding="utf-8")
    lock = _run(contract_copy, "lock.py", "--check")
    assert lock.returncode == 1
    assert "extra.v1.json" in lock.stderr


def test_a_hand_edited_generated_file_fails_the_drift_step(contract_copy: Path) -> None:
    generated = contract_copy / "python" / "arohha_contracts" / "generated" / "control_header_v2.py"
    generated.write_text(generated.read_text(encoding="utf-8") + "\n# edited by hand\n", encoding="utf-8")
    drift = _run(contract_copy, "generate.py", "--check")
    assert drift.returncode == 1


def test_a_changed_contract_passes_ci_once_the_lock_is_rewritten(contract_copy: Path) -> None:
    """Characterisation, finding N-07 (MINOR): the founder package says any contract change fails CI.

    It does not. Rewriting the lock and the generated files in the same change turns both
    CI steps green. The lock catches accidental drift; nothing checks who changed a contract
    or that the Chief Architect approved it, there is no CODEOWNERS file, and the repository
    has no remote or git hooks, so CI only runs when someone runs it. This test records the
    behaviour; the claim is what needs correcting.
    """
    contract = contract_copy / "json" / "compiled-maps.v2.json"
    text = contract.read_text(encoding="utf-8")
    contract.write_text(text.replace('"maxLength": 80', '"maxLength": 40'), encoding="utf-8")
    assert _run(contract_copy, "lock.py", "--check").returncode == 1  # caught if the lock is not rewritten
    assert _run(contract_copy, "generate.py").returncode == 0
    assert _run(contract_copy, "lock.py", "--write").returncode == 0
    assert _run(contract_copy, "lock.py", "--check").returncode == 0
    assert _run(contract_copy, "generate.py", "--check").returncode == 0


def test_hand_written_ports_are_outside_the_lock() -> None:
    """Characterisation, recorded in the report under N-07: providers.py and provider_gate.py are not locked."""
    lock = (SHARED_SCHEMAS / "tools" / "schemas.lock.json").read_text(encoding="utf-8")
    assert "providers.py" not in lock
    assert "provider_gate.py" not in lock
