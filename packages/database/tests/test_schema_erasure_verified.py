"""VERIFIED is reached only with its audit row, and it stays (SC-268, RT2-03, ADR-007 section 6).

``arohha_platform`` holds a column grant on ``dpdp_erasure_requests.status``, so the grant cannot
say this; ``trg_erasure_verified_guard`` does. ``mark_verified`` writes the ``DPDP_ERASURE_VERIFIED``
audit row and then moves the status, in one transaction. These tests model that with real
statements as the real login roles. The real ``mark_verified`` runs in the API gateway's erasure
proof.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import asyncpg
import pytest
from seed import World, build_world, fresh_row, insert_row

pytestmark = pytest.mark.stack

ERASURES = "dpdp_erasure_requests"
GUARD_BLOCKED = "AH004"
VERIFIED_ACTION = "DPDP_ERASURE_VERIFIED"
AUDIT_TARGET_KIND = "dpdp_erasure_request"
MOMENT = dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.UTC)


@pytest.fixture(scope="module")
async def worlds(superuser: asyncpg.Connection) -> tuple[World, World]:
    return await build_world(superuser), await build_world(superuser)


async def request_in_state(
    superuser: asyncpg.Connection, world: World, status: str, *timestamps: str
) -> uuid.UUID:
    """An erasure request in a state of the workflow, seeded as a superuser would: no trigger on INSERT."""
    row = fresh_row(ERASURES, world)
    row["status"] = status
    for column in timestamps:
        row[column] = MOMENT
    await insert_row(superuser, ERASURES, row)
    request_id: uuid.UUID = row["request_id"]
    return request_id


async def destroyed_request(superuser: asyncpg.Connection, world: World) -> uuid.UUID:
    """A request waiting to be verified: what the destruction step leaves behind."""
    return await request_in_state(
        superuser, world, "DESTROYED", "restricted_at", "destroy_at", "destroyed_at"
    )


async def request_row(superuser: asyncpg.Connection, request_id: uuid.UUID) -> dict[str, Any]:
    row = await superuser.fetchrow("SELECT * FROM dpdp_erasure_requests WHERE request_id = $1", request_id)
    assert row is not None
    return dict(row)


async def write_audit_row(
    connection: asyncpg.Connection,
    *,
    tenant_id: uuid.UUID,
    target_id: str,
    action: str = VERIFIED_ACTION,
    target_kind: str = AUDIT_TARGET_KIND,
) -> None:
    await connection.execute(
        """
        INSERT INTO audit_logs (tenant_id, actor_kind, action, target_kind, target_id, metadata)
        VALUES ($1, 'SERVICE', $2, $3, $4, '{}'::jsonb)
        """,
        tenant_id,
        action,
        target_kind,
        target_id,
    )


async def set_verified(connection: asyncpg.Connection, request_id: uuid.UUID) -> str:
    """The exact statement ``mark_verified`` runs, with the columns the CHECKs require."""
    status: str = await connection.execute(
        "UPDATE dpdp_erasure_requests SET status = 'VERIFIED', verified_at = $1 WHERE request_id = $2",
        MOMENT,
        request_id,
    )
    return status


async def test_a_direct_update_to_verified_is_refused_without_its_audit_row(
    superuser: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world, _ = worlds
    request_id = await destroyed_request(superuser, world)
    before = await request_row(superuser, request_id)

    with pytest.raises(asyncpg.PostgresError) as refused:
        await set_verified(platform_connection, request_id)

    print(f"\nno audit row, as arohha_platform: {refused.value.sqlstate} {refused.value}")
    assert refused.value.sqlstate == GUARD_BLOCKED
    assert await request_row(superuser, request_id) == before


@pytest.mark.parametrize("in_one_transaction", [True, False], ids=["same-transaction", "already-committed"])
async def test_a_direct_update_to_verified_works_with_its_audit_row(
    superuser: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
    in_one_transaction: bool,
) -> None:
    """``same-transaction`` is the ``mark_verified`` shape: the row first, then the status."""
    world, _ = worlds
    request_id = await destroyed_request(superuser, world)

    if in_one_transaction:
        async with platform_connection.transaction():
            await write_audit_row(platform_connection, tenant_id=world.tenant_id, target_id=str(request_id))
            status = await set_verified(platform_connection, request_id)
    else:
        await write_audit_row(platform_connection, tenant_id=world.tenant_id, target_id=str(request_id))
        status = await set_verified(platform_connection, request_id)

    print(f"\nwith the audit row, as arohha_platform ({in_one_transaction}): {status}")
    assert status == "UPDATE 1"
    stored = await request_row(superuser, request_id)
    assert stored["status"] == "VERIFIED"
    assert stored["verified_at"] == MOMENT


@pytest.mark.parametrize(
    "wrong_row",
    ["failed-verification", "another-request", "another-tenant", "another-target-kind"],
)
async def test_only_the_right_audit_row_counts(
    superuser: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
    wrong_row: str,
) -> None:
    world, other_world = worlds
    request_id = await destroyed_request(superuser, world)
    other_request = await destroyed_request(superuser, world)
    before = await request_row(superuser, request_id)

    # Each row names something else, so none of them is this request's verification.
    if wrong_row == "failed-verification":
        await write_audit_row(
            platform_connection,
            tenant_id=world.tenant_id,
            target_id=str(request_id),
            action="DPDP_ERASURE_VERIFICATION_FAILED",
        )
    elif wrong_row == "another-request":
        await write_audit_row(platform_connection, tenant_id=world.tenant_id, target_id=str(other_request))
    elif wrong_row == "another-tenant":
        await write_audit_row(platform_connection, tenant_id=other_world.tenant_id, target_id=str(request_id))
    else:
        await write_audit_row(
            platform_connection,
            tenant_id=world.tenant_id,
            target_id=str(request_id),
            target_kind="data_principal_key",
        )

    with pytest.raises(asyncpg.PostgresError) as refused:
        await set_verified(platform_connection, request_id)

    print(f"\n{wrong_row}: {refused.value.sqlstate}")
    assert refused.value.sqlstate == GUARD_BLOCKED
    assert await request_row(superuser, request_id) == before


@pytest.mark.parametrize(
    ("status", "timestamps"),
    [
        ("RECEIVED", ()),
        ("RESTRICTED", ("restricted_at",)),
        ("SCHEDULED", ("restricted_at", "destroy_at")),
        ("REJECTED", ()),
    ],
    ids=["RECEIVED", "RESTRICTED", "SCHEDULED", "REJECTED"],
)
async def test_a_request_that_was_not_destroyed_cannot_become_verified_even_with_the_audit_row(
    superuser: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
    status: str,
    timestamps: tuple[str, ...],
) -> None:
    """Every column the CHECKs require is supplied, so only the guard can refuse."""
    world, _ = worlds
    request_id = await request_in_state(superuser, world, status, *timestamps)
    await write_audit_row(platform_connection, tenant_id=world.tenant_id, target_id=str(request_id))

    with pytest.raises(asyncpg.PostgresError) as refused:
        await platform_connection.execute(
            """
            UPDATE dpdp_erasure_requests
            SET status = 'VERIFIED', restricted_at = $1, destroy_at = $1, destroyed_at = $1, verified_at = $1
            WHERE request_id = $2
            """,
            MOMENT,
            request_id,
        )

    print(f"\nfrom {status}: {refused.value.sqlstate}")
    assert refused.value.sqlstate == GUARD_BLOCKED


async def test_a_verified_request_stays_verified_for_every_role(
    superuser: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world, _ = worlds
    request_id = await destroyed_request(superuser, world)
    await write_audit_row(platform_connection, tenant_id=world.tenant_id, target_id=str(request_id))
    assert await set_verified(platform_connection, request_id) == "UPDATE 1"
    verified = await request_row(superuser, request_id)

    undo = "UPDATE dpdp_erasure_requests SET status = 'DESTROYED', verified_at = NULL WHERE request_id = $1"
    re_date = (
        "UPDATE dpdp_erasure_requests SET verified_at = verified_at + INTERVAL '1 day' WHERE request_id = $1"
    )
    clear = "UPDATE dpdp_erasure_requests SET verified_at = NULL WHERE request_id = $1"
    for connection, label in ((platform_connection, "arohha_platform"), (superuser, "superuser")):
        for statement in (undo, re_date, clear):
            with pytest.raises(asyncpg.PostgresError) as refused:
                await connection.execute(statement, request_id)
            print(f"\n{label}: {refused.value.sqlstate} {refused.value}")
            assert refused.value.sqlstate == GUARD_BLOCKED

    assert await request_row(superuser, request_id) == verified

    # Setting it to the value it already holds changes nothing and is not refused.
    no_change = await platform_connection.execute(
        "UPDATE dpdp_erasure_requests SET status = status, verified_at = verified_at WHERE request_id = $1",
        request_id,
    )
    assert no_change == "UPDATE 1"
    assert await request_row(superuser, request_id) == verified


async def test_the_worker_can_still_walk_the_workflow_to_verified(
    superuser: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    """The earlier steps never touch VERIFIED, so the guard must leave them alone."""
    world, _ = worlds
    request_id = await request_in_state(superuser, world, "RECEIVED")

    for sql in (
        "UPDATE dpdp_erasure_requests SET status = 'RESTRICTED', restricted_at = $1 WHERE request_id = $2",
        "UPDATE dpdp_erasure_requests SET status = 'SCHEDULED', destroy_at = $1 WHERE request_id = $2",
        "UPDATE dpdp_erasure_requests SET status = 'DESTROYED', destroyed_at = $1 WHERE request_id = $2",
    ):
        assert await platform_connection.execute(sql, MOMENT, request_id) == "UPDATE 1"

    async with platform_connection.transaction():
        await write_audit_row(platform_connection, tenant_id=world.tenant_id, target_id=str(request_id))
        assert await set_verified(platform_connection, request_id) == "UPDATE 1"

    stored = await request_row(superuser, request_id)
    assert stored["status"] == "VERIFIED"
    assert stored["destroyed_at"] == MOMENT
    assert stored["verified_at"] == MOMENT


async def test_no_runtime_role_can_insert_a_verified_request(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    owner_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    """The guard covers moves. A new row cannot start as VERIFIED because no role that runs may write one."""
    world, _ = worlds

    async def insert_verified(
        connection: asyncpg.Connection, row: dict[str, Any], *, as_tenant: bool
    ) -> None:
        async with connection.transaction():
            if as_tenant:
                await connection.execute(
                    "SELECT set_config('app.current_tenant_id', $1, true)", str(world.tenant_id)
                )
            await insert_row(connection, ERASURES, row)

    async def attempt(connection: asyncpg.Connection, *, as_tenant: bool = False) -> asyncpg.PostgresError:
        row = fresh_row(ERASURES, world)
        row.update(
            status="VERIFIED",
            restricted_at=MOMENT,
            destroy_at=MOMENT,
            destroyed_at=MOMENT,
            verified_at=MOMENT,
        )
        with pytest.raises(asyncpg.PostgresError) as refused:
            await insert_verified(connection, row, as_tenant=as_tenant)
        assert (
            await superuser.fetchval(
                "SELECT count(*) FROM dpdp_erasure_requests WHERE request_id = $1", row["request_id"]
            )
            == 0
        )
        return refused.value

    app_refusal = await attempt(app_connection, as_tenant=True)
    print(f"\narohha_app: {app_refusal.sqlstate} {app_refusal}")
    assert app_refusal.sqlstate == "42501"
    assert f"permission denied for table {ERASURES}" in str(app_refusal)

    platform_refusal = await attempt(platform_connection)
    print(f"arohha_platform: {platform_refusal.sqlstate} {platform_refusal}")
    assert platform_refusal.sqlstate == "42501"
    assert f"permission denied for table {ERASURES}" in str(platform_refusal)

    owner_refusal = await attempt(owner_connection)
    print(f"arohha_owner: {owner_refusal.sqlstate} {owner_refusal}")
    assert owner_refusal.sqlstate == "42501"
    assert "row-level security" in str(owner_refusal)
