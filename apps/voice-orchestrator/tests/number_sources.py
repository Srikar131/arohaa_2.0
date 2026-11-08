"""Number names transcribed from public references, 2026-11-08.

The test in ``test_number_sources.py`` asserts that every form below parses to
the value the reference gives. The sources, the transcription method and every
difference from the original tables are recorded in
``engineering/designs/zero-guess-verifier.md``.

Transcription caveat: these lists were read through a web-fetch tool that passes
each page through a language model, so they are not byte-exact copies of the
pages. Forms that look like a page's own typo are kept here because the task was
to cross-check against what the sources say. Rows the tool visibly corrupted are
left out and listed in the design note.
"""

from __future__ import annotations

from fractions import Fraction

# Wikipedia, "Hindustani numerals", romanised IAST column.
# https://en.wikipedia.org/wiki/Hindustani_numerals
WIKIPEDIA_HINDUSTANI_IAST: dict[int, tuple[str, ...]] = {
    0: ("śūnya", "sifr", "sunnā"), 1: ("ek",), 2: ("do",), 3: ("tīn",), 4: ("cār",), 5: ("pāṅc",),
    6: ("chaḥ",), 7: ("sāt",), 8: ("āṭh",), 9: ("nau",), 10: ("das",), 11: ("gyārah",), 12: ("bārah",),
    13: ("terah",), 14: ("caudah",), 15: ("pandrah",), 16: ("solah",), 17: ("satrah",), 18: ("aṭhārah",),
    19: ("unnīs",), 20: ("bīs",), 21: ("ikkīs",), 22: ("bāīs",), 23: ("teīs",), 24: ("caubīs",),
    25: ("paccīs",), 26: ("chabbīs",), 27: ("sattāīs",), 28: ("aṭṭhāīs",), 29: ("untīs",), 30: ("tīs",),
    31: ("ikattīs",), 32: ("battīs",), 33: ("taiṅtīs",), 34: ("cauṅtīs",), 35: ("paiṅtīs",), 36: ("chattīs",),
    37: ("saiṅtīs",), 38: ("aṛtīs",), 39: ("untālīs",), 40: ("cālīs",), 41: ("iktālīs",), 42: ("bayālīs",),
    43: ("taiṅtālīs",), 44: ("cavālīs",), 45: ("paiṅtālīs",), 46: ("chiyālīs",), 47: ("saiṅtālīs",),
    48: ("aṛtālīs",), 49: ("uncās",), 50: ("pacās",), 51: ("ikyāvan", "ikāvan"), 52: ("bāvan",), 53: ("tirpan",),
    54: ("cauvan",), 55: ("pacpan",), 56: ("chappan",), 57: ("sattāvan",), 58: ("aṭṭhāvan",), 59: ("unsaṭh",),
    60: ("sāṭh",), 61: ("iksaṭh",), 62: ("bāsaṭh",), 63: ("tirsaṭh",), 64: ("cauṅsaṭh",), 65: ("paiṅsaṭh",),
    66: ("chiyāsaṭh",), 67: ("saṛsaṭh",), 68: ("aṛsaṭh",), 69: ("unhattar",), 70: ("sattar",), 71: ("ikhattar",),
    72: ("bahattar",), 73: ("tihattar",), 74: ("cauhattar",), 75: ("pac'hattar",), 76: ("chihattar",),
    77: ("sat'hattar",), 78: ("aṭhhattar",), 79: ("unāsī",), 80: ("assī",), 81: ("ikyāsī", "ikāsī"),
    82: ("bayāsī",), 83: ("tirāsī",), 84: ("caurāsī",), 85: ("pacāsī",), 86: ("chiyāsī",), 87: ("sattāsi",),
    88: ("aṭṭhāsī",), 89: ("navāsī",), 90: ("nabbe", "navve"), 91: ("ikyānve", "ikānve"), 92: ("bānve", "bayānve"),
    93: ("tirānve",), 94: ("caurānve",), 95: ("pacānve",), 96: ("chiyānve",), 97: ("sattānve",), 98: ("aṭṭhānve",),
    99: ("ninyānve",), 100: ("sau",), 1000: ("hazār",), 100000: ("lākh",), 10000000: ("karoṛ",),
}

# Multibhashi, "Learn Hindi numbers". https://www.multibhashi.com/hindi-numbers/
MULTIBHASHI_HINDI: dict[int, tuple[str, str]] = {
    0: ("शून्य", "Shoonya"), 1: ("एक", "Ek"), 2: ("दो", "Do"), 3: ("तीन", "Teen"), 4: ("चार", "Char"),
    5: ("पांच", "Panch"), 6: ("छह", "Chah"), 7: ("सात", "Saat"), 8: ("आठ", "Aath"), 9: ("नौ", "Nau"),
    10: ("दस", "Dus"), 11: ("ग्यारह", "Gyaarah"), 12: ("बारह", "Baarah"), 13: ("तेरह", "Tehrah"),
    14: ("चौदह", "Chaudah"), 15: ("पंद्रह", "Pandrah"), 16: ("सोलह", "Solah"), 17: ("सत्रह", "Satrah"),
    18: ("अठारह", "Atharah"), 19: ("उन्नीस", "Unnees"), 20: ("बीस", "Bees"), 21: ("इकीस", "Ikkees"),
    22: ("बाईस", "Baees"), 23: ("तेइस", "Teees"), 24: ("चौबीस", "Chaubees"), 25: ("पच्चीस", "Pachchees"),
    26: ("छब्बीस", "Chhabees"), 27: ("सताइस", "Sattaees"), 28: ("अट्ठाइस", "Atthaees"), 29: ("उनतीस", "Untees"),
    30: ("तीस", "Tees"), 31: ("इकतीस", "Ikattees"), 32: ("बतीस", "Battees"), 33: ("तैंतीस", "Taintees"),
    34: ("चौंतीस", "Chautees"), 35: ("पैंतीस", "Paintees"), 36: ("छतीस", "Chhattees"), 37: ("सैंतीस", "Saintees"),
    38: ("अड़तीस", "Adtees"), 39: ("उनतालीस", "Untaalees"), 40: ("चालीस", "Chalees"), 41: ("इकतालीस", "Iktalees"),
    42: ("बयालीस", "Bayalees"), 43: ("तैतालीस", "Taintalees"), 44: ("चवालीस", "Chavalees"), 45: ("पैंतालीस", "Paintalees"),
    46: ("छयालिस", "Chhayalees"), 47: ("सैंतालीस", "Saintalees"), 48: ("अड़तालीस", "Adtalees"), 49: ("उनचास", "Unachas"),
    50: ("पचास", "Pachas"), 51: ("इक्यावन", "Ikyavan"), 52: ("बावन", "Baavan"), 53: ("तिरपन", "Tirepan"),
    54: ("चौवन", "Chauvan"), 55: ("पचपन", "Pachpan"), 56: ("छप्पन", "Chappan"), 57: ("सतावन", "Satavan"),
    58: ("अठावन", "Athaavan"), 59: ("उनसठ", "Unsath"), 60: ("साठ", "Saath"), 61: ("इकसठ", "Iksath"),
    62: ("बासठ", "Baansath"), 63: ("तिरसठ", "Tiresath"), 64: ("चौंसठ", "Chausath"), 65: ("पैंसठ", "Painsath"),
    66: ("छियासठ", "Chiyasath"), 67: ("सड़सठ", "Sadsath"), 68: ("अड़सठ", "Adsath"), 69: ("उनहत्तर", "Unahttar"),
    70: ("सत्तर", "Sattar"), 71: ("इकहत्तर", "Ikahttar"), 72: ("बहत्तर", "Bahattar"), 73: ("तिहत्तर", "Tihattar"),
    74: ("चौहत्तर", "Chauhattar"), 75: ("पचहत्तर", "Pachhattar"), 76: ("छिहत्तर", "Chhihattar"), 77: ("सतत्तर", "Satattar"),
    78: ("अठहत्तर", "Athattar"), 79: ("उन्नासी", "Unnasi"), 80: ("अस्सी", "Assi"), 81: ("इक्यासी", "Ikyasi"),
    82: ("बयासी", "Byaasi"), 83: ("तिरासी", "Tirasi"), 84: ("चौरासी", "Chaurasi"), 85: ("पचासी", "Pachasi"),
    86: ("छियासी", "Chiyaasi"), 87: ("सतासी", "Sataasi"), 88: ("अट्ठासी", "Athasi"), 89: ("नवासी", "Navasi"),
    90: ("नब्बे", "Nabbe"), 91: ("इक्यानवे", "Ikyaanave"), 92: ("बानवे", "Baanave"), 93: ("तिरानवे", "Tiranave"),
    94: ("चौरानवे", "Chauraanave"), 95: ("पचानवे", "Pachaanave"), 96: ("छियानवे", "Chiyaanave"), 97: ("सतानवे", "Sataanave"),
    98: ("अट्ठानवे", "Athaanave"), 99: ("निन्यानवे", "Ninyaanave"), 100: ("सौ", "Sau"),
}

MULTIBHASHI_HINDI_COMPOUNDS: list[tuple[int, str, str]] = [
    (101, "एक सौ एक", "Ek Sau Ek"),
    (115, "एक सौ पंद्रह", "Ek Sau Pandrah"),
    (200, "दो सौ", "Do Sau"),
    (500, "पांच सौ", "Paanch Sau"),
    (850, "आठ सौ पचास", "Aath Sau Pachaas"),
    (1000, "एक हज़ार", "Ek Hazaar"),
    (3500, "तीन हजार पांच सौ", "Teen Hazaar Paanch Sau"),
    (10000, "दस हज़ार", "Das Hazaar"),
    (91250, "इक्यानवे हजार दो सौ पचास", "Ikyaanave Hazaar Do Sau Pachaas"),
    (100000, "एक लाख", "Ek Laakh"),
    (276493, "दो लाख छिहत्तर हज़ार चार सौ तिरानवे", "Do Laakh Chhihattar Hazaar Chaar Sau Tiraanave"),
    (1000000, "दस लाख", "Das Laakh"),
    (10000000, "एक करोड़", "Ek Karod"),
    (100000000, "दस करोड़", "Das Karod"),
]

# EngToHindi, "Numbers in Hindi". https://engtohindi-com.pages.dev/numbers-in-hindi/
ENGTOHINDI_31_TO_99: dict[int, str] = {
    31: "इकतीस", 32: "बत्तीस", 33: "तैंतीस", 34: "चौंतीस", 35: "पैंतीस", 36: "छत्तीस", 37: "सैंतीस", 38: "अड़तीस",
    39: "उनतालीस", 40: "चालीस", 41: "इकतालीस", 42: "बयालीस", 43: "तैंतालीस", 44: "चौवालीस", 45: "पैंतालीस",
    46: "छियालीस", 47: "सैंतालीस", 48: "अड़तालीस", 49: "उनचास", 50: "पचास", 51: "इक्यावन", 52: "बावन", 53: "तिरपन",
    54: "चौवन", 55: "पचपन", 56: "छप्पन", 57: "सत्तावन", 58: "अट्ठावन", 59: "उनसठ", 60: "साठ", 61: "इकसठ", 62: "बासठ",
    63: "तिरसठ", 64: "चौंसठ", 65: "पैंसठ", 66: "छियासठ", 67: "सड़सठ", 68: "अड़सठ", 69: "उनहत्तर", 70: "सत्तर",
    71: "इकहत्तर", 72: "बहत्तर", 73: "तिहत्तर", 74: "चौहत्तर", 75: "पचहत्तर", 76: "छिहत्तर", 77: "सतहत्तर", 78: "अठहत्तर",
    79: "उन्यासी", 80: "अस्सी", 81: "इक्यासी", 82: "बयासी", 83: "तिरासी", 84: "चौरासी", 85: "पचासी", 86: "छियासी",
    87: "सत्तासी", 88: "अट्ठासी", 89: "नवासी", 90: "नब्बे", 91: "इक्यानवे", 92: "बानवे", 93: "तिरानवे", 94: "चौरानवे",
    95: "पंचानवे", 96: "छियानवे", 97: "सत्तानवे", 98: "अट्ठानवे", 99: "निन्यानवे",
}

# Beelinguapp, "How to count from 1 to 100 in Hindi".
# https://beelinguapp.com/blog/how-to-count-from-1-to-100-in-hindi
# Row 49's Devanagari came through the tool corrupted, so only its Roman form is
# kept. Hyphenated Roman forms are pronunciation guides and are left out.
BEELINGUAPP_HINDI_NATIVE: dict[int, str] = {
    1: "एक", 2: "दो", 3: "तीन", 4: "चार", 5: "पांच", 6: "छह", 7: "सात", 8: "आठ", 9: "नौ", 10: "दस", 11: "ग्यारह",
    12: "बारह", 13: "तेरह", 14: "चौदह", 15: "पंद्रह", 16: "सोलह", 17: "सत्रह", 18: "अठारह", 19: "उन्नीस", 20: "बीस",
    21: "इक्कीस", 22: "बाईस", 23: "तेईस", 24: "चौबीस", 25: "पच्चीस", 26: "छब्बीस", 27: "सत्ताईस", 28: "अट्ठाईस",
    29: "उन्तीस", 30: "तीस", 31: "इकतीस", 32: "बत्तीस", 33: "तैंतीस", 34: "चौंतीस", 35: "पैंतीस", 36: "छत्तीस",
    37: "सैंतीस", 38: "अढ़तीस", 39: "उनतालीस", 40: "चालीस", 41: "इकतालीस", 42: "बयालीस", 43: "तैंतालीस", 44: "चवालीस",
    45: "पैंतालीस", 46: "छियालीस", 47: "सैंतालीस", 48: "अड़तालीस", 50: "पचास", 51: "इक्यावन", 52: "बावन", 53: "तिरपन",
    54: "चौवन", 55: "पचपन", 56: "छप्पन", 57: "सत्तावन", 58: "अट्ठावन", 59: "उनसठ", 60: "साठ", 61: "इकसठ", 62: "बासठ",
    63: "तिरसठ", 64: "चौंसठ", 65: "पैंसठ", 66: "छियासठ", 67: "सड़सठ", 68: "अड़सठ", 69: "उनहत्तर", 70: "सत्तर",
    71: "इकहत्तर", 72: "बहत्तर", 73: "तिहत्तर", 74: "चौहत्तर", 75: "पचहतर", 76: "छिहत्तर", 77: "सतहत्तर", 78: "अठहत्तर",
    79: "उन्यासी", 80: "अस्सी", 81: "इक्यासी", 82: "बयासी", 83: "तिरासी", 84: "चौरासी", 85: "पचासी", 86: "छियासी",
    87: "सत्तासी", 88: "अट्ठासी", 89: "नवासी", 90: "नब्बे", 91: "इक्यानवे", 92: "बानवे", 93: "तिरानवे", 94: "चौरानवे",
    95: "पंचानवे", 96: "छियानवे", 97: "सत्तानवे", 98: "अट्ठानवे", 99: "निन्यानवे",
}

BEELINGUAPP_HINDI_ROMAN: dict[int, str] = {
    1: "ek", 2: "do", 3: "teen", 4: "chaar", 5: "paanch", 6: "chah", 7: "saat", 8: "aath", 9: "nau", 10: "das",
    11: "gyaarah", 12: "baarah", 13: "terah", 14: "chaudah", 15: "pandrah", 16: "solah", 17: "satrah", 20: "bees",
    22: "baees", 23: "teees", 24: "chaubees", 29: "unatees", 30: "tees", 33: "taintees", 34: "chauntees", 35: "paintees",
    36: "chhattees", 37: "saintees", 38: "adatees", 39: "unataalees", 40: "chaalees", 41: "ikataalees", 42: "bayaalees",
    43: "taintaalees", 44: "chavaalees", 45: "paintaalees", 46: "chhiyaalees", 47: "saintaalees", 48: "adataalees",
    49: "unachaas", 50: "pachaas", 51: "ikyaavan", 52: "baavan", 53: "tirapan", 54: "chauvan", 55: "pachapan",
    56: "chhappan", 57: "sattaavan", 59: "unasath", 60: "saath", 61: "ikasaath", 62: "baasath", 64: "chaunsath",
    65: "painsath", 66: "chhiyaasath", 67: "sadasath", 68: "adasath", 69: "unahattar", 70: "sattar", 71: "ikahattar",
    72: "bahattar", 73: "tihattar", 74: "chauhattar", 75: "pachahatar", 76: "chhihattar", 77: "satahattar",
    78: "athahattar", 79: "unaasee", 80: "assee", 81: "ikyaasee", 82: "bayaasee", 83: "tiraasee", 84: "chauraasee",
    85: "pachaasee", 86: "chhiyaasee", 87: "sattaasee", 89: "navaasee", 90: "nabbe", 91: "ikyaanabe", 92: "baanave",
    93: "tiraanave", 94: "chauraanabe", 95: "panchaanabe", 96: "chhiyaanave", 97: "sattanave", 99: "ninyaanabe",
}

# Wiktionary, Category:Hindi cardinal numbers. The category lists words without
# values, so the values are assigned by hand from the numeral each word names.
# https://en.wiktionary.org/wiki/Category:Hindi_cardinal_numbers
WIKTIONARY_HINDI: dict[str, int] = {
    "अट्ठाईस": 28, "अट्ठानवे": 98, "अट्ठावन": 58, "अट्ठासी": 88, "अठहत्तर": 78, "अठारह": 18, "अड़तालीस": 48, "अड़तीस": 38,
    "अड़सठ": 68, "अस्सी": 80, "आठ": 8, "इक": 1, "इकतालीस": 41, "इकतीस": 31, "इकत्तीस": 31, "इकसठ": 61, "इकहत्तर": 71,
    "इकानवे": 91, "इकावन": 51, "इकासी": 81, "इक्कीस": 21, "इक्यानवे": 91, "इक्यावन": 51, "इक्यासी": 81, "उनचास": 49,
    "उनतालीस": 39, "उनतीस": 29, "उनसठ": 59, "उनहत्तर": 69, "उनासी": 79, "उन्नीस": 19, "उन्यासी": 79, "एक": 1,
    "ग्यारह": 11, "चवालीस": 44, "चव्वन": 54, "चार": 4, "चालीस": 40, "चौंतीस": 34, "चौंसठ": 64, "चौदह": 14, "चौबीस": 24,
    "चौरानवे": 94, "चौरासी": 84, "चौवन": 54, "चौहत्तर": 74, "छः": 6, "छत्तीस": 36, "छप्पन": 56, "छब्बीस": 26, "छह": 6,
    "छियानवे": 96, "छियालीस": 46, "छियासठ": 66, "छियासी": 86, "छिहत्तर": 76, "छै": 6, "तिरपन": 53, "तिरसठ": 63,
    "तिरानवे": 93, "तिरासी": 83, "तिहत्तर": 73, "तीन": 3, "तीस": 30, "तेंतीस": 33, "तेईस": 23, "तेतीस": 33, "तेरह": 13,
    "तैंतालीस": 43, "तैंतीस": 33, "दस": 10, "दो": 2, "नब्बे": 90, "नवासी": 89, "नव्वे": 90, "निनानवे": 99, "निन्यानवे": 99,
    "नौ": 9, "पंचानवे": 95, "पंदरह": 15, "पंद्रह": 15, "पचपन": 55, "पचहत्तर": 75, "पचास": 50, "पचासी": 85, "पच्चीस": 25,
    "पछत्तर": 75, "पन्द्रह": 15, "पाँच": 5, "पांच": 5, "पैंतालीस": 45, "पैंतीस": 35, "पैंसठ": 65, "बत्तीस": 32,
    "बयालीस": 42, "बयासी": 82, "बहत्तर": 72, "बाईस": 22, "बानवे": 92, "बारह": 12, "बावन": 52, "बासठ": 62, "बिरासी": 82,
    "बीस": 20, "सड़सठ": 67, "सतहत्तर": 77, "सत्तर": 70, "सत्तरह": 17, "सत्ताईस": 27, "सत्तानवे": 97, "सत्तावन": 57,
    "सत्तासी": 87, "सत्रह": 17, "सरसठ": 67, "साठ": 60, "सात": 7, "सैंतालीस": 47, "सैंतीस": 37, "सोलह": 16, "शून्य": 0,
    "सिफ़र": 0,
}
WIKTIONARY_HINDI_SCALE: dict[str, int] = {
    "सौ": 100, "शत": 100, "हज़ार": 1000, "हजार": 1000, "सहस": 1000, "सहस्र": 1000, "सहस्त्र": 1000, "लाख": 100000,
    "करोड़": 10000000, "अरब": 1000000000, "खरब": 100000000000,
}
WIKTIONARY_HINDI_COMPOUNDS: dict[str, int] = {
    "दो सौ": 200, "दस हज़ार": 10000, "दस लाख": 1000000, "दस अरब": 10000000000, "दस खरब": 1000000000000,
}

# Partial Hindi lists used as extra checks.
# https://www.linguanaut.com/learn-hindi/numbers.php
LINGUANAUT_HINDI: dict[int, tuple[str, ...]] = {
    0: ("शून्य", "सिफ़र"), 1: ("एक",), 2: ("दो",), 3: ("तीन",), 4: ("चार",), 5: ("पाँच",), 6: ("छै",), 7: ("सात",), 8: ("आठ",),
    9: ("नौ",), 10: ("दस",), 11: ("ग्यारह",), 12: ("बारह",), 13: ("तेरह",), 14: ("चौदह",), 15: ("पंद्रह",), 16: ("सोलह",),
    17: ("सत्रह",), 18: ("अठारह",), 19: ("उन्नीस",), 20: ("बीस",), 30: ("तीस",), 40: ("चालीस",), 50: ("पचास",), 60: ("साठ",),
    70: ("सत्तर",), 80: ("अस्सी",), 90: ("नब्बे",), 100: ("एक सौ",), 1000: ("एक हज़ार",), 10000: ("दस हज़ार",),
    100000: ("एक लाख",), 1000000: ("दस लाख",),
}
# https://nepalilanguage.org/hindi/numbers/
NEPALILANGUAGE_HINDI_0_TO_30: dict[int, str] = {
    0: "शून्य", 1: "एक", 2: "दो", 3: "तीन", 4: "चार", 5: "पाँच", 6: "छह", 7: "सात", 8: "आठ", 9: "नौ", 10: "दस", 11: "ग्यारह",
    12: "बारह", 13: "तेरह", 14: "चौदह", 15: "पंद्रह", 16: "सोलह", 17: "सत्रह", 18: "अठारह", 19: "उन्नीस", 20: "बीस", 21: "इक्कीस",
    22: "बाईस", 23: "तेइस", 24: "चौबीस", 25: "पच्चीस", 26: "छब्बीस", 27: "सत्ताईस", 28: "अट्ठाईस", 29: "उनतीस", 30: "तीस",
}

# Hindi fraction words. F1: Transparent Language grammar note,
# https://tplsites.s3.amazonaws.com/resources/HINin-ENGus/grammar/Fractional_Numerals.htm
# F2: https://www.awalenglish.com/awals-english-blog/adha-dedh-sawa-fraction-words-in-english/
HINDI_FRACTION_CASES: list[tuple[str, str, object]] = [
    ("F1", "आधा", Fraction(1, 2)),
    ("F1", "तिहाई", Fraction(1, 3)),
    ("F1", "चौथाई", Fraction(1, 4)),
    ("F1", "डेढ़", Fraction(3, 2)),
    ("F1", "ढाई", Fraction(5, 2)),
    ("F1", "पौने आठ", Fraction(31, 4)),
    ("F1", "सवा आठ", Fraction(33, 4)),
    ("F1", "साढ़े आठ", Fraction(17, 2)),
    ("F1", "savaa aath", Fraction(33, 4)),
    ("F1", "paune aath", Fraction(31, 4)),
    ("F1", "saarhe aath", Fraction(17, 2)),
    ("F1", "dhaaii", Fraction(5, 2)),
    ("F2", "सवा दो", Fraction(9, 4)),
    ("F2", "सवा तीन", Fraction(13, 4)),
    ("F2", "सवा लाख", 125000),
    ("F2", "पोने दो", Fraction(7, 4)),
    ("F2", "पोने तीन", Fraction(11, 4)),
    ("F2", "पोने चार", Fraction(15, 4)),
    ("F2", "ढाई सौ", 250),
    ("F2", "साढ़े दो", Fraction(5, 2)),
    ("F2", "साढ़े तीन", Fraction(7, 2)),
    ("F2", "sawa do", Fraction(9, 4)),
    ("F2", "sawa teen", Fraction(13, 4)),
    ("F2", "sava lakh", 125000),
    ("F2", "pone do", Fraction(7, 4)),
    ("F2", "pone teen", Fraction(11, 4)),
    ("F2", "dhai sau", 250),
    ("F2", "saade do", Fraction(5, 2)),
    ("F2", "saade teen", Fraction(7, 2)),
    ("F2", "sade teen", Fraction(7, 2)),
]
# F2 gives these as time or age expressions.
HINDI_FRACTION_UNIT_CASES: list[tuple[str, int, str]] = [
    ("सवा घंटा", 75, "duration"),
    ("पौने घंटा", 45, "duration"),
    ("डेढ़ घंटा", 90, "duration"),
    ("ढाई घंटे", 150, "duration"),
]

# Telugu. T1: https://www.languagesandnumbers.com/how-to-count-in-telugu/en/tel/
LANGUAGESANDNUMBERS_TELUGU: dict[int, tuple[str, str]] = {
    0: ("సున్న", "sunna"), 1: ("ఒకటి", "okati"), 2: ("రెండు", "rendu"), 3: ("మూడు", "mudu"), 4: ("నాలుగు", "nalugu"),
    5: ("అయిదు", "ayidu"), 6: ("ఆరు", "aru"), 7: ("ఏడు", "edu"), 8: ("ఎనిమిది", "enimidi"), 9: ("తొమ్మిది", "tommidi"),
    10: ("పది", "padi"), 11: ("పదకొండు", "padakondu"), 12: ("పన్నెండు", "pannendu"), 13: ("పదమూడు", "padamudu"),
    14: ("పధ్నాలుగు", "padhnalugu"), 15: ("పదునయిదు", "padunayidu"), 16: ("పదహారు", "padaharu"), 17: ("పదిహేడు", "padihedu"),
    18: ("పధ్ధెనిమిది", "padhdhenimidi"), 19: ("పందొమ్మిది", "pandommidi"), 20: ("ఇరవై", "iravai"), 30: ("ముప్పై", "muppai"),
    40: ("నలభై", "nalabhai"), 50: ("యాభై", "yabhai"), 60: ("అరవై", "aravai"), 70: ("డెబ్బై", "debbai"), 80: ("ఎనభై", "enabhai"),
    90: ("తొంభై", "tombhai"), 100: ("వంద", "vanda"), 1000: ("వెయ్యి", "veyyi"), 100000: ("లక్ష", "laksha"), 10000000: ("కోటి", "koti"),
}
LANGUAGESANDNUMBERS_TELUGU_COMPOUNDS: list[tuple[int, str, str]] = [
    (28, "ఇరవై ఎనిమిది", "iravai enimidi"),
    (1000000, "పది లక్షల", "padi lakshala"),
]

# T2: https://multibhashi.com/telugu-numbers
MULTIBHASHI_TELUGU_1_TO_20: dict[int, tuple[str, str]] = {
    1: ("ఒకటి", "okati"), 2: ("రెండు", "rendu"), 3: ("మూడు", "mudu"), 4: ("నాలుగు", "nalugu"), 5: ("ఐదు", "aidhu"),
    6: ("ఆరు", "aru"), 7: ("ఏడు", "edu"), 8: ("ఎనిమిది", "enimidi"), 9: ("తొమ్మిది", "tommidi"), 10: ("పది", "padi"),
    11: ("పదకొండు", "padakondu"), 12: ("పన్నెండు", "pannendu"), 13: ("పదమూడు", "padamudu"), 14: ("పద్నాలుగు", "padnalugu"),
    15: ("పదిహేను", "padihenu"), 16: ("పదహారు", "padaharu"), 17: ("పదిహేడు", "padihedu"), 18: ("పద్దెనిమిది", "paddenimidi"),
    19: ("పందొమ్మిది", "pandommidi"), 20: ("ఇరవై", "iravai"),
}
MULTIBHASHI_TELUGU_TENS: dict[int, tuple[str, str]] = {
    20: ("ఇరవై", "iravai"), 30: ("ముప్పై", "muppai"), 40: ("నలభై", "nalabhai"), 50: ("యాభై", "yabhai"), 60: ("అరవై", "aravai"),
    70: ("డెబ్బై", "debbai"), 80: ("ఎనభై", "enabhai"), 90: ("తొంభై", "tombhai"),
}
MULTIBHASHI_TELUGU_UNITS_IN_COMPOUNDS: dict[int, tuple[str, str]] = {
    1: ("ఒకటి", "okati"), 2: ("రెండు", "rendu"), 3: ("మూడు", "mudu"), 4: ("నాలుగు", "nalugu"), 5: ("ఐదు", "aidu"),
    6: ("ఆరు", "aru"), 7: ("ఏడు", "edu"), 8: ("ఎనిమిది", "enimidi"), 9: ("తొమ్మిది", "tommidi"),
}
MULTIBHASHI_TELUGU_COMPOUNDS: list[tuple[int, str, str]] = [
    (100, "వంద", "Vanda"),
    (101, "నూట ఒకటి", "Nuta okati"),
    (115, "నూట పదిహేను", "Nuta padihenu"),
    (200, "రెండు వందలు", "Rendu vandalu"),
    (500, "ఐదు వందలు", "Aidu vandalu"),
    (850, "ఎనిమిదివందల యాభై", "Enimidivandala yabhai"),
    (1000, "వెయ్యి", "Veyyi"),
    (3500, "మూడు వేల ఐదు వందల", "Mudu vela aidu vandala"),
    (10000, "పది వేలు", "Padi velu"),
    (91250, "తొంభై ఒకవేల రెండు వందల యాబై", "tombhai oka vela Rendu vandala yabai"),
    (100000, "ఒక లక్ష", "Oka laksa"),
    (276493, "రెండు లక్షల డెబ్బై ఆరువేల నాలుగువందల తొంభై మూడు", "Rendu laksalu debbai aru vela naluguvandala tombhai mudu"),
    (1000000, "పది లక్షలు", "Padi laksalu"),
    (10000000, "ఒక కోటి", "oka koti"),
    (100000000, "పది కోట్లు", "Padi kotlu"),
]

# T3: https://ling-app.com/telugu/telugu-numbers/ . The tool repeated the 11-19
# Telugu-script column on rows 21-29, so only the Roman forms of those rows are kept.
LING_APP_TELUGU: dict[int, tuple[str, str]] = {
    0: ("సున్నా", "Sunna"), 1: ("ఒకటి", "Okati"), 2: ("రెండు", "Rendu"), 3: ("మూడు", "Moodu"), 4: ("నాలుగు", "Naalugu"),
    5: ("అయిదు", "Ayedu"), 6: ("ఆరు", "Aaru"), 7: ("ఏడు", "Eadu"), 8: ("ఎనిమిది", "Eanimidi"), 9: ("తొమ్మిది", "Thommidi"),
    10: ("పది", "Padhi"), 11: ("పదకుండు", "Padakundu"), 12: ("పన్నెండు", "Pannendu"), 13: ("పదమూడు", "Padamoodu"),
    14: ("పద్నాలుగు", "Padnalugu"), 15: ("పదిహేను", "Padihenu"), 16: ("పదహారు", "Padaharu"), 17: ("పదిహేడు", "Padihedu"),
    18: ("పద్దెనిమిది", "Paddenimidi"), 19: ("పంతొమ్మిది", "Pantommidi"), 20: ("ఇరవై", "Eravai"), 30: ("ముప్పై", "Muppai"),
    40: ("నలభై", "Nalabai"), 60: ("అరవై", "Aravai"), 70: ("డెబ్భై", "Debbai"), 80: ("ఎనభై", "Enabai"), 90: ("తొంబై", "Tombai"),
    100: ("వంద", "Vanda"), 1000: ("వెయ్యి", "Veyyi"), 100000: ("లక్ష", "Laksha"), 10000000: ("కోటి", "Koti"),
}
LING_APP_TELUGU_COMPOUNDS: list[tuple[int, str, str]] = [
    (21, "ఇరవై ఒకటి", "Eravai Okati"),
    (22, "ఇరవై రెండు", "Eravai Rendu"),
    (25, "ఇరవై అయిదు", "Eravai Ayidu"),
    (29, "ఇరవై తొమ్మిది", "Eravai Tommidi"),
    (100, "నూరు", "Nooru"),
    (101, "నూట ఒకటి", "Noota Okkati"),
    (105, "నూట అయిదు", "Noota Ayidu"),
    (120, "నూట ఇరవై", "Noota Eravai"),
    (140, "నూట నలభై", "Noota Nalabai"),
    (150, "నూట యాభై", "Noota Yabai"),
    (10000, "పది వేలు", "Padi Velu"),
    (1000000, "పది లక్షలు", "Padi Lakshalu"),
    (100000000, "పది కోట్లు", "Padi Kotlu"),
    (1000000000, "వంద కోట్లు", "Vanda Kotlu"),
]

# T4: https://preply.com/en/blog/numbers-in-telugu (partial list).
PREPLY_TELUGU: dict[int, str] = {
    0: "సున్నా", 1: "ఒకటి", 2: "రెండు", 3: "మూడు", 4: "నాలుగు", 5: "ఐదు", 6: "ఆరు", 7: "ఏడు", 8: "ఎనిమిది", 9: "తొమ్మిది", 10: "పది",
    11: "పదకొండు", 14: "పద్నాలుగు", 15: "పదిహైదు", 19: "పందొమ్మిది", 20: "ఇరవై", 30: "ముప్పై", 40: "నలభై", 50: "యాభై", 60: "అరవై",
    70: "దెబ్బై", 80: "ఎనభై", 90: "తొంభై", 100: "వంద", 100000: "లక్ష",
}

# Wiktionary, Category:Telugu cardinal numbers. Values assigned by hand.
# https://en.wiktionary.org/wiki/Category:Telugu_cardinal_numbers
WIKTIONARY_TELUGU: dict[str, int] = {
    "అరవై": 60, "అష్టాదశము": 18, "ఆరు": 6, "ఇరవై": 20, "ఇరవైతొమ్మిది": 29, "ఇరవైనాలుగు": 24, "ఇరవైమూడు": 23, "ఇరవైయారు": 26,
    "ఇరవైయెనిమిది": 28, "ఇరవైయేడు": 27, "ఇరవైయైదు": 25, "ఇరవైయొకటి": 21, "ఇరవైరెండు": 22, "ఇరువది": 20, "ఎనిమిది": 8,
    "ఏకాదశము": 11, "ఏడు": 7, "ఏడ్నూరు": 700, "ఏబది": 50, "ఐదు": 5, "ఒకటి": 1, "చతుర్దశము": 14, "తొమ్మన్నూరు": 900,
    "తొమ్మిది": 9, "త్రయోదశము": 13, "త్రింశత్తు": 30, "ద్వాదశము": 12, "నలభై": 40, "నలభైతొమ్మిది": 49, "నలభైనాలుగు": 44,
    "నలభైమూడు": 43, "నలభైయారు": 46, "నలభైయెనిమిది": 48, "నలభైయేడు": 47, "నలభైయైదు": 45, "నలభైయొకటి": 41, "నలభైరెండు": 42,
    "నలుబది": 40, "నాలుగు": 4, "నూటనలభైనాలుగు": 144, "నూటపదహారు": 116, "నూటపది": 110, "నూరు": 100, "పండ్రెండు": 12,
    "పందొమ్మిది": 19, "పదకొండు": 11, "పదమూడు": 13, "పదహారు": 16, "పది": 10, "పదియేడు": 17, "పదివేలు": 10000, "పదిహేడు": 17,
    "పదిహేను": 15, "పదునొకండు": 11, "పద్దెనిమిది": 18, "పద్నాలుగు": 14, "మున్నూరు": 300, "ముప్పది": 30, "ముప్పదియారు": 36,
    "ముప్పై": 30, "ముప్పైతొమ్మిది": 39, "ముప్పైనాలుగు": 34, "ముప్పైమూడు": 33, "ముప్పైయారు": 36, "ముప్పైయెనిమిది": 38,
    "ముప్పైయేడు": 37, "ముప్పైయైదు": 35, "ముప్పైయొకటి": 31, "ముప్పైరెండు": 32, "మూడు": 3, "యాభై": 50, "రెండు": 2, "లక్ష": 100000,
    "వంద": 100, "వింశతి": 20, "వెయ్యి": 1000, "వేయి": 1000, "శతము": 100, "సప్తము": 7, "సహస్రము": 1000, "సున్న": 0,
}

# Telugu fractions. Wiktionary entries for పావు and అర, and the Ling App page via
# a search snippet ("Half is Sagam, Artha or Ara, and the quarter is Paavu",
# "3/4, or three quarters, is Muppavu").
TELUGU_FRACTIONS: list[tuple[str, Fraction]] = [
    ("అర", Fraction(1, 2)),
    ("సగం", Fraction(1, 2)),
    ("సగము", Fraction(1, 2)),
    ("అర్ధము", Fraction(1, 2)),
    ("పావు", Fraction(1, 4)),
    ("ముప్పావు", Fraction(3, 4)),
    ("ara", Fraction(1, 2)),
    ("sagam", Fraction(1, 2)),
    ("artha", Fraction(1, 2)),
    ("paavu", Fraction(1, 4)),
    ("muppavu", Fraction(3, 4)),
]

# Preply, "Telling the time in Telugu".
# https://preply.com/en/blog/telling-the-time-in-telugu/
# Clock phrases: (text, 24-hour clock value). The page gives the time of day.
PREPLY_TELUGU_CLOCK: list[tuple[str, str]] = [
    ("సాయంత్రం ఆరు గంటలకు కలుద్దాం", "18:00"),
    ("ఉదయం ఎనిమిది గంటలకు వస్తుంది", "08:00"),
]
# Hours-and-minutes phrases: (text, total minutes, the HH:MM the page gives).
PREPLY_TELUGU_HOURS_MINUTES: list[tuple[str, int, str]] = [
    ("ఐదు గంటలు అర", 330, "05:30"),
    ("ఏడు గంటలు ముప్పై నిమిషాలు", 450, "07:30"),
    ("ఎనిమిది గంటలు ముప్పై నిమిషాలు", 510, "08:30"),
    ("నాలుగు గంటలు పావు", 255, "04:15"),
    ("నాలుగు గంటలు పదిహేను నిమిషాలు", 255, "04:15"),
    ("ఆరు గంటలు పది నిమిషాలు", 370, "06:10"),
    ("తొమ్మిది గంటలు నలభై ఐదు నిమిషాలు", 585, "09:45"),
    ("పన్నెండు గంటలు ఐదు నిమిషాలు", 725, "12:05"),
    ("మూడు గంటలు ఇరవై ఐదు నిమిషాలు", 205, "03:25"),
]

# Search-result snippets for the same pages. Weaker evidence than a fetched page.
POLYGLOTCLUB_AND_SUBLEARN_SNIPPETS: dict[int, tuple[str, ...]] = {
    18: ("పద్ధెనిమిది",),
    19: ("పందొమ్మది",),
    15: ("పదహేను",),
}
