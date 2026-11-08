"""The SHA-256 lock detects any change to a contract file."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from schema_tools.lockfile import contract_files, diff_against_lock, read_lock, render_lock, write_lock
from schema_tools.paths import JSON_DIR, LOCK_FILE, OPENAPI_DIR


def _copy_contract_tree(destination: Path) -> Path:
    root = destination / "shared-schemas"
    shutil.copytree(JSON_DIR, root / "json")
    shutil.copytree(OPENAPI_DIR, root / "openapi")
    return root


@pytest.fixture
def locked_copy(tmp_path: Path) -> tuple[Path, Path]:
    root = _copy_contract_tree(tmp_path)
    lock_path = tmp_path / "copy.lock.json"
    write_lock(lock_path, root)
    return root, lock_path


def test_committed_lock_matches_the_contract_files() -> None:
    differences = diff_against_lock()
    assert differences == [], "\n".join(difference.describe() for difference in differences)


def test_lock_covers_every_contract_file() -> None:
    locked = set(read_lock())
    assert locked == {path.relative_to(JSON_DIR.parent).as_posix() for path in contract_files()}


def test_unchanged_copy_passes(locked_copy: tuple[Path, Path]) -> None:
    root, lock_path = locked_copy
    assert diff_against_lock(lock_path, root) == []


def test_one_changed_byte_fails_and_names_the_file(locked_copy: tuple[Path, Path]) -> None:
    root, lock_path = locked_copy
    target = root / "json" / "fact-graph.v2.json"
    data = bytearray(target.read_bytes())
    data[0] = data[0] ^ 0x01
    target.write_bytes(bytes(data))

    differences = diff_against_lock(lock_path, root)
    assert [difference.relative_path for difference in differences] == ["json/fact-graph.v2.json"]
    assert differences[0].kind == "changed"
    assert "contents differ" in differences[0].describe()


def test_deleted_file_fails(locked_copy: tuple[Path, Path]) -> None:
    root, lock_path = locked_copy
    (root / "json" / "billing.v1.json").unlink()
    differences = diff_against_lock(lock_path, root)
    assert [(difference.relative_path, difference.kind) for difference in differences] == [
        ("json/billing.v1.json", "missing")
    ]


def test_new_file_fails(locked_copy: tuple[Path, Path]) -> None:
    root, lock_path = locked_copy
    (root / "openapi" / "extra.yaml").write_text("openapi: 3.1.0\n", encoding="utf-8")
    differences = diff_against_lock(lock_path, root)
    assert [(difference.relative_path, difference.kind) for difference in differences] == [
        ("openapi/extra.yaml", "unlocked")
    ]


def test_lock_rendering_is_stable_and_sorted() -> None:
    first = render_lock({"json/b.json": "2", "json/a.json": "1"})
    second = render_lock({"json/a.json": "1", "json/b.json": "2"})
    assert first == second
    assert first.index("json/a.json") < first.index("json/b.json")
    assert first.endswith("\n")


def test_committed_lock_is_lf_only() -> None:
    assert b"\r" not in LOCK_FILE.read_bytes()
