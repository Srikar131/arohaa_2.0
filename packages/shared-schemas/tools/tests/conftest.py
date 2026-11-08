"""Shared fixtures for the contract tests."""

from __future__ import annotations

from typing import Any

import pytest

from tests.doc03_examples import (
    apply_spec_corrections,
    doc_03_control_header_example,
    doc_03_fact_graph_example,
)


@pytest.fixture
def corrected_fact_graph() -> dict[str, Any]:
    return apply_spec_corrections(doc_03_fact_graph_example())


@pytest.fixture
def doc03_control_header() -> dict[str, Any]:
    return doc_03_control_header_example()
