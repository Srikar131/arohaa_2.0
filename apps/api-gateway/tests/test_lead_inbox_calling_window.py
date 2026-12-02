"""A new lead inbox dials only between 09:00 and 21:00 India time."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any

from lead_store import LeadStore

TENANT = uuid.UUID("11111111-1111-4111-8111-111111111111")
CAMPAIGN = uuid.UUID("44444444-4444-4444-8444-444444444444")
MIGRATION = (
    Path(__file__).resolve().parents[3] / "packages/database/migrations/011_calling_window_default_trai.sql"
)


class _Connection:
    """A business with a declaration and an active fact list, and no inbox yet."""

    def __init__(self) -> None:
        self.insert_sql = ""

    async def fetchval(self, sql: str, *_args: Any) -> Any:
        if "INSERT INTO campaigns" in sql:
            self.insert_sql = sql
            return CAMPAIGN
        if "a2p_declaration_ref" in sql:
            return "DECLARATION-1"
        if "tenant_fact_graphs" in sql:
            return uuid.uuid4()
        return None


def test_a_new_lead_inbox_is_created_with_the_daytime_window() -> None:
    connection = _Connection()
    store = LeadStore("postgresql://app")

    created = asyncio.run(store._inbox(connection, TENANT))  # type: ignore[arg-type]

    assert created == CAMPAIGN
    assert "calling_window" in connection.insert_sql
    assert "'TRAI_09_21_IST'" in connection.insert_sql
    assert "ANYTIME_24X7" not in connection.insert_sql


def test_the_migration_makes_daytime_the_default_and_moves_existing_inboxes() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")

    assert "ALTER COLUMN calling_window SET DEFAULT 'TRAI_09_21_IST'" in sql
    assert "WHERE is_lead_inbox" in sql
