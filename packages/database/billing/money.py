"""Pure whole-paise arithmetic.

Billing is per started 30-second pulse with no proration (SC-028):
``billed_pulses = ceil(answered_seconds / 30)``, minimum 1 for an answered call, capped at the
pulses that were reserved. ``settle_call.lua`` applies the same rule inside Redis. This module
is for the direct PostgreSQL path, which has no lease to read (ADR-005 rebuild step 4).

Integer floor division only. Python's ``/`` produces a float and is never used for money.
"""

from __future__ import annotations

PULSE_SECONDS = 30
# Default prepaid pulse is 300 paise (Rs 6.00/min); plans can configure any positive even paise rate.
DEFAULT_PREPAID_PULSE_COST_PAISE = 300
PREPAID_PULSE_COST_PAISE = DEFAULT_PREPAID_PULSE_COST_PAISE
# A renewal is made this many seconds before each pulse boundary: 25 s, 55 s, 85 s and so on
# (FR-17, ADR-005). The rebuild uses it to bound how many pulses a call can have reserved by now.
RENEWAL_LEAD_SECONDS = 5


def billed_pulses(answered_seconds: int, reserved_pulses: int) -> int:
    """Pulses to bill for a call that was answered for ``answered_seconds`` whole seconds."""
    if answered_seconds <= 0 or reserved_pulses <= 0:
        return 0
    started_pulses = (answered_seconds + PULSE_SECONDS - 1) // PULSE_SECONDS
    return min(started_pulses, reserved_pulses)


def charge_paise(billed: int, pulse_cost_paise: int) -> int:
    return billed * pulse_cost_paise
