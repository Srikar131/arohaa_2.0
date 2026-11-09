"""Acceptance test 4 (P0-B4): the production images hold no mock and cannot import one.

Build the images first, one at a time, under the heavy-step lock:

    docker build --target production -f infra/docker/api-gateway.Dockerfile \
        -t arohha-api-gateway:production .
    docker build --target production -f infra/docker/voice-orchestrator.Dockerfile \
        -t arohha-voice-worker:production .

Then run: `uv run --frozen pytest -m production_images tests/integration/test_production_images.py -v`.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
IMAGES = ("arohha-api-gateway:production", "arohha-voice-worker:production")
MOCK_PATH = re.compile(r"(^|/)mocks(/|$)")
POISON_IMAGE = "arohha-gate-poison:test"
# These two contract files name the tag as the gate's own data; they contain no mock.
ALLOWED_TAG_FILES = ("arohha_contracts/provider_gate.py", "arohha_contracts/providers.py")

pytestmark = pytest.mark.production_images


def docker() -> str:
    path = shutil.which("docker")
    if path is None:
        pytest.fail("docker is required for the production image tests")
    return path


def load_gate() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "production_mock_gate", REPO_ROOT / "scripts" / "production_mock_gate.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def run_in_image(image: str, *command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            docker(),
            "run",
            "--rm",
            "--network",
            "none",
            "--memory",
            "256m",
            "--memory-swap",
            "256m",
            "--entrypoint",
            "python",
            image,
            *command,
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


@pytest.fixture(scope="module", params=IMAGES)
def image(request: pytest.FixtureRequest) -> str:
    name = cast(str, request.param)
    check = subprocess.run(
        [docker(), "image", "inspect", name], capture_output=True, text=True, timeout=30, check=False
    )
    if check.returncode != 0:
        pytest.fail(f"{name} is not built; build it with `docker build --target production` first")
    return name


def test_no_mocks_directory_exists_anywhere_in_the_image(image: str) -> None:
    script = (
        "import os, json\n"
        "dirs = []\n"
        "for root in ('/srv', '/usr/local/lib/python3.12/site-packages'):\n"
        "    for directory, subdirs, _ in os.walk(root):\n"
        "        dirs += [os.path.join(directory, name) for name in subdirs if name == 'mocks']\n"
        "print(json.dumps(dirs))\n"
    )
    result = run_in_image(image, "-c", script)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip()) == []


def test_no_source_file_in_the_image_carries_the_mock_tag(image: str) -> None:
    script = (
        "import os, json\n"
        f"allowed = {ALLOWED_TAG_FILES!r}\n"
        "tagged = []\n"
        "for root in ('/srv/app', '/srv/venv/lib'):\n"
        "    for directory, _, files in os.walk(root):\n"
        "        for name in files:\n"
        "            path = os.path.join(directory, name)\n"
        "            if name.endswith('.py') and not path.endswith(allowed):\n"
        "                if 'MOCK_PROVIDER_NOT_FOR_PROD' in open(path, encoding='utf-8', errors='ignore').read():\n"
        "                    tagged.append(path)\n"
        "print(json.dumps(tagged))\n"
    )
    result = run_in_image(image, "-c", script)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip()) == []


@pytest.mark.parametrize(
    "module",
    ["mocks", "mocks.whatsapp", "mocks.llm_streaming", "mocks.chaos"],
)
def test_importing_a_mock_fails(image: str, module: str) -> None:
    result = run_in_image(image, "-c", f"import {module}")
    assert result.returncode != 0
    assert "ModuleNotFoundError" in result.stderr


def test_production_settings_are_baked_in(image: str) -> None:
    result = run_in_image(
        image, "-c", "import os; print(os.environ['APP_ENV'], os.environ['ALLOW_MOCK_PROVIDERS'])"
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["production", "false"]


def test_overriding_app_env_cannot_load_a_mock_because_the_files_are_gone(image: str) -> None:
    """Even with development settings forced in, the image holds nothing to import."""
    result = subprocess.run(
        [
            docker(),
            "run",
            "--rm",
            "--network",
            "none",
            "--memory",
            "256m",
            "--memory-swap",
            "256m",
            "-e",
            "APP_ENV=development",
            "-e",
            "ALLOW_MOCK_PROVIDERS=true",
            "-e",
            "DATABASE_URL=postgresql://arohha_app:synthetic@127.0.0.1:1/arohha_local",
            "-e",
            "REDIS_CLUSTER_URL=redis://127.0.0.1:1",
            image,
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode != 0
    assert "cannot be imported" in result.stderr, result.stderr
    assert "ModuleNotFoundError" in result.stderr, result.stderr


def test_the_entry_point_refuses_to_start_because_every_port_is_a_mock(image: str) -> None:
    if "voice" in image:
        result = subprocess.run(
            [
                docker(),
                "run",
                "--rm",
                "--network",
                "none",
                "--memory",
                "256m",
                "--memory-swap",
                "256m",
                image,
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        expected = "VertexGeminiLlmMock"
    else:
        result = subprocess.run(
            [
                docker(),
                "run",
                "--rm",
                "--network",
                "none",
                "--memory",
                "256m",
                "--memory-swap",
                "256m",
                "-e",
                "DATABASE_URL=postgresql://arohha_app:synthetic@127.0.0.1:1/arohha_local",
                "-e",
                "REDIS_CLUSTER_URL=redis://127.0.0.1:1",
                image,
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        expected = "LocalWhatsappMock"
    assert result.returncode != 0
    assert expected in result.stderr, result.stderr
    assert "SC-117" in result.stderr


def _iterate_layer_names(archive: tarfile.TarFile) -> list[str]:
    return [member.name for member in archive]


def test_no_layer_of_the_image_ever_contained_a_mock_file(image: str) -> None:
    """Scan every layer of the saved image, not only the final filesystem."""
    process = subprocess.Popen([docker(), "save", image], stdout=subprocess.PIPE)
    assert process.stdout is not None
    offending: list[str] = []
    layers_seen = 0
    try:
        with tarfile.open(fileobj=cast(Any, process.stdout), mode="r|*") as outer:
            for member in outer:
                if not member.isfile():
                    continue
                layer = outer.extractfile(member)
                if layer is None:
                    continue
                try:
                    with tarfile.open(fileobj=cast(Any, layer), mode="r|*") as inner:
                        layers_seen += 1
                        offending += [
                            f"{member.name}:{name}"
                            for name in _iterate_layer_names(inner)
                            if MOCK_PATH.search(name) and "site-packages" not in name
                        ]
                except tarfile.ReadError:
                    continue
    finally:
        process.stdout.close()
        process.wait(timeout=120)
    assert layers_seen > 0, "no layers were read from the saved image"
    assert offending == []


def test_the_gate_step_fails_when_an_image_contains_a_mock() -> None:
    """A poison image, derived in seconds from the real production image, must fail the gate."""
    gate = load_gate()
    binary = docker()
    assert gate.image_problems(binary, "arohha-api-gateway:production") == [], "the real image must be clean"
    with tempfile.TemporaryDirectory() as context:
        dockerfile = (
            "FROM arohha-api-gateway:production\n"
            "USER root\n"
            "RUN mkdir -p /srv/app/mocks && printf 'MOCK_PROVIDER_NOT_FOR_PROD = True\\n' > /srv/app/mocks/leak.py\n"
            "USER arohha\n"
        )
        build = subprocess.run(
            [binary, "build", "--memory", "256m", "-t", POISON_IMAGE, "-f", "-", context],
            input=dockerfile,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        assert build.returncode == 0, build.stdout + build.stderr
    try:
        problems: list[Any] = gate.image_problems(binary, POISON_IMAGE)
        assert any("mock directory" in problem.detail for problem in problems), problems
        assert any("carries" in problem.detail for problem in problems), problems
    finally:
        subprocess.run(
            [binary, "image", "rm", "-f", POISON_IMAGE], capture_output=True, timeout=120, check=False
        )
