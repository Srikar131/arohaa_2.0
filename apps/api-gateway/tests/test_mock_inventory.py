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
ENVIRON = {"DATABASE_URL": "postgresql://arohha_app:synthetic@127.0.0.1:1/arohha_local"}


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
    return [spec for spec in all_mock_adapters() if spec.app == "api-gateway"]


def test_every_class_in_mocks_carries_the_tag_and_every_adapter_is_catalogued() -> None:
    gate = load_gate_script()
    classes, problems = gate.enumerate_mock_classes(REPO_ROOT)
    assert problems == []
    gateway = [item for item in classes if item.app == "api-gateway"]
    assert gateway, "the gateway mocks must be found"
    assert {spec.class_name for spec in adapter_specs_for_this_app()} <= {item.name for item in gateway}
    assert gate.catalog_problems(REPO_ROOT, classes) == []


def test_an_untagged_class_in_mocks_is_reported(tmp_path: Path) -> None:
    gate = load_gate_script()
    rogue_dir = tmp_path / "apps" / "api-gateway" / "mocks"
    rogue_dir.mkdir(parents=True)
    (rogue_dir / "rogue.py").write_text(
        '"""MOCK_PROVIDER_NOT_FOR_PROD module docstring."""\n\n'
        "class SneakyMock:\n"
        '    adapter_name = "sneaky"\n',
        encoding="utf-8",
    )
    classes, problems = gate.enumerate_mock_classes(tmp_path)
    assert any("SneakyMock" in problem.detail for problem in problems)
    assert any(
        "SneakyMock" in problem.detail and "not catalogued" in problem.detail
        for problem in gate.catalog_problems(tmp_path, classes)
    )


@pytest.mark.parametrize("spec", adapter_specs_for_this_app(), ids=lambda spec: spec.class_name)
def test_every_mock_adapter_is_tagged_conforms_and_is_refused(spec: Any) -> None:
    module = importlib.import_module(spec.module)
    adapter_class = getattr(module, spec.class_name)

    assert adapter_class.MOCK_PROVIDER_NOT_FOR_PROD is True
    assert "MOCK_PROVIDER_NOT_FOR_PROD" in (module.__doc__ or "")
    adapter = adapter_class.from_environ(ENVIRON)
    assert isinstance(adapter, PORT_PROTOCOLS[spec.port])

    variable = provider_variable(spec.port)
    with pytest.raises(MockProviderRefusedError, match=spec.class_name):
        get_provider(
            spec.port, environ={"APP_ENV": "production", "ALLOW_MOCK_PROVIDERS": "true", variable: spec.name}
        )
    with pytest.raises(MockProviderRefusedError, match=spec.class_name):
        get_provider(
            spec.port, environ={"APP_ENV": "development", "ALLOW_MOCK_PROVIDERS": "1", variable: spec.name}
        )


def test_every_behaviour_class_in_a_mock_module_has_the_runtime_tag() -> None:
    for path in sorted((APP_DIRECTORY / "mocks").glob("*.py")):
        if path.name == "__init__.py":
            continue
        module = importlib.import_module(f"mocks.{path.stem}")
        for _name, member in inspect.getmembers(module, inspect.isclass):
            if member.__module__ != module.__name__:
                continue
            if hasattr(member, "__dataclass_fields__") or issubclass(member, Exception):
                continue
            if inspect.isabstract(member) or getattr(member, "_is_protocol", False):
                continue
            assert getattr(member, "MOCK_PROVIDER_NOT_FOR_PROD", False) is True, member.__name__


def test_the_two_chaos_modules_are_identical() -> None:
    gateway = (APP_DIRECTORY / "mocks" / "chaos.py").read_bytes()
    voice = (REPO_ROOT / "apps" / "voice-orchestrator" / "mocks" / "chaos.py").read_bytes()
    assert gateway == voice, "keep mocks/chaos.py identical in both apps"
