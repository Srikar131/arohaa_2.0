"""The consent chain, per-principal keys and erasure requests (ADR-007 section 11, SC-231 to SC-233)."""

from __future__ import annotations

import datetime as dt

import asyncpg
import pytest
from seed import ZERO_SIGNATURE, World, build_world, fresh_row, hex64, insert_row, unique

pytestmark = pytest.mark.stack

KEY_GUARD_BLOCKED = "AH002"
CONSENT_PURPOSES = (
    "INBOUND_SERVICE_ENQUIRY",
    "APPOINTMENT_BOOKING",
    "APPOINTMENT_REMINDER",
    "COD_VERIFICATION",
    "DELIVERY_COORDINATION",
    "PAYMENT_REMINDER",
    "LEAD_QUALIFICATION",
    "PROMOTIONAL_OUTREACH",
    "CALLBACK_FOLLOW_UP",
    "CALL_LAB_TEST",
)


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


async def test_consent_ledger_has_the_chain_and_key_columns(superuser: asyncpg.Connection) -> None:
    columns = await columns_of(superuser, "dpdp_consent_audit_ledger")
    for required in (
        "data_principal_phone_hash",
        "data_principal_phone_encrypted",
        "data_principal_key_id",
        "chain_seq",
        "prev_signature",
        "chain_key_version",
        "consent_artifact_signature",
        "retention_expires_at",
    ):
        assert required in columns, required
    assert columns["chain_seq"]["data_type"] == "bigint"
    assert columns["chain_seq"]["is_nullable"] == "NO"
    assert columns["prev_signature"]["is_nullable"] == "NO"
    assert columns["chain_key_version"]["is_nullable"] == "NO"
    assert columns["retention_expires_at"]["column_default"] is None

    unique_chain = await superuser.fetchval(
        """
        SELECT count(*)
        FROM pg_constraint
        WHERE conrelid = 'public.dpdp_consent_audit_ledger'::regclass
          AND contype = 'u'
          AND conname = 'uq_consent_chain_seq'
        """
    )
    assert unique_chain == 1


async def test_the_first_row_of_a_chain_uses_64_zeros(superuser: asyncpg.Connection, world: World) -> None:
    # The seeded row is chain_seq 1 with 64 zeros.
    assert world.rows["dpdp_consent_audit_ledger"]["chain_seq"] == 1
    assert world.rows["dpdp_consent_audit_ledger"]["prev_signature"] == ZERO_SIGNATURE

    wrong_start = fresh_row("dpdp_consent_audit_ledger", world)
    wrong_start["chain_seq"] = 1
    wrong_start["prev_signature"] = hex64(unique())
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "dpdp_consent_audit_ledger", wrong_start)

    zeros_in_the_middle = fresh_row("dpdp_consent_audit_ledger", world)
    zeros_in_the_middle["prev_signature"] = ZERO_SIGNATURE
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "dpdp_consent_audit_ledger", zeros_in_the_middle)


async def test_a_chain_cannot_fork(superuser: asyncpg.Connection, world: World) -> None:
    first = fresh_row("dpdp_consent_audit_ledger", world)
    await insert_row(superuser, "dpdp_consent_audit_ledger", first)
    fork = fresh_row("dpdp_consent_audit_ledger", world)
    fork["chain_seq"] = first["chain_seq"]
    with pytest.raises(asyncpg.UniqueViolationError):
        await insert_row(superuser, "dpdp_consent_audit_ledger", fork)


async def test_consent_purpose_is_a_closed_set(superuser: asyncpg.Connection, world: World) -> None:
    for purpose in CONSENT_PURPOSES:
        row = fresh_row("dpdp_consent_audit_ledger", world)
        row["consent_purpose"] = purpose
        await insert_row(superuser, "dpdp_consent_audit_ledger", row)

    free_text = fresh_row("dpdp_consent_audit_ledger", world)
    free_text["consent_purpose"] = "Called Kiran Kumar about his order"
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "dpdp_consent_audit_ledger", free_text)


async def test_withheld_caller_consent_row_has_no_principal_fields(
    superuser: asyncpg.Connection, world: World
) -> None:
    row = fresh_row("dpdp_consent_audit_ledger", world)
    row["data_principal_phone_hash"] = None
    row["data_principal_phone_encrypted"] = None
    row["data_principal_key_id"] = None
    await insert_row(superuser, "dpdp_consent_audit_ledger", row)

    partial = fresh_row("dpdp_consent_audit_ledger", world)
    partial["data_principal_phone_hash"] = None
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "dpdp_consent_audit_ledger", partial)


async def test_principal_keys_have_the_lookup_and_status_columns(superuser: asyncpg.Connection) -> None:
    columns = await columns_of(superuser, "data_principal_keys")
    for required in (
        "data_principal_key_id",
        "tenant_id",
        "phone_lookup_hash",
        "wrapped_key",
        "status",
        "last_processing_at",
        "destroyed_at",
    ):
        assert required in columns, required
    assert columns["phone_lookup_hash"]["is_nullable"] == "YES"
    assert columns["wrapped_key"]["is_nullable"] == "YES"


async def test_consent_key_reference_is_a_foreign_key(superuser: asyncpg.Connection) -> None:
    references = await superuser.fetchval(
        """
        SELECT count(*)
        FROM pg_constraint
        WHERE conrelid = 'public.dpdp_consent_audit_ledger'::regclass
          AND confrelid = 'public.data_principal_keys'::regclass
          AND contype = 'f'
        """
    )
    assert references == 1


async def test_lookup_uniqueness_applies_to_active_principals_and_ignores_null(
    superuser: asyncpg.Connection, world: World
) -> None:
    active = fresh_row("data_principal_keys", world)
    await insert_row(superuser, "data_principal_keys", active)

    duplicate = fresh_row("data_principal_keys", world)
    duplicate["phone_lookup_hash"] = active["phone_lookup_hash"]
    with pytest.raises(asyncpg.UniqueViolationError):
        await insert_row(superuser, "data_principal_keys", duplicate)

    # A key restricted by a pending erasure keeps its hash, and the number can get a new key.
    await superuser.execute(
        "UPDATE data_principal_keys SET status = 'RESTRICTED' WHERE data_principal_key_id = $1",
        active["data_principal_key_id"],
    )
    await insert_row(superuser, "data_principal_keys", duplicate)

    # Destroyed keys hold NULL, and any number of those coexist.
    for key in (active, duplicate):
        await superuser.execute(
            """
            UPDATE data_principal_keys
            SET wrapped_key = NULL, phone_lookup_hash = NULL, status = 'DESTROYED', destroyed_at = NOW()
            WHERE data_principal_key_id = $1
            """,
            key["data_principal_key_id"],
        )
    destroyed = await superuser.fetchval(
        "SELECT count(*) FROM data_principal_keys WHERE tenant_id = $1 AND phone_lookup_hash IS NULL",
        world.tenant_id,
    )
    assert destroyed >= 2


async def test_destruction_is_all_or_nothing(superuser: asyncpg.Connection, world: World) -> None:
    key = fresh_row("data_principal_keys", world)
    await insert_row(superuser, "data_principal_keys", key)
    key_id = key["data_principal_key_id"]
    for statement in (
        "UPDATE data_principal_keys SET wrapped_key = NULL WHERE data_principal_key_id = $1",
        "UPDATE data_principal_keys SET phone_lookup_hash = NULL WHERE data_principal_key_id = $1",
        "UPDATE data_principal_keys SET status = 'DESTROYED' WHERE data_principal_key_id = $1",
        "UPDATE data_principal_keys SET destroyed_at = NOW() WHERE data_principal_key_id = $1",
    ):
        with pytest.raises(asyncpg.CheckViolationError):
            await superuser.execute(statement, key_id)


async def test_principal_key_destruction_is_one_way(
    superuser: asyncpg.Connection, platform_connection: asyncpg.Connection, world: World
) -> None:
    key = fresh_row("data_principal_keys", world)
    await insert_row(superuser, "data_principal_keys", key)
    key_id = key["data_principal_key_id"]

    await platform_connection.execute(
        """
        UPDATE data_principal_keys
        SET wrapped_key = NULL, phone_lookup_hash = NULL, status = 'DESTROYED',
            destroyed_at = NOW(), destroyed_reason = 'ERASURE_REQUEST'
        WHERE data_principal_key_id = $1
        """,
        key_id,
    )
    # Bringing a destroyed key back is impossible, even for the superuser.
    for statement in (
        "UPDATE data_principal_keys SET wrapped_key = 'new', status = 'ACTIVE', destroyed_at = NULL, "
        "phone_lookup_hash = repeat('a', 64) WHERE data_principal_key_id = $1",
        "UPDATE data_principal_keys SET destroyed_reason = 'CHANGED' WHERE data_principal_key_id = $1",
        "UPDATE data_principal_keys SET last_processing_at = NOW() WHERE data_principal_key_id = $1",
    ):
        with pytest.raises(asyncpg.PostgresError) as caught:
            await superuser.execute(statement, key_id)
        assert caught.value.sqlstate == KEY_GUARD_BLOCKED


async def test_a_live_key_cannot_be_swapped_for_different_material(
    superuser: asyncpg.Connection, world: World
) -> None:
    key = fresh_row("data_principal_keys", world)
    await insert_row(superuser, "data_principal_keys", key)
    key_id = key["data_principal_key_id"]
    for statement in (
        "UPDATE data_principal_keys SET wrapped_key = 'different' WHERE data_principal_key_id = $1",
        "UPDATE data_principal_keys SET phone_lookup_hash = repeat('b', 64) WHERE data_principal_key_id = $1",
        "UPDATE data_principal_keys SET kms_key_ref = 'other' WHERE data_principal_key_id = $1",
    ):
        with pytest.raises(asyncpg.PostgresError) as caught:
            await superuser.execute(statement, key_id)
        assert caught.value.sqlstate == KEY_GUARD_BLOCKED


async def test_a_restriction_can_be_lifted_and_processing_time_can_move(
    superuser: asyncpg.Connection, world: World
) -> None:
    key = fresh_row("data_principal_keys", world)
    await insert_row(superuser, "data_principal_keys", key)
    key_id = key["data_principal_key_id"]
    for statement in (
        "UPDATE data_principal_keys SET status = 'RESTRICTED' WHERE data_principal_key_id = $1",
        "UPDATE data_principal_keys SET status = 'ACTIVE' WHERE data_principal_key_id = $1",
        "UPDATE data_principal_keys SET last_processing_at = NOW() WHERE data_principal_key_id = $1",
    ):
        assert await superuser.execute(statement, key_id) == "UPDATE 1"


async def test_the_app_can_record_processing_but_not_destroy_keys(
    superuser: asyncpg.Connection, app_connection: asyncpg.Connection, world: World
) -> None:
    key = fresh_row("data_principal_keys", world)
    await insert_row(superuser, "data_principal_keys", key)
    transaction = app_connection.transaction()
    await transaction.start()
    try:
        await app_connection.execute(
            "SELECT set_config('app.current_tenant_id', $1, true)", str(world.tenant_id)
        )
        status = await app_connection.execute(
            "UPDATE data_principal_keys SET last_processing_at = NOW() WHERE data_principal_key_id = $1",
            key["data_principal_key_id"],
        )
        assert status == "UPDATE 1"
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await app_connection.execute(
                "UPDATE data_principal_keys SET wrapped_key = NULL WHERE data_principal_key_id = $1",
                key["data_principal_key_id"],
            )
    finally:
        await transaction.rollback()


async def test_erasure_requests_refer_to_the_principal_never_the_number(
    superuser: asyncpg.Connection,
) -> None:
    columns = await columns_of(superuser, "dpdp_erasure_requests")
    for required in (
        "data_principal_key_id",
        "status",
        "requested_at",
        "restricted_at",
        "destroy_at",
        "destroyed_at",
        "verified_at",
        "legal_hold_citation",
    ):
        assert required in columns, required
    assert columns["data_principal_key_id"]["is_nullable"] == "NO"
    assert [name for name in columns if "phone" in name or "e164" in name] == []


@pytest.mark.parametrize(
    ("status", "set_columns", "valid"),
    [
        ("RECEIVED", (), True),
        ("RESTRICTED", (), False),
        ("RESTRICTED", ("restricted_at",), True),
        ("SCHEDULED", ("restricted_at",), False),
        ("SCHEDULED", ("restricted_at", "destroy_at"), True),
        ("DESTROYED", ("restricted_at", "destroy_at"), False),
        ("DESTROYED", ("restricted_at", "destroy_at", "destroyed_at"), True),
        ("VERIFIED", ("restricted_at", "destroy_at", "destroyed_at"), False),
        ("VERIFIED", ("restricted_at", "destroy_at", "destroyed_at", "verified_at"), True),
        ("REJECTED", (), True),
    ],
)
async def test_erasure_status_needs_its_timestamps(
    superuser: asyncpg.Connection, world: World, status: str, set_columns: tuple[str, ...], valid: bool
) -> None:
    row = fresh_row("dpdp_erasure_requests", world)
    row["status"] = status
    if valid:
        await insert_row_with_timestamps(superuser, row, set_columns)
    else:
        with pytest.raises(asyncpg.CheckViolationError):
            await insert_row_with_timestamps(superuser, row, set_columns)


async def insert_row_with_timestamps(
    superuser: asyncpg.Connection, row: dict[str, object], set_columns: tuple[str, ...]
) -> None:
    moment = dt.datetime(2026, 11, 8, 12, 0, tzinfo=dt.UTC)
    for column in set_columns:
        row[column] = moment
    await insert_row(superuser, "dpdp_erasure_requests", row)


async def test_needs_you_caller_phone_is_nullable_for_withheld_or_erased_callers(
    superuser: asyncpg.Connection, world: World
) -> None:
    columns = await columns_of(superuser, "needs_you_escalations")
    assert columns["caller_phone"]["is_nullable"] == "YES"
    row = fresh_row("needs_you_escalations", world)
    row["caller_phone"] = None
    await insert_row(superuser, "needs_you_escalations", row)


async def test_erased_escalation_must_clear_the_personal_columns(
    superuser: asyncpg.Connection, world: World
) -> None:
    row = fresh_row("needs_you_escalations", world)
    await insert_row(superuser, "needs_you_escalations", row)
    with pytest.raises(asyncpg.CheckViolationError):
        await superuser.execute(
            "UPDATE needs_you_escalations SET pii_erased_at = NOW() WHERE escalation_id = $1",
            row["escalation_id"],
        )
    status = await superuser.execute(
        """
        UPDATE needs_you_escalations
        SET caller_phone = NULL, unverified_question_transcript = NULL, unverified_question_summary = NULL,
            pii_erased_at = NOW()
        WHERE escalation_id = $1
        """,
        row["escalation_id"],
    )
    assert status == "UPDATE 1"


async def test_superadmin_qa_is_a_staff_role(superuser: asyncpg.Connection, world: World) -> None:
    staff_number = unique()
    await superuser.execute(
        """
        INSERT INTO users_rbac (phone_e164, full_name, role)
        VALUES ($1, 'Synthetic QA Reviewer', 'SUPERADMIN_QA')
        """,
        f"+9191{staff_number:08d}",
    )
    # A staff role never belongs to a tenant.
    with pytest.raises(asyncpg.CheckViolationError):
        await superuser.execute(
            """
            INSERT INTO users_rbac (tenant_id, phone_e164, full_name, role)
            VALUES ($1, $2, 'Synthetic', 'SUPERADMIN_QA')
            """,
            world.tenant_id,
            f"+9192{unique():08d}",
        )
