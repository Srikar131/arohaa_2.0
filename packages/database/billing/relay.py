"""The wallet-credit delivery step the outbox relay performs (ADR-005).

The relay in ``apps/api-gateway`` claims due ``outbox_events`` rows and delivers them. For a
``WALLET_CREDIT`` event, delivery means applying it to Redis exactly once and then marking the
row delivered. A credit that lands while the wallet is being rebuilt comes back
``WALLET_NOT_LOADED`` and stays pending for the next attempt.
"""

from __future__ import annotations

import json
from typing import Literal
from uuid import UUID

from billing.runtime import DbConnection
from billing.scripts import BillingScripts
from billing.wallet import credit_wallet

DeliveryStatus = Literal["DELIVERED", "RETRY", "NOT_A_WALLET_CREDIT", "ALREADY_DELIVERED"]


async def deliver_wallet_credit(
    scripts: BillingScripts,
    conn: DbConnection,
    tenant_id: UUID,
    event_id: UUID,
) -> DeliveryStatus:
    row = await conn.fetchrow(
        "SELECT event_type, payload, status FROM outbox_events WHERE tenant_id = $1 AND event_id = $2",
        tenant_id,
        event_id,
    )
    if row is None or row["event_type"] != "WALLET_CREDIT":
        return "NOT_A_WALLET_CREDIT"
    if row["status"] == "DELIVERED":
        return "ALREADY_DELIVERED"

    payload = json.loads(row["payload"])
    amount_paise: int = payload["amount_paise"]
    outcome = await credit_wallet(
        scripts,
        tenant_id=str(tenant_id),
        event_id=str(event_id),
        amount_paise=amount_paise,
    )

    if outcome.code == "WALLET_NOT_LOADED":
        await conn.execute(
            """
            UPDATE outbox_events
            SET attempts = attempts + 1,
                next_attempt_at = NOW() + INTERVAL '1 second',
                last_error = 'WALLET_NOT_LOADED'
            WHERE tenant_id = $1 AND event_id = $2
            """,
            tenant_id,
            event_id,
        )
        return "RETRY"

    await conn.execute(
        """
        UPDATE outbox_events
        SET status = 'DELIVERED', delivered_at = NOW(), attempts = attempts + 1, last_error = NULL
        WHERE tenant_id = $1 AND event_id = $2 AND status <> 'DELIVERED'
        """,
        tenant_id,
        event_id,
    )
    return "DELIVERED"
