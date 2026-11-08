"""Percentiles for the P0-S2 results: nearest-rank, so every reported number is a real measurement."""

from __future__ import annotations

import math
from collections.abc import Sequence


def nearest_rank(values: Sequence[float], percentile: float) -> float:
    """The smallest value such that at least `percentile` percent of the values are at or below it."""
    if not values:
        raise ValueError("no values")
    if not 0 < percentile <= 100:
        raise ValueError("percentile must be in (0, 100]")
    ordered = sorted(values)
    rank = math.ceil(percentile / 100 * len(ordered))
    return ordered[rank - 1]


def summarize_ms(values: Sequence[float]) -> dict[str, float | int | None]:
    """n, P50, P95, min and max of a list of millisecond measurements, or nulls when empty."""
    if not values:
        return {"n": 0, "p50_ms": None, "p95_ms": None, "min_ms": None, "max_ms": None}
    return {
        "n": len(values),
        "p50_ms": round(nearest_rank(values, 50), 1),
        "p95_ms": round(nearest_rank(values, 95), 1),
        "min_ms": round(min(values), 1),
        "max_ms": round(max(values), 1),
    }
