"""Every contract file is structurally valid, and every reference in it resolves."""

from __future__ import annotations

import pytest
from jsonschema import Draft202012Validator
from referencing.exceptions import Unresolvable

from schema_tools.codegen import load_keyspace
from schema_tools.documents import (
    CONTRACT_REGISTRY,
    JSON_SCHEMA_DIALECT,
    iter_local_refs,
    load_json_file,
    load_schema,
    schema_file_names,
)
from schema_tools.paths import JSON_DIR, KEYSPACE_FILE_NAME


def all_json_file_names() -> list[str]:
    return sorted(path.name for path in JSON_DIR.glob("*.json"))


def test_expected_contract_files_are_present() -> None:
    names = set(all_json_file_names())
    assert {
        "common.v1.json",
        "fact-graph.v2.json",
        "control-header.v2.json",
        "compiled-maps.v2.json",
        "sip-session-context.v1.json",
        "call-events.v1.json",
        "webhooks.v1.json",
        "whatsapp-cards.v1.json",
        "tools.v1.json",
        "billing.v1.json",
        KEYSPACE_FILE_NAME,
    } <= names


@pytest.mark.parametrize("file_name", all_json_file_names())
def test_every_file_is_valid_json_schema_2020_12(file_name: str) -> None:
    Draft202012Validator.check_schema(load_json_file(JSON_DIR / file_name))


@pytest.mark.parametrize("file_name", schema_file_names())
def test_schema_files_declare_the_2020_12_dialect(file_name: str) -> None:
    assert load_schema(file_name)["$schema"] == JSON_SCHEMA_DIALECT


@pytest.mark.parametrize("file_name", schema_file_names())
def test_id_matches_the_file_name_so_relative_references_resolve(file_name: str) -> None:
    assert load_schema(file_name)["$id"] == f"https://arohha.ai/schemas/{file_name}"


@pytest.mark.parametrize("file_name", schema_file_names())
def test_every_reference_resolves(file_name: str) -> None:
    resolver = CONTRACT_REGISTRY.resolver(base_uri=load_schema(file_name)["$id"])
    for ref in iter_local_refs(load_schema(file_name)):
        try:
            resolver.lookup(ref)
        except Unresolvable as error:
            pytest.fail(f"{file_name}: reference {ref!r} does not resolve: {error}")


def test_keyspace_file_is_a_data_document_with_the_expected_shape() -> None:
    """redis-keyspace.v1.json is described by its own key/value shape, not as a schema.

    It has no ``$schema`` and no type keywords, so the JSON Schema check above passes
    only because unknown keywords are ignored. The shape check here is what protects it.
    """
    keyspace = load_keyspace()
    assert "$schema" not in keyspace
    names = [key["name"] for key in keyspace["keys"]]
    assert len(names) == len(set(names)), "key names must be unique"
    patterns = {key["name"]: key["pattern"] for key in keyspace["keys"]}
    # FR-18: multi-key Lua scripts use the {<tenant>} hash tag for same-slot execution.
    assert patterns["wallet_balance"] == "wallet:{<tenant>}:bal"
    assert patterns["call_lease"] == "call:{<tenant>}:lease:<call>"
    assert patterns["diversion"] == "diversion:e164:<number>"
    assert patterns["phoneme_lexicon"] == "phoneme:lex:<tenant>"
    assert patterns["vendor_circuit"] == "circuit:vendor:<layer>"
