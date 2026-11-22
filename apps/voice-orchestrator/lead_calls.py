"""Calls each new lead within seconds of its arrival (FR-47).

A business's website, ad form or CRM posts a lead to the API gateway, which queues it in the
tenant's lead inbox. This loop looks for a due lead every two seconds, claims it so no other
worker rings the same person, and places the call through the phone line. The person hears who
is calling and that it is an AI before anything else, the call is metered like any other, and its
consent row carries the purpose ``LEAD_QUALIFICATION``.

Rules it keeps:

* Calls are placed only between 09:00 and 21:00 India time. A lead that arrives at night waits
  in the queue and is rung when the window opens.
* A person who does not answer is tried again after ten minutes, three times in all.
* The worker never rings more people at once than it can talk to.

The queue is read as the platform role, the only one that sees every tenant's leads. Its grants
on a lead are the status, the attempt count and times, and the call it led to.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Final

import asyncpg
from phone_calls import DialRefusedError, Lead, PhoneCalls, within_calling_hours

logger = logging.getLogger("leads")

POLL_SECONDS: Final = 2.0
MAX_ATTEMPTS: Final = 3
RETRY_AFTER: Final = "10 minutes"
# A lead still marked as being rung after this long belonged to a worker that stopped mid-call.
_STUCK_AFTER: Final = "15 minutes"
_SWEEP_EVERY: Final = 30

_CLAIM: Final = """
    UPDATE campaign_leads AS l
    SET status = 'DIALLED', attempts = l.attempts + 1, last_attempt_at = NOW()
    WHERE l.lead_id = (
        SELECT d.lead_id
        FROM campaign_leads AS d JOIN campaigns AS c ON c.campaign_id = d.campaign_id
        WHERE d.status = 'PENDING' AND d.next_attempt_at <= NOW() AND d.pii_erased_at IS NULL
          AND c.is_lead_inbox AND c.status = 'RUNNING'
        ORDER BY d.next_attempt_at
        LIMIT 1
        FOR UPDATE OF d SKIP LOCKED
    )
    RETURNING l.lead_id, l.tenant_id, l.phone_e164, l.customer_name, l.source,
              l.dynamic_session_facts->>'note' AS note, l.attempts
"""


class LeadDialer:
    """Rings due leads until cancelled."""

    def __init__(self, platform_database_url: str, phone: PhoneCalls) -> None:
        self._url = platform_database_url
        self._phone = phone
        self._connection: asyncpg.Connection | None = None
        self._calls: set[asyncio.Task[None]] = set()

    async def _database(self) -> asyncpg.Connection:
        if self._connection is None or self._connection.is_closed():
            self._connection = await asyncpg.connect(self._url, timeout=10)
        return self._connection

    async def _claim(self) -> Lead | None:
        row = await (await self._database()).fetchrow(_CLAIM)
        if row is None:
            return None
        return Lead(
            lead_id=uuid.UUID(str(row["lead_id"])),
            tenant_id=uuid.UUID(str(row["tenant_id"])),
            phone_e164=str(row["phone_e164"]),
            name=row["customer_name"],
            source=row["source"],
            note=row["note"],
        )

    async def _release_stuck(self) -> None:
        await (await self._database()).execute(
            f"""
            UPDATE campaign_leads
            SET status = CASE WHEN attempts >= $1 THEN 'FAILED' ELSE 'PENDING' END,
                next_attempt_at = NOW() + INTERVAL '{RETRY_AFTER}'
            WHERE status = 'DIALLED' AND last_attempt_at < NOW() - INTERVAL '{_STUCK_AFTER}'
            """,  # noqa: S608 - the interpolated text is the two constant intervals above
            MAX_ATTEMPTS,
        )

    async def _record(self, lead: Lead, outcome: str, call_id: uuid.UUID | None = None) -> None:
        """Write what became of one attempt. ``outcome`` is ANSWERED, NOT_ANSWERED or FAILED."""
        try:
            connection = await asyncpg.connect(self._url, timeout=10)
            try:
                if outcome == "ANSWERED":
                    # The call is linked only if its row was written.
                    await connection.execute(
                        """
                        UPDATE campaign_leads
                        SET status = 'ANSWERED',
                            call_id = (SELECT c.call_id FROM call_sessions AS c WHERE c.call_id = $2)
                        WHERE lead_id = $1
                        """,
                        lead.lead_id,
                        call_id,
                    )
                else:
                    await connection.execute(
                        f"""
                        UPDATE campaign_leads
                        SET status = CASE WHEN attempts >= $2 THEN $3::varchar ELSE 'PENDING' END,
                            next_attempt_at = NOW() + INTERVAL '{RETRY_AFTER}'
                        WHERE lead_id = $1
                        """,  # noqa: S608 - the interpolated text is the constant interval above
                        lead.lead_id,
                        MAX_ATTEMPTS,
                        outcome,
                    )
            finally:
                await connection.close()
        except (asyncpg.PostgresError, OSError, TimeoutError) as error:
            logger.error("the outcome of lead %s was not saved: %s", lead.lead_id, type(error).__name__)

    async def _call(self, lead: Lead) -> None:
        started = asyncio.get_running_loop().time()
        try:
            call_id = await self._phone.call_lead(lead)
        except DialRefusedError as error:
            logger.info("lead %s was not reached: %s", lead.lead_id, error)
            await self._record(lead, "NOT_ANSWERED")
        except Exception:
            logger.exception("the call to lead %s failed", lead.lead_id)
            await self._record(lead, "FAILED")
        else:
            seconds = round(asyncio.get_running_loop().time() - started)
            logger.info("lead %s was called, %d s from ring to end", lead.lead_id, seconds)
            await self._record(lead, "ANSWERED", call_id)

    async def run(self) -> None:
        tick = 0
        while True:
            try:
                if tick % _SWEEP_EVERY == 0:
                    await self._release_stuck()
                tick += 1
                ready = (
                    self._phone.can_dial
                    and not self._phone.busy
                    and within_calling_hours(datetime.now(timezone.utc))  # noqa: UP017
                )
                lead = await self._claim() if ready else None
            except (asyncpg.PostgresError, OSError, TimeoutError) as error:
                logger.warning("the lead queue could not be read: %s", type(error).__name__)
                lead = None
            if lead is not None:
                task = asyncio.create_task(self._call(lead))
                self._calls.add(task)
                task.add_done_callback(self._calls.discard)
                # The next lead waits until this one is ringing, so the count of calls is current.
                await asyncio.sleep(0.5)
                continue
            await asyncio.sleep(POLL_SECONDS)

    async def aclose(self) -> None:
        for task in list(self._calls):
            task.cancel()
        await asyncio.gather(*self._calls, return_exceptions=True)
        if self._connection is not None and not self._connection.is_closed():
            await self._connection.close()
