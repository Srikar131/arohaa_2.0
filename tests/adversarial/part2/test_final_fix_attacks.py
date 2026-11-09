"""Final Red-Team pass on Phase 0 (P0-R3): attacks on the billing and database fixes.

Real PostgreSQL 16 and the real Redis Cluster, through the Part 2 fixtures. Each test names the
requirement it comes from. A failing test here is a real finding in
``engineering/red-team/P0-final-report.md``, under the ID in its comment, and is not marked as an
expected failure. Tests labelled characterisation record a limit a ruling accepts, so it stays visible.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable

import asyncpg
import pytest
from billing.journal import open_call_reservations_paise, settle_direct
from billing.rebuild import rebuild_wallet
from billing.relay import deliver_wallet_credit
from billing.scripts import BillingScripts
from part2_support import (
    PULSE_PAISE,
    Tracked,
    create_tenant,
    drop_tenant_redis_state,
    insert_call,
    reserve,
    wallet_int,
)
from redis.asyncio.cluster import RedisCluster
from test_billing_attacks import ledger_of, load_wallet_from_ledger, topup
from test_erasure_attacks import FLOOR_MARGIN, Harness, harness, new_world, now_utc, plant_person

__all__ = ["harness"]  # pytest finds the fixture through this module's namespace.

pytestmark = [pytest.mark.stack, pytest.mark.asyncio(loop_scope="session")]

ENDED_AT = dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.UTC)


# ---------------------------------------------------------------------------------------------
# RT3-10. Rebuild, SC-266 ("the guarantee then holds at any persistence lag... No overdraft is
# accepted"), SC-025, Doc 13:67.
# ---------------------------------------------------------------------------------------------


async def test_rt3_10_the_rebuild_holds_back_a_finished_unsettled_call_with_no_persisted_pulses(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
) -> None:
    """The open-call predicate needs RINGING, IN_PROGRESS or a persisted count above zero.

    A short call whose worker wrote the final status but never got a reserved_pulses write through
    matches none of them. Its pulses are invisible to the rebuild, at any start time, which is the
    persistence-lag case SC-266 says the rule covers.
    """
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    event = await topup(platform_pool, tenant, 900)
    assert event is not None
    tracked.credit_events.add(str(event))
    async with platform_pool.acquire() as conn:
        await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event)

    call_a = await insert_call(superuser, tenant)
    tracked.call_ids.add(str(call_a))
    # On schedule: 56 seconds old, so three pulses are possible.
    await superuser.execute(
        "UPDATE call_sessions SET started_at = NOW() - INTERVAL '56 seconds' WHERE call_id = $1", call_a
    )
    for pulse in (1, 2, 3):
        assert (await reserve(scripts, tenant.key, str(call_a), pulse)).code == "PULSE_RESERVED_OK"
    # The call ended. The status write landed; no reserved_pulses write ever did.
    await superuser.execute(
        "UPDATE call_sessions SET call_status = 'COMPLETED_RESOLVED', ended_at = NOW() WHERE call_id = $1",
        call_a,
    )

    await drop_tenant_redis_state(cluster, tracked)
    async with platform_pool.acquire() as conn:
        result = await rebuild_wallet(cluster, scripts, conn, tenant.tenant_id)
    rebuilt = await wallet_int(cluster, tenant.key)
    print(
        f"\nfinished unsettled call, 3 pulses reserved, 0 persisted: held back "
        f"{result.open_reservations_paise}, rebuilt {rebuilt}, true spendable 0"
    )

    call_b = await insert_call(superuser, tenant)
    tracked.call_ids.add(str(call_b))
    outcome = await reserve(scripts, tenant.key, str(call_b), 1)
    print(f"a new call after the rebuild: {outcome}")
    if outcome.code == "PULSE_RESERVED_OK":
        async with platform_pool.acquire() as conn:
            await settle_direct(
                conn,
                tenant_id=tenant.tenant_id,
                call_id=call_a,
                billing_mode="PREPAID_WALLET",
                pulse_cost_paise=PULSE_PAISE,
                reserved_pulses=3,
                answered_seconds=90,
                ended_at=ENDED_AT,
            )
            await settle_direct(
                conn,
                tenant_id=tenant.tenant_id,
                call_id=call_b,
                billing_mode="PREPAID_WALLET",
                pulse_cost_paise=PULSE_PAISE,
                reserved_pulses=1,
                answered_seconds=30,
                ended_at=ENDED_AT,
            )
        ledger = await ledger_of(platform_pool, tenant)
        print(f"ledger after both calls: {ledger}")
        assert ledger >= 0, f"a prepaid wallet went to {ledger} paise (Doc 13:67, SC-266)"
    assert rebuilt <= 0, f"rebuilt {rebuilt} exceeds true spendable 0 (SC-266, SC-025)"


# ---------------------------------------------------------------------------------------------
# RT3-11. FR-01 ("exactly 300 paise per 30-second pulse"), SC-267, SC-270. RT2-02 was fixed on
# billing_accounts only. The copy on the call row is what the reconciler bills from and the rebuild
# holds back, and the runtime role can write it.
# ---------------------------------------------------------------------------------------------


async def test_rt3_11_the_runtime_role_cannot_change_the_pulse_cost_of_a_prepaid_call(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
) -> None:
    tenant = await create_tenant(superuser)
    call = await insert_call(superuser, tenant, reserved_pulses=3)

    outcome = "refused"
    async with app_connection.transaction():
        await app_connection.execute(
            "SELECT set_config('app.current_tenant_id', $1, true)", str(tenant.tenant_id)
        )
        try:
            status = await app_connection.execute(
                "UPDATE call_sessions SET pulse_cost_paise = 1 WHERE call_id = $1", call
            )
            outcome = f"accepted ({status})"
        except asyncpg.PostgresError as error:
            outcome = f"refused: {error.__class__.__name__}"
    stored = await superuser.fetchval("SELECT pulse_cost_paise FROM call_sessions WHERE call_id = $1", call)
    held_back = await open_call_reservations_paise(superuser, tenant.tenant_id, PULSE_PAISE)
    print(
        f"\narohha_app set a prepaid call's pulse_cost_paise to 1: {outcome}; stored {stored}; "
        f"rebuild now holds back {held_back} paise for 3 pulses plus one"
    )
    assert stored == PULSE_PAISE, (
        "the runtime role changed the per-pulse price of a prepaid call away from 300 paise (FR-01)"
    )


# ---------------------------------------------------------------------------------------------
# SC-268 and SC-278, attacked directly.
# ---------------------------------------------------------------------------------------------


async def _destroyed_request(h: Harness) -> tuple[uuid.UUID, uuid.UUID]:
    at = now_utc()
    tenant = await new_world(h)
    person = await plant_person(
        h, tenant, number="+919100007777", name="Final Person", marker="ZZFINAL", at=at
    )
    request_id = await h.store.request_erasure(
        h.app,
        tenant.tenant_id,
        person.principal.data_principal_key_id,
        request_source="DATA_PRINCIPAL",
        requested_at=at,
    )
    destroy_at = await h.store.schedule_erasure(h.platform, tenant.tenant_id, request_id, now=at)
    await h.store.destroy_principal(
        h.platform,
        tenant.tenant_id,
        request_id,
        now=destroy_at + FLOOR_MARGIN,
        delete_object=h.objects.delete_object,
    )
    return tenant.tenant_id, request_id


async def _platform_update_status(
    h: Harness, tenant_id: uuid.UUID, request_id: uuid.UUID, **columns: object
) -> str:
    assignments = ", ".join(f"{name} = ${i + 3}" for i, name in enumerate(columns))
    try:
        async with h.platform.transaction():
            await h.platform.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
            await h.platform.execute(
                f"UPDATE dpdp_erasure_requests SET {assignments} WHERE request_id = $1 AND tenant_id = $2",  # noqa: S608
                request_id,
                tenant_id,
                *columns.values(),
            )
    except asyncpg.PostgresError as error:
        return f"refused: {error.sqlstate}"
    return "accepted"


async def test_verified_cannot_be_written_without_its_audit_row(harness: Harness) -> None:
    """SC-278: the database refuses a move to VERIFIED with no DPDP_ERASURE_VERIFIED audit row."""
    h = harness
    tenant_id, request_id = await _destroyed_request(h)
    outcome = await _platform_update_status(
        h, tenant_id, request_id, status="VERIFIED", verified_at=dt.datetime.now(dt.UTC)
    )
    print(f"\nplatform writes VERIFIED directly, no audit row: {outcome}")
    assert outcome == "refused: AH004"


async def test_a_verified_request_cannot_be_moved_back_or_redated(harness: Harness) -> None:
    """SC-268: a VERIFIED request stays VERIFIED."""
    h = harness
    tenant_id, request_id = await _destroyed_request(h)
    verification = await h.store.mark_verified(h.platform, tenant_id, request_id, now=now_utc())
    assert verification.request_id == request_id
    backwards = await _platform_update_status(
        h,
        tenant_id,
        request_id,
        status="DESTROYED",
        verified_at=None,
    )
    redated = await _platform_update_status(
        h, tenant_id, request_id, verified_at=dt.datetime(2020, 1, 1, tzinfo=dt.UTC)
    )
    print(f"\nback to DESTROYED: {backwards}; verified_at redated: {redated}")
    assert backwards == "refused: AH004"
    assert redated == "refused: AH004"


async def test_characterisation_the_platform_role_can_write_the_audit_row_the_guard_looks_for(
    harness: Harness,
) -> None:
    """Characterisation. SC-278 as written is met, and this is its limit.

    The trigger looks for an audit row and does not ask who wrote it or whether the step 6 checks
    ran. ``arohha_platform`` can add audit rows, so a compromised or mistaken worker can write the
    row and then VERIFIED, with the checks never run. SC-278 stops the one-statement write it names.
    If the founder wants more, the checks have to run inside the database or under a separate role.
    """
    h = harness
    tenant_id, request_id = await _destroyed_request(h)
    async with h.platform.transaction():
        await h.platform.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
        await h.platform.execute(
            """
            INSERT INTO audit_logs (tenant_id, actor_kind, action, target_kind, target_id, metadata)
            VALUES ($1, 'SERVICE', 'DPDP_ERASURE_VERIFIED', 'dpdp_erasure_request', $2, '{}'::jsonb)
            """,
            tenant_id,
            str(request_id),
        )
    outcome = await _platform_update_status(
        h, tenant_id, request_id, status="VERIFIED", verified_at=dt.datetime.now(dt.UTC)
    )
    print(f"\nplatform adds the audit row, then writes VERIFIED with no checks run: {outcome}")
    assert outcome == "accepted"


# ---------------------------------------------------------------------------------------------
# SC-269: a restricted person is readable only through the compliance role.
# ---------------------------------------------------------------------------------------------


async def test_characterisation_a_restricted_persons_plain_number_stays_readable_by_the_runtime_role(
    harness: Harness,
) -> None:
    """SPEC GAP, recorded in the report. SC-269 says "readable only through the compliance role".

    ADR-007 section 6 step 2 limits only decryption, and the plain columns are cleared at destruction.
    Between restriction and destruction the number is one SELECT away for the runtime role. The
    wording of the ruling is wider than the design, and someone has to say which one stands.
    """
    h = harness
    at = now_utc()
    tenant = await new_world(h)
    person = await plant_person(
        h, tenant, number="+919100006666", name="Plain Person", marker="ZZPLAIN", at=at
    )
    request_id = await h.store.request_erasure(
        h.app,
        tenant.tenant_id,
        person.principal.data_principal_key_id,
        request_source="DATA_PRINCIPAL",
        requested_at=at,
    )
    await h.store.schedule_erasure(h.platform, tenant.tenant_id, request_id, now=at)

    async with h.app.transaction():
        await h.app.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant.tenant_id))
        numbers = await h.app.fetch(
            "SELECT caller_e164 FROM call_sessions WHERE caller_e164 = $1", person.number
        )
    print(f"\nrestricted person: rows the runtime role can read with the plain number: {len(numbers)}")
    assert len(numbers) == 3


@pytest.mark.parametrize(
    "reason",
    [
        "",
        "         ",
        "short",
        "call 9848012345 please",
        "nine eight four eight zero one two three four five",
    ],
    ids=["empty", "spaces", "under_ten_chars", "digits", "number_words"],
)
async def test_a_restricted_read_needs_a_usable_reason(harness: Harness, reason: str) -> None:
    """SC-269, SC-271: a reason, at least ten characters, and no phone number in it."""
    from compliance.consent_store import RestrictedReadReasonError

    h = harness
    at = now_utc()
    tenant = await new_world(h)
    person = await plant_person(
        h, tenant, number="+919100005555", name="Reason Person", marker="ZZREASON", at=at
    )
    request_id = await h.store.request_erasure(
        h.app,
        tenant.tenant_id,
        person.principal.data_principal_key_id,
        request_source="DATA_PRINCIPAL",
        requested_at=at,
    )
    await h.store.schedule_erasure(h.platform, tenant.tenant_id, request_id, now=at)
    consent_id = await h.superuser.fetchval(
        "SELECT consent_id FROM dpdp_consent_audit_ledger WHERE tenant_id = $1 LIMIT 1", tenant.tenant_id
    )
    with pytest.raises(RestrictedReadReasonError):
        await h.store.read_restricted_phone(h.platform, tenant.tenant_id, consent_id, reason=reason)
