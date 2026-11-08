"""A small intermediate representation of the JSON Schema features the contracts use.

The two emitters (Pydantic and TypeScript) work from this representation, not from raw
JSON. Building it is deliberately strict: every keyword is checked against the set this
generator can express, and anything else raises ``UnsupportedSchemaError``. A contract
that starts using a new JSON Schema feature therefore fails generation loudly instead of
silently losing the rule, which is what off-the-shelf generators do with keywords such as
``not`` and ``uniqueItems``.

Why a purpose-built generator: ``datamodel-code-generator`` 0.91.0 and
``json-schema-to-typescript`` 16.0.0 were both tried against these schemas on 2026-11-08.
They work, but the models they produce drop ``not``, ``uniqueItems`` and ``pattern`` on
URIs without error, and wrap constrained integers in ``RootModel``. With that wrapper
``500 in claim.quoted_inr`` is always false, on the path the Zero-Guess verifier reads.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from schema_tools.documents import JSON_SCHEMA_DIALECT, load_schema


class UnsupportedSchemaError(ValueError):
    """A schema uses something the generators cannot represent faithfully."""


ROOT_ONLY_KEYWORDS = frozenset({"$schema", "$id", "title", "$defs"})
NODE_KEYWORDS = frozenset(
    {
        "description",
        "$ref",
        "type",
        "properties",
        "required",
        "additionalProperties",
        "patternProperties",
        "propertyNames",
        "items",
        "minItems",
        "maxItems",
        "uniqueItems",
        "minProperties",
        "enum",
        "const",
        "oneOf",
        "minimum",
        "maximum",
        "minLength",
        "maxLength",
        "pattern",
        "format",
        "default",
    }
)
SUPPORTED_FORMATS = frozenset({"uuid", "date", "date-time", "uri"})

JsonLiteral = str | int | bool | None


@dataclass(frozen=True, slots=True)
class StringType:
    pattern: str | None = None
    min_length: int | None = None
    max_length: int | None = None
    format: str | None = None


@dataclass(frozen=True, slots=True)
class IntegerType:
    minimum: int | None = None
    maximum: int | None = None


@dataclass(frozen=True, slots=True)
class NumberType:
    minimum: float | int | None = None
    maximum: float | int | None = None


@dataclass(frozen=True, slots=True)
class BooleanType:
    pass


@dataclass(frozen=True, slots=True)
class NullType:
    pass


@dataclass(frozen=True, slots=True)
class AnyType:
    pass


@dataclass(frozen=True, slots=True)
class LiteralType:
    values: tuple[JsonLiteral, ...]


@dataclass(frozen=True, slots=True)
class RefType:
    """A reference to a named definition; ``module`` is the source stem, or None if local."""

    module: str | None
    name: str


@dataclass(frozen=True, slots=True)
class ArrayType:
    item: TypeNode
    min_items: int | None = None
    max_items: int | None = None
    unique_items: bool = False


@dataclass(frozen=True, slots=True)
class MapType:
    key: TypeNode | None
    value: TypeNode
    min_properties: int | None = None


@dataclass(frozen=True, slots=True)
class UnionType:
    members: tuple[TypeNode, ...]


TypeNode = (
    StringType
    | IntegerType
    | NumberType
    | BooleanType
    | NullType
    | AnyType
    | LiteralType
    | RefType
    | ArrayType
    | MapType
    | UnionType
)


@dataclass(frozen=True, slots=True)
class ObjectField:
    name: str
    type: TypeNode
    required: bool
    description: str | None = None
    has_default: bool = False
    default: JsonLiteral = None


@dataclass(frozen=True, slots=True)
class PatternRule:
    pattern: str
    value: TypeNode


@dataclass(frozen=True, slots=True)
class ExtraRules:
    """``patternProperties`` and ``additionalProperties`` on an object with properties."""

    patterns: tuple[PatternRule, ...]
    additional: TypeNode | None


@dataclass(frozen=True, slots=True)
class ConditionalBranch:
    value: JsonLiteral
    required: tuple[str, ...]
    forbidden: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Conditional:
    """``oneOf`` branches that are tagged by the constant value of one property."""

    discriminator: str
    branches: tuple[ConditionalBranch, ...]


@dataclass(frozen=True, slots=True)
class ObjectDefinition:
    name: str
    description: str | None
    fields: tuple[ObjectField, ...]
    allow_extra: bool
    extra_rules: ExtraRules | None
    conditional: Conditional | None


@dataclass(frozen=True, slots=True)
class AliasDefinition:
    name: str
    description: str | None
    type: TypeNode


Definition = ObjectDefinition | AliasDefinition


@dataclass(frozen=True, slots=True)
class Document:
    file_name: str
    stem: str
    description: str | None
    definitions: tuple[Definition, ...]
    root_name: str | None
    imported_stems: tuple[str, ...]


def _to_pascal_case(text: str) -> str:
    parts = [part for part in text.replace("-", "_").split("_") if part]
    return "".join(part[0].upper() + part[1:] for part in parts)


class _DocumentBuilder:
    def __init__(self, file_name: str, schema: dict[str, Any], known_files: frozenset[str]):
        self.file_name = file_name
        self.stem = file_name.removesuffix(".json")
        self.schema = schema
        self.known_files = known_files
        self.definitions: dict[str, Definition] = {}
        self.imported_stems: set[str] = set()

    def fail(self, pointer: str, message: str) -> UnsupportedSchemaError:
        return UnsupportedSchemaError(f"{self.file_name}{pointer}: {message}")

    def build(self) -> Document:
        declared_dialect = self.schema.get("$schema")
        if declared_dialect != JSON_SCHEMA_DIALECT:
            raise self.fail("", f"expected $schema {JSON_SCHEMA_DIALECT!r}, found {declared_dialect!r}")

        unknown = set(self.schema) - ROOT_ONLY_KEYWORDS - NODE_KEYWORDS
        if unknown:
            raise self.fail("", f"unsupported keyword(s) {sorted(unknown)}")

        root_name = self._build_root()
        for def_name, def_schema in self.schema.get("$defs", {}).items():
            pointer = f"/$defs/{def_name}"
            self._check_keywords(def_schema, pointer)
            self._register(self._definition(def_name, def_schema, pointer))

        return Document(
            file_name=self.file_name,
            stem=self.stem,
            description=self.schema.get("description"),
            definitions=self._topologically_sorted(),
            root_name=root_name,
            imported_stems=tuple(sorted(self.imported_stems)),
        )

    def _build_root(self) -> str | None:
        has_root_type = "type" in self.schema or "properties" in self.schema or "oneOf" in self.schema
        if not has_root_type:
            return None
        title = self.schema.get("title")
        if not isinstance(title, str) or not title:
            raise self.fail("", "a schema with a root type needs a title to name it")
        body = {key: value for key, value in self.schema.items() if key in NODE_KEYWORDS}
        self._check_keywords(body, "")
        self._register(self._definition(title, body, ""))
        return title

    def _register(self, definition: Definition) -> None:
        if definition.name in self.definitions:
            raise self.fail("", f"two definitions are both named {definition.name!r}")
        self.definitions[definition.name] = definition

    def _check_keywords(self, schema: Any, pointer: str) -> None:
        if not isinstance(schema, dict):
            raise self.fail(pointer, "a schema node must be an object")
        unknown = set(schema) - NODE_KEYWORDS
        if unknown:
            raise self.fail(pointer, f"unsupported keyword(s) {sorted(unknown)}")
        fmt = schema.get("format")
        if fmt is not None and fmt not in SUPPORTED_FORMATS:
            raise self.fail(pointer, f"unsupported format {fmt!r}")

    def _definition(self, name: str, schema: dict[str, Any], pointer: str) -> Definition:
        if self._is_object_with_fields(schema):
            return self._object_definition(name, schema, pointer)
        return AliasDefinition(name, schema.get("description"), self._type(schema, name, pointer))

    @staticmethod
    def _is_object_with_fields(schema: dict[str, Any]) -> bool:
        return schema.get("type") == "object" and ("properties" in schema or "patternProperties" in schema)

    def _object_definition(self, name: str, schema: dict[str, Any], pointer: str) -> ObjectDefinition:
        allowed = {
            "type",
            "description",
            "properties",
            "required",
            "additionalProperties",
            "patternProperties",
            "oneOf",
        }
        unknown = set(schema) - allowed
        if unknown:
            raise self.fail(pointer, f"unsupported keyword(s) on an object {sorted(unknown)}")

        required = schema.get("required", [])
        properties: dict[str, Any] = schema.get("properties", {})
        undeclared = sorted(set(required) - set(properties))
        if undeclared:
            raise self.fail(pointer, f"required names undeclared properties {undeclared}")

        fields: list[ObjectField] = []
        for property_name, property_schema in properties.items():
            property_pointer = f"{pointer}/properties/{property_name}"
            self._check_keywords(property_schema, property_pointer)
            hint = f"{name}{_to_pascal_case(property_name)}"
            fields.append(
                ObjectField(
                    name=property_name,
                    type=self._type(property_schema, hint, property_pointer),
                    required=property_name in required,
                    description=property_schema.get("description"),
                    has_default="default" in property_schema,
                    default=property_schema.get("default"),
                )
            )

        additional = schema.get("additionalProperties", True)
        pattern_properties: dict[str, Any] = schema.get("patternProperties", {})
        extra_rules: ExtraRules | None = None
        if pattern_properties or isinstance(additional, dict):
            rules = tuple(
                PatternRule(
                    pattern,
                    self._type(
                        pattern_schema,
                        f"{name}PatternValue{index}",
                        f"{pointer}/patternProperties/{pattern}",
                    ),
                )
                for index, (pattern, pattern_schema) in enumerate(pattern_properties.items())
            )
            additional_type: TypeNode | None = None
            if isinstance(additional, dict):
                self._check_keywords(additional, f"{pointer}/additionalProperties")
                additional_type = self._type(
                    additional, f"{name}Additional", f"{pointer}/additionalProperties"
                )
            elif additional is False and rules:
                raise self.fail(pointer, "patternProperties with additionalProperties false is not supported")
            extra_rules = ExtraRules(rules, additional_type)

        conditional = None
        if "oneOf" in schema:
            conditional = self._conditional(schema["oneOf"], properties, pointer)

        return ObjectDefinition(
            name=name,
            description=schema.get("description"),
            fields=tuple(fields),
            allow_extra=additional is not False,
            extra_rules=extra_rules,
            conditional=conditional,
        )

    def _conditional(
        self, one_of: list[dict[str, Any]], properties: dict[str, Any], pointer: str
    ) -> Conditional:
        discriminators: set[str] = set()
        branches: list[ConditionalBranch] = []
        for index, branch in enumerate(one_of):
            branch_pointer = f"{pointer}/oneOf/{index}"
            unknown = set(branch) - {"properties", "required", "not"}
            if unknown:
                raise self.fail(branch_pointer, f"unsupported keyword(s) in a branch {sorted(unknown)}")
            branch_properties = branch.get("properties", {})
            if len(branch_properties) != 1:
                raise self.fail(branch_pointer, "a branch must tag exactly one property with const")
            discriminator, tag_schema = next(iter(branch_properties.items()))
            if set(tag_schema) != {"const"}:
                raise self.fail(branch_pointer, "a branch tag must be a single const")
            if discriminator not in properties:
                raise self.fail(branch_pointer, f"branch tags undeclared property {discriminator!r}")
            discriminators.add(discriminator)
            branches.append(
                ConditionalBranch(
                    value=tag_schema["const"],
                    required=tuple(branch.get("required", [])),
                    forbidden=self._forbidden_names(branch.get("not"), branch_pointer),
                )
            )
        if len(discriminators) != 1:
            raise self.fail(pointer, "oneOf branches must all tag the same property")
        values = [branch.value for branch in branches]
        if len(set(values)) != len(values):
            raise self.fail(pointer, "oneOf branch tags must be distinct")
        return Conditional(discriminators.pop(), tuple(branches))

    def _forbidden_names(self, not_schema: Any, pointer: str) -> tuple[str, ...]:
        if not_schema is None:
            return ()
        if not isinstance(not_schema, dict) or set(not_schema) not in ({"required"}, {"anyOf"}):
            raise self.fail(pointer, "only not.required and not.anyOf[].required are supported")
        if "required" in not_schema:
            return tuple(not_schema["required"])
        names: list[str] = []
        for option in not_schema["anyOf"]:
            if not isinstance(option, dict) or set(option) != {"required"}:
                raise self.fail(pointer, "only not.anyOf[].required is supported")
            names.extend(option["required"])
        return tuple(names)

    def _type(self, schema: dict[str, Any], hint: str, pointer: str) -> TypeNode:
        self._check_keywords(schema, pointer)

        if "$ref" in schema:
            if set(schema) - {"$ref", "description"}:
                raise self.fail(pointer, "$ref may only appear with description")
            return self._reference(schema["$ref"], pointer)

        if "oneOf" in schema:
            if set(schema) - {"oneOf", "description"}:
                raise self.fail(pointer, "this oneOf form is not supported")
            members = tuple(
                self._type(member, f"{hint}Option{index}", f"{pointer}/oneOf/{index}")
                for index, member in enumerate(schema["oneOf"])
            )
            return UnionType(members)

        if "const" in schema:
            return LiteralType((self._literal(schema["const"], pointer),))

        if "enum" in schema:
            values = tuple(self._literal(value, pointer) for value in schema["enum"])
            non_null = tuple(value for value in values if value is not None)
            literal = LiteralType(non_null)
            return UnionType((literal, NullType())) if None in values else literal

        declared = schema.get("type")
        if isinstance(declared, list):
            non_null_types = [name for name in declared if name != "null"]
            if "null" not in declared or len(non_null_types) != 1:
                raise self.fail(pointer, f"unsupported type list {declared!r}")
            inner = self._scalar_or_compound(non_null_types[0], schema, hint, pointer)
            return UnionType((inner, NullType()))
        if not isinstance(declared, str):
            raise self.fail(pointer, "every schema node needs a type, $ref, oneOf, const or enum")
        return self._scalar_or_compound(declared, schema, hint, pointer)

    def _scalar_or_compound(
        self, type_name: str, schema: dict[str, Any], hint: str, pointer: str
    ) -> TypeNode:
        if type_name == "string":
            self._allow_only(
                schema,
                {"type", "description", "pattern", "minLength", "maxLength", "format", "default"},
                pointer,
            )
            fmt = schema.get("format")
            if fmt in ("uuid", "date", "date-time") and (
                "pattern" in schema or "minLength" in schema or "maxLength" in schema
            ):
                raise self.fail(pointer, "string constraints beside this format are not supported")
            return StringType(schema.get("pattern"), schema.get("minLength"), schema.get("maxLength"), fmt)
        if type_name == "integer":
            self._allow_only(schema, {"type", "description", "minimum", "maximum", "default"}, pointer)
            return IntegerType(schema.get("minimum"), schema.get("maximum"))
        if type_name == "number":
            self._allow_only(schema, {"type", "description", "minimum", "maximum", "default"}, pointer)
            return NumberType(schema.get("minimum"), schema.get("maximum"))
        if type_name == "boolean":
            self._allow_only(schema, {"type", "description", "default"}, pointer)
            return BooleanType()
        if type_name == "null":
            self._allow_only(schema, {"type", "description"}, pointer)
            return NullType()
        if type_name == "array":
            self._allow_only(
                schema,
                {"type", "description", "items", "minItems", "maxItems", "uniqueItems", "default"},
                pointer,
            )
            if "items" not in schema:
                raise self.fail(pointer, "arrays need items")
            item = self._type(schema["items"], f"{hint}Item", f"{pointer}/items")
            return ArrayType(
                item,
                schema.get("minItems"),
                schema.get("maxItems"),
                bool(schema.get("uniqueItems", False)),
            )
        if type_name == "object":
            if self._is_object_with_fields(schema):
                definition = self._object_definition(hint, schema, pointer)
                self._register(definition)
                return RefType(None, definition.name)
            self._allow_only(
                schema,
                {"type", "description", "additionalProperties", "propertyNames", "minProperties"},
                pointer,
            )
            key: TypeNode | None = None
            if "propertyNames" in schema:
                key = self._type(schema["propertyNames"], f"{hint}Key", f"{pointer}/propertyNames")
            additional = schema.get("additionalProperties", True)
            value: TypeNode = AnyType()
            if isinstance(additional, dict):
                value = self._type(additional, f"{hint}Value", f"{pointer}/additionalProperties")
            elif additional is False:
                raise self.fail(
                    pointer, "an object with no properties and additionalProperties false is not supported"
                )
            return MapType(key, value, schema.get("minProperties"))
        raise self.fail(pointer, f"unsupported type {type_name!r}")

    def _allow_only(self, schema: dict[str, Any], allowed: set[str], pointer: str) -> None:
        unknown = set(schema) - allowed
        if unknown:
            raise self.fail(pointer, f"unsupported keyword(s) for this type {sorted(unknown)}")

    def _literal(self, value: Any, pointer: str) -> JsonLiteral:
        if value is None or isinstance(value, str | bool | int):
            return value
        raise self.fail(pointer, f"unsupported literal value {value!r}")

    def _reference(self, ref: str, pointer: str) -> RefType:
        if ref.startswith("#/$defs/"):
            return RefType(None, ref.removeprefix("#/$defs/"))
        file_part, separator, fragment = ref.partition("#")
        if separator and fragment.startswith("/$defs/") and file_part in self.known_files:
            stem = file_part.removesuffix(".json")
            if stem == self.stem:
                return RefType(None, fragment.removeprefix("/$defs/"))
            self.imported_stems.add(stem)
            return RefType(stem, fragment.removeprefix("/$defs/"))
        raise self.fail(pointer, f"unsupported reference {ref!r}")

    def _topologically_sorted(self) -> tuple[Definition, ...]:
        ordered: list[Definition] = []
        done: set[str] = set()
        in_progress: list[str] = []

        def visit(name: str) -> None:
            if name in done:
                return
            if name in in_progress:
                cycle = " -> ".join([*in_progress, name])
                raise UnsupportedSchemaError(f"{self.file_name}: reference cycle {cycle}")
            if name not in self.definitions:
                raise UnsupportedSchemaError(f"{self.file_name}: reference to unknown definition {name!r}")
            in_progress.append(name)
            for dependency in sorted(_definition_dependencies(self.definitions[name])):
                visit(dependency)
            in_progress.pop()
            done.add(name)
            ordered.append(self.definitions[name])

        for name in self.definitions:
            visit(name)
        return tuple(ordered)


def _definition_dependencies(definition: Definition) -> set[str]:
    if isinstance(definition, AliasDefinition):
        return set(_type_dependencies(definition.type))
    names: set[str] = set()
    for field in definition.fields:
        names.update(_type_dependencies(field.type))
    if definition.extra_rules is not None:
        for rule in definition.extra_rules.patterns:
            names.update(_type_dependencies(rule.value))
        if definition.extra_rules.additional is not None:
            names.update(_type_dependencies(definition.extra_rules.additional))
    return names


def _type_dependencies(node: TypeNode) -> list[str]:
    match node:
        case RefType(module=None, name=name):
            return [name]
        case ArrayType(item=item):
            return _type_dependencies(item)
        case MapType(key=key, value=value):
            key_dependencies = _type_dependencies(key) if key is not None else []
            return [*key_dependencies, *_type_dependencies(value)]
        case UnionType(members=members):
            return [name for member in members for name in _type_dependencies(member)]
        case _:
            return []


def build_document(file_name: str, schema: dict[str, Any], known_files: frozenset[str]) -> Document:
    """Build the representation of one schema document, or raise ``UnsupportedSchemaError``."""
    return _DocumentBuilder(file_name, schema, known_files).build()


def load_documents(file_names: list[str]) -> list[Document]:
    known_files = frozenset(file_names)
    return [build_document(file_name, load_schema(file_name), known_files) for file_name in file_names]
