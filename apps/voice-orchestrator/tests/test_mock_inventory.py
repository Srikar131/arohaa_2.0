"""Acceptance test 5: every mock class is tagged and refused. A new untagged mock fails here."""

from __future__ import annotations

import importlib.util
import inspect
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from arohha_contracts.provider_gate import (
    MockProviderRefusedError,
    all_mock_adapters,
    get_provider,
    provider_variable,
)
from arohha_contracts.providers import PORT_PROTOCOLS

APP_DIRECTORY = Path(__file__).resolve().parents[1]
REPO_ROOT = APP_DIRECTORY.parents[1]


def load_gate_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "production_mock_gate", REPO_ROOT / "scripts" / "production_mock_gate.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def adapter_specs_for_this_app() -> list[Any]:
    return [spec for spec in all_mock_adapters() if spec.app == "voice-orchestrator"]


def test_every_class_in_mocks_carries_the_tag_and_every_adapter_is_catalogued() -> None:
    gate = load_gate_script()
    classes, problems = gate.enumerate_mock_classes(REPO_ROOT)
    assert problems == []
    voice = [item for item in classes if item.app == "voice-orchestrator"]
    assert voice, "the voice mocks must be found"
    assert {spec.class_name for spec in adapter_specs_for_this_app()} <= {item.name for item in voice}
    assert gate.catalog_problems(REPO_ROOT, classes) == []


def test_an_untagged_class_in_mocks_is_reported(tmp_path: Path) -> None:
    gate = load_gate_script()
    rogue_dir = tmp_path / "apps" / "voice-orchestrator" / "mocks"
    rogue_dir.mkdir(parents=True)
    (rogue_dir / "rogue.py").write_text(
        '"""MOCK_PROVIDER_NOT_FOR_PROD module docstring."""\n\n'
        "class SneakyMock:\n"
        '    adapter_name = "sneaky"\n',
        encoding="utf-8",
    )
    classes, problems = gate.enumerate_mock_classes(tmp_path)
    assert any("SneakyMock" in problem.detail for problem in problems)
    catalog_issues = gate.catalog_problems(tmp_path, classes)
    assert any(
        "SneakyMock" in problem.detail and "not catalogued" in problem.detail for problem in catalog_issues
    )


def test_a_module_without_the_tag_in_its_docstring_is_reported(tmp_path: Path) -> None:
    gate = load_gate_script()
    rogue_dir = tmp_path / "apps" / "voice-orchestrator" / "mocks"
    rogue_dir.mkdir(parents=True)
    (rogue_dir / "rogue.py").write_text(
        '"""Forgot the marker."""\n\nclass Tagged:\n    MOCK_PROVIDER_NOT_FOR_PROD = True\n',
        encoding="utf-8",
    )
    _, problems = gate.enumerate_mock_classes(tmp_path)
    assert any("module docstring" in problem.detail for problem in problems)


@pytest.mark.parametrize("spec", adapter_specs_for_this_app(), ids=lambda spec: spec.class_name)
def test_every_mock_adapter_is_tagged_conforms_and_is_refused(spec: Any) -> None:
    module = importlib.import_module(spec.module)
    adapter_class = getattr(module, spec.class_name)

    assert adapter_class.MOCK_PROVIDER_NOT_FOR_PROD is True
    assert "MOCK_PROVIDER_NOT_FOR_PROD" in (module.__doc__ or "")
    adapter = adapter_class.from_environ({})
    assert isinstance(adapter, PORT_PROTOCOLS[spec.port])

    variable = provider_variable(spec.port)
    with pytest.raises(MockProviderRefusedError, match=spec.class_name):
        get_provider(
            spec.port,
            environ={"APP_ENV": "production", "ALLOW_MOCK_PROVIDERS": "true", variable: spec.name},
        )
    with pytest.raises(MockProviderRefusedError, match=spec.class_name):
        get_provider(
            spec.port,
            environ={"APP_ENV": "development", "ALLOW_MOCK_PROVIDERS": "false", variable: spec.name},
        )


def test_every_behaviour_class_in_a_mock_module_has_the_runtime_tag() -> None:
    for path in sorted((APP_DIRECTORY / "mocks").glob("*.py")):
        if path.name == "__init__.py":
            continue
        module = importlib.import_module(f"mocks.{path.stem}")
        for _name, member in inspect.getmembers(module, inspect.isclass):
            if member.__module__ != module.__name__:
                continue
            if inspect.isclass(member) and hasattr(member, "__dataclass_fields__"):
                continue
            if issubclass(member, Exception):
                continue
            assert getattr(member, "MOCK_PROVIDER_NOT_FOR_PROD", False) is True, member.__name__
