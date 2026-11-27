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
from datetime import datetime
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlsplit
from urllib.request import url2pathname

import asyncpg

logger = logging.getLogger("admin-store")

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
    def __init__(self, platform_database_url: str, max_size: int = 3) -> None:
        self._url = platform_database_url
        self._max_size = max_size
        self._pool: asyncpg.Pool | None = None
        self._create_lock = asyncio.Lock()

    async def _get_pool(self) -> asyncpg.Pool:
        async with self._create_lock:
            if self._pool is None:
                self._pool = await asyncpg.create_pool(
                    self._url, min_size=0, max_size=self._max_size, max_inactive_connection_lifetime=30.0
                )
            return self._pool

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def tenants(self) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        records = await pool.fetch(
            """
            SELECT t.tenant_id, t.slug, t.spoken_brand_name, t.legal_business_name,
                   t.industry_vertical, t.surface_tier, t.account_status, t.kyc_status,
                   t.a2p_declaration_ref, right(t.owner_mobile_e164, 4) AS owner_last4,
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
                   (SELECT count(*) FROM call_sessions AS c WHERE c.tenant_id = t.tenant_id) AS calls,
                   (SELECT max(c.started_at) FROM call_sessions AS c
                     WHERE c.tenant_id = t.tenant_id) AS last_call_at
            FROM tenants AS t
            LEFT JOIN billing_accounts AS ba ON ba.tenant_id = t.tenant_id
            LEFT JOIN billing_plans AS bp ON bp.plan_id = ba.plan_id
            ORDER BY t.created_at
            """
        )
        return [_row(record) for record in records]

    async def credit_tenant_wallet(
        self,
        tenant_id: uuid.UUID,
        amount_paise: int,
        *,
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
        payment_id = uuid.uuid4()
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
                    await client.initialize()
                    try:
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
                            synced = rebuilt.status in ("LOADED", "ALREADY_LOADED")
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
            "credited_paise": amount_paise,
            "wallet_balance_paise": new_balance,
        }

    async def update_tenant_compliance(
        self,
        tenant_id: uuid.UUID,
        *,
        kyc_status: str,
        a2p_declaration_ref: str | None,
    ) -> dict[str, Any] | None:
        pool = await self._get_pool()
        row = await pool.fetchrow(
            """
            UPDATE tenants
            SET kyc_status = $2,
                a2p_declaration_ref = $3
            WHERE tenant_id = $1 AND pii_erased_at IS NULL
            RETURNING tenant_id, slug, kyc_status, a2p_declaration_ref
            """,
            tenant_id,
            kyc_status,
            a2p_declaration_ref.strip() if a2p_declaration_ref and a2p_declaration_ref.strip() else None,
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
        return None if record is None else _row(record, ("engine", "transcript"))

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
        assert calls is not None
        assert turns is not None
        return {"hours": hours, **_row(calls), **_row(turns), "open_questions": int(open_questions or 0)}
