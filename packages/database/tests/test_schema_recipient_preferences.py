"""Per-recipient preference bands, opt-outs and consent source (SC-202, SC-210)."""

from __future__ import annotations

import datetime as dt

import asyncpg
import pytest
from seed import World, build_world, fresh_row, hex64, insert_row, unique

pytestmark = pytest.mark.stack

MOMENT = dt.datetime(2026, 11, 9, 9, 0, tzinfo=dt.UTC)
OPT_OUT_CHANNELS = ("promotional", "service", "whatsapp")


@pytest.fixture(scope="module")
async def world(superuser: asyncpg.Connection) -> World:
    return await build_world(superuser)


async def columns_of(superuser: asyncpg.Connection, table: str) -> dict[str, asyncpg.Record]:
    rows = await superuser.fetch(
        """
        SELECT column_name, data_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = $1
        """,
        table,
    )
    return {row["column_name"]: row for row in rows}


def opted_out_row(world: World) -> dict[str, object]:
    row = fresh_row("recipient_preferences", world)
    row["promotional_bands_on"] = []
    row["promotional_opt_out"] = True
    row["promotional_opted_out_at"] = MOMENT
    row["consent_source"] = "RECIPIENT_REQUEST"
    return row


async def test_the_table_holds_a_keyed_hash_and_no_phone_number(superuser: asyncpg.Connection) -> None:
    columns = await columns_of(superuser, "recipient_preferences")
    assert "phone_lookup_hash" in columns
    assert [name for name in columns if "e164" in name or name in {"phone", "phone_number", "msisdn"}] == []


async def test_a_plain_number_is_refused_in_the_hash_column(
    superuser: asyncpg.Connection, world: World
) -> None:
    row = fresh_row("recipient_preferences", world)
    row["phone_lookup_hash"] = "+919000011111"
    with pytest.raises(asyncpg.PostgresError):
        await insert_row(superuser, "recipient_preferences", row)


async def test_columns_that_state_a_fact_have_no_default(superuser: asyncpg.Connection) -> None:
    columns = await columns_of(superuser, "recipient_preferences")
    for name in (
        "promotional_bands_on",
        "promotional_opt_out",
        "service_opt_out",
        "whatsapp_opt_out",
        "consent_source",
        "consent_recorded_at",
    ):
        assert columns[name]["is_nullable"] == "NO", name
        assert columns[name]["column_default"] is None, name


async def test_one_row_per_recipient_within_a_tenant(superuser: asyncpg.Connection) -> None:
    world_a = await build_world(superuser)
    world_b = await build_world(superuser)
    shared_hash = hex64(unique() * 8 + 4)

    first = fresh_row("recipient_preferences", world_a)
    first["phone_lookup_hash"] = shared_hash
    await insert_row(superuser, "recipient_preferences", first)

    duplicate = fresh_row("recipient_preferences", world_a)
    duplicate["phone_lookup_hash"] = shared_hash
    with pytest.raises(asyncpg.UniqueViolationError):
        await insert_row(superuser, "recipient_preferences", duplicate)

    # The same person can have a separate record with another business.
    other_tenant = fresh_row("recipient_preferences", world_b)
    other_tenant["phone_lookup_hash"] = shared_hash
    await insert_row(superuser, "recipient_preferences", other_tenant)


async def test_all_nine_time_bands_are_accepted_and_nothing_else(
    superuser: asyncpg.Connection, world: World
) -> None:
    row = fresh_row("recipient_preferences", world)
    row["promotional_bands_on"] = [
        "BAND_00_06",
        "BAND_06_08",
        "BAND_08_10",
        "BAND_10_12",
        "BAND_12_14",
        "BAND_14_16",
        "BAND_16_18",
        "BAND_18_21",
        "BAND_21_24",
    ]
    await insert_row(superuser, "recipient_preferences", row)

    unknown = fresh_row("recipient_preferences", world)
    unknown["promotional_bands_on"] = ["BAND_10_12", "ANY_TIME"]
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "recipient_preferences", unknown)


async def test_promotional_opt_out_cannot_keep_a_band_on(superuser: asyncpg.Connection, world: World) -> None:
    row = opted_out_row(world)
    row["promotional_bands_on"] = ["BAND_10_12"]
    with pytest.raises(asyncpg.CheckViolationError) as caught:
        await insert_row(superuser, "recipient_preferences", row)
    print(f"\nopted out with a band still on: {caught.value.constraint_name}")
    assert caught.value.constraint_name == "ck_recipient_promotional_opt_out_clears_bands"


async def test_an_opted_out_recipient_with_no_bands_is_accepted(
    superuser: asyncpg.Connection, world: World
) -> None:
    await insert_row(superuser, "recipient_preferences", opted_out_row(world))


async def test_opting_out_later_must_clear_the_bands_in_the_same_update(
    superuser: asyncpg.Connection, world: World
) -> None:
    row = fresh_row("recipient_preferences", world)
    await insert_row(superuser, "recipient_preferences", row)
    with pytest.raises(asyncpg.CheckViolationError) as caught:
        await superuser.execute(
            "UPDATE recipient_preferences SET promotional_opt_out = TRUE, promotional_opted_out_at = $1 "
            "WHERE preference_id = $2",
            MOMENT,
            row["preference_id"],
        )
    assert caught.value.constraint_name == "ck_recipient_promotional_opt_out_clears_bands"

    status = await superuser.execute(
        "UPDATE recipient_preferences "
        "SET promotional_opt_out = TRUE, promotional_opted_out_at = $1, promotional_bands_on = '{}' "
        "WHERE preference_id = $2",
        MOMENT,
        row["preference_id"],
    )
    assert status == "UPDATE 1"


@pytest.mark.parametrize("channel", OPT_OUT_CHANNELS)
async def test_an_opt_out_flag_and_its_time_go_together(
    superuser: asyncpg.Connection, world: World, channel: str
) -> None:
    flag_only = fresh_row("recipient_preferences", world)
    flag_only["promotional_bands_on"] = []
    flag_only[f"{channel}_opt_out"] = True
    with pytest.raises(asyncpg.CheckViolationError) as caught:
        await insert_row(superuser, "recipient_preferences", flag_only)
    assert caught.value.constraint_name == f"ck_recipient_{channel}_opt_out_recorded"

    time_only = fresh_row("recipient_preferences", world)
    time_only[f"{channel}_opted_out_at"] = MOMENT
    with pytest.raises(asyncpg.CheckViolationError) as caught:
        await insert_row(superuser, "recipient_preferences", time_only)
    assert caught.value.constraint_name == f"ck_recipient_{channel}_opt_out_recorded"

    both = fresh_row("recipient_preferences", world)
    both["promotional_bands_on"] = []
    both[f"{channel}_opt_out"] = True
    both[f"{channel}_opted_out_at"] = MOMENT
    await insert_row(superuser, "recipient_preferences", both)


async def test_service_and_whatsapp_opt_outs_leave_promotional_bands_alone(
    superuser: asyncpg.Connection, world: World
) -> None:
    row = fresh_row("recipient_preferences", world)
    row["service_opt_out"] = True
    row["service_opted_out_at"] = MOMENT
    row["whatsapp_opt_out"] = True
    row["whatsapp_opted_out_at"] = MOMENT
    await insert_row(superuser, "recipient_preferences", row)


async def test_consent_source_is_a_closed_set(superuser: asyncpg.Connection, world: World) -> None:
    for source in (
        "EXPLICIT_CONSENT_REGISTERED",
        "EXISTING_RELATIONSHIP",
        "RECIPIENT_REQUEST",
        "TENANT_RECORD",
    ):
        row = fresh_row("recipient_preferences", world)
        row["consent_source"] = source
        await insert_row(superuser, "recipient_preferences", row)

    invented = fresh_row("recipient_preferences", world)
    invented["consent_source"] = "SALES_TEAM_SAID_SO"
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "recipient_preferences", invented)


@pytest.mark.parametrize("source", ["INQUIRY_WRITTEN_OR_DIGITAL", "APPLICATION"])
async def test_time_limited_consent_must_state_when_it_ends(
    superuser: asyncpg.Connection, world: World, source: str
) -> None:
    missing = fresh_row("recipient_preferences", world)
    missing["consent_source"] = source
    with pytest.raises(asyncpg.CheckViolationError) as caught:
        await insert_row(superuser, "recipient_preferences", missing)
    assert caught.value.constraint_name == "ck_recipient_limited_consent_expires"

    stated = fresh_row("recipient_preferences", world)
    stated["consent_source"] = source
    stated["consent_expires_at"] = stated["consent_recorded_at"] + dt.timedelta(days=7)
    await insert_row(superuser, "recipient_preferences", stated)


async def test_expiry_cannot_precede_the_consent(superuser: asyncpg.Connection, world: World) -> None:
    row = fresh_row("recipient_preferences", world)
    row["consent_expires_at"] = row["consent_recorded_at"] - dt.timedelta(days=1)
    with pytest.raises(asyncpg.CheckViolationError) as caught:
        await insert_row(superuser, "recipient_preferences", row)
    assert caught.value.constraint_name == "ck_recipient_expiry_after_recording"


@pytest.mark.parametrize("reference", ["Kiran Kumar", "+919000011111", "called on 9 Nov"])
async def test_consent_reference_refuses_free_text(
    superuser: asyncpg.Connection, world: World, reference: str
) -> None:
    row = fresh_row("recipient_preferences", world)
    row["consent_reference"] = reference
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "recipient_preferences", row)


async def test_erased_state_clears_the_hash(superuser: asyncpg.Connection, world: World) -> None:
    kept_hash = fresh_row("recipient_preferences", world)
    kept_hash["pii_erased_at"] = MOMENT
    with pytest.raises(asyncpg.CheckViolationError) as caught:
        await insert_row(superuser, "recipient_preferences", kept_hash)
    assert caught.value.constraint_name == "ck_recipient_lookup_until_erased"

    no_hash_not_erased = fresh_row("recipient_preferences", world)
    no_hash_not_erased["phone_lookup_hash"] = None
    with pytest.raises(asyncpg.CheckViolationError) as caught:
        await insert_row(superuser, "recipient_preferences", no_hash_not_erased)
    assert caught.value.constraint_name == "ck_recipient_lookup_until_erased"

    # Erased rows hold no hash, so any number of them can coexist in one tenant.
    for _ in range(2):
        erased = fresh_row("recipient_preferences", world)
        erased["phone_lookup_hash"] = None
        erased["pii_erased_at"] = MOMENT
        await insert_row(superuser, "recipient_preferences", erased)


async def test_tenant_staff_can_record_an_opt_out_but_not_erase_or_rekey(
    superuser: asyncpg.Connection, app_connection: asyncpg.Connection, world: World
) -> None:
    row = fresh_row("recipient_preferences", world)
    await insert_row(superuser, "recipient_preferences", row)
    preference_id = row["preference_id"]

    transaction = app_connection.transaction()
    await transaction.start()
    try:
        await app_connection.execute(
            "SELECT set_config('app.current_tenant_id', $1, true)", str(world.tenant_id)
        )
        status = await app_connection.execute(
            "UPDATE recipient_preferences "
            "SET promotional_opt_out = TRUE, promotional_opted_out_at = $1, promotional_bands_on = '{}' "
            "WHERE preference_id = $2",
            MOMENT,
            preference_id,
        )
        assert status == "UPDATE 1"
        for statement in (
            "UPDATE recipient_preferences SET phone_lookup_hash = NULL WHERE preference_id = $1",
            "UPDATE recipient_preferences SET pii_erased_at = NOW() WHERE preference_id = $1",
            "DELETE FROM recipient_preferences WHERE preference_id = $1",
        ):
            savepoint = app_connection.transaction()
            await savepoint.start()
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await app_connection.execute(statement, preference_id)
            await savepoint.rollback()
    finally:
        await transaction.rollback()


async def test_the_erasure_workflow_can_clear_the_hash(
    superuser: asyncpg.Connection, platform_connection: asyncpg.Connection, world: World
) -> None:
    row = fresh_row("recipient_preferences", world)
    await insert_row(superuser, "recipient_preferences", row)
    status = await platform_connection.execute(
        "UPDATE recipient_preferences SET phone_lookup_hash = NULL, pii_erased_at = $1 WHERE preference_id = $2",
        MOMENT,
        row["preference_id"],
    )
    assert status == "UPDATE 1"
