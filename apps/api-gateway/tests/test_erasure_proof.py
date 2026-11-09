"""The real-database proof of ADR-007 (briefs P0-B5 and P0-B5-F1).

Runs against real PostgreSQL 16 from the local data stack: `corepack pnpm stack:up data`. From this
directory, with the credentials file of the main checkout when running in a worktree:

    AROHHA_STACK_ENV_FILE=<main checkout>/infra/docker/.env.local-stack \
    uv run --frozen --with cryptography pytest -m stack tests/test_erasure_proof.py -v -s

Consent rows are written by the real runtime role and erasure runs as the real platform role, each
with its real password, so the migration's grants, checks and triggers are what is being exercised.
The key service and object storage are the local stand-ins (MOCK_PROVIDER_NOT_FOR_PROD), and all
data is synthetic.

Two proofs matter most. ``test_erasing_one_principal_destroys_their_key_and_the_chain_still_verifies``
shows what ADR-007 promises about the key and the chain. ``test_a_callers_erasure_reaches_every_wiped_table``
shows, table by table, that one person's rows are erased and everyone else's are untouched, including
the same number in another tenant and a later caller on the same number.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import re
import sys
import uuid
from collections.abc import AsyncIterator, Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import asyncpg
import pytest
import pytest_asyncio
from compliance.consent_ledger import (
    PhoneDecryptionError,
    PrincipalKeyDestroyedError,
    decrypt_phone,
    derive_principal_keys,
    phone_lookup_hash,
    phone_token,
    tenant_chain_key,
    tenant_lookup_key,
    verify_chain,
)
from compliance.consent_store import (
    ERASURE_EXCLUDED_TABLES,
    ERASURE_FLOOR,
    ERASURE_WIPED_TABLES,
    ComplianceRoleRequiredError,
    ConsentStore,
    ErasureCallInProgressError,
    ErasureNotDueError,
    ErasureOnLegalHoldError,
    ErasureRequestError,
    ErasureRetryError,
    ErasureVerification,
    ErasureVerificationError,
    Principal,
    PrincipalRestrictedError,
    RestrictedReadReasonError,
    tenant_scope,
)
from compliance.masked_summary import mask_caller_number
from mocks.key_management import LocalKmsMock
from mocks.object_storage import LocalObjectStorageMock

from arohha_contracts.providers import ProviderRejectedError, PutObjectRequest

REPO_ROOT = Path(__file__).resolve().parents[3]
DATABASE_TESTS = REPO_ROOT / "packages" / "database" / "tests"
MIGRATION_FILE = REPO_ROOT / "packages" / "database" / "migrations" / "001_init_arohha_schema.sql"
ADR_FILE = REPO_ROOT / "engineering" / "decisions" / "ADR-007-erasure-and-consent.md"
if str(DATABASE_TESTS) not in sys.path:
    sys.path.insert(0, str(DATABASE_TESTS))

import seed  # type: ignore[import-not-found]  # noqa: E402
import stack_access  # type: ignore[import-not-found]  # noqa: E402

pytestmark = pytest.mark.stack

pytest.importorskip("cryptography")

SHARED_NUMBER = "+919000000111"
OTHER_NUMBER = "+919000000222"
RECORDING_BUCKET = "arohha-test-call-vault"
UPLOAD_BUCKET = "arohha-test-uploads"
SYNTHETIC_KMS_KEY = "arn:aws:kms:ap-south-1:000000000000:key/recordings"
INSUFFICIENT_PRIVILEGE = "42501"
# The primary key of every table a caller's erasure wipes, for the per-table proof below. A table
# added to ERASURE_WIPED_TABLES without a row here makes the proof fail, not pass silently.
WIPED_TABLE_KEYS: dict[str, str] = {
    "call_sessions": "call_id",
    "needs_you_escalations": "escalation_id",
    "campaign_leads": "lead_id",
    "whatsapp_messages": "message_id",
    "outbox_events": "event_id",
    "mcp_tool_invocations": "invocation_id",
    "prosody_finetune_dataset": "sample_id",
    "recipient_preferences": "preference_id",
    "uploads": "upload_id",
}


@dataclass
class Proof:
    name: str
    superuser: asyncpg.Connection
    app: asyncpg.Connection
    platform: asyncpg.Connection
    store: ConsentStore
    kms: LocalKmsMock
    objects: LocalObjectStorageMock
    tenant_a: seed.World
    tenant_b: seed.World
    lookup_master: bytes
    chain_master: bytes


@dataclass
class Person:
    """Everything one person's erasure must reach, or must leave alone."""

    number: str
    principal: Principal
    rows: dict[str, list[uuid.UUID]] = field(default_factory=dict)
    objects: list[tuple[str, str]] = field(default_factory=list)

    def add(self, table: str, key: uuid.UUID) -> None:
        self.rows.setdefault(table, []).append(key)


async def _new_world(superuser: asyncpg.Connection) -> seed.World:
    world = seed.World(tenant_id=uuid.uuid4())
    number = seed.unique()
    for table in ("tenants", "users_rbac", "tenant_fact_graphs", "campaigns", "enterprise_mcp_tools"):
        row = seed.TABLES[table].build(world, number)
        await seed.insert_row(superuser, table, row)
        world.rows[table] = row
    return world


@pytest_asyncio.fixture
async def proof() -> AsyncIterator[Proof]:
    credentials = stack_access.read_stack_credentials()
    name = f"arohha_proof_{uuid.uuid4().hex}"
    admin = await stack_access.connect_as(credentials, "postgres", "postgres")
    try:
        await admin.execute(f'CREATE DATABASE "{name}" OWNER arohha_owner')
        await admin.execute(f'REVOKE ALL ON DATABASE "{name}" FROM PUBLIC')
        await admin.execute(
            f'GRANT CONNECT ON DATABASE "{name}" TO arohha_owner, arohha_app, arohha_platform'
        )
    finally:
        await admin.close()
    owner = await stack_access.connect_as(credentials, "arohha_owner", name)
    try:
        await owner.execute(MIGRATION_FILE.read_text(encoding="utf-8"))
    finally:
        await owner.close()

    superuser = await stack_access.connect_as(credentials, "postgres", name)
    app = await stack_access.connect_as(credentials, "arohha_app", name)
    platform = await stack_access.connect_as(credentials, "arohha_platform", name)
    try:
        await seed.ensure_global_rows(superuser)
        kms = LocalKmsMock()
        kms_key_id = kms.create_key()
        lookup_master = b"L" * 32
        chain_master = b"C" * 32
        store = ConsentStore(kms, kms_key_id, lookup_master=lookup_master, chain_master=chain_master)
        yield Proof(
            name=name,
            superuser=superuser,
            app=app,
            platform=platform,
            store=store,
            kms=kms,
            objects=LocalObjectStorageMock(),
            tenant_a=await _new_world(superuser),
            tenant_b=await _new_world(superuser),
            lookup_master=lookup_master,
            chain_master=chain_master,
        )
    finally:
        await app.close()
        await platform.close()
        await superuser.close()
        admin = await stack_access.connect_as(credentials, "postgres", "postgres")
        try:
            await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        finally:
            await admin.close()


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


async def _one_row(connection: asyncpg.Connection, sql: str, *args: object) -> asyncpg.Record:
    """A query that must return exactly one row, as the test's own setup guarantees."""
    record = await connection.fetchrow(sql, *args)
    assert record is not None, "expected one row"
    return record


def _recording_key(world: seed.World, call_id: uuid.UUID) -> str:
    return f"recordings/{world.tenant_id}/{call_id}/caller.wav"


async def _store_object(proof: Proof, bucket: str, key: str) -> None:
    await proof.objects.put_object(
        PutObjectRequest(bucket=bucket, key=key, body=b"synthetic-object", kms_key_id=SYNTHETIC_KMS_KEY)
    )


async def _object_exists(proof: Proof, bucket: str, key: str) -> bool:
    try:
        await proof.objects.head_object(bucket, key)
    except ProviderRejectedError:
        return False
    return True


async def _seed_call(
    proof: Proof,
    world: seed.World,
    caller: str | None,
    *,
    recording: bool = True,
    status: str = "COMPLETED_RESOLVED",
    started_at: dt.datetime | None = None,
) -> dict[str, Any]:
    """One call in the tenant's world, with a recording in the object store when asked.

    A finished call by default, which is what an erasure reaches. The scenarios for a call in
    progress pass ``status="IN_PROGRESS"`` or ``status="RINGING"`` (SC-269).
    """
    row: dict[str, Any] = seed.TABLES["call_sessions"].build(world, seed.unique())
    row["caller_e164"] = caller
    row["call_status"] = status
    if started_at is not None:
        row["started_at"] = started_at
    if recording:
        key = _recording_key(world, row["call_id"])
        row["recording_s3_uri"] = f"s3://{RECORDING_BUCKET}/{key}"
        await _store_object(proof, RECORDING_BUCKET, key)
    await seed.insert_row(proof.superuser, "call_sessions", row)
    world.rows["call_sessions"] = row
    return row


@dataclass
class _CallChildren:
    """What ``_seed_call_children`` created: primary keys per table and audio-slice object keys."""

    rows: dict[str, list[uuid.UUID]] = field(default_factory=dict)
    slice_keys: list[str] = field(default_factory=list)


async def _seed_call_children(
    proof: Proof, world: seed.World, call: dict[str, Any], caller: str
) -> _CallChildren:
    """Personal data about the call in the other mutable tables (ADR-007 section 5)."""
    number = seed.unique()
    children = _CallChildren()

    escalation = seed.TABLES["needs_you_escalations"].build(world, number)
    escalation.update(call_id=call["call_id"], caller_phone=caller)
    await seed.insert_row(proof.superuser, "needs_you_escalations", escalation)
    children.rows["needs_you_escalations"] = [escalation["escalation_id"]]

    message = seed.TABLES["whatsapp_messages"].build(world, number)
    message.update(call_id=call["call_id"])
    await seed.insert_row(proof.superuser, "whatsapp_messages", message)
    children.rows["whatsapp_messages"] = [message["message_id"]]

    event = seed.TABLES["outbox_events"].build(world, number)
    event["payload"] = seed.json_text(
        {"data": {"call_id": f"call_{call['call_id'].hex}", "transcript": [{"text": "synthetic"}]}}
    )
    await seed.insert_row(proof.superuser, "outbox_events", event)
    children.rows["outbox_events"] = [event["event_id"]]

    invocation = seed.TABLES["mcp_tool_invocations"].build(world, number)
    invocation.update(
        call_id=call["call_id"],
        request_redacted=seed.json_text({"booking_reference": "SYNTHETIC-REF"}),
        response_mapped=seed.json_text({"available_slots": ["10:30"]}),
    )
    await seed.insert_row(proof.superuser, "mcp_tool_invocations", invocation)
    children.rows["mcp_tool_invocations"] = [invocation["invocation_id"]]

    sample = seed.TABLES["prosody_finetune_dataset"].build(world, number)
    slice_key = f"slices/{world.tenant_id}/{call['call_id']}/{number}.wav"
    await _store_object(proof, RECORDING_BUCKET, slice_key)
    sample.update(
        source_call_id=call["call_id"],
        audio_slice_s3_uri=f"s3://{RECORDING_BUCKET}/{slice_key}",
    )
    await seed.insert_row(proof.superuser, "prosody_finetune_dataset", sample)
    children.rows["prosody_finetune_dataset"] = [sample["sample_id"]]
    children.slice_keys.append(slice_key)

    # A number appears once per campaign (UNIQUE), so the lead belongs to this number's first call.
    if caller not in world.rows.setdefault("leads_created", {}):
        world.rows["leads_created"][caller] = True
        lead = seed.TABLES["campaign_leads"].build(world, number)
        lead.update(call_id=call["call_id"], phone_e164=caller)
        await seed.insert_row(proof.superuser, "campaign_leads", lead)
        children.rows["campaign_leads"] = [lead["lead_id"]]
    return children


async def _append(
    proof: Proof,
    world: seed.World,
    principal: Principal | None,
    number: str | None,
    *,
    at: dt.datetime,
    person: Person | None = None,
    status: str = "COMPLETED_RESOLVED",
) -> dict[str, Any]:
    call = await _seed_call(proof, world, number, status=status)
    children = _CallChildren()
    if number is not None:
        children = await _seed_call_children(proof, world, call, number)
    row = await proof.store.append_consent(
        proof.app,
        world.tenant_id,
        principal=principal,
        e164=number,
        call_id=call["call_id"],
        direction="INBOUND",
        trai_series_used="INBOUND_DEDICATED_DID",
        ai_disclosure_played=True,
        disclosure_timestamp_ms=2480,
        consent_purpose="INBOUND_SERVICE_ENQUIRY",
        retention_expires_at=at + ERASURE_FLOOR,
        created_at=at,
    )
    if person is not None:
        person.add("call_sessions", call["call_id"])
        person.objects.append((RECORDING_BUCKET, _recording_key(world, call["call_id"])))
        person.objects.extend((RECORDING_BUCKET, key) for key in children.slice_keys)
        for table, keys in children.rows.items():
            for key in keys:
                person.add(table, key)
    return row


async def _ledger_snapshot(superuser: asyncpg.Connection, tenant_id: uuid.UUID) -> list[str]:
    rows = await superuser.fetch(
        """
        SELECT row_to_json(l)::text AS row
        FROM dpdp_consent_audit_ledger AS l
        WHERE tenant_id = $1
        ORDER BY chain_seq
        """,
        tenant_id,
    )
    return [record["row"] for record in rows]


async def _rows_snapshot(
    superuser: asyncpg.Connection, rows: Mapping[str, list[uuid.UUID]]
) -> dict[str, list[str]]:
    """Every listed row, byte for byte, so anything that changed shows up as a difference."""
    snapshot: dict[str, list[str]] = {}
    for table, keys in rows.items():
        key_column = WIPED_TABLE_KEYS[table]
        records = await superuser.fetch(
            f'SELECT row_to_json(t)::text AS row FROM public."{table}" AS t '  # noqa: S608 - fixed names
            f'WHERE "{key_column}" = ANY($1::uuid[]) ORDER BY "{key_column}"',
            keys,
        )
        assert len(records) == len(keys), f"{table}: the snapshot lost rows"
        snapshot[table] = [record["row"] for record in records]
    return snapshot


async def _tables_with_erased_state(superuser: asyncpg.Connection) -> set[str]:
    rows = await superuser.fetch(
        """
        SELECT c.relname::text AS table_name
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        JOIN pg_attribute AS a ON a.attrelid = c.oid AND a.attname = 'pii_erased_at' AND NOT a.attisdropped
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
        """
    )
    return {row["table_name"] for row in rows}


def _decision_gaps(
    catalog: Collection[str], wiped: Collection[str], excluded: Collection[str]
) -> dict[str, list[str]]:
    """What is wrong with the erasure decisions, if anything. Empty lists mean none."""
    decided = set(wiped) | set(excluded)
    return {
        "neither wiped nor excluded": sorted(set(catalog) - decided),
        "both wiped and excluded": sorted(set(wiped) & set(excluded)),
        "decided but not in the catalog": sorted(decided - set(catalog)),
    }


def _adr_decisions() -> dict[str, str]:
    """The per-table decisions as ADR-007 section 5 states them, parsed from the ADR itself."""
    text = ADR_FILE.read_text(encoding="utf-8")
    return dict(re.findall(r"^\|\s*`([a-z_]+)`\s*\|\s*(WIPED|EXCLUDED)\b", text, re.MULTILINE))


async def test_erasing_one_principal_destroys_their_key_and_the_chain_still_verifies(proof: Proof) -> None:
    store = proof.store
    world_a, world_b = proof.tenant_a, proof.tenant_b
    now = _now().replace(microsecond=0)

    print("\n--- ADR-007 erasure proof on real PostgreSQL 16, as arohha_app and arohha_platform ---")
    p1 = await store.principal_for_number(proof.app, world_a.tenant_id, SHARED_NUMBER)
    p2 = await store.principal_for_number(proof.app, world_a.tenant_id, OTHER_NUMBER)
    p1_again = await store.principal_for_number(proof.app, world_a.tenant_id, SHARED_NUMBER)
    assert p1_again.data_principal_key_id == p1.data_principal_key_id, "one active key per number"
    assert p1.keys.encryption_key != p2.keys.encryption_key
    p3 = await store.principal_for_number(proof.app, world_b.tenant_id, SHARED_NUMBER)
    assert p3.data_principal_key_id != p1.data_principal_key_id, (
        "the same number in another tenant is a separate principal"
    )

    rows_a = [
        await _append(proof, world_a, p1, SHARED_NUMBER, at=now),
        await _append(proof, world_a, p2, OTHER_NUMBER, at=now + dt.timedelta(seconds=1)),
        await _append(proof, world_a, p1, SHARED_NUMBER, at=now + dt.timedelta(seconds=2)),
        await _append(proof, world_a, None, None, at=now + dt.timedelta(seconds=3)),
        await _append(proof, world_a, p2, OTHER_NUMBER, at=now + dt.timedelta(seconds=4)),
        await _append(proof, world_a, p1, SHARED_NUMBER, at=now + dt.timedelta(seconds=5)),
    ]
    rows_b = [
        await _append(proof, world_b, p3, SHARED_NUMBER, at=now),
        await _append(proof, world_b, p3, SHARED_NUMBER, at=now + dt.timedelta(seconds=1)),
    ]
    assert [row["chain_seq"] for row in rows_a] == [1, 2, 3, 4, 5, 6]

    # A preference row for this number: the returning caller below still holds the number, so the
    # row must survive this erasure. A preference with no later caller is wiped in the next proof.
    preference = seed.TABLES["recipient_preferences"].build(world_a, seed.unique())
    preference["phone_lookup_hash"] = phone_lookup_hash(
        tenant_lookup_key(proof.lookup_master, world_a.tenant_id), SHARED_NUMBER
    )
    await seed.insert_row(proof.superuser, "recipient_preferences", preference)

    before_a = await store.verify_tenant_chain(proof.platform, world_a.tenant_id)
    before_b = await store.verify_tenant_chain(proof.platform, world_b.tenant_id)
    print(f"chain before erasure: tenant A {before_a.rows_checked} rows, problems {list(before_a.problems)}")
    print(f"chain before erasure: tenant B {before_b.rows_checked} rows, problems {list(before_b.problems)}")
    assert before_a.ok
    assert before_a.rows_checked == 6
    assert before_b.ok

    p1_consent_ids = [
        row["consent_id"] for row in rows_a if row["data_principal_key_id"] == p1.data_principal_key_id
    ]
    p2_consent_ids = [
        row["consent_id"] for row in rows_a if row["data_principal_key_id"] == p2.data_principal_key_id
    ]
    for consent_id in p1_consent_ids:
        assert await store.read_phone(proof.app, world_a.tenant_id, consent_id) == SHARED_NUMBER
    print(
        f"decrypted before erasure: {len(p1_consent_ids)} rows for principal P1 ({mask_caller_number(SHARED_NUMBER)})"
    )

    # The erasure request: restricted at once, destroyed only when the floor ends (SC-207).
    request_id = await store.request_erasure(
        proof.app,
        world_a.tenant_id,
        p1.data_principal_key_id,
        request_source="DATA_PRINCIPAL",
        requested_at=now,
    )
    destroy_at = await store.schedule_erasure(
        proof.platform, world_a.tenant_id, request_id, now=now + dt.timedelta(minutes=1)
    )
    key_row = await _one_row(
        proof.superuser,
        "SELECT status, last_processing_at FROM data_principal_keys WHERE data_principal_key_id = $1",
        p1.data_principal_key_id,
    )
    assert key_row["status"] == "RESTRICTED"
    assert destroy_at == key_row["last_processing_at"] + ERASURE_FLOOR
    assert destroy_at > now + dt.timedelta(days=365)
    print(
        f"erasure scheduled: key RESTRICTED, destroy_at is {(destroy_at - now).days} days after the request (floor: 366 days)"
    )

    with pytest.raises(PrincipalRestrictedError):
        await store.read_phone(proof.app, world_a.tenant_id, p1_consent_ids[0])
    assert (
        await store.read_restricted_phone(
            proof.platform,
            world_a.tenant_id,
            p1_consent_ids[0],
            reason="Synthetic proof of the compliance path",
        )
        == SHARED_NUMBER
    )
    audited = await _one_row(
        proof.superuser,
        "SELECT reason, actor_kind FROM audit_logs "
        "WHERE tenant_id = $1 AND action = 'DPDP_RESTRICTED_READ' AND target_id = $2",
        world_a.tenant_id,
        str(p1_consent_ids[0]),
    )
    assert audited["reason"] == "Synthetic proof of the compliance path"
    assert audited["actor_kind"] == "SERVICE"
    print("while restricted: ordinary read refused, compliance read possible and audited")

    with pytest.raises(ErasureNotDueError):
        await store.destroy_principal(
            proof.platform,
            world_a.tenant_id,
            request_id,
            now=destroy_at - dt.timedelta(seconds=1),
            delete_object=proof.objects.delete_object,
        )
    still_wrapped = await proof.superuser.fetchval(
        "SELECT wrapped_key IS NOT NULL FROM data_principal_keys WHERE data_principal_key_id = $1",
        p1.data_principal_key_id,
    )
    assert still_wrapped is True
    print("destroy before the floor ends: refused, key untouched")

    # A new call from the same number while erasure is pending gets a new, unrelated principal, and
    # that call belongs to the new principal: the old erasure must not reach it (ADR-007 section 10).
    returning = await store.principal_for_number(proof.app, world_a.tenant_id, SHARED_NUMBER)
    assert returning.data_principal_key_id != p1.data_principal_key_id
    assert phone_token(returning.keys, SHARED_NUMBER) != rows_a[0]["data_principal_phone_hash"]
    returning_row = await _append(proof, world_a, returning, SHARED_NUMBER, at=now + dt.timedelta(seconds=6))
    print("new call during the pending erasure: new principal, new token, nothing shared with the old one")

    ledger_before_a = await _ledger_snapshot(proof.superuser, world_a.tenant_id)
    ledger_before_b = await _ledger_snapshot(proof.superuser, world_b.tenant_id)

    # Destruction, at the end of the floor.
    receipt = await store.destroy_principal(
        proof.platform,
        world_a.tenant_id,
        request_id,
        now=destroy_at + dt.timedelta(seconds=1),
        delete_object=proof.objects.delete_object,
    )
    print(f"destroyed: {receipt}")
    assert dict(receipt.wiped) == {
        "call_sessions": 3,
        "needs_you_escalations": 3,
        "whatsapp_messages": 3,
        "campaign_leads": 1,
        "outbox_events": 3,
        "mcp_tool_invocations": 3,
        "prosody_finetune_dataset": 3,
        # The returning caller still holds this number, so the preference row stays.
        "recipient_preferences": 0,
        # No lead file names this number in this scenario.
        "uploads": 0,
    }
    assert receipt.recordings_deleted == 3
    assert receipt.audio_slices_deleted == 3
    assert receipt.lead_files_deleted == 0

    # Result 1: the personal data can no longer be decrypted.
    destroyed = await _one_row(
        proof.superuser,
        """
        SELECT wrapped_key, phone_lookup_hash, status, destroyed_at, destroyed_reason
        FROM data_principal_keys WHERE data_principal_key_id = $1
        """,
        p1.data_principal_key_id,
    )
    assert destroyed["wrapped_key"] is None
    assert destroyed["phone_lookup_hash"] is None
    assert destroyed["status"] == "DESTROYED"
    assert destroyed["destroyed_at"] is not None
    for consent_id in p1_consent_ids:
        with pytest.raises(PrincipalKeyDestroyedError):
            await store.read_phone(proof.app, world_a.tenant_id, consent_id)
    print(f"after erasure: every read of P1's {len(p1_consent_ids)} rows raises PrincipalKeyDestroyedError")

    # Every key the system still holds is tried against the stored ciphertext and token.
    sealed = await proof.superuser.fetch(
        """
        SELECT consent_id, data_principal_phone_encrypted, data_principal_phone_hash
        FROM dpdp_consent_audit_ledger
        WHERE tenant_id = $1 AND data_principal_key_id = $2
        """,
        world_a.tenant_id,
        p1.data_principal_key_id,
    )
    assert len(sealed) == 3
    candidate_keys = [
        derive_principal_keys(tenant_chain_key(proof.chain_master, world_a.tenant_id)),
        derive_principal_keys(tenant_lookup_key(proof.lookup_master, world_a.tenant_id)),
        p2.keys,
        p3.keys,
        returning.keys,
    ]
    attempts = 0
    for record in sealed:
        for keys in candidate_keys:
            attempts += 1
            with pytest.raises(PhoneDecryptionError):
                decrypt_phone(
                    keys,
                    record["data_principal_phone_encrypted"],
                    tenant_id=world_a.tenant_id,
                    consent_id=record["consent_id"],
                )
            assert phone_token(keys, SHARED_NUMBER) != record["data_principal_phone_hash"]
    print(
        f"decryption and token recomputation with every other key the system holds: {attempts} attempts, 0 succeeded"
    )

    # The tombstone cannot be used to find the number, and the key cannot come back.
    assert (
        await proof.superuser.fetchval(
            "SELECT count(*) FROM data_principal_keys WHERE tenant_id = $1 AND phone_lookup_hash IS NULL",
            world_a.tenant_id,
        )
        == 1
    )
    with pytest.raises(asyncpg.PostgresError) as caught:
        await proof.superuser.execute(
            "UPDATE data_principal_keys SET wrapped_key = 'revived' WHERE data_principal_key_id = $1",
            p1.data_principal_key_id,
        )
    assert caught.value.sqlstate == "AH002"

    # Result 2: the chain still verifies, and the ledger is byte for byte what it was.
    after_a = await store.verify_tenant_chain(proof.platform, world_a.tenant_id)
    after_b = await store.verify_tenant_chain(proof.platform, world_b.tenant_id)
    print(f"chain after erasure: tenant A {after_a.rows_checked} rows, problems {list(after_a.problems)}")
    print(f"chain after erasure: tenant B {after_b.rows_checked} rows, problems {list(after_b.problems)}")
    assert after_a.ok
    assert after_a.rows_checked == 7, "six rows from before plus the returning caller's row"
    assert after_b.ok
    assert await _ledger_snapshot(proof.superuser, world_a.tenant_id) == ledger_before_a
    assert await _ledger_snapshot(proof.superuser, world_b.tenant_id) == ledger_before_b
    print("ledger rows unchanged by erasure: identical before and after, in both tenants")

    # The chain is not simply accepting anything: a tampered copy of the erased rows fails.
    tampered = await store.fetch_chain(proof.platform, world_a.tenant_id)
    tampered[0]["consent_purpose"] = "PROMOTIONAL_OUTREACH"
    tampered_report = verify_chain(
        tampered, lambda _version: tenant_chain_key(proof.chain_master, world_a.tenant_id)
    )
    assert not tampered_report.ok
    print(f"tampered copy of the ledger: problems {list(tampered_report.problems)}")

    # Nobody else's data was touched.
    for consent_id in p2_consent_ids:
        assert await store.read_phone(proof.app, world_a.tenant_id, consent_id) == OTHER_NUMBER
    for row in rows_b:
        assert await store.read_phone(proof.app, world_b.tenant_id, row["consent_id"]) == SHARED_NUMBER
    assert await store.read_phone(proof.app, world_a.tenant_id, returning_row["consent_id"]) == SHARED_NUMBER
    print(
        "other principal in the same tenant, the same number in another tenant and the returning caller: still readable"
    )

    p1_call_ids = [
        row["call_id"] for row in rows_a if row["data_principal_key_id"] == p1.data_principal_key_id
    ]
    p2_call_ids = [
        row["call_id"] for row in rows_a if row["data_principal_key_id"] == p2.data_principal_key_id
    ]
    wiped = await proof.superuser.fetch(
        """
        SELECT caller_e164, recording_s3_uri, pii_erased_at
        FROM call_sessions WHERE call_id = ANY($1::uuid[])
        """,
        p1_call_ids,
    )
    assert [row["caller_e164"] for row in wiped] == [None, None, None]
    assert all(row["pii_erased_at"] is not None for row in wiped)
    intact = await proof.superuser.fetch(
        "SELECT caller_e164, pii_erased_at FROM call_sessions WHERE call_id = ANY($1::uuid[])", p2_call_ids
    )
    assert {row["caller_e164"] for row in intact} == {OTHER_NUMBER}
    assert all(row["pii_erased_at"] is None for row in intact)
    returning_call = await _one_row(
        proof.superuser,
        "SELECT caller_e164, pii_erased_at FROM call_sessions WHERE call_id = $1",
        returning_row["call_id"],
    )
    assert returning_call["caller_e164"] == SHARED_NUMBER
    assert returning_call["pii_erased_at"] is None
    surviving_preference = await _one_row(
        proof.superuser,
        "SELECT phone_lookup_hash, pii_erased_at FROM recipient_preferences WHERE preference_id = $1",
        preference["preference_id"],
    )
    assert surviving_preference["phone_lookup_hash"] == preference["phone_lookup_hash"]
    assert surviving_preference["pii_erased_at"] is None
    print(
        "the returning caller's call and the number's preference row: untouched while a live key holds them"
    )

    assert not await _object_exists(
        proof, RECORDING_BUCKET, f"recordings/{world_a.tenant_id}/{p1_call_ids[0]}/caller.wav"
    )
    assert await _object_exists(
        proof, RECORDING_BUCKET, f"recordings/{world_a.tenant_id}/{p2_call_ids[0]}/caller.wav"
    )
    outbox_left = await proof.superuser.fetchval(
        "SELECT count(*) FROM outbox_events WHERE tenant_id = $1 AND pii_erased_at IS NULL", world_a.tenant_id
    )
    assert outbox_left == 3, (
        "P2's two webhook events and the returning caller's one should keep their payload"
    )
    print("mutable rows: P1's calls wiped, P2's untouched; P1's recordings deleted, P2's kept")

    await store.mark_verified(
        proof.platform, world_a.tenant_id, request_id, now=destroy_at + dt.timedelta(seconds=2)
    )
    final = await _one_row(
        proof.superuser,
        "SELECT status, restricted_at, destroyed_at, verified_at FROM dpdp_erasure_requests WHERE request_id = $1",
        request_id,
    )
    assert final["status"] == "VERIFIED"
    print(f"request status: {final['status']}")

    audit = await _one_row(
        proof.superuser,
        "SELECT actor_kind, action, target_id, metadata FROM audit_logs WHERE tenant_id = $1 AND action = 'DPDP_ERASURE_DESTROYED'",
        world_a.tenant_id,
    )
    assert audit["target_id"] == str(p1.data_principal_key_id)
    assert SHARED_NUMBER not in audit["metadata"]
    assert "call_sessions" in audit["metadata"]
    print("audit_logs: one DPDP_ERASURE_DESTROYED row, references and counts only")

    with pytest.raises(asyncpg.PostgresError) as blocked:
        await proof.superuser.execute(
            "UPDATE dpdp_consent_audit_ledger SET consent_purpose = 'CALL_LAB_TEST'"
        )
    assert blocked.value.sqlstate == "AH001"
    print("the ledger still refuses updates, even from the superuser")


async def _new_lead_file(proof: Proof, world: seed.World) -> tuple[uuid.UUID, uuid.UUID, str]:
    """A campaign whose lead list is an uploaded CSV. Returns (campaign_id, upload_id, object key)."""
    number = seed.unique()
    key = f"leads/{world.tenant_id}/{number}.csv"
    await _store_object(proof, UPLOAD_BUCKET, key)
    upload = seed.TABLES["uploads"].build(world, number)
    upload.update(
        upload_kind="CAMPAIGN_CSV",
        original_file_name=f"synthetic-leads-{number}.csv",
        s3_uri=f"s3://{UPLOAD_BUCKET}/{key}",
    )
    await seed.insert_row(proof.superuser, "uploads", upload)
    campaign = seed.TABLES["campaigns"].build(world, number)
    campaign["lead_file_upload_id"] = upload["upload_id"]
    await seed.insert_row(proof.superuser, "campaigns", campaign)
    return campaign["campaign_id"], upload["upload_id"], key


async def _new_lead(
    proof: Proof, world: seed.World, campaign_id: uuid.UUID, number: str, *, name: str
) -> uuid.UUID:
    """A not-yet-dialled lead for this number: no call link, only the number."""
    lead = seed.TABLES["campaign_leads"].build(world, seed.unique())
    lead.update(campaign_id=campaign_id, phone_e164=number, customer_name=name)
    await seed.insert_row(proof.superuser, "campaign_leads", lead)
    lead_id: uuid.UUID = lead["lead_id"]
    return lead_id


async def _new_person(
    proof: Proof, world: seed.World, number: str, *, at: dt.datetime, lead_campaign_id: uuid.UUID
) -> Person:
    """One caller with personal data in every table the erasure path wipes.

    Besides two consented calls with all their children, the person has rows only the number can
    reach: a missed call with no consent row, a card sent to them with no call link, a question
    raised on a withheld call, and a not-yet-dialled lead on a campaign's lead list.
    """
    principal = await proof.store.principal_for_number(proof.app, world.tenant_id, number)
    person = Person(number=number, principal=principal)
    for offset in range(2):
        await _append(proof, world, principal, number, at=at + dt.timedelta(seconds=offset), person=person)

    missed = await _seed_call(proof, world, number, status="NO_ANSWER")
    person.add("call_sessions", missed["call_id"])
    person.objects.append((RECORDING_BUCKET, _recording_key(world, missed["call_id"])))
    card = seed.TABLES["whatsapp_messages"].build(world, seed.unique())
    card.update(card_type="MISSED_SERVICE_CALL", peer_e164=number, call_id=missed["call_id"])
    await seed.insert_row(proof.superuser, "whatsapp_messages", card)
    person.add("whatsapp_messages", card["message_id"])

    direct_card = seed.TABLES["whatsapp_messages"].build(world, seed.unique())
    direct_card.update(card_type="CUSTOMER_CONFIRMATION", peer_e164=number, call_id=None)
    await seed.insert_row(proof.superuser, "whatsapp_messages", direct_card)
    person.add("whatsapp_messages", direct_card["message_id"])

    # A question raised on a call where the number was withheld and the caller gave it on the line.
    withheld = await _append(proof, world, None, None, at=at + dt.timedelta(seconds=9))
    question = seed.TABLES["needs_you_escalations"].build(world, seed.unique())
    question.update(call_id=withheld["call_id"], caller_phone=number)
    await seed.insert_row(proof.superuser, "needs_you_escalations", question)
    person.add("needs_you_escalations", question["escalation_id"])

    person.add(
        "campaign_leads", await _new_lead(proof, world, lead_campaign_id, number, name="Synthetic Lead")
    )

    preference = seed.TABLES["recipient_preferences"].build(world, seed.unique())
    preference["phone_lookup_hash"] = phone_lookup_hash(
        tenant_lookup_key(proof.lookup_master, world.tenant_id), number
    )
    await seed.insert_row(proof.superuser, "recipient_preferences", preference)
    person.add("recipient_preferences", preference["preference_id"])
    return person


async def test_a_callers_erasure_reaches_every_wiped_table_for_one_person_and_no_other(proof: Proof) -> None:
    """Brief P0-B5-F1: every wiped table is reached, one person's rows go, everyone else's stay."""
    store = proof.store
    world_a, world_b = proof.tenant_a, proof.tenant_b
    now = _now().replace(microsecond=0)
    assert set(WIPED_TABLE_KEYS) == set(ERASURE_WIPED_TABLES), "the proof must cover every wiped table"

    # A campaign whose lead file lists both people: erasing one deletes the whole file (the other
    # person's lead row stays in campaign_leads), so that file counts as the first person's row.
    shared_campaign_id, shared_upload_id, shared_file_key = await _new_lead_file(proof, world_a)
    other_campaign_id, other_upload_id, other_file_key = await _new_lead_file(proof, world_a)
    b_campaign_id, b_upload_id, b_file_key = await _new_lead_file(proof, world_b)

    person_1 = await _new_person(proof, world_a, SHARED_NUMBER, at=now, lead_campaign_id=shared_campaign_id)
    person_1.add("uploads", shared_upload_id)
    person_1.objects.append((UPLOAD_BUCKET, shared_file_key))

    person_2 = await _new_person(
        proof, world_a, OTHER_NUMBER, at=now + dt.timedelta(minutes=1), lead_campaign_id=other_campaign_id
    )
    person_2.add("uploads", other_upload_id)
    person_2.objects.append((UPLOAD_BUCKET, other_file_key))
    # The second person is also on the first person's list. That lead row must survive.
    person_2.add(
        "campaign_leads",
        await _new_lead(proof, world_a, shared_campaign_id, OTHER_NUMBER, name="Synthetic Other"),
    )
    # A card about the second person's call, sent to a phone that is also the first person's
    # number (an owner who is also a caller). The first person's erasure must not sweep it.
    owner_card = seed.TABLES["whatsapp_messages"].build(world_a, seed.unique())
    owner_card.update(
        card_type="NEEDS_YOU_OWNER", peer_e164=SHARED_NUMBER, call_id=person_2.rows["call_sessions"][0]
    )
    await seed.insert_row(proof.superuser, "whatsapp_messages", owner_card)
    person_2.add("whatsapp_messages", owner_card["message_id"])

    # The same number in another tenant is a separate person, and must not be touched at all.
    person_b = await _new_person(proof, world_b, SHARED_NUMBER, at=now, lead_campaign_id=b_campaign_id)
    person_b.add("uploads", b_upload_id)
    person_b.objects.append((UPLOAD_BUCKET, b_file_key))

    # An upload that lists nobody: a brochure. It must stay.
    brochure = seed.TABLES["uploads"].build(world_a, seed.unique())
    await seed.insert_row(proof.superuser, "uploads", brochure)

    for person, label in ((person_1, "person 1"), (person_2, "person 2"), (person_b, "tenant B")):
        for table in ERASURE_WIPED_TABLES:
            assert person.rows.get(table), f"{label} has no {table} row, so the proof would not show anything"

    untouched_before = {
        "person 2": await _rows_snapshot(proof.superuser, person_2.rows),
        "tenant B": await _rows_snapshot(proof.superuser, person_b.rows),
    }

    # The erasure runs as the real platform role, through the real workflow.
    request_id = await store.request_erasure(
        proof.app,
        world_a.tenant_id,
        person_1.principal.data_principal_key_id,
        request_source="DATA_PRINCIPAL",
        requested_at=now,
    )
    destroy_at = await store.schedule_erasure(
        proof.platform, world_a.tenant_id, request_id, now=now + dt.timedelta(minutes=2)
    )
    receipt = await store.destroy_principal(
        proof.platform,
        world_a.tenant_id,
        request_id,
        now=destroy_at + dt.timedelta(seconds=1),
        delete_object=proof.objects.delete_object,
    )

    expected = {table: len(person_1.rows[table]) for table in ERASURE_WIPED_TABLES}
    print(f"\nrows expected per wiped table: {expected}")
    print(f"rows the erasure path wiped: {dict(receipt.wiped)}")
    assert dict(receipt.wiped) == expected
    assert receipt.recordings_deleted == 3, "two consented calls and one missed call"
    assert receipt.audio_slices_deleted == 2
    assert receipt.lead_files_deleted == 1

    # One person's rows are erased in every table, with the personal columns gone.
    for table, key_column in WIPED_TABLE_KEYS.items():
        erased = await proof.superuser.fetchval(
            f'SELECT count(*) FROM public."{table}" '  # noqa: S608 - fixed table and column names
            f'WHERE "{key_column}" = ANY($1::uuid[]) AND pii_erased_at IS NOT NULL',
            person_1.rows[table],
        )
        assert erased == len(person_1.rows[table]), f"{table}: {erased} of {len(person_1.rows[table])} erased"
    leftover_numbers = await proof.superuser.fetchval(
        """
        SELECT (SELECT count(*) FROM call_sessions WHERE tenant_id = $1 AND caller_e164 = $2)
             + (SELECT count(*) FROM campaign_leads WHERE tenant_id = $1 AND phone_e164 = $2)
             + (SELECT count(*) FROM whatsapp_messages WHERE tenant_id = $1 AND peer_e164 = $2
                AND card_type <> 'NEEDS_YOU_OWNER')
             + (SELECT count(*) FROM needs_you_escalations WHERE tenant_id = $1 AND caller_phone = $2)
        """,
        world_a.tenant_id,
        SHARED_NUMBER,
    )
    assert leftover_numbers == 0, "the number survived somewhere it should not"
    print("person 1: rows erased in every wiped table, number gone from every place it was stored")

    tool_rows = await proof.superuser.fetch(
        """
        SELECT request_redacted, response_mapped, pii_erased_at FROM mcp_tool_invocations
        WHERE invocation_id = ANY($1::uuid[])
        """,
        person_1.rows["mcp_tool_invocations"],
    )
    assert all(row["request_redacted"] is None for row in tool_rows)
    assert all(row["response_mapped"] is None for row in tool_rows)
    assert all(row["pii_erased_at"] is not None for row in tool_rows)
    other_tool_rows = await proof.superuser.fetch(
        """
        SELECT request_redacted, response_mapped, pii_erased_at FROM mcp_tool_invocations
        WHERE invocation_id = ANY($1::uuid[])
        """,
        person_2.rows["mcp_tool_invocations"] + person_b.rows["mcp_tool_invocations"],
    )
    assert all(row["request_redacted"] is not None for row in other_tool_rows)
    assert all(row["response_mapped"] is not None for row in other_tool_rows)
    assert all(row["pii_erased_at"] is None for row in other_tool_rows)
    print(
        f"mcp_tool_invocations: {len(tool_rows)} rows of person 1 wiped; "
        f"{len(other_tool_rows)} rows of person 2 and tenant B untouched"
    )

    # Everyone else's rows are byte-for-byte what they were, in both tenants.
    assert await _rows_snapshot(proof.superuser, person_2.rows) == untouched_before["person 2"]
    assert await _rows_snapshot(proof.superuser, person_b.rows) == untouched_before["tenant B"]
    print("person 2 and the same number in tenant B: every row byte-identical before and after")

    # Stored objects: the person's are gone, the others' are not, and the brochure stays.
    for bucket, key in person_1.objects:
        assert not await _object_exists(proof, bucket, key), f"not deleted: {bucket}/{key}"
    for bucket, key in [*person_2.objects, *person_b.objects]:
        assert await _object_exists(proof, bucket, key), f"wrongly deleted: {bucket}/{key}"
    brochure_after = await _one_row(
        proof.superuser,
        "SELECT s3_uri, pii_erased_at FROM uploads WHERE upload_id = $1",
        brochure["upload_id"],
    )
    assert brochure_after["s3_uri"] == brochure["s3_uri"]
    assert brochure_after["pii_erased_at"] is None
    print("objects: person 1's recordings, slices and lead file deleted; others and the brochure kept")

    # Their chain is still intact for everyone.
    assert (await store.verify_tenant_chain(proof.platform, world_a.tenant_id)).ok
    assert (await store.verify_tenant_chain(proof.platform, world_b.tenant_id)).ok


async def test_a_second_request_for_an_already_destroyed_principal_is_closed_and_changes_nothing(
    proof: Proof,
) -> None:
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal = await store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    await _append(proof, world, principal, SHARED_NUMBER, at=now)

    first = await store.request_erasure(
        proof.app,
        world.tenant_id,
        principal.data_principal_key_id,
        request_source="DATA_PRINCIPAL",
        requested_at=now,
    )
    second = await store.request_erasure(
        proof.app,
        world.tenant_id,
        principal.data_principal_key_id,
        request_source="TENANT_OWNER",
        requested_at=now,
    )
    destroy_at = await store.schedule_erasure(proof.platform, world.tenant_id, first, now=now)
    await store.schedule_erasure(proof.platform, world.tenant_id, second, now=now)

    done = destroy_at + dt.timedelta(seconds=1)
    receipt_one = await store.destroy_principal(
        proof.platform, world.tenant_id, first, now=done, delete_object=proof.objects.delete_object
    )
    receipt_two = await store.destroy_principal(
        proof.platform, world.tenant_id, second, now=done, delete_object=proof.objects.delete_object
    )
    assert receipt_one.already_destroyed is False
    assert receipt_two.already_destroyed is True
    assert receipt_two.wiped == {}
    assert receipt_two.recordings_deleted == 0
    assert (await store.verify_tenant_chain(proof.platform, world.tenant_id)).ok


async def test_a_legal_hold_stops_destruction(proof: Proof) -> None:
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal = await store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    await _append(proof, world, principal, SHARED_NUMBER, at=now)
    request_id = await store.request_erasure(
        proof.app,
        world.tenant_id,
        principal.data_principal_key_id,
        request_source="DATA_PRINCIPAL",
        requested_at=now,
    )
    destroy_at = await store.schedule_erasure(
        proof.platform,
        world.tenant_id,
        request_id,
        now=now,
        legal_hold_citation="Synthetic citation for a named-law hold",
    )
    with pytest.raises(ErasureOnLegalHoldError):
        await store.destroy_principal(
            proof.platform,
            world.tenant_id,
            request_id,
            now=destroy_at + dt.timedelta(days=30),
            delete_object=proof.objects.delete_object,
        )
    assert (
        await store.read_restricted_phone(
            proof.platform,
            world.tenant_id,
            (await store.fetch_chain(proof.platform, world.tenant_id))[0]["consent_id"],
            reason="Synthetic review while a legal hold is recorded",
        )
        == SHARED_NUMBER
    )


async def test_destruction_stops_when_the_number_cannot_be_read(
    proof: Proof, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure mode from ADR-007 section 10: no number means no destruction and nothing lost."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal = await store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    await _append(proof, world, principal, SHARED_NUMBER, at=now)
    request_id = await store.request_erasure(
        proof.app,
        world.tenant_id,
        principal.data_principal_key_id,
        request_source="DATA_PRINCIPAL",
        requested_at=now,
    )
    destroy_at = await store.schedule_erasure(proof.platform, world.tenant_id, request_id, now=now)

    async def key_service_down(*_args: object, **_kwargs: object) -> bytes:
        raise ProviderRejectedError("the key service is unavailable", vendor_code="KmsUnavailable")

    monkeypatch.setattr(proof.kms, "decrypt", key_service_down)
    with pytest.raises(ProviderRejectedError):
        await store.destroy_principal(
            proof.platform,
            world.tenant_id,
            request_id,
            now=destroy_at + dt.timedelta(seconds=1),
            delete_object=proof.objects.delete_object,
        )

    key_row = await _one_row(
        proof.superuser,
        "SELECT wrapped_key IS NOT NULL AS has_key, status FROM data_principal_keys WHERE data_principal_key_id = $1",
        principal.data_principal_key_id,
    )
    assert key_row["has_key"] is True
    assert key_row["status"] == "RESTRICTED"
    assert (
        await proof.superuser.fetchval(
            "SELECT status FROM dpdp_erasure_requests WHERE request_id = $1", request_id
        )
        == "SCHEDULED"
    )
    wiped_calls = await proof.superuser.fetchval(
        "SELECT count(*) FROM call_sessions WHERE tenant_id = $1 AND pii_erased_at IS NOT NULL",
        world.tenant_id,
    )
    assert wiped_calls == 0, "nothing may change when the key service is down"


async def test_an_object_that_appears_during_erasure_stops_the_destruction(proof: Proof) -> None:
    """A recording added between the delete step and the row locks: roll back, then finish cleanly."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal = await store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    await _append(proof, world, principal, SHARED_NUMBER, at=now)
    request_id = await store.request_erasure(
        proof.app,
        world.tenant_id,
        principal.data_principal_key_id,
        request_source="DATA_PRINCIPAL",
        requested_at=now,
    )
    destroy_at = await store.schedule_erasure(proof.platform, world.tenant_id, request_id, now=now)

    interrupted = False

    async def delete_then_new_recording_arrives(bucket: str, key: str) -> None:
        nonlocal interrupted
        await proof.objects.delete_object(bucket, key)
        if not interrupted:
            interrupted = True
            await _seed_call(proof, world, SHARED_NUMBER)

    done = destroy_at + dt.timedelta(seconds=1)
    with pytest.raises(ErasureRetryError):
        await store.destroy_principal(
            proof.platform,
            world.tenant_id,
            request_id,
            now=done,
            delete_object=delete_then_new_recording_arrives,
        )
    assert interrupted
    key_row = await _one_row(
        proof.superuser,
        "SELECT wrapped_key IS NOT NULL AS has_key FROM data_principal_keys WHERE data_principal_key_id = $1",
        principal.data_principal_key_id,
    )
    assert key_row["has_key"] is True, "the transaction must roll back, leaving the key alive"

    # The retry succeeds and reaches the recording that arrived.
    receipt = await store.destroy_principal(
        proof.platform, world.tenant_id, request_id, now=done, delete_object=proof.objects.delete_object
    )
    assert receipt.already_destroyed is False
    assert receipt.recordings_deleted == 2
    assert receipt.wiped["call_sessions"] == 2


async def test_a_principal_with_no_consent_row_is_still_destroyed(proof: Proof) -> None:
    """ADR-007 section 10: with no ciphertext the number cannot be read, so the hash path still runs."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal = await store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    preference = seed.TABLES["recipient_preferences"].build(world, seed.unique())
    preference["phone_lookup_hash"] = phone_lookup_hash(
        tenant_lookup_key(proof.lookup_master, world.tenant_id), SHARED_NUMBER
    )
    await seed.insert_row(proof.superuser, "recipient_preferences", preference)

    request_id = await store.request_erasure(
        proof.app,
        world.tenant_id,
        principal.data_principal_key_id,
        request_source="DATA_PRINCIPAL",
        requested_at=now,
    )
    destroy_at = await store.schedule_erasure(proof.platform, world.tenant_id, request_id, now=now)
    receipt = await store.destroy_principal(
        proof.platform,
        world.tenant_id,
        request_id,
        now=destroy_at + dt.timedelta(seconds=1),
        delete_object=proof.objects.delete_object,
    )
    assert receipt.already_destroyed is False
    assert receipt.wiped["recipient_preferences"] == 1
    assert sum(count for table, count in receipt.wiped.items() if table != "recipient_preferences") == 0
    destroyed = await proof.superuser.fetchval(
        "SELECT wrapped_key IS NULL AND status = 'DESTROYED' FROM data_principal_keys WHERE data_principal_key_id = $1",
        principal.data_principal_key_id,
    )
    assert destroyed is True


async def test_a_tenant_cannot_erase_or_schedule_for_another_tenant(proof: Proof) -> None:
    """A request cannot reach across tenants: the composite key and RLS both stop it."""
    store = proof.store
    world_a, world_b = proof.tenant_a, proof.tenant_b
    now = _now().replace(microsecond=0)
    principal_b = await store.principal_for_number(proof.app, world_b.tenant_id, OTHER_NUMBER)
    await _append(proof, world_b, principal_b, OTHER_NUMBER, at=now)

    with pytest.raises(asyncpg.PostgresError) as caught:
        await store.request_erasure(
            proof.app,
            world_a.tenant_id,
            principal_b.data_principal_key_id,
            request_source="DATA_PRINCIPAL",
            requested_at=now,
        )
    assert isinstance(caught.value, asyncpg.ForeignKeyViolationError)


async def test_every_table_with_an_erased_state_is_wiped_or_explicitly_excluded(proof: Proof) -> None:
    """Brief P0-B5-F1, task 3: fails if a table with an erased state has no decision (ADR-007 section 5)."""
    catalog = await _tables_with_erased_state(proof.superuser)
    assert len(catalog) >= 12, "the catalog query must find the erased-state tables"
    gaps = _decision_gaps(catalog, ERASURE_WIPED_TABLES, ERASURE_EXCLUDED_TABLES)
    print(f"\ntables with an erased state: {len(catalog)}; decision gaps: {gaps}")
    assert not any(gaps.values()), gaps
    for table, reason in {**ERASURE_WIPED_TABLES, **ERASURE_EXCLUDED_TABLES}.items():
        assert len(reason) > 10, f"{table}: a decision needs its reason"

    adr = _adr_decisions()
    expected = {
        **dict.fromkeys(ERASURE_WIPED_TABLES, "WIPED"),
        **dict.fromkeys(ERASURE_EXCLUDED_TABLES, "EXCLUDED"),
    }
    assert adr == expected, f"ADR-007 section 5 and the code disagree: {sorted(set(adr) ^ set(expected))}"
    print(f"ADR-007 section 5 states the same {len(adr)} decisions as the code")


def test_the_decision_check_catches_an_undecided_table() -> None:
    """The check above really fails when a table is neither wiped nor excluded."""
    gaps = _decision_gaps(
        {*ERASURE_WIPED_TABLES, *ERASURE_EXCLUDED_TABLES, "new_table_with_pii_erased_at"},
        ERASURE_WIPED_TABLES,
        ERASURE_EXCLUDED_TABLES,
    )
    assert gaps["neither wiped nor excluded"] == ["new_table_with_pii_erased_at"]
    assert _decision_gaps({"a"}, {"a"}, {"a"})["both wiped and excluded"] == ["a"]
    assert _decision_gaps({"a"}, {"a", "b"}, set())["decided but not in the catalog"] == ["b"]


async def test_the_platform_role_can_write_every_erased_state(proof: Proof) -> None:
    """Every table with ``pii_erased_at`` must be erasable by the worker role (ADR-007 section 11)."""
    rows = await proof.superuser.fetch(
        """
        SELECT c.relname,
               has_column_privilege('arohha_platform', c.oid, 'pii_erased_at', 'UPDATE') AS can_write
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        JOIN pg_attribute AS a ON a.attrelid = c.oid AND a.attname = 'pii_erased_at' AND NOT a.attisdropped
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
        ORDER BY c.relname
        """
    )
    blocked = sorted(row["relname"] for row in rows if not row["can_write"])
    print(f"\ntables with an erased state: {len(rows)}; not writable by the platform role: {blocked}")
    assert len(rows) >= 12
    assert blocked == [], "the erasure worker must be able to write every erased state"


async def test_the_runtime_role_cannot_destroy_a_key(proof: Proof) -> None:
    store = proof.store
    world = proof.tenant_a
    principal = await store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)

    async def try_to_destroy() -> None:
        async with proof.app.transaction():
            await proof.app.execute(
                "SELECT set_config('app.current_tenant_id', $1, true)", str(world.tenant_id)
            )
            await proof.app.execute(
                "UPDATE data_principal_keys SET wrapped_key = NULL, status = 'DESTROYED', destroyed_at = now() "
                "WHERE data_principal_key_id = $1",
                principal.data_principal_key_id,
            )

    with pytest.raises(asyncpg.PostgresError) as caught:
        await try_to_destroy()
    assert caught.value.sqlstate == INSUFFICIENT_PRIVILEGE


# --------------------------------------------------------------------------------------------
# SC-269, RT2-04: a call in progress is never reached by an erasure older than the call
# --------------------------------------------------------------------------------------------


async def _requested_and_scheduled(
    proof: Proof, world: seed.World, principal: Principal, at: dt.datetime
) -> tuple[uuid.UUID, dt.datetime]:
    """An erasure request raised and scheduled at ``at``. Returns (request_id, destroy_at)."""
    request_id = await proof.store.request_erasure(
        proof.app,
        world.tenant_id,
        principal.data_principal_key_id,
        request_source="DATA_PRINCIPAL",
        requested_at=at,
    )
    destroy_at = await proof.store.schedule_erasure(proof.platform, world.tenant_id, request_id, now=at)
    return request_id, destroy_at


async def _key_status(proof: Proof, principal: Principal) -> asyncpg.Record:
    return await _one_row(
        proof.superuser,
        """
        SELECT status, wrapped_key IS NOT NULL AS has_key, phone_lookup_hash IS NOT NULL AS has_hash
        FROM data_principal_keys WHERE data_principal_key_id = $1
        """,
        principal.data_principal_key_id,
    )


async def _request_status(proof: Proof, request_id: uuid.UUID) -> str:
    status: str = await proof.superuser.fetchval(
        "SELECT status FROM dpdp_erasure_requests WHERE request_id = $1", request_id
    )
    return status


@pytest.mark.parametrize("live_status", ["RINGING", "IN_PROGRESS"])
async def test_a_returning_callers_call_in_progress_and_what_hangs_off_it_are_not_reached(
    proof: Proof, live_status: str
) -> None:
    """SC-269, RT2-04: the new principal has no consent row yet, so the ledger cannot claim the call."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal = await store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    finished = await _append(proof, world, principal, SHARED_NUMBER, at=now)
    request_id, destroy_at = await _requested_and_scheduled(proof, world, principal, now)

    # The same number rings again when the destruction runs. Its principal is new, and the consent
    # row is written only after playout, so nothing on the ledger claims this call yet.
    returning = await store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    assert returning.data_principal_key_id != principal.data_principal_key_id
    live = await _seed_call(
        proof, world, SHARED_NUMBER, status=live_status, recording=False, started_at=destroy_at
    )
    escalation = seed.TABLES["needs_you_escalations"].build(world, seed.unique())
    escalation.update(call_id=live["call_id"], caller_phone=SHARED_NUMBER)
    await seed.insert_row(proof.superuser, "needs_you_escalations", escalation)
    card = seed.TABLES["whatsapp_messages"].build(world, seed.unique())
    card.update(card_type="CUSTOMER_CONFIRMATION", peer_e164=SHARED_NUMBER, call_id=live["call_id"])
    await seed.insert_row(proof.superuser, "whatsapp_messages", card)
    campaign = seed.TABLES["campaigns"].build(world, seed.unique())
    await seed.insert_row(proof.superuser, "campaigns", campaign)
    lead = seed.TABLES["campaign_leads"].build(world, seed.unique())
    lead.update(campaign_id=campaign["campaign_id"], phone_e164=SHARED_NUMBER, call_id=live["call_id"])
    await seed.insert_row(proof.superuser, "campaign_leads", lead)
    # A question raised on a withheld caller's live call, where the caller gave the number aloud.
    withheld_live = await _seed_call(
        proof, world, None, status=live_status, recording=False, started_at=destroy_at
    )
    withheld_question = seed.TABLES["needs_you_escalations"].build(world, seed.unique())
    withheld_question.update(call_id=withheld_live["call_id"], caller_phone=SHARED_NUMBER)
    await seed.insert_row(proof.superuser, "needs_you_escalations", withheld_question)

    receipt = await store.destroy_principal(
        proof.platform,
        world.tenant_id,
        request_id,
        now=destroy_at + dt.timedelta(seconds=1),
        delete_object=proof.objects.delete_object,
    )
    print(
        f"\n{live_status}: wiped {dict(receipt.wiped)}; calls left in progress {receipt.calls_left_in_progress}"
    )
    assert receipt.already_destroyed is False
    assert receipt.calls_left_in_progress == 1, "the number's call in progress is counted"
    assert receipt.wiped["call_sessions"] == 1, "the person's finished call is still reached"
    finished_row = await _one_row(
        proof.superuser,
        "SELECT caller_e164, pii_erased_at FROM call_sessions WHERE call_id = $1",
        finished["call_id"],
    )
    assert finished_row["caller_e164"] is None
    assert finished_row["pii_erased_at"] is not None

    # The call in progress and everything that hangs off it are exactly as they were.
    live_row = await _one_row(
        proof.superuser,
        "SELECT caller_e164, pii_erased_at FROM call_sessions WHERE call_id = $1",
        live["call_id"],
    )
    assert live_row["caller_e164"] == SHARED_NUMBER
    assert live_row["pii_erased_at"] is None
    for question_id in (escalation["escalation_id"], withheld_question["escalation_id"]):
        question = await _one_row(
            proof.superuser,
            "SELECT caller_phone, pii_erased_at FROM needs_you_escalations WHERE escalation_id = $1",
            question_id,
        )
        assert question["caller_phone"] == SHARED_NUMBER, "a question on a live call stays"
        assert question["pii_erased_at"] is None
    card_row = await _one_row(
        proof.superuser,
        "SELECT peer_e164, pii_erased_at FROM whatsapp_messages WHERE message_id = $1",
        card["message_id"],
    )
    assert card_row["peer_e164"] == SHARED_NUMBER
    assert card_row["pii_erased_at"] is None
    lead_row = await _one_row(
        proof.superuser,
        "SELECT phone_e164, pii_erased_at FROM campaign_leads WHERE lead_id = $1",
        lead["lead_id"],
    )
    assert lead_row["phone_e164"] == SHARED_NUMBER
    assert lead_row["pii_erased_at"] is None

    # The returning caller's key is live, and the call's own end-of-call write still works.
    assert (await _key_status(proof, returning))["status"] == "ACTIVE"
    async with tenant_scope(proof.app, world.tenant_id):
        await proof.app.execute(
            """
            UPDATE call_sessions
            SET transcript_redacted = $1::jsonb, call_status = 'COMPLETED_RESOLVED', ended_at = now()
            WHERE call_id = $2
            """,
            seed.json_text([{"speaker": "USER", "text": "end of the live call"}]),
            live["call_id"],
        )
    stored = await proof.superuser.fetchval(
        "SELECT transcript_redacted::text FROM call_sessions WHERE call_id = $1", live["call_id"]
    )
    assert "end of the live call" in stored
    audit_metadata = await proof.superuser.fetchval(
        "SELECT metadata::text FROM audit_logs WHERE tenant_id = $1 AND action = 'DPDP_ERASURE_DESTROYED'",
        world.tenant_id,
    )
    assert '"calls_left_in_progress": 1' in audit_metadata
    print("the live call, its question, card and lead: untouched; its end-of-call write still works")


async def test_the_persons_own_call_in_progress_holds_the_destruction_back_until_it_ends(
    proof: Proof,
) -> None:
    """SC-269: a request cannot close while the person's own call is still running, or its rows stay."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal = await store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    finished = await _append(proof, world, principal, SHARED_NUMBER, at=now)
    live = await _append(
        proof, world, principal, SHARED_NUMBER, at=now + dt.timedelta(seconds=1), status="IN_PROGRESS"
    )
    request_id, destroy_at = await _requested_and_scheduled(proof, world, principal, now)
    done = destroy_at + dt.timedelta(seconds=1)
    deleted: list[str] = []

    async def record_delete(bucket: str, key: str) -> None:
        deleted.append(f"{bucket}/{key}")
        await proof.objects.delete_object(bucket, key)

    with pytest.raises(ErasureCallInProgressError):
        await store.destroy_principal(
            proof.platform, world.tenant_id, request_id, now=done, delete_object=record_delete
        )
    assert deleted == [], "nothing is deleted while the person's own call is in progress"
    key_row = await _key_status(proof, principal)
    assert key_row["has_key"] is True
    assert key_row["status"] == "RESTRICTED"
    assert await _request_status(proof, request_id) == "SCHEDULED"
    live_row = await _one_row(
        proof.superuser,
        "SELECT caller_e164, pii_erased_at FROM call_sessions WHERE call_id = $1",
        live["call_id"],
    )
    assert live_row["caller_e164"] == SHARED_NUMBER, "the call in progress is not reached"
    assert live_row["pii_erased_at"] is None
    print("\nperson's own call in progress: destruction refused, nothing changed, request stays SCHEDULED")

    # The call ends. The retry now reaches it, and the request closes with nothing left behind.
    await proof.superuser.execute(
        "UPDATE call_sessions SET call_status = 'COMPLETED_RESOLVED', ended_at = $1 WHERE call_id = $2",
        done,
        live["call_id"],
    )
    receipt = await store.destroy_principal(
        proof.platform, world.tenant_id, request_id, now=done, delete_object=record_delete
    )
    assert receipt.already_destroyed is False
    assert receipt.wiped["call_sessions"] == 2
    assert len(deleted) == receipt.recordings_deleted + receipt.audio_slices_deleted
    assert await _request_status(proof, request_id) == "DESTROYED"
    left = await proof.superuser.fetchval(
        "SELECT count(*) FROM call_sessions WHERE call_id = ANY($1::uuid[]) AND caller_e164 IS NOT NULL",
        [finished["call_id"], live["call_id"]],
    )
    assert left == 0
    print(
        f"after the call ended, the retry wiped {receipt.wiped['call_sessions']} calls and closed the request"
    )


async def test_a_call_in_progress_on_the_number_older_than_the_request_also_holds_it_back(
    proof: Proof,
) -> None:
    """A call on this number that started before the request can only be this person's own."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal = await store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    await _append(proof, world, principal, SHARED_NUMBER, at=now)
    earlier_call = await _seed_call(
        proof,
        world,
        SHARED_NUMBER,
        status="IN_PROGRESS",
        recording=False,
        started_at=now - dt.timedelta(minutes=5),
    )
    request_id, destroy_at = await _requested_and_scheduled(proof, world, principal, now)
    with pytest.raises(ErasureCallInProgressError):
        await store.destroy_principal(
            proof.platform,
            world.tenant_id,
            request_id,
            now=destroy_at + dt.timedelta(seconds=1),
            delete_object=proof.objects.delete_object,
        )
    row = await _one_row(
        proof.superuser,
        "SELECT caller_e164, pii_erased_at FROM call_sessions WHERE call_id = $1",
        earlier_call["call_id"],
    )
    assert row["caller_e164"] == SHARED_NUMBER
    assert row["pii_erased_at"] is None
    assert await _request_status(proof, request_id) == "SCHEDULED"


async def test_an_already_destroyed_key_is_not_held_back_by_a_call_in_progress(proof: Proof) -> None:
    """A second request for a destroyed key closes at once, whatever its rows look like now."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal = await store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    row = await _append(proof, world, principal, SHARED_NUMBER, at=now)
    first, destroy_at = await _requested_and_scheduled(proof, world, principal, now)
    done = destroy_at + dt.timedelta(seconds=1)
    await store.destroy_principal(
        proof.platform, world.tenant_id, first, now=done, delete_object=proof.objects.delete_object
    )
    second = await store.request_erasure(
        proof.app,
        world.tenant_id,
        principal.data_principal_key_id,
        request_source="TENANT_OWNER",
        requested_at=now,
    )
    await store.schedule_erasure(proof.platform, world.tenant_id, second, now=now)
    # The ledger still links this row to the principal. Mark it as if it were in progress again.
    await proof.superuser.execute(
        "UPDATE call_sessions SET call_status = 'IN_PROGRESS', ended_at = NULL WHERE call_id = $1",
        row["call_id"],
    )
    receipt = await store.destroy_principal(
        proof.platform, world.tenant_id, second, now=done, delete_object=proof.objects.delete_object
    )
    assert receipt.already_destroyed is True
    assert receipt.wiped == {}
    assert await _request_status(proof, second) == "DESTROYED"


# --------------------------------------------------------------------------------------------
# SC-268, RT2-03: VERIFIED is set only after the ADR-007 section 6 step 6 checks pass
# --------------------------------------------------------------------------------------------


async def _destroyed_person(
    proof: Proof, world: seed.World, number: str, now: dt.datetime
) -> tuple[Principal, uuid.UUID, dt.datetime]:
    """A person with two finished calls, erased through the real workflow."""
    principal = await proof.store.principal_for_number(proof.app, world.tenant_id, number)
    await _append(proof, world, principal, number, at=now)
    await _append(proof, world, principal, number, at=now + dt.timedelta(seconds=1))
    request_id, destroy_at = await _requested_and_scheduled(proof, world, principal, now)
    await proof.store.destroy_principal(
        proof.platform,
        world.tenant_id,
        request_id,
        now=destroy_at + dt.timedelta(seconds=1),
        delete_object=proof.objects.delete_object,
    )
    return principal, request_id, destroy_at


async def _break_the_chain(proof: Proof, tenant_id: uuid.UUID, purpose: str) -> None:
    """Edit every ledger row of the tenant as the superuser, past the immutability trigger."""
    await proof.superuser.execute(
        "ALTER TABLE dpdp_consent_audit_ledger DISABLE TRIGGER trg_consent_immutable"
    )
    try:
        await proof.superuser.execute(
            "UPDATE dpdp_consent_audit_ledger SET consent_purpose = $2 WHERE tenant_id = $1",
            tenant_id,
            purpose,
        )
    finally:
        await proof.superuser.execute(
            "ALTER TABLE dpdp_consent_audit_ledger ENABLE ALWAYS TRIGGER trg_consent_immutable"
        )


async def _audit_rows(
    proof: Proof, tenant_id: uuid.UUID, action: str, target_id: uuid.UUID
) -> list[asyncpg.Record]:
    return await proof.superuser.fetch(
        """
        SELECT actor_kind, target_kind, metadata::text AS metadata
        FROM audit_logs WHERE tenant_id = $1 AND action = $2 AND target_id = $3
        ORDER BY created_at
        """,
        tenant_id,
        action,
        str(target_id),
    )


async def test_verification_runs_every_check_and_writes_the_audit_row(proof: Proof) -> None:
    """SC-268: a real destruction, then the real checks, then VERIFIED and exactly one audit row."""
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal, request_id, destroy_at = await _destroyed_person(proof, world, SHARED_NUMBER, now)

    report = await proof.store.mark_verified(
        proof.platform, world.tenant_id, request_id, now=destroy_at + dt.timedelta(seconds=2)
    )
    print(f"\nverified: {report}")
    assert report.request_id == request_id
    assert report.data_principal_key_id == principal.data_principal_key_id
    assert report.sample_consent_id is not None, "a real row of this principal was the sample"
    assert report.chain_rows_checked == 2
    sample_owner = await proof.superuser.fetchval(
        "SELECT data_principal_key_id FROM dpdp_consent_audit_ledger WHERE consent_id = $1",
        report.sample_consent_id,
    )
    assert sample_owner == principal.data_principal_key_id

    final = await _one_row(
        proof.superuser,
        "SELECT status, verified_at FROM dpdp_erasure_requests WHERE request_id = $1",
        request_id,
    )
    assert final["status"] == "VERIFIED"
    assert final["verified_at"] is not None

    rows = await _audit_rows(proof, world.tenant_id, "DPDP_ERASURE_VERIFIED", request_id)
    assert len(rows) == 1
    assert rows[0]["actor_kind"] == "SERVICE"
    assert rows[0]["target_kind"] == "dpdp_erasure_request"
    assert '"failed_checks": []' in rows[0]["metadata"]
    assert SHARED_NUMBER not in rows[0]["metadata"]
    assert SHARED_NUMBER.lstrip("+") not in rows[0]["metadata"]
    failed = await _audit_rows(proof, world.tenant_id, "DPDP_ERASURE_VERIFICATION_FAILED", request_id)
    assert failed == [], "a passing verification leaves no failure on the record"
    print(f"request status: {final['status']}; audit row: {rows[0]['metadata']}")


async def test_a_broken_chain_leaves_the_request_unverified_and_says_why(proof: Proof) -> None:
    """SC-268: the Red-Team's scenario. The status stays DESTROYED and the reason is on the record."""
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    _, request_id, destroy_at = await _destroyed_person(proof, world, SHARED_NUMBER, now)
    await _break_the_chain(proof, world.tenant_id, "CALL_LAB_TEST")
    assert not (await proof.store.verify_tenant_chain(proof.platform, world.tenant_id)).ok

    with pytest.raises(ErasureVerificationError) as caught:
        await proof.store.mark_verified(
            proof.platform, world.tenant_id, request_id, now=destroy_at + dt.timedelta(seconds=2)
        )
    print(f"\nrefused: {caught.value}")
    assert any("chain does not verify" in failure for failure in caught.value.failures)
    final = await _one_row(
        proof.superuser,
        "SELECT status, verified_at FROM dpdp_erasure_requests WHERE request_id = $1",
        request_id,
    )
    assert final["status"] == "DESTROYED"
    assert final["verified_at"] is None
    failed = await _audit_rows(proof, world.tenant_id, "DPDP_ERASURE_VERIFICATION_FAILED", request_id)
    assert len(failed) == 1, "the reason is on the record"
    assert "chain does not verify" in failed[0]["metadata"]
    assert await _audit_rows(proof, world.tenant_id, "DPDP_ERASURE_VERIFIED", request_id) == []
    assert SHARED_NUMBER not in failed[0]["metadata"]

    # Repair the chain (restore the original value). A retry now passes: the request was only ever
    # withheld, never finished wrongly.
    await _break_the_chain(proof, world.tenant_id, "INBOUND_SERVICE_ENQUIRY")
    report = await proof.store.mark_verified(
        proof.platform, world.tenant_id, request_id, now=destroy_at + dt.timedelta(seconds=3)
    )
    assert report.chain_rows_checked == 2
    assert await _request_status(proof, request_id) == "VERIFIED"
    assert len(await _audit_rows(proof, world.tenant_id, "DPDP_ERASURE_VERIFIED", request_id)) == 1


async def test_a_key_that_still_exists_leaves_the_request_unverified(proof: Proof) -> None:
    """SC-268: a request forced to DESTROYED while the key is alive must not become VERIFIED."""
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal = await proof.store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    await _append(proof, world, principal, SHARED_NUMBER, at=now)
    request_id, destroy_at = await _requested_and_scheduled(proof, world, principal, now)
    await proof.superuser.execute(
        "UPDATE dpdp_erasure_requests SET status = 'DESTROYED', destroyed_at = $1 WHERE request_id = $2",
        destroy_at,
        request_id,
    )
    with pytest.raises(ErasureVerificationError) as caught:
        await proof.store.mark_verified(
            proof.platform, world.tenant_id, request_id, now=destroy_at + dt.timedelta(seconds=2)
        )
    print(f"\nrefused: {caught.value.failures}")
    assert "the principal's key has not been destroyed" in caught.value.failures
    assert "the sample ledger row still decrypts" in caught.value.failures
    assert await _request_status(proof, request_id) == "DESTROYED"
    failed = await _audit_rows(proof, world.tenant_id, "DPDP_ERASURE_VERIFICATION_FAILED", request_id)
    assert len(failed) == 1
    assert "still decrypts" in failed[0]["metadata"]


async def test_no_audit_row_means_no_verified_status(proof: Proof) -> None:
    """SC-268: the audit row and the status change stand or fall together."""
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    _, request_id, destroy_at = await _destroyed_person(proof, world, SHARED_NUMBER, now)
    await proof.superuser.execute("REVOKE INSERT ON audit_logs FROM arohha_platform")
    with pytest.raises(asyncpg.PostgresError) as caught:
        await proof.store.mark_verified(
            proof.platform, world.tenant_id, request_id, now=destroy_at + dt.timedelta(seconds=2)
        )
    assert caught.value.sqlstate == INSUFFICIENT_PRIVILEGE
    final = await _one_row(
        proof.superuser,
        "SELECT status, verified_at FROM dpdp_erasure_requests WHERE request_id = $1",
        request_id,
    )
    assert final["status"] == "DESTROYED"
    assert final["verified_at"] is None


async def test_a_request_is_verified_only_when_destroyed_and_only_once(proof: Proof) -> None:
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal = await proof.store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    await _append(proof, world, principal, SHARED_NUMBER, at=now)
    request_id, destroy_at = await _requested_and_scheduled(proof, world, principal, now)

    with pytest.raises(ErasureRequestError):
        await proof.store.mark_verified(proof.platform, world.tenant_id, request_id, now=destroy_at)
    assert await _audit_rows(proof, world.tenant_id, "DPDP_ERASURE_VERIFIED", request_id) == []

    done = destroy_at + dt.timedelta(seconds=1)
    await proof.store.destroy_principal(
        proof.platform, world.tenant_id, request_id, now=done, delete_object=proof.objects.delete_object
    )
    await proof.store.mark_verified(proof.platform, world.tenant_id, request_id, now=done)
    with pytest.raises(ErasureRequestError):
        await proof.store.mark_verified(proof.platform, world.tenant_id, request_id, now=done)
    assert len(await _audit_rows(proof, world.tenant_id, "DPDP_ERASURE_VERIFIED", request_id)) == 1


async def test_concurrent_verification_verifies_once_and_writes_one_audit_row(proof: Proof) -> None:
    """Two workers racing on one request: the row lock makes exactly one of them do the work."""
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    _, request_id, destroy_at = await _destroyed_person(proof, world, SHARED_NUMBER, now)
    credentials = stack_access.read_stack_credentials()
    second = await stack_access.connect_as(credentials, "arohha_platform", proof.name)
    try:
        results = await asyncio.gather(
            proof.store.mark_verified(
                proof.platform, world.tenant_id, request_id, now=destroy_at + dt.timedelta(seconds=2)
            ),
            proof.store.mark_verified(
                second, world.tenant_id, request_id, now=destroy_at + dt.timedelta(seconds=2)
            ),
            return_exceptions=True,
        )
    finally:
        await second.close()
    verified = [result for result in results if isinstance(result, ErasureVerification)]
    refused = [result for result in results if isinstance(result, ErasureRequestError)]
    print(f"\nconcurrent verification: {len(verified)} verified, {len(refused)} refused")
    assert len(verified) == 1
    assert len(refused) == 1
    assert await _request_status(proof, request_id) == "VERIFIED"
    assert len(await _audit_rows(proof, world.tenant_id, "DPDP_ERASURE_VERIFIED", request_id)) == 1


async def test_a_principal_with_no_ledger_row_is_verified_on_the_key_alone(proof: Proof) -> None:
    """ADR-007 section 10: with no ciphertext there is no sample row. The key check still runs."""
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal = await proof.store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    request_id, destroy_at = await _requested_and_scheduled(proof, world, principal, now)
    await proof.store.destroy_principal(
        proof.platform,
        world.tenant_id,
        request_id,
        now=destroy_at + dt.timedelta(seconds=1),
        delete_object=proof.objects.delete_object,
    )
    report = await proof.store.mark_verified(
        proof.platform, world.tenant_id, request_id, now=destroy_at + dt.timedelta(seconds=2)
    )
    assert report.sample_consent_id is None
    assert report.chain_rows_checked == 0
    rows = await _audit_rows(proof, world.tenant_id, "DPDP_ERASURE_VERIFIED", request_id)
    assert len(rows) == 1
    assert '"sample_consent_id": null' in rows[0]["metadata"]


# --------------------------------------------------------------------------------------------
# SC-269, RT2-06: a restricted person is readable only through the compliance path
# --------------------------------------------------------------------------------------------


async def _restricted_person(
    proof: Proof, world: seed.World, now: dt.datetime
) -> tuple[Principal, uuid.UUID]:
    """A person with one consent row and an erasure request scheduled. Returns (principal, consent_id)."""
    principal = await proof.store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    row = await _append(proof, world, principal, SHARED_NUMBER, at=now)
    await _requested_and_scheduled(proof, world, principal, now)
    return principal, row["consent_id"]


async def _read_audit_rows(
    proof: Proof, tenant_id: uuid.UUID, action: str, consent_id: uuid.UUID
) -> list[asyncpg.Record]:
    return await proof.superuser.fetch(
        """
        SELECT actor_kind, actor_user_id, reason, target_id, metadata::text AS metadata
        FROM audit_logs
        WHERE tenant_id = $1 AND action = $2 AND target_id = $3
        ORDER BY created_at
        """,
        tenant_id,
        action,
        str(consent_id),
    )


async def test_a_restricted_read_needs_the_compliance_role_and_leaves_an_audit_row(proof: Proof) -> None:
    """ADR-007 section 6, step 2: decryption only through the compliance role, with a reason, audited."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal, consent_id = await _restricted_person(proof, world, now)
    staff_member: uuid.UUID = world.pk("users_rbac")

    with pytest.raises(PrincipalRestrictedError):
        await store.read_phone(proof.app, world.tenant_id, consent_id)

    number = await store.read_restricted_phone(
        proof.platform,
        world.tenant_id,
        consent_id,
        reason="Synthetic reason: data principal asked for a copy of the record, ticket 4521",
        actor_user_id=staff_member,
    )
    assert number == SHARED_NUMBER
    rows = await _read_audit_rows(proof, world.tenant_id, "DPDP_RESTRICTED_READ", consent_id)
    assert len(rows) == 1
    assert rows[0]["actor_kind"] == "USER"
    assert rows[0]["actor_user_id"] == staff_member
    assert rows[0]["reason"] == "Synthetic reason: data principal asked for a copy of the record, ticket 4521"
    assert SHARED_NUMBER not in rows[0]["metadata"]
    assert str(principal.data_principal_key_id) in rows[0]["metadata"]
    assert '"key_status": "RESTRICTED"' in rows[0]["metadata"]
    print(f"\nrestricted read: number returned, one audit row: {rows[0]['metadata']}")


async def test_the_runtime_role_cannot_use_the_compliance_path(proof: Proof) -> None:
    """SC-269: the role is checked against the real connection, so a flag or a reason cannot help."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    _, consent_id = await _restricted_person(proof, world, now)
    with pytest.raises(ComplianceRoleRequiredError):
        await store.read_restricted_phone(proof.app, world.tenant_id, consent_id, reason="Synthetic reason")
    assert await _read_audit_rows(proof, world.tenant_id, "DPDP_RESTRICTED_READ", consent_id) == []
    refused = await _read_audit_rows(proof, world.tenant_id, "DPDP_RESTRICTED_READ_REFUSED", consent_id)
    assert len(refused) == 1, "the attempt is on the record"
    assert '"role": "arohha_app"' in refused[0]["metadata"]


@pytest.mark.parametrize("role", ["arohha_app", "arohha_platform"])
async def test_the_old_flag_no_longer_opens_anything_for_any_role(proof: Proof, role: str) -> None:
    """SC-269, RT2-06: ``allow_restricted`` returns no number and leaves the attempt on the record."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    _, consent_id = await _restricted_person(proof, world, now)
    connection = proof.app if role == "arohha_app" else proof.platform

    result = await store.read_phone(connection, world.tenant_id, consent_id, allow_restricted=True)
    assert result is None, "the flag returns no number"
    refused = await _read_audit_rows(proof, world.tenant_id, "DPDP_RESTRICTED_READ_REFUSED", consent_id)
    assert len(refused) == 1
    assert f'"role": "{role}"' in refused[0]["metadata"]
    assert "allow_restricted" in refused[0]["metadata"]

    # Without the flag the refusal is the exception it has always been.
    with pytest.raises(PrincipalRestrictedError):
        await store.read_phone(connection, world.tenant_id, consent_id)


@pytest.mark.parametrize(
    "reason",
    [
        "",
        "   \n\t ",
        None,
        "short",
        "x" * 301,
        "+91 98765 43210",
        "919876543210",
        "called from 98765-43210 about this",
        "ticket for ९८७६५४३२१०",
        "nine eight seven six five four three two one zero",
    ],
    ids=[
        "empty",
        "blank",
        "none",
        "too-short",
        "too-long",
        "e164-spaced",
        "digits",
        "digits-hyphen",
        "devanagari-digits",
        "spelled-out",
    ],
)
async def test_a_restricted_read_is_refused_without_a_usable_reason(proof: Proof, reason: Any) -> None:
    """SC-269, SC-271: a reason is required and cannot carry a phone number into the audit log."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    _, consent_id = await _restricted_person(proof, world, now)
    with pytest.raises(RestrictedReadReasonError):
        await store.read_restricted_phone(proof.platform, world.tenant_id, consent_id, reason=reason)
    assert await _read_audit_rows(proof, world.tenant_id, "DPDP_RESTRICTED_READ", consent_id) == []


async def test_no_audit_row_means_no_restricted_read(proof: Proof) -> None:
    """The audit row comes first: when it cannot be written the number is never read."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    _, consent_id = await _restricted_person(proof, world, now)
    await proof.superuser.execute("REVOKE INSERT ON audit_logs FROM arohha_platform")
    with pytest.raises(asyncpg.PostgresError) as caught:
        await store.read_restricted_phone(
            proof.platform, world.tenant_id, consent_id, reason="Synthetic reason"
        )
    assert caught.value.sqlstate == INSUFFICIENT_PRIVILEGE
    assert await _read_audit_rows(proof, world.tenant_id, "DPDP_RESTRICTED_READ", consent_id) == []


async def test_a_restricted_read_after_destruction_finds_no_key(proof: Proof) -> None:
    """Destruction is final: the compliance path cannot read what is gone (and writes no read row)."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal, request_id, _destroy_at = await _destroyed_person(proof, world, SHARED_NUMBER, now)
    consent_id = await proof.superuser.fetchval(
        "SELECT consent_id FROM dpdp_consent_audit_ledger WHERE data_principal_key_id = $1 LIMIT 1",
        principal.data_principal_key_id,
    )
    assert await _request_status(proof, request_id) == "DESTROYED"
    with pytest.raises(PrincipalKeyDestroyedError):
        await store.read_restricted_phone(
            proof.platform, world.tenant_id, consent_id, reason="Synthetic reason"
        )
    assert await _read_audit_rows(proof, world.tenant_id, "DPDP_RESTRICTED_READ", consent_id) == []


async def test_the_compliance_path_also_reads_an_active_principal_and_records_it(proof: Proof) -> None:
    """Reading an active number this way is stricter than the ordinary path, so it stays allowed."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    principal = await store.principal_for_number(proof.app, world.tenant_id, SHARED_NUMBER)
    row = await _append(proof, world, principal, SHARED_NUMBER, at=now)
    number = await store.read_restricted_phone(
        proof.platform, world.tenant_id, row["consent_id"], reason="Synthetic reason: active principal"
    )
    assert number == SHARED_NUMBER
    rows = await _read_audit_rows(proof, world.tenant_id, "DPDP_RESTRICTED_READ", row["consent_id"])
    assert len(rows) == 1
    assert '"key_status": "ACTIVE"' in rows[0]["metadata"]
    assert rows[0]["actor_kind"] == "SERVICE"


async def test_a_withheld_callers_row_returns_nothing_and_writes_no_audit_row(proof: Proof) -> None:
    """There is no person's number on a withheld row, so there is nothing to read or record."""
    store = proof.store
    world = proof.tenant_a
    now = _now().replace(microsecond=0)
    row = await _append(proof, world, None, None, at=now)
    result = await store.read_restricted_phone(
        proof.platform, world.tenant_id, row["consent_id"], reason="Synthetic reason"
    )
    assert result is None
    assert await _read_audit_rows(proof, world.tenant_id, "DPDP_RESTRICTED_READ", row["consent_id"]) == []
