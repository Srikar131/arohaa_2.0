"""Static checks that the billing code and schema agree with each other. Runs without the stack."""

from __future__ import annotations

from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
BILLING = PACKAGE_ROOT / "billing"
MIGRATION = PACKAGE_ROOT / "migrations" / "001_init_arohha_schema.sql"
LUA_DIRECTORY = PACKAGE_ROOT / "redis_lua"

# The calls that can have money in flight: one definition, in the migration (SC-284).
COULD_HAVE_RESERVED_PREDICATE = (
    "settled_at IS NULL AND arohha_call_could_have_reserved(call_status, reserved_pulses)"
)


def normalized(path: Path) -> str:
    """The file with every run of whitespace collapsed, so line wrapping does not matter."""
    return " ".join(path.read_text(encoding="utf-8").split())


def test_every_query_for_unsettled_calls_uses_one_definition() -> None:
    # The rebuild's hold-back, and the reconciler's orphan pass, true-up check and tenant scan.
    assert normalized(BILLING / "journal.py").count(COULD_HAVE_RESERVED_PREDICATE) == 1
    assert normalized(BILLING / "reconciler.py").count(COULD_HAVE_RESERVED_PREDICATE) == 3
    # No other copy of the never-answered list survives in the billing code.
    assert "NOT IN ('QUEUED_COMPLIANCE_VERIFIED'" not in normalized(BILLING / "reconciler.py")
    assert "NOT IN ('QUEUED_COMPLIANCE_VERIFIED'" not in normalized(BILLING / "journal.py")
    # The partial index every one of those queries relies on.
    assert "ON call_sessions(tenant_id, started_at) WHERE settled_at IS NULL;" in normalized(MIGRATION)


def test_scripts_named_in_adr_005_exist() -> None:
    names = {path.stem for path in LUA_DIRECTORY.glob("*.lua")}
    assert {"reserve_pulse", "settle_call", "credit_wallet", "load_wallet"} <= names
