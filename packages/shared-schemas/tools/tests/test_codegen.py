"""The generator is deterministic, fails closed, and its committed output is current."""

from __future__ import annotations

from typing import Any

import pytest
from schema_tools.codegen import find_drift, render_all
from schema_tools.documents import JSON_SCHEMA_DIALECT, schema_file_names
from schema_tools.paths import PYTHON_GENERATED_DIR
from schema_tools.schema_ir import UnsupportedSchemaError, build_document


def test_committed_output_matches_the_contracts() -> None:
    drift = find_drift(render_all())
    assert drift == [], "\n".join(drift)


def test_generation_is_deterministic() -> None:
    assert render_all() == render_all()


def test_generated_output_has_no_carriage_returns() -> None:
    for path, contents in render_all().items():
        assert "\r" not in contents, f"{path} contains a carriage return"


def test_generator_covers_every_schema_file() -> None:
    from schema_tools.emit_python import module_name  # noqa: PLC0415

    produced = {path.name for path in render_all() if path.parent == PYTHON_GENERATED_DIR}
    for file_name in schema_file_names():
        assert f"{module_name(file_name.removesuffix('.json'))}.py" in produced


def minimal_schema(**extra: Any) -> dict[str, Any]:
    return {
        "$schema": JSON_SCHEMA_DIALECT,
        "$id": "https://arohha.ai/schemas/unit/v1.json",
        "title": "UnitTest",
        "type": "object",
        "additionalProperties": False,
        "properties": {"name": {"type": "string"}},
        **extra,
    }


@pytest.mark.parametrize(
    "schema",
    [
        minimal_schema(unevaluatedProperties=False),
        {**minimal_schema(), "properties": {"name": {"type": "string", "contentEncoding": "base64"}}},
        {**minimal_schema(), "properties": {"name": {"type": "string", "format": "ipv4"}}},
        {**minimal_schema(), "properties": {"name": {"allOf": [{"type": "string"}]}}},
        {**minimal_schema(), "properties": {"name": {"type": ["string", "integer"]}}},
    ],
)
def test_unknown_constructs_fail_closed(schema: dict[str, Any]) -> None:
    with pytest.raises(UnsupportedSchemaError):
        build_document("unit.v1.json", schema, frozenset({"unit.v1.json"}))


def test_error_names_the_file_and_location() -> None:
    schema = {**minimal_schema(), "properties": {"name": {"type": "string", "format": "ipv4"}}}
    with pytest.raises(UnsupportedSchemaError, match=r"unit\.v1\.json/properties/name"):
        build_document("unit.v1.json", schema, frozenset({"unit.v1.json"}))


def test_wrong_dialect_fails_closed() -> None:
    schema = minimal_schema()
    schema["$schema"] = "http://json-schema.org/draft-07/schema#"
    with pytest.raises(UnsupportedSchemaError, match="expected"):
        build_document("unit.v1.json", schema, frozenset({"unit.v1.json"}))
