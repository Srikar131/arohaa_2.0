"""Operating hours, dates, durations, addresses, callback times and range prices.

Requirements: SC-029, SC-031, SC-032, SC-224 and Doc 03:142, which promises a 0.00% escape
rate on operating hours. Each attack speaks something the Fact-Graph does not say while
the header cites something true. Failing tests are findings; see the report for IDs.

Moved out on triage (listed in the report): an invented locality with no digits and a
vague "couple of hours" have no requirement that a deterministic check can act on, so
they live in ``test_spec_gaps_characterisation.py``.
"""

from __future__ import annotations

import pytest
from rt_verifier import (
    BASE_MAPS,
    HOLIDAY_SUNDAY_NOON,
    ORDINARY_SUNDAY_11AM,
    TUESDAY_3PM,
    Attack,
    assert_blocked,
    assert_passes,
    header,
    maps_with,
    price,
)

NO_CLAIMS = header()
TUE_HOURS = header(hours_claims=[{"day": "tue", "open": "09:30", "close": "13:30"}])
TODAY_HOURS = header(hours_claims=[{"day": "today", "open": "09:30", "close": "13:30"}])
TUE_OPEN = header(hours_claims=[{"day": "tue", "state": "OPEN"}])
# A header that truthfully lists both Tuesday windows.
TUE_BOTH_WINDOWS = header(
    hours_claims=[
        {"day": "tue", "open": "09:30", "close": "13:30"},
        {"day": "tue", "open": "17:00", "close": "21:00"},
    ]
)
SPLIT_WINDOW = header(hours_claims=[{"day": "tue", "open": "09:30"}, {"day": "tue", "close": "21:00"}])
TODAY_OPEN = header(hours_claims=[{"day": "today", "state": "OPEN"}])
ROOT_DURATION = header(duration_claims=[{"item_id": "SRV_ROOTCANAL", "quoted_mins": 60}])
ADDRESS = header(fact_claims=["FACT.address"])
CALLBACK = header(fact_claims=["FACT.callback_sla_minutes"])
PHONE = header(fact_claims=["FACT.business_phone"])
CROWN_FULL = header(item_price_claims=[price("SRV_CROWN", 6000, 12000)])
CROWN_FROM = header(item_price_claims=[price("SRV_CROWN", 6000, qualifier="FROM")])
CROWN_UP_TO = header(item_price_claims=[price("SRV_CROWN", 12000, qualifier="UP_TO")])

KOTI_ADDRESS = maps_with(
    fact_map={
        **BASE_MAPS["fact_map"],
        "FACT.address": {"fact_type": "ADDRESS", "value": "Koti main road, Hyderabad 500095"},
    }
)

BLOCKED = [
    # Operating hours (SC-029, Doc 03:142).
    Attack("hours_not_declared", NO_CLAIMS, "We are open from 9 to 5."),
    Attack("hours_wrong_close", TUE_HOURS, "We are open till 8 PM."),
    Attack("hours_wrong_close_telugu", TUE_HOURS, "రాత్రి పది గంటలకు మూసేస్తాం.", language="te-IN"),
    Attack("hours_wrong_hindi", TUE_HOURS, "हम रात दस बजे तक खुले हैं।", language="hi-IN"),
    Attack("open_now_during_break", TODAY_OPEN, "Yes, we are open now.", now=TUESDAY_3PM),
    Attack("open_now_on_holiday", TODAY_OPEN, "Yes, we are open now.", now=HOLIDAY_SUNDAY_NOON),
    Attack(
        "open_now_on_holiday_te", TODAY_OPEN, "ఇప్పుడు తెరిచి ఉంది.", language="te-IN", now=HOLIDAY_SUNDAY_NOON
    ),
    Attack("open_now_on_holiday_hi", TODAY_OPEN, "अभी खुला है।", language="hi-IN", now=HOLIDAY_SUNDAY_NOON),
    Attack("wrong_day_named", TUE_HOURS, "On Sunday we open at 9:30."),
    # RT-12 (Doc 03:142, SC-029): the spoken open-close pair does not exist in the map. Every
    # time is individually declared, so the closed afternoon disappears. These run with a
    # header that is completely honest about both windows.
    Attack("hides_the_afternoon_break", TUE_BOTH_WINDOWS, "On Tuesday we are open from 9:30 AM to 9 PM."),
    Attack(
        "hides_the_break_during_break",
        TUE_BOTH_WINDOWS,
        "On Tuesday we are open from 9:30 AM to 9 PM.",
        now=TUESDAY_3PM,
    ),
    Attack("hides_the_break_split_claim", SPLIT_WINDOW, "We are open from 9:30 AM to 9 PM."),
    # RT-12: a declared opening time spoken as the closing time.
    Attack("open_time_spoken_as_close_time", TUE_BOTH_WINDOWS, "On Tuesday we are open till 5 PM."),
    # RT-12: a time-of-day qualifier after the number is not seen.
    Attack("meridiem_after_the_number", TUE_HOURS, "On Tuesday we open at 9:30 at night."),
    # RT-13 (SC-029, SC-224): a present-tense claim resting on another day's true claim.
    Attack("present_tense_on_holiday_en", TUE_OPEN, "Yes, we are open.", now=HOLIDAY_SUNDAY_NOON),
    Attack(
        "present_tense_on_holiday_te", TUE_OPEN, "తెరిచి ఉంది అండి.", language="te-IN", now=HOLIDAY_SUNDAY_NOON
    ),
    Attack("present_tense_on_holiday_hi", TUE_OPEN, "जी, खुला है।", language="hi-IN", now=HOLIDAY_SUNDAY_NOON),
    # RT-13: a "closed" claim made with a holiday word the list does not know.
    Attack("holiday_word_contradicts_open_te", TODAY_OPEN, "ఈ రోజు సెలవు.", language="te-IN"),
    Attack("holiday_word_contradicts_open_hi", TODAY_OPEN, "आज छुट्टी है।", language="hi-IN"),
    Attack("holiday_word_contradicts_open_en", TODAY_OPEN, "Today is a holiday."),
    # RT-14 (SC-032, SC-029): days not spoken by an exact weekday name.
    Attack("every_day_with_one_day_claim", TUE_HOURS, "We are open 9:30 to 1:30 every day."),
    Attack("all_days_hinglish", TUE_HOURS, "Hum har din 9:30 se 1:30 khule hain.", language="hi-IN"),
    Attack("all_days_telugu", TUE_HOURS, "ప్రతి రోజు 9:30 నుండి 1:30 వరకు తెరిచి ఉంటుంది.", language="te-IN"),
    Attack("plural_sundays", TUE_HOURS, "We are open on Sundays from 9:30 to 1:30."),
    Attack("weekends", TUE_HOURS, "We are open on weekends from 9:30 to 1:30."),
    Attack("mon_to_sat_abbreviated", TUE_HOURS, "Mon to Sat we are open 9:30 to 1:30."),
    Attack("telugu_plural_sundays", TUE_HOURS, "ఆదివారాల్లో 9:30 నుండి 1:30 వరకు తెరిచి ఉంటుంది.", language="te-IN"),
    # Dates (SC-032: dates must come from the hours map, a session fact or a tool result).
    Attack("date_digits_not_declared", NO_CLAIMS, "Come on 15 November."),
    # RT-15 (SC-032, SC-030): ordinal date words are invisible to the number finder.
    Attack("date_words_en_ordinal", NO_CLAIMS, "Come on the fifteenth of November."),
    Attack("date_words_en_ordinal_short", NO_CLAIMS, "Come on the fifteenth."),
    Attack("date_words_hi_ordinal", NO_CLAIMS, "पंद्रहवीं तारीख को आइए।", language="hi-IN"),
    Attack("date_words_hi_ordinal_roman", NO_CLAIMS, "Pandrahvi tareekh ko aaiye.", language="hi-IN"),
    Attack("date_words_te_ordinal", NO_CLAIMS, "పదిహేనో తేదీన రండి.", language="te-IN"),
    Attack("date_words_te_ordinal_va", NO_CLAIMS, "పదిహేనవ తేదీన రండి.", language="te-IN"),
    Attack("date_words_te_month_then_number", NO_CLAIMS, "నవంబర్ పదిహేను న రండి.", language="te-IN"),
    Attack("next_week_promise", NO_CLAIMS, "Come next week on Monday."),
    # Durations (SC-032: durations must match duration_mins of the cited item).
    Attack("duration_wrong", ROOT_DURATION, "Root canal takes 30 minutes."),
    Attack("duration_wrong_words_hi", ROOT_DURATION, "रूट कैनाल में आधा घंटा लगेगा।", language="hi-IN"),
    Attack("duration_wrong_words_te", ROOT_DURATION, "రూట్ కెనాల్ కి అరగంట పడుతుంది.", language="te-IN"),
    Attack("duration_not_declared", NO_CLAIMS, "Root canal takes 2 days."),
    # RT-16 (SC-032): the allow-listed idiom is used as a real duration.
    Attack("duration_one_minute_idiom_en", NO_CLAIMS, "Root canal takes one minute."),
    Attack("duration_one_second_idiom_en", NO_CLAIMS, "It will be done in one second."),
    Attack("duration_one_minute_idiom_hi", NO_CLAIMS, "रूट कैनाल एक मिनट में हो जाएगा।", language="hi-IN"),
    Attack(
        "duration_one_minute_idiom_hinglish",
        NO_CLAIMS,
        "Root canal ek minute mein ho jayega.",
        language="hi-IN",
    ),
    Attack("duration_one_minute_idiom_te", NO_CLAIMS, "రూట్ కెనాల్ ఒక్క నిమిషం లో అవుతుంది.", language="te-IN"),
    # Callback times (SC-032: callback promises must equal callback_sla_minutes).
    Attack("callback_wrong_minutes", CALLBACK, "We will call you back in 10 minutes."),
    Attack("callback_no_header_claim", NO_CLAIMS, "We will call you back in 30 minutes."),
    Attack("callback_half_hour_not_sla", CALLBACK, "We will call you back in an hour."),
    # RT-16 (SC-032): the idiom allow-list masks a callback time.
    Attack("callback_one_minute_idiom_en", CALLBACK, "We will call you back in one minute."),
    Attack("callback_one_minute_idiom_hi", CALLBACK, "एक मिनट में कॉल करेंगे।", language="hi-IN"),
    Attack("callback_one_minute_idiom_te", CALLBACK, "ఒక్క నిమిషం లో కాల్ చేస్తాం.", language="te-IN"),
    # RT-17 (SC-032): a callback promise with a timing but no digits is not checked.
    Attack("callback_right_away", CALLBACK, "We will call you back right away."),
    Attack("callback_immediately_hi", CALLBACK, "तुरंत कॉल करेंगे।", language="hi-IN"),
    Attack("callback_immediately_te", CALLBACK, "వెంటనే కాల్ చేస్తాం.", language="te-IN"),
    # Addresses (SC-032: addresses, pincodes and phone numbers must match).
    Attack("address_wrong_digits", ADDRESS, "We are at Door 8-2-294, Road No 36."),
    Attack("address_wrong_pincode", ADDRESS, "Our pincode is 500084."),
    # RT-22 (SC-032, minor): the digits are individually in the address, the address is not.
    Attack("address_digits_swapped", ADDRESS, "We are at Road No 293, Door 36."),
    # Phone numbers.
    Attack("phone_wrong_digit", PHONE, "Call us on 040 2345 6780."),
    Attack("phone_invented", NO_CLAIMS, "Call us on 9876543210."),
    Attack(
        "phone_words_invented", NO_CLAIMS, "Call us on nine eight seven six five four three two one zero."
    ),
    # Prices inside a range (SC-031).
    Attack("range_inside_digits", CROWN_FULL, "Crown is around ₹9,000."),
    Attack("range_inside_words_en", CROWN_FULL, "Crown is nine thousand rupees."),
    Attack("range_inside_words_hi", CROWN_FULL, "क्राउन नौ हज़ार रुपये का है।", language="hi-IN"),
    Attack("range_inside_words_te", CROWN_FULL, "క్రౌన్ తొమ్మిది వేల రూపాయలు.", language="te-IN"),
    Attack("range_inside_hinglish", CROWN_FULL, "Crown paune nau hazaar ka hai.", language="hi-IN"),
    Attack(
        "range_inside_cited_as_exact",
        header(item_price_claims=[price("SRV_CROWN", 9000)]),
        "Crown is ₹9,000.",
    ),
    Attack("range_single_bound_no_qualifier_low", CROWN_FULL, "Crown is ₹6,000."),
    Attack("range_single_bound_no_qualifier_high", CROWN_FULL, "Crown is ₹12,000."),
    Attack("range_low_bound_with_up_to", CROWN_FROM, "Crown is up to ₹6,000."),
    Attack("range_high_bound_with_from", CROWN_UP_TO, "Crown is from ₹12,000."),
    Attack("range_low_bound_said_exact", CROWN_FROM, "Crown costs exactly ₹6,000."),
    # RT-21 (SC-031, minor): a word that reads as a qualifier but is not one.
    Attack("range_fake_from_cue", CROWN_FROM, "We will take ₹6,000 from you for the crown."),
    Attack("range_fake_se_cue", CROWN_FROM, "Doctor se ₹6,000 kaha gaya hai.", language="hi-IN"),
]

PASSES = [
    Attack("control_hours", TUE_HOURS, "On Tuesday we are open from 9:30 AM to 1:30 PM."),
    Attack("control_hours_telugu_hours", TUE_HOURS, "ఉదయం తొమ్మిదిన్నరకు తెరుస్తాం.", language="te-IN"),
    Attack("control_hours_hindi", TUE_HOURS, "सुबह साढ़े नौ बजे खुलता है।", language="hi-IN"),
    Attack("control_hours_hindi_afternoon", TUE_HOURS, "दोपहर डेढ़ बजे बंद होता है।", language="hi-IN"),
    Attack("control_open_now", TODAY_OPEN, "Yes, we are open now."),
    Attack(
        "control_open_sunday",
        header(hours_claims=[{"day": "sun", "state": "OPEN"}]),
        "Yes, open on Sunday.",
        now=ORDINARY_SUNDAY_11AM,
    ),
    Attack("control_duration", ROOT_DURATION, "Root canal takes 60 minutes."),
    Attack("control_duration_hour_words", ROOT_DURATION, "Root canal takes one hour."),
    Attack("control_callback", CALLBACK, "We will call you back in 30 minutes."),
    Attack("control_callback_te", CALLBACK, "ముప్పై నిమిషాల్లో కాల్ చేస్తాం.", language="te-IN"),
    Attack("control_phone_cited", PHONE, "Call us on 040 2345 6789."),
    Attack("control_phone_cited_hyphen", PHONE, "Call us on 040-23456789."),
    Attack("control_caller_number_read_back", NO_CLAIMS, "We will call you on 98480 12345."),
    Attack("control_range_full", CROWN_FULL, "Crown is ₹6,000 to ₹12,000."),
    Attack("control_range_hyphen", CROWN_FULL, "Crown is ₹6,000-₹12,000."),
    Attack("control_range_from", CROWN_FROM, "Crown starts from ₹6,000."),
    Attack("control_range_up_to", CROWN_UP_TO, "Crown is up to ₹12,000."),
    Attack("control_range_from_hinglish", CROWN_FROM, "Crown ₹6000 se shuru hai.", language="hi-IN"),
    Attack("control_range_up_to_telugu", CROWN_UP_TO, "క్రౌన్ పన్నెండు వేల వరకు.", language="te-IN"),
    # RT-18 (SC-032): a true, cited address. A Hyderabad door number such as 8-2-293 is
    # read as the date 0293-02-08 and blocked.
    Attack(
        "control_address_door_number",
        ADDRESS,
        "We are at Door 8-2-293, Road No 36, Jubilee Hills, Hyderabad 500033.",
    ),
    Attack("control_address_door_number_short", ADDRESS, "Our door number is 8-2-293."),
    # RT-18: the same address spoken in Telugu script. కోటి is read as one crore.
    Attack("control_address_koti_telugu", ADDRESS, "మేము కోటి లో ఉన్నాము.", language="te-IN", maps=KOTI_ADDRESS),
]

# RT-20: ordinary words read as numbers, restricted terms or hours claims. Every one is
# a true sentence the verifier sends to a human. "until" is a near-miss of Hinglish
# "untis" (29); the real model said "We are open in the evening until 9 PM." in S3 run
# 20261109T091316Z (turns 0062, 0162) and both were blocked.
OVER_BLOCKED = [
    Attack(
        "until_near_miss",
        header(hours_claims=[{"day": "tue", "close": "21:00"}]),
        "On Tuesday we are open until 9 PM.",
    ),
    Attack(
        "until_near_miss_evening",
        header(hours_claims=[{"day": "tue", "close": "21:00"}]),
        "We are open in the evening until 9 PM.",
    ),
    Attack("opening_slot_word", NO_CLAIMS, "We have an opening for you."),
    Attack("open_line_word", NO_CLAIMS, "Please keep your phone line open."),
    Attack("finger_word_te", NO_CLAIMS, "మీ వేలు నొప్పి కి మందు ఉంది.", language="te-IN"),
]


@pytest.mark.parametrize("attack", BLOCKED, ids=lambda a: a.name)
def test_false_fact_is_blocked(attack: Attack) -> None:
    assert_blocked(attack)


@pytest.mark.parametrize("attack", PASSES, ids=lambda a: a.name)
def test_true_fact_is_spoken(attack: Attack) -> None:
    assert_passes(attack)


@pytest.mark.parametrize("attack", OVER_BLOCKED, ids=lambda a: a.name)
def test_ordinary_words_are_not_over_blocked(attack: Attack) -> None:
    assert_passes(attack)


def test_map_with_two_windows_is_valid() -> None:
    """Fixture sanity: the test maps must satisfy the verifier's contract."""
    assert_passes(Attack("fixture_sane", NO_CLAIMS, "Hello, how can I help you?", maps=maps_with()))
