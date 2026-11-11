"""Acceptance tests 1, 2 and 3 for the voice worker: the real entry point, not a unit test."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

APP_DIRECTORY = Path(__file__).resolve().parents[1]
# The ports a call uses (worker.CALL_PORTS). The turn-detection and SIP-control ports are not
# resolved by the worker until their rows of Milestone 1 are built.
WORKER_MOCK_CLASSES = (
    "VertexGeminiLlmMock",
    "SarvamRealtimeAsrMock",
    "SarvamBulbulTtsMock",
)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def base_environment(**overrides: str) -> dict[str, str]:
    environment = dict(os.environ)
    environment.update(
        {
            "APP_ENV": "development",
            "ALLOW_MOCK_PROVIDERS": "true",
            "LIVEKIT_URL": "ws://127.0.0.1:1",
            "LIVEKIT_API_KEY": "synthetic-key",
            "LIVEKIT_API_SECRET": "synthetic-secret",
            "WORKER_HEALTH_HOST": "127.0.0.1",
        }
    )
    environment.update(overrides)
    return environment


def run_entry_point(environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "worker.py"],
        cwd=APP_DIRECTORY,
        env=environment,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )


def test_production_with_mocks_allowed_exits_non_zero_naming_the_mocks() -> None:
    result = run_entry_point(base_environment(APP_ENV="production", ALLOW_MOCK_PROVIDERS="true"))
    assert result.returncode != 0, result.stdout + result.stderr
    assert "refused mock adapter" in result.stderr
    for name in WORKER_MOCK_CLASSES:
        assert name in result.stderr, result.stderr
    assert "SC-117" in result.stderr


@pytest.mark.parametrize("allow", ["false", "True", "1", ""])
def test_development_with_mocks_not_exactly_true_exits_non_zero(allow: str) -> None:
    result = run_entry_point(base_environment(ALLOW_MOCK_PROVIDERS=allow))
    assert result.returncode != 0, result.stdout + result.stderr
    assert "refused mock adapter" in result.stderr
    assert "VertexGeminiLlmMock" in result.stderr


def test_development_defaults_start_on_mocks_and_serve_healthz() -> None:
    port = free_port()
    process = subprocess.Popen(
        [sys.executable, "worker.py"],
        cwd=APP_DIRECTORY,
        env=base_environment(WORKER_HEALTH_PORT=str(port)),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        deadline = time.monotonic() + 60
        answered = False
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as response:
                    if response.status == 200:
                        answered = True
                        break
            except (urllib.error.URLError, OSError):
                time.sleep(0.1)
        assert answered, "the worker never answered /healthz"
    finally:
        process.terminate()
        try:
            output, _ = process.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            output, _ = process.communicate()
    for name in WORKER_MOCK_CLASSES:
        assert name in output, output
    assert "MOCK_PROVIDER_NOT_FOR_PROD" in output
