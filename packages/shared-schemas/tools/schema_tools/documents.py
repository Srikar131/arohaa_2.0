"""Loading the contract files and validating documents against them.

The schema files reference each other with relative paths such as
``common.v1.json#/$defs/Uuid``, while their ``$id`` values have the form
``https://arohha.ai/schemas/fact-graph/v2.json``. Resolving such a reference against the
``$id`` gives ``https://arohha.ai/schemas/fact-graph/common.v1.json``, a URI no schema
declares. The retriever below resolves by file name so that the references work exactly
as written, without reaching the network and without touching the contract files.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError
from referencing import Registry, Resource
from referencing.exceptions import NoSuchResource
from referencing.jsonschema import DRAFT202012

from schema_tools.paths import JSON_DIR, KEYSPACE_FILE_NAME

JSON_SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"


def load_json_file(path: Path) -> Any:
    """Read one JSON document, with duplicate keys treated as an error."""

    def reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        seen: dict[str, Any] = {}
        for key, value in pairs:
            if key in seen:
                raise ValueError(f"{path.name}: duplicate JSON key {key!r}")
            seen[key] = value
        return seen

    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=reject_duplicate_keys)


def schema_file_names() -> list[str]:
    """Every file in ``json/`` that is a JSON Schema, excluding the keyspace data file."""
    return sorted(
        path.name
        for path in JSON_DIR.glob("*.json")
        if path.is_file() and path.name != KEYSPACE_FILE_NAME
    )


def load_schema(file_name: str) -> dict[str, Any]:
    document = load_json_file(JSON_DIR / file_name)
    if not isinstance(document, dict):
        raise ValueError(f"{file_name}: a schema file must contain a JSON object")
    return document


def _retrieve_by_file_name(uri: str) -> Resource[Any]:
    file_name = uri.rsplit("/", maxsplit=1)[-1]
    path = JSON_DIR / file_name
    if not path.is_file():
        raise NoSuchResource(ref=uri)
    return Resource.from_contents(load_json_file(path), default_specification=DRAFT202012)


CONTRACT_REGISTRY: Registry[Any] = Registry(retrieve=_retrieve_by_file_name)


def validator_for(file_name: str) -> Draft202012Validator:
    """A validator for one schema file, with format assertions switched on."""
    return validator_for_schema(load_schema(file_name))


def validator_for_schema(schema: dict[str, Any]) -> Draft202012Validator:
    return Draft202012Validator(
        schema, registry=CONTRACT_REGISTRY, format_checker=FormatChecker()
    )


def validation_errors(file_name: str, instance: Any) -> list[ValidationError]:
    """Every validation failure for ``instance`` against a whole schema file."""
    return sorted(validator_for(file_name).iter_errors(instance), key=lambda error: list(error.path))


def iter_local_refs(node: Any) -> Iterator[str]:
    """Yield every ``$ref`` value found anywhere inside a schema document."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str):
                yield value
            else:
                yield from iter_local_refs(value)
    elif isinstance(node, list):
        for item in node:
            yield from iter_local_refs(item)
