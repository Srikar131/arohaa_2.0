"""The OpenAPI file is valid OpenAPI 3.1, and its references into json/ resolve."""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from openapi_spec_validator import OpenAPIV31SpecValidator
from openapi_spec_validator.readers import read_from_filename

from schema_tools.documents import iter_local_refs, load_schema
from schema_tools.paths import OPENAPI_FILE


def load_openapi_document() -> dict[str, Any]:
    document = yaml.safe_load(OPENAPI_FILE.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def test_declares_openapi_3_1() -> None:
    assert str(load_openapi_document()["openapi"]).startswith("3.1")


def test_validates_as_openapi_3_1() -> None:
    spec_dict, base_uri = read_from_filename(str(OPENAPI_FILE))
    errors = list(OpenAPIV31SpecValidator(spec_dict, base_uri=base_uri).iter_errors())
    assert errors == [], "\n".join(str(error) for error in errors[:20])


def _follow_pointer(document: dict[str, Any], pointer: str) -> object:
    node: Any = document
    for part in pointer.lstrip("/").split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        assert isinstance(node, dict), f"{pointer}: {key} is not inside an object"
        assert key in node, f"{pointer}: {key} not found"
        node = node[key]
    return node


@pytest.mark.parametrize("ref", sorted(set(iter_local_refs(load_openapi_document()))))
def test_every_reference_points_at_something_that_exists(ref: str) -> None:
    openapi = load_openapi_document()
    if ref.startswith("#/"):
        _follow_pointer(openapi, ref[1:])
        return
    file_part, _, fragment = ref.partition("#")
    assert file_part.startswith("../json/"), f"unexpected external reference {ref}"
    schema = load_schema(file_part.removeprefix("../json/"))
    if fragment:
        _follow_pointer(schema, fragment)
