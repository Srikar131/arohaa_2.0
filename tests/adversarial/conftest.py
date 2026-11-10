"""Path setup and the Milestone 1 carry list for the red-team suite.

The suite runs from the repository root. The zero-guess verifier and the number
normalizer live under ``apps/voice-orchestrator/pipeline``, which is not an
installed package, so that directory goes on the path here. The helper module
``rt_verifier`` lives next to this file.

``carried_into_milestone_1.txt`` lists the re-run tests that show defects the
founder accepted into Milestone 1 when Phase 0 was signed off (FR-42). Each one
is marked here as a strict expected failure (SC-289). Its assertions are not
touched: it still runs every time, a listed test that starts passing fails the
run until its line is deleted, and any test that is not listed still fails the
run when it fails.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parents[1]
_CARRY_LIST = _HERE / "carried_into_milestone_1.txt"
_FINDING_HEADER = re.compile(r"#\s*(RT4-\d\d) \((FR-\d\d)\):")

for _path in (
    _HERE,
    _REPO_ROOT / "apps" / "voice-orchestrator",
    _REPO_ROOT / "packages" / "shared-schemas" / "python",
):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))


def _read_carry_list() -> dict[str, str]:
    """Map each carried test id, relative to the repository root, to its xfail reason."""
    carried: dict[str, str] = {}
    reason = ""
    for number, raw in enumerate(_CARRY_LIST.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            header = _FINDING_HEADER.match(line)
            if header is not None:
                reason = (
                    f"{header.group(1)}, carried into Milestone 1 under {header.group(2)} "
                    "(FR-42, SC-289): a real defect, not yet fixed"
                )
            continue
        where = f"{_CARRY_LIST.name}:{number}"
        if not reason:
            raise pytest.UsageError(f"{where}: a test id must sit under an 'RT4-nn (FR-nn):' header")
        file_part, separator, _ = line.partition("::")
        if not separator:
            raise pytest.UsageError(f"{where}: not a test id: {line}")
        if not (_REPO_ROOT / file_part).is_file():
            raise pytest.UsageError(f"{where}: the file {file_part} does not exist")
        if line in carried:
            raise pytest.UsageError(f"{where}: listed twice: {line}")
        carried[line] = reason
    return carried


def _repo_node_id(item: pytest.Item) -> str | None:
    """The item's id relative to the repository root, whatever directory pytest was started from."""
    _, separator, name = item.nodeid.partition("::")
    if not separator:
        return None
    try:
        relative = item.path.resolve().relative_to(_REPO_ROOT)
    except ValueError:
        return None
    return f"{relative.as_posix()}::{name}"


def _narrowed_files(config: pytest.Config) -> set[str]:
    """Files the command line narrowed to single tests with ``file::name``, relative to the repository root."""
    narrowed: set[str] = set()
    for argument in config.args:
        file_part, separator, _ = argument.partition("::")
        if not separator:
            continue
        candidate = Path(file_part)
        if not candidate.is_absolute():
            candidate = Path(config.invocation_params.dir) / candidate
        try:
            narrowed.add(candidate.resolve().relative_to(_REPO_ROOT).as_posix())
        except ValueError:
            continue
    return narrowed


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Mark the carried tests as strict expected failures, and refuse a carry list gone stale.

    This runs before ``-m``, ``-k`` and ``--deselect`` remove anything, so a file that was collected
    at all shows every test it holds. A listed id missing from a collected file is a renamed or
    deleted test, and the run stops until the list is corrected.
    """
    carried = _read_carry_list()
    collected_files: set[str] = set()
    marked: set[str] = set()
    for item in items:
        node_id = _repo_node_id(item)
        if node_id is None:
            continue
        collected_files.add(node_id.partition("::")[0])
        reason = carried.get(node_id)
        if reason is not None:
            item.add_marker(pytest.mark.xfail(reason=reason, strict=True))
            marked.add(node_id)
    narrowed = _narrowed_files(config)
    stale = sorted(
        node_id
        for node_id in carried
        if node_id not in marked
        and node_id.partition("::")[0] in collected_files
        and node_id.partition("::")[0] not in narrowed
    )
    if stale:
        listing = "\n  ".join(stale)
        raise pytest.UsageError(
            f"{_CARRY_LIST.name} lists tests that no longer exist; correct the list:\n  {listing}"
        )
