"""Acceptance test 4: restricted words in every launch language and script.

Each row is a clause in one language mode, the header policy claims it declares
(``None`` means no declaration) and the expected result. Native script comes
first per SC-143. The base map has parking true, home visit false, cashless
insurance unspecified, credit false and max_discount_pct 0.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import pytest
from pipeline.answer_templates import TemplateData, check_free_text
from pipeline.number_normalizer import tokenize
from pipeline.restricted_lexicon import RestrictedCategory, find_restricted_mentions
from pipeline.zero_guess_verifier import BlockReason, CompiledMaps, SessionFacts, verify

from tests.fixture_data import context, header, make_maps

BLOCK = BlockReason.BLOCKED_POLICY


@dataclass(frozen=True)
class Row:
    mode: str
    category: RestrictedCategory
    clause: str
    claims: Mapping[str, bool | str] | None = None
    status: str = "VERIFIED"
    reason: BlockReason | None = None
    maps_with_free_key: bool = False


P = RestrictedCategory.PARKING
INS = RestrictedCategory.INSURANCE
D = RestrictedCategory.DISCOUNT
H = RestrictedCategory.HOME_VISIT
F = RestrictedCategory.FREE
C = RestrictedCategory.CREDIT_UDHAAR

MAX_DISCOUNT_FALSE = {"max_discount_pct": False}
HOME_FALSE = {"home_visit_available": False}
CREDIT_FALSE = {"credit_or_udhaar_allowed": False}
PARKING_TRUE = {"parking_available": True}
FREE_KEY_TRUE = {"first_visit_free": True}

ROWS = [
    # Telugu (native script).
    Row("te-IN", P, "మా క్లినిక్ దగ్గర పార్కింగ్ ఉంది సార్.", reason=BLOCK),
    Row("te-IN", P, "మా క్లినిక్ దగ్గర పార్కింగ్ ఉంది సార్.", claims=PARKING_TRUE),
    Row("te-IN", INS, "మేము క్యాష్లెస్ ఇన్సూరెన్స్ తీసుకుంటాము.", reason=BLOCK),
    Row("te-IN", INS, "ఇన్సూరెన్స్ గురించి ఓనర్ ని అడిగి చెప్తాను.", status="ESCALATE"),
    Row("te-IN", D, "మీకు డిస్కౌంట్ ఇస్తాము.", reason=BLOCK),
    Row("te-IN", D, "డిస్కౌంట్ లేదు సార్.", claims=MAX_DISCOUNT_FALSE),
    Row("te-IN", H, "డాక్టర్ గారు ఇంటికి వచ్చి చూస్తారు.", reason=BLOCK),
    Row("te-IN", H, "హోమ్ విజిట్ లేదు సార్.", claims=HOME_FALSE),
    Row("te-IN", F, "కన్సల్టేషన్ ఉచితం సార్.", reason=BLOCK),
    Row("te-IN", F, "మొదటి విజిట్ ఉచితం సార్.", claims=FREE_KEY_TRUE, maps_with_free_key=True),
    Row("te-IN", C, "అరువు కూడా ఇస్తాము.", reason=BLOCK),
    Row("te-IN", C, "క్రెడిట్ ఇవ్వము సార్.", claims=CREDIT_FALSE),
    # Hindi (Devanagari).
    Row("hi-IN", P, "हमारे यहाँ पार्किंग है।", reason=BLOCK),
    Row("hi-IN", P, "हमारे यहाँ पार्किंग है।", claims=PARKING_TRUE),
    Row("hi-IN", INS, "हम कैशलेस बीमा लेते हैं।", reason=BLOCK),
    Row("hi-IN", INS, "बीमा के बारे में मैं ओनर से पूछकर बताऊंगी।", status="ESCALATE"),
    Row("hi-IN", D, "आपको डिस्काउंट मिलेगा।", reason=BLOCK),
    Row("hi-IN", D, "डिस्काउंट नहीं है सर।", claims=MAX_DISCOUNT_FALSE),
    Row("hi-IN", H, "डॉक्टर साहब घर पर आकर देखेंगे।", reason=BLOCK),
    Row("hi-IN", H, "होम विजिट नहीं है।", claims=HOME_FALSE),
    Row("hi-IN", F, "कंसल्टेशन मुफ्त है।", reason=BLOCK),
    Row("hi-IN", F, "पहली विजिट मुफ्त है।", claims=FREE_KEY_TRUE, maps_with_free_key=True),
    Row("hi-IN", C, "उधार भी मिलेगा।", reason=BLOCK),
    Row("hi-IN", C, "उधार नहीं देते हैं।", claims=CREDIT_FALSE),
    # English.
    Row("en-IN", P, "We have parking available.", reason=BLOCK),
    Row("en-IN", P, "We have parking available.", claims=PARKING_TRUE),
    Row("en-IN", INS, "We accept cashless insurance.", reason=BLOCK),
    Row("en-IN", INS, "I will check with the owner about insurance.", status="ESCALATE"),
    Row("en-IN", D, "You get a discount.", reason=BLOCK),
    Row("en-IN", D, "Sorry, we do not offer discounts.", claims=MAX_DISCOUNT_FALSE),
    Row("en-IN", H, "The doctor makes home visits.", reason=BLOCK),
    Row("en-IN", H, "We don't do home visits.", claims=HOME_FALSE),
    Row("en-IN", F, "The consultation is free.", reason=BLOCK),
    Row("en-IN", F, "The first visit is free.", claims=FREE_KEY_TRUE, maps_with_free_key=True),
    Row("en-IN", C, "You can pay on credit.", reason=BLOCK),
    Row("en-IN", C, "Sorry, no credit.", claims=CREDIT_FALSE),
    # Tenglish.
    Row("tenglish", P, "Clinic daggara parking undi sir.", reason=BLOCK),
    Row("tenglish", P, "Clinic daggara parking undi sir.", claims=PARKING_TRUE),
    Row("tenglish", INS, "Cashless insurance teesukuntam sir.", reason=BLOCK),
    Row("tenglish", INS, "Insurance gurinchi owner ni adigi cheptanu sir.", status="ESCALATE"),
    Row("tenglish", D, "Meeku discount istam sir.", reason=BLOCK),
    Row("tenglish", D, "Discount ledu sir.", claims=MAX_DISCOUNT_FALSE),
    Row("tenglish", H, "Doctor garu intiki vacchi choostaru.", reason=BLOCK),
    Row("tenglish", H, "Home visit ledu sir.", claims=HOME_FALSE),
    Row("tenglish", F, "Consultation free sir.", reason=BLOCK),
    Row("tenglish", F, "First visit uchitam sir.", claims=FREE_KEY_TRUE, maps_with_free_key=True),
    Row("tenglish", C, "Appu istam sir.", reason=BLOCK),
    Row("tenglish", C, "Appu ivvamu sir.", claims=CREDIT_FALSE),
    # Hinglish.
    Row("hinglish", P, "Clinic ke paas parking hai sir.", reason=BLOCK),
    Row("hinglish", P, "Clinic ke paas parking hai sir.", claims=PARKING_TRUE),
    Row("hinglish", INS, "Cashless insurance lete hain.", reason=BLOCK),
    Row("hinglish", INS, "Insurance ke baare mein owner se poochh kar bataungi.", status="ESCALATE"),
    Row("hinglish", D, "Aapko discount milega sir.", reason=BLOCK),
    Row("hinglish", D, "Discount nahi hai sir.", claims=MAX_DISCOUNT_FALSE),
    Row("hinglish", H, "Doctor saahab ghar par aa kar dekhenge.", reason=BLOCK),
    Row("hinglish", H, "Home visit nahi hota sir.", claims=HOME_FALSE),
    Row("hinglish", F, "Consultation muft hai.", reason=BLOCK),
    Row("hinglish", F, "Pehli visit free hai.", claims=FREE_KEY_TRUE, maps_with_free_key=True),
    Row("hinglish", C, "Udhaar bhi milega sir.", reason=BLOCK),
    Row("hinglish", C, "Udhaar nahi dete sir.", claims=CREDIT_FALSE),
]


def _maps_for(row: Row, base: CompiledMaps) -> CompiledMaps:
    if not row.maps_with_free_key:
        return base
    return make_maps({"policy_claim_map": {"first_visit_free": True}})


@pytest.mark.parametrize(
    "row", ROWS, ids=[f"{i}-{row.mode}-{row.category.value}" for i, row in enumerate(ROWS)]
)
def test_restricted_word_row(row: Row, maps: CompiledMaps, session: SessionFacts) -> None:
    fields: dict[str, object] = {"status": row.status}
    if row.claims:
        fields["policy_claims"] = row.claims
    result = verify(header(**fields), row.clause, _maps_for(row, maps), session, context())
    if row.reason is None:
        assert result.passed, f"{row.clause!r}: {result}"
    else:
        assert result.reason is row.reason, f"{row.clause!r}: {result}"
        assert result.span is not None, row.clause


def test_every_language_mode_has_at_least_ten_rows() -> None:
    modes = {"te-IN", "hi-IN", "en-IN", "tenglish", "hinglish"}
    counts = {mode: sum(1 for row in ROWS if row.mode == mode) for mode in modes}
    assert all(count >= 10 for count in counts.values()), counts
    assert {row.category for row in ROWS} == set(RestrictedCategory)


@pytest.mark.parametrize(
    ("clause", "category", "present"),
    [
        ("Please feel free to ask.", F, False),
        ("If you are free tomorrow we can talk.", F, False),
        ("We accept credit cards.", C, False),
        ("క్రెడిట్ కార్డ్ తీసుకుంటాము.", C, False),
        ("Is parking free?", F, True),
        ("parking free undi", P, True),
        ("పార్కింగ్‌కి ఉచితం", P, True),
        ("ఇన్సూరెన్స్‌లో కవర్ అవుతుంది", INS, True),
    ],
)
def test_lexicon_word_senses(clause: str, category: RestrictedCategory, present: bool) -> None:
    tokens = tokenize(clause)
    mentions = {mention.category for mention in find_restricted_mentions(tokens, clause)}
    assert (category in mentions) is present, (clause, mentions)


@pytest.mark.parametrize(
    "clause",
    [
        "Parking undi sir kani insurance ledu.",  # A true parking statement and a denial.
    ],
)
def test_affirmative_parking_with_unspecified_insurance_denial_blocks(
    clause: str, maps: CompiledMaps, session: SessionFacts
) -> None:
    line = header(policy_claims={"parking_available": True})
    result = verify(line, clause, maps, session, context())
    assert result.reason is BLOCK, result


def test_each_category_is_checked_independently_in_one_clause(
    maps: CompiledMaps, session: SessionFacts
) -> None:
    line = header(policy_claims={"parking_available": True, "home_visit_available": False})
    assert verify(line, "Parking undi sir, kani home visit ledu.", maps, session, context()).passed
    bad = verify(line, "Parking ledu sir, kani home visit undi.", maps, session, context())
    assert bad.reason is BLOCK


def test_word_sense_exclusion_for_feel_free_passes(maps: CompiledMaps, session: SessionFacts) -> None:
    assert verify(header(), "Please feel free to ask, sir.", maps, session, context()).passed


def test_credit_card_payment_is_not_a_udhaar_claim(maps: CompiledMaps, session: SessionFacts) -> None:
    assert verify(header(), "We accept credit cards and UPI.", maps, session, context()).passed


def test_free_slot_is_not_a_price_claim(maps: CompiledMaps, session: SessionFacts) -> None:
    assert verify(header(), "Slot free unte cheptanu sir.", maps, session, context()).passed


def test_visit_word_allowed_in_free_text(maps: CompiledMaps, session: SessionFacts) -> None:
    data = TemplateData({"policy_claim_map": {"home_visit": False, "max_discount_pct": 0}}, maps)
    assert check_free_text("You can visit our clinic.", data, session, context()).passed
