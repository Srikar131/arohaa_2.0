"""Filesystem locations of the contracts and of the generated output."""

from __future__ import annotations

from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent.parent
SHARED_SCHEMAS_DIR = TOOLS_DIR.parent

JSON_DIR = SHARED_SCHEMAS_DIR / "json"
OPENAPI_DIR = SHARED_SCHEMAS_DIR / "openapi"
OPENAPI_FILE = OPENAPI_DIR / "arohha-v1.yaml"

LOCK_FILE = TOOLS_DIR / "schemas.lock.json"

PYTHON_PACKAGE_DIR = SHARED_SCHEMAS_DIR / "python" / "arohha_contracts"
PYTHON_GENERATED_DIR = PYTHON_PACKAGE_DIR / "generated"

TS_PACKAGE_DIR = SHARED_SCHEMAS_DIR / "ts"
TS_SRC_DIR = TS_PACKAGE_DIR / "src"
TS_GENERATED_DIR = TS_SRC_DIR / "generated"
TS_INDEX_FILE = TS_SRC_DIR / "index.ts"

# `redis-keyspace.v1.json` is a data document, not a JSON Schema. It describes Redis
# key shapes, so it is emitted as typed constants instead of as models.
KEYSPACE_FILE_NAME = "redis-keyspace.v1.json"
