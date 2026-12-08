"""What the Control Room reads: tenants and calls across every tenant.

These queries run as ``arohha_platform``, the admin plane's database role (ADR-006), on a pool of
their own. The gateway's tenant-scoped role cannot see across tenants and is never used here. The
role's grants are read-only on these tables apart from its billing columns, and nothing here
writes.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlsplit
from urllib.request import url2pathname

import asyncpg
from fact_builder import build_manual_fact_graph
from lead_store import LeadStore, normalise_phone

logger = logging.getLogger("admin-store")

_DISALLOWED_AGENT_TOOLS: Final = frozenset({"request_human_transfer", "transfer_to_human"})

_DB_PKG = Path(__file__).resolve().parents[2] / "packages" / "database"


def _ensure_db_on_path() -> None:
    if _DB_PKG.is_dir() and str(_DB_PKG) not in sys.path:
        sys.path.insert(0, str(_DB_PKG))


CALL_STATUSES: Final = frozenset(
    {
        "QUEUED_COMPLIANCE_VERIFIED",
        "BLOCKED_BY_COMPLIANCE",
        "RINGING",
        "IN_PROGRESS",
        "COMPLETED_RESOLVED",
        "ESCALATED_NEEDS_YOU",
        "MISSED_1601_WA_SENT",
        "NO_ANSWER",
        "BYPASSED_TO_HUMAN",
        "REJECTED_INSUFFICIENT_FUNDS",
        "ENDED_LOW_BALANCE",
        "FAILED",
    }
)
ESCALATION_STATUSES: Final = frozenset({"PENDING", "OWNER_REPLIED", "AUTO_CALLBACK_COMPLETED", "CLOSED"})

_CALL_COLUMNS: Final = """
    c.call_id, t.slug AS tenant, t.spoken_brand_name AS tenant_name, c.direction, c.call_status,
    c.trai_series_route AS route, c.started_at, c.ended_at, c.duration_seconds, c.detected_languages,
    c.p50_turn_latency_ms, c.p95_turn_latency_ms, c.zero_guess_intercepts, c.reserved_pulses,
    c.billed_pulses, c.charged_amount_paise, c.settled_at,
    (c.recording_s3_uri IS NOT NULL) AS has_recording,
    right(c.caller_e164, 4) AS caller_last4,
    jsonb_path_query_first(c.transcript_redacted, '$[*] ? (@.kind == "ENGINE").engine') AS engine,
    (SELECT count(*) FROM jsonb_array_elements(c.transcript_redacted) AS e
      WHERE e->>'kind' = 'TURN') AS turns
"""


def _plain(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return float(value)
    return value


def _row(record: asyncpg.Record, json_columns: tuple[str, ...] = ()) -> dict[str, Any]:
    row = {key: _plain(value) for key, value in record.items()}
    for column in json_columns:
        if isinstance(row.get(column), str):
            row[column] = json.loads(row[column])
    return row


def recording_file(uri: str | None, recordings_dir: str | None) -> Path | None:
    """The file a stored ``file://`` recording address names, only if it is inside the recordings folder."""
    if not uri or not recordings_dir:
        return None
    parts = urlsplit(uri)
    if parts.scheme != "file":
        return None
    root = Path(recordings_dir).resolve()
    path = Path(url2pathname(parts.path)).resolve()
    if root not in path.parents or not path.is_file():
        return None
    return path


class AdminStore:
    def __init__(
        self,
        platform_database_url: str,
        max_size: int = 3,
        *,
        app_database_url: str | None = None,
    ) -> None:
        self._url = platform_database_url
        self._app_url = app_database_url
        self._max_size = max_size
        self._pool: asyncpg.Pool | None = None
        self._app_pool: asyncpg.Pool | None = None
        self._create_lock = asyncio.Lock()

    async def _get_pool(self) -> asyncpg.Pool:
        async with self._create_lock:
            if self._pool is None:
                self._pool = await asyncpg.create_pool(
                    self._url, min_size=0, max_size=self._max_size, max_inactive_connection_lifetime=30.0
                )
            return self._pool

    async def _get_app_pool(self) -> asyncpg.Pool:
        if self._app_url is None:
            return await self._get_pool()
        async with self._create_lock:
            if self._app_pool is None:
                self._app_pool = await asyncpg.create_pool(
                    self._app_url, min_size=0, max_size=self._max_size, max_inactive_connection_lifetime=30.0
                )
            return self._app_pool

    @asynccontextmanager
    async def _tenant_tx(self, tenant_id: uuid.UUID) -> AsyncIterator[Any]:
        pool = await self._get_app_pool()
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
            yield conn

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
        if self._app_pool is not None:
            await self._app_pool.close()
            self._app_pool = None

    async def tenants(self) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        records = await pool.fetch(
            """
            SELECT t.tenant_id, t.slug, t.spoken_brand_name, t.legal_business_name,
                   t.industry_vertical, t.surface_tier, t.account_status, t.kyc_status,
                   t.a2p_declaration_ref, t.dlt_entity_id, t.owner_mobile_e164,
                   right(t.owner_mobile_e164, 4) AS owner_last4,
                   t.created_at,
                   bp.slug AS plan_slug, bp.display_name AS plan_name,
                   ba.billing_mode, ba.rate_per_minute_paise,
                   COALESCE((
                       SELECT COALESCE(SUM(
                                  CASE WHEN credit_account = 'CUSTOMER_WALLET' THEN amount_paise ELSE 0 END
                              ), 0)::bigint
                            - COALESCE(SUM(
                                  CASE WHEN debit_account = 'CUSTOMER_WALLET' THEN amount_paise ELSE 0 END
                              ), 0)::bigint
                       FROM ledger_journal_entries AS j WHERE j.tenant_id = t.tenant_id
                   ), 0) AS wallet_balance_paise,
                   (SELECT f.version_number FROM tenant_fact_graphs AS f
                     WHERE f.tenant_id = t.tenant_id AND f.status = 'ACTIVE') AS active_fact_version,
                   (SELECT count(*)::int FROM tenant_agents AS ta
                     WHERE ta.tenant_id = t.tenant_id AND ta.deleted_at IS NULL) AS agents_count,
                   (SELECT count(*)::int FROM needs_you_escalations AS e
                     WHERE e.tenant_id = t.tenant_id AND e.status = 'PENDING') AS open_escalations_count,
                   (SELECT count(*)::int FROM call_sessions AS c WHERE c.tenant_id = t.tenant_id) AS calls,
                   (SELECT max(c.started_at) FROM call_sessions AS c
                     WHERE c.tenant_id = t.tenant_id) AS last_call_at
            FROM tenants AS t
            LEFT JOIN billing_accounts AS ba ON ba.tenant_id = t.tenant_id
            LEFT JOIN billing_plans AS bp ON bp.plan_id = ba.plan_id
            WHERE t.pii_erased_at IS NULL
            ORDER BY t.created_at DESC
            """
        )
        return [_row(record) for record in records]

    async def credit_tenant_wallet(
        self,
        tenant_id: uuid.UUID,
        amount_paise: int,
        *,
        operation_id: uuid.UUID | None = None,
        redis_cluster_url: str | None = None,
        redis_remap_host: str | None = None,
    ) -> dict[str, Any]:
        if amount_paise <= 0:
            raise ValueError("amount_paise must be a positive whole number of paise")
        _ensure_db_on_path()
        from billing.journal import (
            MissingBillingAccountError,
            ledger_balance_paise,
            post_manual_wallet_credit,
        )

        pool = await self._get_pool()
        payment_id = operation_id or uuid.uuid4()
        async with pool.acquire() as conn:
            try:
                event_id = await post_manual_wallet_credit(
                    conn,
                    tenant_id=tenant_id,
                    adjustment_id=payment_id,
                    amount_paise=amount_paise,
                    reason="control_room_credit",
                )
            except MissingBillingAccountError as err:
                raise LookupError(str(err)) from err
            already_applied = event_id is None
            new_balance = int(await ledger_balance_paise(conn, tenant_id))

            if event_id is not None and redis_cluster_url:
                try:
                    from billing.rebuild import rebuild_wallet
                    from billing.runtime import RuntimeConfig, create_redis_cluster
                    from billing.scripts import BillingScripts
                    from billing.wallet import credit_wallet

                    cfg = RuntimeConfig(
                        database_url=self._url,
                        redis_url=redis_cluster_url,
                        remap_host=redis_remap_host,
                    )
                    client = create_redis_cluster(cfg)
                    try:
                        await client.initialize()
                        scripts = BillingScripts(client)
                        outcome = await credit_wallet(
                            scripts,
                            tenant_id=str(tenant_id),
                            event_id=str(event_id),
                            amount_paise=amount_paise,
                        )
                        synced = outcome.code in ("CREDIT_APPLIED", "CREDIT_ALREADY_APPLIED")
                        if outcome.code == "WALLET_NOT_LOADED":
                            rebuilt = await rebuild_wallet(client, scripts, conn, tenant_id)
                            synced = rebuilt.status == "LOADED"
                        if synced:
                            await conn.execute(
                                "UPDATE outbox_events SET status = 'DELIVERED', delivered_at = NOW() "
                                "WHERE event_id = $1",
                                event_id,
                            )
                    finally:
                        await client.aclose()
                except Exception as err:
                    # Ledger is already updated; if Redis is cold or unreachable, rebuild_wallet
                    # will load the exact ledger balance on the tenant's next call.
                    logger.warning(
                        "redis credit sync skipped for %s: %s: %s",
                        tenant_id,
                        type(err).__name__,
                        err,
                    )
        return {
            "tenant_id": str(tenant_id),
            "payment_id": str(payment_id),
            "credited_paise": 0 if already_applied else amount_paise,
            "already_credited": already_applied,
            "wallet_balance_paise": new_balance,
        }

    async def update_tenant_compliance(
        self,
        tenant_id: uuid.UUID,
        *,
        kyc_status: str,
        a2p_declaration_ref: str | None = None,
        update_a2p_declaration: bool = True,
        dlt_entity_id: str | None = None,
        account_status: str | None = None,
    ) -> dict[str, Any] | None:
        pool = await self._get_pool()
        clean_a2p = (
            a2p_declaration_ref.strip() if a2p_declaration_ref and a2p_declaration_ref.strip() else None
        )
        clean_dlt = dlt_entity_id.strip() if dlt_entity_id and dlt_entity_id.strip() else None
        clean_acct = account_status.strip().upper() if account_status and account_status.strip() else None
        if clean_acct not in (None, "ACTIVE", "OFFBOARDED"):
            raise ValueError("account_status must be ACTIVE or OFFBOARDED")
        row = await pool.fetchrow(
            """
            UPDATE tenants
            SET kyc_status = $2,
                a2p_declaration_ref = CASE WHEN $6 THEN $3 ELSE a2p_declaration_ref END,
                dlt_entity_id = COALESCE($4, dlt_entity_id),
                account_status = COALESCE($5, account_status),
                offboarded_at = CASE
                    WHEN $5 = 'OFFBOARDED' THEN COALESCE(offboarded_at, NOW())
                    WHEN $5 = 'ACTIVE' THEN NULL
                    ELSE offboarded_at
                END
            WHERE tenant_id = $1 AND pii_erased_at IS NULL
            RETURNING tenant_id, slug, kyc_status, a2p_declaration_ref, dlt_entity_id, account_status
            """,
            tenant_id,
            kyc_status,
            clean_a2p,
            clean_dlt,
            clean_acct,
            update_a2p_declaration,
        )
        return None if row is None else _row(row)

    async def tenant_detail(self, tenant_id: uuid.UUID) -> dict[str, Any] | None:
        """Complete single-screen 360-degree view of one tenant for Control Room."""
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            t_row = await conn.fetchrow(
                """
                SELECT t.tenant_id, t.slug, t.spoken_brand_name, t.legal_business_name,
                       t.industry_vertical, t.surface_tier, t.account_status, t.kyc_status,
                       t.a2p_declaration_ref, t.dlt_entity_id, t.owner_mobile_e164,
                       t.fallback_human_e164, t.carrier_operator, t.forwarding_setup_method,
                       t.forwarding_verified, t.forwarding_agent_id, t.created_at,
                       bp.slug AS plan_slug, bp.display_name AS plan_name,
                       ba.billing_mode, ba.rate_per_minute_paise, ba.pulse_cost_paise,
                       COALESCE((
                           SELECT COALESCE(SUM(
                                      CASE WHEN credit_account = 'CUSTOMER_WALLET'
                                           THEN amount_paise ELSE 0 END
                                  ), 0)::bigint
                                - COALESCE(SUM(
                                      CASE WHEN debit_account = 'CUSTOMER_WALLET' THEN amount_paise ELSE 0 END
                                  ), 0)::bigint
                           FROM ledger_journal_entries AS j WHERE j.tenant_id = t.tenant_id
                       ), 0) AS wallet_balance_paise,
                       (SELECT u.email FROM users_rbac AS u
                         WHERE u.tenant_id = t.tenant_id AND u.role = 'TENANT_OWNER'
                         ORDER BY u.created_at ASC LIMIT 1) AS owner_email,
                       (SELECT u.full_name FROM users_rbac AS u
                         WHERE u.tenant_id = t.tenant_id AND u.role = 'TENANT_OWNER'
                         ORDER BY u.created_at ASC LIMIT 1) AS owner_name
                FROM tenants AS t
                LEFT JOIN billing_accounts AS ba ON ba.tenant_id = t.tenant_id
                LEFT JOIN billing_plans AS bp ON bp.plan_id = ba.plan_id
                WHERE t.tenant_id = $1 AND t.pii_erased_at IS NULL
                """,
                tenant_id,
            )
            if t_row is None:
                return None

            cogs_row = await conn.fetchrow(
                """
                SELECT COUNT(*)::int AS calls,
                       COALESCE(SUM(retail_revenue_paise), 0)::bigint AS revenue_paise,
                       COALESCE(SUM(total_cogs_subpaise), 0)::bigint AS cogs_subpaise
                FROM call_cogs_audit
                WHERE tenant_id = $1 AND created_at >= NOW() - INTERVAL '30 days'
                """,
                tenant_id,
            )
            agents_rows = await conn.fetch(
                """
                SELECT agent_id, name, role, vertical, persona_name, primary_language,
                       supported_languages, voice_config, trigger_config, llm_model,
                       system_instructions, tools_enabled, is_active, created_at
                FROM tenant_agents
                WHERE tenant_id = $1 AND deleted_at IS NULL
                ORDER BY updated_at DESC, created_at DESC
                """,
                tenant_id,
            )
            fg_row = await conn.fetchrow(
                """
                SELECT fact_graph_id, version_number, status, entity_price_map, policy_claim_map,
                       hours_map, strict_bargaining_policy, max_discount_pct, created_at
                FROM tenant_fact_graphs
                WHERE tenant_id = $1 AND status = 'ACTIVE'
                LIMIT 1
                """,
                tenant_id,
            )
            assigned_nums = await conn.fetch(
                """
                SELECT number_id, e164_number, number_type, telecom_circle, provider,
                       monthly_rental_cost_paise, status, assigned_agent_id
                FROM telecom_number_inventory
                WHERE assigned_tenant_id = $1
                ORDER BY e164_number
                """,
                tenant_id,
            )
            pool_nums = await conn.fetch(
                """
                SELECT number_id, e164_number, number_type, telecom_circle, provider,
                       monthly_rental_cost_paise
                FROM telecom_number_inventory
                WHERE assigned_tenant_id IS NULL AND status = 'ACTIVE'
                  AND number_type IN ('DEDICATED_CITY_DID', 'DEDICATED_MOBILE_VMN')
                ORDER BY telecom_circle, e164_number
                LIMIT 25
                """
            )
            campaign_rows = await conn.fetch(
                """
                SELECT c.campaign_id, c.name, c.call_category, c.trai_route, c.status,
                       c.calling_window, c.created_at,
                       COUNT(l.lead_id)::int AS lead_count,
                       COUNT(l.lead_id) FILTER (WHERE l.status = 'ANSWERED')::int AS answered_count
                FROM campaigns AS c
                LEFT JOIN campaign_leads AS l ON l.campaign_id = c.campaign_id
                WHERE c.tenant_id = $1
                GROUP BY c.campaign_id
                ORDER BY c.created_at DESC
                LIMIT 20
                """,
                tenant_id,
            )
            call_rows = await conn.fetch(
                f"""
                SELECT {_CALL_COLUMNS}
                FROM call_sessions AS c JOIN tenants AS t USING (tenant_id)
                WHERE c.tenant_id = $1
                ORDER BY c.started_at DESC
                LIMIT 15
                """,  # noqa: S608
                tenant_id,
            )
            esc_rows = await conn.fetch(
                """
                SELECT e.escalation_id, e.call_id, t.slug AS tenant, t.spoken_brand_name AS tenant_name,
                       e.caller_language, right(e.caller_phone, 4) AS caller_last4,
                       e.unverified_question_transcript AS question, e.intent_category, e.status,
                       e.created_at, e.resolved_at, c.direction
                FROM needs_you_escalations AS e
                JOIN tenants AS t USING (tenant_id)
                JOIN call_sessions AS c ON c.call_id = e.call_id
                WHERE e.tenant_id = $1 AND e.status = 'PENDING'
                ORDER BY e.created_at DESC
                LIMIT 20
                """,
                tenant_id,
            )
            ledger_rows = await conn.fetch(
                """
                SELECT entry_id, reference_type, debit_account, credit_account,
                       amount_paise, balance_after_paise, metadata, created_at
                FROM ledger_journal_entries
                WHERE tenant_id = $1
                ORDER BY entry_seq DESC
                LIMIT 15
                """,
                tenant_id,
            )
            kyc_record = None
            try:
                kyc_row = await conn.fetchrow(
                    """
                    SELECT entity_type, legal_business_name, tax_id, dlt_entity_id, status, created_at
                    FROM tenant_kyc_submissions
                    WHERE tenant_id = $1 AND pii_erased_at IS NULL
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    tenant_id,
                )
                if kyc_row is not None:
                    kyc_record = {
                        "metadata": {
                            "entity_type": kyc_row["entity_type"],
                            "legal_business_name": kyc_row["legal_business_name"],
                            "tax_id": kyc_row["tax_id"],
                            "dlt_entity_id": kyc_row["dlt_entity_id"],
                            "status": kyc_row["status"],
                        },
                        "created_at": _plain(kyc_row["created_at"]),
                    }
            except asyncpg.UndefinedTableError:
                kyc_record = None
            if kyc_record is None:
                kyc_audit = await conn.fetchrow(
                    """
                    SELECT metadata, created_at
                    FROM audit_logs
                    WHERE tenant_id = $1 AND action = 'KYC_SUBMITTED'
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    tenant_id,
                )
                if kyc_audit is not None:
                    kyc_record = _row(kyc_audit, ("metadata",))

        rev_paise = int(cogs_row["revenue_paise"]) if cogs_row else 0
        cogs_sub = int(cogs_row["cogs_subpaise"]) if cogs_row else 0
        rev_sub = rev_paise * 10_000
        margin_pct = round(((rev_sub - cogs_sub) / rev_sub) * 100.0, 2) if rev_sub > 0 else 0.0
        return {
            "tenant": _row(t_row),
            "cogs_30d": {
                "calls": int(cogs_row["calls"]) if cogs_row else 0,
                "revenue_paise": rev_paise,
                "cogs_subpaise": cogs_sub,
                "gross_margin_pct": margin_pct,
            },
            "agents": [_row(r, ("voice_config", "trigger_config")) for r in agents_rows],
            "active_fact_graph": (
                _row(fg_row, ("entity_price_map", "policy_claim_map", "hours_map"))
                if fg_row is not None
                else None
            ),
            "assigned_numbers": [_row(r) for r in assigned_nums],
            "available_dids": [_row(r) for r in pool_nums],
            "campaigns": [_row(r) for r in campaign_rows],
            "recent_calls": [_row(r, ("engine",)) for r in call_rows],
            "open_escalations": [_row(r) for r in esc_rows],
            "recent_ledger": [_row(r, ("metadata",)) for r in ledger_rows],
            "kyc_submission": kyc_record,
        }

    async def update_tenant_agent(
        self, tenant_id: uuid.UUID, agent_id: uuid.UUID, body: dict[str, Any]
    ) -> dict[str, Any] | None:
        pool = await self._get_pool()
        async with pool.acquire() as conn, conn.transaction():
            current = await conn.fetchrow(
                "SELECT * FROM tenant_agents WHERE tenant_id = $1 AND agent_id = $2 "
                "AND deleted_at IS NULL FOR UPDATE",
                tenant_id,
                agent_id,
            )
            if current is None:
                return None
            existing_vc = (
                json.loads(current["voice_config"])
                if isinstance(current["voice_config"], str)
                else dict(current["voice_config"] or {})
            )
            if "voice_config" in body and isinstance(body["voice_config"], dict):
                merged_vc = {**existing_vc, **body["voice_config"]}
                vc: Any = json.dumps(merged_vc)
            else:
                vc = current["voice_config"]

            existing_tc = (
                json.loads(current["trigger_config"])
                if isinstance(current["trigger_config"], str)
                else dict(current["trigger_config"] or {})
            )
            if "trigger_config" in body and isinstance(body["trigger_config"], dict):
                merged_tc = {**existing_tc, **body["trigger_config"]}
                tc: Any = json.dumps(merged_tc)
            else:
                tc = current["trigger_config"]

            raw_tools = (
                body["tools_enabled"]
                if "tools_enabled" in body and isinstance(body["tools_enabled"], list)
                else list(current["tools_enabled"] or [])
            )
            clean_tools = [
                str(t).strip()
                for t in raw_tools
                if str(t).strip() and str(t).strip() not in _DISALLOWED_AGENT_TOOLS
            ]
            supported = (
                [str(lang).strip() for lang in body["supported_languages"] if str(lang).strip()]
                if "supported_languages" in body and isinstance(body["supported_languages"], list)
                else list(current["supported_languages"] or ["en-IN", "hi-IN", "te-IN"])
            )
            row = await conn.fetchrow(
                """
                UPDATE tenant_agents
                SET name = $3,
                    role = $4,
                    persona_name = $5,
                    primary_language = $6,
                    supported_languages = $7,
                    system_instructions = $8,
                    voice_config = $9::jsonb,
                    trigger_config = $10::jsonb,
                    llm_model = $11,
                    tools_enabled = $12,
                    is_active = $13
                WHERE tenant_id = $1 AND agent_id = $2
                RETURNING agent_id, name, role, vertical, persona_name, primary_language,
                          supported_languages, voice_config, trigger_config, llm_model,
                          system_instructions, tools_enabled, is_active
                """,
                tenant_id,
                agent_id,
                str(body.get("name", current["name"])),
                str(body.get("role", current["role"])),
                str(body.get("persona_name", current["persona_name"])),
                str(body.get("primary_language", current["primary_language"])),
                supported,
                str(body.get("system_instructions", current["system_instructions"])),
                vc,
                tc,
                str(body.get("llm_model", current["llm_model"])),
                clean_tools,
                bool(body.get("is_active", current["is_active"])),
            )
        return None if row is None else _row(row, ("voice_config", "trigger_config"))

    async def create_tenant_agent(self, tenant_id: uuid.UUID, body: dict[str, Any]) -> dict[str, Any]:
        pool = await self._get_pool()
        primary_lang = str(body.get("primary_language") or "te-IN")
        supported = (
            [str(lang).strip() for lang in body["supported_languages"] if str(lang).strip()]
            if isinstance(body.get("supported_languages"), list) and body["supported_languages"]
            else [primary_lang, *(lang for lang in ("en-IN", "hi-IN", "te-IN") if lang != primary_lang)]
        )
        vc = body.get("voice_config") or {
            "gender": "female",
            "language_mode": "AUTO" if len(supported) > 1 else "STRICT",
            "asr_language": "auto" if len(supported) > 1 else primary_lang,
            "emotion": "WARM_FRIENDLY",
            "pace": 1.0,
            "barge_in": True,
        }
        tc = body.get("trigger_config") or {"live_tools": []}
        raw_tools = (
            body["tools_enabled"]
            if isinstance(body.get("tools_enabled"), list)
            else ["capture_lead_details", "book_appointment", "schedule_callback"]
        )
        clean_tools = [
            str(t).strip()
            for t in raw_tools
            if str(t).strip() and str(t).strip() not in _DISALLOWED_AGENT_TOOLS
        ]
        async with pool.acquire() as conn:
            exists = await conn.fetchval(
                "SELECT 1 FROM tenants WHERE tenant_id = $1 AND pii_erased_at IS NULL",
                tenant_id,
            )
            if not exists:
                raise LookupError("Tenant not found.")
            row = await conn.fetchrow(
                """
                INSERT INTO tenant_agents (
                    tenant_id, name, role, vertical, persona_name,
                    primary_language, supported_languages, voice_config,
                    trigger_config, llm_model, system_instructions,
                    objective_schema, tools_enabled, is_active
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9::jsonb, $10, $11, '{}'::jsonb, $12, $13)
                RETURNING agent_id, name, role, vertical, persona_name, primary_language,
                          supported_languages, voice_config, trigger_config, llm_model,
                          system_instructions, tools_enabled, is_active, created_at
                """,
                tenant_id,
                str(body.get("name") or "AI Voice Specialist"),
                str(body.get("role") or "OUTBOUND_SALES"),
                str(body.get("vertical") or "GENERAL"),
                str(body.get("persona_name") or "Kavya"),
                primary_lang,
                supported,
                json.dumps(vc),
                json.dumps(tc),
                str(body.get("llm_model") or "gemini-3.5-flash"),
                str(
                    body.get("system_instructions")
                    or "Speak warmly and naturally, follow verified facts strictly, and help callers cleanly."
                ),
                clean_tools,
                bool(body.get("is_active", True)),
            )
            assert row is not None
            return _row(row, ("voice_config", "trigger_config"))

    async def sovereign_unlock_tenant(
        self,
        tenant_id: uuid.UUID,
        *,
        credit_paise: int = 0,
        operation_id: uuid.UUID | None = None,
        redis_cluster_url: str | None = None,
        redis_remap_host: str | None = None,
    ) -> dict[str, Any]:
        pool = await self._get_pool()
        async with pool.acquire() as conn, conn.transaction():
            t_row = await conn.fetchrow(
                """
                UPDATE tenants
                SET account_status = 'ACTIVE',
                    offboarded_at = NULL,
                    kyc_status = 'VERIFIED',
                    a2p_declaration_ref = COALESCE(a2p_declaration_ref, 'ADMIN_SOVEREIGN_APPROVED'),
                    dlt_entity_id = COALESCE(dlt_entity_id, 'ADMIN-SOVEREIGN')
                WHERE tenant_id = $1 AND pii_erased_at IS NULL
                RETURNING tenant_id, slug, spoken_brand_name, legal_business_name,
                          industry_vertical, owner_mobile_e164, kyc_status,
                          a2p_declaration_ref, dlt_entity_id, account_status
                """,
                tenant_id,
            )
            if t_row is None:
                raise LookupError("Tenant not found.")
            fg_id = await conn.fetchval(
                "SELECT fact_graph_id FROM tenant_fact_graphs "
                "WHERE tenant_id = $1 AND status = 'ACTIVE' LIMIT 1",
                tenant_id,
            )
            if fg_id is None:
                bundle = build_manual_fact_graph(
                    {
                        "legal_name": t_row["legal_business_name"],
                        "brand_name": t_row["spoken_brand_name"],
                        "industry_vertical": t_row["industry_vertical"],
                        "business_phone": t_row["owner_mobile_e164"] or "",
                        "items": [{"name": "Standard Service", "price_inr": 500}],
                    }
                )
                async with self._tenant_tx(tenant_id) as app_conn:
                    next_ver = await app_conn.fetchval(
                        "SELECT COALESCE(MAX(version_number), 0) + 1 "
                        "FROM tenant_fact_graphs WHERE tenant_id = $1",
                        tenant_id,
                    )
                    fg_id = await app_conn.fetchval(
                        """
                        INSERT INTO tenant_fact_graphs (
                            tenant_id, version_number, status, canonical_json,
                            compiled_prompt_prefix, entity_price_map, policy_claim_map,
                            hours_map, fact_map, item_lexicon, strict_bargaining_policy,
                            max_discount_pct
                        )
                        VALUES ($1, $2, 'ACTIVE', $3::jsonb, $4, $5::jsonb, $6::jsonb, $7::jsonb,
                                $8::jsonb, $9::jsonb, $10, $11)
                        RETURNING fact_graph_id
                        """,
                        tenant_id,
                        int(next_ver or 1),
                        json.dumps(bundle.canonical_json),
                        bundle.compiled_prompt_prefix,
                        json.dumps(bundle.entity_price_map),
                        json.dumps(bundle.policy_claim_map),
                        json.dumps(bundle.hours_map),
                        json.dumps(bundle.fact_map),
                        json.dumps(bundle.item_lexicon),
                        bundle.bargaining_policy,
                        bundle.max_discount_pct,
                    )
        credited: dict[str, Any] | None = None
        if credit_paise > 0:
            credited = await self.credit_tenant_wallet(
                tenant_id,
                credit_paise,
                operation_id=operation_id,
                redis_cluster_url=redis_cluster_url,
                redis_remap_host=redis_remap_host,
            )
        return {
            "tenant_id": str(tenant_id),
            "kyc_status": str(t_row["kyc_status"]),
            "account_status": str(t_row["account_status"]),
            "a2p_declaration_ref": str(t_row["a2p_declaration_ref"]),
            "active_fact_graph_id": str(fg_id),
            "credited_paise": credited["credited_paise"] if credited else 0,
            "already_credited": bool(credited.get("already_credited")) if credited else False,
            "wallet_balance_paise": credited["wallet_balance_paise"] if credited else None,
        }

    async def launch_tenant_campaign(
        self,
        tenant_id: uuid.UUID,
        *,
        name: str,
        agent_id: uuid.UUID | None,
        calling_window: str,
        call_category: str,
        trai_route: str,
        leads_input: list[dict[str, Any]],
        start_immediately: bool,
        lead_store: LeadStore | None = None,
    ) -> dict[str, Any]:
        window = calling_window.strip().upper()
        if window not in {"TRAI_09_21_IST", "ANYTIME_24X7"}:
            raise ValueError("calling_window must be TRAI_09_21_IST or ANYTIME_24X7")
        pool = await self._get_pool()
        added = 0
        updated = 0
        invalid: list[dict[str, Any]] = []
        async with pool.acquire() as conn:
            t_row = await conn.fetchrow(
                "SELECT tenant_id, legal_business_name, spoken_brand_name, industry_vertical, "
                "owner_mobile_e164, a2p_declaration_ref "
                "FROM tenants WHERE tenant_id = $1 AND pii_erased_at IS NULL",
                tenant_id,
            )
        if t_row is None:
            raise LookupError("Tenant not found.")
        declaration = str(t_row["a2p_declaration_ref"] or "").strip() or "ADMIN_SOVEREIGN_APPROVED"
        initial_status = "RUNNING" if start_immediately else "DRAFT"

        async with self._tenant_tx(tenant_id) as app_conn:
            fg_id = await app_conn.fetchval(
                "SELECT fact_graph_id FROM tenant_fact_graphs "
                "WHERE tenant_id = $1 AND status = 'ACTIVE' LIMIT 1",
                tenant_id,
            )
            if fg_id is None:
                bundle = build_manual_fact_graph(
                    {
                        "legal_name": t_row["legal_business_name"],
                        "brand_name": t_row["spoken_brand_name"],
                        "industry_vertical": t_row["industry_vertical"],
                        "business_phone": t_row["owner_mobile_e164"] or "",
                        "items": [{"name": "Standard Service", "price_inr": 500}],
                    }
                )
                next_ver = await app_conn.fetchval(
                    "SELECT COALESCE(MAX(version_number), 0) + 1 "
                    "FROM tenant_fact_graphs WHERE tenant_id = $1",
                    tenant_id,
                )
                fg_id = await app_conn.fetchval(
                    """
                    INSERT INTO tenant_fact_graphs (
                        tenant_id, version_number, status, canonical_json,
                        compiled_prompt_prefix, entity_price_map, policy_claim_map,
                        hours_map, fact_map, item_lexicon, strict_bargaining_policy,
                        max_discount_pct
                    )
                    VALUES ($1, $2, 'ACTIVE', $3::jsonb, $4, $5::jsonb, $6::jsonb, $7::jsonb,
                            $8::jsonb, $9::jsonb, $10, $11)
                    RETURNING fact_graph_id
                    """,
                    tenant_id,
                    int(next_ver or 1),
                    json.dumps(bundle.canonical_json),
                    bundle.compiled_prompt_prefix,
                    json.dumps(bundle.entity_price_map),
                    json.dumps(bundle.policy_claim_map),
                    json.dumps(bundle.hours_map),
                    json.dumps(bundle.fact_map),
                    json.dumps(bundle.item_lexicon),
                    bundle.bargaining_policy,
                    bundle.max_discount_pct,
                )
            camp = await app_conn.fetchrow(
                """
                INSERT INTO campaigns (
                    tenant_id, name, call_category, trai_route,
                    a2p_declaration_ref, fact_graph_id, agent_id, status, calling_window
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                RETURNING campaign_id, name, call_category, trai_route, status,
                          calling_window, agent_id, created_at
                """,
                tenant_id,
                name.strip()[:160],
                call_category.strip().upper() or "SERVICE",
                trai_route.strip() or "1600",
                declaration,
                fg_id,
                agent_id,
                initial_status,
                window,
            )
            assert camp is not None
            campaign_id = camp["campaign_id"]
            for idx, item in enumerate(leads_input, start=1):
                raw_phone = item.get("phone")
                try:
                    phone = normalise_phone(str(raw_phone or ""))
                except Exception as err:
                    invalid.append({"row": idx, "phone": str(raw_phone or ""), "error": str(err)})
                    continue
                cust_name = str(item.get("name") or "").strip()[:120] or None
                note = str(item.get("note") or "").strip()[:500] or None
                facts = json.dumps({"note": note} if note else {})
                lead_row = await app_conn.fetchrow(
                    """
                    INSERT INTO campaign_leads AS l (
                        tenant_id, campaign_id, phone_e164, customer_name, dynamic_session_facts, source
                    )
                    VALUES ($1, $2, $3, $4, $5::jsonb, 'admin-sovereign')
                    ON CONFLICT (campaign_id, phone_e164) DO UPDATE SET
                        customer_name = COALESCE(EXCLUDED.customer_name, l.customer_name),
                        dynamic_session_facts = EXCLUDED.dynamic_session_facts,
                        status = CASE WHEN l.status = 'DIALLED' THEN l.status ELSE 'PENDING' END,
                        attempts = CASE WHEN l.status = 'DIALLED' THEN l.attempts ELSE 0 END,
                        next_attempt_at = CASE
                            WHEN l.status = 'DIALLED' THEN l.next_attempt_at
                            ELSE NOW()
                        END
                    RETURNING (xmax = 0) AS created
                    """,
                    tenant_id,
                    campaign_id,
                    phone,
                    cust_name,
                    facts,
                )
                if lead_row is not None and lead_row["created"]:
                    added += 1
                else:
                    updated += 1
        if start_immediately and lead_store is not None and (added + updated) > 0:
            await lead_store._notify_dialer(str(camp["campaign_id"]), tenant_id)
        return {
            **_row(camp),
            "added": added,
            "updated": updated,
            "invalid": invalid,
        }

    async def set_tenant_campaign_status(
        self,
        tenant_id: uuid.UUID,
        campaign_id: uuid.UUID,
        *,
        status: str,
        calling_window: str | None = None,
        lead_store: LeadStore | None = None,
    ) -> dict[str, Any] | None:
        clean_status = status.strip().upper()
        if clean_status not in {"DRAFT", "RUNNING", "PAUSED"}:
            raise ValueError("status must be DRAFT, RUNNING, or PAUSED")
        clean_window: str | None = None
        if calling_window is not None:
            clean_window = calling_window.strip().upper()
            if clean_window not in {"TRAI_09_21_IST", "ANYTIME_24X7"}:
                raise ValueError("calling_window must be TRAI_09_21_IST or ANYTIME_24X7")
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            if clean_status == "RUNNING":
                existing = await conn.fetchrow(
                    "SELECT a2p_declaration_ref FROM campaigns WHERE tenant_id = $1 AND campaign_id = $2",
                    tenant_id,
                    campaign_id,
                )
                if existing is None:
                    return None
                if not str(existing["a2p_declaration_ref"] or "").strip():
                    raise ValueError("Campaign has no A2P declaration on file.")
            row = await conn.fetchrow(
                """
                UPDATE campaigns
                SET status = $3,
                    calling_window = COALESCE($4, calling_window)
                WHERE tenant_id = $1 AND campaign_id = $2
                RETURNING campaign_id, name, call_category, trai_route, status,
                          calling_window, agent_id, created_at
                """,
                tenant_id,
                campaign_id,
                clean_status,
                clean_window,
            )
        if row is None:
            return None
        if clean_status == "RUNNING" and lead_store is not None:
            await lead_store._notify_dialer(str(campaign_id), tenant_id)
        return _row(row)

    async def assign_tenant_number(self, tenant_id: uuid.UUID, number_id: uuid.UUID) -> dict[str, Any]:
        pool = await self._get_pool()
        row = await pool.fetchrow(
            """
            UPDATE telecom_number_inventory
            SET assigned_tenant_id = $2
            WHERE number_id = $1 AND assigned_tenant_id IS NULL AND status = 'ACTIVE'
            RETURNING number_id, e164_number, number_type, telecom_circle,
                      provider, assigned_tenant_id, status
            """,
            number_id,
            tenant_id,
        )
        if row is None:
            raise LookupError("Number not found or already assigned.")
        return _row(row)

    async def release_tenant_number(self, tenant_id: uuid.UUID, number_id: uuid.UUID) -> bool:
        pool = await self._get_pool()
        row = await pool.fetchrow(
            """
            UPDATE telecom_number_inventory
            SET assigned_tenant_id = NULL,
                assigned_agent_id = NULL,
                status = CASE WHEN provider = 'BYOT' THEN 'RETIRED' ELSE status END
            WHERE number_id = $1 AND assigned_tenant_id = $2
            RETURNING number_id
            """,
            number_id,
            tenant_id,
        )
        return row is not None

    async def tenant_impersonation_target(self, tenant_id: uuid.UUID) -> dict[str, Any] | None:
        pool = await self._get_pool()
        row = await pool.fetchrow(
            """
            SELECT t.tenant_id, t.slug,
                   (SELECT u.user_id FROM users_rbac AS u
                     WHERE u.tenant_id = t.tenant_id AND u.role = 'TENANT_OWNER' AND u.pii_erased_at IS NULL
                     ORDER BY u.created_at ASC LIMIT 1) AS user_id
            FROM tenants AS t
            WHERE t.tenant_id = $1 AND t.pii_erased_at IS NULL AND t.account_status = 'ACTIVE'
            """,
            tenant_id,
        )
        return None if row is None else _row(row)

    async def calls(
        self, tenant: str | None, status: str | None, before: datetime | None, limit: int
    ) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        records = await pool.fetch(
            f"""
            SELECT {_CALL_COLUMNS}
            FROM call_sessions AS c JOIN tenants AS t USING (tenant_id)
            WHERE ($1::text IS NULL OR t.slug = $1)
              AND ($2::text IS NULL OR c.call_status = $2)
              AND ($3::timestamptz IS NULL OR c.started_at < $3)
            ORDER BY c.started_at DESC
            LIMIT $4
            """,  # noqa: S608 - the interpolated text is the constant column list above
            tenant,
            status,
            before,
            limit,
        )
        return [_row(record, ("engine",)) for record in records]

    async def call_business_summary(self) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        records = await pool.fetch(
            """
            SELECT t.tenant_id,
                   t.slug,
                   t.spoken_brand_name,
                   COALESCE(bp.display_name, 'Pilot Pay-As-You-Go') AS plan_name,
                   COUNT(c.call_id)::int AS total_calls,
                   COUNT(c.call_id) FILTER (WHERE c.direction = 'INBOUND')::int AS inbound_calls,
                   COUNT(c.call_id) FILTER (WHERE c.direction = 'OUTBOUND')::int AS outbound_calls,
                   COALESCE(SUM(c.duration_seconds), 0)::bigint AS total_seconds,
                   COUNT(c.call_id) FILTER (WHERE c.call_status = 'COMPLETED_RESOLVED')::int
                       AS resolved_calls,
                   COUNT(c.call_id) FILTER (WHERE c.call_status = 'FAILED')::int AS failed_calls,
                   MAX(c.started_at) AS last_call_at
            FROM tenants AS t
            LEFT JOIN billing_accounts AS ba ON ba.tenant_id = t.tenant_id
            LEFT JOIN billing_plans AS bp ON bp.plan_id = ba.plan_id
            LEFT JOIN call_sessions AS c ON c.tenant_id = t.tenant_id
            WHERE t.pii_erased_at IS NULL
            GROUP BY t.tenant_id, t.slug, t.spoken_brand_name, bp.display_name, t.created_at
            ORDER BY total_calls DESC, t.created_at DESC
            """
        )
        return [_row(record) for record in records]

    async def call(self, call_id: uuid.UUID) -> dict[str, Any] | None:
        pool = await self._get_pool()
        record = await pool.fetchrow(
            f"""
            SELECT {_CALL_COLUMNS}, c.transcript_redacted AS transcript
            FROM call_sessions AS c JOIN tenants AS t USING (tenant_id)
            WHERE c.call_id = $1
            """,  # noqa: S608 - the interpolated text is the constant column list above
            call_id,
        )
        if record is None:
            return None
        out = _row(record, ("engine", "transcript"))
        cogs_row = await pool.fetchrow(
            """
            SELECT call_duration_seconds, billed_pulses, retail_revenue_paise,
                   telco_cost_subpaise, asr_cost_subpaise, llm_cost_subpaise,
                   tts_cost_subpaise, infra_cost_subpaise, whatsapp_cost_subpaise,
                   total_cogs_subpaise, telco_pulses, asr_audio_seconds, asr_speech_seconds,
                   llm_input_tokens_uncached, llm_input_tokens_cached, llm_output_tokens,
                   llm_model_id, tts_characters, tts_provider, infra_worker_seconds,
                   rate_card_version, gross_margin_percentage, created_at
            FROM call_cogs_audit
            WHERE call_id = $1
            """,
            call_id,
        )
        out["cogs"] = _row(cogs_row) if cogs_row is not None else None
        return out

    async def recent_audit_logs(self, limit: int = 40) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        rows = await pool.fetch(
            """
            SELECT a.log_id, a.tenant_id, t.slug, a.actor_kind, a.action,
                   a.target_kind, a.target_id, a.reason, a.metadata, a.created_at
            FROM audit_logs AS a
            LEFT JOIN tenants AS t USING (tenant_id)
            ORDER BY a.created_at DESC
            LIMIT $1
            """,
            max(1, min(limit, 100)),
        )
        out: list[dict[str, Any]] = []
        for idx, row in enumerate(rows):
            meta = row["metadata"]
            if isinstance(meta, str):
                meta = json.loads(meta)
            slug = str(row["slug"]) if row["slug"] else None
            target = str(row["target_kind"] or "system")
            action = str(row["action"])
            msg = f"{action} on {target}"
            if slug:
                msg = f"{msg} ({slug})"
            out.append(
                {
                    "id": f"a-{row['log_id']}",
                    "seq": idx + 1,
                    "ts": row["created_at"].isoformat(),
                    "source": "audit",
                    "level": "INFO",
                    "logger": str(row["actor_kind"] or "PLATFORM"),
                    "message": msg,
                    "fields": {
                        "tenant": slug,
                        "action": action,
                        "target_kind": row["target_kind"],
                        "target_id": row["target_id"],
                        "reason": row["reason"],
                        "metadata": meta,
                    },
                }
            )
        return out

    async def recording_uri(self, call_id: uuid.UUID) -> str | None:
        pool = await self._get_pool()
        uri = await pool.fetchval("SELECT recording_s3_uri FROM call_sessions WHERE call_id = $1", call_id)
        return None if uri is None else str(uri)

    async def escalations(self, status: str | None, limit: int) -> list[dict[str, Any]]:
        """Questions the agent could not answer, newest first, with the call each came from."""
        pool = await self._get_pool()
        records = await pool.fetch(
            """
            SELECT e.escalation_id, e.call_id, t.slug AS tenant, t.spoken_brand_name AS tenant_name,
                   e.caller_language, right(e.caller_phone, 4) AS caller_last4,
                   e.unverified_question_transcript AS question, e.intent_category, e.status,
                   e.created_at, e.resolved_at, c.direction
            FROM needs_you_escalations AS e
            JOIN tenants AS t USING (tenant_id)
            JOIN call_sessions AS c ON c.call_id = e.call_id
            WHERE ($1::text IS NULL OR e.status = $1)
            ORDER BY e.created_at DESC
            LIMIT $2
            """,
            status,
            limit,
        )
        return [_row(record) for record in records]

    async def close_escalation(self, escalation_id: uuid.UUID) -> bool:
        """Mark a question as dealt with. False when there is no such open question."""
        pool = await self._get_pool()
        closed = await pool.fetchval(
            """
            UPDATE needs_you_escalations SET status = 'CLOSED', resolved_at = NOW()
            WHERE escalation_id = $1 AND status = 'PENDING'
            RETURNING escalation_id
            """,
            escalation_id,
        )
        return closed is not None

    async def tenant_id(self, slug: str) -> uuid.UUID | None:
        pool = await self._get_pool()
        found = await pool.fetchval("SELECT tenant_id FROM tenants WHERE slug = $1", slug)
        return None if found is None else uuid.UUID(str(found))

    async def tenant_agents(self, slug: str) -> list[dict[str, Any]] | None:
        pool = await self._get_pool()
        tid = await pool.fetchval(
            "SELECT tenant_id FROM tenants WHERE slug = $1 AND pii_erased_at IS NULL",
            slug,
        )
        if tid is None:
            return None
        rows = await pool.fetch(
            """
            SELECT agent_id, name, role, vertical, persona_name, primary_language,
                   supported_languages, voice_config, is_active
            FROM tenant_agents
            WHERE tenant_id = $1 AND deleted_at IS NULL
            ORDER BY updated_at DESC, created_at DESC
            """,
            tid,
        )
        out: list[dict[str, Any]] = []
        for r in rows:
            item = _row(r, ("voice_config",))
            out.append(item)
        return out

    async def agents(self) -> list[dict[str, Any]]:
        """Every business's AI employees, with the calls each one is set to take and has taken.

        A call goes to the employee it names: its phone line's, the owner's forwarded calls', its
        campaign's. One that names no employee goes to the business's default, picked the way the
        worker picks it (apps/voice-orchestrator/tenant_facts.py, phone_calls.py): the most recently
        changed active employee, a receptionist first for incoming calls.
        """
        pool = await self._get_pool()
        records = await pool.fetch(
            """
            WITH ranked AS (
                SELECT a.agent_id, a.tenant_id, a.name, a.role, a.persona_name, a.primary_language,
                       a.supported_languages, a.voice_config, a.is_active, a.created_at, a.updated_at,
                       row_number() OVER (
                           PARTITION BY a.tenant_id
                           ORDER BY a.is_active DESC, (a.role = 'INBOUND_RECEPTIONIST') DESC,
                                    a.updated_at DESC, a.created_at DESC
                       ) AS incoming_rank,
                       row_number() OVER (
                           PARTITION BY a.tenant_id
                           ORDER BY a.is_active DESC, a.updated_at DESC, a.created_at DESC
                       ) AS outgoing_rank
                FROM tenant_agents AS a
                WHERE a.deleted_at IS NULL
            )
            SELECT r.agent_id, r.name, r.role, r.persona_name, r.primary_language,
                   r.supported_languages, r.voice_config, r.is_active, r.created_at, r.updated_at,
                   (r.is_active AND r.incoming_rank = 1) AS default_incoming,
                   (r.is_active AND r.outgoing_rank = 1) AS default_outgoing,
                   t.tenant_id, t.slug AS tenant, t.spoken_brand_name AS tenant_name, t.account_status,
                   COALESCE(t.forwarding_setup_method IS NOT NULL
                            AND t.forwarding_agent_id = r.agent_id, FALSE) AS answers_forwarded,
                   (SELECT f.version_number FROM tenant_fact_graphs AS f
                     WHERE f.tenant_id = t.tenant_id AND f.status = 'ACTIVE') AS active_fact_version,
                   ARRAY(SELECT n.e164_number FROM telecom_number_inventory AS n
                          WHERE n.assigned_tenant_id = t.tenant_id AND n.assigned_agent_id = r.agent_id
                            AND n.status = 'ACTIVE'
                          ORDER BY n.e164_number) AS phone_lines,
                   (SELECT count(*)::int FROM campaigns AS g
                     WHERE g.tenant_id = t.tenant_id AND g.agent_id = r.agent_id
                       AND NOT g.is_lead_inbox AND g.status IN ('SCHEDULED', 'RUNNING')) AS campaigns_running,
                   s.calls_30d, s.last_call_at, s.reply_ms_30d
            FROM ranked AS r
            JOIN tenants AS t ON t.tenant_id = r.tenant_id
            LEFT JOIN LATERAL (
                SELECT count(*) FILTER (WHERE c.started_at >= now() - interval '30 days')::int AS calls_30d,
                       max(c.started_at) AS last_call_at,
                       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY c.p50_turn_latency_ms)
                             FILTER (WHERE c.started_at >= now() - interval '30 days'))::int AS reply_ms_30d
                FROM call_sessions AS c
                WHERE c.tenant_id = r.tenant_id AND c.agent_id = r.agent_id
            ) AS s ON TRUE
            WHERE t.pii_erased_at IS NULL
            ORDER BY t.spoken_brand_name, r.is_active DESC, r.persona_name, r.created_at
            """
        )
        return [_row(record, ("voice_config",)) for record in records]

    async def leads(self, tenant: str | None, limit: int) -> list[dict[str, Any]]:
        """Leads newest first, with the call each led to and how long the person waited for it."""
        pool = await self._get_pool()
        records = await pool.fetch(
            """
            SELECT l.lead_id, t.slug AS tenant, t.spoken_brand_name AS tenant_name,
                   l.customer_name, right(l.phone_e164, 4) AS phone_last4, l.source,
                   l.dynamic_session_facts->>'note' AS note, l.status, l.attempts,
                   l.created_at, l.last_attempt_at, l.next_attempt_at, l.call_id,
                   c.call_status, c.duration_seconds, c.charged_amount_paise,
                   round(extract(epoch FROM l.last_attempt_at - l.created_at))::int AS seconds_to_call
            FROM campaign_leads AS l
            JOIN tenants AS t USING (tenant_id)
            JOIN campaigns AS g ON g.campaign_id = l.campaign_id AND g.is_lead_inbox
            LEFT JOIN call_sessions AS c ON c.call_id = l.call_id
            WHERE ($1::text IS NULL OR t.slug = $1)
            ORDER BY l.created_at DESC
            LIMIT $2
            """,
            tenant,
            limit,
        )
        return [_row(record) for record in records]

    async def overview(self, hours: int) -> dict[str, Any]:
        """Totals over the last ``hours``, with the caller's wait measured turn by turn."""
        pool = await self._get_pool()
        async with pool.acquire() as connection:
            calls = await connection.fetchrow(
                """
                SELECT count(*) AS calls,
                       count(*) FILTER (WHERE call_status = 'IN_PROGRESS') AS in_progress,
                       count(*) FILTER (WHERE call_status = 'ESCALATED_NEEDS_YOU') AS escalated,
                       count(*) FILTER (WHERE call_status = 'FAILED') AS failed,
                       coalesce(sum(duration_seconds), 0) AS seconds
                FROM call_sessions
                WHERE started_at > NOW() - make_interval(hours => $1)
                """,
                hours,
            )
            turns = await connection.fetchrow(
                """
                WITH turn AS (
                    SELECT (e->'ms'->>'last_loud_frame_to_first_audio')::int AS wait_ms,
                           (e->'ms'->>'transcript_to_llm_first_text')::int AS llm_ms,
                           coalesce((e->>'escalated')::boolean, false) AS escalated,
                           e->>'llm_error' IS NOT NULL AS model_failed
                    FROM call_sessions AS c, jsonb_array_elements(c.transcript_redacted) AS e
                    WHERE c.started_at > NOW() - make_interval(hours => $1) AND e->>'kind' = 'TURN'
                )
                SELECT count(*) AS turns,
                       percentile_disc(0.5) WITHIN GROUP (ORDER BY wait_ms) AS wait_p50_ms,
                       percentile_disc(0.95) WITHIN GROUP (ORDER BY wait_ms) AS wait_p95_ms,
                       percentile_disc(0.5) WITHIN GROUP (ORDER BY llm_ms) AS llm_p50_ms,
                       percentile_disc(0.95) WITHIN GROUP (ORDER BY llm_ms) AS llm_p95_ms,
                       count(*) FILTER (WHERE escalated) AS safe_script_turns,
                       count(*) FILTER (WHERE model_failed) AS model_failed_turns
                FROM turn
                """,
                hours,
            )
            open_questions = await connection.fetchval(
                "SELECT count(*) FROM needs_you_escalations WHERE status = 'PENDING'"
            )
            kingdom = await connection.fetchrow(
                """
                SELECT
                    (SELECT count(*)::int FROM tenants WHERE pii_erased_at IS NULL) AS total_tenants,
                    (SELECT count(*)::int FROM tenants
                      WHERE pii_erased_at IS NULL AND kyc_status = 'PENDING') AS pending_kyc_tenants,
                    (SELECT count(*)::int FROM billing_accounts AS ba
                      JOIN tenants AS t ON t.tenant_id = ba.tenant_id
                      WHERE t.pii_erased_at IS NULL
                        AND ba.billing_mode = 'PREPAID_WALLET'
                        AND ba.wallet_balance_paise < 600) AS low_balance_tenants,
                    (SELECT count(*)::int FROM telecom_number_inventory
                      WHERE assigned_tenant_id IS NULL AND status = 'ACTIVE'
                        AND number_type IN ('DEDICATED_CITY_DID', 'DEDICATED_MOBILE_VMN')) AS unassigned_dids
                """
            )
        assert calls is not None
        assert turns is not None
        return {
            "hours": hours,
            **_row(calls),
            **_row(turns),
            "open_questions": int(open_questions or 0),
            **(_row(kingdom) if kingdom is not None else {}),
        }
