"""An owner's reply to a Needs you question: the fact it saves and the callback it queues.

The database is a fake that answers the reply's queries and records its writes, so these tests
show what the reply asks Postgres to do, not that Postgres accepts it under row-level security.
The voice worker's own template and verifier code is loaded from its app to show that the next
call says the saved answer.
"""

from __future__ import annotations

import copy
import importlib
import json
import sys
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from customer_store import CustomerStore
from escalation_service import EscalationReplyRequest, EscalationService, apply_owner_reply
from fact_builder import CompiledFactBundle, OwnerAnswerRejected, add_owner_answer, build_manual_fact_graph
from lead_store import CALLBACK_CAMPAIGN, CALLBACK_SOURCE, next_calling_time

IST = timezone(timedelta(hours=5, minutes=30))
TENANT = uuid.UUID("11111111-1111-4111-8111-111111111111")
ESCALATION = uuid.UUID("22222222-2222-4222-8222-222222222222")
CALL = uuid.UUID("33333333-3333-4333-8333-333333333333")
ACTIVE_ID = uuid.UUID("44444444-4444-4444-8444-444444444444")
NEW_ID = uuid.UUID("55555555-5555-4555-8555-555555555555")
OWNER = uuid.UUID("66666666-6666-4666-8666-666666666666")
CAMPAIGN = uuid.UUID("77777777-7777-4777-8777-777777777777")
LEAD = uuid.UUID("88888888-8888-4888-8888-888888888888")
VOICE_APP = Path(__file__).resolve().parents[2] / "voice-orchestrator"

QUESTION = "Do you sell gift vouchers?"
ANSWER = "Yes, we sell gift vouchers at the front desk."
TELUGU_ANSWER = "అవునండి, మా దగ్గర గిఫ్ట్ వోచర్లు ఉన్నాయి."
CALLER = "+919876543210"
_JSON_COLUMNS = (
    "canonical_json",
    "entity_price_map",
    "policy_claim_map",
    "hours_map",
    "fact_map",
    "item_lexicon",
)


def _active() -> dict[str, Any]:
    """The ACTIVE row of a business compiled the way the portal compiles one, JSON decoded."""
    bundle = build_manual_fact_graph(
        {
            "legal_name": "Sri Sai Bakery Private Limited",
            "brand_name": "Sri Sai Bakery",
            "industry_vertical": "BAKERY",
            "address": {
                "line1": "Road No 12",
                "city": "Hyderabad",
                "state": "Telangana",
                "pincode": "500034",
            },
            "items": [{"name": "Plum Cake", "price_inr": 450, "synonyms": ["plum cake"]}],
            "policies": [{"key": "home_delivery", "label": "Home delivery", "value": True}],
        }
    )
    row = {
        "fact_graph_id": ACTIVE_ID,
        "version_number": 1,
        "compiled_prompt_prefix": bundle.compiled_prompt_prefix,
        "strict_bargaining_policy": bundle.bargaining_policy,
        "max_discount_pct": bundle.max_discount_pct,
    }
    for column in _JSON_COLUMNS:
        # Through JSON, as Postgres stores and returns the maps.
        row[column] = json.loads(json.dumps(getattr(bundle, column)))
    return row


def _stored_row() -> dict[str, Any]:
    """The ACTIVE row as asyncpg returns it without a JSON codec: the maps as text."""
    row = _active()
    for column in _JSON_COLUMNS:
        row[column] = json.dumps(row[column])
    return row


def _escalation(**changes: Any) -> dict[str, Any]:
    return {
        "call_id": CALL,
        "caller_phone": CALLER,
        "caller_language": "en-IN",
        "intent_category": "UNVERIFIED_QUESTION",
        "unverified_question_transcript": QUESTION,
        "unverified_question_summary": QUESTION,
        **changes,
    }


# ---------------------------------------------------------------------------
# The answer as a fact
# ---------------------------------------------------------------------------


def test_owner_answer_becomes_a_verified_policy_and_nothing_else_changes() -> None:
    active = _active()
    saved = add_owner_answer(active, question=QUESTION, answer=ANSWER)
    bundle = saved.bundle

    assert (saved.policy_key, saved.value, saved.replaced) == ("gift_vouchers", True, False)
    assert saved.languages == ("te-IN", "hi-IN", "en-IN")
    assert bundle.policy_claim_map == {**active["policy_claim_map"], "gift_vouchers": True}
    expected_canonical = copy.deepcopy(active["canonical_json"])
    expected_canonical["verified_policy_claims"]["gift_vouchers"] = True
    assert bundle.canonical_json == expected_canonical
    for suffix in ("en", "te", "hi"):
        assert bundle.fact_map[f"FACT.say_gift_vouchers_{suffix}"] == {"fact_type": "TEXT", "value": ANSWER}
    assert {k: v for k, v in bundle.fact_map.items() if "gift_vouchers" not in k} == active["fact_map"]
    assert bundle.entity_price_map == active["entity_price_map"]
    assert bundle.hours_map == active["hours_map"]
    assert bundle.item_lexicon == active["item_lexicon"]
    assert (bundle.bargaining_policy, bundle.max_discount_pct) == (
        active["strict_bargaining_policy"],
        active["max_discount_pct"],
    )
    lines = bundle.compiled_prompt_prefix.split("\n")
    start = lines.index("POLICIES (template POLICY with the policy_key)")
    assert lines[start + 1 : start + 4] == ["- gift_vouchers: yes", "- home_delivery: yes", ""]
    assert (
        bundle.compiled_prompt_prefix.replace("- gift_vouchers: yes\n", "")
        == active["compiled_prompt_prefix"]
    )


def test_a_no_on_an_existing_policy_replaces_it() -> None:
    saved = add_owner_answer(
        _active(), question="Do you do home delivery?", answer="Sorry, we don't do home delivery any more."
    )
    assert (saved.policy_key, saved.value, saved.replaced) == ("home_delivery", False, True)
    assert saved.bundle.policy_claim_map["home_delivery"] is False
    assert (
        saved.bundle.fact_map["FACT.say_home_delivery_en"]["value"]
        == "Sorry, we don't do home delivery any more."
    )
    assert "- home_delivery: no" in saved.bundle.compiled_prompt_prefix
    assert "- home_delivery: yes" not in saved.bundle.compiled_prompt_prefix


def test_a_changed_answer_in_one_language_removes_the_old_sentences_in_the_others() -> None:
    saved = add_owner_answer(
        _active(), question="హోమ్ డెలివరీ ఉందా?", answer="లేదండి, హోమ్ డెలివరీ లేదు.", topic="Home delivery"
    )
    assert (saved.policy_key, saved.value, saved.languages) == ("home_delivery", False, ("te-IN",))
    facts = saved.bundle.fact_map
    assert facts["FACT.say_home_delivery_te"]["value"] == "లేదండి, హోమ్ డెలివరీ లేదు."
    assert "FACT.say_home_delivery_en" not in facts
    assert "FACT.say_home_delivery_hi" not in facts


def test_a_hindi_answer_is_kept_for_hindi_calls() -> None:
    saved = add_owner_answer(
        _active(), question="Kya aap gift voucher dete ho?", answer="जी हाँ, गिफ्ट वाउचर मिलते हैं"
    )
    assert (saved.policy_key, saved.value, saved.languages) == ("gift_voucher", True, ("hi-IN",))
    assert saved.bundle.fact_map["FACT.say_gift_voucher_hi"]["value"] == "जी हाँ, गिफ्ट वाउचर मिलते हैं।"


def test_a_question_in_telugu_script_needs_the_owner_to_name_the_topic() -> None:
    question = "మీ దగ్గర గిఫ్ట్ వోచర్లు ఉన్నాయా?"
    for answer in (ANSWER, TELUGU_ANSWER):
        with pytest.raises(OwnerAnswerRejected, match="not clear what topic"):
            add_owner_answer(_active(), question=question, answer=answer)
    named = add_owner_answer(_active(), question=question, answer=TELUGU_ANSWER, topic="Gift vouchers")
    assert (named.policy_key, named.languages) == ("gift_vouchers", ("te-IN",))


def test_no_problem_is_a_yes_and_the_business_name_is_not_a_topic() -> None:
    saved = add_owner_answer(
        _active(),
        question="Can Sri Sai Bakery gift wrap a cake?",
        answer="No problem, we gift wrap anything.",
    )
    assert (saved.policy_key, saved.value) == ("gift_wrap", True)


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ("Yes, vouchers start at ₹500.", "number"),
        ("Yes, in two sizes.", "number"),
        ("Yes, but only on Sundays.", "opening days or hours"),
        ("Yes, वाउचर మిలతాయి.", "one script"),
        ("Yes. " + "We really do. " * 30, "longer than 300"),
        ("   ", "empty"),
    ],
)
def test_answers_the_agent_could_not_say_safely_are_not_saved(answer: str, reason: str) -> None:
    with pytest.raises(OwnerAnswerRejected, match=reason):
        add_owner_answer(_active(), question=QUESTION, answer=answer)


@pytest.fixture(scope="module")
def voice() -> Iterator[tuple[Any, Any]]:
    """The voice worker's template and verifier modules, loaded from its app for this module."""
    saved_path = list(sys.path)
    saved_modules = {name: mod for name, mod in sys.modules.items() if name.split(".")[0] == "pipeline"}
    sys.path.insert(0, str(VOICE_APP))
    try:
        yield (
            importlib.import_module("pipeline.answer_templates"),
            importlib.import_module("pipeline.zero_guess_verifier"),
        )
    finally:
        sys.path[:] = saved_path
        for name in [name for name in sys.modules if name.split(".")[0] == "pipeline"]:
            del sys.modules[name]
        sys.modules.update(saved_modules)


def _document(source: dict[str, Any] | CompiledFactBundle, version: int) -> dict[str, Any]:
    """The maps document the voice worker builds from a stored row (tenant_facts.py)."""
    if isinstance(source, CompiledFactBundle):
        columns = {column: getattr(source, column) for column in _JSON_COLUMNS}
        bargaining = source.bargaining_policy
    else:
        columns, bargaining = source, source["strict_bargaining_policy"]
    document = {
        "fact_graph_id": str(uuid.uuid4()),
        "version_number": version,
        "bargaining_policy": bargaining,
        **{column: columns[column] for column in _JSON_COLUMNS if column != "canonical_json"},
    }
    stored: dict[str, Any] = json.loads(json.dumps(document))
    return stored


def _ask(voice: tuple[Any, Any], document: dict[str, Any], language: str, key: str = "gift_vouchers") -> Any:
    templates, verifier = voice
    data = templates.TemplateData.from_document(document)
    context = verifier.VerifyContext(
        caller_last_turn=QUESTION, now_ist=datetime(2026, 12, 7, 11, 0, tzinfo=IST), language=language
    )
    return templates.speak_answer(
        {"template": "POLICY", "policy_key": key}, data, verifier.SessionFacts(), context
    )


def test_the_next_call_says_the_saved_answer_in_every_language_it_was_saved_in(
    voice: tuple[Any, Any],
) -> None:
    active = _active()
    before = _document(active, 1)
    after = _document(add_owner_answer(active, question=QUESTION, answer=ANSWER).bundle, 2)

    assert _ask(voice, before, "en-IN").escalated  # nothing to say before the owner answered
    for language in ("en-IN", "te-IN", "hi-IN"):
        spoken = _ask(voice, after, language)
        assert not spoken.escalated, spoken.reason
        assert spoken.clauses == (ANSWER,)


def test_an_answer_saved_in_telugu_is_said_on_telugu_calls_and_escalates_on_others(
    voice: tuple[Any, Any],
) -> None:
    saved = add_owner_answer(_active(), question=QUESTION, answer=TELUGU_ANSWER, topic="gift vouchers")
    document = _document(saved.bundle, 2)
    spoken = _ask(voice, document, "te-IN")
    assert not spoken.escalated, spoken.reason
    assert spoken.clauses == (TELUGU_ANSWER,)
    assert _ask(voice, document, "en-IN").escalated


# ---------------------------------------------------------------------------
# The calling window
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("now", "due"),
    [
        (datetime(2026, 12, 7, 11, 30, tzinfo=IST), datetime(2026, 12, 7, 11, 30, tzinfo=IST)),
        (datetime(2026, 12, 7, 9, 0, tzinfo=IST), datetime(2026, 12, 7, 9, 0, tzinfo=IST)),
        (datetime(2026, 12, 7, 20, 59, tzinfo=IST), datetime(2026, 12, 7, 20, 59, tzinfo=IST)),
        (datetime(2026, 12, 7, 21, 0, tzinfo=IST), datetime(2026, 12, 8, 9, 0, tzinfo=IST)),
        (datetime(2026, 12, 7, 23, 45, tzinfo=IST), datetime(2026, 12, 8, 9, 0, tzinfo=IST)),
        (datetime(2026, 12, 7, 6, 15, tzinfo=IST), datetime(2026, 12, 7, 9, 0, tzinfo=IST)),
        # 01:00 UTC is 06:30 IST.
        (datetime(2026, 12, 7, 1, 0, tzinfo=UTC), datetime(2026, 12, 7, 9, 0, tzinfo=IST)),
    ],
)
def test_a_callback_is_due_inside_nine_to_nine_india_time(now: datetime, due: datetime) -> None:
    assert next_calling_time(now) == due


# ---------------------------------------------------------------------------
# The reply, end to end on a fake connection
# ---------------------------------------------------------------------------


class FakeDb:
    """A connection that answers the reply's queries from fixed rows and records every write."""

    def __init__(
        self,
        *,
        escalation: dict[str, Any] | None = None,
        active: dict[str, Any] | None = None,
        memory: dict[str, Any] | None = None,
        balance: int = 10_000,
        campaign: dict[str, Any] | None = None,
        in_call: bool = False,
    ) -> None:
        self.escalation = escalation
        self.active = active
        self.memory = memory
        self.balance = balance
        self.campaign = campaign
        self.in_call = in_call
        self.writes: list[tuple[str, tuple[Any, ...]]] = []
        self.tenant_scope: str | None = None  # app.current_tenant_id, once set

    @classmethod
    def ready(cls, **changes: Any) -> FakeDb:
        return cls(**{"escalation": _escalation(), "active": _stored_row(), **changes})

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        mark = len(self.writes)
        try:
            yield
        except BaseException:
            del self.writes[mark:]  # the savepoint rolls back
            raise

    def _write(self, sql: str, args: tuple[Any, ...]) -> str:
        query = " ".join(sql.split())
        if not query.startswith("SELECT"):
            self.writes.append((query, args))
        return query

    def wrote(self, prefix: str) -> list[tuple[str, tuple[Any, ...]]]:
        return [(query, args) for query, args in self.writes if query.startswith(prefix)]

    async def execute(self, sql: str, *args: Any) -> str:
        if "set_config('app.current_tenant_id'" in self._write(sql, args):
            self.tenant_scope = args[0]
        return "OK"

    async def fetchrow(self, sql: str, *args: Any) -> dict[str, Any] | None:
        query = self._write(sql, args)
        if "FROM needs_you_escalations" in query:
            return self.escalation
        if query.startswith("INSERT INTO tenant_fact_graphs"):
            return {"fact_graph_id": NEW_ID, "version_number": args[1], "status": args[2]}
        if "FROM tenant_fact_graphs" in query:
            return self.active
        if "FROM customer_memory" in query:
            return self.memory
        if "FROM billing_accounts" in query:
            return {"billing_mode": "PREPAID_WALLET", "pulse_cost_paise": 150, "credit_limit_paise": 0}
        if "FROM campaigns" in query:
            return self.campaign
        if query.startswith("INSERT INTO campaign_leads"):
            return None if self.in_call else {"lead_id": LEAD, "next_attempt_at": args[7]}
        raise AssertionError(f"unexpected fetchrow: {query}")

    async def fetchval(self, sql: str, *args: Any) -> Any:
        query = self._write(sql, args)
        if query.startswith("INSERT INTO campaigns"):
            return CAMPAIGN
        if "a2p_declaration_ref" in query:
            return "A2P-DECL-7"
        if query.startswith("SELECT fact_graph_id FROM tenant_fact_graphs"):
            return NEW_ID
        if "ledger_journal_entries" in query:
            return self.balance
        if "MAX(version_number)" in query:
            return 2
        if "FROM tenant_agents" in query:
            return 1
        raise AssertionError(f"unexpected fetchval: {query}")


def _reply(**changes: Any) -> EscalationReplyRequest:
    return EscalationReplyRequest(
        **{"reply_text": ANSWER, "save_to_fact_graph": True, "schedule_callback": True, **changes}
    )


async def test_a_reply_saves_the_fact_and_queues_the_callback_in_one_transaction() -> None:
    db = FakeDb.ready()
    now = datetime(2026, 12, 7, 11, 30, tzinfo=IST)
    result = await apply_owner_reply(db, TENANT, ESCALATION, _reply(actor_user_id=OWNER), now=now)

    assert result is not None
    assert result["promoted_to_fact_graph"] is True
    assert result["fact"] == {
        "fact_graph_id": str(NEW_ID),
        "version_number": 2,
        "policy_key": "gift_vouchers",
        "value": True,
        "languages": ["te-IN", "hi-IN", "en-IN"],
        "replaced_existing_policy": False,
    }
    assert result["callback_scheduled"] is True
    assert result["callback"] == {
        "lead_id": str(LEAD),
        "campaign_id": str(CAMPAIGN),
        "next_attempt_at": now.isoformat(),
        "calling_window": "TRAI_09_21_IST",
    }
    assert result["fact_not_saved_reason"] is None
    assert result["callback_not_scheduled_reason"] is None

    # The new version replaces the ACTIVE one.
    assert db.wrote("UPDATE tenant_fact_graphs SET status = 'ARCHIVED'")
    ((_, graph),) = db.wrote("INSERT INTO tenant_fact_graphs")
    assert graph[2] == "ACTIVE"
    assert "- gift_vouchers: yes" in graph[4]
    assert json.loads(graph[6])["gift_vouchers"] is True
    assert json.loads(graph[8])["FACT.say_gift_vouchers_en"] == {"fact_type": "TEXT", "value": ANSWER}

    ((audit_sql, audit),) = db.wrote("INSERT INTO audit_logs")
    assert "'FACT_GRAPH_OWNER_ANSWER_ADDED', 'tenant_fact_graphs'" in audit_sql
    assert audit[:4] == (TENANT, OWNER, "USER", str(NEW_ID))
    assert json.loads(audit[4]) == {
        "escalation_id": str(ESCALATION),
        "previous_fact_graph_id": str(ACTIVE_ID),
        "version_number": 2,
        "policy_key": "gift_vouchers",
        "replaced_existing_policy": False,
        "via": "PORTAL",
    }

    # The callback campaign keeps to the calling hours, and the lead carries the caller's question.
    ((campaign_sql, campaign),) = db.wrote("INSERT INTO campaigns")
    assert "'RUNNING', FALSE, 'TRAI_09_21_IST'" in campaign_sql
    assert campaign == (TENANT, CALLBACK_CAMPAIGN, "A2P-DECL-7", NEW_ID)
    ((_, lead),) = db.wrote("INSERT INTO campaign_leads")
    assert lead[:3] == (TENANT, CAMPAIGN, CALLER)
    assert json.loads(lead[4]) == {"note": QUESTION}
    assert (lead[5], lead[7]) == (CALLBACK_SOURCE, now)
    ((_, memory),) = db.wrote("INSERT INTO customer_memory")
    assert memory[5] == now
    assert ANSWER not in memory[4]  # caller notes never carry the owner's unverified text

    ((_, escalation),) = db.wrote("UPDATE needs_you_escalations")
    assert escalation == (ESCALATION, ANSWER, True)
    ((_, outbox),) = db.wrote("INSERT INTO outbox_events")
    event = json.loads(outbox[1])
    assert (event["promoted_to_fact_graph"], event["policy_key"], event["schedule_callback"]) == (
        True,
        "gift_vouchers",
        True,
    )
    assert event["callback_due_at"] == now.isoformat()


async def test_a_callback_asked_for_at_night_is_due_at_nine_the_next_morning() -> None:
    db = FakeDb.ready()
    result = await apply_owner_reply(
        db, TENANT, ESCALATION, _reply(), now=datetime(2026, 12, 7, 22, 15, tzinfo=IST)
    )
    assert result is not None
    assert result["callback"]["next_attempt_at"] == "2026-12-08T09:00:00+05:30"


@pytest.mark.parametrize(
    ("db", "reason"),
    [
        (lambda: FakeDb.ready(escalation=_escalation(caller_phone=None)), "number was not kept"),
        (lambda: FakeDb.ready(escalation=_escalation(caller_phone="+14155550100")), "not an Indian mobile"),
        (
            lambda: FakeDb.ready(memory={"do_not_call": True, "customer_name": None, "last_agent_id": None}),
            "asked not to be called",
        ),
        (lambda: FakeDb.ready(balance=0), "wallet balance cannot cover"),
        (lambda: FakeDb.ready(campaign={"campaign_id": CAMPAIGN, "status": "PAUSED"}), "not running"),
        (lambda: FakeDb.ready(in_call=True), "being placed right now"),
        (lambda: FakeDb.ready(escalation=_escalation(caller_language="hi-IN")), "Hindi"),
    ],
)
async def test_a_refused_callback_leaves_no_lead_and_keeps_the_saved_fact(db: Any, reason: str) -> None:
    fake = db()
    request = _reply(reply_text=TELUGU_ANSWER, fact_topic="gift vouchers") if "Hindi" in reason else _reply()
    result = await apply_owner_reply(
        fake, TENANT, ESCALATION, request, now=datetime(2026, 12, 7, 11, 0, tzinfo=IST)
    )
    assert result is not None
    assert result["promoted_to_fact_graph"] is True
    assert result["callback_scheduled"] is False
    assert reason in result["callback_not_scheduled_reason"]
    assert not fake.wrote("INSERT INTO campaign_leads")
    assert not fake.wrote("INSERT INTO customer_memory")


async def test_an_answer_with_a_number_is_recorded_but_neither_saved_nor_called_back() -> None:
    db = FakeDb.ready()
    result = await apply_owner_reply(
        db, TENANT, ESCALATION, _reply(reply_text="Yes, vouchers start at 500 rupees.")
    )
    assert result is not None
    assert result["promoted_to_fact_graph"] is False
    assert "number" in result["fact_not_saved_reason"]
    assert result["callback_scheduled"] is False
    assert "only when the answer is saved" in result["callback_not_scheduled_reason"]
    assert not db.wrote("INSERT INTO tenant_fact_graphs")
    assert not db.wrote("INSERT INTO campaign_leads")
    ((_, escalation),) = db.wrote("UPDATE needs_you_escalations")
    assert escalation == (ESCALATION, "Yes, vouchers start at 500 rupees.", False)


async def test_a_reply_without_the_flags_only_closes_the_question() -> None:
    db = FakeDb.ready()
    result = await apply_owner_reply(
        db, TENANT, ESCALATION, _reply(save_to_fact_graph=False, schedule_callback=False)
    )
    assert result is not None
    assert (result["promoted_to_fact_graph"], result["callback_scheduled"]) == (False, False)
    assert (result["fact_not_saved_reason"], result["callback_not_scheduled_reason"]) == (None, None)
    assert [query.split(" ")[0:3] for query, _ in db.writes] == [
        ["UPDATE", "needs_you_escalations", "SET"],
        ["INSERT", "INTO", "outbox_events"],
    ]


async def test_an_alert_has_no_answer_to_save() -> None:
    db = FakeDb.ready(escalation=_escalation(intent_category="CALL_REFUSED_NO_BALANCE"))
    result = await apply_owner_reply(db, TENANT, ESCALATION, _reply(schedule_callback=False))
    assert result is not None
    assert result["promoted_to_fact_graph"] is False
    assert result["fact_not_saved_reason"].startswith("This is an alert")


async def test_a_business_without_knowledge_cannot_save_the_answer() -> None:
    db = FakeDb.ready(active=None)
    result = await apply_owner_reply(db, TENANT, ESCALATION, _reply(schedule_callback=False))
    assert result is not None
    assert result["fact_not_saved_reason"].startswith("Your business knowledge is not set up")


async def test_a_question_that_is_not_open_changes_nothing() -> None:
    db = FakeDb.ready(escalation=None)
    assert await apply_owner_reply(db, TENANT, ESCALATION, _reply()) is None
    assert db.writes == []


class _PlatformPool:
    """The escalation lookup as the platform role, with the business filter the database applies."""

    async def fetchrow(self, _sql: str, escalation_id: uuid.UUID, tenant_id: uuid.UUID | None) -> Any:
        if escalation_id != ESCALATION or tenant_id not in (None, TENANT):
            return None
        return {"tenant_id": TENANT}


class _AppPool:
    def __init__(self, db: FakeDb) -> None:
        self.db = db
        self.acquired = 0

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[FakeDb]:
        self.acquired += 1
        yield self.db


async def test_a_portal_reply_goes_through_the_escalation_service_for_the_signed_in_business() -> None:
    db = FakeDb.ready()
    app_pool = _AppPool(db)
    service = EscalationService("postgresql://app", "postgresql://platform")

    async def pools() -> tuple[Any, Any]:
        return app_pool, _PlatformPool()

    service._pools = pools  # type: ignore[method-assign]
    store = CustomerStore.__new__(CustomerStore)
    result = await store.reply_escalation(
        TENANT,
        ESCALATION,
        owner_response_text=ANSWER,
        promote_to_fact_graph=True,
        escalation_service=service,
        schedule_callback=True,
        actor_user_id=OWNER,
    )
    assert (result["promoted_to_fact_graph"], result["callback_scheduled"]) == (True, True)
    assert db.tenant_scope == str(TENANT)
    ((_, audit),) = db.wrote("INSERT INTO audit_logs")
    assert audit[1:3] == (OWNER, "USER")
    assert json.loads(audit[4])["via"] == "PORTAL"

    another_business = uuid.UUID("99999999-9999-4999-8999-999999999999")
    with pytest.raises(LookupError):
        await store.reply_escalation(
            another_business,
            ESCALATION,
            owner_response_text=ANSWER,
            promote_to_fact_graph=True,
            escalation_service=service,
        )
    assert app_pool.acquired == 1, "another business's reply never reaches a tenant connection"


async def test_without_the_service_a_portal_reply_runs_in_the_tenant_transaction() -> None:
    db = FakeDb.ready()
    store = CustomerStore.__new__(CustomerStore)

    @asynccontextmanager
    async def tenant_tx(tenant_id: uuid.UUID) -> AsyncIterator[FakeDb]:
        assert tenant_id == TENANT
        yield db

    store._tenant_tx = tenant_tx  # type: ignore[method-assign]
    result = await store.reply_escalation(
        TENANT,
        ESCALATION,
        owner_response_text=ANSWER,
        promote_to_fact_graph=True,
        escalation_service=None,
        schedule_callback=True,
        actor_user_id=OWNER,
    )
    assert (result["promoted_to_fact_graph"], result["callback_scheduled"]) == (True, True)
    ((_, audit),) = db.wrote("INSERT INTO audit_logs")
    assert audit[1:3] == (OWNER, "USER")
    assert json.loads(audit[4])["via"] == "PORTAL"

    db.escalation = None
    with pytest.raises(LookupError):
        await store.reply_escalation(
            TENANT,
            ESCALATION,
            owner_response_text=ANSWER,
            promote_to_fact_graph=True,
            escalation_service=None,
        )
