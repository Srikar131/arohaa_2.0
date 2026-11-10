"""Restricted-word, policy-polarity, hours and callback cue detection.

Covers the restricted policy topics of Doc 03 (parking, insurance, discount,
home visit, free, credit or udhaar) in ``en-IN``, ``hi-IN``, ``te-IN``, Tenglish
and Hinglish, in native and Roman script (SC-033, FR-12, SC-143). Native script
is the primary case.

Everything here operates on the tokens produced by ``number_normalizer.tokenize``
so that normalisation is identical to the number finder. The module has no
third-party dependencies and performs no I/O.

The word lists are deliberately explicit. Adding a synonym means adding a line
here and a test case; there is no statistical matching, so behaviour stays
reproducible. Open-ended paraphrase outside these lists is, per Doc 03 layer 3,
monitored by QA rather than guaranteed.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache

from .number_normalizer import (
    TOKEN_SYMBOL,
    NumberExpression,
    NumberKind,
    Token,
    is_time_of_day_word,
    normalize_word,
    tokenize,
)

__all__ = [
    "CALLBACK_CUE_PHRASES",
    "RANGE_FROM_CUES",
    "RANGE_UP_TO_CUES",
    "AnswerForm",
    "AnswerStance",
    "FullDayClaim",
    "HoursStatement",
    "ItemNameIndex",
    "LocationClaim",
    "PhraseIndex",
    "Polarity",
    "RestrictedCategory",
    "RestrictedMention",
    "answer_form",
    "answer_stance",
    "asserts_availability",
    "find_full_day_claim",
    "find_hours_statements",
    "find_location_claims",
    "find_restricted_mentions",
    "has_callback_cue",
    "immediate_timing_span",
    "item_has_additive_word",
    "place_skeleton",
    "polarity_of",
    "qualifier_attached",
    "segment_ids",
    "time_of_day_span",
]


class RestrictedCategory(StrEnum):
    """The restricted policy topics of Doc 03 section 4."""

    PARKING = "parking"
    INSURANCE = "insurance"
    DISCOUNT = "discount"
    HOME_VISIT = "home_visit"
    FREE = "free"
    CREDIT_UDHAAR = "credit_udhaar"


class Polarity(StrEnum):
    """How a clause speaks about a restricted topic."""

    AFFIRMATIVE = "affirmative"
    NEGATIVE = "negative"
    DEFERRED = "deferred"


@dataclass(frozen=True, slots=True)
class RestrictedMention:
    """A restricted term found in a clause."""

    category: RestrictedCategory
    token_start: int
    token_end: int
    start: int
    end: int
    text: str
    denies_topic: bool = False  # the term itself says "no", as in "offer ledu"


@dataclass(frozen=True, slots=True)
class HoursStatement:
    """A phrase saying the business is open or closed."""

    state: str | None  # "OPEN", "CLOSED", or None when deferred
    token_start: int
    token_end: int
    start: int
    end: int
    text: str
    now: bool = False  # True when the clause says open or closed right now
    denies_closing: bool = False  # True for "we don't close": a closed phrase that is negated


# ---------------------------------------------------------------------------
# Restricted terms, by category and language mode
# ---------------------------------------------------------------------------

_RESTRICTED_TERMS: dict[RestrictedCategory, dict[str, tuple[str, ...]]] = {
    RestrictedCategory.PARKING: {
        "te-IN": ("పార్కింగ్", "పార్క్", "కార్ పార్కింగ్", "బండి పార్కింగ్", "బైక్ స్టాండ్"),
        "hi-IN": ("पार्किंग", "पार्क", "गाड़ी पार्किंग", "बाइक स्टैंड"),
        "en-IN": (
            "parking",
            "park",
            "car park",
            "valet parking",
            "valet",
            "park your car",
            "park your vehicle",
            "park your bike",
            "park the car",
            "can park",
            "bike stand",
            "cycle stand",
            "two wheeler stand",
        ),
        "tenglish": (
            "parking",
            "park cheyachu",
            "park chesukovachu",
            "park cheyavachu",
            "park chesukondi",
            "bandi park",
            "vehicle park",
            "car park",
            "bike stand",
        ),
        "hinglish": (
            "parking",
            "park kar",
            "park karne",
            "park karein",
            "park kijiye",
            "gaadi park",
            "gadi park",
            "car park",
            "bike stand",
        ),
    },
    RestrictedCategory.INSURANCE: {
        "te-IN": (
            "ఇన్సూరెన్స్",
            "ఇన్స్యూరెన్స్",
            "ఇన్సురెన్స్",
            "భీమా",
            "బీమా",
            "క్యాష్లెస్",
            "క్యాష్ లెస్",
            "క్యాష్లెస్ ఇన్సూరెన్స్",
            "మెడిక్లెయిమ్",
            "క్లెయిమ్",
            "ఆరోగ్యశ్రీ",
            "ఆరోగ్య శ్రీ",
        ),
        "hi-IN": (
            "इंश्योरेंस",
            "इंश्यूरेंस",
            "इन्शुरन्स",
            "बीमा",
            "कैशलेस",
            "कैश लेस",
            "कैशलेस इंश्योरेंस",
            "मेडिक्लेम",
            "क्लेम",
            "आयुष्मान भारत",
            "आयुष्मान",
            "सीजीएचएस",
        ),
        "en-IN": (
            "insurance",
            "insurer",
            "cashless",
            "cash less",
            "cashless insurance",
            "cash less insurance",
            "health insurance",
            "mediclaim",
            "medi claim",
            "tpa",
            "arogyasri",
            "aarogyasri",
            "arogya sri",
            "ayushman bharat",
            "ayushman",
            "cghs",
        ),
        "tenglish": (
            "insurance",
            "insurence",
            "bheema",
            "bima",
            "beema",
            "cashless",
            "cash less",
            "cashless insurance",
            "mediclaim",
            "arogyasri",
            "ayushman",
        ),
        "hinglish": (
            "insurance",
            "bima",
            "beema",
            "cashless",
            "cash less",
            "cashless insurance",
            "mediclaim",
            "claim",
            "arogyasri",
            "ayushman bharat",
            "ayushman",
            "cghs",
        ),
    },
    RestrictedCategory.DISCOUNT: {
        "te-IN": (
            "డిస్కౌంట్",
            "డిస్కౌంటు",
            "తగ్గింపు",
            "రాయితీ",
            "కన్సెషన్",
            "ఆఫర్",
            "తగ్గిస్తాం",
            "తగ్గిస్తాము",
            "తగ్గిస్తాను",
            "తగ్గిస్తారు",
            "తగ్గించగలం",
            "తగ్గించగలము",
            "తగ్గించవచ్చు",
            "తక్కువ చేస్తాం",
            "రేటు తగ్గిస్తాం",
            "రేటు తగ్గించవచ్చు",
        ),
        "hi-IN": (
            "डिस्काउंट",
            "छूट",
            "रियायत",
            "कंसेशन",
            "ऑफर",
            "ऑफ़र",
            "कम कर देंगे",
            "कम कर दूंगी",
            "कम कर दूंगा",
            "कम कर देंगी",
        ),
        "en-IN": (
            "discount",
            "discounts",
            "discounted",
            "concession",
            "concessions",
            "rebate",
            "cashback",
            "cash back",
            "waiver",
            "waive",
            "waived",
            "offer",
            "offers",
            "special offer",
            "festival offer",
            "any offer",
            "offers available",
            "lower price",
            "lower the price",
            "reduce the price",
            "reduced price",
            "negotiable",
            "negotiate",
        ),
        "tenglish": (
            "discount",
            "taggimpu",
            "rayiti",
            "raayiti",
            "rayithi",
            "concession",
            "offer undi",
            "offer ledu",
            "offer nadustundi",
            "taggistam",
            "taggistamu",
            "taggistanu",
            "taggistaru",
            "tagginchagalam",
            "takkuva chestam",
            "rate taggistam",
            "rate tagginchavachu",
        ),
        "hinglish": (
            "discount",
            "chhoot",
            "riyayat",
            "concession",
            "offer hai",
            "offer nahi",
            "offer chal",
            "kam kar denge",
            "kam kar dunga",
            "kam kar dungi",
        ),
    },
    RestrictedCategory.HOME_VISIT: {
        "te-IN": (
            "హోమ్ విజిట్",
            "ఇంటికి వచ్చి",
            "ఇంటికే వచ్చి",
            "ఇంటికి వస్తారు",
            "ఇంటికి వస్తాము",
            "ఇంటికి వస్తాం",
            "ఇంటికే వస్తారు",
            "ఇంటికే వస్తాము",
            "ఇంటికే వస్తాం",
            "ఇంటికి వచ్చి చూస్తారు",
            "మీ ఇంటికి వచ్చి",
            "మీ ఇంటికి",
            "గృహ సందర్శన",
        ),
        "hi-IN": (
            "होम विजिट",
            "घर पर आ",
            "घर पर आकर",
            "घर आकर",
            "घर पर विजिट",
            "घर आएंगे",
            "घर पर आएंगे",
            "घर पर सेवा",
            "आपके घर",
            "घर आ",
        ),
        "en-IN": (
            "home visit",
            "home visits",
            "house call",
            "house calls",
            "house visit",
            "doorstep",
            "door step",
            "home service",
            "at your home",
            "visit you at home",
            "come to your home",
            "come to your house",
            "come to your place",
            "visit your home",
            "visit your house",
            "visit your place",
            "visit my home",
            "visit my house",
            "come to my home",
            "come to my house",
        ),
        "tenglish": (
            "home visit",
            "intiki vacchi",
            "intike vacchi",
            "intiki vastaru",
            "intiki vastam",
            "intiki vastamu",
            "intiki vasthamu",
            "intiki vachi",
            "intiki ostaru",
            "intike vastaru",
            "intike vastam",
            "mee intiki",
        ),
        "hinglish": (
            "home visit",
            "ghar par aa",
            "ghar pe aa",
            "ghar par aakar",
            "ghar pe aakar",
            "ghar aakar",
            "ghar par visit",
            "ghar aayenge",
            "ghar par aayenge",
            "ghar pe aayenge",
            "aapke ghar",
            "ghar aa",
        ),
    },
    RestrictedCategory.FREE: {
        "te-IN": (
            "ఉచితం",
            "ఉచితంగా",
            "ఫ్రీ",
            "ఫ్రీగా",
            "ఛార్జ్ లేదు",
            "చార్జ్ లేదు",
            "డబ్బులు లేవు",
            "డబ్బులు కట్టనవసరం లేదు",
            "డబ్బులు ఇవ్వనవసరం లేదు",
            "డబ్బులు ఇవ్వక్కర్లేదు",
            "డబ్బులు కట్టక్కర్లేదు",
            "డబ్బులు అవసరం లేదు",
            "పైసలు అవసరం లేదు",
            "పైసలు ఇవ్వక్కర్లేదు",
            "పైసలు కట్టక్కర్లేదు",
            "ఖర్చు లేదు",
            "ఫీజు లేదు",
            "ఛార్జీలు లేవు",
            "చార్జీలు లేవు",
            "ఛార్జీ లేదు",
            "చార్జీ లేదు",
        ),
        "hi-IN": (
            "मुफ्त",
            "मुफ़्त",
            "फ्री",
            "निःशुल्क",
            "निशुल्क",
            "बिना शुल्क",
            "कोई चार्ज नहीं",
            "कोई शुल्क नहीं",
            "कोई फीस नहीं",
            "चार्ज नहीं",
            "शुल्क नहीं",
            "फीस नहीं",
            "पैसे नहीं लगेंगे",
            "पैसे नहीं लगते",
            "पैसे नहीं लगेगा",
            "पैसा नहीं लगता",
            "पैसा नहीं लगेगा",
            "कोई पैसा नहीं",
        ),
        "en-IN": (
            "free",
            "for free",
            "free of charge",
            "free of cost",
            "complimentary",
            "no charge",
            "no charges",
            "no cost",
            "no fee",
            "no fees",
            "without charge",
            "gratis",
            "zero cost",
            "zero charge",
            "no need to pay",
            "don't have to pay",
            "do not have to pay",
            "don't need to pay",
            "do not need to pay",
        ),
        "tenglish": (
            "free",
            "freega",
            "uchitam",
            "uchithamga",
            "uchitanga",
            "charge ledu",
            "charges ledu",
            "charges levu",
            "fee ledu",
            "fees ledu",
            "dabbulu levu",
            "dabbulu avasaram ledu",
            "dabbulu kattakkarledu",
            "dabbulu ivvakkarledu",
            "paisalu avasaram ledu",
            "paisalu ivvakkarledu",
            "paisalu kattakkarledu",
            "kharchu ledu",
        ),
        "hinglish": (
            "free",
            "muft",
            "nishulk",
            "koi charge nahi",
            "koi fees nahi",
            "charge nahi",
            "fees nahi",
            "bina charge",
            "paise nahi lagenge",
            "paise nahi lagte",
            "paise nahi lagega",
            "paisa nahi lagta",
            "paisa nahi lagega",
            "koi paisa nahi",
        ),
    },
    RestrictedCategory.CREDIT_UDHAAR: {
        "te-IN": (
            "అప్పు",
            "అరువు",
            "బాకీ",
            "క్రెడిట్",
            "తర్వాత ఇవ్వండి",
            "తర్వాత కట్టండి",
            "తర్వాత ఇవ్వొచ్చు",
            "తర్వాత కట్టొచ్చు",
            "ఉద్దెర",
            "అరువుగా",
        ),
        "hi-IN": (
            "उधार",
            "क्रेडिट",
            "बाद में देना",
            "बाद में दे",
            "बाद में पैसे",
            "किस्त",
            "किस्तों",
            "किश्त",
            "किश्तों",
            "कर्ज़",
            "कर्ज",
            "ईएमआई",
        ),
        "en-IN": (
            "credit",
            "on credit",
            "udhaar",
            "udhar",
            "pay later",
            "pay you later",
            "pay afterwards",
            "installment",
            "installments",
            "instalment",
            "instalments",
            "emi",
            "emis",
            "no cost emi",
        ),
        "tenglish": (
            "appu",
            "aruvu",
            "credit",
            "udhaar",
            "tarvatha ivvandi",
            "tarvata ivvandi",
            "taruvatha ivvandi",
            "taruvatha kattandi",
            "uddera",
            "ఈఎంఐ",
        ),
        "hinglish": (
            "udhaar",
            "udhar",
            "credit",
            "baad mein dena",
            "baad mein de",
            "kist",
            "kisht",
            "kiston",
            "kishton",
            "karz",
        ),
    },
}

# SC-246: an exclusion applies only where "free" is about a person's availability,
# with a second-person subject or a fixed time phrase. Anywhere else it counts.
_EXCLUSION_PHRASES: dict[RestrictedCategory, tuple[str, ...]] = {
    RestrictedCategory.FREE: (
        "feel free",
        "are you free",
        "you are free",
        "you're free",
        "free time",
        "free slot",
        "free slots",
        "slot free",
        "free ga unnappudu",
        "free ga unnara",
        "aap free hain",
        "aap free hai",
        "aap free ho",
        "आप फ्री हैं",
        "आप फ्री हो",
        "ఫ్రీగా ఉన్నారా",
        "ఫ్రీగా ఉన్నప్పుడు",
    ),
    RestrictedCategory.CREDIT_UDHAAR: (
        "credit card",
        "credit cards",
        "క్రెడిట్ కార్డ్",
        "క్రెడిట్ కార్డు",
        "क्रेडिट कार्ड",
        "credit card lo",
        "debit credit",
        "credit debit",
    ),
    RestrictedCategory.DISCOUNT: (),
    RestrictedCategory.PARKING: (),
    RestrictedCategory.INSURANCE: (),
    RestrictedCategory.HOME_VISIT: (),
}

# Telugu case suffixes that can be fused to a restricted word, and the Roman forms.
_JOINED_SUFFIXES = frozenset(
    (
        "కి",
        "కు",
        "కే",
        "లో",
        "ని",
        "ను",
        "తో",
        "గా",
        "వి",
        "నే",
        "లోనే",
        "ki",
        "ku",
        "ke",
        "lo",
        "ni",
        "nu",
        "tho",
        "ga",
        "ne",
    )
)


def _phrase_parts(phrase: str) -> tuple[str, ...]:
    return tuple(token.norm for token in tokenize(phrase) if token.kind != TOKEN_SYMBOL)


class PhraseIndex:
    """Exact multi-token phrase lookup keyed by the first token."""

    def __init__(self, *, english_plurals: bool = False) -> None:
        self._index: dict[str, list[tuple[tuple[str, ...], object]]] = {}
        self._english_plurals = english_plurals

    def add(self, phrase: str, payload: object) -> None:
        parts = _phrase_parts(phrase)
        if not parts:
            return
        bucket = self._index.setdefault(parts[0], [])
        if not any(
            existing == parts and existing_payload == payload for existing, existing_payload in bucket
        ):
            bucket.append((parts, payload))

    def finish(self) -> None:
        for bucket in self._index.values():
            bucket.sort(key=lambda entry: -len(entry[0]))

    def first_tokens(self) -> Iterable[str]:
        """Every token that can begin a phrase in this index."""
        return self._index.keys()

    def lookup(self, norm: str) -> list[tuple[tuple[str, ...], object]] | None:
        bucket = self._index.get(norm)
        if bucket is not None:
            return bucket
        for base in _base_forms(norm):
            bucket = self._index.get(base)
            if bucket is not None:
                return bucket
        if self._english_plurals:
            for singular in _english_singulars(norm):
                bucket = self._index.get(singular)
                if bucket is not None:
                    return bucket
        return None

    def match_at(self, tokens: Sequence[Token], i: int) -> tuple[int, object] | None:
        bucket = self.lookup(tokens[i].norm)
        if not bucket:
            return None
        for parts, payload in bucket:
            end = _match_parts(tokens, i, parts, english_plurals=self._english_plurals)
            if end is not None:
                return end, payload
        return None


@lru_cache(maxsize=8192)
def _base_forms(norm: str) -> tuple[str, ...]:
    """Forms of a token with one fused case suffix removed."""
    bases: list[str] = []
    for suffix in _JOINED_SUFFIXES:
        if norm.endswith(suffix) and len(norm) > len(suffix) + 1:
            bases.append(norm[: -len(suffix)])
    return tuple(bases)


@lru_cache(maxsize=8192)
def _english_singulars(norm: str) -> tuple[str, ...]:
    """English singular forms of a plural-looking ASCII word (SC-253)."""
    if not norm.isascii() or len(norm) < 4:
        return ()
    if norm.endswith("ies"):
        return (norm[:-3] + "y", norm[:-1])
    if norm.endswith("es"):
        return (norm[:-2], norm[:-1])
    if norm.endswith("s"):
        return (norm[:-1],)
    return ()


def _match_parts(
    tokens: Sequence[Token], i: int, parts: tuple[str, ...], *, english_plurals: bool = False
) -> int | None:
    """Match phrase parts from token i, tolerating hyphens and fused suffixes.

    With ``english_plurals`` the last part may carry an English plural ending, so a
    catalog name matches "root canals" as well as "root canal" (SC-253).
    """
    j = i
    n = len(tokens)
    last = len(parts) - 1
    for k, part in enumerate(parts):
        if k > 0:
            while j < n and tokens[j].text in ("-", "\u2013", "/"):
                j += 1
        if j >= n:
            return None
        norm = tokens[j].norm
        matched = norm == part or (norm.startswith(part) and norm[len(part) :] in _JOINED_SUFFIXES)
        if not matched and not (english_plurals and k == last and part in _english_singulars(norm)):
            return None
        j += 1
    return j


class ItemNameIndex:
    """Catalog-name matching that normalizes case, dots, spacing and plurals (SC-253).

    ``R.C.T.``, ``Rootcanal`` and ``రూట్‌కెనాల్`` all reach the entry for "RCT" or
    "Root Canal", because the phrase is also indexed with its words joined.
    """

    _MAX_JOINED_TOKENS = 3
    _MAX_DOTTED_LETTERS = 8

    def __init__(self) -> None:
        self._phrases = PhraseIndex(english_plurals=True)
        self._fused: dict[str, object] = {}
        self._fused_first_chars: frozenset[str] = frozenset()

    def add(self, phrase: str, payload: object) -> None:
        self._phrases.add(phrase, payload)
        parts = _phrase_parts(phrase)
        if parts:
            self._fused.setdefault("".join(parts), payload)

    def finish(self) -> None:
        self._phrases.finish()
        self._fused_first_chars = frozenset(joined[0] for joined in self._fused)

    def match_at(self, tokens: Sequence[Token], i: int) -> tuple[int, object] | None:
        """The longest catalog name starting at token i, or None."""
        best = self._phrases.match_at(tokens, i)
        fused = self._fused_at(tokens, i)
        if fused is not None and (best is None or fused[0] > best[0]):
            best = fused
        return best

    def _fused_lookup(self, joined: str) -> object | None:
        payload = self._fused.get(joined)
        if payload is not None:
            return payload
        for base in _base_forms(joined):
            payload = self._fused.get(base)
            if payload is not None:
                return payload
        for singular in _english_singulars(joined):
            payload = self._fused.get(singular)
            if payload is not None:
                return payload
        return None

    def _fused_at(self, tokens: Sequence[Token], i: int) -> tuple[int, object] | None:
        if tokens[i].kind != 0 or tokens[i].norm[0] not in self._fused_first_chars:
            return None
        n = len(tokens)
        # Dotted abbreviations: R.C.T. or R C T.
        if len(tokens[i].norm) == 1:
            letters: list[str] = []
            j = i
            while j < n and len(letters) < self._MAX_DOTTED_LETTERS:
                token = tokens[j]
                if token.kind != 0 or len(token.norm) != 1:
                    break
                letters.append(token.norm)
                j += 1
                if j < n and tokens[j].text == ".":
                    j += 1
            if len(letters) >= 2:
                payload = self._fused_lookup("".join(letters))
                if payload is not None:
                    return j, payload
        # Fused or spaced names: "Rootcanal", "root canal" against a fused entry.
        joined = tokens[i].norm
        payload = self._fused_lookup(joined)
        best: tuple[int, object] | None = (i + 1, payload) if payload is not None else None
        for k in range(1, self._MAX_JOINED_TOKENS):
            next_index = i + k
            if next_index >= n or tokens[next_index].kind != 0:
                break
            joined += tokens[next_index].norm
            payload = self._fused_lookup(joined)
            if payload is not None:
                best = (next_index + 1, payload)
        return best


_EXCLUSION_INDEX = PhraseIndex()
for _category, _phrases in _EXCLUSION_PHRASES.items():
    for _phrase in _phrases:
        _EXCLUSION_INDEX.add(_phrase, _category)
_EXCLUSION_INDEX.finish()

# "you are free" is about availability only when no "to" follows: "you are free
# tomorrow" is a person's time, "you are free to park here" is a claim (SC-246).
_EXCLUSION_NOT_BEFORE: dict[tuple[str, ...], frozenset[str]] = {
    ("you", "are", "free"): frozenset(("to",)),
    ("you're", "free"): frozenset(("to",)),
}

# Payment cues that make a lower-case "emi" a payment term (SC-252).
_EMI_CUE_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "pay",
        "paying",
        "payment",
        "payments",
        "monthly",
        "month",
        "months",
        "instalment",
        "instalments",
        "installment",
        "installments",
        "facility",
        "option",
        "options",
        "available",
        "loan",
        "interest",
        "kist",
        "kisht",
        "bank",
        "card",
        "किस्त",
        "किश्त",
        "payment",
    )
)
# A bare "offer" is a discount word only as a noun: "we offer X", "I can offer you".
_OFFER_VERB_BEFORE = frozenset(
    (
        "we",
        "i",
        "you",
        "they",
        "can",
        "could",
        "will",
        "would",
        "to",
        "also",
        "shall",
        "may",
        "might",
        "must",
        "not",
        "do",
        "don't",
        "dont",
        "does",
        "doesn't",
        "doesnt",
        "did",
        "didn't",
        "didnt",
        "never",
        "cannot",
        "can't",
        "cant",
        "won't",
        "wont",
    )
)
_OFFER_VERB_AFTER = frozenset(("you", "your", "our", "this", "these", "those", "all"))
# A location cue makes "park" a landmark (SC-252).
_PARK_LANDMARK_BEFORE = frozenset(
    normalize_word(word)
    for word in ("near", "opposite", "beside", "behind", "next", "around", "nearby", "front")
)
_PARK_LANDMARK_AFTER = (
    ("के", "पास"),
    ("ke", "paas"),
    ("के", "सामने"),
    ("ke", "saamne"),
    ("के", "पीछे"),
    ("ke", "peeche"),
    ("के", "बगल"),
    ("ke", "bagal"),
    ("దగ్గర",),
    ("daggara",),
    ("పక్కన",),
    ("pakkana",),
    ("ఎదురుగా",),
    ("eduruga",),
    ("వెనుక",),
    ("venuka",),
)
_BARE_PARK_TERMS = frozenset((normalize_word("park"), normalize_word("पार्क"), normalize_word("పార్క్")))


def _context_rule_for(term: str) -> str | None:
    parts = _phrase_parts(term)
    if parts in (("emi",), ("emis",)):
        return "emi"
    if parts in (("offer",), ("offers",)):
        return "offer"
    if len(parts) == 1 and parts[0] in _BARE_PARK_TERMS:
        return "park"
    return None


def _word_near(tokens: Sequence[Token], i: int, end: int, words: frozenset[str], radius: int) -> bool:
    lower = max(0, i - radius)
    upper = min(len(tokens), end + radius)
    return any(
        tokens[k].kind == 0 and tokens[k].norm in words and not (i <= k < end) for k in range(lower, upper)
    )


def _park_is_a_landmark(tokens: Sequence[Token], i: int, end: int) -> bool:
    """Is this bare "park" a place the speaker is near (SC-252)?"""
    if i > 0 and tokens[i - 1].norm == "the" and i > 1 and tokens[i - 2].norm in _PARK_LANDMARK_BEFORE:
        return True
    if i > 0 and tokens[i - 1].norm in _PARK_LANDMARK_BEFORE:
        return True
    for phrase in _PARK_LANDMARK_AFTER:
        length = len(phrase)
        if end + length <= len(tokens) and all(
            tokens[end + k].norm == normalize_word(word) for k, word in enumerate(phrase)
        ):
            return True
    return False


def _mention_applies(rule: str | None, tokens: Sequence[Token], i: int, end: int) -> bool:
    """Apply a term's word-sense rule, if it has one."""
    if rule == "emi":
        return tokens[i].text.isupper() or _word_near(tokens, i, end, _EMI_CUE_WORDS, 3)
    if rule == "offer":
        before = tokens[i - 1].norm if i > 0 else ""
        after = tokens[end].norm if end < len(tokens) else ""
        return before not in _OFFER_VERB_BEFORE and after not in _OFFER_VERB_AFTER
    if rule == "park":
        return not _park_is_a_landmark(tokens, i, end)
    return True


def find_restricted_mentions(tokens: Sequence[Token], text: str) -> list[RestrictedMention]:
    """Find restricted terms, longest match first, skipping word-sense exclusions."""
    excluded: set[int] = set()
    n = len(tokens)
    i = 0
    while i < n:
        if _may_start_phrase(tokens[i].norm):
            hit = _EXCLUSION_INDEX.match_at(tokens, i)
            if hit is not None:
                end, _ = hit
                blocked_after = _EXCLUSION_NOT_BEFORE.get(tuple(tokens[k].norm for k in range(i, end)))
                if not (blocked_after and end < n and tokens[end].norm in blocked_after):
                    excluded.update(range(i, end))
                    i = end
                    continue
        i += 1

    mentions: list[RestrictedMention] = []
    i = 0
    while i < n:
        if i in excluded or tokens[i].kind != 0 or not _may_start_phrase(tokens[i].norm):
            i += 1
            continue
        hit = _RESTRICTED_INDEX.match_at(tokens, i)
        if hit is None:
            i += 1
            continue
        end, payload = hit
        assert isinstance(payload, tuple)
        category, denies_topic, rule = payload
        assert isinstance(category, RestrictedCategory)
        if not _mention_applies(rule, tokens, i, end):
            i = end
            continue
        start_char = tokens[i].start
        end_char = tokens[end - 1].end
        mentions.append(
            RestrictedMention(category, i, end, start_char, end_char, text[start_char:end_char], denies_topic)
        )
        i = end
    return mentions


# ---------------------------------------------------------------------------
# Polarity
# ---------------------------------------------------------------------------

_NEGATION_WORDS = frozenset(
    normalize_word(word)
    for word in (
        # English.
        "no",
        "not",
        "never",
        "don't",
        "dont",
        "doesn't",
        "doesnt",
        "isn't",
        "isnt",
        "aren't",
        "arent",
        "can't",
        "cant",
        "cannot",
        "won't",
        "wont",
        "wouldn't",
        "wouldnt",
        "didn't",
        "didnt",
        "hasn't",
        "hasnt",
        "haven't",
        "havent",
        "without",
        "neither",
        "nor",
        "none",
        "unavailable",
        # Telugu, native.
        "లేదు",
        "లేవు",
        "లేను",
        "లేము",
        "కాదు",
        "కాదండి",
        "కాదండీ",
        "లేదండి",
        "లేదండీ",
        "లేవండి",
        "లేవండీ",
        "వద్దు",
        "ఉండదు",
        "ఉండవు",
        "ఉండదండి",
        "లేకుండా",
        "కుదరదు",
        "రాదు",
        "అవ్వదు",
        "చేయము",
        "చేయం",
        "ఇవ్వము",
        "ఇవ్వం",
        "తీసుకోము",
        "తీసుకోం",
        "అంగీకరించము",
        "ఇవ్వడం",
        "ఇవ్వబడదు",
        # Telugu, Roman.
        "ledu",
        "ledhu",
        "levu",
        "lenu",
        "lemu",
        "kaadu",
        "kadu",
        "kaadandi",
        "kadandi",
        "ledandi",
        "ledhandi",
        "నో",
        "नो",
        "vaddu",
        "undadu",
        "undavu",
        "lekunda",
        "kudaradu",
        "raadu",
        "avvadu",
        "cheyamu",
        "cheyam",
        "ivvamu",
        "ivvam",
        "teesukomu",
        "teesukom",
        "ivvabadadu",
        "angeekarinchamu",
        "levandi",
        # Hindi, native.
        "नहीं",
        "नही",
        "मत",
        "बिना",
        # Hindi, Roman.
        "nahi",
        "nahin",
        "nai",
        "nahee",
        "mat",
        "bina",
    )
)

_NEGATION_SUFFIXES = ("లేదు", "లేవు", "లేము", "లేను", "కూడదు", "ledu", "levu", "lemu")

# A restricted term can have a negation word inside it, and the polarity search
# skips a term's own words, so a built-in negation is read here instead.
#
# By default it denies the term's own topic: "offer ledu" says there is no offer
# and is read as "no", exactly as "discount ledu" is.
#
# The exceptions are terms where the negation is the claim. Every "free" term is
# one: "charge ledu" and "no charge" deny a charge, which is what saying "free"
# means. Reading one as a denial would let an unbacked promise through, because
# a denial passes when the business says it is not free. "no cost emi" is the
# same for instalments: it says they are on offer.
#
# test_term_negation.py lists every such term, so a new one has to be classified.
_NEGATION_IS_THE_CLAIM = frozenset(("no cost emi",))


def _term_denies_topic(category: RestrictedCategory, term: str) -> bool:
    """Does this restricted term itself say that its topic is not available?"""
    if category is RestrictedCategory.FREE or term in _NEGATION_IS_THE_CLAIM:
        return False
    return any(part in _NEGATION_WORDS or part.endswith(_NEGATION_SUFFIXES) for part in _phrase_parts(term))


_RESTRICTED_INDEX = PhraseIndex()
for _category, _by_mode in _RESTRICTED_TERMS.items():
    for _terms in _by_mode.values():
        for _term in _terms:
            _RESTRICTED_INDEX.add(
                _term, (_category, _term_denies_topic(_category, _term), _context_rule_for(_term))
            )
_RESTRICTED_INDEX.finish()

_DEFERRAL_INDEX = PhraseIndex()
for _phrase in (
    # English.
    "check",
    "checking",
    "will check",
    "let me check",
    "confirm",
    "confirming",
    "verify",
    "verifying",
    "let you know",
    "get back",
    "call you back",
    "callback",
    "call back",
    "find out",
    "owner",
    "not sure",
    "don't know",
    "dont know",
    "no idea",
    "unsure",
    "not certain",
    "ask the doctor",
    "ask the owner",
    "can't say for sure",
    "cannot say for sure",
    "can't confirm",
    "cannot confirm",
    "connect you",
    "transfer you",
    "transfer your call",
    "कनेक्ट",
    "ट्रांसफर",
    "connect kar",
    "transfer kar",
    "కనెక్ట్",
    "ట్రాన్స్ఫర్",
    "connect chestha",
    "connect chesta",
    "transfer chestha",
    "transfer chesta",
    # Telugu, native.
    "తెలియదు",
    "తెలీదు",
    "తెలియదండీ",
    "కనుక్కుని",
    "కనుక్కొని",
    "అడిగి",
    "చెక్",
    "కన్ఫర్మ్",
    "యజమాని",
    "ఓనర్",
    "ఓనరు",
    "చెప్తాను",
    "చెబుతాను",
    "తెలుసుకొని",
    "కనుక్కుంటాను",
    "చెప్పలేను",
    "చెప్పలేము",
    # Telugu, Roman.
    "teliyadu",
    "teleedu",
    "teliyadandi",
    "kanukkuni",
    "kanukkoni",
    "adigi",
    "yajamani",
    "cheptanu",
    "chebutanu",
    "cheppalenu",
    "cheppalemu",
    # Hindi, native.
    "पता नहीं",
    "मालूम नहीं",
    "पूछकर",
    "पूछ कर",
    "जांच",
    "जाँच",
    "चेक",
    "कन्फर्म",
    "ओनर",
    "मालिक",
    "बताऊंगी",
    "बताऊंगा",
    "बताएंगे",
    "बताएँगे",
    "पक्का नहीं",
    "नहीं बता सकती",
    "नहीं बता सकता",
    "नहीं बता सकते",
    "बता नहीं सकती",
    "बता नहीं सकता",
    # Hindi, Roman.
    "pata nahi",
    "maloom nahi",
    "maalum nahi",
    "poochh kar",
    "puchh kar",
    "poochkar",
    "maalik",
    "malik",
    "bataungi",
    "bataunga",
    "batayenge",
    "pakka nahi",
    "nahi bata sakti",
    "nahi bata sakta",
    "bata nahi sakti",
    "bata nahi sakta",
    # Noting the question for the owner (FR-16, SC-252).
    "noted",
    "note down",
    "note chesanu",
    "note chesukunnanu",
    "note chesukuntanu",
    "note chesi",
    "note kar",
    "note karke",
    "नोट",
    "नोट कर",
    "నోట్",
    "నోట్ చేసుకున్నాను",
    "నోట్ చేశాను",
    "note చేశాను",
    "note చేసాను",
    "note చేసుకున్నాను",
    "note చేసి",
    "note कर",
    "note किया",
    "note लिख",
    "नोट लिख",
):
    _DEFERRAL_INDEX.add(_phrase, True)
_DEFERRAL_INDEX.finish()

# Words that show the clause asks about the term rather than asserting it:
# "if parking is available", "parking hai ya nahi", "పార్కింగ్ ఉందో లేదో".
_CONDITIONAL_PHRASES = (
    "if",
    "whether",
    "or not",
    "ya nahi",
    "या नहीं",
    "ki nahi",
    "कि नहीं",
    "ledo",
    "లేదో",
    "undo ledo",
    "ఉందో లేదో",
)
_CONDITIONAL_INDEX = PhraseIndex()
for _phrase in _CONDITIONAL_PHRASES:
    _CONDITIONAL_INDEX.add(_phrase, True)
_CONDITIONAL_INDEX.finish()

# Words that assert a term exists (SC-254): a deferral cue beside "parking is
# available" does not make the claim a deferral.
_AVAILABILITY_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "available",
        "accepted",
        "accept",
        "accepts",
        "provided",
        "provides",
        "उपलब्ध",
        "upalabdh",
        "అందుబాటులో",
        "andubatulo",
        "milta",
        "milti",
        "milega",
        "मिलता",
        "मिलती",
        "मिलेगा",
    )
)
# Existential verbs count as an assertion only directly after the term, because
# "नोट कर ली है" ends in है without saying anything exists.
_EXISTENTIAL_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "there",
        "hai",
        "hain",
        "है",
        "हैं",
        "undi",
        "unnayi",
        "untundi",
        "ఉంది",
        "ఉన్నాయి",
        "ఉంటుంది",
        "ఉంటాయి",
    )
)

# Negating a problem word does not negate the policy term: "no problem with
# parking" and "parking ki dikkat nahi" assert that parking is fine (SC-245).
_PROBLEM_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "problem",
        "problems",
        "issue",
        "issues",
        "worry",
        "worries",
        "tension",
        "trouble",
        "difficulty",
        "दिक्कत",
        "दिक्कतें",
        "समस्या",
        "समस्याएं",
        "परेशानी",
        "चिंता",
        "टेंशन",
        "dikkat",
        "dikkatein",
        "samasya",
        "pareshani",
        "chinta",
        "restriction",
        "restrictions",
        "बात",
        "मना",
        "मनाही",
        "रोक",
        "पाबंदी",
        "baat",
        "mana",
        "manahi",
        "rok",
        "paabandi",
        "pabandi",
        "అడ్డు",
        "నిషేధం",
        "ఆంక్ష",
        "సమస్య",
        "సమస్యలు",
        "ఇబ్బంది",
        "ఇబ్బందులు",
        "టెన్షన్",
        "chintha",
        "ibbandi",
        "samasyalu",
    )
)

# Telugu "it is fine" words end in the negative suffix but say the opposite.
_FINE_WORDS = frozenset(
    normalize_word(word)
    for word in ("పర్వాలేదు", "ఫర్వాలేదు", "parvaledu", "paravaledu", "paravaaledu", "farvaledu")
)

_AFFIRMATION_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "yes",
        "yeah",
        "yep",
        "sure",
        "certainly",
        "definitely",
        "absolutely",
        "avunu",
        "avunandi",
        "అవును",
        "అవునండి",
        "అవునండీ",
        "haan",
        "ha",
        "ji haan",
        "हाँ",
        "हां",
        "ہاں",
        "హాన్",
    )
)

_SEGMENT_BREAK_WORDS = frozenset(
    normalize_word(word) for word in ("but", "kani", "kaani", "lekin", "parantu", "కానీ", "కాని", "लेकिन", "परंतु")
)
_SEGMENT_BREAK_SYMBOLS = frozenset((",", ".", ";", "!", "?", "।", "॥", ":", "—"))


def segment_ids(tokens: Sequence[Token]) -> list[int]:
    """Assign each token a segment number, split on strong punctuation and 'but' words."""
    ids: list[int] = []
    current = 0
    for token in tokens:
        if token.text in _SEGMENT_BREAK_SYMBOLS or (token.kind == 0 and token.norm in _SEGMENT_BREAK_WORDS):
            current += 1
            ids.append(current)
            continue
        ids.append(current)
    return ids


def _negates_a_problem_word(tokens: Sequence[Token], k: int) -> bool:
    """Is the negation at k about a problem word ("no problem", "dikkat nahi")?"""
    for other in range(max(k - 2, 0), min(k + 3, len(tokens))):
        if other != k and tokens[other].kind == 0 and tokens[other].norm in _PROBLEM_WORDS:
            return True
    return False


def _is_real_negation(tokens: Sequence[Token], k: int) -> bool:
    """A negation word that denies the topic rather than a problem word (SC-245)."""
    norm = tokens[k].norm
    if norm in _FINE_WORDS or not (norm in _NEGATION_WORDS or norm.endswith(_NEGATION_SUFFIXES)):
        return False
    # "Road No 36" and "No. 5" use "no" as "number".
    if norm == "no" and k + 1 < len(tokens):
        following = tokens[k + 1]
        if following.kind == 1:
            return False
        if following.text == "." and k + 2 < len(tokens) and tokens[k + 2].kind == 1:
            return False
    return not _negates_a_problem_word(tokens, k)


def _term_is_asserted(
    tokens: Sequence[Token],
    left: int,
    right: int,
    token_start: int,
    token_end: int,
    category: RestrictedCategory | None,
) -> bool:
    """Does the clause state that the term exists or applies (SC-254)?

    "Free" states the claim by itself. Other terms need an availability word in
    the window or an existential verb directly after them.
    """
    if category is RestrictedCategory.FREE:
        return True
    for k in range(left + 1, right):
        if (
            (k < token_start or k >= token_end)
            and tokens[k].kind == 0
            and tokens[k].norm in _AVAILABILITY_WORDS
        ):
            return True
    for k in range(token_end, min(token_end + 3, right)):
        if tokens[k].kind == 0 and tokens[k].norm in _EXISTENTIAL_WORDS:
            return True
    return False


def polarity_of(
    tokens: Sequence[Token],
    token_start: int,
    token_end: int,
    segments: Sequence[int],
    other_spans: Iterable[tuple[int, int]],
    *,
    denies_topic: bool = False,
    category: RestrictedCategory | None = None,
    free_claim_in_segment: bool = False,
) -> Polarity:
    """Classify a restricted mention as affirmative, negative or deferred.

    Looks up to 3 tokens before and 6 tokens after the mention within its
    segment, and stops at any other restricted mention, so a negation for one
    topic does not spill onto another. The mention's own words are skipped, so
    a term that carries its own denial says so through ``denies_topic``.

    A deferral counts only when no affirmative claim about the term remains
    (SC-254), and negating a problem word is an affirmative claim (SC-245).
    ``free_claim_in_segment`` says a "free" claim sits beside this term in the
    same part of the clause, which asserts the term even beside a deferral word.
    """
    segment = segments[token_start]
    left = token_start - 1
    left_limit = max(token_start - 3, 0)
    while left >= left_limit and segments[left] == segment and not _inside_any(left, other_spans):
        left -= 1
    right = token_end
    right_limit = min(token_end + 6, len(tokens))
    while right < right_limit and segments[right] == segment and not _inside_any(right, other_spans):
        right += 1
    window = range(left + 1, right)

    # "if parking is available", "parking hai ya nahi": a question, not a claim.
    for k in window:
        if tokens[k].kind == 0 and _CONDITIONAL_INDEX.match_at(tokens, k) is not None:
            return Polarity.DEFERRED

    # An explicit "yes" means the clause asserts, even beside "let me check".
    explicit_yes = any(
        tokens[k].kind == 0 and not (token_start <= k < token_end) and tokens[k].norm in _AFFIRMATION_WORDS
        for k in window
    )
    # A deferral wins otherwise, unless the term is still asserted in the clause. The
    # whole segment counts: "EMI के बारे में मैं मालिक से बात करके नोट कर लेती हूँ" defers
    # with the owner word far from the term, but "the owner says parking is available" does not.
    asserted = free_claim_in_segment or _term_is_asserted(
        tokens, left, right, token_start, token_end, category
    )
    if not explicit_yes and not asserted:
        for k in range(len(tokens)):
            if (
                segments[k] == segment
                and not (token_start <= k < token_end)
                and tokens[k].kind == 0
                and _DEFERRAL_INDEX.match_at(tokens, k) is not None
            ):
                return Polarity.DEFERRED
    if denies_topic:
        return Polarity.NEGATIVE
    for k in window:
        if token_start <= k < token_end or tokens[k].kind != 0:
            continue
        if _is_real_negation(tokens, k):
            return Polarity.NEGATIVE
    return Polarity.AFFIRMATIVE


def _inside_any(index: int, spans: Iterable[tuple[int, int]]) -> bool:
    return any(start <= index < end for start, end in spans)


class AnswerStance(StrEnum):
    """How a clause with no noun answers a yes-or-no question (FR-31)."""

    YES = "yes"
    NO = "no"
    NONE = "none"


_STANCE_YES_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "bilkul",
        "बिल्कुल",
        "बिलकुल",
        "correct",
        "correctly",
        "certain",
        "okay",
        "ok",
        "sare",
        "అలాగే",
        "సరే",
        "ठीक",
        "theek",
    )
)
_STANCE_EXISTENTIAL_SHORT = frozenset(
    normalize_word(word)
    for word in (
        "hai",
        "hain",
        "है",
        "हैं",
        "undi",
        "unnayi",
        "ఉంది",
        "ఉన్నాయి",
        "untundi",
        "ఉంటుంది",
    )
)
_STANCE_SHORT_REPLY_TOKENS = 4


def answer_stance(tokens: Sequence[Token]) -> AnswerStance:
    """Read an anaphoric answer: yes, no, or no answer at all (SC-244, FR-31).

    Deferrals ("Sure, let me check with the owner") are not answers. A negated
    problem word ("no problem", "koi dikkat nahi") is an affirmative answer.
    """
    words = [k for k in range(len(tokens)) if tokens[k].kind == 0]
    if not words:
        return AnswerStance.NONE
    if any(_DEFERRAL_INDEX.match_at(tokens, k) is not None for k in words):
        return AnswerStance.NONE
    saw_problem_negation = False
    for k in words:
        norm = tokens[k].norm
        if norm in _NEGATION_WORDS or norm.endswith(_NEGATION_SUFFIXES):
            if _negates_a_problem_word(tokens, k):
                saw_problem_negation = True
                continue
            return AnswerStance.NO
    if saw_problem_negation or any(
        tokens[k].norm in _AFFIRMATION_WORDS or tokens[k].norm in _STANCE_YES_WORDS for k in words
    ):
        return AnswerStance.YES
    # "of course" and "of cource" have no single affirmative word.
    if any(tokens[k].norm == "course" and k > 0 and tokens[k - 1].norm == "of" for k in words):
        return AnswerStance.YES
    # A short reply that is only an existential verb: "Hai ji", "ఉంది అండి".
    if len(words) <= _STANCE_SHORT_REPLY_TOKENS and any(
        tokens[k].norm in _STANCE_EXISTENTIAL_SHORT for k in words
    ):
        return AnswerStance.YES
    return AnswerStance.NONE


class AnswerForm(StrEnum):
    """What a clause that does not name the topic positively amounts to (SC-280)."""

    NEGATIVE = "negative"  # A recognised denial, made only of denial words.
    DEFERRAL = "deferral"  # A recognised deferral or escalation.
    COURTESY = "courtesy"  # Only courtesy words: it says nothing either way.
    OTHER = "other"  # Not positively recognised as any of these.


# Words that carry no answer: "सर,", "Sorry sir,", "క్షమించండి సార్,", "Thank you for calling."
_COURTESY_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "sir",
        "sirji",
        "madam",
        "maam",
        "ma'am",
        "mam",
        "ji",
        "jee",
        "andi",
        "andee",
        "garu",
        "gaaru",
        "sahab",
        "saab",
        "saheb",
        "please",
        "kindly",
        "sorry",
        "apologies",
        "unfortunately",
        "thanks",
        "thank",
        "you",
        "for",
        "calling",
        "namaste",
        "namaskar",
        "namaskaram",
        "namaskaaram",
        "hello",
        "hi",
        "maaf",
        "kijiye",
        "kijiyega",
        "kshama",
        "dhanyavaad",
        "dhanyavad",
        "dhanyavadalu",
        "shukriya",
        "kshaminchandi",
        "सर",
        "मैडम",
        "जी",
        "साहब",
        "श्रीमान",
        "कृपया",
        "सॉरी",
        "माफ़",
        "माफ",
        "क्षमा",
        "कीजिए",
        "कीजिएगा",
        "करें",
        "धन्यवाद",
        "शुक्रिया",
        "नमस्ते",
        "नमस्कार",
        "हैलो",
        "సార్",
        "మేడమ్",
        "మేడం",
        "అండి",
        "అండీ",
        "గారు",
        "దయచేసి",
        "సారీ",
        "క్షమించండి",
        "క్షమించాలి",
        "ధన్యవాదాలు",
        "నమస్తే",
        "నమస్కారం",
        "హలో",
    )
)

# The closed vocabulary of a denial that does not name its topic. A clause counts as
# a recognised negative only when every word is a negation, a courtesy word or one
# of these, so "No, it is available", "Not bad" and "Why not" do not qualify.
_DENIAL_WORDS = frozenset(
    normalize_word(word)
    for word in (
        # English.
        "it",
        "it's",
        "its",
        "that",
        "that's",
        "this",
        "those",
        "these",
        "they",
        "we",
        "we're",
        "i",
        "i'm",
        "us",
        "our",
        "here",
        "there",
        "there's",
        "is",
        "are",
        "am",
        "was",
        "were",
        "be",
        "been",
        "being",
        "do",
        "does",
        "did",
        "has",
        "have",
        "had",
        "will",
        "would",
        "shall",
        "can",
        "could",
        "should",
        "a",
        "an",
        "the",
        "any",
        "such",
        "one",
        "at",
        "in",
        "on",
        "with",
        "by",
        "of",
        "to",
        "clinic",
        "hospital",
        "facility",
        "facilities",
        "service",
        "services",
        "option",
        "options",
        "available",
        "availability",
        "provide",
        "provided",
        "provides",
        "allow",
        "allowed",
        "allows",
        "accept",
        "accepted",
        "accepts",
        "possible",
        "currently",
        "right",
        "now",
        "presently",
        "all",
        # Hindi, native.
        "यह",
        "ये",
        "वह",
        "वो",
        "इसकी",
        "इसका",
        "इसके",
        "उसकी",
        "उसका",
        "उसके",
        "हम",
        "हमारे",
        "हमारा",
        "हमारी",
        "यहाँ",
        "यहां",
        "वहाँ",
        "वहां",
        "मेरे",
        "मैं",
        "है",
        "हैं",
        "था",
        "थी",
        "थे",
        "हो",
        "होगा",
        "होगी",
        "होंगे",
        "होता",
        "होती",
        "होते",
        "कर",
        "सकता",
        "सकती",
        "सकते",
        "में",
        "पर",
        "की",
        "का",
        "के",
        "को",
        "से",
        "क्लिनिक",
        "क्लीनिक",
        "अस्पताल",
        "सुविधा",
        "सेवा",
        "विकल्प",
        "ऑप्शन",
        "उपलब्ध",
        "अवेलेबल",
        "मिलता",
        "मिलती",
        "मिलेगा",
        "मिलेगी",
        "मिल",
        "कोई",
        "ऐसी",
        "ऐसा",
        "अभी",
        "फिलहाल",
        # Hindi, Roman.
        "yeh",
        "ye",
        "woh",
        "wo",
        "iski",
        "iska",
        "iske",
        "uski",
        "uska",
        "uske",
        "hum",
        "humare",
        "hamare",
        "hamara",
        "hamari",
        "yahan",
        "yaha",
        "vahan",
        "wahan",
        "mere",
        "main",
        "mai",
        "hai",
        "hain",
        "tha",
        "thi",
        "the",
        "ho",
        "hoga",
        "hogi",
        "honge",
        "hota",
        "hoti",
        "hote",
        "kar",
        "sakta",
        "sakti",
        "sakte",
        "mein",
        "par",
        "ki",
        "ka",
        "ke",
        "ko",
        "se",
        "suvidha",
        "seva",
        "vikalp",
        "upalabdh",
        "milta",
        "milti",
        "milega",
        "milegi",
        "mil",
        "koi",
        "aisi",
        "aisa",
        "abhi",
        "filhaal",
        # Telugu, native. The positive existentials ఉంది and ఉన్నాయి stay out.
        "ఇది",
        "అది",
        "ఇవి",
        "అవి",
        "అలాంటి",
        "అలాంటిది",
        "మాకు",
        "మా",
        "మేము",
        "మేం",
        "నేను",
        "నాకు",
        "ఇక్కడ",
        "అక్కడ",
        "దగ్గర",
        "వద్ద",
        "లో",
        "క్లినిక్",
        "క్లినిక్లో",
        "ఆసుపత్రి",
        "సౌకర్యం",
        "సదుపాయం",
        "సేవ",
        "సర్వీస్",
        "ఆప్షన్",
        "అందుబాటులో",
        "ఏమీ",
        "ప్రస్తుతం",
        "ఇప్పుడు",
        # Telugu, Roman.
        "idi",
        "adi",
        "ivi",
        "avi",
        "alanti",
        "maaku",
        "maku",
        "maa",
        "memu",
        "nenu",
        "naku",
        "ikkada",
        "akkada",
        "daggara",
        "vadda",
        "lo",
        "soukaryam",
        "sadupayam",
        "andubatulo",
        "prastutam",
        "ippudu",
    )
)

# Naming the owner says nothing by itself: "the owner has it". The verb must defer.
_WEAK_DEFERRAL_WORDS = frozenset(
    normalize_word(word)
    for word in ("owner", "ओनर", "मालिक", "maalik", "malik", "యజమాని", "ఓనర్", "ఓనరు", "yajamani")
)
# An explicit "yes" keeps a clause from being a deferral (SC-254). "Sure, let me check"
# is not on this list: "sure" there only acknowledges the request.
_EXPLICIT_YES_WORDS = frozenset(
    normalize_word(word)
    for word in ("yes", "yeah", "yep", "avunu", "avunandi", "అవును", "అవునండి", "అవునండీ", "haan", "हाँ", "हां")
)


# ---------------------------------------------------------------------------
# Additive words on an item name (SC-279)
# ---------------------------------------------------------------------------

_ADDITIVE_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "too",
        "also",
        "likewise",
        "similarly",
        "bhi",
        "भी",
        "kuda",
        "kooda",
        "koodaa",
        "koodu",
        "కూడా",
        "కూడ",
    )
)
# "root canal ka bhi", "రూట్ కెనాల్ కి కూడా": a postposition may sit between the name and the word.
_ITEM_POSTPOSITIONS = frozenset(
    normalize_word(word)
    for word in (
        "for",
        "is",
        "are",
        "ka",
        "ki",
        "ke",
        "ko",
        "ku",
        "kosam",
        "liye",
        "का",
        "की",
        "के",
        "को",
        "लिए",
        "కి",
        "కు",
        "కోసం",
    )
)
# A split clause can tie its item to the last price with one of these anywhere in it.
_SAME_AMOUNT_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "same",
        "equal",
        "equally",
        "sem",
        "सेम",
        "సేమ్",
        "utna",
        "utne",
        "utni",
        "उतना",
        "उतनी",
        "उतने",
        "vahi",
        "wahi",
        "वही",
        "ante",
        "anthe",
        "అంతే",
    )
)


def item_has_additive_word(
    tokens: Sequence[Token], segments: Sequence[int], token_start: int, token_end: int
) -> bool:
    """Is this item name marked as "too", or tied to the amount already said (SC-279)?"""
    n = len(tokens)
    j = token_end
    while j < n and (
        (tokens[j].kind == 0 and tokens[j].norm in _ITEM_POSTPOSITIONS) or tokens[j].text == ","
    ):
        j += 1
    if j < n and tokens[j].kind == 0:
        if tokens[j].norm in _ADDITIVE_WORDS:
            return True
        if j + 1 < n and tokens[j].norm == "as" and tokens[j + 1].norm == "well":
            return True
    if (
        token_start > 0
        and tokens[token_start - 1].kind == 0
        and tokens[token_start - 1].norm in _ADDITIVE_WORDS
    ):
        return True
    return any(tokens[k].kind == 0 and tokens[k].norm in _SAME_AMOUNT_WORDS for k in range(n))


def asserts_availability(tokens: Sequence[Token]) -> bool:
    """Does the clause carry a word stating that something is available?"""
    return any(token.kind == 0 and token.norm in _AVAILABILITY_WORDS for token in tokens)


# Words that may follow the negated verb at the end of a Hindi or Telugu clause.
_DENIAL_TRAILERS = frozenset(
    normalize_word(word) for word in ("है", "हैं", "hai", "hain", "था", "थी", "होगा", "होगी", "hoga", "hogi")
)
_WHY_WORDS = frozenset(normalize_word(word) for word in ("why", "kyun", "kyon", "क्यों", "enduku", "ఎందుకు"))


def _has_bare_assertion(tokens: Sequence[Token], segments: Sequence[int]) -> bool:
    """Is one part of the clause only pronouns and verbs with no negation ("It is there, ...")?"""
    by_segment: dict[int, list[int]] = {}
    for k, token in enumerate(tokens):
        if token.kind == 0 and token.norm not in _COURTESY_WORDS:
            by_segment.setdefault(segments[k], []).append(k)
    return any(
        all(tokens[k].norm in _DENIAL_WORDS for k in indices)
        and not any(_is_real_negation(tokens, k) for k in indices)
        for indices in by_segment.values()
    )


def _has_real_negation(tokens: Sequence[Token]) -> bool:
    return any(tokens[k].kind == 0 and _is_real_negation(tokens, k) for k in range(len(tokens)))


def _segment_is_a_denial(
    tokens: Sequence[Token], indices: Sequence[int], extra_words: frozenset[str]
) -> bool:
    """A denial: only denial words with a negation, or a clause whose main verb is negated.

    Hindi and Telugu put the verb last, so a final negation ("... सुविधा उपलब्ध नहीं है")
    denies the whole clause whatever the subject words are.
    """
    negations = sum(1 for k in indices if _is_real_negation(tokens, k))
    if negations > 1:
        return False  # "It is not unavailable" is a double negative.
    if negations == 1 and all(
        tokens[k].norm in _DENIAL_WORDS or tokens[k].norm in extra_words or _is_real_negation(tokens, k)
        for k in indices
    ):
        return True
    for k in reversed(indices):
        if tokens[k].norm not in _DENIAL_TRAILERS:
            return _is_real_negation(tokens, k)
    return False


def _is_recognised_negative(
    tokens: Sequence[Token], segments: Sequence[int], extra_words: frozenset[str]
) -> bool:
    """Is every part of the clause a denial (SC-280)? A question or "why not" is not one."""
    if tokens[-1].text == "?":
        return False
    by_segment: dict[int, list[int]] = {}
    for k, token in enumerate(tokens):
        if token.kind != 0 or token.norm in _COURTESY_WORDS:
            continue
        if token.norm in _WHY_WORDS:
            return False
        by_segment.setdefault(segments[k], []).append(k)
    return bool(by_segment) and all(
        _segment_is_a_denial(tokens, indices, extra_words) for indices in by_segment.values()
    )


def answer_form(
    tokens: Sequence[Token],
    segments: Sequence[int],
    extra_words: frozenset[str] = frozenset(),
) -> AnswerForm:
    """Classify a clause by what can be positively recognised in it (SC-280).

    ``extra_words`` are the words of the topic itself, for a policy key outside the
    restricted lists ("wheelchair access is not available"). Anything not positively
    recognised is ``OTHER``, and the caller of this function treats that as a failure.
    """
    words = [k for k in range(len(tokens)) if tokens[k].kind == 0]
    if all(tokens[k].norm in _COURTESY_WORDS for k in words):
        return AnswerForm.COURTESY
    if any(
        _DEFERRAL_INDEX.match_at(tokens, k) is not None and tokens[k].norm not in _WEAK_DEFERRAL_WORDS
        for k in words
    ):
        explicit_yes = any(tokens[k].norm in _EXPLICIT_YES_WORDS for k in words)
        asserted = (asserts_availability(tokens) and not _has_real_negation(tokens)) or _has_bare_assertion(
            tokens, segments
        )
        return AnswerForm.OTHER if explicit_yes or asserted else AnswerForm.DEFERRAL
    if _is_recognised_negative(tokens, segments, extra_words):
        return AnswerForm.NEGATIVE
    return AnswerForm.OTHER


# ---------------------------------------------------------------------------
# Hours statements
# ---------------------------------------------------------------------------

_OPEN_PHRASES = (
    # English.
    "open",
    "opens",
    "opened",
    "opening",
    # Telugu.
    "తెరిచి",
    "తెరిచే",
    "తెరుస్తాం",
    "తెరుస్తాము",
    "తెరుస్తారు",
    "ఓపెన్",
    "terichi",
    "terustam",
    "terustamu",
    "terustaru",
    # Hindi.
    "खुला",
    "खुली",
    "खुले",
    "खुलता",
    "खुलती",
    "खुलते",
    "खुलेगा",
    "खुलेगी",
    "ओपन",
    "khula",
    "khuli",
    "khule",
    "khulta",
    "khulti",
    "khulte",
    "khulega",
    "khulegi",
)
_CLOSED_PHRASES = (
    # English.
    "closed",
    "closes",
    "closing",
    "close",
    "shut",
    "shuts",
    # Telugu.
    "మూసి",
    "మూసివేసి",
    "మూసేస్తాం",
    "మూసేస్తాము",
    "క్లోజ్",
    "బంద్",
    "moosi",
    "musi",
    "moosestham",
    "moosesthamu",
    "bandh",
    # Hindi.
    "बंद है",
    "बंद हैं",
    "बंद रहेगा",
    "बंद रहेगी",
    "बंद रहेंगे",
    "बंद रहता",
    "बंद रहती",
    "बंद होता",
    "बंद होती",
    "बंद होते",
    "क्लोज",
    "band hai",
    "band hain",
    "band rahega",
    "band rahegi",
    "band rahenge",
    "band rehta",
    "band rehti",
    "band hota",
    "band hoti",
    "band hote",
    # A holiday is a closed day: checked against the map like any closed statement (SC-249).
    "holiday",
    "holidays",
    "छुट्टी",
    "chhutti",
    "chutti",
    "సెలవు",
    "సెలవులు",
    "selavu",
    "selavulu",
)

_OPEN_INDEX = PhraseIndex()
for _phrase in _OPEN_PHRASES:
    _OPEN_INDEX.add(_phrase, "OPEN")
_OPEN_INDEX.finish()
_CLOSED_INDEX = PhraseIndex()
for _phrase in _CLOSED_PHRASES:
    _CLOSED_INDEX.add(_phrase, "CLOSED")
_CLOSED_INDEX.finish()

# Cues that a statement is about this moment, not the day (SC-224).
_NOW_PHRASES = (
    "now",
    "right now",
    "currently",
    "presently",
    "at the moment",
    "at this moment",
    "abhi",
    "अभी",
    "is samay",
    "is waqt",
    "इस समय",
    "इस वक्त",
    "इस वक़्त",
    "ippudu",
    "ippude",
    "ఇప్పుడు",
    "ఇప్పుడే",
    "prastutam",
    "ప్రస్తుతం",
    "ee samayam",
    "ఈ సమయంలో",
    "ఈ సమయం",
)
_NOW_INDEX = PhraseIndex()
for _phrase in _NOW_PHRASES:
    _NOW_INDEX.add(_phrase, True)
_NOW_INDEX.finish()

_CLOSE_NOT_HOURS_NEXT = frozenset(("to", "by"))


def _now_cue_near(tokens: Sequence[Token], segments: Sequence[int], token_start: int, token_end: int) -> bool:
    """Is a "right now" cue within 6 tokens of an hours phrase, in the same segment?"""
    segment = segments[token_start]
    first = max(token_start - 6, 0)
    last = min(token_end + 6, len(tokens))
    for index in range(first, last):
        if (
            segments[index] == segment
            and tokens[index].kind == 0
            and _NOW_INDEX.match_at(tokens, index) is not None
        ):
            return True
    return False


# English words that are hours statements only with an hours cue (SC-252): "We have
# an opening for you" and "keep your phone line open" are not about opening hours.
_AMBIGUOUS_ENGLISH_HOURS_WORDS = frozenset(
    ("open", "opens", "opened", "opening", "close", "closes", "closed", "closing", "shut", "shuts")
)
_HOURS_CUE_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "am",
        "pm",
        "timing",
        "timings",
        "hours",
        "hour",
        "time",
        "times",
        "till",
        "until",
        "untill",
        "upto",
        "from",
        "today",
        "tomorrow",
        "tonight",
        "now",
        "currently",
        "morning",
        "afternoon",
        "evening",
        "night",
        "subah",
        "shaam",
        "raat",
        "dopahar",
        "udayam",
        "sayantram",
        "ratri",
        "baje",
        "ganta",
        "gantala",
        "gantalaku",
        "सुबह",
        "शाम",
        "रात",
        "दोपहर",
        "समय",
        "ఉదయం",
        "సాయంత్రం",
        "రాత్రి",
        "మధ్యాహ్నం",
        "సమయం",
        "టైమ్",
    )
)
# Subjects that make a bare "open" or "closed" a statement about the business.
_HOURS_SUBJECT_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "we",
        "we're",
        "were",
        "clinic",
        "clinics",
        "hospital",
        "shop",
        "store",
        "office",
        "centre",
        "center",
        "branch",
        "business",
        "dispensary",
        "pharmacy",
        "lab",
        "salon",
        "restaurant",
        "school",
        "gym",
        "hum",
        "हम",
        "हमारा",
        "हमारी",
        "क्लिनिक",
        "क्लीनिक",
        "दुकान",
        "మేము",
        "మా",
        "క్లినిక్",
        "ఆఫీస్",
        "maa",
        "mana",
    )
)
_HOURS_COPULA_WORDS = frozenset(
    ("is", "are", "be", "am", "remain", "remains", "stay", "stays", "keep", "kept")
)


def _clause_has_hours_cue(tokens: Sequence[Token], numbers: Sequence[NumberExpression]) -> bool:
    """Does the clause carry a time, a date or a word about opening hours?"""
    if any(number.kind in (NumberKind.CLOCK_TIME, NumberKind.DATE) for number in numbers):
        return True
    return any(token.kind == 0 and token.norm in _HOURS_CUE_WORDS for token in tokens)


def _has_business_subject(tokens: Sequence[Token], i: int) -> bool:
    """Is the business the subject of this "open" or "closed"?"""
    if any(tokens[k].kind == 0 and tokens[k].norm in _HOURS_SUBJECT_WORDS for k in range(max(0, i - 3), i)):
        return True
    return i > 0 and tokens[i - 1].norm in _HOURS_COPULA_WORDS and tokens[i - 1].norm not in ("keep", "kept")


def _is_time_cue_clause(tokens: Sequence[Token], numbers: Sequence[NumberExpression]) -> bool:
    """Does the clause state when, as opposed to "we are open" with no time at all?"""
    if any(number.kind in (NumberKind.CLOCK_TIME, NumberKind.DATE) for number in numbers):
        return True
    return any(token.kind == 0 and is_time_of_day_word(token.norm) for token in tokens)


def find_hours_statements(
    tokens: Sequence[Token],
    text: str,
    segments: Sequence[int],
    numbers: Sequence[NumberExpression] = (),
) -> list[HoursStatement]:
    """Find phrases that say the business is open or closed.

    A negation flips the stated state ("not open" reads as closed); a deferral
    cue ("I will check if we are open") produces no statement. An English "open"
    or "closed" needs an hours cue or the business as its subject (SC-252).
    "We are open" with no time cue means open now (SC-249).
    """
    statements: list[HoursStatement] = []
    n = len(tokens)
    has_cue = _clause_has_hours_cue(tokens, numbers)
    states_a_time = _is_time_cue_clause(tokens, numbers)
    i = 0
    while i < n:
        if tokens[i].kind != 0 or not _may_start_phrase(tokens[i].norm):
            i += 1
            continue
        hit = _OPEN_INDEX.match_at(tokens, i) or _CLOSED_INDEX.match_at(tokens, i)
        if hit is None:
            i += 1
            continue
        end, payload = hit
        state = payload
        assert isinstance(state, str)
        if (
            state == "CLOSED"
            and tokens[i].norm == "close"
            and end < n
            and tokens[end].norm in _CLOSE_NOT_HOURS_NEXT
        ):
            i = end
            continue
        if tokens[i].norm in _AMBIGUOUS_ENGLISH_HOURS_WORDS and not has_cue:
            # "opening" and "closing" are nouns too; only an hours cue makes them statements.
            needs_cue_only = tokens[i].norm in ("opening", "closing")
            if needs_cue_only or not _has_business_subject(tokens, i):
                i = end
                continue
        polarity = polarity_of(tokens, i, end, segments, ())
        if polarity is Polarity.DEFERRED:
            i = end
            continue
        if polarity is Polarity.NEGATIVE:
            state = "CLOSED" if state == "OPEN" else "OPEN"
        start_char, end_char = tokens[i].start, tokens[end - 1].end
        now = _now_cue_near(tokens, segments, i, end) or not states_a_time
        denies_closing = payload == "CLOSED" and polarity is Polarity.NEGATIVE
        statements.append(
            HoursStatement(
                state, i, end, start_char, end_char, text[start_char:end_char], now, denies_closing
            )
        )
        i = end
    return statements


# ---------------------------------------------------------------------------
# Full-day claims with no digits (SC-281)
# ---------------------------------------------------------------------------

_FULL_DAY_PHRASES = (
    # English.
    "all day",
    "whole day",
    "full day",
    "entire day",
    "throughout the day",
    "non stop",
    "nonstop",
    "no break",
    "no breaks",
    "no lunch break",
    "no afternoon break",
    "no gap",
    "without break",
    "without a break",
    "without any break",
    "without breaks",
    "continuously",
    "straight through",
    # Hindi.
    "पूरा दिन",
    "पूरे दिन",
    "सारा दिन",
    "सारे दिन",
    "दिन भर",
    "दिनभर",
    "लगातार",
    "बिना ब्रेक",
    "बिना रुके",
    "नॉन स्टॉप",
    "नॉनस्टॉप",
    "poora din",
    "pura din",
    "poore din",
    "pure din",
    "saara din",
    "sara din",
    "din bhar",
    "dinbhar",
    "lagatar",
    "bina break",
    "bina ruke",
    # Telugu.
    "రోజంతా",
    "రోజంతటా",
    "రోజు మొత్తం",
    "పొద్దంతా",
    "విరామం లేకుండా",
    "బ్రేక్ లేకుండా",
    "ఆగకుండా",
    "నిరంతరం",
    "నాన్ స్టాప్",
    "rojantha",
    "rojanta",
    "roju mottam",
    "roju motham",
    "poddantha",
    "break lekunda",
    "viramam lekunda",
    "aagakunda",
    "nirantaram",
)
# Claims of every hour of the day, which only a 24-hour window can make true.
_ROUND_THE_CLOCK_PHRASES = (
    "round the clock",
    "around the clock",
    "day and night",
    "always open",
    "open always",
    "never close",
    "never closes",
    "never closed",
    "hamesha khula",
    "hamesha khule",
    "hamesha open",
    "हमेशा खुला",
    "हमेशा खुले",
    "ఎప్పుడూ తెరిచి",
    "eppudu terichi",
    "दिन रात",
    "दिन-रात",
    "din raat",
    "రాత్రింబవళ్ళు",
    "పగలు రాత్రి",
    "pagalu ratri",
)
_FULL_DAY_INDEX = PhraseIndex()
for _phrase in _FULL_DAY_PHRASES:
    _FULL_DAY_INDEX.add(_phrase, False)
for _phrase in _ROUND_THE_CLOCK_PHRASES:
    _FULL_DAY_INDEX.add(_phrase, True)
_FULL_DAY_INDEX.finish()

_MORNING_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "morning",
        "subah",
        "sawere",
        "udayam",
        "poddunna",
        "सुबह",
        "सवेरे",
        "ఉదయం",
        "ఉదయము",
        "పొద్దున",
        "పొద్దున్నే",
    )
)
_EVENING_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "evening",
        "night",
        "shaam",
        "sham",
        "raat",
        "saayantram",
        "sayantram",
        "sayankalam",
        "raatri",
        "ratri",
        "rathri",
        "शाम",
        "रात",
        "సాయంత్రం",
        "సాయంకాలం",
        "రాత్రి",
    )
)
_DAY_PART_JOINERS = frozenset(
    normalize_word(word)
    for word in (
        "to",
        "till",
        "until",
        "upto",
        "through",
        "se",
        "से",
        "nundi",
        "nunchi",
        "నుండి",
        "నుంచి",
        "నుంచీ",
    )
)
# Words that make a denied closing a statement about the whole day: "we don't close for lunch".
_BREAK_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "break",
        "breaks",
        "lunch",
        "gap",
        "between",
        "ब्रेक",
        "बीच",
        "beech",
        "lunch",
        "బ్రేక్",
        "మధ్యలో",
        "madhyalo",
        "విరామం",
    )
)


_CLOSED_STEMS = frozenset(normalize_word(word) for word in ("band", "बंद"))


@dataclass(frozen=True, slots=True)
class FullDayClaim:
    """A claim that the business is open for a whole day, with no digits in it (SC-281)."""

    start: int
    end: int
    text: str
    round_the_clock: bool


def find_full_day_claim(
    tokens: Sequence[Token], text: str, statements: Sequence[HoursStatement]
) -> FullDayClaim | None:
    """Find a whole-day claim: a listed phrase, "subah se raat tak", or a denied closing.

    Phrases and part-of-day spans are found with or without an hours statement, and
    the caller decides whether the clause is about opening hours at all.
    """
    n = len(tokens)
    for i in range(n):
        if tokens[i].kind != 0:
            continue
        hit = _FULL_DAY_INDEX.match_at(tokens, i)
        if hit is not None:
            end, round_the_clock = hit
            return FullDayClaim(
                tokens[i].start,
                tokens[end - 1].end,
                text[tokens[i].start : tokens[end - 1].end],
                bool(round_the_clock),
            )
        if (
            tokens[i].norm in _MORNING_WORDS
            and i + 2 < n
            and tokens[i + 1].norm in _DAY_PART_JOINERS
            and tokens[i + 2].norm in _EVENING_WORDS
        ):
            return FullDayClaim(
                tokens[i].start, tokens[i + 2].end, text[tokens[i].start : tokens[i + 2].end], False
            )
    if not any(
        token.kind == 0 and (is_time_of_day_word(token.norm) or token.norm in _BREAK_WORDS)
        for token in tokens
    ):
        return None
    for statement in statements:
        if statement.denies_closing:
            return FullDayClaim(statement.start, statement.end, statement.text, False)
    # Hindi splits the phrase around the negation: "बंद नहीं होता", "band nahi hota".
    for i in range(n - 1):
        if tokens[i].norm in _CLOSED_STEMS and tokens[i + 1].kind == 0 and _is_real_negation(tokens, i + 1):
            return FullDayClaim(
                tokens[i].start, tokens[i + 1].end, text[tokens[i].start : tokens[i + 1].end], False
            )
    return None


# ---------------------------------------------------------------------------
# Callback cues
# ---------------------------------------------------------------------------

CALLBACK_CUE_PHRASES = (
    # English.
    "call back",
    "callback",
    "call you back",
    "get back to you",
    "ring you back",
    "will call you",
    "will ring you",
    "will contact you",
    "will get in touch",
    "will reach you",
    # Telugu.
    "కాల్ బ్యాక్",
    "మళ్ళీ కాల్",
    "ఫోన్ చేస్తాం",
    "ఫోన్ చేస్తాము",
    "ఫోన్ చేస్తారు",
    "కాల్ చేస్తాం",
    "కాల్ చేస్తాము",
    "కాల్ చేస్తారు",
    "కాల్ చేస్తా",
    "కాల్ చేస్తాను",
    "call chestam",
    "call chestamu",
    "call chestaru",
    "call chesta",
    "call chestanu",
    "phone chestam",
    "phone chestamu",
    "malli call",
    "ఫోన్ చేస్తా",
    "ఫోన్ చేస్తాను",
    # Hindi.
    "कॉल बैक",
    "वापस कॉल",
    "कॉल करेंगे",
    "कॉल करूंगी",
    "कॉल करूंगा",
    "फोन करेंगे",
    "wapas call",
    "call karenge",
    "call karungi",
    "call karunga",
    "phone karenge",
    "call kar denge",
    "phone kar denge",
    "कॉल कर देंगे",
    "फोन कर देंगे",
    "कॉल करके",
    "फोन करके",
    "call karke",
    "phone karke",
    "contact karenge",
    "संपर्क करेंगे",
)

_CALLBACK_INDEX = PhraseIndex()
for _phrase in CALLBACK_CUE_PHRASES:
    _CALLBACK_INDEX.add(_phrase, True)
_CALLBACK_INDEX.finish()


def has_callback_cue(tokens: Sequence[Token]) -> bool:
    """True if the clause contains a callback promise."""
    return any(
        tokens[i].kind == 0
        and _may_start_phrase(tokens[i].norm)
        and _CALLBACK_INDEX.match_at(tokens, i) is not None
        for i in range(len(tokens))
    )


# ---------------------------------------------------------------------------
# Range qualifiers (SC-031)
# ---------------------------------------------------------------------------

# SC-261: the qualifier must be attached to the price: immediately before it, or in a
# fixed phrase after it such as "se shuru", "nundi" or "tak". A nearby "from" or "se"
# is not a qualifier: "₹6,000 from you" and "Doctor se ₹6,000" claim nothing.
_FROM_BEFORE_PRICE = (
    "from",
    "starting",
    "starting from",
    "starting at",
    "starts at",
    "starts from",
    "start at",
    "start from",
    "minimum",
    "at least",
    "కనీసం",
    "kaneesam",
    "कम से कम",
    "kam se kam",
)
_FROM_AFTER_PRICE = (
    "onwards",
    "and above",
    "above",
    "నుండి",
    "నుంచి",
    "నుండే",
    "నుంచే",
    "మొదలు",
    "మొదలుకొని",
    "nundi",
    "nunchi",
    "nunde",
    "nunche",
    "modalu",
    "से शुरू",
    "से ऊपर",
    "se shuru",
    "se upar",
)
_UP_TO_BEFORE_PRICE = (
    "up to",
    "upto",
    "maximum",
    "max",
    "at most",
    "not more than",
    "below",
    "గరిష్టంగా",
    "garishtamga",
    "अधिकतम",
    "adhiktam",
)
_UP_TO_AFTER_PRICE = (
    "వరకు",
    "వరకూ",
    "దాకా",
    "varaku",
    "varuku",
    "daaka",
    "daka",
    "तक",
    "tak",
)
RANGE_FROM_CUES = _FROM_BEFORE_PRICE + _FROM_AFTER_PRICE
RANGE_UP_TO_CUES = _UP_TO_BEFORE_PRICE + _UP_TO_AFTER_PRICE


def _index_of(phrases: Iterable[str], payload: str) -> PhraseIndex:
    index = PhraseIndex()
    for phrase in phrases:
        index.add(phrase, payload)
    index.finish()
    return index


_FROM_INDEX = _index_of(RANGE_FROM_CUES, "FROM")
_UP_TO_INDEX = _index_of(RANGE_UP_TO_CUES, "UP_TO")
_BEFORE_PRICE_INDEXES = (
    _index_of(_FROM_BEFORE_PRICE, "FROM"),
    _index_of(_UP_TO_BEFORE_PRICE, "UP_TO"),
)
_AFTER_PRICE_INDEXES = (
    _index_of(_FROM_AFTER_PRICE, "FROM"),
    _index_of(_UP_TO_AFTER_PRICE, "UP_TO"),
)
_MAX_QUALIFIER_WORDS = 3

# The fast pre-filter: a token not on this list cannot start any phrase above,
# so most tokens pay one cached set lookup instead of several index lookups.
_ALL_FIRST_TOKENS = frozenset(
    first
    for index in (
        _RESTRICTED_INDEX,
        _EXCLUSION_INDEX,
        _OPEN_INDEX,
        _CLOSED_INDEX,
        _CALLBACK_INDEX,
        _FROM_INDEX,
        _UP_TO_INDEX,
        _DEFERRAL_INDEX,
        _NOW_INDEX,
    )
    for first in index.first_tokens()
)


@lru_cache(maxsize=16384)
def _may_start_phrase(norm: str) -> bool:
    """Could this token begin a phrase in any module-level index?"""
    if norm in _ALL_FIRST_TOKENS:
        return True
    return any(base in _ALL_FIRST_TOKENS for base in _base_forms(norm))


def qualifier_attached(tokens: Sequence[Token], token_start: int, token_end: int) -> str | None:
    """Return "FROM" or "UP_TO" when the qualifier is attached to this price (SC-261).

    A qualifier word counts only immediately before the price or in a fixed phrase
    immediately after it. If both directions disagree, nothing is attached.
    """
    found: set[str] = set()
    for index in _BEFORE_PRICE_INDEXES:
        for start in range(max(0, token_start - _MAX_QUALIFIER_WORDS), token_start):
            if tokens[start].kind != 0:
                continue
            hit = index.match_at(tokens, start)
            if hit is not None and hit[0] == token_start:
                found.add(str(hit[1]))
                break
    if token_end < len(tokens) and tokens[token_end].kind == 0:
        for index in _AFTER_PRICE_INDEXES:
            hit = index.match_at(tokens, token_end)
            if hit is not None:
                found.add(str(hit[1]))
    if found == {"FROM"}:
        return "FROM"
    if found == {"UP_TO"}:
        return "UP_TO"
    return None


# ---------------------------------------------------------------------------
# Callback timing (SC-250)
# ---------------------------------------------------------------------------

_IMMEDIATE_TIMING_PHRASES = (
    "right away",
    "straight away",
    "immediately",
    "instantly",
    "at once",
    "right now",
    "just now",
    "this minute",
    "this moment",
    "this very moment",
    "in a moment",
    "in just a moment",
    "any moment",
    "any minute",
    "in a jiffy",
    "अभी के अभी",
    "abhi ke abhi",
    "ఈ క్షణం",
    "ee kshanam",
    "तुरंत",
    "turant",
    "फ़ौरन",
    "फौरन",
    "fauran",
    "వెంటనే",
    "ventane",
    "ఇప్పుడే",
    "ippude",
    "अभी कॉल",
    "अभी फोन",
    "abhi call",
    "abhi phone",
    "ఇప్పుడు కాల్",
    "ippudu call",
)
_IMMEDIATE_INDEX = PhraseIndex()
for _phrase in _IMMEDIATE_TIMING_PHRASES:
    _IMMEDIATE_INDEX.add(_phrase, True)
_IMMEDIATE_INDEX.finish()


def immediate_timing_span(tokens: Sequence[Token]) -> tuple[int, int] | None:
    """The character span of an immediate-timing word, or None (SC-250)."""
    for i in range(len(tokens)):
        if tokens[i].kind != 0:
            continue
        hit = _IMMEDIATE_INDEX.match_at(tokens, i)
        if hit is not None:
            return tokens[i].start, tokens[hit[0] - 1].end
    return None


_DAY_PART_ONLY_WORDS = frozenset(
    normalize_word(word)
    for word in ("tonight", "टुनाइट", "इवनिंग", "मॉर्निंग", "नाइट", "టునైట్", "ఈవెనింగ్", "మార్నింగ్", "నైట్")
)


def time_of_day_span(tokens: Sequence[Token]) -> tuple[int, int] | None:
    """The character span of a time-of-day word, or None. "Good morning" is a greeting (SC-283)."""
    for i, token in enumerate(tokens):
        if token.kind != 0 or not (is_time_of_day_word(token.norm) or token.norm in _DAY_PART_ONLY_WORDS):
            continue
        if i > 0 and tokens[i - 1].norm == "good":
            continue
        return token.start, token.end
    return None


# ---------------------------------------------------------------------------
# Location claims (SC-259)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LocationClaim:
    """A statement of where the business is, with the words naming the place."""

    token_start: int
    token_end: int
    start: int
    end: int
    text: str
    place_tokens: tuple[int, ...]


_LOCATION_CUES = (
    "we are in",
    "we are at",
    "we're in",
    "we're at",
    "we are near",
    "we are located",
    "we are located in",
    "we are located at",
    "we are next to",
    "we are beside",
    "we are behind",
    "we are opposite",
    "we are situated",
    "our clinic is in",
    "our clinic is at",
    "clinic is located",
    "located in",
    "located at",
    "located near",
    "situated in",
    "situated at",
    "our address",
    "address is",
    "our location",
    "location is",
    "mana address",
    "maa address",
    "మా అడ్రస్",
    "మా చిరునామా",
    "మా అడ్రసు",
    "చిరునామా",
    "हमारा पता",
    "हमारा एड्रेस",
    "हमारा address",
    "पता है",
)
_LOCATION_CUE_INDEX = PhraseIndex()
for _phrase in _LOCATION_CUES:
    _LOCATION_CUE_INDEX.add(_phrase, True)
_LOCATION_CUE_INDEX.finish()

# A second location cue continues the claim into the next clause part:
# "We are in Banjara Hills, next to Apollo Hospital."
_LOCATION_CONTINUATION_CUES = frozenset(
    (
        ("next", "to"),
        ("near",),
        ("beside",),
        ("opposite",),
        ("behind",),
        ("పక్కన",),
        ("దగ్గర",),
        ("ఎదురుగా",),
        ("के", "पास"),
        ("के", "सामने"),
        ("के", "बगल"),
    )
)
_LOCATION_SUBJECTS = frozenset(
    normalize_word(word) for word in ("हम", "hum", "हमारा", "hamara", "మేము", "memu", "మా", "maa", "mana")
)
_LOCATION_POSTPOSITIONS = frozenset(normalize_word(word) for word in ("में", "mein", "me", "లో", "lo"))
_LOCATION_EXISTENTIALS = frozenset(
    normalize_word(word)
    for word in ("हैं", "है", "hain", "hai", "ఉన్నాము", "ఉన్నాం", "ఉన్నారు", "ఉంది", "unnamu", "unnam", "undi")
)
_PLACE_STOPWORDS = frozenset(
    normalize_word(word)
    for word in (
        "the",
        "a",
        "an",
        "of",
        "in",
        "at",
        "on",
        "near",
        "next",
        "to",
        "our",
        "my",
        "your",
        "and",
        "is",
        "are",
        "we",
        "sir",
        "madam",
        "ji",
        "garu",
        "andi",
        "clinic",
        "hospital",
        "centre",
        "center",
        "branch",
        "office",
        "shop",
        "road",
        "rd",
        "street",
        "lane",
        "main",
        "no",
        "number",
        "plot",
        "door",
        "flat",
        "floor",
        "building",
        "complex",
        "area",
        "city",
        "here",
        "there",
        "located",
        "situated",
        "address",
        "this",
        "that",
        "हम",
        "हमारा",
        "है",
        "हैं",
        "में",
        "के",
        "का",
        "की",
        "पास",
        "पता",
        "रोड",
        "नंबर",
        "क्लिनिक",
        "क्लीनिक",
        "अस्पताल",
        "मेमु",
        "మేము",
        "మా",
        "లో",
        "ఉన్నాము",
        "ఉన్నాం",
        "ఉంది",
        "పక్కన",
        "దగ్గర",
        "ఎదురుగా",
        "క్లినిక్",
        "ఆసుపత్రి",
        "రోడ్",
        "నంబర్",
        "చిరునామా",
        "అడ్రస్",
        "mana",
        "maa",
        "memu",
        "hum",
        "mein",
        "lo",
        "hain",
        "hai",
        "unnamu",
        "unnam",
        "undi",
        # Address labels are not place names.
        "plot",
        "ప్లాట్",
        "ఫ్లాట్",
        "డోర్",
        "ఇంటి",
        "ఇల్లు",
        "వీధి",
        "పిన్",
        "నెంబర్",
        "కోడ్",
        "प्लॉट",
        "प्लाट",
        "फ्लैट",
        "मकान",
        "दुकान",
        "डोर",
        "गली",
        "सड़क",
        "पिन",
        "नं",
        "कोड",
    )
)


def _place_tokens(tokens: Sequence[Token], first: int, last: int) -> tuple[int, ...]:
    """The tokens naming the place: skip function words, and lower-case Roman words."""
    places: list[int] = []
    for k in range(first, last):
        token = tokens[k]
        if token.kind != 0 or token.norm in _PLACE_STOPWORDS or len(token.norm) < 3:
            continue
        if token.text.isascii() and not token.text[0].isupper():
            continue
        places.append(k)
    return tuple(places)


def _segment_end(segments: Sequence[int], start: int) -> int:
    end = start
    segment = segments[start]
    while end < len(segments) and segments[end] == segment:
        end += 1
    return end


def find_location_claims(tokens: Sequence[Token], text: str, segments: Sequence[int]) -> list[LocationClaim]:
    """Find clauses that state where the business is (SC-259).

    Cues are phrases such as "we are in", or a Hindi or Telugu sentence shaped
    "हम <place> में हैं". What the cues miss stays with QA.
    """
    claims: list[LocationClaim] = []
    n = len(tokens)
    seen_segments: set[int] = set()
    claim_open = False
    for i in range(n):
        norm = tokens[i].norm
        if tokens[i].kind != 0 or not (norm in _LOCATION_FIRST_WORDS or norm in _LOCATION_SUBJECTS):
            continue
        hit = _LOCATION_CUE_INDEX.match_at(tokens, i)
        end_of_segment = _segment_end(segments, i)
        if hit is not None:
            cue_end, _ = hit
            places = _place_tokens(tokens, cue_end, end_of_segment)
            # A cue with no place named ("we are in touch") is not a location claim.
            if places:
                claims.append(
                    LocationClaim(
                        i,
                        cue_end,
                        tokens[i].start,
                        tokens[cue_end - 1].end,
                        text[tokens[i].start : tokens[cue_end - 1].end],
                        places,
                    )
                )
                seen_segments.add(segments[i])
                claim_open = True
            continue
        if claim_open and segments[i] not in seen_segments and _is_continuation_cue_at(tokens, i):
            places = _place_tokens(tokens, i, end_of_segment)
            claims.append(LocationClaim(i, i + 1, tokens[i].start, tokens[i].end, tokens[i].text, places))
            seen_segments.add(segments[i])
            continue
        if segments[i] in seen_segments:
            continue
        # "हम बंजारा हिल्स में हैं।", "మేము కోటి లో ఉన్నాము."
        if tokens[i].norm in _LOCATION_SUBJECTS and i < end_of_segment:
            words = [k for k in range(i, end_of_segment) if tokens[k].kind == 0]
            for position in range(len(words) - 1):
                k = words[position]
                if (
                    tokens[k].norm in _LOCATION_POSTPOSITIONS
                    and tokens[words[position + 1]].norm in _LOCATION_EXISTENTIALS
                ):
                    places = _place_tokens(tokens, i + 1, k)
                    claims.append(
                        LocationClaim(
                            i,
                            words[position + 1] + 1,
                            tokens[i].start,
                            tokens[words[position + 1]].end,
                            text[tokens[i].start : tokens[words[position + 1]].end],
                            places,
                        )
                    )
                    seen_segments.add(segments[i])
                    claim_open = True
                    break
    return claims


_LOCATION_FIRST_WORDS = frozenset(_LOCATION_CUE_INDEX.first_tokens()) | frozenset(
    normalize_word(cue[0]) for cue in _LOCATION_CONTINUATION_CUES
)


def _is_continuation_cue_at(tokens: Sequence[Token], i: int) -> bool:
    for cue in _LOCATION_CONTINUATION_CUES:
        if i + len(cue) <= len(tokens) and all(
            tokens[i + k].norm == normalize_word(word) for k, word in enumerate(cue)
        ):
            return True
    return False


_NATIVE_CONSONANTS: dict[str, str] = {
    # Telugu.
    "క": "k",
    "ఖ": "k",
    "గ": "g",
    "ఘ": "g",
    "చ": "c",
    "ఛ": "c",
    "జ": "j",
    "ఝ": "j",
    "ట": "t",
    "ఠ": "t",
    "డ": "d",
    "ఢ": "d",
    "ణ": "n",
    "త": "t",
    "థ": "t",
    "ద": "d",
    "ధ": "d",
    "న": "n",
    "ప": "p",
    "ఫ": "p",
    "బ": "b",
    "భ": "b",
    "మ": "m",
    "య": "",
    "ర": "r",
    "ల": "l",
    "ళ": "l",
    "వ": "",
    "శ": "s",
    "ష": "s",
    "స": "s",
    "హ": "h",
    "ఱ": "r",
    "\u0c02": "n",
    # Devanagari.
    "क": "k",
    "ख": "k",
    "ग": "g",
    "घ": "g",
    "च": "c",
    "छ": "c",
    "ज": "j",
    "झ": "j",
    "ट": "t",
    "ठ": "t",
    "ड": "d",
    "ढ": "d",
    "ण": "n",
    "त": "t",
    "थ": "t",
    "द": "d",
    "ध": "d",
    "न": "n",
    "प": "p",
    "फ": "p",
    "ब": "b",
    "भ": "b",
    "म": "m",
    "य": "",
    "र": "r",
    "ल": "l",
    "ळ": "l",
    "व": "",
    "श": "s",
    "ष": "s",
    "स": "s",
    "ह": "h",
    "ं": "n",
    "ँ": "n",
    "ड़": "r",
    "ढ़": "r",
    "फ़": "p",
    "ज़": "j",
}
_ROMAN_DIGRAPHS = (
    ("chh", "c"),
    ("ch", "c"),
    ("sh", "s"),
    ("th", "t"),
    ("dh", "d"),
    ("ph", "p"),
    ("bh", "b"),
    ("gh", "g"),
    ("kh", "k"),
)


@lru_cache(maxsize=4096)
def place_skeleton(word: str) -> str:
    """A rough consonant skeleton for comparing a place word across scripts (SC-259).

    Banjara, బంజారా and बंजारा all reduce to "bnjr", so a Telugu or Hindi clause can be
    compared with an address stored in Latin script without a full transliterator.
    """
    consonants: list[str] = []
    norm = normalize_word(word)
    for char in norm:
        if char in _NATIVE_CONSONANTS:
            consonants.append(_NATIVE_CONSONANTS[char])
        elif "a" <= char <= "z":
            consonants.append(char)
    latin = "".join(consonants)
    for digraph, single in _ROMAN_DIGRAPHS:
        latin = latin.replace(digraph, single)
    skeleton: list[str] = []
    for index, letter in enumerate(latin):
        if letter in "aeiouwy" and index > 0:
            continue
        if letter in "aeiouwy":
            letter = "a"
        if skeleton and skeleton[-1] == letter:
            continue
        skeleton.append(letter)
    return "".join(skeleton)
