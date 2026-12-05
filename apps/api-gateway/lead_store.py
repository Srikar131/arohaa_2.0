"""Leads a business sends in, the API keys it sends them with (FR-47), and owner-requested callbacks.

A lead is one person who enquired with the business: a phone number, and optionally a name, where
the lead came from and what they wrote. It is stored in the tenant's lead inbox, an always-on
campaign created on the first lead, and the voice worker calls it as soon as it is due.

A callback the owner asks for from Needs you is queued on a campaign of its own, which keeps to
the 09:00 to 21:00 IST calling window, and the voice worker's dialer places it like any campaign
call (``queue_callback``).

Everything here runs as the tenant-scoped runtime role inside one tenant's row-level-security
scope, so a key can only ever add leads to the business it belongs to.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Final

import asyncpg
from asyncpg.pool import PoolConnectionProxy
from redis.asyncio.cluster import RedisCluster
from redis.exceptions import RedisError

LEADS_SCOPE: Final = "leads:write"
# A key may open a portal session only when it was issued with this scope. No key is: the keys a
# business creates are for sending leads from a website or a CRM, and must not unlock the account.
PORTAL_SESSION_SCOPE: Final = "portal:session"
KEY_PREFIX: Final = "arohha_live_"
LEAD_STREAM_KEY: Final = "{arohha:leads}:due"
# The same person is not rung again sooner than this, however often their lead is re-sent.
REPEAT_GAP: Final = "2 minutes"
_INDIA_MOBILE: Final = re.compile(r"^\+91[6-9]\d{9}$")
_NAME_LIMIT: Final = 120
_SOURCE_LIMIT: Final = 40
_NOTE_LIMIT: Final = 500
# Owner-requested callbacks from Needs you get a campaign of their own, kept to the calling hours.
CALLBACK_CAMPAIGN: Final = "Needs you callbacks"
CALLBACK_SOURCE: Final = "Needs you callback"
# TRAI calling hours, as the dialer keeps them (phone_calls.CALLING_HOURS): 09:00 to 21:00 IST.
CALLING_HOURS: Final = (9, 21)
IST: Final = timezone(timedelta(hours=5, minutes=30))


class LeadRejectedError(ValueError):
    """The lead cannot be taken as sent. The message is safe to return to the sender."""


class LeadsNotEnabledError(RuntimeError):
    """This business cannot receive leads yet. The message says what is missing."""


class CallbackRefusedError(RuntimeError):
    """A callback cannot be queued. The message says why, in the owner's terms."""


@dataclass(frozen=True, slots=True)
class QueuedCallback:
    lead_id: uuid.UUID
    campaign_id: uuid.UUID
    next_attempt_at: datetime


@dataclass(frozen=True, slots=True)
class ApiKeyOwner:
    tenant_id: uuid.UUID
    key_id: uuid.UUID
    scopes: tuple[str, ...]


def normalise_phone(raw: object) -> str:
    """An Indian mobile number in +91 form. Spaces, dashes and a leading 0 or 91 are accepted."""
    if not isinstance(raw, str):
        raise LeadRejectedError("phone is required")
    digits = re.sub(r"[\s\-().]", "", raw.strip())
    if digits.startswith("+"):
        number = digits
    elif len(digits) == 10:
        number = f"+91{digits}"
    elif len(digits) == 11 and digits.startswith("0"):
        number = f"+91{digits[1:]}"
    elif len(digits) == 12 and digits.startswith("91"):
        number = f"+{digits}"
    else:
        number = digits
    if not _INDIA_MOBILE.match(number):
        raise LeadRejectedError("phone must be an Indian mobile number, for example +919876543210")
    return number


def _text(value: object, name: str, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise LeadRejectedError(f"{name} must be text")
    # One line, so nothing a sender writes can look like a second instruction further on.
    cleaned = " ".join(value.split())
    if len(cleaned) > limit:
        raise LeadRejectedError(f"{name} is longer than {limit} characters")
    return cleaned or None


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class LeadStore:
    def __init__(
        self,
        database_url: str,
        max_size: int = 4,
        *,
        redis_cluster_url: str | None = None,
        redis_remap_host: str | None = None,
    ) -> None:
        self._url = database_url
        self._max_size = max_size
        self._redis_url = redis_cluster_url
        self._redis_remap_host = redis_remap_host
        self._pool: asyncpg.Pool | None = None
        self._redis: RedisCluster | None = None
        self._create_lock = asyncio.Lock()

    async def _get_pool(self) -> asyncpg.Pool:
        async with self._create_lock:
            if self._pool is None:
                self._pool = await asyncpg.create_pool(
                    self._url, min_size=0, max_size=self._max_size, max_inactive_connection_lifetime=30.0
                )
            return self._pool

    async def _notify_dialer(self, lead_id: str, tenant_id: uuid.UUID) -> None:
        if not self._redis_url:
            return
        try:
            if self._redis is None:
                client = RedisCluster.from_url(self._redis_url, decode_responses=True)
                await client.initialize()
                self._redis = client
            await self._redis.xadd(
                LEAD_STREAM_KEY,
                {"lead_id": lead_id, "tenant_id": str(tenant_id)},
                maxlen=1000,
                approximate=True,
            )
        except (RedisError, OSError, TimeoutError):
            # Best-effort wakeup; Postgres fallback poll picks up any missed signal within 0.5 s.
            return

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None

    async def key_owner(self, key: str) -> ApiKeyOwner | None:
        """Who a key belongs to, or None when it is unknown, revoked or expired."""
        if not key.startswith(KEY_PREFIX) or len(key) > 200:
            return None
        pool = await self._get_pool()
        async with pool.acquire() as connection:
            row = await connection.fetchrow("SELECT * FROM arohha_resolve_api_key($1)", hash_key(key))
            if row is None:
                return None
            async with connection.transaction():
                await connection.execute(
                    "SELECT set_config('app.current_tenant_id', $1, true)", str(row["tenant_id"])
                )
                await connection.execute(
                    "UPDATE api_keys SET last_used_at = NOW() WHERE key_id = $1", row["key_id"]
                )
        return ApiKeyOwner(row["tenant_id"], row["key_id"], tuple(row["scopes"]))

    async def create_key(self, tenant_id: uuid.UUID, name: str) -> dict[str, Any]:
        """A new key that may send leads, and nothing else: it may sit in a public web page.

        The key itself is returned once and never stored.
        """
        label = _text(name, "name", _NAME_LIMIT)
        if label is None:
            raise LeadRejectedError("name is required")
        key = KEY_PREFIX + secrets.token_urlsafe(32)
        scopes = [LEADS_SCOPE]
        pool = await self._get_pool()
        async with pool.acquire() as connection, connection.transaction():
            await connection.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
            key_id = await connection.fetchval(
                """
                INSERT INTO api_keys (tenant_id, name, key_prefix, key_hash, scopes)
                VALUES ($1, $2, $3, $4, $5)
                RETURNING key_id
                """,
                tenant_id,
                label,
                key[:20],
                hash_key(key),
                scopes,
            )
        return {"key_id": str(key_id), "name": label, "key": key, "key_prefix": key[:20], "scopes": scopes}

    async def _inbox(
        self, connection: asyncpg.Connection | PoolConnectionProxy, tenant_id: uuid.UUID
    ) -> uuid.UUID:
        """The tenant's lead inbox, created on the first lead."""
        found = await connection.fetchval("SELECT campaign_id FROM campaigns WHERE is_lead_inbox")
        if found is not None:
            return uuid.UUID(str(found))
        declaration = await connection.fetchval("SELECT a2p_declaration_ref FROM tenants")
        if not declaration:
            raise LeadsNotEnabledError(
                "This business has no declaration on file for outbound AI calls, so leads cannot be called."
            )
        fact_graph = await connection.fetchval(
            "SELECT fact_graph_id FROM tenant_fact_graphs WHERE status = 'ACTIVE'"
        )
        if fact_graph is None:
            raise LeadsNotEnabledError(
                "This business has no active fact list, so its agent cannot make calls."
            )
        created = await connection.fetchval(
            """
            INSERT INTO campaigns (tenant_id, name, call_category, trai_route, a2p_declaration_ref,
                                   fact_graph_id, status, is_lead_inbox, calling_window)
            VALUES ($1, 'Leads', 'SERVICE', 'A2P_DECLARED_NUMBER', $2, $3, 'RUNNING', TRUE,
                    'TRAI_09_21_IST')
            ON CONFLICT (tenant_id) WHERE is_lead_inbox DO NOTHING
            RETURNING campaign_id
            """,
            tenant_id,
            declaration,
            fact_graph,
        )
        if created is None:
            created = await connection.fetchval("SELECT campaign_id FROM campaigns WHERE is_lead_inbox")
        return uuid.UUID(str(created))

    async def add_lead(self, tenant_id: uuid.UUID, body: dict[str, Any]) -> dict[str, Any]:
        """Queue one lead to be called. Sending the same number again queues it again."""
        phone = normalise_phone(body.get("phone"))
        name = _text(body.get("name"), "name", _NAME_LIMIT)
        source = _text(body.get("source"), "source", _SOURCE_LIMIT)
        note = _text(body.get("note"), "note", _NOTE_LIMIT)
        raw_agent_id = body.get("agent_id")
        agent_uuid: uuid.UUID | None = None
        if isinstance(raw_agent_id, str) and raw_agent_id.strip():
            try:
                agent_uuid = uuid.UUID(raw_agent_id.strip())
            except ValueError as err:
                raise LeadRejectedError("agent_id must be a valid UUID") from err
        merged_facts: dict[str, Any] = {}
        raw_facts = body.get("dynamic_session_facts")
        if isinstance(raw_facts, dict):
            for k, v in list(raw_facts.items())[:20]:
                key = str(k).strip()[:64]
                if not key:
                    continue
                if isinstance(v, str):
                    merged_facts[key] = v.strip()[:300]
                elif isinstance(v, (int, float, bool)) or v is None:
                    merged_facts[key] = v
        raw_lang = body.get("language_preference")
        if isinstance(raw_lang, str) and raw_lang.strip() in {"te-IN", "hi-IN", "en-IN"}:
            merged_facts["language_preference"] = raw_lang.strip()
        if note:
            merged_facts["note"] = note
        facts = json.dumps(merged_facts, ensure_ascii=False)
        pool = await self._get_pool()
        async with pool.acquire() as connection, connection.transaction():
            await connection.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
            inbox = await self._inbox(connection, tenant_id)
            if agent_uuid is not None:
                valid_agent = await connection.fetchval(
                    "SELECT 1 FROM tenant_agents "
                    "WHERE tenant_id = $1 AND agent_id = $2 AND deleted_at IS NULL",
                    tenant_id,
                    agent_uuid,
                )
                if not valid_agent:
                    raise LeadRejectedError("selected AI agent was not found for this business")
            # A lead that is being rung right now is left as it is. Otherwise it becomes due again,
            # but never sooner than REPEAT_GAP after the last ring.
            row = await connection.fetchrow(
                f"""
                INSERT INTO campaign_leads AS l (tenant_id, campaign_id, phone_e164, customer_name,
                                                 dynamic_session_facts, source, agent_id)
                VALUES ($1, $2, $3, $4, $5::jsonb, $6, $7)
                ON CONFLICT (campaign_id, phone_e164) DO UPDATE SET
                    customer_name = COALESCE(EXCLUDED.customer_name, l.customer_name),
                    dynamic_session_facts = EXCLUDED.dynamic_session_facts,
                    source = COALESCE(EXCLUDED.source, l.source),
                    agent_id = COALESCE(EXCLUDED.agent_id, l.agent_id),
                    status = CASE WHEN l.status = 'DIALLED' THEN l.status ELSE 'PENDING' END,
                    attempts = CASE WHEN l.status = 'DIALLED' THEN l.attempts ELSE 0 END,
                    next_attempt_at = CASE WHEN l.status = 'DIALLED' THEN l.next_attempt_at
                        ELSE GREATEST(NOW(), COALESCE(l.last_attempt_at + INTERVAL '{REPEAT_GAP}', NOW())) END
                RETURNING lead_id, status, next_attempt_at, (xmax = 0) AS created
                """,  # noqa: S608 - the interpolated text is the constant interval above
                tenant_id,
                inbox,
                phone,
                name,
                facts,
                source,
                agent_uuid,
            )
        assert row is not None
        lead_id = str(row["lead_id"])
        await self._notify_dialer(lead_id, tenant_id)
        return {
            "lead_id": lead_id,
            "status": row["status"],
            "created": bool(row["created"]),
            "next_attempt_at": row["next_attempt_at"].isoformat(),
        }


def next_calling_time(now: datetime) -> datetime:
    """``now`` when it is inside the calling hours in India, otherwise the next 09:00 IST."""
    local = now.astimezone(IST)
    opens = local.replace(hour=CALLING_HOURS[0], minute=0, second=0, microsecond=0)
    if local < opens:
        return opens
    if local.hour < CALLING_HOURS[1]:
        return now
    return opens + timedelta(days=1)


async def _check_wallet(connection: Any, tenant_id: uuid.UUID) -> None:
    """The dialer's own rule (phone_calls._check_outbound_balance): the first pulse must be covered."""
    account = await connection.fetchrow(
        "SELECT billing_mode, pulse_cost_paise, credit_limit_paise "
        "FROM billing_accounts WHERE tenant_id = $1",
        tenant_id,
    )
    if account is None:
        raise CallbackRefusedError("This business has no billing account yet, so it cannot place calls.")
    # The wallet balance as the journal defines it: credits minus debits on CUSTOMER_WALLET.
    balance = int(
        await connection.fetchval(
            "SELECT COALESCE(SUM(CASE WHEN credit_account = 'CUSTOMER_WALLET' "
            "THEN amount_paise ELSE 0 END), 0)::bigint "
            "- COALESCE(SUM(CASE WHEN debit_account = 'CUSTOMER_WALLET' "
            "THEN amount_paise ELSE 0 END), 0)::bigint "
            "FROM ledger_journal_entries WHERE tenant_id = $1",
            tenant_id,
        )
        or 0
    )
    pulse_cost = int(account["pulse_cost_paise"])
    if account["billing_mode"] == "PREPAID_WALLET":
        covered = balance >= pulse_cost
    else:
        covered = balance + int(account["credit_limit_paise"]) >= pulse_cost
    if not covered:
        raise CallbackRefusedError("The wallet balance cannot cover a call. Top up to place calls.")


async def queue_callback(
    connection: Any,
    tenant_id: uuid.UUID,
    *,
    phone: str | None,
    question: str,
    call_id: uuid.UUID | None,
    language: str | None,
    now: datetime,
) -> QueuedCallback:
    """Queue a call back to someone whose question the owner has answered.

    Runs on the caller's connection, inside its transaction and the tenant's row-level-security
    scope. The voice worker's dialer places the call like any campaign call: only between 09:00
    and 21:00 IST (on every attempt), never to a number marked do-not-call, with the business's
    declaration and wallet checked before it rings, metered, and with a consent record. The checks
    here refuse early what the dialer would refuse, so the owner learns why now rather than never.
    The lead's note is the caller's own question, which the call treats as what they said, never
    as a fact.
    """
    if not phone:
        raise CallbackRefusedError(
            "The caller's number was not kept for this call, so it cannot be called back."
        )
    try:
        number = normalise_phone(phone)
    except LeadRejectedError:
        raise CallbackRefusedError(
            "The caller's number is not an Indian mobile number, so the agent cannot call it."
        ) from None
    memory = await connection.fetchrow(
        "SELECT do_not_call, customer_name, last_agent_id FROM customer_memory "
        "WHERE tenant_id = $1 AND phone_e164 = $2 AND pii_erased_at IS NULL",
        tenant_id,
        number,
    )
    if memory is not None and memory["do_not_call"]:
        raise CallbackRefusedError("This caller asked not to be called.")
    declaration = await connection.fetchval(
        "SELECT a2p_declaration_ref FROM tenants WHERE tenant_id = $1", tenant_id
    )
    if not declaration:
        raise CallbackRefusedError("This business has no declaration on file for outbound AI calls.")
    fact_graph = await connection.fetchval(
        "SELECT fact_graph_id FROM tenant_fact_graphs WHERE tenant_id = $1 AND status = 'ACTIVE'", tenant_id
    )
    if fact_graph is None:
        raise CallbackRefusedError(
            "This business has no active business knowledge, so its agent cannot call."
        )
    await _check_wallet(connection, tenant_id)

    # One callback campaign per business, found by name: two replies at once must not make two.
    await connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"arohha:callback_campaign:{tenant_id}"
    )
    campaign = await connection.fetchrow(
        "SELECT campaign_id, status FROM campaigns "
        "WHERE tenant_id = $1 AND name = $2 AND NOT is_lead_inbox ORDER BY created_at LIMIT 1",
        tenant_id,
        CALLBACK_CAMPAIGN,
    )
    if campaign is not None and campaign["status"] != "RUNNING":
        raise CallbackRefusedError(
            f"The {CALLBACK_CAMPAIGN} campaign is not running. Resume it in Campaigns to place callbacks."
        )
    if campaign is not None:
        campaign_id = campaign["campaign_id"]
    else:
        campaign_id = await connection.fetchval(
            """
            INSERT INTO campaigns (tenant_id, name, call_category, trai_route, a2p_declaration_ref,
                                   fact_graph_id, status, is_lead_inbox, calling_window)
            VALUES ($1, $2, 'SERVICE', 'A2P_DECLARED_NUMBER', $3, $4, 'RUNNING', FALSE, 'TRAI_09_21_IST')
            RETURNING campaign_id
            """,
            tenant_id,
            CALLBACK_CAMPAIGN,
            declaration,
            fact_graph,
        )

    agent_id = memory["last_agent_id"] if memory is not None else None
    if agent_id is not None and not await connection.fetchval(
        "SELECT 1 FROM tenant_agents WHERE tenant_id = $1 AND agent_id = $2 AND deleted_at IS NULL",
        tenant_id,
        agent_id,
    ):
        agent_id = None
    asked = " ".join(question.split())
    note = asked[:_NOTE_LIMIT]
    # A person being rung right now is left alone. Otherwise the callback is due at the next
    # calling time, and never sooner than REPEAT_GAP after the last ring.
    row = await connection.fetchrow(
        f"""
        INSERT INTO campaign_leads AS l (tenant_id, campaign_id, phone_e164, customer_name,
                                         dynamic_session_facts, source, agent_id, next_attempt_at)
        VALUES ($1, $2, $3, $4, $5::jsonb, $6, $7, $8)
        ON CONFLICT (campaign_id, phone_e164) DO UPDATE SET
            customer_name = COALESCE(EXCLUDED.customer_name, l.customer_name),
            dynamic_session_facts = EXCLUDED.dynamic_session_facts,
            source = EXCLUDED.source,
            agent_id = COALESCE(EXCLUDED.agent_id, l.agent_id),
            status = 'PENDING',
            attempts = 0,
            next_attempt_at = GREATEST(EXCLUDED.next_attempt_at,
                COALESCE(l.last_attempt_at + INTERVAL '{REPEAT_GAP}', EXCLUDED.next_attempt_at))
        WHERE l.status <> 'DIALLED'
        RETURNING lead_id, next_attempt_at
        """,  # noqa: S608 - the interpolated text is the constant interval above
        tenant_id,
        campaign_id,
        number,
        memory["customer_name"] if memory is not None else None,
        json.dumps({"note": note} if note else {}, ensure_ascii=False),
        CALLBACK_SOURCE,
        agent_id,
        next_calling_time(now),
    )
    if row is None:
        raise CallbackRefusedError("A call to this person is being placed right now.")
    await connection.execute(
        """
        INSERT INTO customer_memory (tenant_id, phone_e164, preferred_language, last_call_id,
                                     last_summary, next_callback_at)
        VALUES ($1, $2, $3, $4, $5, $6)
        ON CONFLICT (tenant_id, phone_e164) DO UPDATE SET
            last_summary = EXCLUDED.last_summary,
            next_callback_at = EXCLUDED.next_callback_at
        WHERE customer_memory.pii_erased_at IS NULL
        """,
        tenant_id,
        number,
        language,
        call_id,
        f'Asked on an earlier call: "{asked[:200]}" The business has since answered this.',
        row["next_attempt_at"],
    )
    return QueuedCallback(
        lead_id=uuid.UUID(str(row["lead_id"])),
        campaign_id=uuid.UUID(str(campaign_id)),
        next_attempt_at=row["next_attempt_at"],
    )
