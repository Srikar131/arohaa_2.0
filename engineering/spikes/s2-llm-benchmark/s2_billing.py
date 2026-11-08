"""How one captured call is reported to the spend guard. Used by the probe and the benchmark."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from s2_config import spend_guard
from vertex_client import StreamCapture

KIND_ACTUAL: Final = "actual"
KIND_NOT_BILLED: Final = "not_billed"
KIND_WORST_CASE: Final = "worst_case"


@dataclass(frozen=True)
class BillingOutcome:
    """What was recorded for one call. `cost_inr` is None when the worst-case estimate was kept."""

    kind: str
    cost_inr: Decimal | None
    reason: str


def record_outcome(call: spend_guard.PaidCall, capture: StreamCapture, model: str) -> BillingOutcome:
    """Tell the guard what happened.

    Google bills only requests that return 200 (pricing page, checked 2026-11-08), so a non-200 response is
    NOT_BILLED. A 200 stream that failed or reported no usage may still have been billed, and a request
    with no response at all is unknown, so those keep the worst-case estimate as spent.
    """
    if capture.status_code is not None and capture.status_code != 200:
        reason = f"HTTP {capture.status_code}"
        call.not_billed(reason)
        return BillingOutcome(KIND_NOT_BILLED, Decimal(0), reason)
    if (
        capture.status_code == 200
        and capture.exception is None
        and capture.error_text is None
        and capture.usage_metadata is not None
    ):
        try:
            units = spend_guard.gemini_units_from_usage(capture.usage_metadata)
        except spend_guard.SpendGuardError as exc:
            return BillingOutcome(KIND_WORST_CASE, None, str(exc))
        traffic_type = capture.usage_metadata.get("trafficType", "absent")
        call.actual(units, note=f"trafficType={traffic_type}")
        cost = spend_guard.GEMINI_PRICES.card(spend_guard.VENDOR_VERTEX, model).cost_inr(units)
        return BillingOutcome(KIND_ACTUAL, cost, f"trafficType={traffic_type}")
    return BillingOutcome(
        KIND_WORST_CASE,
        None,
        f"status={capture.status_code} exception={capture.exception} error={capture.error_text}",
    )
