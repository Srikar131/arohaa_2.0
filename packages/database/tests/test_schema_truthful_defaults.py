"""P0-B2 acceptance test 7 and the other "no lying defaults" corrections (SC-017, SC-018, SC-019)."""

from __future__ import annotations

import datetime as dt

import asyncpg
import pytest
from seed import GA_VOICE_MODEL_ID, LAB_VOICE_MODEL_ID, World, build_world, fresh_row, insert_row, unique

pytestmark = pytest.mark.stack

QUALITY_COLUMNS = (
    "mos_overall",
    "mos_code_switch",
    "mos_8khz_cellular",
    "p50_ttfb_ms",
    "caller_repeat_ask_rate_pct",
    "caller_hangup_under_5s_pct",
)
NO_DEFAULT_COLUMNS = {
    "voice_model_registry": QUALITY_COLUMNS,
    "dpdp_consent_audit_ledger": ("ai_disclosure_played", "disclosure_timestamp_ms", "retention_expires_at"),
    "tenants": ("carrier_operator", "forwarding_setup_method"),
}


@pytest.fixture(scope="module")
async def world(superuser: asyncpg.Connection) -> World:
    return await build_world(superuser)


async def column_facts(superuser: asyncpg.Connection, table: str) -> dict[str, asyncpg.Record]:
    rows = await superuser.fetch(
        """
        SELECT column_name, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = $1
        """,
        table,
    )
    return {row["column_name"]: row for row in rows}


async def test_listed_columns_have_no_default(superuser: asyncpg.Connection) -> None:
    for table, names in NO_DEFAULT_COLUMNS.items():
        facts = await column_facts(superuser, table)
        for name in names:
            assert facts[name]["column_default"] is None, f"{table}.{name} has a default"


async def test_a_new_voice_model_has_null_quality_fields(superuser: asyncpg.Connection) -> None:
    await superuser.execute(
        """
        INSERT INTO voice_model_registry (model_id, display_name, base_provider, supported_languages, sample_utterance)
        VALUES ('vm_test_no_metrics', 'Unmeasured', 'SARVAM_BULBUL_API', ARRAY['te-IN'], 'sample')
        ON CONFLICT (model_id) DO NOTHING
        """
    )
    row = await superuser.fetchrow(
        "SELECT mos_overall, mos_code_switch, mos_8khz_cellular, p50_ttfb_ms, caller_repeat_ask_rate_pct, "
        "caller_hangup_under_5s_pct, release_stage FROM voice_model_registry WHERE model_id = 'vm_test_no_metrics'"
    )
    assert row is not None
    print(f"\nnew voice model: {dict(row)}")
    for name in QUALITY_COLUMNS:
        assert row[name] is None, name
    assert row["release_stage"] == "INTERNAL_LAB"


async def test_a_voice_model_cannot_leave_the_lab_without_measurements(superuser: asyncpg.Connection) -> None:
    await superuser.execute(
        """
        INSERT INTO voice_model_registry (model_id, display_name, base_provider, supported_languages, sample_utterance)
        VALUES ('vm_test_unmeasured_promotion', 'Unmeasured', 'SARVAM_BULBUL_API', ARRAY['te-IN'], 'sample')
        ON CONFLICT (model_id) DO NOTHING
        """
    )
    with pytest.raises(asyncpg.CheckViolationError):
        await superuser.execute(
            "UPDATE voice_model_registry SET release_stage = 'CANARY_15' WHERE model_id = 'vm_test_unmeasured_promotion'"
        )


async def test_lora_training_mode_refuses_closed_api_models(superuser: asyncpg.Connection) -> None:
    with pytest.raises(asyncpg.CheckViolationError):
        await superuser.execute(
            """
            INSERT INTO voice_model_registry (
                model_id, display_name, base_provider, model_training_mode, supported_languages, sample_utterance
            )
            VALUES ('vm_test_closed_lora', 'Closed', 'CARTESIA_API', 'OPEN_WEIGHT_LORA', ARRAY['te-IN'], 'sample')
            """
        )


async def test_consent_row_without_disclosure_values_fails(
    superuser: asyncpg.Connection, world: World
) -> None:
    for missing in ("ai_disclosure_played", "disclosure_timestamp_ms"):
        row = fresh_row("dpdp_consent_audit_ledger", world)
        del row[missing]
        with pytest.raises(asyncpg.NotNullViolationError):
            await insert_row(superuser, "dpdp_consent_audit_ledger", row)
        print(f"\nconsent row without {missing}: refused")


async def test_consent_row_with_real_disclosure_values_is_accepted(
    superuser: asyncpg.Connection, world: World
) -> None:
    row = fresh_row("dpdp_consent_audit_ledger", world)
    row["ai_disclosure_played"] = False
    row["disclosure_timestamp_ms"] = 0
    await insert_row(superuser, "dpdp_consent_audit_ledger", row)


async def test_consent_ledger_has_no_erasure_requested_column(superuser: asyncpg.Connection) -> None:
    assert "erasure_requested_at" not in await column_facts(superuser, "dpdp_consent_audit_ledger")


async def test_consent_direction_is_an_enum(superuser: asyncpg.Connection, world: World) -> None:
    row = fresh_row("dpdp_consent_audit_ledger", world)
    row["direction"] = "SIDEWAYS"
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "dpdp_consent_audit_ledger", row)


async def test_consent_hash_must_be_a_keyed_hex_digest(superuser: asyncpg.Connection, world: World) -> None:
    row = fresh_row("dpdp_consent_audit_ledger", world)
    row["data_principal_phone_hash"] = "+919000011111"
    with pytest.raises(asyncpg.PostgresError):
        await insert_row(superuser, "dpdp_consent_audit_ledger", row)


async def test_retention_has_no_default_and_is_required(superuser: asyncpg.Connection, world: World) -> None:
    facts = await column_facts(superuser, "dpdp_consent_audit_ledger")
    assert facts["retention_expires_at"]["is_nullable"] == "NO"
    assert facts["retention_expires_at"]["column_default"] is None
    row = fresh_row("dpdp_consent_audit_ledger", world)
    del row["retention_expires_at"]
    with pytest.raises(asyncpg.NotNullViolationError):
        await insert_row(superuser, "dpdp_consent_audit_ledger", row)


async def test_carrier_and_forwarding_method_are_null_until_known(
    superuser: asyncpg.Connection, world: World
) -> None:
    facts = await column_facts(superuser, "tenants")
    assert facts["carrier_operator"]["is_nullable"] == "YES"
    assert facts["forwarding_setup_method"]["is_nullable"] == "YES"
    row = await superuser.fetchrow(
        "SELECT carrier_operator, forwarding_setup_method FROM tenants WHERE tenant_id = $1", world.tenant_id
    )
    assert row is not None
    assert row["carrier_operator"] is None
    assert row["forwarding_setup_method"] is None


async def test_new_tenant_takes_the_current_production_ga_voice(
    platform_connection: asyncpg.Connection, world: World
) -> None:
    number = unique()
    default_voice = await platform_connection.fetchval(
        """
        INSERT INTO tenants (slug, legal_business_name, spoken_brand_name, industry_vertical, owner_mobile_e164, fallback_human_e164)
        VALUES ($1, 'Synthetic Co', 'Synthetic', 'GENERAL', $2, $3)
        RETURNING active_voice_model_id
        """,
        f"default-voice-{number}",
        f"+9197{number:08d}",
        f"+9196{number:08d}",
    )
    assert default_voice == GA_VOICE_MODEL_ID


async def test_tenant_voice_must_exist_in_the_registry(superuser: asyncpg.Connection, world: World) -> None:
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await superuser.execute(
            "UPDATE tenants SET active_voice_model_id = 'vm_ananya_v4' WHERE tenant_id = $1", world.tenant_id
        )


async def test_mos_columns_are_nullable(superuser: asyncpg.Connection) -> None:
    facts = await column_facts(superuser, "voice_model_registry")
    for name in QUALITY_COLUMNS:
        assert facts[name]["is_nullable"] == "YES", name


async def test_lab_model_used_by_fixtures_is_really_in_the_lab(
    superuser: asyncpg.Connection, world: World
) -> None:
    stage = await superuser.fetchval(
        "SELECT release_stage FROM voice_model_registry WHERE model_id = $1", LAB_VOICE_MODEL_ID
    )
    assert stage == "INTERNAL_LAB"


async def test_retention_written_by_application_is_stored_as_given(
    superuser: asyncpg.Connection, world: World
) -> None:
    expires = dt.datetime(2027, 11, 9, tzinfo=dt.UTC)
    row = fresh_row("dpdp_consent_audit_ledger", world)
    row["retention_expires_at"] = expires
    await insert_row(superuser, "dpdp_consent_audit_ledger", row)
    stored = await superuser.fetchval(
        "SELECT retention_expires_at FROM dpdp_consent_audit_ledger WHERE consent_id = $1", row["consent_id"]
    )
    assert stored == expires
