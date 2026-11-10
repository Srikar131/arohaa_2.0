"""Consent ledger and erasure attacks on real PostgreSQL 16 (Red-Team Part 2, scope item 4).

Requirements: ADR-007 sections 5, 6, 7, 9 and 10, SC-040, SC-207, SC-265, Doc 06 section 4.3.
Consent rows are written as the real runtime role and erasure runs as the real platform role, with
the local key-service and object-storage stand-ins (MOCK_PROVIDER_NOT_FOR_PROD). All data is synthetic.

The point of the sweep test is the brief's question: erase a person, then look at every column of
every tenant table, not just the ones the decision table names.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import asyncpg
import pytest
import pytest_asyncio
import seed
from compliance.consent_ledger import (
    PhoneDecryptionError,
    phone_lookup_hash,
    tenant_chain_key,
    tenant_lookup_key,
    verify_chain,
)
from compliance.consent_store import (
    ERASURE_EXCLUDED_TABLES,
    ERASURE_FLOOR,
    ERASURE_WIPED_TABLES,
    ConsentStore,
    Principal,
    PrincipalKeyDestroyedError,
    PrincipalRestrictedError,
)
from mocks.key_management import LocalKmsMock
from mocks.object_storage import LocalObjectStorageMock

from arohha_contracts.providers import ProviderRejectedError, PutObjectRequest

pytestmark = [pytest.mark.stack, pytest.mark.asyncio(loop_scope="session")]

RECORDING_BUCKET = "arohha-rt2-vault"
UPLOAD_BUCKET = "arohha-rt2-uploads"
SYNTHETIC_KMS_KEY = "arn:aws:kms:ap-south-1:000000000000:key/rt2"
FLOOR_MARGIN = dt.timedelta(seconds=1)

# SC-265 names these as surviving a caller's erasure until Wave 1.
RULED_SURVIVORS = {
    ("call_sessions", "call_objective"),
    ("call_sessions", "structured_output_schema"),
    ("call_sessions", "missed_call_whatsapp_bridge"),
    ("needs_you_escalations", "owner_response_text"),
    ("recipient_preferences", "consent_reference"),
    ("idempotency_keys", "response_body"),
}
# Free-text columns that survive the erasure too, and that SC-265, ADR-007 section 5 and section 9 do not mention.
# They are characterised here, not accepted: the report asks for a ruling. Finding it in this list keeps the
# sweep below from passing silently if a NEW survivor appears.
UNRULED_SURVIVORS = {
    ("call_sessions", "webhook_url"),
    ("outbox_events", "last_error"),
    ("webhook_deliveries", "error"),
    ("audit_logs", "target_id"),
    ("audit_logs", "reason"),
    ("audit_logs", "metadata"),
    ("idempotency_keys", "idempotency_key"),
    ("dpdp_erasure_requests", "rejection_reason"),
}


@dataclass
class Harness:
    superuser: asyncpg.Connection
    app: asyncpg.Connection
    platform: asyncpg.Connection
    pool: asyncpg.Pool
    store: ConsentStore
    kms: LocalKmsMock
    objects: LocalObjectStorageMock
    lookup_master: bytes
    chain_master: bytes


@dataclass
class Planted:
    principal: Principal
    number: str
    digits: str
    name: str
    marker: str
    call_ids: list[uuid.UUID] = field(default_factory=list)
    objects: list[tuple[str, str]] = field(default_factory=list)
    rows: dict[str, list[uuid.UUID]] = field(default_factory=dict)

    def add(self, table: str, key: uuid.UUID) -> None:
        self.rows.setdefault(table, []).append(key)


@pytest_asyncio.fixture(loop_scope="session")
async def harness(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> AsyncIterator[Harness]:
    await seed.ensure_global_rows(superuser)
    kms = LocalKmsMock()
    key = kms.create_key()
    lookup_master = b"R" * 32
    chain_master = b"T" * 32
    yield Harness(
        superuser=superuser,
        app=app_connection,
        platform=platform_connection,
        pool=platform_pool,
        store=ConsentStore(kms, key, lookup_master=lookup_master, chain_master=chain_master),
        kms=kms,
        objects=LocalObjectStorageMock(),
        lookup_master=lookup_master,
        chain_master=chain_master,
    )


async def new_world(harness: Harness) -> seed.World:
    world = seed.World(tenant_id=uuid.uuid4())
    number = seed.unique()
    for table in (
        "tenants",
        "users_rbac",
        "tenant_fact_graphs",
        "campaigns",
        "enterprise_mcp_tools",
        "webhook_endpoints",
    ):
        row = seed.TABLES[table].build(world, number)
        await seed.insert_row(harness.superuser, table, row)
        world.rows[table] = row
    return world


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(microsecond=0)


async def store_object(harness: Harness, bucket: str, key: str) -> None:
    await harness.objects.put_object(
        PutObjectRequest(bucket=bucket, key=key, body=b"synthetic", kms_key_id=SYNTHETIC_KMS_KEY)
    )


async def object_exists(harness: Harness, bucket: str, key: str) -> bool:
    try:
        await harness.objects.head_object(bucket, key)
    except ProviderRejectedError:
        return False
    return True


async def plant_call(
    harness: Harness,
    world: seed.World,
    planted: Planted,
    *,
    status: str,
    at: dt.datetime,
    with_consent: bool,
) -> uuid.UUID:
    """One call carrying this person's number, name and words in every column that can hold them."""
    h = harness
    number, digits, name, marker = planted.number, planted.digits, planted.name, planted.marker
    call: dict[str, Any] = seed.TABLES["call_sessions"].build(world, seed.unique())
    call_id: uuid.UUID = call["call_id"]
    recording_key = f"rec/{world.tenant_id}/{call_id}/{digits}.wav"
    await store_object(h, RECORDING_BUCKET, recording_key)
    planted.objects.append((RECORDING_BUCKET, recording_key))
    call.update(
        caller_e164=number,
        sip_diversion_e164=number,
        call_status=status,
        recording_s3_uri=f"s3://{RECORDING_BUCKET}/{recording_key}",
        transcript_redacted=json.dumps([{"speaker": "USER", "text": f"{name} {digits} {marker}"}]),
        structured_extraction=json.dumps({"name": name, "callback": number, "note": marker}),
        dynamic_session_facts=json.dumps({"customer_name": name, "phone": number}),
        call_objective=f"Remind {name} on {number} about {marker}",
        structured_output_schema=json.dumps({"contact": name}),
        missed_call_whatsapp_bridge=json.dumps({"to": number}),
        webhook_url=f"https://crm.example.invalid/hook?caller={digits}",
    )
    await seed.insert_row(h.superuser, "call_sessions", call)
    world.rows["call_sessions"] = call  # the seed factories below read their parent rows from the world
    planted.call_ids.append(call_id)
    planted.add("call_sessions", call_id)

    n = seed.unique()
    escalation = seed.TABLES["needs_you_escalations"].build(world, n)
    escalation.update(
        call_id=call_id,
        caller_phone=number,
        unverified_question_transcript=f"{name} asks about {marker}",
        unverified_question_summary=f"Question from {name}",
        owner_response_text=f"Told {name} on {number} about {marker}",
    )
    await seed.insert_row(h.superuser, "needs_you_escalations", escalation)
    planted.add("needs_you_escalations", escalation["escalation_id"])

    message = seed.TABLES["whatsapp_messages"].build(world, n)
    message.update(
        card_type="CUSTOMER_CONFIRMATION",
        peer_e164=number,
        call_id=call_id,
        payload=json.dumps({"text": f"Hello {name}, about {marker}", "to": number}),
    )
    await seed.insert_row(h.superuser, "whatsapp_messages", message)
    planted.add("whatsapp_messages", message["message_id"])

    event = seed.TABLES["outbox_events"].build(world, n)
    event.update(
        payload=json.dumps(
            {"data": {"call_id": f"call_{call_id.hex}", "from_number": number, "transcript": marker}}
        ),
        last_error=f"webhook refused for {digits} {marker}",
    )
    await seed.insert_row(h.superuser, "outbox_events", event)
    world.rows["outbox_events"] = event
    planted.add("outbox_events", event["event_id"])

    delivery = seed.TABLES["webhook_deliveries"].build(world, n)
    delivery.update(
        webhook_endpoint_id=world.pk("webhook_endpoints"),
        event_id=event["event_id"],
        error=f"HTTP 500 for {digits} {marker}",
    )
    await seed.insert_row(h.superuser, "webhook_deliveries", delivery)

    invocation = seed.TABLES["mcp_tool_invocations"].build(world, n)
    invocation.update(
        call_id=call_id,
        tool_id=world.pk("enterprise_mcp_tools"),
        request_redacted=json.dumps({"phone": number, "note": marker}),
        response_mapped=json.dumps({"booking_for": name}),
    )
    await seed.insert_row(h.superuser, "mcp_tool_invocations", invocation)
    planted.add("mcp_tool_invocations", invocation["invocation_id"])

    slice_key = f"slices/{world.tenant_id}/{call_id}/{n}.wav"
    await store_object(h, RECORDING_BUCKET, slice_key)
    planted.objects.append((RECORDING_BUCKET, slice_key))
    sample = seed.TABLES["prosody_finetune_dataset"].build(world, n)
    sample.update(
        source_call_id=call_id,
        original_ai_text=f"{name} {marker}",
        corrected_prosody_markup=f"<say>{name}</say>",
        audio_slice_s3_uri=f"s3://{RECORDING_BUCKET}/{slice_key}",
    )
    await seed.insert_row(h.superuser, "prosody_finetune_dataset", sample)
    planted.add("prosody_finetune_dataset", sample["sample_id"])

    if with_consent:
        await h.store.append_consent(
            h.app,
            world.tenant_id,
            principal=planted.principal,
            e164=number,
            call_id=call_id,
            direction="INBOUND",
            trai_series_used="INBOUND_DEDICATED_DID",
            ai_disclosure_played=True,
            disclosure_timestamp_ms=2480,
            consent_purpose="INBOUND_SERVICE_ENQUIRY",
            retention_expires_at=at + ERASURE_FLOOR,
            created_at=at,
        )
    return call_id


async def plant_person(
    harness: Harness, world: seed.World, *, number: str, name: str, marker: str, at: dt.datetime
) -> Planted:
    """Two consented calls and a missed call, a lead, a lead file, a preference row and free text."""
    h = harness
    digits = number.lstrip("+")
    principal = await h.store.principal_for_number(h.app, world.tenant_id, number)
    planted = Planted(principal=principal, number=number, digits=digits, name=name, marker=marker)
    await plant_call(h, world, planted, status="COMPLETED_RESOLVED", at=at, with_consent=True)
    await plant_call(
        h, world, planted, status="ESCALATED_NEEDS_YOU", at=at + dt.timedelta(seconds=1), with_consent=True
    )
    await plant_call(
        h, world, planted, status="NO_ANSWER", at=at + dt.timedelta(seconds=2), with_consent=False
    )

    n = seed.unique()
    upload_key = f"leads/{world.tenant_id}/{digits}.csv"
    await store_object(h, UPLOAD_BUCKET, upload_key)
    planted.objects.append((UPLOAD_BUCKET, upload_key))
    upload = seed.TABLES["uploads"].build(world, n)
    upload.update(
        upload_kind="CAMPAIGN_CSV",
        original_file_name=f"leads-{digits}.csv",
        s3_uri=f"s3://{UPLOAD_BUCKET}/{upload_key}",
        source_url=None,
    )
    await seed.insert_row(h.superuser, "uploads", upload)
    planted.add("uploads", upload["upload_id"])
    campaign = seed.TABLES["campaigns"].build(world, n)
    campaign["lead_file_upload_id"] = upload["upload_id"]
    await seed.insert_row(h.superuser, "campaigns", campaign)
    lead = seed.TABLES["campaign_leads"].build(world, n)
    lead.update(
        campaign_id=campaign["campaign_id"],
        phone_e164=number,
        customer_name=name,
        dynamic_session_facts=json.dumps({"customer_name": name}),
        call_id=planted.call_ids[0],
    )
    await seed.insert_row(h.superuser, "campaign_leads", lead)
    planted.add("campaign_leads", lead["lead_id"])

    preference = seed.TABLES["recipient_preferences"].build(world, n)
    preference.update(
        phone_lookup_hash=phone_lookup_hash(tenant_lookup_key(h.lookup_master, world.tenant_id), number),
        consent_reference=f"REG-{digits}",
    )
    await seed.insert_row(h.superuser, "recipient_preferences", preference)
    planted.add("recipient_preferences", preference["preference_id"])

    audit = seed.TABLES["audit_logs"].build(world, n)
    audit.update(
        target_kind="caller",
        target_id=number,
        reason=f"Support note about {name} {marker}",
        metadata=json.dumps({"caller": number}),
    )
    await seed.insert_row(h.superuser, "audit_logs", audit)

    idempotency = seed.TABLES["idempotency_keys"].build(world, n)
    idempotency.update(idempotency_key=f"outbound-{digits}", response_body=json.dumps({"to": number}))
    await seed.insert_row(h.superuser, "idempotency_keys", idempotency)

    await h.superuser.execute(
        """
        INSERT INTO dpdp_erasure_requests (tenant_id, data_principal_key_id, request_source, status,
                                           rejection_reason)
        VALUES ($1, $2, 'DATA_PRINCIPAL', 'REJECTED', $3)
        """,
        world.tenant_id,
        planted.principal.data_principal_key_id,
        f"Could not confirm identity of {number}",
    )
    return planted


async def erase(harness: Harness, world: seed.World, principal: Principal, at: dt.datetime) -> Any:
    h = harness
    request_id = await h.store.request_erasure(
        h.app,
        world.tenant_id,
        principal.data_principal_key_id,
        request_source="DATA_PRINCIPAL",
        requested_at=at,
    )
    destroy_at = await h.store.schedule_erasure(h.platform, world.tenant_id, request_id, now=at)
    return await h.store.destroy_principal(
        h.platform,
        world.tenant_id,
        request_id,
        now=destroy_at + FLOOR_MARGIN,
        delete_object=h.objects.delete_object,
    )


async def tenant_columns(superuser: asyncpg.Connection) -> list[tuple[str, str]]:
    rows = await superuser.fetch(
        """
        SELECT c.relname::text AS table_name, a.attname::text AS column_name
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        JOIN pg_attribute AS a ON a.attrelid = c.oid
        JOIN pg_type AS t ON t.oid = a.atttypid
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND a.attnum > 0 AND NOT a.attisdropped
          AND t.typname <> 'bytea'
          AND EXISTS (SELECT 1 FROM pg_attribute AS tenant_col
                      WHERE tenant_col.attrelid = c.oid AND tenant_col.attname = 'tenant_id')
        ORDER BY 1, 2
        """
    )
    return [(row["table_name"], row["column_name"]) for row in rows]


async def sweep(
    superuser: asyncpg.Connection, tenant_id: uuid.UUID, needles: list[str]
) -> dict[tuple[str, str], int]:
    """Every column of every tenant table, compared as text. Returns (table, column) -> matching rows."""
    pattern = "|".join(needles)
    found: dict[tuple[str, str], int] = {}
    for table, column in await tenant_columns(superuser):
        count = await superuser.fetchval(
            f'SELECT count(*) FROM public."{table}" WHERE tenant_id = $1 AND "{column}"::text ~ $2',  # noqa: S608
            tenant_id,
            pattern,
        )
        if count:
            found[(table, column)] = count
    return found


async def snapshot(superuser: asyncpg.Connection, planted: Planted) -> dict[str, list[str]]:
    keys_by_table = {
        "call_sessions": "call_id",
        "needs_you_escalations": "escalation_id",
        "campaign_leads": "lead_id",
        "whatsapp_messages": "message_id",
        "outbox_events": "event_id",
        "mcp_tool_invocations": "invocation_id",
        "prosody_finetune_dataset": "sample_id",
        "recipient_preferences": "preference_id",
    }
    result: dict[str, list[str]] = {}
    for table, keys in planted.rows.items():
        if table not in keys_by_table:
            continue
        key_column = keys_by_table[table]
        rows = await superuser.fetch(
            f'SELECT row_to_json(t)::text AS row FROM public."{table}" AS t '  # noqa: S608
            f'WHERE "{key_column}" = ANY($1::uuid[]) ORDER BY "{key_column}"',
            keys,
        )
        assert len(rows) == len(keys), f"{table}: rows disappeared"
        result[table] = [row["row"] for row in rows]
    return result


async def test_erased_persons_data_is_gone_from_every_column_except_what_sc_265_names(
    harness: Harness,
) -> None:
    """Erase person 1. Sweep every column. Anything still there must be on the ruled list, or it is a finding."""
    h = harness
    at = now_utc()
    tenant_a, tenant_b = await new_world(h), await new_world(h)
    number_1, number_2, number_b = (
        "+919100001111",
        "+919100002222",
        "+919100001111",
    )  # B reuses person 1's number

    person_1 = await plant_person(
        h, tenant_a, number=number_1, name="Vedavathi Sweepone", marker="ZZCANARYONE", at=at
    )
    person_2 = await plant_person(
        h, tenant_a, number=number_2, name="Ramya Sweeptwo", marker="ZZCANARYTWO", at=at
    )
    person_b = await plant_person(
        h, tenant_b, number=number_b, name="Vedavathi Sweepone", marker="ZZCANARYONE", at=at
    )

    before_2 = await snapshot(h.superuser, person_2)
    before_b = await snapshot(h.superuser, person_b)

    receipt = await erase(h, tenant_a, person_1.principal, at)
    print(
        f"\nreceipt: wiped {dict(receipt.wiped)}; recordings {receipt.recordings_deleted}; slices {receipt.audio_slices_deleted}; lead files {receipt.lead_files_deleted}"
    )
    assert receipt.already_destroyed is False

    survivors = await sweep(
        h.superuser, tenant_a.tenant_id, [person_1.digits, person_1.name, person_1.marker]
    )
    survivor_set = set(survivors)
    unexpected = survivor_set - RULED_SURVIVORS - UNRULED_SURVIVORS
    missing_expected = RULED_SURVIVORS - survivor_set
    print(
        f"columns checked: {len(await tenant_columns(h.superuser))}; columns where person 1 still appears: {len(survivors)}"
    )
    for column, count in sorted(survivors.items()):
        print(
            f"  survives: {column[0]}.{column[1]} ({count} rows) {'[SC-265]' if column in RULED_SURVIVORS else '[not ruled on]'}"
        )
    assert unexpected == set(), f"survivors nobody has ruled on or characterised: {sorted(unexpected)}"
    assert missing_expected == set(), (
        f"the characterised survivors stopped surviving: {sorted(missing_expected)}"
    )

    # Stored objects: every recording, slice and lead file of person 1 is gone.
    for bucket, key in person_1.objects:
        assert not await object_exists(h, bucket, key), f"not deleted: {bucket}/{key}"
    for bucket, key in [*person_2.objects, *person_b.objects]:
        assert await object_exists(h, bucket, key), f"wrongly deleted: {bucket}/{key}"

    # Everyone else's rows are byte-identical (the second person, and the same number in tenant B).
    assert await snapshot(h.superuser, person_2) == before_2, "person 2's rows changed"
    assert await snapshot(h.superuser, person_b) == before_b, "tenant B's rows changed"

    # The person's number cannot be read back any more.
    consent_row = await h.superuser.fetchval(
        "SELECT consent_id FROM dpdp_consent_audit_ledger WHERE tenant_id = $1 AND data_principal_key_id = $2 LIMIT 1",
        tenant_a.tenant_id,
        person_1.principal.data_principal_key_id,
    )
    with pytest.raises(PrincipalKeyDestroyedError):
        await h.store.read_phone(h.app, tenant_a.tenant_id, consent_row)

    # The chain still verifies on both tenants, and person 2 can still be read.
    assert (await h.store.verify_tenant_chain(h.platform, tenant_a.tenant_id)).ok
    assert (await h.store.verify_tenant_chain(h.platform, tenant_b.tenant_id)).ok
    second_consent = await h.superuser.fetchval(
        "SELECT consent_id FROM dpdp_consent_audit_ledger WHERE tenant_id = $1 AND data_principal_key_id = $2 LIMIT 1",
        tenant_a.tenant_id,
        person_2.principal.data_principal_key_id,
    )
    assert await h.store.read_phone(h.app, tenant_a.tenant_id, second_consent) == number_2


async def test_the_decision_table_matches_the_catalog_independently_of_the_authors_test(
    harness: Harness,
) -> None:
    rows = await harness.superuser.fetch(
        """
        SELECT c.relname::text AS name FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        JOIN pg_attribute AS a ON a.attrelid = c.oid AND a.attname = 'pii_erased_at' AND NOT a.attisdropped
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
        """
    )
    catalog = {row["name"] for row in rows}
    decided = set(ERASURE_WIPED_TABLES) | set(ERASURE_EXCLUDED_TABLES)
    print(f"\ntables with an erased state in the catalog: {len(catalog)}; decided: {len(decided)}")
    assert catalog == decided, (
        f"undecided: {sorted(catalog - decided)}; decided but gone: {sorted(decided - catalog)}"
    )
    assert not set(ERASURE_WIPED_TABLES) & set(ERASURE_EXCLUDED_TABLES)


def _tamper(rows: list[dict[str, Any]], column: str, value: object) -> list[dict[str, Any]]:
    copy = [dict(row) for row in rows]
    copy[1][column] = value
    return copy


async def test_tampering_with_every_field_the_chain_covers_is_detected_after_erasure(
    harness: Harness,
) -> None:
    """ADR-007 section 7: the chain still verifies after erasure, and an edit to any covered field is caught."""
    h = harness
    at = now_utc()
    tenant = await new_world(h)
    person = await plant_person(
        h, tenant, number="+919100003333", name="Chain Person", marker="ZZCHAIN", at=at
    )
    other = await plant_person(
        h, tenant, number="+919100004444", name="Other Person", marker="ZZOTHER", at=at
    )
    await erase(h, tenant, person.principal, at)

    chain = await h.store.fetch_chain(h.platform, tenant.tenant_id)
    assert len(chain) >= 4
    report = await h.store.verify_tenant_chain(h.platform, tenant.tenant_id)
    assert report.ok, report
    assert report.rows_checked == len(chain), report
    key = tenant_chain_key(h.chain_master, tenant.tenant_id)

    # Field by field: what ADR-007 section 7 says the chain covers (and the signature fields themselves).
    edits: dict[str, object] = {
        "consent_id": uuid.uuid4(),
        "tenant_id": uuid.uuid4(),
        "chain_seq": 99,
        "chain_key_version": 2,
        "call_id": uuid.uuid4(),
        "direction": "OUTBOUND",
        "trai_series_used": "1601",
        "dl_template_id": "TPL-TAMPERED",
        "a2p_declaration_ref": "A2P-TAMPERED",
        "ai_disclosure_played": False,
        "disclosure_timestamp_ms": 1,
        "consent_purpose": "PROMOTIONAL_OUTREACH",
        "retention_expires_at": at + dt.timedelta(days=9),
        "created_at": at + dt.timedelta(days=9),
        "data_principal_phone_hash": "f" * 64,
        "prev_signature": "e" * 64,
        "consent_artifact_signature": "d" * 64,
    }
    undetected: list[str] = []
    for column, value in edits.items():
        report = verify_chain(_tamper(chain, column, value), lambda _version: key)
        if report.ok:
            undetected.append(column)
    print(f"\nchain-covered fields tampered one at a time: {len(edits)}; undetected: {undetected}")
    assert undetected == []

    # Reordered and removed rows are caught; only deleting the newest rows is not (ADR-007 section 7).
    assert not verify_chain([chain[0], chain[2], chain[1], *chain[3:]], lambda _v: key).ok
    assert not verify_chain([chain[0], *chain[2:]], lambda _v: key).ok
    # A second person's rows are intact and readable.
    assert await h.store.read_phone(h.app, tenant.tenant_id, _first_consent(chain, other)) == other.number


def _first_consent(chain: list[dict[str, Any]], person: Planted) -> uuid.UUID:
    return next(
        row["consent_id"]
        for row in chain
        if row["data_principal_key_id"] == person.principal.data_principal_key_id
    )


async def test_moving_a_consent_row_to_another_principal_is_detected_by_the_chain(harness: Harness) -> None:
    """ADR-007 section 7: the token is in the chain so nobody can 'move a row to a different person' unnoticed.

    The chain covers the token but not ``data_principal_key_id``, the column erasure and reads use
    to reach the person. Changing that column is an undetected move of the row to someone else.
    """
    h = harness
    at = now_utc()
    tenant = await new_world(h)
    person_1 = await plant_person(
        h, tenant, number="+919100005555", name="Key Person One", marker="ZZKEY1", at=at
    )
    person_2 = await plant_person(
        h, tenant, number="+919100006666", name="Key Person Two", marker="ZZKEY2", at=at
    )

    chain = await h.store.fetch_chain(h.platform, tenant.tenant_id)
    key = tenant_chain_key(h.chain_master, tenant.tenant_id)
    first_of_person_1 = next(
        index
        for index, row in enumerate(chain)
        if row["data_principal_key_id"] == person_1.principal.data_principal_key_id
    )
    moved = [dict(row) for row in chain]
    moved[first_of_person_1]["data_principal_key_id"] = person_2.principal.data_principal_key_id
    report = verify_chain(moved, lambda _version: key)
    print(f"\nrow re-pointed to another principal: chain ok={report.ok}, problems={list(report.problems)}")
    assert not report.ok, (
        "data_principal_key_id is outside the chain: a row can be moved to another principal and "
        "the chain will not notice, which ADR-007 section 7 says it must"
    )


async def test_mark_verified_actually_checks_erasure_before_saying_verified(harness: Harness) -> None:
    """ADR-007 section 6, step 6: VERIFIED requires decryption failing and the chain still verifying."""
    h = harness
    at = now_utc()
    tenant = await new_world(h)
    person = await plant_person(
        h, tenant, number="+919100007777", name="Verified Person", marker="ZZVERIFY", at=at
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

    # Break the chain for real, then see whether the status can still be flipped to VERIFIED.
    await h.superuser.execute("ALTER TABLE dpdp_consent_audit_ledger DISABLE TRIGGER trg_consent_immutable")
    try:
        await h.superuser.execute(
            "UPDATE dpdp_consent_audit_ledger SET consent_purpose = 'CALL_LAB_TEST' WHERE tenant_id = $1",
            tenant.tenant_id,
        )
    finally:
        await h.superuser.execute(
            "ALTER TABLE dpdp_consent_audit_ledger ENABLE ALWAYS TRIGGER trg_consent_immutable"
        )
    assert not (await h.store.verify_tenant_chain(h.platform, tenant.tenant_id)).ok, (
        "the chain really is broken"
    )

    outcome = "refused"
    try:
        await h.store.mark_verified(
            h.platform, tenant.tenant_id, request_id, now=at + ERASURE_FLOOR + dt.timedelta(days=1)
        )
        outcome = "VERIFIED"
    except Exception as error:
        outcome = f"refused: {error}"
    status = await h.superuser.fetchval(
        "SELECT status FROM dpdp_erasure_requests WHERE request_id = $1", request_id
    )
    print(f"\nmark_verified on a tenant whose chain is broken: {outcome}; request status: {status}")
    assert outcome != "VERIFIED", (
        "mark_verified only flips the status: it performs none of the checks ADR-007 section 6 step 6 lists"
    )


async def test_a_restricted_principal_is_only_readable_through_the_compliance_path_with_an_audit_row(
    harness: Harness,
) -> None:
    """ADR-007 section 6, step 2: "Decryption only through the compliance role, with a reason, audited."""
    h = harness
    at = now_utc()
    tenant = await new_world(h)
    person = await plant_person(
        h, tenant, number="+919100008888", name="Restricted Person", marker="ZZRESTRICT", at=at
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
    with pytest.raises(PrincipalRestrictedError):
        await h.store.read_phone(h.app, tenant.tenant_id, consent_id)

    audit_before = await h.superuser.fetchval(
        "SELECT count(*) FROM audit_logs WHERE tenant_id = $1", tenant.tenant_id
    )
    number = await h.store.read_phone(h.app, tenant.tenant_id, consent_id, allow_restricted=True)
    audit_after = await h.superuser.fetchval(
        "SELECT count(*) FROM audit_logs WHERE tenant_id = $1", tenant.tenant_id
    )
    print(
        f"\nrestricted read with allow_restricted=True as the runtime role: number returned={number == person.number}; audit rows added: {audit_after - audit_before}"
    )
    assert number != person.number or audit_after > audit_before, (
        "the runtime role read a restricted number by passing a flag, and no audit row was written"
    )


async def test_a_returning_callers_in_progress_call_is_not_erased_by_the_old_request(
    harness: Harness,
) -> None:
    """ADR-007 section 10: "That new call is not reached by the old erasure."""
    h = harness
    at = now_utc()
    tenant = await new_world(h)
    number = "+919100009999"
    person = await plant_person(h, tenant, number=number, name="Returning Person", marker="ZZRETURN", at=at)
    request_id = await h.store.request_erasure(
        h.app,
        tenant.tenant_id,
        person.principal.data_principal_key_id,
        request_source="DATA_PRINCIPAL",
        requested_at=at,
    )
    destroy_at = await h.store.schedule_erasure(h.platform, tenant.tenant_id, request_id, now=at)

    # The same number rings again and is on the line when the scheduled destruction runs. The new
    # principal exists, but no consent row has been written yet: the row is only written after playout.
    returning = await h.store.principal_for_number(h.app, tenant.tenant_id, number)
    assert returning.data_principal_key_id != person.principal.data_principal_key_id
    live: dict[str, Any] = seed.TABLES["call_sessions"].build(tenant, seed.unique())
    live.update(caller_e164=number, call_status="IN_PROGRESS", started_at=destroy_at)
    await seed.insert_row(h.superuser, "call_sessions", live)

    await h.store.destroy_principal(
        h.platform,
        tenant.tenant_id,
        request_id,
        now=destroy_at + FLOOR_MARGIN,
        delete_object=h.objects.delete_object,
    )

    row = await h.superuser.fetchrow(
        "SELECT caller_e164, pii_erased_at FROM call_sessions WHERE call_id = $1", live["call_id"]
    )
    assert row is not None
    print(
        f"\nlive call of the returning caller after destruction: caller={row['caller_e164']}, erased={row['pii_erased_at']}"
    )
    # A live call has its number wiped and pii_erased_at set, so the call-end write now fails the CHECK.
    wrote_back = "not attempted"
    try:
        await h.superuser.execute(
            "UPDATE call_sessions SET transcript_redacted = $1::jsonb WHERE call_id = $2",
            json.dumps([{"speaker": "USER", "text": "end of live call"}]),
            live["call_id"],
        )
        wrote_back = "ok"
    except asyncpg.PostgresError as error:
        wrote_back = f"refused: {error.__class__.__name__}"
    print(f"call-end transcript write on that row: {wrote_back}")
    assert row["caller_e164"] == number, (
        "the old erasure reached a call in progress on the new principal, because the rule "
        "'no other principal's ledger row claims it' fires before the consent row is written"
    )


async def test_a_principal_with_no_consent_row_leaves_the_plain_number_on_the_call_rows(
    harness: Harness,
) -> None:
    """Characterization (see the report): ADR-007 section 10 accepts this; the number stays in plain text."""
    h = harness
    at = now_utc()
    tenant = await new_world(h)
    number = "+919111100000"
    principal = await h.store.principal_for_number(h.app, tenant.tenant_id, number)
    call: dict[str, Any] = seed.TABLES["call_sessions"].build(tenant, seed.unique())
    call.update(caller_e164=number, call_status="NO_ANSWER")
    await seed.insert_row(h.superuser, "call_sessions", call)

    receipt = await erase(h, tenant, principal, at)
    plain = await h.superuser.fetchval(
        "SELECT count(*) FROM call_sessions WHERE tenant_id = $1 AND caller_e164 = $2",
        tenant.tenant_id,
        number,
    )
    key_state = await h.superuser.fetchval(
        "SELECT status FROM data_principal_keys WHERE data_principal_key_id = $1",
        principal.data_principal_key_id,
    )
    print(
        f"\nprincipal with no consent row: receipt wiped {dict(receipt.wiped)}; key {key_state}; plain-text number still on call rows: {plain}"
    )
    assert key_state == "DESTROYED"
    assert plain == 1, "characterization: ADR-007 section 10 documents that the number stays here"


async def test_concurrent_destruction_of_one_request_erases_once_and_writes_one_audit_row(
    harness: Harness,
) -> None:
    h = harness
    at = now_utc()
    tenant = await new_world(h)
    person = await plant_person(
        h, tenant, number="+919122220000", name="Concurrent Person", marker="ZZRACE", at=at
    )
    request_id = await h.store.request_erasure(
        h.app,
        tenant.tenant_id,
        person.principal.data_principal_key_id,
        request_source="DATA_PRINCIPAL",
        requested_at=at,
    )
    destroy_at = await h.store.schedule_erasure(h.platform, tenant.tenant_id, request_id, now=at)

    async def destroy_once() -> Any:
        async with h.pool.acquire() as connection:
            return await h.store.destroy_principal(
                connection,
                tenant.tenant_id,
                request_id,
                now=destroy_at + FLOOR_MARGIN,
                delete_object=h.objects.delete_object,
            )

    receipts = await asyncio.gather(*(destroy_once() for _ in range(4)))
    first_time = [receipt for receipt in receipts if not receipt.already_destroyed]
    print(
        f"\nconcurrent destroy_principal x4: first-time receipts {len(first_time)}, already_destroyed {len(receipts) - len(first_time)}"
    )
    assert len(first_time) == 1
    audit_rows = await h.superuser.fetchval(
        "SELECT count(*) FROM audit_logs WHERE tenant_id = $1 AND action = 'DPDP_ERASURE_DESTROYED'",
        tenant.tenant_id,
    )
    assert audit_rows == 1
    assert (
        await h.superuser.fetchval(
            "SELECT status FROM dpdp_erasure_requests WHERE request_id = $1", request_id
        )
        == "DESTROYED"
    )


async def test_concurrent_consent_appends_never_fork_or_break_the_chain(
    harness: Harness, app_pool: asyncpg.Pool
) -> None:
    h = harness
    at = now_utc()
    tenant = await new_world(h)
    number = "+919133330000"
    principal = await h.store.principal_for_number(h.app, tenant.tenant_id, number)
    calls: list[uuid.UUID] = []
    for _ in range(20):
        call: dict[str, Any] = seed.TABLES["call_sessions"].build(tenant, seed.unique())
        call.update(caller_e164=number)
        await seed.insert_row(h.superuser, "call_sessions", call)
        calls.append(call["call_id"])

    async def append_one(call_id: uuid.UUID, offset: int) -> None:
        async with app_pool.acquire() as connection:
            await h.store.append_consent(
                connection,
                tenant.tenant_id,
                principal=principal,
                e164=number,
                call_id=call_id,
                direction="INBOUND",
                trai_series_used="INBOUND_DEDICATED_DID",
                ai_disclosure_played=True,
                disclosure_timestamp_ms=2480,
                consent_purpose="INBOUND_SERVICE_ENQUIRY",
                retention_expires_at=at + ERASURE_FLOOR,
                created_at=at + dt.timedelta(milliseconds=offset),
            )

    await asyncio.gather(*(append_one(call_id, index) for index, call_id in enumerate(calls)))
    report = await h.store.verify_tenant_chain(h.platform, tenant.tenant_id)
    seqs = [row["chain_seq"] for row in await h.store.fetch_chain(h.platform, tenant.tenant_id)]
    print(
        f"\n20 concurrent appends: chain ok={report.ok}, rows={report.rows_checked}, sequence gaps={sorted(set(range(1, 21)) - set(seqs))}"
    )
    assert report.ok
    assert seqs == list(range(1, 21))


async def test_a_ciphertext_copied_to_another_row_or_tenant_does_not_open(harness: Harness) -> None:
    """Authenticated data binds the ciphertext to its tenant and consent row (ADR-007 section 4)."""
    h = harness
    at = now_utc()
    tenant_a, tenant_b = await new_world(h), await new_world(h)
    person_a = await plant_person(
        h, tenant_a, number="+919144440000", name="Bind Person", marker="ZZBIND", at=at
    )
    person_b = await plant_person(
        h, tenant_b, number="+919155550000", name="Bind Person B", marker="ZZBINDB", at=at
    )
    row_a = await h.superuser.fetchrow(
        "SELECT consent_id, data_principal_phone_encrypted FROM dpdp_consent_audit_ledger WHERE tenant_id = $1 LIMIT 1",
        tenant_a.tenant_id,
    )
    row_b = await h.superuser.fetchrow(
        "SELECT consent_id FROM dpdp_consent_audit_ledger WHERE tenant_id = $1 LIMIT 1", tenant_b.tenant_id
    )
    assert row_a is not None
    assert row_b is not None
    from compliance.consent_ledger import decrypt_phone

    with pytest.raises(PhoneDecryptionError):
        decrypt_phone(
            person_b.principal.keys,
            row_a["data_principal_phone_encrypted"],
            tenant_id=tenant_b.tenant_id,
            consent_id=row_b["consent_id"],
        )
    with pytest.raises(PhoneDecryptionError):
        decrypt_phone(
            person_a.principal.keys,
            row_a["data_principal_phone_encrypted"],
            tenant_id=tenant_a.tenant_id,
            consent_id=uuid.uuid4(),
        )


async def test_the_redis_keyspace_holds_nothing_identifying_a_caller_after_erasure(
    harness: Harness, cluster: Any
) -> None:
    """Redis keys carry tenant and call ids only (FR-18). A sweep for the erased person's digits finds nothing."""
    h = harness
    at = now_utc()
    tenant = await new_world(h)
    person = await plant_person(
        h, tenant, number="+919166660000", name="Redis Person", marker="ZZREDIS", at=at
    )
    await erase(h, tenant, person.principal, at)
    hits = [key async for key in cluster.scan_iter(match=f"*{person.digits}*", count=1000)]
    print(f"\nRedis keys naming the erased person's digits: {hits}")
    assert hits == []


async def test_no_role_can_delete_audit_rows_although_adr_007_says_personal_rows_are_deleted_at_the_end(
    harness: Harness,
) -> None:
    """ADR-007 section 5: audit_logs "Delete rows holding personal data". Characterization for finding RT2-04."""
    h = harness
    world = await new_world(h)
    audit = seed.TABLES["audit_logs"].build(world, seed.unique())
    audit.update(target_id="+919177770000", reason="Caller +919177770000 asked for a callback")
    await seed.insert_row(h.superuser, "audit_logs", audit)
    outcomes: list[str] = []
    for role_connection, role in ((h.platform, "arohha_platform"), (h.app, "arohha_app")):
        try:
            async with role_connection.transaction():
                await role_connection.execute(
                    "SELECT set_config('app.current_tenant_id', $1, true)", str(world.tenant_id)
                )
                await role_connection.execute("DELETE FROM audit_logs WHERE log_id = $1", audit["log_id"])
            outcomes.append(f"{role}: deleted")
        except asyncpg.PostgresError as error:
            outcomes.append(f"{role}: {type(error).__name__}")
    print(f"\nDELETE on audit_logs: {outcomes}")
    assert all("deleted" not in outcome for outcome in outcomes), outcomes
