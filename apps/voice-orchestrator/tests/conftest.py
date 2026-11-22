"""Pytest fixtures for the verifier suite.

The verifier tests need only pytest, hypothesis and jsonschema, so they can run
without the worker's dependencies:

    uv run --isolated --no-project --python 3.12 --with pytest --with hypothesis \
        --with jsonschema pytest apps/voice-orchestrator/tests -q \
        --ignore=apps/voice-orchestrator/tests/test_settings.py \
        --ignore=apps/voice-orchestrator/tests/test_worker.py \
        --ignore=apps/voice-orchestrator/tests/test_livekit_probe.py

Add ``-m "not performance"`` to skip the 100,000-run latency measurement.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_VOICE_ORCHESTRATOR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_VOICE_ORCHESTRATOR))
# The billing package is imported from its own directory, as in the worker's image.
sys.path.insert(1, str(_VOICE_ORCHESTRATOR.parents[1] / "packages" / "database"))

from pipeline.zero_guess_verifier import CompiledMaps, SessionFacts  # noqa: E402

from tests import fixture_data  # noqa: E402


def pytest_configure(config: pytest.Config) -> None:
    """Register the marker here so --strict-markers holds under any configuration."""
    config.addinivalue_line("markers", "performance: long-running latency measurement of verify()")


@pytest.fixture(scope="session")
def maps() -> CompiledMaps:
    return fixture_data.make_maps()


@pytest.fixture(scope="session")
def session() -> SessionFacts:
    return fixture_data.make_session()
