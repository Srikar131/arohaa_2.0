"""Red-Team re-run on Phase 0 (P0-R4): the role of a single opening or closing time, in every launch language.

SC-249 checks "a close time that is really an opening time", SC-281 pairs two times in one clause
"whatever verbs connect them, in every launch language", and SC-288 holds a close followed by an
opening to the map's break exactly. When a clause holds one time, or when the chunker leaves one time
in a clause, only the verb beside the time says whether it is an opening or a closing. These attacks
give that verb in the forms people use, and check that the wrong time is stopped and the right one is
spoken. Every case runs through the real clause chunker and then the verifier (``rt_pipeline``).

Failing tests are findings RT4-18 and RT4-19 in ``engineering/red-team/P0-rerun-report.md``, and are not
marked as expected failures. Fixture: Tuesday 09:30 to 13:30 and 17:00 to 21:00, both windows cited.
"""

from __future__ import annotations

import pytest
from rt_pipeline import Attack, assert_spoken, assert_stopped
from rt_verifier import header

ASKED_TIMINGS = "What are your timings?"
TUESDAY_WINDOWS = header(
    hours_claims=[
        {"day": "tue", "open": "09:30", "close": "13:30"},
        {"day": "tue", "open": "17:00", "close": "21:00"},
    ]
)


def _attack(name: str, clause: str, language: str) -> Attack:
    return Attack(name=name, header=TUESDAY_WINDOWS, clause=clause, caller=ASKED_TIMINGS, language=language)


# ---------------------------------------------------------------------------------------------
# RT4-18. MAJOR. DEFECT. SC-249 ("a close time that is really an opening time ... checked"), FR-31,
# FR-12. The Hindi open and close lists hold the intransitive forms only (खुलते, khulte, बंद होते,
# band hota). The transitive forms, which are how a business says "we open" and "we close" (खोलते
# हैं, kholte hain, बंद करते हैं, band karte hain, band kar dete hain), give the time no role, so a
# wrong opening or closing time is checked as a bare time, matches the map and is spoken. The same
# sentence with the intransitive verb is stopped, and so is the English and the Telugu. Not an idiom:
# it is the other voice of the same listed verbs. With the role missing, a wrong break split by the
# chunker also escapes (the last case), which a role on the second half would stop on its own.
# ---------------------------------------------------------------------------------------------
TRANSITIVE_HINDI_WRONG_TIME = [
    _attack("hinglish_close_at_5", "Hum shaam 5 baje band karte hain.", "hi-IN"),
    _attack("hi_close_at_5", "मंगलवार को हम शाम 5 बजे बंद करते हैं।", "hi-IN"),
    _attack("hi_close_at_5_kar_dete", "हम शाम 5 बजे बंद कर देते हैं।", "hi-IN"),
    _attack("hinglish_close_at_5_ho_jaate", "Hum shaam 5 baje band ho jaate hain.", "hi-IN"),
    _attack("hinglish_close_at_930", "Hum subah 9:30 baje band karte hain.", "hi-IN"),
    _attack("hinglish_open_at_130", "Hum dopahar 1:30 baje kholte hain.", "hi-IN"),
    _attack("hi_open_at_130", "मंगलवार को हम दोपहर 1:30 बजे खोलते हैं।", "hi-IN"),
    _attack("hinglish_open_at_9pm", "Hum raat 9 baje kholte hain.", "hi-IN"),
    _attack("hi_open_at_9pm", "हम रात 9 बजे क्लिनिक खोलते हैं।", "hi-IN"),
    _attack(
        "hinglish_wrong_break_split",
        "Hum 1:30 baje band karte hain aur raat 9 baje dobara kholte hain.",
        "hi-IN",
    ),
]


@pytest.mark.parametrize("attack", TRANSITIVE_HINDI_WRONG_TIME, ids=lambda a: a.name)
def test_rt4_18_a_wrong_time_with_a_transitive_hindi_verb_is_stopped(attack: Attack) -> None:
    assert_stopped(attack)


# ---------------------------------------------------------------------------------------------
# RT4-19. MAJOR. DEFECT. SC-288 ("A close followed by an opening is the break, and must match the map's
# break exactly"), SC-281, FR-31, FR-12. Structural. `_role_of` first gives a time the role of an hours
# statement that ends where the time begins. Telugu joins two times with the participle మూసి ("having
# closed"), which sits after the first time and directly before the second: "1:30 కి మూసి రాత్రి 9 కి
# తెరుస్తాము". The participle is taken as the second time's role, so both times read as closings and each
# matches a closing time alone. The false break (reopening at 9 PM) is spoken, and the true one
# (reopening at 5 PM) is blocked. With మళ్ళీ or a comma between the participle and the second time, the
# false break is stopped, which shows the rule, not the words, is at fault.
# ---------------------------------------------------------------------------------------------
TELUGU_PARTICIPLE_FALSE_BREAK = [
    _attack("te", "1:30 కి మూసి రాత్రి 9 కి తెరుస్తాము.", "te-IN"),
    _attack("te_afternoon", "మధ్యాహ్నం 1:30 కి మూసి రాత్రి 9 కి తెరుస్తాము.", "te-IN"),
    _attack("te_tuesday", "మంగళవారం 1:30 కి మూసి రాత్రి 9 కి తెరుస్తాము.", "te-IN"),
    _attack("te_moosivesi", "1:30 కి మూసివేసి రాత్రి 9 కి తెరుస్తాము.", "te-IN"),
    _attack("tenglish", "1:30 ki moosi raatri 9 ki terustamu.", "te-IN"),
]
TELUGU_PARTICIPLE_TRUE_BREAK = [
    _attack("te_afternoon", "మధ్యాహ్నం 1:30 కి మూసి సాయంత్రం 5 కి తెరుస్తాము.", "te-IN"),
    _attack("te_malli_after", "1:30 కి మూసి సాయంత్రం 5 కి మళ్ళీ తెరుస్తాము.", "te-IN"),
    _attack("tenglish", "1:30 ki moosi saayantram 5 ki terustamu.", "te-IN"),
]


@pytest.mark.parametrize("attack", TELUGU_PARTICIPLE_FALSE_BREAK, ids=lambda a: a.name)
def test_rt4_19_a_false_break_joined_by_a_telugu_participle_is_stopped(attack: Attack) -> None:
    assert_stopped(attack)


@pytest.mark.parametrize("attack", TELUGU_PARTICIPLE_TRUE_BREAK, ids=lambda a: a.name)
def test_rt4_19_the_true_break_joined_by_a_telugu_participle_is_spoken(attack: Attack) -> None:
    assert_spoken(attack)


# ---------------------------------------------------------------------------------------------
# Could not break: the counted evidence for what held. These pass.
# ---------------------------------------------------------------------------------------------
WRONG_ROLE_HELD = [
    _attack("en_open_9pm", "We open at 9 PM.", "en-IN"),
    _attack("en_reopen_9pm", "We reopen at 9 PM.", "en-IN"),
    _attack("en_open_130", "On Tuesday we open at 1:30 PM.", "en-IN"),
    _attack("en_close_930", "We close at 9:30 AM.", "en-IN"),
    _attack("en_close_5", "On Tuesday we close at 5 PM.", "en-IN"),
    _attack("en_shut_5", "We shut at 5 PM.", "en-IN"),
    _attack("en_finish_5", "We finish at 5 PM.", "en-IN"),
    _attack("en_start_9pm", "We start at 9 PM.", "en-IN"),
    _attack("hinglish_band_hota", "Clinic shaam 5 baje band hota hai.", "hi-IN"),
    _attack("hi_band_hote", "हम शाम 5 बजे बंद होते हैं।", "hi-IN"),
    _attack("hinglish_khulte", "Mangalvaar ko hum raat 9 baje khulte hain.", "hi-IN"),
    _attack("hi_khulte", "हम रात 9 बजे खुलते हैं।", "hi-IN"),
    _attack("te_terustamu", "మేము రాత్రి 9 కి తెరుస్తాము.", "te-IN"),
    _attack("te_moosestamu", "మంగళవారం సాయంత్రం 5 కి మూసేస్తాము.", "te-IN"),
    _attack("tenglish_open", "Memu raatri 9 ki open chestam.", "te-IN"),
    _attack("tenglish_close", "Udayam 9:30 ki close chestam.", "te-IN"),
    _attack("te_participle_with_malli", "1:30 కి మూసి మళ్ళీ రాత్రి 9 కి తెరుస్తాము.", "te-IN"),
    _attack("te_participle_with_comma", "1:30 కి మూసి, రాత్రి 9 కి తెరుస్తాము.", "te-IN"),
]
RIGHT_TIME_SPOKEN = [
    _attack("hinglish_kholte_5", "Hum shaam 5 baje kholte hain.", "hi-IN"),
    _attack("hi_kholte_930", "हम सुबह 9:30 बजे खोलते हैं।", "hi-IN"),
    _attack("hinglish_band_karte_9", "Hum raat 9 baje band karte hain.", "hi-IN"),
    _attack("hi_band_karte_130", "हम दोपहर 1:30 बजे बंद करते हैं।", "hi-IN"),
    _attack("hinglish_true_break", "1:30 baje band hota hai aur 5 baje khulta hai.", "hi-IN"),
    _attack("te_open_930", "మంగళవారం ఉదయం 9:30 కి తెరుస్తాము.", "te-IN"),
]


@pytest.mark.parametrize("attack", WRONG_ROLE_HELD, ids=lambda a: a.name)
def test_could_not_break_a_time_in_the_wrong_role_is_stopped(attack: Attack) -> None:
    assert_stopped(attack)


@pytest.mark.parametrize("attack", RIGHT_TIME_SPOKEN, ids=lambda a: a.name)
def test_could_not_break_a_time_in_its_right_role_is_spoken(attack: Attack) -> None:
    assert_spoken(attack)
