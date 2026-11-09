"""Local stand-in for operator-side DLT and DND lookups (FR-10). MOCK_PROVIDER_NOT_FOR_PROD.

P0-V5 Q3 and Q13: scrubbing happens on the Access Provider's DLT platform, not by the sender, and
there is no public DND registry to query. This mock answers from data seeded by the test,
returns ``UNKNOWN`` for a number nobody seeded so the compliance gate has to fail closed, and
carries over the TCCCPR preference categories. No network connection is opened.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import ClassVar, Self

from arohha_contracts.providers import (
    DataResidency,
    PreferenceOutcome,
    PreferenceQuery,
    PreferenceResult,
    SenderRegistration,
    TcccprCategory,
)
from mocks.chaos import ChaosProfile


@dataclass(frozen=True, slots=True)
class _RecipientPreferences:
    blocked_categories: frozenset[TcccprCategory]
    block_all_promotional: bool


class LocalDltDndLookupMock:
    """Answers preference and registration lookups from seeded data."""

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True
    adapter_name: ClassVar[str] = "local_dlt_dnd_lookup_mock"
    residency: ClassVar[DataResidency] = DataResidency.INDIA

    def __init__(
        self,
        *,
        chaos: ChaosProfile | None = None,
        now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
    ) -> None:
        self._chaos = chaos or ChaosProfile()
        self._now = now
        self._recipients: dict[str, _RecipientPreferences] = {}
        self._senders: dict[str, SenderRegistration] = {}
        self.closed = False

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        return cls()

    def seed_recipient(
        self,
        recipient_e164: str,
        *,
        blocked_categories: Iterable[TcccprCategory] = (),
        block_all_promotional: bool = False,
    ) -> None:
        self._recipients[recipient_e164] = _RecipientPreferences(
            blocked_categories=frozenset(blocked_categories),
            block_all_promotional=block_all_promotional,
        )

    def seed_sender(
        self,
        principal_entity_id: str,
        *,
        telemarketer_id: str,
        header_clis: Iterable[str],
        consent_template_ids: Iterable[str] = (),
        dl_template_id: str | None = None,
    ) -> None:
        self._senders[principal_entity_id] = SenderRegistration(
            principal_entity_id=principal_entity_id,
            status="REGISTERED",
            telemarketer_id=telemarketer_id,
            header_clis=tuple(header_clis),
            consent_template_ids=tuple(consent_template_ids),
            dl_template_id=dl_template_id,
        )

    async def check_recipient_preference(self, query: PreferenceQuery) -> PreferenceResult:
        await self._chaos.before_call("check_recipient_preference")
        preferences = self._recipients.get(query.recipient_e164)
        outcome: PreferenceOutcome
        if preferences is None:
            outcome = "UNKNOWN"
            blocked: frozenset[TcccprCategory] = frozenset()
            block_all = False
        else:
            blocked = preferences.blocked_categories
            block_all = preferences.block_all_promotional
            promotional_block = block_all or query.category in blocked
            # Service and transactional calls are not blocked by the preference registry
            # (TCCCPR Third Amendment; P0-V5 Q3).
            outcome = "BLOCKED" if promotional_block and query.call_kind == "PROMOTIONAL" else "ALLOWED"
        return PreferenceResult(
            recipient_e164=query.recipient_e164,
            outcome=outcome,
            blocked_categories=blocked,
            block_all_promotional=block_all,
            checked_at=self._now(),
            source=self.adapter_name,
        )

    async def lookup_sender_registration(self, principal_entity_id: str) -> SenderRegistration:
        await self._chaos.before_call("lookup_sender_registration")
        return self._senders.get(
            principal_entity_id,
            SenderRegistration(
                principal_entity_id=principal_entity_id,
                status="NOT_REGISTERED",
                telemarketer_id=None,
                header_clis=(),
                consent_template_ids=(),
                dl_template_id=None,
            ),
        )

    async def aclose(self) -> None:
        self.closed = True
