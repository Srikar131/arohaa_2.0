"""Static checks that the billing code and schema agree with each other. Runs without the stack."""

from __future__ import annotations

from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
BILLING = PACKAGE_ROOT / "billing"
MIGRATION = PACKAGE_ROOT / "migrations" / "001_init_arohha_schema.sql"
LUA_DIRECTORY = PACKAGE_ROOT / "redis_lua"

# The calls that could still be billed: unsettled, unless the status means the call was never
# answered. The rebuild is wider on purpose: it holds back every unsettled call (SC-284).
BILLABLE_UNSETTLED_PREDICATE = (
    "settled_at IS NULL AND (reserved_pulses > 0 OR call_status NOT IN ('QUEUED_COMPLIANCE_VERIFIED', "
    "'BLOCKED_BY_COMPLIANCE', 'NO_ANSWER', 'MISSED_1601_WA_SENT', 'REJECTED_INSUFFICIENT_FUNDS'))"
)


def normalized(path: Path) -> str:
    """The file with every run of whitespace collapsed, so line wrapping does not matter."""
    return " ".join(path.read_text(encoding="utf-8").split())


def test_every_query_for_unsettled_calls_uses_one_definition() -> None:
    # The rebuild holds back every unsettled call, whatever its status or persisted count (SC-284).
    assert 'FROM call_sessions WHERE tenant_id = $1 AND settled_at IS NULL """,' in normalized(
        BILLING / "journal.py"
    )
    # The reconciler's orphan pass, true-up check and tenant scan share one definition.
    assert normalized(BILLING / "reconciler.py").count(BILLABLE_UNSETTLED_PREDICATE) == 3
    # The partial index every one of those queries relies on.
    assert "ON call_sessions(tenant_id, started_at) WHERE settled_at IS NULL;" in normalized(MIGRATION)


def test_scripts_named_in_adr_005_exist() -> None:
    names = {path.stem for path in LUA_DIRECTORY.glob("*.lua")}
    assert {"reserve_pulse", "settle_call", "credit_wallet", "load_wallet"} <= names
