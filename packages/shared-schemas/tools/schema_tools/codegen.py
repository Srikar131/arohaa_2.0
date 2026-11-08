"""Produces the full generated output and compares it with what is committed."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from schema_tools import emit_python, emit_typescript
from schema_tools.documents import load_json_file, schema_file_names
from schema_tools.emit_python import RUNTIME_MODULE
from schema_tools.paths import (
    JSON_DIR,
    KEYSPACE_FILE_NAME,
    PYTHON_GENERATED_DIR,
    TS_GENERATED_DIR,
    TS_INDEX_FILE,
)
from schema_tools.schema_ir import UnsupportedSchemaError, load_documents

KEYSPACE_ENTRY_FIELDS = frozenset({"name", "pattern", "type", "ttl_seconds", "write", "fields"})


def load_keyspace() -> dict[str, Any]:
    """Read and shape-check the Redis keyspace data document."""
    document = load_json_file(JSON_DIR / KEYSPACE_FILE_NAME)
    if not isinstance(document, dict) or set(document) != {"description", "version", "keys"}:
        raise UnsupportedSchemaError(
            f"{KEYSPACE_FILE_NAME}: expected exactly the keys description, version and keys"
        )
    if not isinstance(document["version"], int) or not isinstance(document["keys"], list):
        raise UnsupportedSchemaError(f"{KEYSPACE_FILE_NAME}: version must be an integer, keys a list")
    for index, entry in enumerate(document["keys"]):
        if not isinstance(entry, dict) or set(entry) != KEYSPACE_ENTRY_FIELDS:
            raise UnsupportedSchemaError(
                f"{KEYSPACE_FILE_NAME}: keys[{index}] must have exactly {sorted(KEYSPACE_ENTRY_FIELDS)}"
            )
        ttl = entry["ttl_seconds"]
        if ttl is not None and (not isinstance(ttl, int) or isinstance(ttl, bool) or ttl <= 0):
            raise UnsupportedSchemaError(
                f"{KEYSPACE_FILE_NAME}: keys[{index}].ttl_seconds must be null or > 0"
            )
        if not all(isinstance(entry[name], str) for name in ("name", "pattern", "type", "write")):
            raise UnsupportedSchemaError(f"{KEYSPACE_FILE_NAME}: keys[{index}] has a non-string field")
        if not isinstance(entry["fields"], list) or not all(isinstance(f, str) for f in entry["fields"]):
            raise UnsupportedSchemaError(
                f"{KEYSPACE_FILE_NAME}: keys[{index}].fields must be a list of strings"
            )
    return document


def render_all() -> dict[Path, str]:
    """Render every generated file. Keys are absolute output paths."""
    documents = load_documents(schema_file_names())
    keyspace = load_keyspace()

    output: dict[Path, str] = {}
    for document in documents:
        python_path = PYTHON_GENERATED_DIR / f"{emit_python.module_name(document.stem)}.py"
        output[python_path] = emit_python.render_module(document)
        ts_path = TS_GENERATED_DIR / emit_typescript.module_file_name(document.stem)
        output[ts_path] = emit_typescript.render_module(document)

    output[PYTHON_GENERATED_DIR / "__init__.py"] = emit_python.render_package_init(documents)
    output[PYTHON_GENERATED_DIR / "_runtime.py"] = emit_python.GENERATED_HEADER + RUNTIME_MODULE
    output[PYTHON_GENERATED_DIR / "redis_keyspace_v1.py"] = emit_python.render_keyspace_module(keyspace)
    output[TS_GENERATED_DIR / "redis-keyspace.v1.ts"] = emit_typescript.render_keyspace_module(keyspace)
    output[TS_INDEX_FILE] = emit_typescript.render_index(documents)
    return output


def write_all(output: dict[Path, str]) -> None:
    for path, contents in output.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8", newline="\n")
    for stale in stale_files(output):
        stale.unlink()


def stale_files(output: dict[Path, str]) -> list[Path]:
    """Generated-directory files the generator no longer produces."""
    allowed = set(output)
    stale: list[Path] = []
    for directory, pattern in ((PYTHON_GENERATED_DIR, "*.py"), (TS_GENERATED_DIR, "*.ts")):
        if not directory.is_dir():
            continue
        stale.extend(path for path in directory.glob(pattern) if path not in allowed)
    return sorted(stale)


def find_drift(output: dict[Path, str]) -> list[str]:
    """Describe every difference between freshly generated output and the files on disk."""
    problems: list[str] = []
    for path, expected in sorted(output.items()):
        if not path.is_file():
            problems.append(f"{path}: generated file is missing")
            continue
        actual = path.read_bytes()
        if actual != expected.encode("utf-8"):
            problems.append(f"{path}: differs from generator output (regenerate and commit it)")
    for path in stale_files(output):
        problems.append(f"{path}: not produced by the generator (remove it or regenerate)")
    return problems
