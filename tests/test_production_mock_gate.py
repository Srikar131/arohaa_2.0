"""The CI gate script: env files, static scan, inventory (ADR-009, brief P0-B4)."""

from __future__ import annotations

import importlib.util
import sys
import textwrap
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
GATE_SCRIPT = REPO_ROOT / "scripts" / "production_mock_gate.py"


@pytest.fixture(scope="module")
def gate() -> ModuleType:
    spec = importlib.util.spec_from_file_location("production_mock_gate", GATE_SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(content), encoding="utf-8")


def test_the_whole_gate_passes_on_this_repository(
    gate: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    assert gate.main([]) == 0
    output = capsys.readouterr().out
    assert "PRODUCTION MOCK GATE: PASSED" in output
    # The inventory is printed for the Red-Team and the founder package.
    for name in ("LocalWhatsappMock", "RazorpayPaymentsMock", "VertexGeminiLlmMock", "CartesiaSonicTtsMock"):
        assert name in output


def test_the_production_template_disables_mocks(gate: ModuleType) -> None:
    problems, files = gate.production_env_problems(REPO_ROOT)
    assert any(path.name == "production.env.template" for path in files)
    assert problems == []


@pytest.mark.parametrize(
    "line",
    [
        "ALLOW_MOCK_PROVIDERS=true",
        "ALLOW_MOCK_PROVIDERS=True",
        "ALLOW_MOCK_PROVIDERS=1",
        'ALLOW_MOCK_PROVIDERS="true"',
        "ALLOW_MOCK_PROVIDERS=false\nPROVIDER_WHATSAPP=mock",
    ],
)
def test_a_production_env_file_that_enables_mocks_fails(gate: ModuleType, tmp_path: Path, line: str) -> None:
    write(tmp_path / "infra" / "docker" / "production.env.template", f"APP_ENV=production\n{line}\n")
    problems, _ = gate.production_env_problems(tmp_path)
    assert problems


def test_a_production_env_file_must_state_false_explicitly(gate: ModuleType, tmp_path: Path) -> None:
    write(tmp_path / ".env.production", "APP_ENV=production\n")
    problems, _ = gate.production_env_problems(tmp_path)
    assert problems
    assert "must be 'false'" in problems[0].detail


def test_any_env_file_setting_app_env_production_counts(gate: ModuleType, tmp_path: Path) -> None:
    write(tmp_path / "deploy.env.example", "APP_ENV=production\nALLOW_MOCK_PROVIDERS=true\n")
    problems, files = gate.production_env_problems(tmp_path)
    assert files
    assert problems


def test_inline_comments_and_quotes_are_parsed(gate: ModuleType, tmp_path: Path) -> None:
    write(tmp_path / ".env.production", 'APP_ENV="production"\nALLOW_MOCK_PROVIDERS=false # never true\n')
    problems, files = gate.production_env_problems(tmp_path)
    assert files
    assert problems == []


def test_developer_env_files_are_never_read(gate: ModuleType, tmp_path: Path) -> None:
    write(tmp_path / ".env.local", "APP_ENV=production\nALLOW_MOCK_PROVIDERS=true\n")
    write(tmp_path / ".env", "APP_ENV=production\nALLOW_MOCK_PROVIDERS=true\n")
    write(tmp_path / ".secrets" / "production.env", "ALLOW_MOCK_PROVIDERS=true\n")
    problems, files = gate.production_env_problems(tmp_path)
    assert files == []
    assert problems == []


def test_the_example_file_is_not_a_production_env_file(gate: ModuleType) -> None:
    _, files = gate.production_env_problems(REPO_ROOT)
    assert all(path.name != ".env.example" for path in files)


def test_a_clean_production_tree_has_no_static_problems(gate: ModuleType) -> None:
    problems, scanned = gate.static_import_problems(REPO_ROOT)
    assert problems == []
    assert scanned > 20


@pytest.mark.parametrize(
    "source",
    [
        "import mocks\n",
        "import mocks.whatsapp\n",
        "from mocks.whatsapp import LocalWhatsappMock\n",
        "from mocks import whatsapp\n",
        "from . import mocks\n",
        "from .. import mocks as local_mocks\n",
        "from package import mocks\n",
        'import importlib\nimportlib.import_module("mocks.payments")\n',
        '__import__("mocks.payments")\n',
        'MODULE = "mocks.payments"\n',
        "class Sneaky:\n    MOCK_PROVIDER_NOT_FOR_PROD = True\n",
    ],
)
def test_production_code_cannot_reach_a_mock(gate: ModuleType, tmp_path: Path, source: str) -> None:
    write(tmp_path / "apps" / "api-gateway" / "routes" / "billing.py", source)
    problems, _ = gate.static_import_problems(tmp_path)
    assert problems


def test_mock_and_test_directories_are_not_production_code(gate: ModuleType, tmp_path: Path) -> None:
    write(tmp_path / "apps" / "api-gateway" / "mocks" / "x.py", "import mocks.whatsapp\n")
    write(tmp_path / "apps" / "api-gateway" / "tests" / "y.py", "import mocks.whatsapp\n")
    problems, scanned = gate.static_import_problems(tmp_path)
    assert scanned == 0
    assert problems == []


def test_the_gate_module_may_name_mock_paths_as_catalog_strings(gate: ModuleType) -> None:
    # provider_gate.py is the only production file allowed to hold "mocks.*" strings.
    source = gate.GATE_MODULE.read_text(encoding="utf-8")
    assert "mocks.whatsapp" in source


def test_every_catalogued_mock_is_refused_by_the_real_gate(gate: ModuleType) -> None:
    assert gate.gate_refusal_problems() == []
