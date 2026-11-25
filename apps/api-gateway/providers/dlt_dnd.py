"""Operator DLT & TRAI TCCCPR DND preference adapter (DltDndLookupProvider)."""

from __future__ import annotations

import datetime as dt
import json
import urllib.parse
from collections.abc import Callable, Mapping
from typing import Any, ClassVar, Self

from arohha_contracts.provider_gate import ProviderLoadError
from arohha_contracts.providers import (
    DataResidency,
    PreferenceOutcome,
    PreferenceQuery,
    PreferenceResult,
    ProviderRejectedError,
    ProviderUnavailableError,
    SenderRegistration,
    SenderRegistrationStatus,
    TcccprCategory,
)
from providers.gcp_auth import HttpJsonResponse, http_request

_VALID_CATEGORIES: frozenset[str] = frozenset(
    {
        "BANKING_INSURANCE_FINANCIAL",
        "REAL_ESTATE",
        "EDUCATION",
        "HEALTH",
        "CONSUMER_GOODS_AUTOMOBILES",
        "COMMUNICATION_BROADCASTING_ENTERTAINMENT_IT",
        "TOURISM_LEISURE",
        "FOOD_BEVERAGES",
    }
)


class IndiaDltDndLookupProvider:
    """Queries operator-side DLT scrubbing gateway; fails closed with UNKNOWN on lookup misses."""

    adapter_name: ClassVar[str] = "india_dlt"
    residency: ClassVar[DataResidency] = DataResidency.INDIA

    def __init__(
        self,
        *,
        api_base_url: str,
        api_key: str,
        telemarketer_id: str | None = None,
        transport: Callable[..., Any] | None = None,
        now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
    ) -> None:
        self._base_url = api_base_url.rstrip("/")
        self._api_key = api_key
        self._telemarketer_id = telemarketer_id
        self._transport = transport or http_request
        self._now = now

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        base_url = environ.get("DLT_SCRUB_API_URL", "").strip()
        api_key = environ.get("DLT_SCRUB_API_KEY", "").strip()
        telemarketer_id = environ.get("DLT_TELEMARKETER_ID", "").strip() or None
        if not base_url or not api_key or base_url.startswith("<") or api_key.startswith("<"):
            raise ProviderLoadError("DLT_SCRUB_API_URL and DLT_SCRUB_API_KEY are required")
        return cls(api_base_url=base_url, api_key=api_key, telemarketer_id=telemarketer_id)

    async def check_recipient_preference(self, query: PreferenceQuery) -> PreferenceResult:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        payload = json.dumps(
            {
                "recipient_e164": query.recipient_e164,
                "category": query.category,
                "call_kind": query.call_kind,
                "at": query.at.isoformat(),
                "telemarketer_id": self._telemarketer_id,
            },
            separators=(",", ":"),
        ).encode("utf-8")
        try:
            resp: HttpJsonResponse = await self._transport(
                "POST", f"{self._base_url}/v1/dnd/check", headers=headers, body=payload
            )
        except ProviderUnavailableError:
            # Fail-closed contract: UNKNOWN stops promotional dials rather than guessing ALLOWED.
            return PreferenceResult(
                recipient_e164=query.recipient_e164,
                outcome="UNKNOWN",
                blocked_categories=frozenset(),
                block_all_promotional=False,
                checked_at=self._now(),
                source="india_dlt_unreachable",
            )
        if resp.status >= 500 or resp.status == 404:
            return PreferenceResult(
                recipient_e164=query.recipient_e164,
                outcome="UNKNOWN",
                blocked_categories=frozenset(),
                block_all_promotional=False,
                checked_at=self._now(),
                source=f"india_dlt_status_{resp.status}",
            )
        if resp.status >= 400:
            raise ProviderRejectedError(
                f"DLT scrub rejected preference check ({resp.status})", vendor_code=resp.status
            )
        data = resp.json()
        raw_blocked = [
            c for c in (data.get("blocked_categories") or ()) if isinstance(c, str) and c in _VALID_CATEGORIES
        ]
        blocked: frozenset[TcccprCategory] = frozenset(raw_blocked)  # type: ignore[arg-type]
        block_all = bool(data.get("block_all_promotional", False))
        raw_outcome = str(data.get("outcome", "")).upper()
        outcome: PreferenceOutcome
        if raw_outcome in ("ALLOWED", "BLOCKED", "UNKNOWN"):
            outcome = raw_outcome  # type: ignore[assignment]
        elif query.call_kind == "PROMOTIONAL" and (block_all or query.category in blocked):
            outcome = "BLOCKED"
        else:
            outcome = "ALLOWED" if "outcome" in data or "blocked_categories" in data else "UNKNOWN"
        return PreferenceResult(
            recipient_e164=query.recipient_e164,
            outcome=outcome,
            blocked_categories=blocked,
            block_all_promotional=block_all,
            checked_at=self._now(),
            source=str(data.get("source") or "india_dlt"),
        )

    async def lookup_sender_registration(self, principal_entity_id: str) -> SenderRegistration:
        if not principal_entity_id:
            raise ProviderRejectedError("principal_entity_id is required", vendor_code=400)
        headers = {"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"}
        resp: HttpJsonResponse = await self._transport(
            "GET",
            f"{self._base_url}/v1/dlt/senders/{urllib.parse.quote(principal_entity_id, safe='')}",
            headers=headers,
        )
        if resp.status == 404:
            return SenderRegistration(
                principal_entity_id=principal_entity_id,
                status="NOT_REGISTERED",
                telemarketer_id=None,
                header_clis=(),
                consent_template_ids=(),
                dl_template_id=None,
            )
        if resp.status >= 500 or resp.status == 429:
            raise ProviderUnavailableError(
                f"DLT sender registry unavailable ({resp.status})", vendor_code=resp.status
            )
        if resp.status >= 400:
            raise ProviderRejectedError(
                f"DLT sender registry rejected lookup ({resp.status})", vendor_code=resp.status
            )
        data = resp.json()
        raw_status = str(data.get("status", "NOT_REGISTERED")).upper()
        status: SenderRegistrationStatus = "REGISTERED" if raw_status == "REGISTERED" else "NOT_REGISTERED"
        return SenderRegistration(
            principal_entity_id=principal_entity_id,
            status=status,
            telemarketer_id=data.get("telemarketer_id"),
            header_clis=tuple(str(x) for x in (data.get("header_clis") or ())),
            consent_template_ids=tuple(str(x) for x in (data.get("consent_template_ids") or ())),
            dl_template_id=data.get("dl_template_id"),
        )

    async def aclose(self) -> None:
        return None
