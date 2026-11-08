"""Checks the 1-line JSON control header against `packages/shared-schemas/json/control-header.v2.json`."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

#: The contract's own limit: "The whole line, including its newline, must fit in 512 bytes."
MAX_HEADER_BYTES: Final = 512


@dataclass(frozen=True)
class HeaderCheck:
    """Result of checking one first line."""

    is_json: bool
    schema_valid: bool
    within_512_bytes: bool
    status: str | None
    errors: tuple[str, ...]

    @property
    def compliant(self) -> bool:
        """The brief's measure: valid JSON against the schema on the first line."""
        return self.is_json and self.schema_valid


class HeaderValidator:
    """Validates header lines. Loads the frozen contract files, so it cannot drift from them."""

    def __init__(self, schema_dir: Path) -> None:
        header_schema: dict[str, Any] = json.loads(
            (schema_dir / "control-header.v2.json").read_text(encoding="utf-8")
        )
        common_schema: dict[str, Any] = json.loads(
            (schema_dir / "common.v1.json").read_text(encoding="utf-8")
        )
        registry: Registry[Any] = Registry().with_resources(
            [
                (schema["$id"], Resource.from_contents(schema, default_specification=DRAFT202012))
                for schema in (header_schema, common_schema)
            ]
        )
        self._validator = Draft202012Validator(header_schema, registry=registry)

    def check(self, line: str) -> HeaderCheck:
        """Check one first line, without its newline."""
        within_limit = len((line + "\n").encode("utf-8")) <= MAX_HEADER_BYTES
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            return HeaderCheck(
                is_json=False,
                schema_valid=False,
                within_512_bytes=within_limit,
                status=None,
                errors=("first line is not valid JSON",),
            )
        errors = tuple(
            f"{'/'.join(str(step) for step in error.absolute_path) or '(root)'}: {error.message}"[:200]
            for error in self._validator.iter_errors(parsed)
        )
        status = parsed.get("status") if isinstance(parsed, dict) else None
        return HeaderCheck(
            is_json=True,
            schema_valid=not errors,
            within_512_bytes=within_limit,
            status=status if isinstance(status, str) else None,
            errors=errors,
        )
