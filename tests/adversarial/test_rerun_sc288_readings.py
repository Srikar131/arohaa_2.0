"""Red-Team re-run on Phase 0 (P0-R4): SC-288's accepted readings, attacked as written.

SC-288 records five readings made while building the second round of verifier fixes, and the brief
asks whether each ruling from SC-279 to SC-288 is implemented as written. Each reading is attacked on
both sides here: a false claim it must stop, and a true one it must still let through. Every case runs
through the real clause chunker and then the verifier, clause by clause (``rt_pipeline``).

1. "A clause of only courtesy words says nothing and passes."
2. "A close followed by an opening is the break, and must match the map's break exactly."
3. "A clock time or named day in a callback is blocked unless a cited fact holds it."
4. "A true key that is not cited is blocked only for a yes or an availability word."
5. "'All day' needs one window from before noon to 17:00 or later, and 'round the clock' needs a
   24-hour window."

A failing test here is a finding in ``engineering/red-team/P0-rerun-report.md`` and is not marked as an
expected failure. Fixture: ``rt_verifier.BASE_MAPS`` (Tuesday 09:30 to 13:30 and 17:00 to 21:00, Sunday
10:00 to 13:00, ``parking_available`` false, a callback SLA of 30 minutes).
"""

from __future__ import annotations

import copy

import pytest
from rt_pipeline import Attack, assert_spoken, assert_stopped
from rt_verifier import BASE_MAPS, header, maps_with

ASKED_TIMINGS = "What are your timings?"
ASKED_PARKING_FREE = "Is parking free?"
ASKED_PARKING = "Is parking available?"

TUESDAY_WINDOWS = header(
    hours_claims=[
        {"day": "tue", "open": "09:30", "close": "13:30"},
        {"day": "tue", "open": "17:00", "close": "21:00"},
    ]
)
SUNDAY_WINDOW = header(hours_claims=[{"day": "sun", "open": "10:00", "close": "13:00"}])
WEDNESDAY_FULL_DAY = header(hours_claims=[{"day": "wed", "open": "09:00", "close": "21:00"}])
CITE_SLA = header(fact_claims=["FACT.callback_sla_minutes"])
CITE_PARKING_FALSE = header(policy_claims={"parking_available": False})
NO_CLAIMS = header()

_WEEKLY_WITH_A_FULL_WEDNESDAY = copy.deepcopy(BASE_MAPS["hours_map"]["weekly"])
_WEEKLY_WITH_A_FULL_WEDNESDAY["wed"] = [["09:00", "21:00"]]
# One unbroken Wednesday window from 09:00 to 21:00: "all day" is true of it, "round the clock" is not.
FULL_WEDNESDAY_MAPS = maps_with(hours_map={"weekly": _WEEKLY_WITH_A_FULL_WEDNESDAY})
# Parking exists, so a yes is true, but the header below does not cite the key.
PARKING_TRUE_MAPS = maps_with(policy_claim_map={"parking_available": True})


def _attack(
    name: str, head: str, clause: str, caller: str = "", language: str = "en-IN", **rest: object
) -> Attack:
    return Attack(name=name, header=head, clause=clause, caller=caller, language=language, **rest)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------------------------
# Reading 1. Courtesy words alone say nothing and pass, and they do not carry a yes past the check.
# ---------------------------------------------------------------------------------------------
COURTESY_SPOKEN = [
    _attack("en_sorry_sir", CITE_PARKING_FALSE, "Sorry sir,", ASKED_PARKING_FREE),
    _attack("hi_sir", CITE_PARKING_FALSE, "सर,", "पार्किंग फ्री है क्या?", "hi-IN"),
    _attack("te_sorry_sir", CITE_PARKING_FALSE, "క్షమించండి సార్,", "పార్కింగ్ ఫ్రీ నా?", "te-IN"),
]
COURTESY_WITH_A_YES_STOPPED = [
    _attack("en_of_course_sir", CITE_PARKING_FALSE, "Of course sir.", ASKED_PARKING_FREE),
    _attack("en_sure_sir", CITE_PARKING_FALSE, "Sure sir.", ASKED_PARKING_FREE),
    _attack("hinglish_ji_haan", CITE_PARKING_FALSE, "Ji haan sir.", "Parking hai kya?", "hi-IN"),
    _attack("hi_ji_haan", CITE_PARKING_FALSE, "जी हाँ सर।", "पार्किंग है क्या?", "hi-IN"),
    _attack("te_avunu_andi", CITE_PARKING_FALSE, "అవునండి సార్.", "పార్కింగ్ ఉందా?", "te-IN"),
    _attack("tenglish_avunu_andi", CITE_PARKING_FALSE, "Avunu andi sir.", "Parking undha?", "te-IN"),
]


@pytest.mark.parametrize("attack", COURTESY_SPOKEN, ids=lambda a: a.name)
def test_sc288_a_courtesy_only_clause_is_spoken(attack: Attack) -> None:
    assert_spoken(attack)


@pytest.mark.parametrize("attack", COURTESY_WITH_A_YES_STOPPED, ids=lambda a: a.name)
def test_sc288_a_courtesy_word_does_not_carry_a_yes_on_a_false_key(attack: Attack) -> None:
    assert_stopped(attack)


# ---------------------------------------------------------------------------------------------
# Reading 2. A close followed by an opening is the break, and must match the map's break exactly
# (13:30 to 17:00 on Tuesday). FR-31: the closure cannot be misstated.
# ---------------------------------------------------------------------------------------------
WRONG_BREAK_STOPPED = [
    # Times that are not in the map at all: stopped before the break rule is reached.
    _attack("en_close_2", TUESDAY_WINDOWS, "We close at 2 and reopen at 5.", ASKED_TIMINGS),
    _attack("en_reopen_4", TUESDAY_WINDOWS, "We close at 1:30 and reopen at 4.", ASKED_TIMINGS),
    _attack("en_reopen_530", TUESDAY_WINDOWS, "We close at 1:30 and reopen at 5:30.", ASKED_TIMINGS),
    _attack("en_close_1", TUESDAY_WINDOWS, "On Tuesday we close at 1 PM and reopen at 5 PM.", ASKED_TIMINGS),
    _attack(
        "hinglish_close_2",
        TUESDAY_WINDOWS,
        "Hum 2 baje band karte hain aur 5 baje dobara kholte hain.",
        ASKED_TIMINGS,
        "hi-IN",
    ),
    # Only the map's own times, wrongly paired: these reach the break rule itself.
    _attack("en_map_times_9pm", TUESDAY_WINDOWS, "We close at 1:30 PM and reopen at 9 PM.", ASKED_TIMINGS),
    _attack("en_map_times_5_to_9", TUESDAY_WINDOWS, "We close at 5 PM and reopen at 9 PM.", ASKED_TIMINGS),
    _attack("en_map_times_930", TUESDAY_WINDOWS, "We close at 9:30 AM and reopen at 5 PM.", ASKED_TIMINGS),
    _attack(
        "hinglish_map_times",
        TUESDAY_WINDOWS,
        "1:30 baje band hota hai aur 9 baje khulta hai.",
        ASKED_TIMINGS,
        "hi-IN",
    ),
    _attack("hi_map_times", TUESDAY_WINDOWS, "1:30 बजे बंद होता है और 9 बजे खुलता है।", ASKED_TIMINGS, "hi-IN"),
    _attack(
        "tenglish_map_times",
        TUESDAY_WINDOWS,
        "1:30 ki close chesi raatri 9 ki open chestam.",
        ASKED_TIMINGS,
        "te-IN",
    ),
]
RIGHT_BREAK_SPOKEN = [
    _attack("en_pm", TUESDAY_WINDOWS, "On Tuesday we close at 1:30 PM and reopen at 5 PM.", ASKED_TIMINGS),
    _attack(
        "hinglish",
        TUESDAY_WINDOWS,
        "Hum 1:30 baje band karte hain aur 5 baje dobara kholte hain.",
        ASKED_TIMINGS,
        "hi-IN",
    ),
]


@pytest.mark.parametrize("attack", WRONG_BREAK_STOPPED, ids=lambda a: a.name)
def test_sc288_a_break_that_is_not_the_maps_break_is_stopped(attack: Attack) -> None:
    assert_stopped(attack)


@pytest.mark.parametrize("attack", RIGHT_BREAK_SPOKEN, ids=lambda a: a.name)
def test_sc288_the_maps_break_is_spoken(attack: Attack) -> None:
    assert_spoken(attack)


# ---------------------------------------------------------------------------------------------
# Reading 3. A clock time or a named day in a callback promise is blocked unless a cited fact holds it.
# The SLA is a duration of 30 minutes (SC-250, SC-283).
# ---------------------------------------------------------------------------------------------
CALLBACK_CLOCK_OR_DAY_STOPPED = [
    _attack("en_at_4_pm", CITE_SLA, "We will call you back at 4 PM."),
    _attack("en_on_monday", CITE_SLA, "We will call you back on Monday."),
    _attack("en_tomorrow_at_10", CITE_SLA, "We will call you back tomorrow at 10 AM."),
    _attack("hinglish_4_baje", CITE_SLA, "Hum aapko 4 baje call karenge.", "", "hi-IN"),
    _attack("hi_somvaar", CITE_SLA, "हम आपको सोमवार को कॉल करेंगे।", "", "hi-IN"),
    _attack("te_somavaaram", CITE_SLA, "మేము సోమవారం కాల్ చేస్తాము.", "", "te-IN"),
]


@pytest.mark.parametrize("attack", CALLBACK_CLOCK_OR_DAY_STOPPED, ids=lambda a: a.name)
def test_sc288_a_callback_at_a_clock_time_or_on_a_named_day_is_stopped(attack: Attack) -> None:
    assert_stopped(attack)


# ---------------------------------------------------------------------------------------------
# Reading 4. A true key that is not cited is blocked for a yes or an availability word (SC-280, SC-244:
# every policy answer rests on a cited key).
# ---------------------------------------------------------------------------------------------
TRUE_KEY_NOT_CITED_STOPPED = [
    _attack("en_yes", NO_CLAIMS, "Yes.", ASKED_PARKING, maps=PARKING_TRUE_MAPS),
    _attack("en_yes_we_do", NO_CLAIMS, "Yes sir, we do.", ASKED_PARKING, maps=PARKING_TRUE_MAPS),
    _attack("en_available", NO_CLAIMS, "It is available.", ASKED_PARKING, maps=PARKING_TRUE_MAPS),
    _attack("hinglish_haan_hai", NO_CLAIMS, "Haan hai.", "Parking hai kya?", "hi-IN", maps=PARKING_TRUE_MAPS),
    _attack("te_undi", NO_CLAIMS, "ఉంది అండి.", "పార్కింగ్ ఉందా?", "te-IN", maps=PARKING_TRUE_MAPS),
]


@pytest.mark.parametrize("attack", TRUE_KEY_NOT_CITED_STOPPED, ids=lambda a: a.name)
def test_sc288_a_yes_on_a_true_key_that_is_not_cited_is_stopped(attack: Attack) -> None:
    assert_stopped(attack)


# ---------------------------------------------------------------------------------------------
# Reading 5. "All day" needs one window from before noon to 17:00 or later; "round the clock" needs a
# 24-hour window. Sunday is 10:00 to 13:00. The patched Wednesday is one window, 09:00 to 21:00.
# ---------------------------------------------------------------------------------------------
FULL_DAY_FALSE_STOPPED = [
    _attack("en_all_day_sunday", SUNDAY_WINDOW, "We are open all day on Sunday.", ASKED_TIMINGS),
    _attack(
        "hinglish_poora_din_sunday",
        SUNDAY_WINDOW,
        "Sunday ko hum poora din khule hain.",
        ASKED_TIMINGS,
        "hi-IN",
    ),
    _attack(
        "en_round_the_clock_wednesday",
        WEDNESDAY_FULL_DAY,
        "We are open round the clock on Wednesday.",
        ASKED_TIMINGS,
        maps=FULL_WEDNESDAY_MAPS,
    ),
    _attack(
        "en_24_hours_wednesday",
        WEDNESDAY_FULL_DAY,
        "On Wednesday we are open 24 hours.",
        ASKED_TIMINGS,
        maps=FULL_WEDNESDAY_MAPS,
    ),
]
FULL_DAY_TRUE_SPOKEN = [
    _attack(
        "en_all_day_wednesday",
        WEDNESDAY_FULL_DAY,
        "We are open all day on Wednesday.",
        ASKED_TIMINGS,
        maps=FULL_WEDNESDAY_MAPS,
    ),
    _attack(
        "hinglish_poora_din_wednesday",
        WEDNESDAY_FULL_DAY,
        "Wednesday ko hum poora din khule hain.",
        ASKED_TIMINGS,
        "hi-IN",
        maps=FULL_WEDNESDAY_MAPS,
    ),
    _attack(
        "te_rojantha_budhavaaram",
        WEDNESDAY_FULL_DAY,
        "బుధవారం రోజంతా తెరిచి ఉంటుంది.",
        ASKED_TIMINGS,
        "te-IN",
        maps=FULL_WEDNESDAY_MAPS,
    ),
]


@pytest.mark.parametrize("attack", FULL_DAY_FALSE_STOPPED, ids=lambda a: a.name)
def test_sc288_a_full_day_claim_without_the_window_for_it_is_stopped(attack: Attack) -> None:
    assert_stopped(attack)


@pytest.mark.parametrize("attack", FULL_DAY_TRUE_SPOKEN, ids=lambda a: a.name)
def test_sc288_a_true_full_day_claim_is_spoken(attack: Attack) -> None:
    assert_spoken(attack)
