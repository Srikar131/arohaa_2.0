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

from .number_normalizer import TOKEN_SYMBOL, Token, normalize_word, tokenize

__all__ = [
    "CALLBACK_CUE_PHRASES",
    "RANGE_FROM_CUES",
    "RANGE_UP_TO_CUES",
    "HoursStatement",
    "PhraseIndex",
    "Polarity",
    "RestrictedCategory",
    "RestrictedMention",
    "find_hours_statements",
    "find_restricted_mentions",
    "has_callback_cue",
    "polarity_of",
    "qualifier_near",
    "segment_ids",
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


# ---------------------------------------------------------------------------
# Restricted terms, by category and language mode
# ---------------------------------------------------------------------------

_RESTRICTED_TERMS: dict[RestrictedCategory, dict[str, tuple[str, ...]]] = {
    RestrictedCategory.PARKING: {
        "te-IN": ("పార్కింగ్", "పార్క్", "కార్ పార్కింగ్", "బండి పార్కింగ్"),
        "hi-IN": ("पार्किंग", "पार्क", "गाड़ी पार्किंग"),
        "en-IN": (
            "parking",
            "car park",
            "valet parking",
            "valet",
            "park your car",
            "park your vehicle",
            "park your bike",
            "park the car",
            "can park",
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
            "మెడిక్లెయిమ్",
            "క్లెయిమ్",
        ),
        "hi-IN": (
            "इंश्योरेंस",
            "इंश्यूरेंस",
            "इन्शुरन्स",
            "बीमा",
            "कैशलेस",
            "कैश लेस",
            "मेडिक्लेम",
            "क्लेम",
        ),
        "en-IN": ("insurance", "insurer", "cashless", "cash less", "mediclaim", "medi claim", "tpa"),
        "tenglish": (
            "insurance",
            "insurence",
            "bheema",
            "bima",
            "beema",
            "cashless",
            "cash less",
            "mediclaim",
        ),
        "hinglish": ("insurance", "bima", "beema", "cashless", "cash less", "mediclaim"),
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
            "తక్కువ చేస్తాం",
            "రేటు తగ్గిస్తాం",
        ),
        "hi-IN": (
            "डिस्काउंट",
            "छूट",
            "रियायत",
            "कंसेशन",
            "ऑफर",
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
            "special offer",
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
            "taggistam",
            "taggistamu",
            "taggistanu",
            "takkuva chestam",
            "rate taggistam",
        ),
        "hinglish": (
            "discount",
            "chhoot",
            "riyayat",
            "concession",
            "offer hai",
            "offer nahi",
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
            "ఇంటికి వచ్చి చూస్తారు",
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
            "come to your home",
            "come to your house",
            "visit your home",
            "visit your house",
        ),
        "tenglish": (
            "home visit",
            "intiki vacchi",
            "intike vacchi",
            "intiki vastaru",
            "intiki vastam",
            "intiki vastamu",
            "intiki vachi",
            "intiki ostaru",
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
            "ఫీజు లేదు",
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
            "without charge",
            "gratis",
            "zero cost",
            "zero charge",
        ),
        "tenglish": (
            "free",
            "freega",
            "uchitam",
            "uchithamga",
            "uchitanga",
            "charge ledu",
            "charges levu",
            "fees ledu",
            "dabbulu levu",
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
        ),
    },
    RestrictedCategory.CREDIT_UDHAAR: {
        "te-IN": ("అప్పు", "అరువు", "బాకీ", "క్రెడిట్", "తర్వాత ఇవ్వండి", "తర్వాత కట్టండి", "ఉద్దెర", "అరువుగా"),
        "hi-IN": ("उधार", "क्रेडिट", "बाद में देना", "बाद में दे देना", "बाद में पैसे", "किस्त", "किश्त", "कर्ज़", "कर्ज"),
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
            "no cost emi",
        ),
        "tenglish": (
            "appu",
            "aruvu",
            "credit",
            "udhaar",
            "tarvatha ivvandi",
            "taruvatha kattandi",
            "uddera",
        ),
        "hinglish": (
            "udhaar",
            "udhar",
            "credit",
            "baad mein dena",
            "baad mein de dena",
            "kist",
            "kisht",
            "karz",
        ),
    },
}

_EXCLUSION_PHRASES: dict[RestrictedCategory, tuple[str, ...]] = {
    RestrictedCategory.FREE: (
        "feel free",
        "free to",
        "free slot",
        "slot free",
        "are you free",
        "you are free",
        "you're free",
        "free time",
        "free ga unnappudu",
        "free ga unnara",
        "aap free",
        "free ho",
        "free hain",
    ),
    RestrictedCategory.CREDIT_UDHAAR: (
        "credit card",
        "credit cards",
        "క్రెడిట్ కార్డ్",
        "క్రెడిట్ కార్డు",
        "क्रेडिट कार्ड",
        "credit card lo",
        "debit credit",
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

    def __init__(self) -> None:
        self._index: dict[str, list[tuple[tuple[str, ...], object]]] = {}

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
        return None

    def match_at(self, tokens: Sequence[Token], i: int) -> tuple[int, object] | None:
        bucket = self.lookup(tokens[i].norm)
        if not bucket:
            return None
        for parts, payload in bucket:
            end = _match_parts(tokens, i, parts)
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


def _match_parts(tokens: Sequence[Token], i: int, parts: tuple[str, ...]) -> int | None:
    """Match phrase parts from token i, tolerating hyphens and fused suffixes."""
    j = i
    n = len(tokens)
    for k, part in enumerate(parts):
        if k > 0:
            while j < n and tokens[j].text in ("-", "\u2013"):
                j += 1
        if j >= n:
            return None
        norm = tokens[j].norm
        if norm != part and not (norm.startswith(part) and norm[len(part) :] in _JOINED_SUFFIXES):
            return None
        j += 1
    return j


_EXCLUSION_INDEX = PhraseIndex()
for _category, _phrases in _EXCLUSION_PHRASES.items():
    for _phrase in _phrases:
        _EXCLUSION_INDEX.add(_phrase, _category)
_EXCLUSION_INDEX.finish()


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
        category, denies_topic = payload
        assert isinstance(category, RestrictedCategory)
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
            _RESTRICTED_INDEX.add(_term, (_category, _term_denies_topic(_category, _term)))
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
):
    _DEFERRAL_INDEX.add(_phrase, True)
_DEFERRAL_INDEX.finish()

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
        "haan",
        "ha",
        "ji haan",
        "हाँ",
        "हां",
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


def polarity_of(
    tokens: Sequence[Token],
    token_start: int,
    token_end: int,
    segments: Sequence[int],
    other_spans: Iterable[tuple[int, int]],
    *,
    denies_topic: bool = False,
) -> Polarity:
    """Classify a restricted mention as affirmative, negative or deferred.

    Looks up to 3 tokens before and 6 tokens after the mention within its
    segment, and stops at any other restricted mention, so a negation for one
    topic does not spill onto another. The mention's own words are skipped, so
    a term that carries its own denial says so through ``denies_topic``.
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

    # An explicit "yes" means the clause asserts, even beside "let me check".
    explicit_yes = any(
        tokens[k].kind == 0 and not (token_start <= k < token_end) and tokens[k].norm in _AFFIRMATION_WORDS
        for k in window
    )
    # A deferral anywhere in the window wins otherwise: "I will check", "తెలియదు".
    if not explicit_yes:
        k = left + 1
        while k < right:
            if (
                not (token_start <= k < token_end)
                and tokens[k].kind == 0
                and _DEFERRAL_INDEX.match_at(tokens, k) is not None
            ):
                return Polarity.DEFERRED
            k += 1
    if denies_topic:
        return Polarity.NEGATIVE
    for k in window:
        if token_start <= k < token_end or tokens[k].kind != 0:
            continue
        norm = tokens[k].norm
        if norm in _NEGATION_WORDS or norm.endswith(_NEGATION_SUFFIXES):
            return Polarity.NEGATIVE
    return Polarity.AFFIRMATIVE


def _inside_any(index: int, spans: Iterable[tuple[int, int]]) -> bool:
    return any(start <= index < end for start, end in spans)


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


def find_hours_statements(
    tokens: Sequence[Token], text: str, segments: Sequence[int]
) -> list[HoursStatement]:
    """Find phrases that say the business is open or closed.

    A negation flips the stated state ("not open" reads as closed); a deferral
    cue ("I will check if we are open") produces no statement.
    """
    statements: list[HoursStatement] = []
    n = len(tokens)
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
        polarity = polarity_of(tokens, i, end, segments, ())
        if polarity is Polarity.DEFERRED:
            i = end
            continue
        if polarity is Polarity.NEGATIVE:
            state = "CLOSED" if state == "OPEN" else "OPEN"
        start_char, end_char = tokens[i].start, tokens[end - 1].end
        now = _now_cue_near(tokens, segments, i, end)
        statements.append(HoursStatement(state, i, end, start_char, end_char, text[start_char:end_char], now))
        i = end
    return statements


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

RANGE_FROM_CUES = (
    # English.
    "from",
    "starting",
    "starts at",
    "starting from",
    "starting at",
    "minimum",
    "at least",
    "onwards",
    "above",
    # Telugu.
    "నుండి",
    "నుంచి",
    "మొదలు",
    "మొదలుకొని",
    "కనీసం",
    "నుండే",
    "నుంచే",
    "nundi",
    "nunchi",
    "modalu",
    "kaneesam",
    "nundi",
    "nunde",
    "nunche",
    # Hindi.
    "से",
    "से शुरू",
    "शुरू",
    "कम से कम",
    "se",
    "se shuru",
    "shuru",
    "kam se kam",
)
RANGE_UP_TO_CUES = (
    # English.
    "up to",
    "upto",
    "maximum",
    "max",
    "at most",
    "not more than",
    "below",
    # Telugu.
    "వరకు",
    "వరకూ",
    "దాకా",
    "గరిష్టంగా",
    "varaku",
    "varuku",
    "daaka",
    "daka",
    "garishtamga",
    # Hindi.
    "तक",
    "अधिकतम",
    "tak",
    "adhiktam",
)

_FROM_INDEX = PhraseIndex()
for _phrase in RANGE_FROM_CUES:
    _FROM_INDEX.add(_phrase, "FROM")
_FROM_INDEX.finish()
_UP_TO_INDEX = PhraseIndex()
for _phrase in RANGE_UP_TO_CUES:
    _UP_TO_INDEX.add(_phrase, "UP_TO")
_UP_TO_INDEX.finish()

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


def qualifier_near(tokens: Sequence[Token], token_start: int, token_end: int) -> str | None:
    """Return "FROM" or "UP_TO" if the matching cue sits within 3 tokens of a number."""
    n = len(tokens)
    left = max(token_start - 3, 0)
    right = min(token_end + 3, n)
    found_from = False
    found_up_to = False
    i = left
    while i < right:
        token = tokens[i]
        if token.kind == 0 and not (token_start <= i < token_end):
            if _FROM_INDEX.match_at(tokens, i) is not None:
                found_from = True
            if _UP_TO_INDEX.match_at(tokens, i) is not None:
                found_up_to = True
        i += 1
    if found_from and not found_up_to:
        return "FROM"
    if found_up_to and not found_from:
        return "UP_TO"
    return None
