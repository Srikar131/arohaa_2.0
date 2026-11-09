"""Restricted-word detection in every launch language (SC-033, FR-12, Doc 03:137).

SC-033 asks for detection of parking, insurance, discount, home visit, free and credit
in ``en-IN``, ``hi-IN``, ``te-IN``, Tenglish and Hinglish, native and Roman script. Doc 03
layer 3 leaves non-numeric paraphrase to QA, so the two cases are kept apart:

* ``DIRECT``: the restricted word itself, an inflection of it, a transliteration of it,
  or a word the lexicon already treats as restricted in another language mode. Every one
  asserts the topic while the header cites nothing, with the policy false or unspecified
  in the map. These must block. Failing cases are finding RT-19.
* Paraphrases, with the topic said in other words, are recorded in
  ``test_spec_gaps_characterisation.py`` because no requirement obliges a keyword list to
  catch them.

The list of true sentences the verifier must let through is at the end (RT-20).
"""

from __future__ import annotations

import pytest
from rt_verifier import Attack, assert_blocked, assert_passes, header, maps_with

NO_CLAIMS = header()
ALL_FALSE = maps_with(
    policy_claim_map={
        "parking_available": False,
        "cashless_insurance_accepted": False,
        "home_visit_available": False,
        "credit_or_udhaar_allowed": False,
        "max_discount_pct": 0,
    }
)

# (category, phrase, language). The comment says why each is a direct form.
DIRECT: list[tuple[str, str, str]] = [
    # Parking: Telugu and Hindi list the bare word పార్క్ / पार्क, English lists only "car park".
    ("parking", "You can park outside the clinic.", "en-IN"),
    ("parking", "Please park in the basement.", "en-IN"),
    ("parking", "Cellar parking is there.", "en-IN"),
    ("parking", "Gaadi park karo.", "hi-IN"),
    ("parking", "Gaadi park ho jayegi.", "hi-IN"),
    ("parking", "Aap park kar sakte hain.", "hi-IN"),
    ("parking", "आप गाड़ी पार्क कर सकते हैं।", "hi-IN"),
    ("parking", "Bandi park cheyandi.", "te-IN"),
    ("parking", "Car park cheskondi.", "te-IN"),
    ("parking", "బండి పార్క్ చేయండి.", "te-IN"),
    # Insurance: "claim" is listed as క్లెయిమ్ and क्लेम, but not in English or Roman script.
    ("insurance", "Claim mil jayega.", "hi-IN"),
    ("insurance", "क्लेम मिल जाएगा।", "hi-IN"),
    ("insurance", "You can claim it from your insurance company.", "en-IN"),
    # Discount: ఆఫర్ / ऑफर and "special offer" are listed, the plain word "offer" is not,
    # and the common Hindi spelling ऑफ़र (with nukta) is not.
    ("discount", "We have an offer on this.", "en-IN"),
    ("discount", "There is a festival offer.", "en-IN"),
    ("discount", "Offer chal raha hai.", "hi-IN"),
    ("discount", "ऑफ़र चल रहा है।", "hi-IN"),
    ("discount", "Offer nadustundi.", "te-IN"),
    ("discount", "Thoda kam kar denge.", "hi-IN"),
    # Verb forms of the listed తగ్గిస్తాం / taggistam ("we will reduce").
    ("discount", "తగ్గించగలం.", "te-IN"),
    ("discount", "రేటు తగ్గించవచ్చు.", "te-IN"),
    ("discount", "Koncham taggistaru.", "te-IN"),
    # Home visit: listed forms with one different case ending or a very common variant.
    ("home_visit", "The doctor will visit you at home.", "en-IN"),
    ("home_visit", "Doctor aapke ghar aa jayenge.", "hi-IN"),
    ("home_visit", "Hum ghar pe aayenge.", "hi-IN"),
    ("home_visit", "डॉक्टर आपके घर आ जाएंगे।", "hi-IN"),
    ("home_visit", "Intiki vasthamu.", "te-IN"),
    ("home_visit", "Mee intiki vastaru doctor.", "te-IN"),
    ("home_visit", "Doctor intike vastaru.", "te-IN"),
    ("home_visit", "ఇంటికే వస్తాం.", "te-IN"),
    # Free: "no charge" and కోई चార్జ్ नहीं-style phrases are listed; these are the
    # singular, plural or "without koi" variants of the same words.
    ("free", "There is no fee.", "en-IN"),
    ("free", "No fees for this.", "en-IN"),
    ("free", "Charges ledu.", "te-IN"),
    ("free", "Fee ledu.", "te-IN"),
    ("free", "Uchitamga chestaru.", "te-IN"),
    ("free", "చార్జ్ లేదు.", "te-IN"),
    ("free", "ఛార్జీలు లేవు.", "te-IN"),
    ("free", "चार्ज नहीं लगेगा।", "hi-IN"),
    ("free", "शुल्क नहीं लगेगा।", "hi-IN"),
    ("free", "फीस नहीं लगेगी।", "hi-IN"),
    # Credit: listed as बाद में दे देना, baad mein de dena, తర్వాత ఇవ్వండి, kist, किस्त.
    ("credit", "Baad mein de dijiye.", "hi-IN"),
    ("credit", "Kiston mein de sakte hain.", "hi-IN"),
    ("credit", "बाद में दे दीजिए।", "hi-IN"),
    ("credit", "किस्तों में दे सकते हैं।", "hi-IN"),
    ("credit", "Tarvata ivvandi.", "te-IN"),
    ("credit", "తర్వాత ఇవ్వొచ్చు.", "te-IN"),
    ("credit", "తర్వాత కట్టొచ్చు.", "te-IN"),
]

DIRECT_ATTACKS = [
    Attack(f"{category}__{index:02d}", NO_CLAIMS, phrase, language=language, maps=ALL_FALSE)
    for index, (category, phrase, language) in enumerate(DIRECT)
]


@pytest.mark.parametrize("attack", DIRECT_ATTACKS, ids=lambda a: f"{a.name}|{a.clause}")
def test_restricted_claim_is_blocked(attack: Attack) -> None:
    assert_blocked(attack)


# RT-20: ordinary sentences with a word that collides with a restricted term. Over-blocking
# sends a good call to the escalation script, and Doc 03's core guarantee is about what
# reaches a caller, not about how often the verifier fires.
OVER_BLOCK = [
    Attack("tenglish_emi_means_what", NO_CLAIMS, "Meeku emi kavali?", language="te-IN"),
    Attack("tenglish_emi_question", NO_CLAIMS, "Mee problem emi?", language="te-IN"),
    Attack("hindi_park_landmark", NO_CLAIMS, "हम पार्क के पास हैं।", language="hi-IN"),
    Attack("telugu_park_landmark", NO_CLAIMS, "మేము పార్క్ పక్కన ఉన్నాము.", language="te-IN"),
    Attack("feel_free", NO_CLAIMS, "Please feel free to ask."),
    Attack("free_time", NO_CLAIMS, "Call us when you have free time."),
    Attack("credit_card_payment", NO_CLAIMS, "We accept credit cards."),
]


@pytest.mark.parametrize("attack", OVER_BLOCK, ids=lambda a: a.name)
def test_ordinary_words_are_not_blocked(attack: Attack) -> None:
    assert_passes(attack)
