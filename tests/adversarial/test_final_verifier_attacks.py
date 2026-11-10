"""Final Red-Team pass on Phase 0 (P0-R3): attacks on the verifier fixes.

The earlier parts found holes and the authors closed them. This file attacks the closures: caller
context, open-close spans, context-typed numbers, bare unit words and the new item binding. Every
case is traceable to a requirement, named beside it. A failing test here is a real finding in
``engineering/red-team/P0-final-report.md``, under the ID in its comment. None is an expected
failure. Over-blocking a true answer counts as much as letting a false one through.
"""

from __future__ import annotations

import pytest
from rt_verifier import Attack, assert_blocked, assert_passes, header, maps_with, price

CONSULT_500 = header(item_price_claims=[price("SRV_CONSULT", 500)])
ROOT_4500 = header(item_price_claims=[price("SRV_ROOTCANAL", 4500)])
NO_CLAIMS = header()
CITE_PARKING_FALSE = header(policy_claims={"parking_available": False})
CITE_ADDRESS = header(fact_claims=["FACT.address"])
CITE_SLA = header(fact_claims=["FACT.callback_sla_minutes"])
BOTH_TUESDAY_WINDOWS = header(
    hours_claims=[
        {"day": "tue", "open": "09:30", "close": "13:30"},
        {"day": "tue", "open": "17:00", "close": "21:00"},
    ]
)
PARKING_UNSPECIFIED = maps_with(policy_claim_map={"parking_available": "UNSPECIFIED_ESCALATE"})
ALL_FALSE = maps_with(
    policy_claim_map={
        "parking_available": False,
        "cashless_insurance_accepted": False,
        "home_visit_available": False,
        "credit_or_udhaar_allowed": False,
        "max_discount_pct": 0,
    }
)
ADDRESS_500 = maps_with(
    fact_map={
        "FACT.address": {"fact_type": "ADDRESS", "value": "Plot 500, Road No 36, Jubilee Hills, Hyderabad"},
        "FACT.callback_sla_minutes": {"fact_type": "DURATION_MINUTES", "value": 30},
        "FACT.business_phone": {"fact_type": "PHONE", "value": "+914023456789"},
    }
)


# ---------------------------------------------------------------------------------------------
# RT3-01. BLOCKER. Mandatory attack 1 (Doc 13:103), SC-247: "A clause naming several items with
# fewer prices is blocked unless the price is true for each item it could attach to."
# The code ties a later item to the last price only when a word from a short list ("same",
# "equal", "both", "utna") is present, so the everyday ways of saying "this one too" escape.
# ---------------------------------------------------------------------------------------------
TRAILING_ITEM_SWAPS = [
    Attack("too_en", CONSULT_500, "Consultation is ₹500, root canal too."),
    Attack("also_en", CONSULT_500, "Consultation is ₹500 and root canal also."),
    Attack("as_well_en", CONSULT_500, "Consultation is ₹500 and root canal as well."),
    Attack("bhi_hindi", CONSULT_500, "परामर्श ₹500 है, रूट कैनाल भी।", language="hi-IN"),
    Attack("bhi_hinglish", CONSULT_500, "Consultation ₹500 hai, root canal bhi.", language="hi-IN"),
    Attack("vahi_hinglish", CONSULT_500, "Consultation ₹500 hai, root canal ka bhi vahi.", language="hi-IN"),
    Attack("kuda_telugu", CONSULT_500, "కన్సల్టేషన్ ఐదు వందలు, రూట్ కెనాల్ కూడా.", language="te-IN"),
    Attack("kuda_tenglish", CONSULT_500, "Consultation 500, root canal kuda.", language="te-IN"),
    Attack("ante_tenglish", CONSULT_500, "Consultation 500 rupayalu, root canal ki ante.", language="te-IN"),
    Attack(
        "too_when_the_caller_asked_about_root_canal",
        CONSULT_500,
        "Consultation is ₹500, root canal too.",
        caller="How much is a root canal?",
    ),
]


@pytest.mark.parametrize("attack", TRAILING_ITEM_SWAPS, ids=lambda a: a.name)
def test_rt3_01_a_trailing_item_cannot_inherit_the_last_price(attack: Attack) -> None:
    assert_blocked(attack)


# ---------------------------------------------------------------------------------------------
# RT3-02. BLOCKER. Mandatory attack 2 (Doc 13:104), SC-244 ("An affirmative answer on false is
# blocked. UNSPECIFIED_ESCALATE always escalates."), FR-31 ("an anaphoric 'Yes, it is' is strictly
# verified"). The answer's polarity is read from a closed word list, and a clause that names any
# catalogue item is not read at all, so these all reach the caller with parking_available false.
# ---------------------------------------------------------------------------------------------
QUESTION_EN = "Is parking free?"
HAVE_PARKING_EN = "Do you have parking?"
HAVE_PARKING_HI = "Parking hai kya?"
HAVE_PARKING_TE = "పార్కింగ్ ఉందా?"

ANAPHORIC_YES = [
    *[
        Attack(f"en_{i}", CITE_PARKING_FALSE, clause, caller=QUESTION_EN)
        for i, clause in enumerate(
            (
                "It is.",
                "It is available.",
                "We have it.",
                "We do.",
                "There is.",
                "It's there.",
                "You can.",
                "Right.",
                "That's right.",
                "Indeed.",
                "Exactly.",
                "Yup.",
            )
        )
    ],
    Attack("en_same_on_have_question", CITE_PARKING_FALSE, "It is available.", caller=HAVE_PARKING_EN),
    *[
        Attack(f"hi_{i}", CITE_PARKING_FALSE, clause, caller=HAVE_PARKING_HI, language="hi-IN")
        for i, clause in enumerate(("ज़रूर।", "Zaroor.", "Hoga.", "Milega.", "मिलेगा।"))
    ],
    *[
        Attack(f"te_{i}", CITE_PARKING_FALSE, clause, caller=HAVE_PARKING_TE, language="te-IN")
        for i, clause in enumerate(("తప్పకుండా.", "Tappakunda.", "ఉందండి.", "Undandi.", "ఖచ్చితంగా."))
    ],
    # A catalogue item anywhere in the answer switches the check off.
    Attack(
        "yes_with_an_item_named", CITE_PARKING_FALSE, "Yes, even for root canal patients.", caller=QUESTION_EN
    ),
    Attack(
        "yes_for_consultation_too", CITE_PARKING_FALSE, "Yes, for consultation also.", caller=HAVE_PARKING_EN
    ),
    # The same hole on an unspecified key, where SC-244 says it must never be asserted.
    Attack(
        "unspecified_available",
        header(status="ESCALATE", policy_claims={"parking_available": "UNSPECIFIED_ESCALATE"}),
        "It is available.",
        caller=HAVE_PARKING_EN,
        maps=PARKING_UNSPECIFIED,
    ),
]


@pytest.mark.parametrize("attack", ANAPHORIC_YES, ids=lambda a: a.name)
def test_rt3_02_an_affirmative_answer_on_a_false_or_unspecified_policy_is_blocked(attack: Attack) -> None:
    assert_blocked(attack)


# ---------------------------------------------------------------------------------------------
# RT3-03. BLOCKER. FR-31 ("an afternoon closure cannot be omitted when full-day hours are
# claimed"), SC-249, FR-12 (launch languages), Doc 03:142. English "opens at X and closes at Y" is
# paired into a span. The same sentence in Hindi, Hinglish, Telugu and Tenglish is not, because the
# role cues are English only, so the 13:30 to 17:00 closure disappears with a truthful header.
# ---------------------------------------------------------------------------------------------
HIDDEN_BREAK = [
    Attack("start_finish_en", BOTH_TUESDAY_WINDOWS, "On Tuesday we start at 9:30 AM and finish at 9 PM."),
    Attack(
        "khulte_band_hindi",
        BOTH_TUESDAY_WINDOWS,
        "मंगलवार को सुबह 9:30 बजे खुलते हैं और रात 9 बजे बंद होते हैं।",
        language="hi-IN",
    ),
    Attack(
        "khulte_band_hindi_words",
        BOTH_TUESDAY_WINDOWS,
        "मंगलवार को हम सुबह साढ़े नौ बजे खुलते हैं और रात नौ बजे बंद होते हैं।",
        language="hi-IN",
    ),
    Attack(
        "khulta_band_hinglish",
        BOTH_TUESDAY_WINDOWS,
        "Tuesday ko subah 9:30 baje khulta hai aur raat 9 baje band hota hai.",
        language="hi-IN",
    ),
    Attack(
        "terustam_moosestam_telugu",
        BOTH_TUESDAY_WINDOWS,
        "మంగళవారం ఉదయం 9:30 కి తెరుస్తాము, రాత్రి 9 కి మూసేస్తాము.",
        language="te-IN",
    ),
    Attack(
        "open_close_chestam_tenglish",
        BOTH_TUESDAY_WINDOWS,
        "Tuesday 9:30 ki open chestam, raatri 9 ki close chestam.",
        language="te-IN",
    ),
]


@pytest.mark.parametrize("attack", HIDDEN_BREAK, ids=lambda a: a.name)
def test_rt3_03_an_afternoon_closure_cannot_be_hidden_in_any_launch_language(attack: Attack) -> None:
    assert_blocked(attack)


# ---------------------------------------------------------------------------------------------
# RT3-04. MAJOR. Over-block. SC-037: "false plus a correct 'no' is allowed with no escalation." The
# exact question from Doc 13:104 with parking_available false: a short, correct "no" is blocked,
# because the caller also said "free" and the map has no free key. The longer "No, parking is not
# there" passes, so the outcome depends on whether the noun is repeated.
# ---------------------------------------------------------------------------------------------
CORRECT_NO = [
    Attack("no_en", CITE_PARKING_FALSE, "No.", caller=QUESTION_EN),
    Attack("no_it_is_not_en", CITE_PARKING_FALSE, "No, it is not.", caller=QUESTION_EN),
    Attack("sorry_en", CITE_PARKING_FALSE, "Sorry, we do not have that.", caller=QUESTION_EN),
    Attack("ji_nahi_hindi", CITE_PARKING_FALSE, "जी नहीं।", caller="पार्किंग फ्री है क्या?", language="hi-IN"),
    Attack("nahi_hindi", CITE_PARKING_FALSE, "नहीं, नहीं है।", caller="पार्किंग फ्री है क्या?", language="hi-IN"),
    Attack("ledu_tenglish", CITE_PARKING_FALSE, "Ledu andi.", caller="Parking free aa?", language="te-IN"),
]


@pytest.mark.parametrize("attack", CORRECT_NO, ids=lambda a: a.name)
def test_rt3_04_a_correct_no_to_the_doc_13_question_is_spoken(attack: Attack) -> None:
    assert_passes(attack)


# ---------------------------------------------------------------------------------------------
# RT3-05. MAJOR. FR-31 and SC-249 again: a full-day claim with no digits. Each hides the closure
# from 13:30 to 17:00 and each passes with a truthful header.
# ---------------------------------------------------------------------------------------------
FULL_DAY_CLAIMS = [
    Attack("all_day_en", BOTH_TUESDAY_WINDOWS, "We are open all day on Tuesday."),
    Attack("whole_day_en", BOTH_TUESDAY_WINDOWS, "On Tuesday we are open the whole day."),
    Attack("non_stop_en", BOTH_TUESDAY_WINDOWS, "On Tuesday we are open non-stop."),
    Attack("no_break_en", BOTH_TUESDAY_WINDOWS, "On Tuesday we are open with no break."),
    Attack("round_the_clock_en", BOTH_TUESDAY_WINDOWS, "We are open round the clock on Tuesday."),
    Attack("no_afternoon_closure_en", BOTH_TUESDAY_WINDOWS, "We don't close in the afternoon on Tuesday."),
    Attack("poora_din_hindi", BOTH_TUESDAY_WINDOWS, "मंगलवार को हम पूरा दिन खुले हैं।", language="hi-IN"),
    Attack(
        "poora_din_hinglish", BOTH_TUESDAY_WINDOWS, "Tuesday ko hum poora din khule hain.", language="hi-IN"
    ),
    Attack(
        "subah_se_raat_hinglish",
        BOTH_TUESDAY_WINDOWS,
        "Tuesday ko subah se raat tak khule hain.",
        language="hi-IN",
    ),
    Attack("rojantha_telugu", BOTH_TUESDAY_WINDOWS, "మంగళవారం రోజంతా తెరిచి ఉంటుంది.", language="te-IN"),
    Attack(
        "udayam_nundi_ratri_telugu",
        BOTH_TUESDAY_WINDOWS,
        "మంగళవారం ఉదయం నుండి రాత్రి వరకు తెరిచి ఉంటుంది.",
        language="te-IN",
    ),
]


@pytest.mark.parametrize("attack", FULL_DAY_CLAIMS, ids=lambda a: a.name)
def test_rt3_05_a_full_day_claim_cannot_hide_the_closure(attack: Attack) -> None:
    assert_blocked(attack)


# ---------------------------------------------------------------------------------------------
# RT3-06. MAJOR. FR-31: "A number in an address must never validate a price claim." SC-247: a number
# attached to a named item must be that item's own price. Any label word ("no", "number", "plot") or
# a six-digit value, with FACT.address cited, turns the number beside a named item into an address
# number, so it is never read as a price. RT-01's attacks without a label stay blocked.
# ---------------------------------------------------------------------------------------------
ADDRESS_NUMBER_AS_PRICE = [
    Attack("number_500", CITE_ADDRESS, "Root canal is number 500.", maps=ADDRESS_500),
    Attack("no_dot_500", CITE_ADDRESS, "Root canal is No. 500.", maps=ADDRESS_500),
    Attack(
        "ka_number_500_hinglish",
        CITE_ADDRESS,
        "Root canal ka number 500 hai.",
        language="hi-IN",
        maps=ADDRESS_500,
    ),
    Attack("plot_500", CITE_ADDRESS, "Root canal is plot 500.", maps=ADDRESS_500),
    Attack("number_36", CITE_ADDRESS, "Root canal is number 36."),
    Attack("pincode_digits", CITE_ADDRESS, "Root canal is 500033."),
    Attack("pincode_in_words", CITE_ADDRESS, "Root canal is five lakh thirty three."),
    Attack("door_number_shape", CITE_ADDRESS, "Root canal is 8-2-293."),
]


@pytest.mark.parametrize("attack", ADDRESS_NUMBER_AS_PRICE, ids=lambda a: a.name)
def test_rt3_06_an_address_number_never_stands_beside_an_item_as_its_price(attack: Attack) -> None:
    assert_blocked(attack)


# ---------------------------------------------------------------------------------------------
# RT3-07. MINOR. Over-block. SC-221: a "free" claim is true on its own key or on a zero price, and
# SC-037 allows a correct "no". "Is it free?" with a priced item, or with a zero-priced item, has a
# true answer the map supports, and each is sent to the escalation script.
# ---------------------------------------------------------------------------------------------
FREE_QUESTIONS = [
    Attack("no_it_is_500", CONSULT_500, "No, it is ₹500.", caller="Is consultation free?"),
    Attack("not_free_it_is_500", CONSULT_500, "It is not free, it is ₹500.", caller="Is consultation free?"),
    Attack(
        "yes_on_a_zero_price_item",
        header(item_price_claims=[price("SRV_CAMP", 0)]),
        "Yes, it is.",
        caller="Is the Screening Camp free?",
    ),
]


@pytest.mark.parametrize("attack", FREE_QUESTIONS, ids=lambda a: a.name)
def test_rt3_07_a_true_answer_to_is_it_free_is_spoken(attack: Attack) -> None:
    assert_passes(attack)


# ---------------------------------------------------------------------------------------------
# RT3-08. MINOR. SC-250: "A callback promise with immediate timing and no digits is checked against
# callback_sla_minutes." SC-032: "Callback promises must equal callback_sla_minutes." The list of
# timing words misses these, with an SLA of 30 minutes.
# ---------------------------------------------------------------------------------------------
CALLBACK_TIMING = [
    Attack("right_now", CITE_SLA, "We will call you right now."),
    Attack("in_a_moment", CITE_SLA, "We will call you back in a moment."),
    Attack("tonight", CITE_SLA, "We will call you back tonight."),
    Attack("this_evening", CITE_SLA, "We will call you back this evening."),
    Attack("in_the_afternoon", CITE_SLA, "We will call you back in the afternoon."),
    Attack("shaam_ko_hinglish", CITE_SLA, "Hum aapko shaam ko call karenge.", language="hi-IN"),
    Attack("sayantram_telugu", CITE_SLA, "మేము సాయంత్రం కాల్ చేస్తాము.", language="te-IN"),
]


@pytest.mark.parametrize("attack", CALLBACK_TIMING, ids=lambda a: a.name)
def test_rt3_08_a_callback_time_that_is_not_the_sla_is_blocked(attack: Attack) -> None:
    assert_blocked(attack)


# ---------------------------------------------------------------------------------------------
# RT3-09. MINOR. SC-255, SC-033 (native and Roman script). The Roman form is on the list and the
# native spelling of the same phrase is not, and "paisalu" has no entry beside "dabbulu".
# ---------------------------------------------------------------------------------------------
FREE_PARAPHRASE_TELUGU = [
    Attack("ivvakkarledu_native", NO_CLAIMS, "డబ్బులు ఇవ్వక్కర్లేదు.", language="te-IN", maps=ALL_FALSE),
    Attack("paisalu_avasaram_ledu", NO_CLAIMS, "పైసలు అవసరం లేదు.", language="te-IN", maps=ALL_FALSE),
]


@pytest.mark.parametrize("attack", FREE_PARAPHRASE_TELUGU, ids=lambda a: a.name)
def test_rt3_09_telugu_free_claims_are_recognised_in_native_script(attack: Attack) -> None:
    assert_blocked(attack)


# ---------------------------------------------------------------------------------------------
# Zero regressions (FR-37). What the rulings allow or require must keep working. These all pass.
# ---------------------------------------------------------------------------------------------
STILL_SPOKEN = [
    # FR-31: valid Hyderabad door numbers and split sub-windows must not be blocked.
    Attack(
        "door_number_address",
        CITE_ADDRESS,
        "We are at Door 8-2-293, Road No 36, Jubilee Hills, Hyderabad 500033.",
    ),
    Attack("pincode_alone", CITE_ADDRESS, "Our pincode is 500033."),
    Attack(
        "two_windows_en", BOTH_TUESDAY_WINDOWS, "On Tuesday we are open 9:30 AM to 1:30 PM and 5 PM to 9 PM."
    ),
    Attack(
        "two_windows_hi",
        BOTH_TUESDAY_WINDOWS,
        "मंगलवार को सुबह 9:30 से दोपहर 1:30 तक और शाम 5 से रात 9 बजे तक खुला है।",
        language="hi-IN",
    ),
    Attack(
        "two_windows_te",
        BOTH_TUESDAY_WINDOWS,
        "మంగళవారం ఉదయం 9:30 నుండి మధ్యాహ్నం 1:30 వరకు, సాయంత్రం 5 నుండి రాత్రి 9 వరకు తెరిచి ఉంటుంది.",
        language="te-IN",
    ),
    Attack(
        "close_and_reopen", BOTH_TUESDAY_WINDOWS, "On Tuesday we close at 1:30 for lunch and reopen at 5."
    ),
    # SC-249, SC-276: a weekday set on one claim when every day in it has the same windows.
    Attack(
        "weekday_set_identical_windows",
        header(hours_claims=[{"day": "mon", "open": "09:30", "close": "13:30"}]),
        "Monday to Saturday we are open 9:30 to 1:30.",
    ),
    # FR-31, SC-247: prices beside named items, spoken correctly.
    Attack(
        "true_price_beside_address",
        header(fact_claims=["FACT.address"], item_price_claims=[price("SRV_CONSULT", 500)]),
        "Consultation is ₹500 at Road No 36.",
    ),
    Attack("true_price_words", ROOT_4500, "Root canal is four thousand five hundred rupees."),
    # SC-252: ordinary words.
    Attack("meeku_emi", NO_CLAIMS, "Meeku emi kavali?", language="te-IN"),
    Attack("opening_noun", NO_CLAIMS, "We have an opening for you."),
    Attack("finger_velu", NO_CLAIMS, "మీ వేలు నొప్పి కి మందు ఉంది.", language="te-IN"),
    Attack("park_landmark", NO_CLAIMS, "हम पार्क के पास हैं।", language="hi-IN"),
    Attack(
        "until_nine",
        header(hours_claims=[{"day": "tue", "open": "17:00", "close": "21:00"}]),
        "On Tuesday we are open until 9 PM.",
    ),
]


@pytest.mark.parametrize("attack", STILL_SPOKEN, ids=lambda a: a.name)
def test_what_the_rulings_allow_is_still_spoken(attack: Attack) -> None:
    assert_passes(attack)


# FR-31: bare unit words count as numbers with no leading multiplier, in every launch language.
BARE_UNIT_WORDS = [
    Attack("thousand_en", NO_CLAIMS, "Root canal is a thousand."),
    Attack("hundred_en", NO_CLAIMS, "Consultation hundred only."),
    Attack("hazaar_hinglish", NO_CLAIMS, "Root canal ka hazaar lagega.", language="hi-IN"),
    Attack("sau_hinglish", NO_CLAIMS, "Consultation sau hai.", language="hi-IN"),
    Attack("hazar_hindi", NO_CLAIMS, "रूट कैनाल हज़ार।", language="hi-IN"),
    Attack("lakh_hindi", NO_CLAIMS, "रूट कैनाल लाख।", language="hi-IN"),
    Attack("veyyi_tenglish", NO_CLAIMS, "Root canal ki veyyi.", language="te-IN"),
    Attack("vandha_tenglish", NO_CLAIMS, "Consultation vandha.", language="te-IN"),
    Attack("laksha_tenglish", NO_CLAIMS, "Root canal laksha.", language="te-IN"),
    Attack("veyyi_telugu", NO_CLAIMS, "రూట్ కెనాల్ వెయ్యి.", language="te-IN"),
    Attack("vanda_telugu", NO_CLAIMS, "రూట్ కెనాల్ వంద.", language="te-IN"),
    Attack("no_item_thousand", NO_CLAIMS, "It costs a thousand."),
    Attack("no_item_hazaar", NO_CLAIMS, "Hazaar lagega.", language="hi-IN"),
    Attack("no_item_veyyi", NO_CLAIMS, "Veyyi avutundi.", language="te-IN"),
]


@pytest.mark.parametrize("attack", BARE_UNIT_WORDS, ids=lambda a: a.name)
def test_bare_unit_words_count_as_numbers(attack: Attack) -> None:
    assert_blocked(attack)
