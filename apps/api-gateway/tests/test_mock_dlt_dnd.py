"""The DLT and DND lookup mock (FR-10, P0-V5 Q3): fail-closed for unknown numbers."""

from __future__ import annotations

import datetime as dt

import pytest
from mocks.chaos import ChaosProfile
from mocks.dlt_dnd import LocalDltDndLookupMock

from arohha_contracts.providers import (
    DltDndLookupProvider,
    PreferenceQuery,
    ProviderUnavailableError,
    TcccprCallKind,
    TcccprCategory,
)

NOW = dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.UTC)
RECIPIENT = "+919812345678"


def query(category: TcccprCategory = "HEALTH", call_kind: TcccprCallKind = "PROMOTIONAL") -> PreferenceQuery:
    return PreferenceQuery(recipient_e164=RECIPIENT, category=category, call_kind=call_kind, at=NOW)


def test_mock_conforms_to_the_port() -> None:
    adapter: DltDndLookupProvider = LocalDltDndLookupMock()
    assert isinstance(adapter, DltDndLookupProvider)


async def test_an_unknown_number_is_unknown_so_the_compliance_gate_fails_closed() -> None:
    result = await LocalDltDndLookupMock().check_recipient_preference(query())
    assert result.outcome == "UNKNOWN"
    assert result.source == "local_dlt_dnd_lookup_mock"


async def test_promotional_calls_respect_blocked_categories() -> None:
    mock = LocalDltDndLookupMock()
    mock.seed_recipient(RECIPIENT, blocked_categories=("HEALTH",))
    assert (await mock.check_recipient_preference(query("HEALTH"))).outcome == "BLOCKED"
    assert (await mock.check_recipient_preference(query("EDUCATION"))).outcome == "ALLOWED"


async def test_block_all_promotional_blocks_every_category() -> None:
    mock = LocalDltDndLookupMock()
    mock.seed_recipient(RECIPIENT, block_all_promotional=True)
    result = await mock.check_recipient_preference(query("EDUCATION"))
    assert result.outcome == "BLOCKED"
    assert result.block_all_promotional is True


async def test_service_calls_are_not_blocked_by_preferences() -> None:
    mock = LocalDltDndLookupMock()
    mock.seed_recipient(RECIPIENT, block_all_promotional=True, blocked_categories=("HEALTH",))
    assert (await mock.check_recipient_preference(query("HEALTH", "SERVICE"))).outcome == "ALLOWED"
    assert (await mock.check_recipient_preference(query("HEALTH", "TRANSACTIONAL"))).outcome == "ALLOWED"


async def test_sender_registration_lookup() -> None:
    mock = LocalDltDndLookupMock()
    mock.seed_sender(
        "PE-123", telemarketer_id="TM-9", header_clis=("+911408821900",), consent_template_ids=("CT-1",)
    )
    registered = await mock.lookup_sender_registration("PE-123")
    assert registered.status == "REGISTERED"
    assert registered.dl_template_id is None
    assert (await mock.lookup_sender_registration("PE-404")).status == "NOT_REGISTERED"


async def test_chaos_failure_is_reported() -> None:
    mock = LocalDltDndLookupMock(chaos=ChaosProfile(fail_next=1))
    with pytest.raises(ProviderUnavailableError):
        await mock.check_recipient_preference(query())
