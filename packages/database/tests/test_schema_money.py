"""P0-B2 acceptance tests 5 and 6, and the money-related corrections."""

from __future__ import annotations

import datetime as dt
import uuid

import asyncpg
import pytest
from billing.journal import SettlementRejectedError, settle_direct
from seed import World, build_world, fresh_row, insert_row, unique

pytestmark = pytest.mark.stack

FLOAT_TYPES = {"real", "double precision"}
MONEY_NAME_PARTS = (
    "paise",
    "paisa",
    "subpaise",
    "amount",
    "price",
    "cost",
    "fee",
    "balance",
    "_inr",
    "revenue",
    "margin",
)


@pytest.fixture(scope="module")
async def world(superuser: asyncpg.Connection) -> World:
    return await build_world(superuser)


async def all_columns(superuser: asyncpg.Connection) -> list[asyncpg.Record]:
    rows: list[asyncpg.Record] = await superuser.fetch(
        """
        SELECT table_name, column_name, data_type
        FROM information_schema.columns
        WHERE table_schema = 'public'
        ORDER BY table_name, ordinal_position
        """
    )
    return rows


async def test_every_paise_column_is_bigint_and_no_money_column_is_a_float(
    superuser: asyncpg.Connection,
) -> None:
    columns = await all_columns(superuser)
    problems: list[str] = []
    paise_columns = 0
    for column in columns:
        name = column["column_name"]
        if name.endswith("_paise") or name.endswith("_subpaise"):
            paise_columns += 1
            if column["data_type"] != "bigint":
                problems.append(f"{column['table_name']}.{name} is {column['data_type']}")
        if any(part in name for part in MONEY_NAME_PARTS) and column["data_type"] in FLOAT_TYPES:
            problems.append(f"{column['table_name']}.{name} is a float type")
        if column["data_type"] in FLOAT_TYPES or column["data_type"] == "money":
            problems.append(f"{column['table_name']}.{name} has a forbidden type: {column['data_type']}")
    print(f"\n*_paise and *_subpaise columns: {paise_columns}, problems: {len(problems)}")
    assert paise_columns > 15
    assert problems == []


async def test_no_rupee_columns_remain(superuser: asyncpg.Connection) -> None:
    rupee = [c["column_name"] for c in await all_columns(superuser) if c["column_name"].endswith("_inr")]
    assert rupee == []


async def test_odd_paise_rate_is_refused(superuser: asyncpg.Connection, world: World) -> None:
    with pytest.raises(asyncpg.CheckViolationError):
        await superuser.execute(
            "UPDATE billing_accounts SET rate_per_minute_paise = 601 WHERE tenant_id = $1", world.tenant_id
        )


async def test_pulse_duration_other_than_30_is_refused(superuser: asyncpg.Connection, world: World) -> None:
    with pytest.raises(asyncpg.CheckViolationError):
        await superuser.execute(
            "UPDATE billing_accounts SET pulse_duration_seconds = 60 WHERE tenant_id = $1", world.tenant_id
        )


async def test_default_rate_is_600_and_pulse_cost_is_300(superuser: asyncpg.Connection, world: World) -> None:
    row = await superuser.fetchrow(
        "SELECT rate_per_minute_paise, pulse_duration_seconds, pulse_cost_paise FROM billing_accounts WHERE tenant_id = $1",
        world.tenant_id,
    )
    assert row is not None
    print(f"\nbilling defaults: {dict(row)}")
    assert row["rate_per_minute_paise"] == 600
    assert row["pulse_duration_seconds"] == 30
    assert row["pulse_cost_paise"] == 300


async def test_pulse_cost_cannot_be_written_directly(superuser: asyncpg.Connection, world: World) -> None:
    with pytest.raises(asyncpg.PostgresError):
        await superuser.execute(
            "UPDATE billing_accounts SET pulse_cost_paise = 1 WHERE tenant_id = $1", world.tenant_id
        )


async def test_prepaid_cannot_have_a_credit_limit(superuser: asyncpg.Connection, world: World) -> None:
    with pytest.raises(asyncpg.CheckViolationError):
        await superuser.execute(
            "UPDATE billing_accounts SET credit_limit_paise = 100 WHERE tenant_id = $1", world.tenant_id
        )


async def test_enterprise_custom_rate_stays_whole_paise(superuser: asyncpg.Connection) -> None:
    world = await build_world(superuser)
    await superuser.execute(
        "UPDATE billing_accounts SET billing_mode = 'POSTPAID_ENTERPRISE', rate_per_minute_paise = 450 WHERE tenant_id = $1",
        world.tenant_id,
    )
    cost = await superuser.fetchval(
        "SELECT pulse_cost_paise FROM billing_accounts WHERE tenant_id = $1", world.tenant_id
    )
    assert cost == 225


async def test_cogs_total_must_equal_the_layers(superuser: asyncpg.Connection) -> None:
    world = await build_world(superuser)
    # A second call so the primary key does not collide.
    call = fresh_row("call_sessions", world)
    await insert_row(superuser, "call_sessions", call)
    world.rows["call_sessions"] = call
    row = fresh_row("call_cogs_audit", world)
    row["total_cogs_subpaise"] = row["total_cogs_subpaise"] + 1
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "call_cogs_audit", row)


async def test_invoice_total_must_equal_taxable_plus_tax(superuser: asyncpg.Connection, world: World) -> None:
    row = fresh_row("gst_invoices", world)
    row["total_paise"] = row["total_paise"] - 1
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "gst_invoices", row)


async def test_journal_amount_must_be_positive(superuser: asyncpg.Connection, world: World) -> None:
    row = fresh_row("ledger_journal_entries", world)
    row["amount_paise"] = 0
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "ledger_journal_entries", row)


async def test_top_up_payment_id_is_unique_per_provider(superuser: asyncpg.Connection, world: World) -> None:
    row = fresh_row("payments", world)
    row["provider_payment_id"] = f"pay_duplicate_{unique()}"
    await insert_row(superuser, "payments", row)
    duplicate = fresh_row("payments", world)
    duplicate["provider_payment_id"] = row["provider_payment_id"]
    duplicate["payment_id"] = uuid.uuid4()
    with pytest.raises(asyncpg.UniqueViolationError):
        await insert_row(superuser, "payments", duplicate)


# ---------------------------------------------------------------------------------------------
# RT2-02 (SC-267): a prepaid wallet is exactly 600 paise per minute. Postpaid custom rates stay.
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("rate", [500, 598, 700, 1200])
async def test_prepaid_rate_other_than_600_is_refused_on_update(
    superuser: asyncpg.Connection, world: World, rate: int
) -> None:
    """Each rate is even and whole paise, so only the prepaid binding can refuse it."""
    with pytest.raises(asyncpg.CheckViolationError) as refused:
        await superuser.execute(
            "UPDATE billing_accounts SET rate_per_minute_paise = $1 WHERE tenant_id = $2",
            rate,
            world.tenant_id,
        )
    print(f"\nprepaid rate {rate}: {refused.value.constraint_name}")
    assert refused.value.constraint_name == "ck_billing_prepaid_rate_is_600"


async def test_the_platform_role_is_bound_by_the_prepaid_rate_too(
    superuser: asyncpg.Connection, platform_connection: asyncpg.Connection, world: World
) -> None:
    """The role that manages billing accounts holds the grant, so only the constraint can refuse."""
    with pytest.raises(asyncpg.CheckViolationError) as refused:
        await platform_connection.execute(
            "UPDATE billing_accounts SET rate_per_minute_paise = 700 WHERE tenant_id = $1", world.tenant_id
        )
    assert refused.value.constraint_name == "ck_billing_prepaid_rate_is_600"
    rate = await superuser.fetchval(
        "SELECT rate_per_minute_paise FROM billing_accounts WHERE tenant_id = $1", world.tenant_id
    )
    assert rate == 600


async def test_prepaid_rate_other_than_600_is_refused_on_insert(superuser: asyncpg.Connection) -> None:
    other = World(tenant_id=uuid.uuid4())
    await insert_row(superuser, "tenants", fresh_row("tenants", other))
    row = {
        "account_id": uuid.uuid4(),
        "tenant_id": other.tenant_id,
        "billing_mode": "PREPAID_WALLET",
        "rate_per_minute_paise": 700,
    }
    with pytest.raises(asyncpg.CheckViolationError) as refused:
        await insert_row(superuser, "billing_accounts", row)
    assert refused.value.constraint_name == "ck_billing_prepaid_rate_is_600"

    # The default rate is 600, so a prepaid row that names no rate is accepted.
    row.pop("rate_per_minute_paise")
    await insert_row(superuser, "billing_accounts", row)
    stored = await superuser.fetchrow(
        "SELECT billing_mode, rate_per_minute_paise, pulse_cost_paise FROM billing_accounts WHERE tenant_id = $1",
        other.tenant_id,
    )
    assert stored is not None
    assert dict(stored) == {
        "billing_mode": "PREPAID_WALLET",
        "rate_per_minute_paise": 600,
        "pulse_cost_paise": 300,
    }


async def test_postpaid_keeps_custom_rates_but_cannot_go_prepaid_at_one(
    superuser: asyncpg.Connection,
) -> None:
    world = await build_world(superuser)
    await superuser.execute(
        "UPDATE billing_accounts SET billing_mode = 'POSTPAID_ENTERPRISE', rate_per_minute_paise = 800 WHERE tenant_id = $1",
        world.tenant_id,
    )
    cost = await superuser.fetchval(
        "SELECT pulse_cost_paise FROM billing_accounts WHERE tenant_id = $1", world.tenant_id
    )
    assert cost == 400

    # Moving back to prepaid while still on the custom rate is refused; together with 600 it is fine.
    with pytest.raises(asyncpg.CheckViolationError) as refused:
        await superuser.execute(
            "UPDATE billing_accounts SET billing_mode = 'PREPAID_WALLET' WHERE tenant_id = $1",
            world.tenant_id,
        )
    assert refused.value.constraint_name == "ck_billing_prepaid_rate_is_600"
    await superuser.execute(
        "UPDATE billing_accounts SET billing_mode = 'PREPAID_WALLET', rate_per_minute_paise = 600 WHERE tenant_id = $1",
        world.tenant_id,
    )


# ---------------------------------------------------------------------------------------------
# RT3-11 (SC-285): a prepaid call's pulse_cost_paise is exactly 300, and the runtime role cannot
# choose it. The grant refusal is proven in test_schema_column_grants. These are the values.
# ---------------------------------------------------------------------------------------------

CALL_COST_BLOCKED = "AH005"


async def stored_call_cost(superuser: asyncpg.Connection, call_id: uuid.UUID) -> int | None:
    cost: int | None = await superuser.fetchval(
        "SELECT pulse_cost_paise FROM call_sessions WHERE call_id = $1", call_id
    )
    return cost


@pytest.mark.parametrize("cost", [1, 299, 301, 450])
async def test_a_prepaid_call_cannot_be_priced_at_anything_but_300(
    superuser: asyncpg.Connection, platform_connection: asyncpg.Connection, cost: int
) -> None:
    """Every role that holds the column is bound, including the superuser. Nothing is written."""
    world = await build_world(superuser)
    call_id = world.pk("call_sessions")
    assert await stored_call_cost(superuser, call_id) is None

    for connection, label in ((platform_connection, "arohha_platform"), (superuser, "superuser")):
        with pytest.raises(asyncpg.PostgresError) as refused:
            await connection.execute(
                "UPDATE call_sessions SET pulse_cost_paise = $1 WHERE call_id = $2", cost, call_id
            )
        print(f"\n{label} setting a prepaid call to {cost}: {refused.value.sqlstate} {refused.value}")
        assert refused.value.sqlstate == CALL_COST_BLOCKED
    assert await stored_call_cost(superuser, call_id) is None


async def test_a_prepaid_call_may_hold_exactly_300_or_nothing(
    superuser: asyncpg.Connection, platform_connection: asyncpg.Connection
) -> None:
    world = await build_world(superuser)
    call_id = world.pk("call_sessions")
    assert (
        await platform_connection.execute(
            "UPDATE call_sessions SET pulse_cost_paise = 300 WHERE call_id = $1", call_id
        )
        == "UPDATE 1"
    )
    assert await stored_call_cost(superuser, call_id) == 300
    assert (
        await platform_connection.execute(
            "UPDATE call_sessions SET pulse_cost_paise = NULL WHERE call_id = $1", call_id
        )
        == "UPDATE 1"
    )
    assert await stored_call_cost(superuser, call_id) is None


async def test_a_prepaid_call_row_cannot_be_inserted_at_another_price(
    superuser: asyncpg.Connection,
) -> None:
    world = await build_world(superuser)
    row = fresh_row("call_sessions", world)
    row["pulse_cost_paise"] = 1
    with pytest.raises(asyncpg.PostgresError) as refused:
        await insert_row(superuser, "call_sessions", row)
    assert refused.value.sqlstate == CALL_COST_BLOCKED

    row["pulse_cost_paise"] = 300
    await insert_row(superuser, "call_sessions", row)
    assert await stored_call_cost(superuser, row["call_id"]) == 300


async def test_a_postpaid_call_keeps_a_custom_price(
    superuser: asyncpg.Connection, platform_connection: asyncpg.Connection
) -> None:
    """Custom rates stay for postpaid (Doc 05, SC-267), on the row and through settlement."""
    world = await build_world(superuser)
    await superuser.execute(
        "UPDATE billing_accounts SET billing_mode = 'POSTPAID_ENTERPRISE', rate_per_minute_paise = 900 WHERE tenant_id = $1",
        world.tenant_id,
    )
    call_id = world.pk("call_sessions")
    assert (
        await platform_connection.execute(
            "UPDATE call_sessions SET pulse_cost_paise = 450 WHERE call_id = $1", call_id
        )
        == "UPDATE 1"
    )
    assert await stored_call_cost(superuser, call_id) == 450

    # settle_direct is the settlement path: the charge follows the contract rate, 450 paise a pulse.
    other_call = fresh_row("call_sessions", world)
    await insert_row(superuser, "call_sessions", other_call)
    settled = await settle_direct(
        platform_connection,
        tenant_id=world.tenant_id,
        call_id=other_call["call_id"],
        billing_mode="POSTPAID_ENTERPRISE",
        pulse_cost_paise=450,
        reserved_pulses=2,
        answered_seconds=45,
        ended_at=dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.UTC),
    )
    assert settled.journal_entry_written
    assert await stored_call_cost(superuser, other_call["call_id"]) == 450
    amount = await superuser.fetchval(
        "SELECT amount_paise FROM ledger_journal_entries WHERE reference_id = $1", other_call["call_id"]
    )
    assert amount == 900


async def test_a_prepaid_settlement_at_another_price_is_refused_before_money_moves(
    superuser: asyncpg.Connection, platform_connection: asyncpg.Connection
) -> None:
    """The Redis script takes its price from the caller, so a wrong one is stopped here, not charged."""
    world = await build_world(superuser)
    call_id = world.pk("call_sessions")
    before = await superuser.fetchval(
        "SELECT count(*) FROM ledger_journal_entries WHERE tenant_id = $1", world.tenant_id
    )
    with pytest.raises(SettlementRejectedError, match="prepaid pulse"):
        await settle_direct(
            platform_connection,
            tenant_id=world.tenant_id,
            call_id=call_id,
            billing_mode="PREPAID_WALLET",
            pulse_cost_paise=1,
            reserved_pulses=2,
            answered_seconds=45,
            ended_at=dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.UTC),
        )
    assert (
        await superuser.fetchval(
            "SELECT count(*) FROM ledger_journal_entries WHERE tenant_id = $1", world.tenant_id
        )
        == before
    )
    assert await stored_call_cost(superuser, call_id) is None


async def test_a_prepaid_settlement_at_300_still_writes_the_price(
    superuser: asyncpg.Connection, platform_connection: asyncpg.Connection
) -> None:
    world = await build_world(superuser)
    call_id = world.pk("call_sessions")
    await settle_direct(
        platform_connection,
        tenant_id=world.tenant_id,
        call_id=call_id,
        billing_mode="PREPAID_WALLET",
        pulse_cost_paise=300,
        reserved_pulses=2,
        answered_seconds=45,
        ended_at=dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.UTC),
    )
    assert await stored_call_cost(superuser, call_id) == 300
