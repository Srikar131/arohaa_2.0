"""SHA-256 lock over every contract file in ``json/`` and ``openapi/``.

The lock pins the raw bytes of each file. A single changed byte, a removed file or an
added file makes the check fail, and the failure names the files that differ.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from schema_tools.paths import JSON_DIR, LOCK_FILE, OPENAPI_DIR, SHARED_SCHEMAS_DIR

LOCK_VERSION = 1
ALGORITHM = "sha256"


@dataclass(frozen=True, slots=True)
class LockDifference:
    """One way in which the tree on disk differs from the lock."""

    relative_path: str
    kind: str
    expected: str | None
    actual: str | None

    def describe(self) -> str:
        if self.kind == "missing":
            return f"{self.relative_path}: listed in the lock but missing from disk"
        if self.kind == "unlocked":
            return f"{self.relative_path}: present on disk but not in the lock"
        return (
            f"{self.relative_path}: contents differ from the lock "
            f"(locked {self.expected}, found {self.actual})"
        )


def contract_files(root: Path = SHARED_SCHEMAS_DIR) -> list[Path]:
    """Every regular file under ``json/`` and ``openapi/`` in a stable order."""
    json_dir = root / JSON_DIR.relative_to(SHARED_SCHEMAS_DIR)
    openapi_dir = root / OPENAPI_DIR.relative_to(SHARED_SCHEMAS_DIR)
    files = [path for directory in (json_dir, openapi_dir) for path in directory.rglob("*") if path.is_file()]
    return sorted(files, key=lambda path: path.relative_to(root).as_posix())


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def compute_hashes(files: Iterable[Path], root: Path = SHARED_SCHEMAS_DIR) -> dict[str, str]:
    return {path.relative_to(root).as_posix(): file_sha256(path) for path in files}


def render_lock(hashes: dict[str, str]) -> str:
    document = {
        "version": LOCK_VERSION,
        "algorithm": ALGORITHM,
        "files": dict(sorted(hashes.items())),
    }
    return json.dumps(document, indent=2, ensure_ascii=True) + "\n"


def write_lock(lock_path: Path = LOCK_FILE, root: Path = SHARED_SCHEMAS_DIR) -> dict[str, str]:
    """Record the current contract files. Returns the hashes that were written."""
    hashes = compute_hashes(contract_files(root), root)
    lock_path.write_text(render_lock(hashes), encoding="utf-8", newline="\n")
    return hashes


def read_lock(lock_path: Path = LOCK_FILE) -> dict[str, str]:
    document = json.loads(lock_path.read_text(encoding="utf-8"))
    if document.get("version") != LOCK_VERSION or document.get("algorithm") != ALGORITHM:
        raise ValueError(f"{lock_path}: unsupported lock format")
    files = document.get("files")
    if not isinstance(files, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in files.items()
    ):
        raise ValueError(f"{lock_path}: 'files' must map paths to hashes")
    return files


def diff_against_lock(
    lock_path: Path = LOCK_FILE, root: Path = SHARED_SCHEMAS_DIR
) -> list[LockDifference]:
    """Compare the contract files on disk with the lock. An empty list means they match."""
    locked = read_lock(lock_path)
    actual = compute_hashes(contract_files(root), root)
    differences: list[LockDifference] = []
    for relative_path in sorted(locked.keys() | actual.keys()):
        expected_hash = locked.get(relative_path)
        actual_hash = actual.get(relative_path)
        if expected_hash == actual_hash:
            continue
        if actual_hash is None:
            kind = "missing"
        elif expected_hash is None:
            kind = "unlocked"
        else:
            kind = "changed"
        differences.append(LockDifference(relative_path, kind, expected_hash, actual_hash))
    return differences
