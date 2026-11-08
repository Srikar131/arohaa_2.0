"""Pytest fixtures for the verifier suite.

Run with:
    uv run --isolated --no-project --python 3.12 --with pytest --with hypothesis \
        --with jsonschema pytest apps/voice-orchestrator/tests -q
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_VOICE_ORCHESTRATOR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_VOICE_ORCHESTRATOR))
sys.path.insert(0, str(_VOICE_ORCHESTRATOR / "tests"))

from pipeline.zero_guess_verifier import CompiledMaps, SessionFacts  # noqa: E402

import fixture_data  # noqa: E402


@pytest.fixture(scope="session")
def maps() -> CompiledMaps:
    return fixture_data.make_maps()


@pytest.fixture(scope="session")
def session() -> SessionFacts:
    return fixture_data.make_session()
