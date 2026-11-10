"""Deterministic numeric-expression finder for the Arohha speech path.

Finds every numeric expression in a clause and returns its value, span and kind
(currency, percent, clock time, duration, date, phone, count, unknown). It covers
digits in Latin, Devanagari and Telugu script, Indian digit grouping, and number
words in ``en-IN``, ``hi-IN``, ``te-IN``, Tenglish and Hinglish, in native and
Roman script (FR-12, SC-030, SC-143). Native script is the primary case and is
handled first by the tables; Roman script is the second.

It fails closed: anything that looks numeric but does not parse is returned as
``NumberKind.UNKNOWN`` so the verifier blocks the clause. A short per-language
idiom list ("ek minute", "okka nimisham", "one moment") is the only exception
(SC-032), and it covers hold-on phrases only: a duration or callback cue overrides
it (SC-250).

Numbers are typed by context (FR-31): a price span, an address or door number, an
hours value, a date and a phone number are different kinds and are checked against
different facts, so one kind can never vouch for another.

The module has no third-party dependencies and performs no I/O.

Table provenance. The cardinal tables below follow standard Hindi and Telugu
numeral grammar: the Hindi 0-99 lexical numerals (each of 1-99 is a separate
word, with the common alternative spellings), and the Telugu base numerals
ఒకటి .. తొమ్మిది, the -వందలు and -వేలు compounds, the నూట 101-199 form and the
-న్నర "and a half" form. Roman spellings are the common transliterations.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
from functools import lru_cache
from typing import NamedTuple

__all__ = [
    "IDIOMS_BY_LANGUAGE",
    "TOKEN_NUMBER",
    "TOKEN_SYMBOL",
    "TOKEN_WORD",
    "NumberExpression",
    "NumberKind",
    "Token",
    "find_numbers",
    "has_duration_cue",
    "has_price_cue",
    "is_near_miss",
    "is_number_word",
    "is_time_of_day_word",
    "is_time_unit",
    "normalize_word",
    "tokenize",
]

Number = int | Fraction


class NumberKind(StrEnum):
    """The kind of a numeric expression."""

    CURRENCY = "currency"
    PERCENT = "percent"
    CLOCK_TIME = "clock_time"
    DURATION = "duration"
    DATE = "date"
    PHONE = "phone"
    ADDRESS = "address"
    COUNT = "count"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class NumberExpression:
    """One numeric expression found in a clause.

    ``value`` by kind: currency is rupees (``int``, or ``Fraction`` if paise are
    involved), percent is a number, duration is minutes, clock time is the string
    ``"HH:MM"`` (24-hour when the meridiem is known, the spoken hour when it is
    not, see ``meridiem_known``), date is a string (``"mon"`` .. ``"sun"``,
    ``"today"``, ``"tomorrow"``, ``"yesterday"``, ``"day_after_tomorrow"``, an ISO
    date ``"2026-11-09"``, ``"--11-09"`` when the year is not spoken, ``"--xx-15"``
    when only the day of the month is spoken, or a weekday set: ``"mon..sat"``,
    ``"daily"``, ``"weekend"``, ``"weekdays"``), phone is the digit string, address
    is the normalised door-number text (``"8-2-293/82/a"``), count is a number,
    unknown is ``None``.
    """

    value: Number | str | None
    kind: NumberKind
    start: int
    end: int
    text: str
    token_start: int
    token_end: int
    detail: str | None = None
    meridiem_known: bool = True
    digits: str | None = None
    # "ఆరు గంటలు పది నిమిషాలు" is either 6 hours 10 minutes or 6:10. A duration
    # with this field set may be declared as either.
    alternate_clock: str | None = None


TOKEN_WORD = 0
TOKEN_NUMBER = 1
TOKEN_SYMBOL = 2


class Token(NamedTuple):
    """A word, digit blob or single symbol, with offsets into the source text."""

    text: str
    norm: str
    start: int
    end: int
    kind: int


# ---------------------------------------------------------------------------
# Tokenising and normalisation
# ---------------------------------------------------------------------------

# Devanagari letters and signs excluding the danda punctuation and digits;
# Telugu letters and signs excluding digits and numeric fraction signs.
_WORD_CHARS = "A-Za-z\\u0900-\\u0963\\u0971-\\u097F\\u0C00-\\u0C63\\u200C\\u200D"
# A digit blob keeps any immediately following letters, except Indic letters
# (which start the next word), so "5OO" and a Cyrillic look-alike stay one token
# and fail closed.
_NUMBER_SUFFIX = "[^\\W\\d_\\u0900-\\u097F\\u0C00-\\u0C7F]*"
_CURLY_APOSTROPHE = chr(0x2019)
# A door number can end in letters after a slash, as in 8-2-293/82/A (FR-31).
_DOOR_TAIL = r"(?:/[A-Za-z][A-Za-z0-9]*(?:[/\-][A-Za-z0-9]+)*)?"
_TOKEN_RE = re.compile(
    rf"(?P<num>\d(?:[\d,.:/\-]*\d)?{_DOOR_TAIL}{_NUMBER_SUFFIX})"
    rf"|(?P<word>[{_WORD_CHARS}]+(?:['{_CURLY_APOSTROPHE}][{_WORD_CHARS}]+)*)"
    r"|(?P<sym>\S)"
)

# Zero-width non-joiner (U+200C) and joiner (U+200D) carry no meaning for matching.
_ZERO_WIDTH_TABLE = {0x200C: None, 0x200D: None}


@lru_cache(maxsize=32768)
def normalize_word(word: str) -> str:
    """NFC, remove zero-width joiners, straight apostrophe, lower case."""
    normalized = unicodedata.normalize("NFC", word)
    normalized = normalized.translate(_ZERO_WIDTH_TABLE).replace(_CURLY_APOSTROPHE, "'")
    return normalized.lower()


@lru_cache(maxsize=4096)
def _normalize_blob(blob: str) -> str:
    """Map digits of any decimal script to ASCII and lower-case the suffix."""
    out: list[str] = []
    for ch in blob:
        if ch.isdecimal():
            out.append(str(int(ch)))
        else:
            out.append(ch.lower())
    return "".join(out)


def tokenize(text: str) -> list[Token]:
    """Split text into word, digit-blob and symbol tokens."""
    tokens: list[Token] = []
    append = tokens.append
    for match in _TOKEN_RE.finditer(text):
        kind_name = match.lastgroup
        raw = match.group()
        if kind_name == "word":
            append(Token(raw, normalize_word(raw), match.start(), match.end(), TOKEN_WORD))
        elif kind_name == "num":
            append(Token(raw, _normalize_blob(raw), match.start(), match.end(), TOKEN_NUMBER))
        else:
            append(Token(raw, raw, match.start(), match.end(), TOKEN_SYMBOL))
    return tokens


# ---------------------------------------------------------------------------
# Number-word lexicon
# ---------------------------------------------------------------------------

# Morph categories.
_CARD = 1  # a cardinal or fraction that can stand alone
_TENS = 2  # twenty .. ninety in English and Telugu; a following unit adds to it
_HUND = 3  # hundred
_THOU = 4  # thousand
_LAKH = 5  # lakh
_MILLION = 6
_CRORE = 7  # crore
_BILLION = 8
_ADD_FRAC = 9  # sava, saadhe, paune: applied to the following cardinal
_AND = 10  # connector inside a number

_HI_NATIVE: dict[int, tuple[str, ...]] = {
    0: ("शून्य", "सिफर", "सिफ़र", "सुन्ना"),
    1: ("एक", "इक"),
    2: ("दो",),
    3: ("तीन",),
    4: ("चार",),
    5: ("पाँच", "पांच"),
    6: ("छह", "छः", "छे", "छै"),
    7: ("सात",),
    8: ("आठ",),
    9: ("नौ",),
    10: ("दस",),
    11: ("ग्यारह",),
    12: ("बारह",),
    13: ("तेरह",),
    14: ("चौदह",),
    15: ("पंद्रह", "पन्द्रह", "पंदरह"),
    16: ("सोलह",),
    17: ("सत्रह", "सत्तरह"),
    18: ("अठारह", "अट्ठारह"),
    19: ("उन्नीस",),
    20: ("बीस",),
    21: ("इक्कीस", "इकीस"),
    22: ("बाईस", "बाइस"),
    23: ("तेईस", "तेइस"),
    24: ("चौबीस",),
    25: ("पच्चीस",),
    26: ("छब्बीस",),
    27: ("सत्ताईस", "सत्ताइस", "सताइस", "सताईस"),
    28: ("अट्ठाईस", "अठाईस", "अट्ठाइस"),
    29: ("उनतीस", "उन्तीस"),
    30: ("तीस",),
    31: ("इकतीस", "इकत्तीस"),
    32: ("बत्तीस", "बतीस"),
    33: ("तैंतीस", "तेंतीस", "तेतीस"),
    34: ("चौंतीस",),
    35: ("पैंतीस",),
    36: ("छत्तीस", "छतीस"),
    37: ("सैंतीस",),
    38: ("अड़तीस", "अढ़तीस"),
    39: ("उनतालीस", "उन्तालीस"),
    40: ("चालीस",),
    41: ("इकतालीस",),
    42: ("बयालीस",),
    43: ("तैंतालीस", "तेंतालीस", "तैतालीस"),
    44: ("चौवालीस", "चवालीस"),
    45: ("पैंतालीस",),
    46: ("छियालीस", "छयालिस", "छयालीस"),
    47: ("सैंतालीस",),
    48: ("अड़तालीस",),
    49: ("उनचास", "उन्चास"),
    50: ("पचास",),
    51: ("इक्यावन", "इकावन"),
    52: ("बावन",),
    53: ("तिरपन", "तिरेपन"),
    54: ("चौवन", "चव्वन"),
    55: ("पचपन",),
    56: ("छप्पन",),
    57: ("सत्तावन", "सतावन"),
    58: ("अट्ठावन", "अठावन"),
    59: ("उनसठ", "उन्सठ"),
    60: ("साठ",),
    61: ("इकसठ",),
    62: ("बासठ",),
    63: ("तिरसठ",),
    64: ("चौंसठ",),
    65: ("पैंसठ",),
    66: ("छियासठ",),
    67: ("सड़सठ", "सरसठ"),
    68: ("अड़सठ",),
    69: ("उनहत्तर", "उन्हत्तर"),
    70: ("सत्तर",),
    71: ("इकहत्तर",),
    72: ("बहत्तर",),
    73: ("तिहत्तर",),
    74: ("चौहत्तर",),
    75: ("पचहत्तर", "पचहतर", "पछत्तर"),
    76: ("छिहत्तर",),
    77: ("सतहत्तर", "सतत्तर"),
    78: ("अठहत्तर",),
    79: ("उन्यासी", "उनासी", "उन्नासी"),
    80: ("अस्सी",),
    81: ("इक्यासी", "इकासी"),
    82: ("बयासी", "बिरासी"),
    83: ("तिरासी",),
    84: ("चौरासी",),
    85: ("पचासी",),
    86: ("छियासी",),
    87: ("सत्तासी", "सतासी"),
    88: ("अट्ठासी", "अठासी"),
    89: ("नवासी",),
    90: ("नब्बे", "नव्वे"),
    91: ("इक्यानवे", "इक्यानबे", "इकानवे"),
    92: ("बानवे", "बानबे", "बयानवे"),
    93: ("तिरानवे", "तिरानबे"),
    94: ("चौरानवे", "चौरानबे"),
    95: ("पचानवे", "पचानबे", "पंचानवे", "पंचानबे"),
    96: ("छियानवे", "छियानबे"),
    97: ("सत्तानवे", "सत्तानबे", "सतानवे"),
    98: ("अट्ठानवे", "अठानवे", "अट्ठानबे", "अठानबे"),
    99: ("निन्यानवे", "निन्यानबे", "निनानवे"),
}

_HI_ROMAN: dict[int, tuple[str, ...]] = {
    0: ("shunya", "shoonya", "sunya", "sifar", "sifr"),
    1: ("ek",),
    2: ("do",),
    3: ("teen", "tin"),
    4: ("char", "chaar"),
    5: ("paanch", "panch"),
    6: ("chhah", "chhe", "chah", "cheh", "chhey"),
    7: ("saat", "sat"),
    8: ("aath", "ath"),
    9: ("nau",),
    10: ("das", "dus"),
    11: ("gyarah", "gyaarah", "gyara", "gyaara"),
    12: ("barah", "baarah", "bara", "baara"),
    13: ("terah", "teraah", "tera", "tehrah"),
    14: ("chaudah", "chaudha", "chauda", "chaudaah"),
    15: ("pandrah", "pandra", "pandhra", "pandhrah"),
    16: ("solah", "sola"),
    17: ("satrah", "satra", "sattrah"),
    18: ("atharah", "athaarah", "atthara", "athara", "atthaarah", "aththarah"),
    19: ("unnis", "unnees", "unis", "unees"),
    20: ("bees", "bis"),
    21: ("ikkis", "ikkees"),
    22: ("baais", "bais", "baees"),
    23: ("teis", "teyis", "teyees", "teees"),
    24: ("chaubis", "chaubees"),
    25: ("pachis", "pachees", "pachchis", "pachchees", "pachhis"),
    26: ("chhabbis", "chabbis", "chhabbees", "chabbees", "chhabees"),
    27: ("sattais", "sattaais", "sataais", "sattaees", "sataees"),
    28: ("athais", "atthais", "athaees", "atthaais", "athaais", "atthaees"),
    29: ("untis", "untees", "unatis", "unatees", "unnatis"),
    30: ("tees", "tis"),
    31: ("iktis", "iktees", "ikattis", "ikatees", "ikattees"),
    32: ("battis", "battees"),
    33: ("taintis", "taintees", "tetis", "tetees", "taitis"),
    34: ("chauntis", "chauntees", "chautis", "chautees", "chaitis"),
    35: ("paintis", "paintees", "paitis", "paitees"),
    36: ("chhattis", "chattis", "chhattees", "chattees"),
    37: ("saintis", "saintees", "saitis", "saitees"),
    38: ("adtis", "adtees", "artis", "artees", "adatis", "adatees"),
    39: ("untalis", "untaalis", "untaalees", "untalees", "unatalis", "unataalees"),
    40: ("chalis", "chaalis", "chalees", "chaalees"),
    41: ("iktalis", "iktaalis", "iktaalees", "iktalees", "ikataalees"),
    42: ("bayalis", "bayaalis", "bayalees", "bayaalees", "byalis", "byaalees"),
    43: ("taintalis", "taintaalis", "taintaalees", "taintalees", "tetalis"),
    44: (
        "chauvalis",
        "chauvaalis",
        "chavalis",
        "chavaalis",
        "chauvaalees",
        "chauvalees",
        "chavalees",
        "chavaalees",
    ),
    45: ("paintalis", "paintaalis", "paintaalees", "paintalees", "paitalis"),
    46: ("chhiyalis", "chhiyaalis", "chhiyaalees", "chhiyalees", "chiyalis", "chhayalees"),
    47: ("saintalis", "saintaalis", "saintaalees", "saintalees", "saitalis"),
    48: ("adtalis", "adtaalis", "adtaalees", "adtalees", "artalis", "adataalees"),
    49: ("unchas", "unchaas", "unachas", "unachaas"),
    50: ("pachas", "pachaas"),
    51: ("ikyawan", "ikyaavan", "ikyavan", "ikkyawan", "ikyaawan", "ikavan"),
    52: ("bawan", "baawan", "baavan", "bavan"),
    53: ("tirpan", "tirepan", "tirapan"),
    54: ("chauvan", "chauwan"),
    55: ("pachpan", "pachapan"),
    56: ("chhappan", "chappan"),
    57: ("sattawan", "sattaavan", "sattavan", "sattaawan", "satavan", "sataavan"),
    58: ("athawan", "atthawan", "athavan", "atthavan", "athaavan", "atthaavan"),
    59: ("unsath", "unasath"),
    60: ("saath", "sath"),
    61: ("iksath", "ikasath", "ikasaath"),
    62: ("basath", "baasath", "baansath"),
    63: ("tirsath", "tiresath"),
    64: ("chaunsath", "chausath"),
    65: ("painsath", "paisath"),
    66: ("chhiyasath", "chhiyaasath", "chiyasath"),
    67: ("sadsath", "sarsath", "sadasath"),
    68: ("adsath", "arsath", "adasath"),
    69: ("unhattar", "unattar", "unahttar", "unahattar"),
    70: ("sattar",),
    71: ("ikhattar", "ikahattar", "ikahttar"),
    72: ("bahattar",),
    73: ("tihattar",),
    74: ("chauhattar", "chuhattar"),
    75: ("pachhattar", "pachattar", "pachahatar"),
    76: ("chhihattar", "chihattar"),
    77: ("sathattar", "satahattar", "satattar"),
    78: ("athhattar", "athahattar", "athattar"),
    79: ("unyaasi", "unyasi", "unaasi", "unasi", "unnasi", "unaasee"),
    80: ("assi", "assee"),
    81: ("ikyasi", "ikyaasi", "ikkyasi", "ikasi", "ikyaasee"),
    82: ("bayasi", "bayaasi", "byasi", "byaasi", "bayaasee"),
    83: ("tirasi", "tiraasi", "tiraasee"),
    84: ("chaurasi", "chauraasi", "chauraasee"),
    85: ("pachasi", "pachaasi", "pachaasee"),
    86: ("chhiyasi", "chhiyaasi", "chiyasi", "chiyaasi", "chhiyaasee"),
    87: ("sattasi", "sattaasi", "satasi", "sataasi", "sattaasee"),
    88: ("athasi", "atthasi", "athaasi", "atthaasi", "atthaasee"),
    89: ("navasi", "navaasi", "nawasi", "navaasee"),
    90: ("nabbe", "nabe", "navve"),
    91: ("ikyanave", "ikyaanave", "ikyanbe", "ikyanve", "ikyaanve", "ikanve", "ikyaanabe"),
    92: ("banave", "baanave", "baanbe", "banve", "baanve", "bayanve", "baanabe"),
    93: ("tiranave", "tiraanave", "tiranbe", "tiranve", "tiraanve", "tiraanabe"),
    94: ("chauranave", "chauraanave", "chauranbe", "chauranve", "chauraanve", "chauraanabe"),
    95: (
        "pachanave",
        "pachaanave",
        "pachanbe",
        "pachanve",
        "pachaanve",
        "pachaanabe",
        "panchanave",
        "panchaanave",
        "panchanbe",
        "panchanve",
        "panchaanve",
        "panchaanabe",
    ),
    96: (
        "chhiyanave",
        "chhiyaanave",
        "chiyanave",
        "chhiyanbe",
        "chhiyanve",
        "chhiyaanve",
        "chiyanve",
        "chiyaanave",
        "chhiyaanabe",
    ),
    97: ("sattanave", "sattaanave", "sattanbe", "sattanve", "sattaanve", "sataanave", "sattaanabe"),
    98: (
        "atthanave",
        "atthaanave",
        "athanave",
        "athaanave",
        "atthanbe",
        "atthanve",
        "atthaanve",
        "athanve",
        "athaanve",
        "atthaanabe",
    ),
    99: ("ninyanave", "ninyaanave", "ninyanbe", "ninyanve", "ninyaanve", "ninyaanabe"),
}

_TE_UNITS_NATIVE: dict[int, tuple[str, ...]] = {
    0: ("సున్నా", "సున్న"),
    1: ("ఒకటి", "ఒక్కటి", "ఒక", "ఒక్క", "ఒకే"),
    2: ("రెండు",),
    3: ("మూడు",),
    4: ("నాలుగు",),
    5: ("ఐదు", "అయిదు"),
    6: ("ఆరు",),
    7: ("ఏడు", "సప్తము"),
    8: ("ఎనిమిది",),
    9: ("తొమ్మిది",),
    10: ("పది",),
    11: ("పదకొండు", "పదకుండు", "పదునొకండు", "ఏకాదశము"),
    12: ("పన్నెండు", "పండ్రెండు", "ద్వాదశము"),
    13: ("పదమూడు", "త్రయోదశము"),
    14: ("పద్నాలుగు", "పదునాలుగు", "పధ్నాలుగు", "చతుర్దశము"),
    15: ("పదిహేను", "పదునయిదు", "పదిహైదు", "పదహేను"),
    16: ("పదహారు", "పదారు"),
    17: ("పదిహేడు", "పదియేడు"),
    18: ("పద్దెనిమిది", "పదునెనిమిది", "పధ్ధెనిమిది", "పద్ధెనిమిది", "అష్టాదశము"),
    19: ("పందొమ్మిది", "పంతొమ్మిది", "పందొమ్మది"),
}

_TE_TENS_NATIVE: dict[int, tuple[str, ...]] = {
    20: ("ఇరవై", "ఇరవయ్యి", "ఇరవయి", "ఇరువది", "వింశతి"),
    30: ("ముప్పై", "ముప్ఫై", "ముప్పయి", "ముప్పయ్యి", "ముప్పది", "త్రింశత్తు"),
    40: ("నలభై", "నలబై", "నలభయ్యి", "నలుబది"),
    50: ("ఏభై", "ఏబై", "యాభై", "యాబై", "ఏబది"),
    60: ("అరవై", "అరవయ్యి", "అరువై"),
    70: ("డెబ్బై", "డెబ్బయి", "డెబ్బయ్యి", "డెబ్భై", "దెబ్బై"),
    80: ("ఎనభై", "ఎనబై", "ఎనభయ్యి"),
    90: ("తొంభై", "తొంబై", "తొంభయ్యి"),
}

_TE_UNITS_ROMAN: dict[int, tuple[str, ...]] = {
    0: ("sunna", "sunnaa"),
    1: ("okati", "okkati", "okadi", "oka", "okka"),
    2: ("rendu",),
    3: ("moodu", "mudu", "moudu"),
    4: ("naalugu", "nalugu"),
    5: ("aidu", "ayidu", "aidhu", "ayidhu", "ayedu"),
    6: ("aaru", "aru"),
    7: ("edu", "yedu", "eedu", "eadu"),
    8: ("enimidi", "enmidi", "yenimidi", "eanimidi"),
    9: ("tommidi", "thommidi"),
    10: ("padi", "padhi"),
    11: ("padakondu", "padhakondu", "padakundu"),
    12: ("pannendu",),
    13: ("padamoodu", "padhamoodu", "padamudu", "padhamudu"),
    14: ("padnaalugu", "padnalugu", "padhnaalugu", "padhnalugu", "padunalugu", "padunaalugu"),
    15: ("padihenu", "padhihenu", "padahenu", "padhahenu", "padunayidu", "padihayidu"),
    16: ("padaharu", "padhaharu", "padahaaru", "padhahaaru", "padaru"),
    17: ("padihedu", "padhihedu", "padahedu"),
    18: ("paddenimidi", "padhdhenimidi", "paddhenimidi", "padunenimidi"),
    19: ("pandommidi", "pandhommidi", "pandomidi", "pantommidi", "pandommadi"),
}

_TE_TENS_ROMAN: dict[int, tuple[str, ...]] = {
    20: ("iravai", "iravay", "iravayi", "iruvai", "iravayyi", "eravai"),
    30: ("muppai", "muppay", "muppayi", "mupphai", "muppayyi"),
    40: ("nalabhai", "nalabai", "nalubhai", "nalabhayyi"),
    50: ("ebhai", "ebai", "yaabhai", "yabhai", "yabai", "yaabai"),
    60: ("aravai", "aravayi", "aravayyi", "aruvai"),
    70: ("debbai", "debbay", "debbayi", "debbayyi"),
    80: ("enabhai", "enabai", "enbai", "enabhayyi"),
    90: ("tombhai", "thombhai", "tombai", "thombai", "tombhayyi"),
}

_EN_CARDS: dict[str, int] = {
    "zero": 0,
    "oh": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}
_EN_TENS: dict[str, int] = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fourty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}

_MULTIPLIERS: dict[int, tuple[int, tuple[str, ...]]] = {
    _HUND: (
        100,
        (
            "hundred",
            "hundreds",
            "सौ",
            "sau",
            "వంద",
            "వందలు",
            "వందల",
            "వందా",
            "vanda",
            "vandha",
            "vandalu",
            "vandhalu",
            "vandala",
            "vandhala",
            "vandaa",
        ),
    ),
    _THOU: (
        1000,
        (
            "thousand",
            "thousands",
            "हज़ार",
            "हजार",
            "hazaar",
            "hazar",
            "hajaar",
            "hajar",
            "వెయ్యి",
            "వేయి",
            "వేలు",
            "వేల",
            "వేలా",
            "veyyi",
            "veyi",
            "velu",
            "vela",
            "velaa",
        ),
    ),
    _LAKH: (
        100000,
        (
            "lakh",
            "lakhs",
            "lac",
            "lacs",
            "laakh",
            "laakhs",
            "लाख",
            "లక్ష",
            "లక్షలు",
            "లక్షల",
            "లక్షా",
            "laksha",
            "lakshalu",
            "lakshala",
            "lakshaa",
            "lacha",
            "lachalu",
            "laksa",
            "laksalu",
            "laksala",
        ),
    ),
    _MILLION: (1_000_000, ("million", "millions", "मिलियन", "మిలియన్")),
    _CRORE: (
        10_000_000,
        (
            "crore",
            "crores",
            "karod",
            "karor",
            "करोड़",
            "करोड",
            "కోటి",
            "కోట్లు",
            "కోట్ల",
            "కోటీ",
            "koti",
            "kotlu",
            "kotla",
        ),
    ),
    _BILLION: (1_000_000_000, ("billion", "billions", "अरब", "arab")),
}

_FRACTION_CARDS: dict[str, Fraction] = {
    # Hindi, native.
    "डेढ़": Fraction(3, 2),
    "डेढ": Fraction(3, 2),
    "ढाई": Fraction(5, 2),
    "अढ़ाई": Fraction(5, 2),
    "आधा": Fraction(1, 2),
    "आधी": Fraction(1, 2),
    "आधे": Fraction(1, 2),
    "पाव": Fraction(1, 4),
    "पौन": Fraction(3, 4),
    "पौना": Fraction(3, 4),
    "तिहाई": Fraction(1, 3),
    "चौथाई": Fraction(1, 4),
    # Hindi, Roman.
    "dedh": Fraction(3, 2),
    "derh": Fraction(3, 2),
    "dhai": Fraction(5, 2),
    "dhaai": Fraction(5, 2),
    "dhaee": Fraction(5, 2),
    "adhai": Fraction(5, 2),
    "adhaai": Fraction(5, 2),
    "aadha": Fraction(1, 2),
    "adha": Fraction(1, 2),
    "aadhi": Fraction(1, 2),
    "aadhe": Fraction(1, 2),
    "paav": Fraction(1, 4),
    "pav": Fraction(1, 4),
    "pauna": Fraction(3, 4),
    "paun": Fraction(3, 4),
    "pao": Fraction(1, 4),
    "dhaaii": Fraction(5, 2),
    "dhaii": Fraction(5, 2),
    "tihai": Fraction(1, 3),
    "tihaai": Fraction(1, 3),
    "chauthai": Fraction(1, 4),
    "chauthaai": Fraction(1, 4),
    # Telugu, native.
    "అర": Fraction(1, 2),
    "సగం": Fraction(1, 2),
    "సగము": Fraction(1, 2),
    "అర్ధము": Fraction(1, 2),
    "అర్ధ": Fraction(1, 2),
    "అర్థ": Fraction(1, 2),
    "పావు": Fraction(1, 4),
    "ముప్పావు": Fraction(3, 4),
    # Telugu, Roman.
    "ara": Fraction(1, 2),
    "sagam": Fraction(1, 2),
    "sagamu": Fraction(1, 2),
    "ardha": Fraction(1, 2),
    "artha": Fraction(1, 2),
    "paavu": Fraction(1, 4),
    "muppaavu": Fraction(3, 4),
    "muppavu": Fraction(3, 4),
    # English.
    "half": Fraction(1, 2),
    "quarter": Fraction(1, 4),
}

_ADD_FRACTIONS: dict[str, Fraction] = {
    "सवा": Fraction(1, 4),
    "sava": Fraction(1, 4),
    "savaa": Fraction(1, 4),
    "sawa": Fraction(1, 4),
    "sawaa": Fraction(1, 4),
    "साढ़े": Fraction(1, 2),
    "साढे": Fraction(1, 2),
    "saadhe": Fraction(1, 2),
    "sadhe": Fraction(1, 2),
    "saade": Fraction(1, 2),
    "sade": Fraction(1, 2),
    "saarhe": Fraction(1, 2),
    "sarhe": Fraction(1, 2),
    "पौने": Fraction(-1, 4),
    "पोने": Fraction(-1, 4),
    "paune": Fraction(-1, 4),
    "pone": Fraction(-1, 4),
}

_AND_WORDS = ("and", "और", "aur", "మరియు", "mariyu")

# A determiner reading of "one": the words are not treated as numbers when
# nothing numeric (a multiplier, currency, percent, time or duration unit)
# follows them.
_DETERMINERS_ONE = frozenset(
    normalize_word(w)
    for w in ("one", "ek", "एक", "इक", "oka", "okka", "okati", "okkati", "ఒక", "ఒక్క", "ఒకటి", "ఒక్కటి", "ఒకే")
)

# Tokens that read as numbers only when something numeric sits next to them,
# because their most common use is something else ("do", "saath", the surname
# Das, Telugu "padi" and "vela", the locality Koti, and native వేలు, a finger).
#
# Bare unit words are deliberately not on this list: vanda, veyyi, laksha, sau,
# hazaar, hundred and thousand count as numbers with no leading multiplier (FR-31).
_CONTEXT_REQUIRED = frozenset(
    {
        "do",
        "das",
        "dus",
        "saath",
        "sath",
        "bara",
        "baara",
        "tera",
        "sola",
        "satra",
        "chauda",
        "gyara",
        "padi",
        "padhi",
        "vela",
        "velu",
        normalize_word("వేలు"),
        "koti",
        "arab",
        "oh",
        "aru",
        "adha",
        "adhe",
        "pav",
        "ara",
        "paav",
        "paun",
        "quarter",
        "half",
        "sagam",
        "tin",
        "bis",
        "tis",
        "bais",
        "bavan",
        "bawan",
        "che",
        "chah",
        "unis",
        "edu",
        "sava",
        "pone",
        "sade",
        "sawa",
        "pao",
        "sat",
        "ath",
        "tihai",
        "tihaai",
        "chauthai",
        "chauthaai",
        normalize_word("तिहाई"),
        normalize_word("चौथाई"),
        "sagamu",
        "ardha",
        "artha",
        normalize_word("సగము"),
        normalize_word("అర్ధము"),
        normalize_word("అర్ధ"),
        normalize_word("అర్థ"),
        normalize_word("అర"),
        normalize_word("సగం"),
        normalize_word("పావు"),
    }
)


def _build_morph_table() -> dict[str, tuple[int, Number]]:
    table: dict[str, tuple[int, Number]] = {}

    def add(forms: Iterable[str], category: int, value: Number) -> None:
        for form in forms:
            table[normalize_word(form)] = (category, value)

    # Hindi 0-99 are lexical cardinals.
    for value, forms in _HI_NATIVE.items():
        add(forms, _CARD, value)
    for value, forms in _HI_ROMAN.items():
        add(forms, _CARD, value)
    # Telugu 0-19 and tens; ones after tens compose.
    for value, forms in _TE_UNITS_NATIVE.items():
        add(forms, _CARD, value)
    for value, forms in _TE_UNITS_ROMAN.items():
        add(forms, _CARD, value)
    for value, forms in _TE_TENS_NATIVE.items():
        add(forms, _TENS, value)
    for value, forms in _TE_TENS_ROMAN.items():
        add(forms, _TENS, value)
    # The Telugu 101-199 prefix form behaves as a fused hundred.
    add(("నూట", "నూటా", "నూరు", "noota", "nootaa", "nuta", "nooru", "nuru"), _CARD, 100)
    # Older Telugu hundreds found in dictionaries.
    add(("మున్నూరు",), _CARD, 300)
    add(("ఏడ్నూరు",), _CARD, 700)
    add(("తొమ్మన్నూరు",), _CARD, 900)
    # Literary and large-scale forms.
    add(("శతము", "शत"), _HUND, 100)
    add(("సహస్రము", "सहस्र", "सहस्त्र", "सहस"), _THOU, 1000)
    add(("खरब", "kharab"), _BILLION, 100_000_000_000)
    # English.
    for word, value in _EN_CARDS.items():
        add((word,), _CARD, value)
    for word, value in _EN_TENS.items():
        add((word,), _TENS, value)
    add(("dozen",), _CARD, 12)
    for category, (scale, forms) in _MULTIPLIERS.items():
        add(forms, category, scale)
    for word, fraction in _FRACTION_CARDS.items():
        add((word,), _CARD, fraction)
    for word, fraction in _ADD_FRACTIONS.items():
        add((word,), _ADD_FRAC, fraction)
    add(_AND_WORDS, _AND, 0)

    # Telugu sandhi hundreds, for example రెండొందలు (200), and the "and a half"
    # forms, for example రెండున్నర (2.5), వెయ్యిన్నర (1500).
    native_hundreds = {
        200: "రెండొంద",
        300: "మూడొంద",
        400: "నాలుగొంద",
        500: "ఐదొంద",
        600: "ఆరొంద",
        700: "ఏడొంద",
        800: "ఎనిమిదొంద",
        900: "తొమ్మిదొంద",
    }
    roman_hundreds = {
        200: "rendonda",
        300: "moodonda",
        400: "nalugonda",
        500: "aidonda",
        600: "aaronda",
        700: "edonda",
        800: "enimidonda",
        900: "tommidonda",
    }
    for value, stem in native_hundreds.items():
        add((stem + "లు", stem + "ల"), _CARD, value)
    add(("అయిదొందలు", "అయిదొందల"), _CARD, 500)
    for value, stem in roman_hundreds.items():
        add((stem + "lu", stem + "la"), _CARD, value)
    add(("ayidondalu", "ayidondala"), _CARD, 500)
    add(("naalugondalu", "naalugondala"), _CARD, 400)
    add(("mundondalu", "mundondala"), _CARD, 300)

    for value in range(1, 13):
        half = value + Fraction(1, 2)
        for form in _TE_UNITS_NATIVE[value]:
            add((form + "న్నర",), _CARD, half)
        for form in _TE_UNITS_ROMAN[value]:
            add((form + "nnara",), _CARD, half)
    add(("వెయ్యిన్నర", "veyyinnara"), _CARD, 1500)
    add(("లక్షన్నర", "lakshannara", "lakshanara"), _CARD, 150000)
    return table


_MORPHS: dict[str, tuple[int, Number]] = _build_morph_table()

# Telugu and Roman Telugu case suffixes that attach to a number or unit word,
# for example వందలకు, వేలకే, రూపాయలకే, vandalaku.
_TE_SUFFIXES = ("కు", "కి", "కే", "లో", "లే", "నే", "ని", "ను", "తో", "గా")
_TE_ROMAN_SUFFIXES = ("ku", "ki", "ke", "lo", "le", "ne", "ni", "nu", "tho", "ga")

# Morphs eligible for the fused-word split, for Telugu and Roman Telugu written
# without spaces (ఐదువందలు, naluguvandala) and fused English (twentyfive).
_FUSED_KEYS: dict[str, tuple[int, Number]] = {
    form: morph for form, morph in _MORPHS.items() if morph[0] != _AND and len(form) >= 3
}
# Bound forms that occur only inside fused words: ఒకవేల (1,000), and the glide
# forms in ఇరవైయొకటి (21), ఇరవైయైదు (25), ముప్పదియారు (36).
_FUSED_KEYS.update(
    {
        normalize_word("ఒక"): (_CARD, 1),
        normalize_word("యొకటి"): (_CARD, 1),
        normalize_word("యైదు"): (_CARD, 5),
        normalize_word("యారు"): (_CARD, 6),
        normalize_word("యేడు"): (_CARD, 7),
        normalize_word("యెనిమిది"): (_CARD, 8),
    }
)
_FUSED_MAX_LEN = max(len(k) for k in _FUSED_KEYS)
_FUSED_STARTS = frozenset(k[0] for k in _FUSED_KEYS)


@lru_cache(maxsize=16384)
def _split_fused(norm: str) -> tuple[tuple[int, Number], ...] | None:
    """Split a fused number word into morphs, or return None."""
    n = len(norm)
    if n < 5 or norm[0] not in _FUSED_STARTS:
        return None

    best: dict[int, tuple[tuple[int, Number], ...] | None] = {n: ()}

    def solve(position: int) -> tuple[tuple[int, Number], ...] | None:
        if position in best:
            return best[position]
        best[position] = None
        for length in range(min(_FUSED_MAX_LEN, n - position), 1, -1):
            piece = norm[position : position + length]
            morph = _FUSED_KEYS.get(piece)
            if morph is None:
                continue
            rest = solve(position + length)
            if rest is not None:
                best[position] = (morph, *rest)
                break
        return best[position]

    pieces = solve(0)
    if pieces is None or len(pieces) < 2:
        return None
    # The pieces must themselves compose into a number.
    if _finish(_feed_all(_START, pieces)) is None:
        return None
    return pieces


# ---------------------------------------------------------------------------
# Cardinal composition: a small state machine
# ---------------------------------------------------------------------------

_STAGE_START = 0
_STAGE_CARD = 1
_STAGE_TENS = 2
_STAGE_HUNDRED = 3
_STAGE_GROUP = 4
_STAGE_FRACTION = 5


class _State(NamedTuple):
    total: Number
    current: Number | None
    stage: int
    last_scale: int | None  # the last thousand-or-larger multiplier used
    add_fraction: Fraction | None
    has_multiplier: bool


_START = _State(0, None, _STAGE_START, None, None, False)


def _feed(state: _State, category: int, value: Number) -> _State | None:
    """Advance the composition state with one morph, or return None if invalid."""
    total, current, stage, last_scale, add_fraction, has_mult = state

    if category == _ADD_FRAC:
        if (
            add_fraction is not None
            or stage not in (_STAGE_START, _STAGE_GROUP)
            or not isinstance(value, Fraction)
        ):
            return None
        return _State(total, current, _STAGE_FRACTION, last_scale, value, has_mult)

    if category in (_CARD, _TENS):
        if add_fraction is not None:
            if current is not None or isinstance(value, Fraction):
                return None
            new_current: Number = value + add_fraction
            return _State(total, new_current, _STAGE_CARD, last_scale, None, has_mult)
        if stage in (_STAGE_START, _STAGE_GROUP):
            if stage == _STAGE_GROUP and not isinstance(value, Fraction) and value >= 1000:
                return None
            if isinstance(value, int) and value >= 100 and value % 100 == 0:
                return _State(total, value, _STAGE_HUNDRED, last_scale, None, has_mult)
            new_stage = _STAGE_TENS if category == _TENS else _STAGE_CARD
            return _State(total, value, new_stage, last_scale, None, has_mult)
        if stage == _STAGE_TENS and category == _CARD and isinstance(value, int) and 0 < value < 10:
            assert current is not None
            return _State(total, current + value, _STAGE_CARD, last_scale, None, has_mult)
        if stage == _STAGE_HUNDRED and isinstance(value, int) and value < 100:
            assert current is not None
            new_stage = _STAGE_TENS if category == _TENS else _STAGE_CARD
            return _State(total, current + value, new_stage, last_scale, None, has_mult)
        return None

    if category == _HUND:
        if add_fraction is not None:
            return _State(total, (1 + add_fraction) * 100, _STAGE_HUNDRED, last_scale, None, True)
        if stage in (_STAGE_START, _STAGE_GROUP):
            return _State(total, 100, _STAGE_HUNDRED, last_scale, None, True)
        if stage in (_STAGE_CARD, _STAGE_TENS) and current is not None and 0 < current < 100:
            return _State(total, current * 100, _STAGE_HUNDRED, last_scale, None, True)
        return None

    if category in (_THOU, _LAKH, _MILLION, _CRORE, _BILLION):
        scale = int(value)
        if last_scale is not None and scale >= last_scale:
            return None
        if add_fraction is not None:
            group: Number = 1 + add_fraction
        elif stage in (_STAGE_CARD, _STAGE_TENS, _STAGE_HUNDRED):
            assert current is not None
            group = current
        elif stage in (_STAGE_START, _STAGE_GROUP):
            group = 1
        else:
            return None
        return _State(total + group * scale, None, _STAGE_GROUP, scale, None, True)

    return None


def _feed_all(state: _State, morphs: Iterable[tuple[int, Number]]) -> _State | None:
    """Feed morphs in order, or return None as soon as one is invalid."""
    for category, value in morphs:
        next_state = _feed(state, category, value)
        if next_state is None:
            return None
        state = next_state
    return state


def _finish(state: _State | None) -> Number | None:
    """Return the value of a completed composition, or None."""
    if state is None or state.add_fraction is not None:
        return None
    if state.stage == _STAGE_START:
        return None
    value = state.total + (state.current or 0)
    if isinstance(value, Fraction) and value.denominator == 1:
        return int(value)
    return value


def is_number_word(norm: str) -> bool:
    """Is this token a number word in some script?"""
    return _token_morphs(norm) is not None


@lru_cache(maxsize=16384)
def _token_morphs(norm: str) -> tuple[tuple[int, Number], ...] | None:
    """Return the morph sequence for a word token, or None if it is not a number word."""
    direct = _MORPHS.get(norm)
    if direct is not None:
        return (direct,)
    for suffix in _TE_SUFFIXES:
        if norm.endswith(suffix) and len(norm) > len(suffix) + 1:
            stem = _MORPHS.get(norm[: -len(suffix)])
            if stem is not None and stem[0] != _AND:
                return (stem,)
            break
    if norm.isascii():
        for suffix in _TE_ROMAN_SUFFIXES:
            if norm.endswith(suffix) and len(norm) > len(suffix) + 2:
                stem = _MORPHS.get(norm[: -len(suffix)])
                if stem is not None and stem[0] in (_HUND, _THOU, _LAKH, _CRORE):
                    return (stem,)
                break
    return _split_fused(norm)


# ---------------------------------------------------------------------------
# Units and cues
# ---------------------------------------------------------------------------


def _norm_set(forms: Iterable[str]) -> frozenset[str]:
    return frozenset(normalize_word(f) for f in forms)


_TE_NATIVE_CASE = ("కు", "కి", "కే", "లో", "లే")

_CURRENCY_WORD_FORMS = (
    "rupee",
    "rupees",
    "rs",
    "inr",
    "bucks",
    "ruppees",
    "rupaye",
    "rupay",
    "rupaiya",
    "rupya",
    "rupiya",
    "rupaya",
    "rupayalu",
    "rupayala",
    "rupayi",
    "rupaayi",
    "rupaayalu",
    "rupaayala",
    "roopayalu",
    "rupayalaku",
    "rupayaku",
    "रुपये",
    "रुपए",
    "रुपया",
    "रुपयों",
    "रू",
    "रु",
    "రూపాయలు",
    "రూపాయల",
    "రూపాయి",
    "రూపాయ",
    "రూపాయిలు",
    "రూ",
)
_CURRENCY_WORDS = _norm_set(
    tuple(_CURRENCY_WORD_FORMS) + tuple(f + s for f in ("రూపాయల", "రూపాయి", "రూపాయ") for s in _TE_NATIVE_CASE)
)
_PAISE_WORDS = _norm_set(("paise", "paisa", "paisalu", "पैसे", "पैसा", "పైసలు", "పైసా", "paise."))
_PERCENT_WORDS = _norm_set(
    (
        "percent",
        "percentage",
        "pct",
        "pratishat",
        "pratishath",
        "प्रतिशत",
        "శాతం",
        "శాతము",
        "shaatam",
        "shatam",
        "satam",
        "feesadi",
        "फीसदी",
        "फ़ीसदी",
        "फीसद",
        "फ़ीसद",
    )
)
_CLOCK_WORDS = _norm_set(
    (
        "baje",
        "bajey",
        "bajay",
        "बजे",
        "o'clock",
        "oclock",
        "గంటలకు",
        "గంటలకి",
        "గంటకు",
        "గంటకి",
        "gantalaku",
        "gantalaki",
        "gantaku",
        "gantaki",
        "बजकर",
        "bajkar",
        "bajakar",
    )
)
_BAJKAR_WORDS = _norm_set(("बजकर", "bajkar", "bajakar"))
# The hour words of "ఐదు గంటలు అర" and "ఆరు గంటలు పది నిమిషాలు".
_TE_HOUR_UNITS = _norm_set(("గంట", "గంటలు", "గంటల", "ganta", "gantalu", "gantala"))
_MINUTE_FRACTION_WORDS: dict[str, int] = {
    normalize_word(k): v
    for k, v in {
        "అర": 30,
        "ara": 30,
        "పావు": 15,
        "paavu": 15,
        "pavu": 15,
        "ముప్పావు": 45,
        "muppaavu": 45,
        "muppavu": 45,
    }.items()
}
_TIME_OF_DAY: dict[str, str] = {
    normalize_word(k): v
    for k, v in {
        "morning": "AM",
        "subah": "AM",
        "sawere": "AM",
        "udayam": "AM",
        "poddunna": "AM",
        "poddunne": "AM",
        "tellavaru": "AM",
        "सुबह": "AM",
        "सवेरे": "AM",
        "ఉదయం": "AM",
        "ఉదయము": "AM",
        "పొద్దున": "AM",
        "పొద్దున్నే": "AM",
        "afternoon": "PM",
        "dopahar": "PM",
        "madhyahnam": "PM",
        "मध्याह्न": "PM",
        "दोपहर": "PM",
        "మధ్యాహ్నం": "PM",
        "evening": "PM",
        "shaam": "PM",
        "sham": "PM",
        "saayantram": "PM",
        "sayantram": "PM",
        "sayankalam": "PM",
        "शाम": "PM",
        "సాయంత్రం": "PM",
        "సాయంకాలం": "PM",
        "night": "PM",
        "raat": "PM",
        "raatri": "PM",
        "ratri": "PM",
        "rathri": "PM",
        "రాత్రి": "PM",
        "रात": "PM",
    }.items()
}
_DURATION_UNITS: dict[str, Number | None] = {}
for _form in (
    "minute",
    "minutes",
    "min",
    "mins",
    "minit",
    "minat",
    "mint",
    "मिनट",
    "मिनटों",
    "నిమిషం",
    "నిమిషాలు",
    "నిమిషాల",
    "నిమిషాల్లో",
    "నిమిషంలో",
    "మినిట్",
    "మినిట్స్",
    "nimisham",
    "nimishalu",
    "nimishala",
    "nimishallo",
    "nimishamlo",
):
    _DURATION_UNITS[normalize_word(_form)] = 1
for _form in (
    "hour",
    "hours",
    "hr",
    "hrs",
    "ghanta",
    "ghante",
    "ghanton",
    "घंटा",
    "घंटे",
    "घंटों",
    "घण्टा",
    "घण्टे",
    "ganta",
    "gantalu",
    "gantala",
    "gantallo",
    "gantalalo",
    "gantasepu",
    "గంట",
    "గంటలు",
    "గంటల",
    "గంటల్లో",
    "గంటలలో",
    "గంటసేపు",
):
    _DURATION_UNITS[normalize_word(_form)] = 60
for _form in (
    "second",
    "seconds",
    "sec",
    "secs",
    "सेकंड",
    "सेकेंड",
    "సెకను",
    "సెకన్లు",
    "సెకండ్",
    "సెకండ్లు",
    "second",
    "sekanu",
):
    _DURATION_UNITS[normalize_word(_form)] = Fraction(1, 60)
for _form in ("day", "days", "din", "दिन", "दिनों", "రోజు", "రోజులు", "రోజుల్లో", "roju", "rojulu", "rojullo"):
    _DURATION_UNITS[normalize_word(_form)] = 1440
for _form in (
    "week",
    "weeks",
    "hafta",
    "hafte",
    "हफ़्ता",
    "हफ्ता",
    "हफ़्ते",
    "हफ्ते",
    "సప్తాహం",
    "వారం",
    "వారాలు",
    "vaaram",
    "vaaralu",
):
    _DURATION_UNITS[normalize_word(_form)] = 10080
for _form in (
    "month",
    "months",
    "mahina",
    "mahine",
    "महीना",
    "महीने",
    "నెల",
    "నెలలు",
    "నెలల్లో",
    "nela",
    "nelalu",
    "year",
    "years",
    "saal",
    "साल",
    "वर्ष",
    "సంవత్సరం",
    "సంవత్సరాలు",
):
    _DURATION_UNITS[normalize_word(_form)] = None

_DATE_ORDINAL_WORDS = _norm_set(
    (
        "tareekh",
        "tarikh",
        "तारीख",
        "తేదీ",
        "తేదీన",
        "తేదీకి",
        "తేదీనే",
        "తారీఖు",
        "tedi",
        "tedhi",
        "tedina",
        "tediki",
        "taareekh",
    )
)
# Weekday names, singular and plural (SC-249): "Sundays", "ఆదివారాల్లో" and
# "रविवारों" are claims about that weekday just as the singular is.
_WEEKDAYS: dict[str, str] = {}
for _wd, _forms in {
    "mon": (
        "monday",
        "mondays",
        "somvar",
        "somvaar",
        "somavaram",
        "somavaaram",
        "सोमवार",
        "सोमवारों",
        "సోమవారం",
        "సోమవారము",
        "సోమవారాన్ని",
        "సోమవారాలు",
        "సోమవారాల్లో",
        "సోమవారాలలో",
    ),
    "tue": (
        "tuesday",
        "tuesdays",
        "mangalvar",
        "mangalvaar",
        "mangalavaram",
        "mangalavaaram",
        "मंगलवार",
        "मंगलवारों",
        "మంగళవారం",
        "మంగళవారము",
        "మంగళవారాలు",
        "మంగళవారాల్లో",
    ),
    "wed": (
        "wednesday",
        "wednesdays",
        "budhvar",
        "budhvaar",
        "budhavaram",
        "budhavaaram",
        "बुधवार",
        "बुधवारों",
        "బుధవారం",
        "బుధవారము",
        "బుధవారాలు",
        "బుధవారాల్లో",
    ),
    "thu": (
        "thursday",
        "thursdays",
        "guruvar",
        "guruvaar",
        "guruvaram",
        "guruvaaram",
        "brihaspativar",
        "गुरुवार",
        "गुरुवारों",
        "बृहस्पतिवार",
        "గురువారం",
        "గురువారము",
        "గురువారాలు",
        "గురువారాల్లో",
    ),
    "fri": (
        "friday",
        "fridays",
        "shukravar",
        "shukravaar",
        "sukravaram",
        "sukravaaram",
        "shukravaram",
        "शुक्रवार",
        "शुक्रवारों",
        "శుక్రవారం",
        "శుక్రవారము",
        "శుక్రవారాలు",
        "శుక్రవారాల్లో",
    ),
    "sat": (
        "saturday",
        "saturdays",
        "shanivar",
        "shanivaar",
        "sanivaram",
        "sanivaaram",
        "shanivaram",
        "शनिवार",
        "शनिवारों",
        "శనివారం",
        "శనివారము",
        "శనివారాలు",
        "శనివారాల్లో",
    ),
    "sun": (
        "sunday",
        "sundays",
        "ravivar",
        "ravivaar",
        "itwar",
        "itvaar",
        "aadivaram",
        "aadivaaram",
        "adivaram",
        "adivaaram",
        "रविवार",
        "रविवारों",
        "इतवार",
        "इतवारों",
        "ఆదివారం",
        "ఆదివారము",
        "ఆదివారాలు",
        "ఆదివారాల్లో",
        "ఆదివారాలలో",
    ),
}.items():
    for _f in _forms:
        _WEEKDAYS[normalize_word(_f)] = _wd

# Short weekday forms, read as weekdays only inside a weekday range ("Mon to Sat"),
# because "sun", "sat" and "mon" are ordinary or other-language words on their own.
_WEEKDAY_ABBREVIATIONS: dict[str, str] = {
    "mon": "mon",
    "tue": "tue",
    "tues": "tue",
    "wed": "wed",
    "thu": "thu",
    "thur": "thu",
    "thurs": "thu",
    "fri": "fri",
    "sat": "sat",
    "sun": "sun",
}
_WEEKDAY_ORDER = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
# Words that join the two ends of a weekday range.
_WEEKDAY_RANGE_CONNECTORS = _norm_set(
    (
        "to",
        "through",
        "thru",
        "till",
        "until",
        "se",
        "से",
        "nundi",
        "నుండి",
        "నుంచి",
        "nunchi",
    )
)
# A word that can close the range after its last day: "సోమవారం నుండి శనివారం వరకు".
_WEEKDAY_RANGE_END_WORDS = _norm_set(("tak", "तक", "varaku", "varuku", "వరకు", "వరకూ", "daaka", "daka", "దాకా"))

# Phrases that name a set of weekdays (SC-249).
_DAY_SET_PHRASES: dict[tuple[str, ...], str] = {}
for _phrase, _set_value in {
    "every day": "daily",
    "everyday": "daily",
    "all days": "daily",
    "all the days": "daily",
    "daily": "daily",
    "har din": "daily",
    "हर दिन": "daily",
    "har roz": "daily",
    "हर रोज़": "daily",
    "हर रोज": "daily",
    "roz": "daily",
    "रोज़": "daily",
    "रोज": "daily",
    "rozana": "daily",
    "रोज़ाना": "daily",
    "रोजाना": "daily",
    "prati roju": "daily",
    "ప్రతి రోజు": "daily",
    "ప్రతి రోజూ": "daily",
    "ప్రతిరోజు": "daily",
    "ప్రతిరోజూ": "daily",
    "ప్రతీ రోజు": "daily",
    "anni rojulu": "daily",
    "అన్ని రోజులు": "daily",
    "రోజూ": "daily",
    "weekend": "weekend",
    "weekends": "weekend",
    "वीकेंड": "weekend",
    "వీకెండ్": "weekend",
    "weekday": "weekdays",
    "weekdays": "weekdays",
    "वीकडे": "weekdays",
    "వీక్ డేస్": "weekdays",
}.items():
    _DAY_SET_PHRASES[tuple(normalize_word(part) for part in _phrase.split(" "))] = _set_value
_DAY_SET_FIRST_WORDS = frozenset(key[0] for key in _DAY_SET_PHRASES)
_DAY_SET_MAX_WORDS = max(len(key) for key in _DAY_SET_PHRASES)

# Ordinal number words: dates only (RT-15). English "first" to "thirty-first",
# Hindi पहली/दूसरी and the -वीं/-वां forms, Telugu -వ and -ో forms.
_ORDINAL_WORDS: dict[str, int] = {}
for _word, _ordinal_value in {
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
    "seventh": 7,
    "eighth": 8,
    "ninth": 9,
    "tenth": 10,
    "eleventh": 11,
    "twelfth": 12,
    "thirteenth": 13,
    "fourteenth": 14,
    "fifteenth": 15,
    "sixteenth": 16,
    "seventeenth": 17,
    "eighteenth": 18,
    "nineteenth": 19,
    "twentieth": 20,
    "thirtieth": 30,
}.items():
    _ORDINAL_WORDS[_word] = _ordinal_value


def _add_ordinals(forms: Iterable[str], value: int) -> None:
    for form in forms:
        _ORDINAL_WORDS[normalize_word(form)] = value


for _ordinal in range(5, 32):
    if _ordinal == 6:
        continue
    _add_ordinals((f + s for f in _HI_NATIVE[_ordinal] for s in ("वीं", "वी", "वां", "वाँ", "वें")), _ordinal)
    _add_ordinals(
        (f + s for f in _HI_ROMAN[_ordinal] for s in ("vi", "vee", "vin", "veen", "va", "ven")), _ordinal
    )
_add_ordinals(("पहली", "पहला", "पहले", "pehli", "pahli", "pehla", "pahla", "pehle", "pahle"), 1)
_add_ordinals(("दूसरी", "दूसरा", "दूसरे", "doosri", "dusri", "doosra", "dusra", "doosre", "dusre"), 2)
_add_ordinals(("तीसरी", "तीसरा", "तीसरे", "teesri", "tisri", "teesra", "tisra", "teesre", "tisre"), 3)
_add_ordinals(("चौथी", "चौथा", "चौथे", "chauthi", "chautha", "chauthe"), 4)
_add_ordinals(("छठी", "छठा", "छठे", "chhathi", "chhati", "chhata", "chhatha", "chhathe", "chathi"), 6)
_add_ordinals(("మొదటి", "modati", "modhati"), 1)
for _ordinal, _te_forms in _TE_UNITS_NATIVE.items():
    if not 2 <= _ordinal <= 19:
        continue
    for _te_form in _te_forms:
        if _te_form.endswith(("ు", "ి")):
            _te_stem = _te_form[:-1]
            _add_ordinals((_te_stem + "వ", _te_stem + "ో", _te_stem + "వది"), _ordinal)
_add_ordinals(("ఇరవయ్యవ", "ఇరవయ్యో"), 20)
_add_ordinals(("ముప్పయ్యవ", "ముప్పయ్యో"), 30)

_RELATIVE_DAYS: dict[str, str] = {
    normalize_word(k): v
    for k, v in {
        "today": "today",
        "aaj": "today",
        "आज": "today",
        "ivala": "today",
        "ivaala": "today",
        "ee roju": "today",
        "eeroju": "today",
        "ఇవాళ": "today",
        "ఈరోజు": "today",
        "ఈ రోజు": "today",
        "నేడు": "today",
        "nedu": "today",
        "tomorrow": "tomorrow",
        "repu": "tomorrow",
        "రేపు": "tomorrow",
        "kal": "kal",
        "कल": "kal",
        "yesterday": "yesterday",
        "ninna": "yesterday",
        "నిన్న": "yesterday",
        "parson": "day_after_tomorrow",
        "परसों": "day_after_tomorrow",
        "ellundi": "day_after_tomorrow",
        "ఎల్లుండి": "day_after_tomorrow",
        "day after tomorrow": "day_after_tomorrow",
    }.items()
}
_RELATIVE_DAY_BIGRAMS = {k for k in _RELATIVE_DAYS if " " in k}
_RELATIVE_DAY_BIGRAM_STARTS = {k.split(" ")[0] for k in _RELATIVE_DAY_BIGRAMS}

_MONTHS: dict[str, int] = {}
for _m, _forms in {
    1: ("january", "jan", "जनवरी", "జనవరి"),
    2: ("february", "feb", "फरवरी", "फ़रवरी", "ఫిబ్రవరి"),
    3: ("march", "mar", "मार्च", "మార్చి"),
    4: ("april", "apr", "अप्रैल", "ఏప్రిల్"),
    5: ("may", "मई", "మే"),
    6: ("june", "jun", "जून", "జూన్"),
    7: ("july", "jul", "जुलाई", "జులై"),
    8: ("august", "aug", "अगस्त", "ఆగస్టు"),
    9: ("september", "sep", "sept", "सितंबर", "सितम्बर", "సెప్టెంబర్"),
    10: ("october", "oct", "अक्टूबर", "అక్టోబర్"),
    11: ("november", "nov", "नवंबर", "नवम्बर", "నవంబర్", "నవంబరు"),
    12: ("december", "dec", "दिसंबर", "दिसम्बर", "డిసెంబర్", "డిసెంబరు"),
}.items():
    for _f in _forms:
        _MONTHS[normalize_word(_f)] = _m

_UNIT_LOOKUP_STRIP_SUFFIXES = _TE_SUFFIXES + _TE_ROMAN_SUFFIXES


@lru_cache(maxsize=8192)
def _canonical_unit(norm: str) -> str:
    """Return the base unit word for a possibly case-suffixed unit, else ``norm``."""
    if (
        norm in _CURRENCY_WORDS
        or norm in _PERCENT_WORDS
        or norm in _CLOCK_WORDS
        or norm in _DURATION_UNITS
        or norm in _PAISE_WORDS
    ):
        return norm
    for suffix in _UNIT_LOOKUP_STRIP_SUFFIXES:
        if norm.endswith(suffix) and len(norm) > len(suffix) + 1:
            base = norm[: -len(suffix)]
            if (
                base in _CURRENCY_WORDS
                or base in _PERCENT_WORDS
                or base in _CLOCK_WORDS
                or base in _DURATION_UNITS
            ):
                return base
    return norm


def is_time_unit(norm: str) -> bool:
    """True for a duration or clock word, with or without a case suffix."""
    canonical = _canonical_unit(norm)
    return canonical in _DURATION_UNITS or canonical in _CLOCK_WORDS


def is_time_of_day_word(norm: str) -> bool:
    """True for a word such as morning, shaam or రాత్రి."""
    return norm in _TIME_OF_DAY


_APPROX_BEFORE = _norm_set(
    (
        "around",
        "about",
        "approx",
        "approximately",
        "roughly",
        "nearly",
        "almost",
        "maybe",
        "perhaps",
        "lagbhag",
        "लगभग",
        "takreeban",
        "takriban",
        "तकरीबन",
        "तक़रीबन",
        "kareeb",
        "karib",
        "करीब",
        "क़रीब",
        "daadaapu",
        "dadapu",
        "దాదాపు",
        "దాదాపుగా",
        "sumaaru",
        "sumaru",
        "సుమారు",
        "సుమారుగా",
        "अंदाज़न",
        "andaazan",
    )
)
_APPROX_AFTER = _norm_set(
    (
        "ish",
        "kareeb",
        "karib",
        "करीब",
        "क़रीब",
        "daggara",
        "దగ్గర",
        "aaspaas",
        "आसपास",
        "आस-पास",
        "paas",
        "పాటుగా",
    )
)

_DIGIT_DOUBLERS: dict[str, int] = {"double": 2, "triple": 3}


_MERIDIEM_PHRASES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("at", "night"), "PM"),
    (("in", "the", "morning"), "AM"),
    (("in", "the", "evening"), "PM"),
    (("in", "the", "afternoon"), "PM"),
)


def _meridiem_after(tokens: list[Token], j: int) -> tuple[str | None, int]:
    """Return ("AM"/"PM"/None, next index) for a meridiem starting at token j."""
    if j >= len(tokens):
        return None, j
    norm = tokens[j].norm
    if norm in ("am", "pm"):
        return norm.upper(), j + 1
    if norm in ("a", "p") and j + 2 < len(tokens) and tokens[j + 1].text == "." and tokens[j + 2].norm == "m":
        end = j + 3
        if end < len(tokens) and tokens[end].text == ".":
            end += 1
        return ("AM" if norm == "a" else "PM"), end
    # A time of day spoken after the number: "at 9:30 at night", "at 5 in the evening".
    for phrase, meridiem in _MERIDIEM_PHRASES:
        end = j + len(phrase)
        if end <= len(tokens) and all(tokens[j + k].norm == word for k, word in enumerate(phrase)):
            return meridiem, end
    return None, j


_BLOB_FULL_DATE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
# A year is two or four digits. A three-digit last part is a door number, not a
# date: the Hyderabad door number 8-2-293 is not the date 0293-02-08 (RT-18, FR-31).
_BLOB_DMY = re.compile(r"(\d{1,2})[/\-](\d{1,2})[/\-](\d{4}|\d{2})")
_BLOB_DM = re.compile(r"(\d{1,2})/(\d{1,2})")
_BLOB_CLOCK = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?([a-z]*)")
_BLOB_DOT_CLOCK = re.compile(r"(\d{1,2})\.(\d{2})(am|pm)")
_BLOB_RANGE = re.compile(r"(\d[\d,]*)-(\d[\d,]*)")
_BLOB_PHONE_DASH = re.compile(r"\d+(?:-\d+)+")
# Hyderabad-style door numbers: 8-2-293, 8-2-293/82, 8-2-293/82/A, 1-98/2, 12/A.
_BLOB_DOOR = re.compile(
    r"\d+(?:-\d+){2,}(?:/[0-9a-z]+(?:-[0-9a-z]+)*)*"
    r"|\d+-\d+(?:/[0-9a-z]+(?:-[0-9a-z]+)*)+"
    r"|\d+/[a-z][0-9a-z-]*(?:/[0-9a-z-]+)*"
)
_BLOB_NUMBER = re.compile(r"((?:\d{1,3}(?:,\d{2,3})+)|\d+)(?:\.(\d+))?([a-z]*)")
_INDIAN_GROUPING = re.compile(r"\d{1,2}(?:,\d{2})*,\d{3}|\d{1,3}(?:,\d{3})+")


class _BlobResult(NamedTuple):
    kind: str  # "plain" | "expr" | "unknown" | "range"
    value: Number | None = None
    multiplied: bool = False  # the value already includes a multiplier suffix
    second: Number | None = None
    expr_kind: NumberKind | None = None
    expr_value: Number | str | None = None
    detail: str | None = None
    meridiem_known: bool = True
    digits: str | None = None


def _plain_blob_value(body: str, fraction: str | None) -> Number:
    value = int(body.replace(",", ""))
    if fraction:
        numerator = int(body.replace(",", "") + fraction)
        return Fraction(numerator, 10 ** len(fraction))
    return value


_SUFFIX_MULTIPLIERS: dict[str, Number] = {
    "k": 1000,
    "l": 100000,
    "lac": 100000,
    "lacs": 100000,
    "lakh": 100000,
    "lakhs": 100000,
    "cr": 10000000,
    "crore": 10000000,
    "crores": 10000000,
}
_ORDINAL_SUFFIXES = frozenset(("st", "nd", "rd", "th"))
_CURRENCY_BLOB_SUFFIXES = frozenset(("rs", "inr", "rupees", "rupee"))


def _interpret_blob(norm: str) -> _BlobResult:
    """Interpret a digit blob (ASCII-normalised), failing closed."""
    # Full dates.
    match = _BLOB_FULL_DATE.fullmatch(norm)
    if match:
        year, month, day = (int(g) for g in match.groups())
        if 1 <= month <= 12 and 1 <= day <= 31:
            return _BlobResult(
                "expr", expr_kind=NumberKind.DATE, expr_value=f"{year:04d}-{month:02d}-{day:02d}"
            )
        return _BlobResult("unknown", detail="MALFORMED_DATE")
    match = _BLOB_DMY.fullmatch(norm)
    if match:
        day, month, year = (int(g) for g in match.groups())
        if year < 100:
            year += 2000
        if 1 <= month <= 12 and 1 <= day <= 31:
            return _BlobResult(
                "expr", expr_kind=NumberKind.DATE, expr_value=f"{year:04d}-{month:02d}-{day:02d}"
            )
        return _BlobResult("unknown", detail="MALFORMED_DATE")
    match = _BLOB_DM.fullmatch(norm)
    if match:
        day, month = (int(g) for g in match.groups())
        if 1 <= month <= 12 and 1 <= day <= 31:
            return _BlobResult("expr", expr_kind=NumberKind.DATE, expr_value=f"--{month:02d}-{day:02d}")
        return _BlobResult("unknown", detail="MALFORMED_DATE")
    # Clock times.
    match = _BLOB_CLOCK.fullmatch(norm)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        suffix = match.group(4)
        if minute > 59 or hour > 24 or suffix not in ("", "am", "pm", "hrs", "hr", "h"):
            return _BlobResult("unknown", detail="MALFORMED_TIME")
        if suffix in ("am", "pm"):
            return _meridiem_blob(hour, minute, suffix)
        if hour == 24 and minute == 0:
            return _BlobResult("expr", expr_kind=NumberKind.CLOCK_TIME, expr_value="00:00")
        if hour > 23:
            return _BlobResult("unknown", detail="MALFORMED_TIME")
        known = hour > 12 or hour == 0
        return _BlobResult(
            "expr",
            expr_kind=NumberKind.CLOCK_TIME,
            expr_value=f"{hour:02d}:{minute:02d}",
            meridiem_known=known,
        )
    match = _BLOB_DOT_CLOCK.fullmatch(norm)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        if minute > 59 or hour > 12 or hour == 0:
            return _BlobResult("unknown", detail="MALFORMED_TIME")
        return _meridiem_blob(hour, minute, match.group(3))
    # Phone numbers written with dashes.
    if "-" in norm and _BLOB_PHONE_DASH.fullmatch(norm):
        digits = norm.replace("-", "")
        if len(digits) >= 10:
            return _BlobResult("expr", expr_kind=NumberKind.PHONE, expr_value=digits, digits=digits)
    # Door numbers: an address, never a date or a price (SC-251, FR-31).
    if _BLOB_DOOR.fullmatch(norm):
        return _BlobResult("expr", expr_kind=NumberKind.ADDRESS, expr_value=norm)
    # Two-number ranges such as 4500-6500.
    match = _BLOB_RANGE.fullmatch(norm)
    if match:
        first = _BLOB_NUMBER.fullmatch(match.group(1))
        second = _BLOB_NUMBER.fullmatch(match.group(2))
        if (
            first
            and second
            and not first.group(3)
            and not second.group(3)
            and _grouping_ok(first.group(1))
            and _grouping_ok(second.group(1))
        ):
            return _BlobResult(
                "range",
                value=_plain_blob_value(first.group(1), first.group(2)),
                second=_plain_blob_value(second.group(1), second.group(2)),
            )
        return _BlobResult("unknown", detail="MALFORMED_NUMBER")
    if "/" in norm or ":" in norm or ("-" in norm):
        return _BlobResult("unknown", detail="MALFORMED_NUMBER")
    match = _BLOB_NUMBER.fullmatch(norm)
    if not match:
        return _BlobResult("unknown", detail="MALFORMED_NUMBER")
    body, fraction, suffix = match.groups()
    if not _grouping_ok(body):
        return _BlobResult("unknown", detail="MALFORMED_GROUPING")
    value: Number = _plain_blob_value(body, fraction)
    if suffix == "":
        return _BlobResult("plain", value=value)
    if suffix in _SUFFIX_MULTIPLIERS:
        return _BlobResult("plain", value=value * _SUFFIX_MULTIPLIERS[suffix], multiplied=True)
    if suffix in ("am", "pm") and fraction is None:
        return _meridiem_blob(value, 0, suffix)
    if suffix in _CURRENCY_BLOB_SUFFIXES:
        return _BlobResult("expr", expr_kind=NumberKind.CURRENCY, expr_value=value)
    if suffix in _ORDINAL_SUFFIXES and fraction is None:
        return _BlobResult("expr", expr_kind=NumberKind.COUNT, expr_value=value, detail="ORDINAL")
    if suffix in ("min", "mins", "minute", "minutes"):
        return _BlobResult("expr", expr_kind=NumberKind.DURATION, expr_value=value)
    if suffix in ("hr", "hrs", "h", "hour", "hours"):
        return _BlobResult("expr", expr_kind=NumberKind.DURATION, expr_value=value * 60)
    return _BlobResult("unknown", detail="MIXED_ALNUM")


def _meridiem_blob(hour: Number, minute: int, suffix: str) -> _BlobResult:
    if not isinstance(hour, int) or hour < 1 or hour > 12 or minute > 59:
        return _BlobResult("unknown", detail="MALFORMED_TIME")
    return _BlobResult(
        "expr", expr_kind=NumberKind.CLOCK_TIME, expr_value=_to_clock(hour, minute, suffix.upper())
    )


def _grouping_ok(body: str) -> bool:
    if "," not in body:
        return True
    return _INDIAN_GROUPING.fullmatch(body) is not None


def _to_clock(hour: int, minute: int, meridiem: str | None) -> str:
    if meridiem == "AM":
        hour = 0 if hour == 12 else hour
    elif meridiem == "PM":
        hour = 12 if hour == 12 else hour + 12
    return f"{hour:02d}:{minute:02d}"


def _clock_expression(value: Number, meridiem: str | None) -> tuple[str | None, bool]:
    """Turn a spoken number (with possible fraction) into ("HH:MM", meridiem_known)."""
    if isinstance(value, Fraction):
        hours = int(value)
        minutes_exact = (value - hours) * 60
        if minutes_exact.denominator != 1:
            return None, False
        minutes = int(minutes_exact)
    else:
        hours = value
        minutes = 0
    if hours < 0 or hours > 24 or minutes >= 60:
        return None, False
    if meridiem is not None:
        if hours < 1 or hours > 12:
            return None, False
        return _to_clock(hours, minutes, meridiem), True
    if hours > 12 or hours == 0:
        if hours > 24:
            return None, False
        return f"{hours % 24:02d}:{minutes:02d}", True
    return f"{hours:02d}:{minutes:02d}", False


# ---------------------------------------------------------------------------
# Near-miss detection with a deletion index
# ---------------------------------------------------------------------------

# Latin-script words near a number word that are ordinary words, not misspelt
# numbers. Native-script words near a number word are checked the same way.
_NEAR_MISS_STOPLIST = _norm_set(
    (
        # Reviewed stoplist (SC-252, RT-20): ordinary words that sit one edit from a
        # number word and must never read as a misspelt number. Additions come from
        # scanning real model output and the specification text, not from guessing.
        "until",
        "untill",
        "unite",
        "united",
        "untie",
        "write",
        "nearby",
        "basis",
        "cores",
        "fourth",
        "pause",
        "pauses",
        "patch",
        "pinch",
        "naive",
        "batti",
        # English words close to an English number word.
        "there",
        "these",
        "threw",
        "tree",
        "theme",
        "weight",
        "height",
        "right",
        "night",
        "light",
        "might",
        "sight",
        "fight",
        "tight",
        "bright",
        "flight",
        "slight",
        "eighth",
        "weighty",
        "mighty",
        "freight",
        "forth",
        "fifth",
        "sixth",
        "seventh",
        "ninth",
        "tenth",
        "twelfth",
        "thirteenth",
        "fourteenth",
        "thirsty",
        "store",
        "score",
        "chore",
        "shore",
        "lakes",
        "solar",
        "render",
        "panda",
        "vandal",
        "seven's",
        "sever",
        "seeing",
        "event",
        "evening",
        "given",
        "riven",
        "hover",
        "lever",
        "never",
        "river",
        "three's",
        "thrown",
        "throw",
        "thrive",
        "ninety's",
        "nineties",
        "hundreds",
        "thousands",
        "cancel",
        "person",
        "second",
        "seconds",
        "pardon",
        "dozens",
        "unity",
        "units",
        "unit",
        # Common Hinglish and Tenglish words that happen to be close to a number word.
        "kotha",
        "chappal",
        "paani",
        "padandi",
        "kodaali",
        "maaku",
        "meeku",
        "pandu",
        "mundu",
        "vandanam",
        "vandanalu",
        "vandhanam",
        "vandanaalu",
        "shaam",
        # Common given names close to a Roman number word.
        "latha",
        "lalitha",
        "lakshman",
        "padma",
        "padmaja",
        "vasantha",
    )
)

_NEAR_MISS_FORMS: dict[str, int] = {}
for _form, (_category, _value) in _MORPHS.items():
    if _category == _AND:
        continue
    if len(_form) >= 5 and _form not in _CONTEXT_REQUIRED and _form not in _NEAR_MISS_STOPLIST:
        _NEAR_MISS_FORMS[_form] = len(_form)
for _form in _FRACTION_CARDS:
    # Fraction words collide with common names ("radha"/"aadha") and are not
    # plausible misspellings of amounts, so they are matched exactly only.
    _NEAR_MISS_FORMS.pop(normalize_word(_form), None)
for _form in ("dedh", "dhai", "lakh"):
    # Four-letter words with no ordinary-word neighbours that are distinctive
    # enough to check one insertion away ("dedhh", "lakhh").
    _NEAR_MISS_FORMS[normalize_word(_form)] = 4

_NEAR_DELETES: dict[str, list[str]] = {}
for _form in _NEAR_MISS_FORMS:
    _variants = {_form}
    for _i in range(len(_form)):
        _variants.add(_form[:_i] + _form[_i + 1 :])
    if len(_form) >= 9:
        for _v in tuple(_variants):
            for _i in range(len(_v)):
                _variants.add(_v[:_i] + _v[_i + 1 :])
    for _v in _variants:
        _NEAR_DELETES.setdefault(_v, []).append(_form)


def _edit_distance_at_most(a: str, b: str, limit: int) -> bool:
    """Optimal string alignment distance <= limit (bounded DP)."""
    if abs(len(a) - len(b)) > limit:
        return False
    previous_previous: list[int] = []
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, 1):
        current = [i]
        minimum = i
        for j, char_b in enumerate(b, 1):
            cost = 0 if char_a == char_b else 1
            value = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if i > 1 and j > 1 and char_a == b[j - 2] and a[i - 2] == char_b:
                value = min(value, previous_previous[j - 2] + 1)
            current.append(value)
            minimum = min(minimum, value)
        if minimum > limit:
            return False
        previous_previous, previous = previous, current
    return previous[len(b)] <= limit


@lru_cache(maxsize=32768)
def is_near_miss(norm: str) -> bool:
    """True if a word token is a near-miss of a number word (and not a known word)."""
    length = len(norm)
    if length < 5 or norm in _NEAR_MISS_STOPLIST or norm in _MORPHS:
        return False
    if norm in _CURRENCY_WORDS or norm in _PERCENT_WORDS or norm in _DURATION_UNITS or norm in _PAISE_WORDS:
        return False
    # Only same-script comparisons are meaningful; the index mixes scripts, but
    # candidates are compared by edit distance, which handles this.
    candidates: set[str] = set()
    for _, forms in _near_candidates(norm):
        candidates.update(forms)
    for candidate in candidates:
        limit = 2 if max(length, _NEAR_MISS_FORMS[candidate]) >= 9 else 1
        if _edit_distance_at_most(norm, candidate, limit):
            return True
    return False


def _near_candidates(norm: str) -> list[tuple[str, list[str]]]:
    found: list[tuple[str, list[str]]] = []
    get = _NEAR_DELETES.get
    forms = get(norm)
    if forms:
        found.append((norm, forms))
    for i in range(len(norm)):
        variant = norm[:i] + norm[i + 1 :]
        forms = get(variant)
        if forms:
            found.append((variant, forms))
    return found


# ---------------------------------------------------------------------------
# Idioms: the only exception to the fail-closed rule (SC-032)
# ---------------------------------------------------------------------------

IDIOMS_BY_LANGUAGE: dict[str, tuple[str, ...]] = {
    "en-IN": (
        "one moment",
        "one minute",
        "one second",
        "one sec",
        "just a moment",
        "just a minute",
        "just a second",
        "just a sec",
        "a moment",
        "wait a moment",
        "wait a minute",
        "wait a second",
        "give me a moment",
        "give me a minute",
        "give me a second",
        "half a minute",
    ),
    "hi-IN": (
        "ek minute",
        "ek second",
        "ek sec",
        "ek pal",
        "ek min",
        "ek moment",
        "एक मिनट",
        "एक सेकंड",
        "एक सेकेंड",
        "एक पल",
    ),
    "te-IN": (
        "okka nimisham",
        "oka nimisham",
        "okka second",
        "oka second",
        "okka sec",
        "okka moment",
        "oka moment",
        "okka kshanam",
        "oka kshanam",
        "ఒక్క నిమిషం",
        "ఒక నిమిషం",
        "ఒక్క సెకను",
        "ఒక్క సెకండ్",
        "ఒక సెకను",
        "ఒక సెకండ్",
        "ఒక్క క్షణం",
        "ఒక క్షణం",
    ),
}


def _build_idiom_index() -> dict[str, list[tuple[tuple[str, ...], str]]]:
    index: dict[str, list[tuple[tuple[str, ...], str]]] = {}
    for language, phrases in IDIOMS_BY_LANGUAGE.items():
        for phrase in phrases:
            parts = tuple(token.norm for token in tokenize(phrase) if token.kind == TOKEN_WORD)
            index.setdefault(parts[0], []).append((parts, language))
    for entries in index.values():
        entries.sort(key=lambda entry: -len(entry[0]))
    return index


_IDIOM_INDEX = _build_idiom_index()


# A duration or callback cue overrides the hold-on idiom (SC-250): "Root canal
# takes one minute" states a duration, "one minute please" asks the caller to hold.
_IDIOM_DURATION_CUES = _norm_set(
    (
        "take",
        "takes",
        "taken",
        "taking",
        "done",
        "complete",
        "completed",
        "completes",
        "finish",
        "finished",
        "finishes",
        "over",
        "lagega",
        "lagegi",
        "lagenge",
        "lagta",
        "lagti",
        "lagte",
        "लगेगा",
        "लगेगी",
        "लगेंगे",
        "लगता",
        "लगती",
        "लगते",
        "padutundi",
        "paduthundi",
        "పడుతుంది",
        "avutundi",
        "avuthundi",
        "అవుతుంది",
        "ayipotundi",
        "ayipothundi",
        "అయిపోతుంది",
        "jayega",
        "jaayega",
        "jaega",
        "जाएगा",
        "जाएगी",
        "जाएंगे",
        "hota",
        "hoti",
        "hote",
        "होता",
        "होती",
        "होते",
    )
)
# The word that puts a duration around a time span: "in one minute", "एक मिनट में",
# "ఒక్క నిమిషం లో". A bare hold-on phrase has neither.
_IDIOM_DURATION_BEFORE = _norm_set(("in", "within"))
_IDIOM_DURATION_AFTER = _norm_set(("mein", "me", "में", "lo", "లో"))


def has_duration_cue(tokens: Iterable[Token]) -> bool:
    """Does the clause state a duration (SC-250)? Then an idiom is not a hold-on phrase."""
    return any(token.kind == TOKEN_WORD and token.norm in _IDIOM_DURATION_CUES for token in tokens)


def _idiom_states_a_duration(tokens: list[Token], start: int, end: int) -> bool:
    """Does this idiom sit in a duration frame ("in one minute", "एक मिनट में")?"""
    if (
        start > 0
        and tokens[start - 1].norm in _IDIOM_DURATION_BEFORE
        and tokens[start].norm in _DETERMINERS_ONE
    ):
        return True
    return end < len(tokens) and tokens[end].norm in _IDIOM_DURATION_AFTER


def _mask_idioms(tokens: list[Token], language: str | None) -> set[int]:
    """Token indices inside hold-on idioms. The caller decides whether to apply them."""
    masked: set[int] = set()
    allowed = None if language is None else {language, "en-IN"}
    n = len(tokens)
    for i, token in enumerate(tokens):
        entries = _IDIOM_INDEX.get(token.norm)
        if not entries:
            continue
        for parts, entry_language in entries:
            if allowed is not None and entry_language not in allowed:
                continue
            end = i + len(parts)
            if end > n:
                continue
            if all(tokens[i + k].norm == parts[k] for k in range(len(parts))):
                if not _idiom_states_a_duration(tokens, i, end):
                    masked.update(range(i, end))
                break
    return masked


# Ordinary "hundred percent" idioms (FR-31): "yes, hundred percent" is not a number
# claim, but "hundred percent discount" and "100% off" are.
_HUNDRED_PERCENT_PHRASES: tuple[tuple[str, ...], ...] = tuple(
    tuple(normalize_word(part) for part in phrase.split(" "))
    for phrase in (
        "hundred percent",
        "hundred per cent",
        "a hundred percent",
        "a hundred per cent",
        "one hundred percent",
        "one hundred per cent",
        "100 percent",
        "100 per cent",
        "100 %",
        "sau percent",
        "sau pratishat",
        "sau feesadi",
        "सौ प्रतिशत",
        "सौ परसेंट",
        "सौ फीसदी",
        "सौ फ़ीसदी",
        "vanda shaatam",
        "vanda satam",
        "vanda shatam",
        "vanda percent",
        "వంద శాతం",
    )
)
_HUNDRED_PERCENT_FIRST_WORDS = frozenset(phrase[0] for phrase in _HUNDRED_PERCENT_PHRASES)
_PERCENT_CLAIM_WORDS = _norm_set(
    (
        "discount",
        "discounts",
        "off",
        "cashback",
        "refund",
        "waiver",
        "free",
        "concession",
        "rebate",
        "छूट",
        "डिस्काउंट",
        "रियायत",
        "मुफ्त",
        "फ्री",
        "chhoot",
        "muft",
        "డిస్కౌంట్",
        "తగ్గింపు",
        "రాయితీ",
        "ఉచితం",
        "taggimpu",
        "uchitam",
    )
)


def _hundred_percent_idiom_end(tokens: list[Token], i: int) -> int | None:
    """The end of a "hundred percent" idiom at token i, or None if a claim word is close by."""
    if tokens[i].norm not in _HUNDRED_PERCENT_FIRST_WORDS:
        return None
    for phrase in _HUNDRED_PERCENT_PHRASES:
        end = i + len(phrase)
        if end > len(tokens) or any(tokens[i + k].norm != word for k, word in enumerate(phrase)):
            continue
        for k in range(i, min(end + 3, len(tokens))):
            if tokens[k].norm in _PERCENT_CLAIM_WORDS:
                return None
        if i > 0 and tokens[i - 1].norm in _PERCENT_CLAIM_WORDS:
            return None
        return end
    return None


# ---------------------------------------------------------------------------
# Finding expressions
# ---------------------------------------------------------------------------

_HELP_CUES = _norm_set(
    (
        "help",
        "assist",
        "helping",
        "madad",
        "मदद",
        "sahayam",
        "సహాయం",
        "సాయం",
        "sayam",
        "sahayata",
        "सहायता",
        "thanks",
        "thank",
        "धन्यवाद",
        "ధన్యవాదాలు",
        "dhanyavaad",
        "dhanyavadalu",
        "calling",
        "how",
        "kaise",
        "kaisa",
        "kaisi",
        "कैसे",
        "कैसा",
        "कैसी",
        "ela",
        "ఎలా",
    )
)


class _Group(NamedTuple):
    value: Number
    start_index: int
    end_index: int
    has_multiplier: bool
    digits: str | None


_POINT_WORDS = _norm_set(("point", "पॉइंट", "प्वाइंट", "दशमलव", "పాయింట్", "పాయింటు"))


def _decimal_digit_words(tokens: list[Token], i: int, skip: set[int]) -> tuple[Fraction, int] | None:
    """Digit words after "point" as a fraction: "two" -> 1/5, "five" -> 1/2.

    Returns the fraction and the index after the digits, or None when no digit
    word follows, so the caller fails closed instead of composing a wrong number.
    """
    digits = ""
    j = i
    while j < len(tokens) and j not in skip and tokens[j].kind == TOKEN_WORD:
        morphs = _token_morphs(tokens[j].norm)
        if morphs is None or len(morphs) != 1 or morphs[0][0] != _CARD:
            break
        value = morphs[0][1]
        if not isinstance(value, int) or not 0 <= value <= 9:
            break
        digits += str(value)
        j += 1
    if not digits:
        return None
    return Fraction(int(digits), 10 ** len(digits)), j


def _is_scale_or_unit_after_half(token: Token) -> bool:
    """Does "half" here continue a number ("four and half thousand", "two and half hours")?"""
    if token.norm in _DURATION_UNITS or _canonical_unit(token.norm) in _CURRENCY_WORDS:
        return True
    morphs = _token_morphs(token.norm)
    return bool(morphs and morphs[0][0] in (_HUND, _THOU, _LAKH, _MILLION, _CRORE, _BILLION))


def _parse_cardinal(
    tokens: list[Token], i: int, skip: set[int], *, allow_leading_article: bool
) -> _Group | None:
    """Parse the longest cardinal number starting at token i."""
    n = len(tokens)
    j = i
    state: _State = _START
    consumed = False
    digit_string: str | None = ""  # the literal digits of digit-blob tokens
    blob_only = True  # False once a number word has been consumed
    used_multiplier = False

    # Leading article before a multiplier: "a hundred", "a lakh".
    if allow_leading_article and tokens[i].norm in ("a", "an") and i + 1 < n and (i + 1) not in skip:
        next_morphs = _token_morphs(tokens[i + 1].norm)
        if next_morphs and next_morphs[0][0] in (_HUND, _THOU, _LAKH, _CRORE, _MILLION, _BILLION):
            state = _feed(state, _CARD, 1) or state
            blob_only = False
            j = i + 1
            consumed = True

    while j < n:
        if j in skip:
            break
        token = tokens[j]
        if token.kind == TOKEN_NUMBER:
            blob = _interpret_blob(token.norm)
            if blob.kind != "plain":
                break
            assert blob.value is not None
            next_state = _feed(state, _CARD, blob.value)
            if next_state is None:
                # A digit blob after a group: 2 hazaar 400.
                break
            state = next_state
            consumed = True
            if digit_string is not None and not isinstance(blob.value, Fraction) and not blob.multiplied:
                digit_string += token.norm.replace(",", "")
            else:
                digit_string = None
            j += 1
            if blob.multiplied:
                used_multiplier = True
                break
            continue

        if token.kind == TOKEN_SYMBOL:
            if token.text in ("-", "\u2013") and consumed and j + 1 < n and (j + 1) not in skip:
                # A hyphen joins a compound only if composition continues validly.
                next_token = tokens[j + 1]
                candidate = _candidate_state(state, next_token)
                if candidate is not None:
                    j += 1
                    continue
            break

        # "one point two lakh", "four point five thousand": spoken decimals.
        if (
            token.norm in _POINT_WORDS
            and consumed
            and state.stage in (_STAGE_CARD, _STAGE_TENS)
            and isinstance(state.current, int)
            and state.current < 100
        ):
            fraction_digits = _decimal_digit_words(tokens, j + 1, skip)
            if fraction_digits is None:
                break
            decimal_value, after_decimals = fraction_digits
            state = state._replace(current=state.current + decimal_value, stage=_STAGE_CARD)
            j = after_decimals
            blob_only = False
            continue

        morphs = _token_morphs(token.norm)
        if morphs is None:
            break

        # Handle "and" connector: allowed only inside a number.
        if morphs[0][0] == _AND:
            if not consumed or state.stage not in (_STAGE_HUNDRED, _STAGE_GROUP, _STAGE_CARD, _STAGE_TENS):
                break
            look = j + 1
            # "one and a half", and the short form "four and half thousand".
            half_index = None
            if (
                look + 1 < n
                and tokens[look].norm in ("a", "an")
                and tokens[look + 1].norm in ("half", "quarter")
                and state.stage in (_STAGE_CARD, _STAGE_TENS, _STAGE_GROUP, _STAGE_HUNDRED)
            ):
                half_index = look + 1
            elif (
                look < n
                and tokens[look].norm in ("half", "quarter")
                and state.stage in (_STAGE_CARD, _STAGE_TENS)
                and look + 1 < n
                and _is_scale_or_unit_after_half(tokens[look + 1])
            ):
                half_index = look
            if half_index is not None:
                fraction = Fraction(1, 2) if tokens[half_index].norm == "half" else Fraction(1, 4)
                current = state.current or 0
                state = state._replace(current=current + fraction, stage=_STAGE_CARD, add_fraction=None)
                j = half_index + 1
                blob_only = False
                continue
            # "and" joins only if the number continues validly after it; otherwise
            # the group ends here and the numbers on either side stand alone.
            if (
                look < n
                and look not in skip
                and state.stage in (_STAGE_HUNDRED, _STAGE_GROUP)
                and _candidate_state(state, tokens[look]) is not None
            ):
                j = look
                blob_only = False
                continue
            break

        # Try to feed all morphs of this (possibly fused) token atomically.
        trial = _feed_all(state, morphs)
        if trial is None:
            break
        state = trial
        consumed = True
        if any(category >= _HUND and category != _AND for category, _ in morphs):
            used_multiplier = True
        blob_only = False
        j += 1

        # "half a lakh", "half an hour": after a fraction card, skip an article.
        if (
            j < n
            and tokens[j].norm in ("a", "an")
            and state.stage == _STAGE_CARD
            and isinstance(state.current, Fraction)
            and j + 1 < n
            and j + 1 not in skip
        ):
            following = tokens[j + 1].norm
            following_morphs = _token_morphs(following)
            if (
                following_morphs and following_morphs[0][0] >= _HUND and following_morphs[0][0] != _AND
            ) or following in _DURATION_UNITS:
                j += 1
        if (
            j < n
            and tokens[j].kind == TOKEN_WORD
            and tokens[j].norm in _ADD_FRACTIONS
            and state.stage != _STAGE_START
        ):
            break

    # "sava ghanta", "paune ghante": a fraction word directly before a unit means one.
    if (
        consumed
        and state.add_fraction is not None
        and j < n
        and j not in skip
        and (is_time_unit(tokens[j].norm) or _canonical_unit(tokens[j].norm) in _CURRENCY_WORDS)
    ):
        state = _feed(state, _CARD, 1) or state
        blob_only = False
    if not consumed:
        return None
    value = _finish(state)
    if value is None:
        return None
    digits: str | None
    if used_multiplier or not isinstance(value, int):
        digits = None
    elif blob_only and digit_string:
        digits = digit_string
    else:
        digits = str(value)
    return _Group(value, i, j, used_multiplier, digits)


def _parse_doubled_digit(tokens: list[Token], i: int, skip: set[int]) -> _Group | None:
    """Parse 'double five' or 'triple nine' as a digit group (phone read-outs)."""
    n = len(tokens)
    if i + 1 >= n or (i + 1) in skip:
        return None
    repeat = _DIGIT_DOUBLERS.get(tokens[i].norm)
    if repeat is None:
        return None
    morphs = _token_morphs(tokens[i + 1].norm)
    if not morphs or len(morphs) != 1 or morphs[0][0] != _CARD:
        return None
    digit = morphs[0][1]
    if not isinstance(digit, int) or not 0 <= digit <= 9:
        return None
    digits = str(digit) * repeat
    return _Group(int(digits), i, i + 2, False, digits)


def _candidate_state(state: _State, token: Token) -> _State | None:
    """Would feeding this token keep the composition valid?"""
    if token.kind == TOKEN_NUMBER:
        blob = _interpret_blob(token.norm)
        if blob.kind == "plain" and blob.value is not None:
            return _feed(state, _CARD, blob.value)
        return None
    morphs = _token_morphs(token.norm)
    if morphs is None:
        return None
    return _feed_all(state, morphs)


def _is_numeric_context(token: Token | None) -> bool:
    """True if a neighbouring token makes an ambiguous number word numeric."""
    if token is None:
        return False
    if token.kind == TOKEN_NUMBER:
        return True
    norm = token.norm
    if norm in _CURRENCY_WORDS or norm in _PERCENT_WORDS or norm in _CLOCK_WORDS or norm in _DURATION_UNITS:
        return True
    if norm in _DATE_ORDINAL_WORDS or norm in _PAISE_WORDS or norm in _MONTHS:
        return True
    morphs = _token_morphs(norm)
    if morphs and morphs[0][0] != _AND:
        return norm not in _CONTEXT_REQUIRED and norm not in _DETERMINERS_ONE
    return False


# SC-248: in a clause that names an item or has a price cue, a context word sitting
# where a price would sit is a number. These frames decide "where a price would
# sit", so "doctor ke saath" (with the doctor) and "we do root canals" stay words
# while "sirf das ka hai" and "padi matrame" count as numbers.
_PRICE_FRAME_BEFORE = _norm_set(("sirf", "only", "just", "keval", "केवल", "सिर्फ", "मात्र"))
_PRICE_FRAME_AFTER = _norm_set(
    (
        "matrame",
        "maatrame",
        "mathrame",
        "matram",
        "మాత్రమే",
        "మాత్రం",
        "only",
        "avutundi",
        "avuthundi",
        "అవుతుంది",
        "అవుతాయి",
        "padutundi",
    )
)
_PRICE_FRAME_GENITIVE = _norm_set(("ka", "की", "का", "ke", "के"))
_PRICE_FRAME_COPULA = _norm_set(("hai", "hain", "है", "हैं", "hoga", "होगा", "padega", "padta", "lagega"))
_NOT_A_NUMBER_BEFORE = _norm_set(("doctor", "dr", "डॉक्टर", "mere", "tumhare"))
# "ke saath" and "aapke saath" mean "with", not 60.
_SAATH_FORMS = _norm_set(("saath", "sath"))
_SAATH_POSTPOSITION_BEFORE = _norm_set(("ke", "ki", "के", "की", "aapke", "aapki", "unke", "unki"))


def _context_word_is_a_number(tokens: list[Token], index: int) -> bool:
    """SC-248: does this ambiguous word sit where a price would?"""
    previous = _previous_token(tokens, index)
    following = _next_token(tokens, index + 1)
    if previous is not None and previous.norm in _NOT_A_NUMBER_BEFORE:
        return False
    if (
        previous is not None
        and tokens[index].norm in _SAATH_FORMS
        and previous.norm in _SAATH_POSTPOSITION_BEFORE
    ):
        return False
    if previous is not None and previous.norm in _PRICE_FRAME_BEFORE:
        return True
    if following is None:
        return False
    if following.norm in _PRICE_FRAME_AFTER:
        return True
    return (
        following.norm in _PRICE_FRAME_GENITIVE
        and index + 2 < len(tokens)
        and tokens[index + 2].norm in _PRICE_FRAME_COPULA
    )


# Cues that a clause is about money, so a context word in it is read as a price (SC-248).
_PRICE_CUE_WORDS = _norm_set(
    (
        "price",
        "prices",
        "cost",
        "costs",
        "fee",
        "fees",
        "charge",
        "charges",
        "amount",
        "rate",
        "rates",
        "ధర",
        "ధరలు",
        "ఖర్చు",
        "ఫీజు",
        "ఛార్జ్",
        "ఛార్జీ",
        "ఛార్జీలు",
        "charji",
        "dhara",
        "kharchu",
        "feeju",
        "दाम",
        "कीमत",
        "फीस",
        "खर्च",
        "चार्ज",
        "शुल्क",
        "kharcha",
        "keemat",
        "qeemat",
        "dam",
    )
)


def has_price_cue(tokens: Iterable[Token]) -> bool:
    """Does the clause carry a money word or a rupee sign?"""
    for token in tokens:
        if token.text == "₹" or token.norm in _CURRENCY_WORDS or token.norm in _PRICE_CUE_WORDS:
            return True
    return False


def _previous_token(tokens: list[Token], index: int) -> Token | None:
    return tokens[index - 1] if index > 0 else None


def _next_token(tokens: list[Token], index: int) -> Token | None:
    return tokens[index] if index < len(tokens) else None


def _approximation_before(tokens: list[Token], index: int) -> bool:
    """Is there an approximation cue immediately before the number at index?"""
    previous = _previous_token(tokens, index)
    if previous is None:
        return False
    if previous.norm in _APPROX_BEFORE:
        return True
    return bool(previous.norm == "to" and index >= 2 and tokens[index - 2].norm == "close")


def _approximation_after(tokens: list[Token], index: int) -> bool:
    """Is there an approximation cue immediately after a number ending before index?"""
    following = _next_token(tokens, index)
    if following is None:
        return False
    if following.norm in _APPROX_AFTER:
        return True
    if following.norm == "or" and index + 1 < len(tokens) and tokens[index + 1].norm == "so":
        return True
    if following.text == "-" and index + 1 < len(tokens) and tokens[index + 1].norm == "ish":
        return True
    return bool(
        following.norm in ("ke", "के", "ki", "की")
        and index + 1 < len(tokens)
        and tokens[index + 1].norm in _APPROX_AFTER
    )


def _make(
    tokens: list[Token],
    text: str,
    value: Number | str | None,
    kind: NumberKind,
    first: int,
    last: int,
    *,
    detail: str | None = None,
    meridiem_known: bool = True,
    digits: str | None = None,
    alternate_clock: str | None = None,
) -> NumberExpression:
    start = tokens[first].start
    end = tokens[last - 1].end
    return NumberExpression(
        value,
        kind,
        start,
        end,
        text[start:end],
        first,
        last,
        detail=detail,
        meridiem_known=meridiem_known,
        digits=digits,
        alternate_clock=alternate_clock,
    )


def _hours_and_minutes(tokens: list[Token], index: int, skip: set[int]) -> tuple[int, int] | None:
    """Minutes spoken right after an hour word: "గంటలు అర", "గంటలు పది నిమిషాలు".

    Returns (minutes, index just past them), or None.
    """
    if index >= len(tokens) or index in skip:
        return None
    fraction_minutes = _MINUTE_FRACTION_WORDS.get(tokens[index].norm)
    if fraction_minutes is not None:
        return fraction_minutes, index + 1
    group = _parse_cardinal(tokens, index, skip, allow_leading_article=False)
    if (
        group is None
        or not isinstance(group.value, int)
        or not 0 <= group.value <= 59
        or group.end_index >= len(tokens)
    ):
        return None
    if _DURATION_UNITS.get(_canonical_unit(tokens[group.end_index].norm)) != 1:
        return None
    return group.value, group.end_index + 1


def _classify(
    tokens: list[Token], text: str, group: _Group, skip: set[int], language: str | None
) -> tuple[NumberExpression | None, int]:
    """Attach units to a parsed number group and decide its kind."""
    n = len(tokens)
    first, j = group.start_index, group.end_index
    value = group.value

    following = _next_token(tokens, j)
    previous = _previous_token(tokens, first)
    # Unit words may carry a fused Telugu case suffix: రూపాయలకు, గంటలో.
    following_unit = _canonical_unit(following.norm) if following is not None else ""

    # "paanch so rupaye": a common misspelling of "sau". Spoken for a price it is a
    # number word that cannot be composed, so the expression is unknown (SC-248).
    if (
        following is not None
        and following.norm in _HUNDRED_MISSPELLINGS
        and isinstance(value, int)
        and 0 < value < 100
        and j + 1 < n
        and _is_numeric_context(tokens[j + 1])
    ):
        return (
            _make(
                tokens,
                text,
                None,
                NumberKind.UNKNOWN,
                first,
                j + 2,
                detail="NUMERIC_WORD_BESIDE_NUMBER",
            ),
            j + 2,
        )

    # Percent.
    if following is not None and (following.text == "%" or following_unit in _PERCENT_WORDS):
        return _make(tokens, text, value, NumberKind.PERCENT, first, j + 1), j + 1
    if following is not None and following.norm == "per" and j + 1 < n and tokens[j + 1].norm == "cent":
        return _make(tokens, text, value, NumberKind.PERCENT, first, j + 2), j + 2

    # Currency after the number.
    if following is not None and (following_unit in _CURRENCY_WORDS or following.text == "₹"):
        return _make(tokens, text, value, NumberKind.CURRENCY, first, j + 1), j + 1
    if following is not None and following_unit in _PAISE_WORDS:
        return _make(tokens, text, Fraction(value) / 100, NumberKind.CURRENCY, first, j + 1), j + 1
    if following is not None and following.text == "/" and j + 1 < n and tokens[j + 1].text == "-":
        return _make(tokens, text, value, NumberKind.CURRENCY, first, j + 2), j + 2

    # Currency before the number: ₹500, Rs. 500, rupees five hundred.
    if previous is not None:
        if previous.text == "₹" or previous.norm in _CURRENCY_WORDS:
            return _make(tokens, text, value, NumberKind.CURRENCY, first - 1, j), j
        if previous.text == "." and first >= 2 and tokens[first - 2].norm in _CURRENCY_WORDS:
            return _make(tokens, text, value, NumberKind.CURRENCY, first - 2, j), j

    # Clock times with an explicit marker.
    meridiem, after_meridiem = _meridiem_after(tokens, j)
    dotted = _dotted_time(tokens, first, j)
    if dotted is not None and (
        meridiem is not None or (following is not None and following_unit in _CLOCK_WORDS)
    ):
        # "10.30 am" and "10.30 baje" are hours and minutes, not a decimal.
        hour, minute = dotted
        if meridiem is not None:
            return (
                _make(
                    tokens,
                    text,
                    _to_clock(hour, minute, meridiem),
                    NumberKind.CLOCK_TIME,
                    first,
                    after_meridiem,
                ),
                after_meridiem,
            )
        spoken = _TIME_OF_DAY.get(previous.norm) if previous is not None else None
        if spoken is not None:
            return _make(
                tokens, text, _to_clock(hour, minute, spoken), NumberKind.CLOCK_TIME, first, j + 1
            ), j + 1
        return (
            _make(
                tokens,
                text,
                f"{hour:02d}:{minute:02d}",
                NumberKind.CLOCK_TIME,
                first,
                j + 1,
                meridiem_known=False,
            ),
            j + 1,
        )
    if meridiem is None and following is not None and following_unit in _CLOCK_WORDS:
        spoken_meridiem = None
        if previous is not None and previous.norm in _TIME_OF_DAY:
            spoken_meridiem = _TIME_OF_DAY[previous.norm]
        elif j + 1 < n and tokens[j + 1].norm in _TIME_OF_DAY:
            # "नौ बजे रात", "9 baje subah": the time of day can follow the clock word.
            spoken_meridiem = _TIME_OF_DAY[tokens[j + 1].norm]
        if following_unit in _BAJKAR_WORDS and isinstance(value, int) and 1 <= value <= 12:
            # "पांच बजकर दस मिनट" is 5:10.
            composite = _hours_and_minutes(tokens, j + 1, skip)
            if composite is not None:
                minutes, end = composite
                if spoken_meridiem is not None:
                    return _make(
                        tokens,
                        text,
                        _to_clock(value, minutes, spoken_meridiem),
                        NumberKind.CLOCK_TIME,
                        first,
                        end,
                    ), end
                return _make(
                    tokens,
                    text,
                    f"{value:02d}:{minutes:02d}",
                    NumberKind.CLOCK_TIME,
                    first,
                    end,
                    meridiem_known=False,
                ), end
        clock_value, known = _clock_expression(value, spoken_meridiem)
        if clock_value is None:
            return (
                _make(tokens, text, None, NumberKind.UNKNOWN, first, j + 1, detail="UNPARSEABLE_TIME"),
                j + 1,
            )
        return _make(
            tokens, text, clock_value, NumberKind.CLOCK_TIME, first, j + 1, meridiem_known=known
        ), j + 1
    if meridiem is not None:
        clock_value, known = _clock_expression(value, meridiem)
        if clock_value is None:
            return (
                _make(
                    tokens, text, None, NumberKind.UNKNOWN, first, after_meridiem, detail="UNPARSEABLE_TIME"
                ),
                after_meridiem,
            )
        return _make(
            tokens, text, clock_value, NumberKind.CLOCK_TIME, first, after_meridiem, meridiem_known=known
        ), after_meridiem
    if (
        following is not None
        and following_unit in _DURATION_UNITS
        and _DURATION_UNITS[following_unit] == 60
        and previous is not None
        and previous.norm in _TIME_OF_DAY
    ):
        # "సాయంత్రం ఐదు గంటలు" is a clock time, not five hours.
        if isinstance(value, int) and 1 <= value <= 12:
            composite = _hours_and_minutes(tokens, j + 1, skip)
            if composite is not None:
                minutes, end = composite
                return _make(
                    tokens,
                    text,
                    _to_clock(value, minutes, _TIME_OF_DAY[previous.norm]),
                    NumberKind.CLOCK_TIME,
                    first,
                    end,
                ), end
        clock_value, known = _clock_expression(value, _TIME_OF_DAY[previous.norm])
        if clock_value is not None:
            return _make(
                tokens, text, clock_value, NumberKind.CLOCK_TIME, first, j + 1, meridiem_known=known
            ), j + 1

    # Durations.
    if following is not None and following_unit in _DURATION_UNITS:
        per_unit = _DURATION_UNITS[following_unit]
        if per_unit is None:
            return (
                _make(
                    tokens, text, None, NumberKind.UNKNOWN, first, j + 1, detail="DURATION_IN_MONTHS_OR_YEARS"
                ),
                j + 1,
            )
        if per_unit == 60 and isinstance(value, int):
            # "2 hours 30 minutes" is one duration. In Telugu the same words also
            # state a clock time, so "ఆరు గంటలు పది నిమిషాలు" may be declared as 6:10.
            composite = _hours_and_minutes(tokens, j + 1, skip)
            if composite is not None:
                minutes, end = composite
                alternate = (
                    f"{value:02d}:{minutes:02d}"
                    if following_unit in _TE_HOUR_UNITS and 1 <= value <= 12
                    else None
                )
                return _make(
                    tokens,
                    text,
                    value * 60 + minutes,
                    NumberKind.DURATION,
                    first,
                    end,
                    alternate_clock=alternate,
                ), end
        return _make(tokens, text, value * per_unit, NumberKind.DURATION, first, j + 1), j + 1

    # Dates by month name or ordinal words.
    if following is not None and following.norm in _DATE_ORDINAL_WORDS:
        return _make(tokens, text, f"--xx-{int(value):02d}", NumberKind.DATE, first, j + 1), j + 1
    if (
        following is not None
        and following.norm in ("వ",)
        and j + 1 < n
        and tokens[j + 1].norm in _DATE_ORDINAL_WORDS
    ):
        return _make(tokens, text, f"--xx-{int(value):02d}", NumberKind.DATE, first, j + 2), j + 2
    if following is not None and following.norm in _MONTHS and isinstance(value, int) and 1 <= value <= 31:
        month = _MONTHS[following.norm]
        year_index = j + 1
        if (
            year_index < n
            and tokens[year_index].kind == TOKEN_NUMBER
            and re.fullmatch(r"\d{4}", tokens[year_index].norm)
        ):
            year = int(tokens[year_index].norm)
            return (
                _make(
                    tokens,
                    text,
                    f"{year:04d}-{month:02d}-{value:02d}",
                    NumberKind.DATE,
                    first,
                    year_index + 1,
                ),
                year_index + 1,
            )
        return _make(tokens, text, f"--{month:02d}-{value:02d}", NumberKind.DATE, first, j + 1), j + 1
    if previous is not None and previous.norm in _MONTHS and isinstance(value, int) and 1 <= value <= 31:
        month = _MONTHS[previous.norm]
        return _make(tokens, text, f"--{month:02d}-{value:02d}", NumberKind.DATE, first - 1, j), j

    # A time of day immediately before: "morning 10", "udayam 9".
    if previous is not None and previous.norm in _TIME_OF_DAY:
        clock_value, known = _clock_expression(value, _TIME_OF_DAY[previous.norm])
        if clock_value is not None:
            return _make(
                tokens, text, clock_value, NumberKind.CLOCK_TIME, first - 1, j, meridiem_known=known
            ), j

    # A long digit string with no unit is a phone number.
    if (
        j - first == 1
        and tokens[first].kind == TOKEN_NUMBER
        and tokens[first].norm.isdigit()
        and len(tokens[first].norm) >= 10
    ):
        digits = tokens[first].norm
        return _make(tokens, text, digits, NumberKind.PHONE, first, j, digits=digits), j

    # Default.
    return _make(tokens, text, value, NumberKind.COUNT, first, j), j


def _single_word_ignored(
    tokens: list[Token], group: _Group, expression: NumberExpression, price_context: bool
) -> bool:
    """True if a bare single word reading as a number should not count as one."""
    if expression.kind is not NumberKind.COUNT or group.end_index - group.start_index != 1:
        return False
    token = tokens[group.start_index]
    if token.norm in _DETERMINERS_ONE and group.value == 1:
        return True
    if token.norm in _CONTEXT_REQUIRED:
        if price_context and _context_word_is_a_number(tokens, group.start_index):
            return False
        previous = _previous_token(tokens, group.start_index)
        following = _next_token(tokens, group.end_index)
        return not (_is_numeric_context(previous) or _is_numeric_context(following))
    return False


_BLOB_DOTTED_TIME = re.compile(r"(\d{1,2})\.(\d{2})")


def _dotted_time(tokens: list[Token], first: int, end: int) -> tuple[int, int] | None:
    """Read a single digit token like "10.30" as (hour, minute), if it can be one."""
    if end - first != 1 or tokens[first].kind != TOKEN_NUMBER:
        return None
    match = _BLOB_DOTTED_TIME.fullmatch(tokens[first].norm)
    if match is None:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour == 0 or hour > 12 or minute > 59:
        return None
    return hour, minute


def _clock_from_words(tokens: list[Token], i: int, skip: set[int]) -> tuple[str, bool, int] | None:
    """Parse 'ten thirty AM', 'half past nine', 'quarter to ten' shapes."""
    n = len(tokens)
    norm = tokens[i].norm
    # half past N, quarter past N, quarter to N
    if norm in ("half", "quarter") and i + 2 < n and tokens[i + 1].norm in ("past", "to"):
        group = _parse_cardinal(tokens, i + 2, skip, allow_leading_article=False)
        if group is not None and isinstance(group.value, int) and 1 <= group.value <= 12:
            minutes = 30 if norm == "half" else 15
            hour = group.value
            if tokens[i + 1].norm == "to":
                if norm != "quarter":
                    return None
                hour = hour - 1 if hour > 1 else 12
                minutes = 45
            meridiem, end = _meridiem_after(tokens, group.end_index)
            if meridiem is not None:
                return _to_clock(hour, minutes, meridiem), True, end
            return f"{hour:02d}:{minutes:02d}", False, group.end_index
    # N MM AM / N MM baje in words.
    first = _parse_cardinal(tokens, i, skip, allow_leading_article=False)
    if (
        first is None
        or not isinstance(first.value, int)
        or not 1 <= first.value <= 12
        or first.has_multiplier
    ):
        return None
    if first.end_index >= n or first.end_index in skip:
        return None
    second = _parse_cardinal(tokens, first.end_index, skip, allow_leading_article=False)
    if (
        second is None
        or not isinstance(second.value, int)
        or not 0 <= second.value <= 59
        or second.has_multiplier
    ):
        return None
    if tokens[first.start_index].kind == TOKEN_NUMBER and tokens[first.end_index].kind == TOKEN_NUMBER:
        # Digits such as "9 30": require the meridiem; handled below as well.
        pass
    meridiem, end = _meridiem_after(tokens, second.end_index)
    if meridiem is not None:
        return _to_clock(first.value, second.value, meridiem), True, end
    following = _next_token(tokens, second.end_index)
    if following is not None and following.norm in _CLOCK_WORDS:
        return f"{first.value:02d}:{second.value:02d}", False, second.end_index + 1
    return None


def find_numbers(
    text: str,
    *,
    tokens: list[Token] | None = None,
    masked: Iterable[int] = (),
    language: str | None = None,
    price_context: bool = False,
    address_units: frozenset[str] = frozenset(),
    idioms: bool = True,
) -> list[NumberExpression]:
    """Return every numeric expression in ``text``, in span order.

    ``masked`` token indices are skipped (item-name spans). ``language`` selects
    the per-language idiom allow-list; the English list always applies, and with
    ``language=None`` all idioms apply. ``idioms=False`` turns the hold-on idiom
    mask off when the clause has a duration or callback cue (SC-250).

    ``price_context`` says the clause names an item or carries a price cue, so an
    ambiguous word in a price position counts as a number (SC-248).

    ``address_units`` holds the door numbers and hyphenated runs of the cited
    address (SC-251, FR-31). A date-shaped or range-shaped token equal to one of
    them is read as that address, not as a date or a price range.
    """
    toks = tokens if tokens is not None else tokenize(text)
    n = len(toks)
    skip = set(masked)
    if idioms:
        skip.update(_mask_idioms(toks, language))
    results: list[NumberExpression] = []
    beside_currency = _indices_beside_currency(toks)
    i = 0

    while i < n:
        if i in skip:
            i += 1
            continue
        token = toks[i]

        # A cited door number (SC-251). Plain digits are not typed here: a bare 500
        # must not become an address just because the address contains 500 (FR-31).
        if token.kind == TOKEN_NUMBER and token.norm in address_units and not token.norm.isdigit():
            results.append(_make(toks, text, token.norm, NumberKind.ADDRESS, i, i + 1))
            i += 1
            continue

        # The "hundred percent" idiom (FR-31).
        if token.kind != TOKEN_SYMBOL:
            idiom_end = _hundred_percent_idiom_end(toks, i)
            if idiom_end is not None:
                i = idiom_end
                continue

        # Fraction glyphs and other non-decimal numeric characters.
        if token.kind == TOKEN_SYMBOL:
            if token.text == "₹":
                following = _next_token(toks, i + 1)
                if following is None or not (
                    following.kind == TOKEN_NUMBER or _token_morphs(following.norm) is not None
                ):
                    results.append(
                        _make(toks, text, None, NumberKind.UNKNOWN, i, i + 1, detail="CURRENCY_NO_AMOUNT")
                    )
                i += 1
                continue
            if token.text.isnumeric():
                results.append(_make(toks, text, None, NumberKind.UNKNOWN, i, i + 1, detail="NUMERIC_SYMBOL"))
            i += 1
            continue

        if token.kind == TOKEN_WORD:
            # Weekday sets (SC-249): "Mon to Sat", "सोमवार से शनिवार", "every day", "weekends".
            day_set = _weekday_set_at(toks, i) if token.norm in _DAY_SET_STARTERS else None
            if day_set is not None:
                set_value, set_end = day_set
                results.append(_make(toks, text, set_value, NumberKind.DATE, i, set_end))
                i = set_end
                continue

            # Date words stand alone.
            weekday = _WEEKDAYS.get(token.norm)
            if weekday is not None:
                results.append(_make(toks, text, weekday, NumberKind.DATE, i, i + 1))
                i += 1
                continue

            # Ordinal words are dates in a date frame (SC-249, RT-15).
            ordinal = _ordinal_date_at(toks, i) if token.norm in _ORDINAL_STARTERS else None
            if ordinal is not None:
                ordinal_value, ordinal_start, ordinal_end = ordinal
                results.append(_make(toks, text, ordinal_value, NumberKind.DATE, ordinal_start, ordinal_end))
                i = ordinal_end
                continue

            # "a couple of hours", "kuch din", "konni rojulu" (SC-260).
            vague = _vague_duration_end(toks, i) if token.norm in _VAGUE_QUANTITY_WORDS else None
            if vague is not None:
                results.append(_make(toks, text, None, NumberKind.UNKNOWN, i, vague, detail="VAGUE_DURATION"))
                i = vague
                continue
            relative = _relative_day(toks, i)
            if relative is not None:
                value, end = relative
                results.append(_make(toks, text, value, NumberKind.DATE, i, end))
                i = end
                continue
            if token.norm == "noon":
                results.append(_make(toks, text, "12:00", NumberKind.CLOCK_TIME, i, i + 1))
                i += 1
                continue
            if token.norm == "midnight":
                results.append(_make(toks, text, "00:00", NumberKind.CLOCK_TIME, i, i + 1))
                i += 1
                continue

            month_after = None
            if token.norm in _MONTHS and i + 1 < n and toks[i + 1].kind == TOKEN_NUMBER:
                month_after = _MONTHS[token.norm]
                # "may take 5 minutes" reads the month word as a verb: a unit after
                # the number means this is not a date.
                if i + 2 < n and is_time_unit(toks[i + 2].norm):
                    month_after = None
            if month_after is not None:
                blob = _interpret_blob(toks[i + 1].norm)
                day_value: Number | None = None
                if blob.kind == "plain":
                    day_value = blob.value
                elif blob.kind == "expr" and blob.expr_kind is NumberKind.COUNT:
                    day_value = blob.expr_value  # type: ignore[assignment]
                if isinstance(day_value, int) and 1 <= day_value <= 31:
                    results.append(
                        _make(toks, text, f"--{month_after:02d}-{day_value:02d}", NumberKind.DATE, i, i + 2)
                    )
                    i += 2
                    continue

            # Fused duration words.
            fused_duration = _FUSED_DURATIONS.get(token.norm)
            if fused_duration is not None:
                results.append(_make(toks, text, fused_duration, NumberKind.DURATION, i, i + 1))
                i += 1
                continue

            # Telugu "at N o'clock" words: పదింటికి, ఐదింటికి, padintiki.
            clock_hour = _TE_CLOCK_HOURS.get(token.norm)
            if clock_hour is not None:
                previous = _previous_token(toks, i)
                spoken_meridiem = _TIME_OF_DAY.get(previous.norm) if previous is not None else None
                clock_value, known = _clock_expression(clock_hour, spoken_meridiem)
                results.append(
                    _apply_approximation(
                        toks,
                        text,
                        _make(toks, text, clock_value, NumberKind.CLOCK_TIME, i, i + 1, meridiem_known=known),
                    )
                )
                i += 1
                continue

            # Article forms: "an hour", "a minute", "a lakh rupees".
            if token.norm in ("a", "an") and i + 1 < n and (i + 1) not in skip:
                following_norm = toks[i + 1].norm
                if following_norm in _DURATION_UNITS and _DURATION_UNITS[following_norm] is not None:
                    assert _DURATION_UNITS[following_norm] is not None
                    results.append(
                        _make(toks, text, _DURATION_UNITS[following_norm], NumberKind.DURATION, i, i + 2)
                    )
                    i += 2
                    continue
                morphs = _token_morphs(following_norm)
                if not (morphs and morphs[0][0] in (_HUND, _THOU, _LAKH, _CRORE, _MILLION, _BILLION)):
                    i += 1
                    continue
            elif token.norm in ("a", "an"):
                i += 1
                continue

        started = _start_of_number(toks, i)
        if not started and token.norm not in ("half", "quarter"):
            if token.kind == TOKEN_WORD and is_near_miss(token.norm):
                results.append(_make(toks, text, None, NumberKind.UNKNOWN, i, i + 1, detail="NEAR_MISS"))
            elif token.kind == TOKEN_WORD and i in beside_currency and _has_number_stem(token.norm):
                # "hazaaron rupaye", "paanchso rupaye": a number word that cannot be read (RT-10).
                results.append(
                    _make(toks, text, None, NumberKind.UNKNOWN, i, i + 1, detail="NUMERIC_WORD_BESIDE_NUMBER")
                )
            i += 1
            continue

        # Compound clock forms: "ten thirty AM", "half past nine".
        clock_form = _clock_from_words(toks, i, skip)
        if clock_form is not None:
            value, known, end = clock_form
            results.append(_make(toks, text, value, NumberKind.CLOCK_TIME, i, end, meridiem_known=known))
            i = end
            continue

        if not started:
            i += 1
            continue

        i = _consume_number_run(toks, text, i, skip, results, language, price_context)

    _suppress_helpful_today(results, toks)
    return results


def _weekday_value(norm: str) -> str | None:
    return _WEEKDAYS.get(norm) or _WEEKDAY_ABBREVIATIONS.get(norm)


def _weekday_set_at(tokens: list[Token], i: int) -> tuple[str, int] | None:
    """A weekday set at token i: a named set ("every day", "weekends") or a range.

    Returns the DATE value ("daily", "weekend", "weekdays", or "mon..sat") and the
    index after it, or None. Short forms ("Sat") count only inside a range.
    """
    n = len(tokens)
    norm = tokens[i].norm
    if norm in _DAY_SET_FIRST_WORDS:
        for size in range(min(_DAY_SET_MAX_WORDS, n - i), 0, -1):
            key = tuple(tokens[k].norm for k in range(i, i + size))
            set_value = _DAY_SET_PHRASES.get(key)
            if set_value is not None:
                return set_value, i + size
    start_day = _weekday_value(norm)
    if start_day is None or i + 2 >= n:
        return None
    connector = tokens[i + 1]
    if connector.text not in ("-", "\u2013") and connector.norm not in _WEEKDAY_RANGE_CONNECTORS:
        return None
    end_day = _weekday_value(tokens[i + 2].norm)
    if end_day is None:
        return None
    end = i + 3
    if end < n and tokens[end].norm in _WEEKDAY_RANGE_END_WORDS:
        end += 1
    return f"{start_day}..{end_day}", end


def _ordinal_date_at(tokens: list[Token], i: int) -> tuple[str, int, int] | None:
    """A date spoken as an ordinal word, or None (RT-15).

    Ordinal words are ordinary words unless a date frame surrounds them: a date
    word after them (तारीख, తేదీ), a month next to them, or "on the fifteenth".
    Returns (DATE value, first token, index after the date).
    """
    n = len(tokens)
    norm = tokens[i].norm
    end = i + 1
    day = _ORDINAL_WORDS.get(norm)
    if day is None and norm in ("twenty", "thirty"):
        j = i + 1
        if j < n and tokens[j].text in ("-", "\u2013"):
            j += 1
        if j < n:
            unit = _ORDINAL_WORDS.get(tokens[j].norm)
            if unit is not None and 1 <= unit <= 9:
                day = (20 if norm == "twenty" else 30) + unit
                end = j + 1
    if day is None or not 1 <= day <= 31:
        return None
    if end < n and tokens[end].norm in _DATE_ORDINAL_WORDS:
        return f"--xx-{day:02d}", i, end + 1
    month_index = end + 1 if end < n and tokens[end].norm == "of" else end
    if month_index < n and tokens[month_index].norm in _MONTHS:
        month = _MONTHS[tokens[month_index].norm]
        return f"--{month:02d}-{day:02d}", i, month_index + 1
    if i > 0 and tokens[i - 1].norm in _MONTHS:
        return f"--{_MONTHS[tokens[i - 1].norm]:02d}-{day:02d}", i - 1, end
    if (
        i >= 2
        and tokens[i - 1].norm == "the"
        and tokens[i - 2].norm in ("on", "by", "before", "after", "till", "until", "from")
        and (end >= n or tokens[end].kind == TOKEN_SYMBOL)
    ):
        return f"--xx-{day:02d}", i, end
    return None


# Quantity words that are too vague to verify before a duration unit (SC-260).
_VAGUE_QUANTITY_WORDS = _norm_set(
    ("few", "couple", "several", "some", "kuch", "कुछ", "konni", "కొన్ని", "thode", "थोड़े", "thoda", "थोड़ा")
)
_DAY_SET_STARTERS = frozenset(_WEEKDAYS) | frozenset(_WEEKDAY_ABBREVIATIONS) | _DAY_SET_FIRST_WORDS
_ORDINAL_STARTERS = frozenset(_ORDINAL_WORDS) | {"twenty", "thirty"}


def _vague_duration_end(tokens: list[Token], i: int) -> int | None:
    """The index after a vague duration ("a couple of hours", "kuch din"), or None."""
    if tokens[i].norm not in _VAGUE_QUANTITY_WORDS:
        return None
    j = i + 1
    if j < len(tokens) and tokens[j].norm == "of":
        j += 1
    if j >= len(tokens):
        return None
    unit = _canonical_unit(tokens[j].norm)
    if unit not in _DURATION_UNITS or _DURATION_UNITS[unit] is None:
        return None
    return j + 1


# Words that are not misspelt digit words even though one edit away from one.
_PREFIX_STOPLIST = _norm_set(
    (
        "the",
        "for",
        "too",
        "two",
        "son",
        "won",
        "ten",
        "tan",
        "sun",
        "san",
        "ran",
        "ban",
        "pan",
        "can",
        "man",
        "men",
        "pen",
        "hen",
        "fan",
        "fun",
        "run",
        "gun",
        "nun",
        "sit",
        "sat",
        "set",
        "pet",
        "get",
        "let",
        "bet",
        "yet",
        "wet",
        "met",
        "net",
        "not",
        "hot",
        "got",
        "lot",
        "dot",
        "cot",
        "cut",
        "but",
        "put",
        "out",
        "nor",
        "her",
        "has",
        "had",
        "was",
        "see",
        "sea",
        "sir",
        "our",
        "are",
        "and",
        "any",
        "all",
        "ask",
        "day",
        "say",
        "pay",
        "way",
        "may",
        "lay",
        "bay",
        "try",
        "dry",
        "buy",
        "guy",
        "how",
        "now",
        "new",
        "few",
        "low",
        "row",
        "bow",
        "cow",
        "you",
        "yes",
        "age",
        "ace",
        "ate",
        "use",
        "due",
        "fee",
        "tax",
        "max",
        "mix",
        "fix",
        "six",
        "per",
        "via",
        "bar",
        "car",
        "far",
        "war",
        "jar",
        "tar",
        "cab",
        "lab",
        "tab",
        "ram",
        "jam",
        "dam",
        "ham",
        "hai",
        "hain",
        "hum",
        "aap",
        "yeh",
        "woh",
        "kya",
        "ki",
        "ke",
        "ka",
        "ko",
        "se",
        "ne",
        "ji",
        "aur",
        "par",
        "toh",
        "tha",
        "thi",
        "the",
        "nahi",
        "nai",
        "hoga",
        "hogi",
        "liye",
        "wala",
        "wale",
        "sirf",
        "bas",
        "kam",
        "jab",
        "tab",
        "ab",
        "maa",
        "mee",
        "idi",
        "adi",
        "inka",
        "kani",
        "andi",
        "garu",
        "sir",
        "ledu",
        "undi",
        "cost",
        "fees",
        "rate",
        "only",
        "just",
        "from",
        "this",
        "that",
        "than",
        "then",
        "them",
        "they",
        "with",
        "will",
        "shall",
        "about",
        "price",
        "there",
        "plus",
        "less",
        "more",
        "much",
        "many",
        "some",
    )
)
_DIGIT_WORD_FORMS: frozenset[str] = (
    frozenset(
        normalize_word(form)
        for table in (_HI_NATIVE, _HI_ROMAN, _TE_UNITS_NATIVE, _TE_UNITS_ROMAN)
        for value, forms in table.items()
        if value >= 1
        for form in forms
    )
    | frozenset(_EN_CARDS)
    | frozenset(
        normalize_word(form)
        for table in (_TE_TENS_NATIVE, _TE_TENS_ROMAN)
        for forms in table.values()
        for form in forms
    )
    | frozenset(_EN_TENS)
)
_DIGIT_WORD_DELETES: dict[str, list[str]] = {}
for _digit_form in _DIGIT_WORD_FORMS:
    _digit_variants = {_digit_form}
    for _digit_index in range(len(_digit_form)):
        _digit_variants.add(_digit_form[:_digit_index] + _digit_form[_digit_index + 1 :])
    for _digit_variant in _digit_variants:
        _DIGIT_WORD_DELETES.setdefault(_digit_variant, []).append(_digit_form)


@lru_cache(maxsize=4096)
def _is_misspelt_digit_word(norm: str) -> bool:
    """Is this word one edit from a digit word without being one or a common word?"""
    if len(norm) < 3 or norm in _DIGIT_WORD_FORMS or norm in _PREFIX_STOPLIST or norm in _MORPHS:
        return False
    candidates: set[str] = set(_DIGIT_WORD_DELETES.get(norm, ()))
    for index in range(len(norm)):
        candidates.update(_DIGIT_WORD_DELETES.get(norm[:index] + norm[index + 1 :], ()))
    return any(_edit_distance_at_most(norm, candidate, 1) for candidate in candidates)


def _misspelt_prefix_before(tokens: list[Token], i: int) -> bool:
    """SC-248: a bare multiplier right after what looks like a misspelt digit word.

    "pach sau", "dho sau", "chey sau": read as just "sau" it would be 100, a silent
    misread. The whole expression is unknown instead.
    """
    if i == 0 or tokens[i - 1].kind != TOKEN_WORD:
        return False
    morphs = _token_morphs(tokens[i].norm)
    if not morphs or morphs[0][0] < _HUND or morphs[0][0] == _AND:
        return False
    return _is_misspelt_digit_word(tokens[i - 1].norm)


_NUMBER_STEMS: tuple[str, ...] = tuple(
    sorted(
        {
            form
            for form, (category, value) in _FUSED_KEYS.items()
            if len(form) >= 5 and (category >= _HUND or (isinstance(value, int) and value >= 1))
        },
        key=len,
        reverse=True,
    )
)
_HUNDRED_MISSPELLINGS = frozenset(("so", "sou", "sow"))


@lru_cache(maxsize=4096)
def _has_number_stem(norm: str) -> bool:
    """Does this word start or end with a number word, as in "hazaaron" or "paanchso"?"""
    length = len(norm)
    for stem in _NUMBER_STEMS:
        if len(stem) >= length:
            continue
        if length - len(stem) <= 3 and (norm.startswith(stem) or norm.endswith(stem)):
            return True
    return False


def _indices_beside_currency(tokens: list[Token]) -> set[int]:
    """Token indices directly before or after a currency word such as "rupaye"."""
    around: set[int] = set()
    for index, token in enumerate(tokens):
        if token.kind == TOKEN_WORD and _canonical_unit(token.norm) in _CURRENCY_WORDS:
            around.update((index - 1, index + 1))
    return around


_TE_CLOCK_HOURS: dict[str, int] = {
    normalize_word(k): v
    for k, v in {
        "ఒంటికి": 1,
        "ఒంటిగంటకు": 1,
        "ఒంటిగంటకి": 1,
        "ఒంటిగంట": 1,
        "రెండింటికి": 2,
        "మూడింటికి": 3,
        "నాలుగింటికి": 4,
        "ఐదింటికి": 5,
        "అయిదింటికి": 5,
        "ఆరింటికి": 6,
        "ఏడింటికి": 7,
        "ఎనిమిదింటికి": 8,
        "తొమ్మిదింటికి": 9,
        "పదింటికి": 10,
        "పదకొండింటికి": 11,
        "పన్నెండింటికి": 12,
        "ontiki": 1,
        "ontigantaku": 1,
        "ontigantaki": 1,
        "ontiganta": 1,
        "rendintiki": 2,
        "moodintiki": 3,
        "mudintiki": 3,
        "nalugintiki": 4,
        "naalugintiki": 4,
        "aidintiki": 5,
        "ayidintiki": 5,
        "aarintiki": 6,
        "arintiki": 6,
        "edintiki": 7,
        "yedintiki": 7,
        "enimidintiki": 8,
        "tommidintiki": 9,
        "thommidintiki": 9,
        "padintiki": 10,
        "padhintiki": 10,
        "padakondintiki": 11,
        "pannendintiki": 12,
    }.items()
}

_FUSED_DURATIONS: dict[str, Number] = {
    normalize_word(k): v
    for k, v in {
        "గంటన్నర": 90,
        "gantannara": 90,
        "అరగంట": 30,
        "araganta": 30,
        "aragantha": 30,
        "పావుగంట": 15,
        "paavuganta": 15,
        "paavugantha": 15,
        "ముప్పావుగంట": 45,
        "muppaavuganta": 45,
        "muppavuganta": 45,
    }.items()
}


def _relative_day(tokens: list[Token], i: int) -> tuple[str, int] | None:
    """Recognise a relative-day word or the bigram 'ee roju' at token i."""
    norm = tokens[i].norm
    value = _RELATIVE_DAYS.get(norm)
    if value is not None:
        return value, i + 1
    if norm in _RELATIVE_DAY_BIGRAM_STARTS and i + 1 < len(tokens):
        bigram = norm + " " + tokens[i + 1].norm
        if bigram in _RELATIVE_DAY_BIGRAMS:
            return _RELATIVE_DAYS[bigram], i + 2
    if (
        norm == "day"
        and i + 2 < len(tokens)
        and tokens[i + 1].norm == "after"
        and tokens[i + 2].norm == "tomorrow"
    ):
        return "day_after_tomorrow", i + 3
    return None


def _start_of_number(tokens: list[Token], i: int) -> bool:
    """Does a number start at token i?"""
    token = tokens[i]
    if token.kind == TOKEN_NUMBER:
        return True
    if token.kind != TOKEN_WORD:
        return False
    if token.norm in ("a", "an"):
        return True
    if token.norm in _DIGIT_DOUBLERS and i + 1 < len(tokens):
        next_morphs = _token_morphs(tokens[i + 1].norm)
        return bool(next_morphs and next_morphs[0][0] == _CARD)
    morphs = _token_morphs(token.norm)
    if morphs is None:
        return False
    return morphs[0][0] != _AND


def _consume_number_run(
    tokens: list[Token],
    text: str,
    i: int,
    skip: set[int],
    results: list[NumberExpression],
    language: str | None,
    price_context: bool,
) -> int:
    """Parse a run of adjacent number groups starting at token i and append results."""
    n = len(tokens)
    token = tokens[i]

    if token.kind == TOKEN_NUMBER:
        blob = _interpret_blob(token.norm)
        if blob.kind == "unknown":
            results.append(_make(tokens, text, None, NumberKind.UNKNOWN, i, i + 1, detail=blob.detail))
            return i + 1
        if blob.kind == "expr":
            assert blob.expr_kind is not None
            digits = blob.digits
            kind = blob.expr_kind
            value = blob.expr_value
            end = i + 1
            if kind is NumberKind.COUNT and blob.detail == "ORDINAL":
                # 5th November, November 5th, 5th tareekh.
                following = _next_token(tokens, end)
                if (
                    following is not None
                    and following.norm in _MONTHS
                    and isinstance(value, int)
                    and 1 <= value <= 31
                ):
                    results.append(
                        _make(
                            tokens,
                            text,
                            f"--{_MONTHS[following.norm]:02d}-{value:02d}",
                            NumberKind.DATE,
                            i,
                            end + 1,
                        )
                    )
                    return end + 1
                previous = _previous_token(tokens, i)
                if (
                    previous is not None
                    and previous.norm in _MONTHS
                    and isinstance(value, int)
                    and 1 <= value <= 31
                ):
                    results.append(
                        _make(
                            tokens,
                            text,
                            f"--{_MONTHS[previous.norm]:02d}-{value:02d}",
                            NumberKind.DATE,
                            i - 1,
                            end,
                        )
                    )
                    return end
                if following is not None and following.norm in _DATE_ORDINAL_WORDS and isinstance(value, int):
                    results.append(_make(tokens, text, f"--xx-{value:02d}", NumberKind.DATE, i, end + 1))
                    return end + 1
            if kind is NumberKind.CLOCK_TIME:
                meridiem, after = _meridiem_after(tokens, end)
                if meridiem is not None and isinstance(value, str) and not blob.meridiem_known:
                    hour, minute = int(value[:2]), int(value[3:])
                    results.append(
                        _make(
                            tokens, text, _to_clock(hour, minute, meridiem), NumberKind.CLOCK_TIME, i, after
                        )
                    )
                    return after
                previous = _previous_token(tokens, i)
                if (
                    previous is not None
                    and previous.norm in _TIME_OF_DAY
                    and isinstance(value, str)
                    and not blob.meridiem_known
                ):
                    hour, minute = int(value[:2]), int(value[3:])
                    results.append(
                        _make(
                            tokens,
                            text,
                            _to_clock(hour, minute, _TIME_OF_DAY[previous.norm]),
                            NumberKind.CLOCK_TIME,
                            i - 1,
                            end,
                        )
                    )
                    return end
            results.append(
                _make(
                    tokens,
                    text,
                    value,
                    kind,
                    i,
                    end,
                    digits=digits,
                    meridiem_known=blob.meridiem_known,
                    detail=blob.detail,
                )
            )
            return end
        if blob.kind == "range":
            assert blob.value is not None
            assert blob.second is not None
            if _approximation_before(tokens, i) or _approximation_after(tokens, i + 1):
                results.append(
                    _make(tokens, text, None, NumberKind.UNKNOWN, i, i + 1, detail="APPROXIMATION")
                )
                return i + 1
            # Two numbers written with a hyphen: both are spoken values.
            first_end = token.start + token.text.index("-")
            kind = NumberKind.COUNT
            following = _next_token(tokens, i + 1)
            previous = _previous_token(tokens, i)
            end_index = i + 1
            if following is not None and (following.norm in _CURRENCY_WORDS or following.text == "₹"):
                kind = NumberKind.CURRENCY
                end_index = i + 2
            elif previous is not None and (previous.text == "₹" or previous.norm in _CURRENCY_WORDS):
                kind = NumberKind.CURRENCY
            elif (
                following is not None
                and following.norm in _DURATION_UNITS
                and _DURATION_UNITS[following.norm]
            ):
                # 2-3 minutes, 10-15 hours: approximation.
                results.append(
                    _make(tokens, text, None, NumberKind.UNKNOWN, i, i + 2, detail="APPROXIMATE_RANGE")
                )
                return i + 2
            elif (
                previous is not None
                and previous.text == "."
                and i >= 2
                and tokens[i - 2].norm in _CURRENCY_WORDS
            ):
                kind = NumberKind.CURRENCY
            results.append(
                NumberExpression(
                    blob.value, kind, token.start, first_end, text[token.start : first_end], i, i + 1
                )
            )
            results.append(
                NumberExpression(
                    blob.second, kind, first_end + 1, token.end, text[first_end + 1 : token.end], i, i + 1
                )
            )
            return end_index
        # kind == "plain": fall through to the cardinal parser.

    groups: list[_Group] = []
    j = i
    while j < n and j not in skip:
        group = _parse_doubled_digit(tokens, j, skip) or _parse_cardinal(
            tokens, j, skip, allow_leading_article=True
        )
        if group is None:
            break
        groups.append(group)
        j = group.end_index
        # Hyphen or nothing between groups.
        if j < n and tokens[j].text in ("-", "\u2013"):
            # do-teen, paanch-saat: a hyphen joining two numbers without composing.
            if (
                j + 1 < n
                and j + 1 not in skip
                and _start_of_number(tokens, j + 1)
                and tokens[j + 1].kind in (TOKEN_NUMBER, TOKEN_WORD)
            ):
                next_group = _parse_cardinal(tokens, j + 1, skip, allow_leading_article=False)
                if next_group is not None and _hyphen_run_continues(group, next_group):
                    j += 1
                    continue
            break
        if (
            j < n
            and _start_of_number(tokens, j)
            and not _unit_or_cue(tokens, j)
            and not _weak_number_word(tokens, j, price_context)
        ):
            continue
        break

    if not groups:
        # Did not parse (for example a lone fraction prefix); treat as a plain word.
        if tokens[i].kind == TOKEN_WORD and is_near_miss(tokens[i].norm):
            results.append(_make(tokens, text, None, NumberKind.UNKNOWN, i, i + 1, detail="NEAR_MISS"))
        return i + 1

    if len(groups) == 1:
        expression, next_index = _classify(tokens, text, groups[0], skip, language)
        if expression is None:
            return next_index
        if _single_word_ignored(tokens, groups[0], expression, price_context):
            return next_index
        if _misspelt_prefix_before(tokens, groups[0].start_index):
            # "pach sau rupaye": never compose it into a different number (SC-248).
            results.append(
                _make(
                    tokens,
                    text,
                    None,
                    NumberKind.UNKNOWN,
                    groups[0].start_index - 1,
                    next_index,
                    detail="NUMERIC_WORD_BESIDE_NUMBER",
                )
            )
            return next_index
        expression = _apply_approximation(tokens, text, expression)
        results.append(expression)
        return next_index

    # Two or more adjacent groups.
    return _handle_adjacent_groups(tokens, text, groups, skip, results, language, i)


def _hyphen_run_continues(left: _Group, right: _Group) -> bool:
    """Hyphen between groups: treat as an approximate range unless both are full numbers."""
    if isinstance(left.value, Fraction) or isinstance(right.value, Fraction):
        return False
    return not left.has_multiplier and left.value < 100


def _unit_or_cue(tokens: list[Token], index: int) -> bool:
    """Is token ``index`` a unit word rather than the start of a new number?"""
    token = tokens[index]
    return token.norm in _DURATION_UNITS and _token_morphs(token.norm) is None


def _weak_number_word(tokens: list[Token], index: int, price_context: bool) -> bool:
    """An ambiguous word only continues a number when something numeric follows it."""
    token = tokens[index]
    if token.norm not in _CONTEXT_REQUIRED and token.norm not in _DETERMINERS_ONE:
        return False
    if price_context and token.norm in _CONTEXT_REQUIRED and _context_word_is_a_number(tokens, index):
        return False
    return not _is_numeric_context(_next_token(tokens, index + 1))


def _handle_adjacent_groups(
    tokens: list[Token],
    text: str,
    groups: list[_Group],
    skip: set[int],
    results: list[NumberExpression],
    language: str | None,
    start_index: int,
) -> int:
    """Handle a run of adjacent numbers that did not compose into one."""
    end = groups[-1].end_index
    digits = "".join(group.digits or "" for group in groups)
    all_digit_like = all(group.digits is not None for group in groups)
    # Spoken phone numbers: double four, triple nine handled by digit groups.
    if all_digit_like and len(digits) >= 7:
        phone_digits = digits
        results.append(
            _make(tokens, text, phone_digits, NumberKind.PHONE, start_index, end, digits=phone_digits)
        )
        return end
    # Clock forms in digits: "9 30 AM".
    if len(groups) == 2 and isinstance(groups[0].value, int) and isinstance(groups[1].value, int):
        meridiem, after = _meridiem_after(tokens, end)
        if meridiem is not None and 1 <= groups[0].value <= 12 and 0 <= groups[1].value <= 59:
            results.append(
                _make(
                    tokens,
                    text,
                    _to_clock(groups[0].value, groups[1].value, meridiem),
                    NumberKind.CLOCK_TIME,
                    start_index,
                    after,
                )
            )
            return after
    # Unit attached to the last group; report one unknown expression covering all,
    # including its unit if there is one.
    expression, next_index = _classify(tokens, text, groups[-1], skip, language)
    last_token_end = next_index
    detail = "APPROXIMATE_OR_ADJACENT"
    if len(groups) >= 2 and expression is not None:
        unknown = _make(
            tokens,
            text,
            None,
            NumberKind.UNKNOWN,
            start_index,
            last_token_end,
            detail=detail,
            digits=digits or None,
        )
        results.append(unknown)
        return last_token_end
    results.append(
        _make(tokens, text, None, NumberKind.UNKNOWN, start_index, end, detail=detail, digits=digits or None)
    )
    return end


def _apply_approximation(tokens: list[Token], text: str, expression: NumberExpression) -> NumberExpression:
    """Convert an expression into UNKNOWN if an approximation cue touches it."""
    if expression.kind in (NumberKind.DATE, NumberKind.PHONE):
        return expression
    if _approximation_before(tokens, expression.token_start) or _approximation_after(
        tokens, expression.token_end
    ):
        return NumberExpression(
            None,
            NumberKind.UNKNOWN,
            expression.start,
            expression.end,
            expression.text,
            expression.token_start,
            expression.token_end,
            detail="APPROXIMATION",
        )
    return expression


def _suppress_helpful_today(results: list[NumberExpression], tokens: list[Token]) -> None:
    """Drop a lone 'today' from a help or thanks sentence with no other numbers."""
    if len(results) != 1:
        return
    only = results[0]
    if only.kind is not NumberKind.DATE or only.value != "today":
        return
    if any(token.kind == TOKEN_WORD and token.norm in _HELP_CUES for token in tokens):
        results.clear()
