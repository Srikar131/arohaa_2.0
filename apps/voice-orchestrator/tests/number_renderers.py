"""Independent integer-to-words renderers for the property test (acceptance test 2).

These tables are written separately from ``number_normalizer`` on purpose, so the
property test checks the normalizer against a second statement of the same
facts. They render the Indian system: crore, lakh, thousand, hundred.
"""

from __future__ import annotations

_EN_SMALL = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_EN_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def en_words(n: int) -> str:
    """Render 0 <= n < 10,000,000 in en-IN words."""
    if n == 0:
        return "zero"

    def under_hundred(value: int) -> str:
        if value < 20:
            return _EN_SMALL[value]
        tens, ones = divmod(value, 10)
        return _EN_TENS[tens] + (f" {_EN_SMALL[ones]}" if ones else "")

    def under_thousand(value: int) -> str:
        hundreds, rest = divmod(value, 100)
        parts = []
        if hundreds:
            parts.append(f"{_EN_SMALL[hundreds]} hundred")
        if rest:
            parts.append(under_hundred(rest))
        return " ".join(parts)

    parts: list[str] = []
    crore, remainder = divmod(n, 10_000_000)
    lakh, remainder = divmod(remainder, 100_000)
    thousand, remainder = divmod(remainder, 1000)
    if crore:
        parts.append(f"{under_thousand(crore)} crore")
    if lakh:
        parts.append(f"{under_hundred(lakh)} lakh")
    if thousand:
        parts.append(f"{under_hundred(thousand)} thousand")
    if remainder:
        parts.append(under_thousand(remainder))
    return " ".join(parts)


# Hindi 0-99, Devanagari. A separate copy from the normalizer's table.
_HI_NATIVE_WORDS = {
    0: "शून्य",
    1: "एक",
    2: "दो",
    3: "तीन",
    4: "चार",
    5: "पाँच",
    6: "छह",
    7: "सात",
    8: "आठ",
    9: "नौ",
    10: "दस",
    11: "ग्यारह",
    12: "बारह",
    13: "तेरह",
    14: "चौदह",
    15: "पंद्रह",
    16: "सोलह",
    17: "सत्रह",
    18: "अठारह",
    19: "उन्नीस",
    20: "बीस",
    21: "इक्कीस",
    22: "बाईस",
    23: "तेईस",
    24: "चौबीस",
    25: "पच्चीस",
    26: "छब्बीस",
    27: "सत्ताईस",
    28: "अट्ठाईस",
    29: "उनतीस",
    30: "तीस",
    31: "इकतीस",
    32: "बत्तीस",
    33: "तैंतीस",
    34: "चौंतीस",
    35: "पैंतीस",
    36: "छत्तीस",
    37: "सैंतीस",
    38: "अड़तीस",
    39: "उनतालीस",
    40: "चालीस",
    41: "इकतालीस",
    42: "बयालीस",
    43: "तैंतालीस",
    44: "चौवालीस",
    45: "पैंतालीस",
    46: "छियालीस",
    47: "सैंतालीस",
    48: "अड़तालीस",
    49: "उनचास",
    50: "पचास",
    51: "इक्यावन",
    52: "बावन",
    53: "तिरपन",
    54: "चौवन",
    55: "पचपन",
    56: "छप्पन",
    57: "सत्तावन",
    58: "अट्ठावन",
    59: "उनसठ",
    60: "साठ",
    61: "इकसठ",
    62: "बासठ",
    63: "तिरसठ",
    64: "चौंसठ",
    65: "पैंसठ",
    66: "छियासठ",
    67: "सड़सठ",
    68: "अड़सठ",
    69: "उनहत्तर",
    70: "सत्तर",
    71: "इकहत्तर",
    72: "बहत्तर",
    73: "तिहत्तर",
    74: "चौहत्तर",
    75: "पचहत्तर",
    76: "छिहत्तर",
    77: "सतहत्तर",
    78: "अठहत्तर",
    79: "उन्यासी",
    80: "अस्सी",
    81: "इक्यासी",
    82: "बयासी",
    83: "तिरासी",
    84: "चौरासी",
    85: "पचासी",
    86: "छियासी",
    87: "सत्तासी",
    88: "अट्ठासी",
    89: "नवासी",
    90: "नब्बे",
    91: "इक्यानवे",
    92: "बानवे",
    93: "तिरानवे",
    94: "चौरानवे",
    95: "पचानवे",
    96: "छियानवे",
    97: "सत्तानवे",
    98: "अट्ठानवे",
    99: "निन्यानवे",
}

# Hindi 0-99, Roman. A separate copy from the normalizer's table.
_HI_ROMAN_WORDS = {
    0: "shunya",
    1: "ek",
    2: "do",
    3: "teen",
    4: "chaar",
    5: "paanch",
    6: "chhah",
    7: "saat",
    8: "aath",
    9: "nau",
    10: "das",
    11: "gyaarah",
    12: "baarah",
    13: "terah",
    14: "chaudah",
    15: "pandrah",
    16: "solah",
    17: "satrah",
    18: "athaarah",
    19: "unnees",
    20: "bees",
    21: "ikkees",
    22: "baais",
    23: "teis",
    24: "chaubees",
    25: "pachees",
    26: "chhabbees",
    27: "sattaais",
    28: "atthaais",
    29: "unatees",
    30: "tees",
    31: "ikatees",
    32: "battees",
    33: "taintees",
    34: "chauntees",
    35: "paintees",
    36: "chhattees",
    37: "saintees",
    38: "adtees",
    39: "untaalees",
    40: "chaalees",
    41: "iktaalees",
    42: "bayaalees",
    43: "taintaalees",
    44: "chauvaalees",
    45: "paintaalees",
    46: "chhiyaalees",
    47: "saintaalees",
    48: "adtaalees",
    49: "unchaas",
    50: "pachaas",
    51: "ikyaavan",
    52: "baavan",
    53: "tirpan",
    54: "chauvan",
    55: "pachpan",
    56: "chhappan",
    57: "sattaavan",
    58: "atthaavan",
    59: "unsath",
    60: "saath",
    61: "iksath",
    62: "baasath",
    63: "tirsath",
    64: "chaunsath",
    65: "painsath",
    66: "chhiyaasath",
    67: "sadsath",
    68: "adsath",
    69: "unhattar",
    70: "sattar",
    71: "ikhattar",
    72: "bahattar",
    73: "tihattar",
    74: "chauhattar",
    75: "pachhattar",
    76: "chhihattar",
    77: "sathattar",
    78: "athahattar",
    79: "unyaasi",
    80: "assi",
    81: "ikyaasi",
    82: "bayaasi",
    83: "tiraasi",
    84: "chauraasi",
    85: "pachaasi",
    86: "chhiyaasi",
    87: "sattaasi",
    88: "atthaasi",
    89: "navaasi",
    90: "nabbe",
    91: "ikyaanave",
    92: "baanave",
    93: "tiraanave",
    94: "chauraanave",
    95: "pachaanave",
    96: "chhiyaanave",
    97: "sattaanave",
    98: "atthaanave",
    99: "ninyaanave",
}


def _hi_words(n: int, table: dict[int, str], sau: str, hazaar: str, lakh: str, crore: str) -> str:
    if n == 0:
        return table[0]
    parts: list[str] = []
    crores, remainder = divmod(n, 10_000_000)
    lakhs, remainder = divmod(remainder, 100_000)
    thousands, remainder = divmod(remainder, 1000)
    hundreds, rest = divmod(remainder, 100)
    if crores:
        parts.append(f"{table[crores]} {crore}")
    if lakhs:
        parts.append(f"{table[lakhs]} {lakh}")
    if thousands:
        parts.append(f"{table[thousands]} {hazaar}")
    if hundreds:
        parts.append(f"{table[hundreds]} {sau}")
    if rest:
        parts.append(table[rest])
    return " ".join(parts)


def hi_native_words(n: int) -> str:
    """Render 0 <= n < 10,000,000 in Devanagari Hindi."""
    return _hi_words(n, _HI_NATIVE_WORDS, "सौ", "हज़ार", "लाख", "करोड़")


def hi_roman_words(n: int) -> str:
    """Render 0 <= n < 10,000,000 in Roman Hindi."""
    return _hi_words(n, _HI_ROMAN_WORDS, "sau", "hazaar", "lakh", "crore")


_TE_UNITS = ["సున్నా", "ఒకటి", "రెండు", "మూడు", "నాలుగు", "ఐదు", "ఆరు", "ఏడు", "ఎనిమిది", "తొమ్మిది"]
_TE_TEENS = ["పది", "పదకొండు", "పన్నెండు", "పదమూడు", "పద్నాలుగు", "పదిహేను", "పదహారు", "పదిహేడు", "పద్దెనిమిది", "పందొమ్మిది"]
_TE_TENS = ["", "", "ఇరవై", "ముప్పై", "నలభై", "యాభై", "అరవై", "డెబ్బై", "ఎనభై", "తొంభై"]

_TE_ROMAN_UNITS = ["sunna", "okati", "rendu", "moodu", "naalugu", "aidu", "aaru", "edu", "enimidi", "tommidi"]
_TE_ROMAN_TEENS = [
    "padi",
    "padakondu",
    "pannendu",
    "padamoodu",
    "padnaalugu",
    "padihenu",
    "padahaaru",
    "padihedu",
    "paddenimidi",
    "pandommidi",
]
_TE_ROMAN_TENS = ["", "", "iravai", "muppai", "nalabhai", "yaabhai", "aravai", "debbai", "enabhai", "tombhai"]


def _te_under_hundred(value: int, units: list[str], teens: list[str], tens: list[str]) -> str:
    if value < 10:
        return units[value]
    if value < 20:
        return teens[value - 10]
    t, u = divmod(value, 10)
    return tens[t] + (f" {units[u]}" if u else "")


def _te_words(n: int, units: list[str], teens: list[str], tens: list[str], words: dict[str, str]) -> str:
    if n == 0:
        return units[0]
    parts: list[str] = []
    crores, remainder = divmod(n, 10_000_000)
    lakhs, remainder = divmod(remainder, 100_000)
    thousands, remainder = divmod(remainder, 1000)
    hundreds, rest = divmod(remainder, 100)
    if crores:
        parts.append(f"{_te_under_hundred(crores, units, teens, tens)} {words['crore']}")
    if lakhs:
        parts.append(f"{_te_under_hundred(lakhs, units, teens, tens)} {words['lakh']}")
    if thousands:
        parts.append(f"{_te_under_hundred(thousands, units, teens, tens)} {words['thousand']}")
    if hundreds:
        if hundreds == 1 and not rest:
            parts.append(words["hundred_alone"])
        elif hundreds == 1:
            parts.append(words["hundred_prefix"])
        else:
            parts.append(f"{_te_under_hundred(hundreds, units, teens, tens)} {words['hundred']}")
    if rest:
        parts.append(_te_under_hundred(rest, units, teens, tens))
    return " ".join(parts)


def te_native_words(n: int) -> str:
    """Render 0 <= n < 10,000,000 in Telugu script."""
    return _te_words(
        n,
        _TE_UNITS,
        _TE_TEENS,
        _TE_TENS,
        {
            "crore": "కోట్ల",
            "lakh": "లక్షల",
            "thousand": "వేల",
            "hundred": "వందల",
            "hundred_alone": "వంద",
            "hundred_prefix": "నూట",
        },
    )


def te_roman_words(n: int) -> str:
    """Render 0 <= n < 10,000,000 in Roman Telugu."""
    return _te_words(
        n,
        _TE_ROMAN_UNITS,
        _TE_ROMAN_TEENS,
        _TE_ROMAN_TENS,
        {
            "crore": "kotla",
            "lakh": "lakshala",
            "thousand": "vela",
            "hundred": "vandala",
            "hundred_alone": "vanda",
            "hundred_prefix": "noota",
        },
    )
