"""Static checks of the database migration: row-level security and truthful defaults.

These read packages/database/migrations/001_init_arohha_schema.sql and do not need a
database. Part 2 of the review runs the same rules against a real PostgreSQL.

The cross-tenant test (packages/database/tests/test_schema_cross_tenant.py) enumerates
tables from the live catalog, so a text search of that file cannot prove coverage. The
earlier static version of that check was a test error and was removed; Part 2 proves the
coverage on a real database.

SC-014: every tenant-owned table has RLS enabled and forced, a policy, and a
cross-tenant test. SC-017: MOS and quality fields are nullable with no default.
SC-018 and SC-019: no default may claim something that did not happen.
SC-015 and SC-020: the ledger and consent ledger are immutable, tenants are never
deleted.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATION = (REPO_ROOT / "packages" / "database" / "migrations" / "001_init_arohha_schema.sql").read_text(
    encoding="utf-8"
)

_TABLE_RE = re.compile(r"^CREATE TABLE (\w+) \(\n(.*?)^\);", re.DOTALL | re.MULTILINE)
TABLES: dict[str, str] = {match.group(1): match.group(2) for match in _TABLE_RE.finditer(MIGRATION)}
TENANT_TABLES = sorted(
    name for name, body in TABLES.items() if re.search(r"^\s+tenant_id\s", body, re.MULTILINE)
)

_LOOP_RE = re.compile(r"FOREACH table_name IN ARRAY ARRAY\[(.*?)\] LOOP", re.DOTALL)
RLS_LOOP_TABLES = re.findall(r"'(\w+)'", _LOOP_RE.search(MIGRATION).group(1))  # type: ignore[union-attr]
EXPLICIT_RLS_TABLES = {"tenants", "telecom_number_inventory", "voice_model_registry"}


def test_migration_has_the_ruled_table_count() -> None:
    """SC-011 and SC-237: the migration has 32 tables."""
    assert len(TABLES) == 32, sorted(TABLES)


def test_every_table_is_tenant_owned_or_explicitly_global() -> None:
    assert set(TABLES) == set(RLS_LOOP_TABLES) | EXPLICIT_RLS_TABLES, (
        f"tables with no RLS treatment: {set(TABLES) - set(RLS_LOOP_TABLES) - EXPLICIT_RLS_TABLES}"
    )


@pytest.mark.parametrize("table", sorted(EXPLICIT_RLS_TABLES))
def test_explicit_tables_enable_and_force_rls(table: str) -> None:
    assert f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;" in MIGRATION
    assert f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;" in MIGRATION
    assert re.search(rf"CREATE POLICY \w+ ON {table}\b", MIGRATION), f"{table} has no policy"


@pytest.mark.parametrize("table", TENANT_TABLES)
def test_tenant_owned_tables_have_rls(table: str) -> None:
    assert table in RLS_LOOP_TABLES or table in EXPLICIT_RLS_TABLES, f"{table} has tenant_id but no RLS"


def test_no_on_delete_cascade() -> None:
    """SC-020: nothing cascades; tenants and immutable records are never deleted."""
    assert "ON DELETE CASCADE" not in MIGRATION


@pytest.mark.parametrize(
    "column",
    [
        "mos_overall",
        "mos_code_switch",
        "mos_8khz_cellular",
        "p50_ttfb_ms",
        "caller_repeat_ask_rate_pct",
        "caller_hangup_under_5s_pct",
    ],
)
def test_quality_columns_are_nullable_without_default(column: str) -> None:
    """SC-017: MOS and voice quality fields are NULL until measured."""
    line = next(line for line in MIGRATION.splitlines() if line.strip().startswith(column))
    assert "DEFAULT" not in line.upper(), line
    assert "NOT NULL" not in line.upper(), line


@pytest.mark.parametrize(
    "column",
    [
        "ai_disclosure_played",
        "disclosure_timestamp_ms",
        "carrier_operator",
        "forwarding_setup_method",
    ],
)
def test_truth_columns_have_no_default(column: str) -> None:
    """SC-018 and SC-019: these state facts, so they have no default."""
    lines = [line for line in MIGRATION.splitlines() if re.match(rf"\s+{column}\b", line)]
    assert lines, f"{column} is missing from the migration"
    for line in lines:
        assert "DEFAULT" not in line.upper(), line


def test_voice_model_is_not_a_literal_default() -> None:
    """SC-019: the voice model default comes from the release gate."""
    assert "vm_ananya" not in MIGRATION.lower()


def test_prosody_warmth_default_is_not_a_measurement() -> None:
    """The prosody JSON default is a tuning value, but it must not contain a MOS score."""
    match = re.search(r"prosody_config JSONB NOT NULL DEFAULT '(.*?)'", MIGRATION, re.DOTALL)
    assert match is not None
    assert "mos" not in match.group(1).lower()


@pytest.mark.parametrize("table", ["ledger_journal_entries", "dpdp_consent_audit_ledger"])
def test_immutable_tables_block_update_delete_truncate_for_every_role(table: str) -> None:
    """SC-015: triggers block UPDATE, DELETE and TRUNCATE."""
    block = re.search(rf"CREATE TRIGGER \w+\s+BEFORE (.*?) ON {table}", MIGRATION, re.DOTALL)
    assert block is not None, f"{table} has no BEFORE trigger"
    for operation in ("UPDATE", "DELETE", "TRUNCATE"):
        assert operation in block.group(1), f"{table} trigger does not cover {operation}"
    assert re.search(rf"ALTER TABLE {table} ENABLE ALWAYS TRIGGER", MIGRATION), (
        f"{table} trigger is not ENABLE ALWAYS"
    )


def test_money_columns_are_integers() -> None:
    """FR-01: whole paise only, no fractional type on any money column."""
    violations = []
    for table, body in TABLES.items():
        for line in body.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("--"):
                continue
            names_money = re.search(
                r"(paise|rupee|_inr)\b", stripped, re.IGNORECASE
            ) and not stripped.startswith(("CONSTRAINT", "CHECK", "UNIQUE", "PRIMARY", "FOREIGN", "EXCLUDE"))
            if names_money and re.search(r"\b(NUMERIC|DECIMAL|REAL|FLOAT|DOUBLE)\b", stripped, re.IGNORECASE):
                violations.append(f"{table}: {stripped}")
    assert not violations, violations


def test_price_list_is_exact_in_migration() -> None:
    """FR-01: 600 paise per minute and exactly 30-second pulses."""
    assert "rate_per_minute_paise BIGINT NOT NULL DEFAULT 600" in MIGRATION
    assert "CHECK (pulse_duration_seconds = 30)" in MIGRATION
    assert "pulse_cost_paise BIGINT GENERATED ALWAYS AS (rate_per_minute_paise / 2) STORED" in MIGRATION
