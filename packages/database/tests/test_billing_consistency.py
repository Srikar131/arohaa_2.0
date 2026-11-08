"""Static checks that the billing code and schema agree with each other. Runs without the stack."""

from __future__ import annotations

from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
BILLING = PACKAGE_ROOT / "billing"
MIGRATION = PACKAGE_ROOT / "migrations" / "001_init_arohha_schema.sql"
LUA_DIRECTORY = PACKAGE_ROOT / "redis_lua"

UNSETTLED_PREDICATE = (
    "settled_at IS NULL AND (call_status IN ('RINGING', 'IN_PROGRESS') OR reserved_pulses > 0)"
)


def normalized(path: Path) -> str:
    """The file with every run of whitespace collapsed, so line wrapping does not matter."""
    return " ".join(path.read_text(encoding="utf-8").split())


def test_every_query_for_unsettled_calls_uses_one_definition() -> None:
    # rebuild's open reservations, plus the reconciler's orphan pass, true-up check and tenant scan.
    assert normalized(BILLING / "journal.py").count(UNSETTLED_PREDICATE) == 1
    assert normalized(BILLING / "reconciler.py").count(UNSETTLED_PREDICATE) == 3
    # The partial index the queries rely on.
    assert normalized(MIGRATION).count(UNSETTLED_PREDICATE) == 1


def test_scripts_named_in_adr_005_exist() -> None:
    names = {path.stem for path in LUA_DIRECTORY.glob("*.lua")}
    assert {"reserve_pulse", "settle_call", "credit_wallet", "load_wallet"} <= names
