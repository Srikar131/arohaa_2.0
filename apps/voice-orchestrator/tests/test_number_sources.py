"""Cross-check of the number tables against public references.

Every form in ``number_sources.py`` must parse to the value its source gives.
Each form is wrapped in a currency unit so the determiner and context rules do
not affect a bare word.
"""

from __future__ import annotations

from collections.abc import Iterator
from fractions import Fraction

import pytest
from pipeline import number_normalizer as normalizer
from pipeline.number_normalizer import NumberKind, find_numbers, is_near_miss, normalize_word

from tests import number_sources as src

_IAST_TO_ASCII = str.maketrans(
    {
        "ā": "a",
        "ī": "i",
        "ū": "u",
        "ṭ": "t",
        "ḍ": "d",
        "ṇ": "n",
        "ṅ": "n",
        "ñ": "n",
        "ṛ": "r",
        "ḥ": "h",
        "ṣ": "sh",
        "ś": "sh",
        "'": "",
    }
)


def ascii_from_iast(word: str) -> str:
    """Render an IAST word in plain Roman letters ('c' is written 'ch')."""
    plain = word.translate(_IAST_TO_ASCII)
    out: list[str] = []
    for index, letter in enumerate(plain):
        if letter == "c" and plain[index + 1 : index + 2] != "h":
            out.append("ch")
        else:
            out.append(letter)
    return "".join(out)


def _assert_parses(word: str, value: object) -> None:
    text = f"{word} rupees"
    expressions = find_numbers(text)
    assert len(expressions) == 1, f"{word!r} -> {expressions}"
    expression = expressions[0]
    assert expression.kind is NumberKind.CURRENCY, f"{word!r} -> {expression}"
    assert expression.value == value, f"{word!r}: expected {value}, got {expression}"


def _single_word_cases() -> Iterator[tuple[str, str, int]]:
    for value, forms in src.WIKIPEDIA_HINDUSTANI_IAST.items():
        for form in forms:
            yield "wikipedia-roman", ascii_from_iast(form), value
    for value, (native, roman) in src.MULTIBHASHI_HINDI.items():
        yield "multibhashi-hi", native, value
        yield "multibhashi-hi-roman", roman, value
    for value, word in src.ENGTOHINDI_31_TO_99.items():
        yield "engtohindi", word, value
    for value, word in src.BEELINGUAPP_HINDI_NATIVE.items():
        yield "beelinguapp", word, value
    for value, word in src.BEELINGUAPP_HINDI_ROMAN.items():
        yield "beelinguapp-roman", word, value
    for word, value in src.WIKTIONARY_HINDI.items():
        yield "wiktionary-hi", word, value
    for word, value in src.WIKTIONARY_HINDI_SCALE.items():
        yield "wiktionary-hi-scale", word, value
    for value, forms in src.LINGUANAUT_HINDI.items():
        for form in forms:
            yield "linguanaut", form, value
    for value, word in src.NEPALILANGUAGE_HINDI_0_TO_30.items():
        yield "nepalilanguage", word, value
    for value, (native, roman) in src.LANGUAGESANDNUMBERS_TELUGU.items():
        yield "languagesandnumbers", native, value
        yield "languagesandnumbers-roman", roman, value
    for value, (native, roman) in src.MULTIBHASHI_TELUGU_1_TO_20.items():
        yield "multibhashi-te", native, value
        yield "multibhashi-te-roman", roman, value
    for value, (native, roman) in src.MULTIBHASHI_TELUGU_TENS.items():
        yield "multibhashi-te-tens", native, value
        yield "multibhashi-te-tens-roman", roman, value
    for value, (native, roman) in src.LING_APP_TELUGU.items():
        yield "ling-app", native, value
        yield "ling-app-roman", roman, value
    for value, word in src.PREPLY_TELUGU.items():
        yield "preply", word, value
    for word, value in src.WIKTIONARY_TELUGU.items():
        yield "wiktionary-te", word, value
    for value, forms in src.POLYGLOTCLUB_AND_SUBLEARN_SNIPPETS.items():
        for form in forms:
            yield "snippet", form, value


SINGLE_WORDS = list(_single_word_cases())


@pytest.mark.parametrize(
    ("source", "word", "value"), SINGLE_WORDS, ids=[f"{i}-{case[0]}" for i, case in enumerate(SINGLE_WORDS)]
)
def test_every_source_word_parses_to_its_value(source: str, word: str, value: int) -> None:
    _assert_parses(word, value)


def _compound_cases() -> Iterator[tuple[str, str, int]]:
    for value, native, roman in src.MULTIBHASHI_HINDI_COMPOUNDS:
        yield "multibhashi-hi", native, value
        yield "multibhashi-hi-roman", roman, value
    for words, value in src.WIKTIONARY_HINDI_COMPOUNDS.items():
        yield "wiktionary-hi", words, value
    for value, native, roman in src.LANGUAGESANDNUMBERS_TELUGU_COMPOUNDS:
        yield "languagesandnumbers", native, value
        yield "languagesandnumbers-roman", roman, value
    for value, native, roman in src.MULTIBHASHI_TELUGU_COMPOUNDS:
        yield "multibhashi-te", native, value
        yield "multibhashi-te-roman", roman, value
    for value, native, roman in src.LING_APP_TELUGU_COMPOUNDS:
        yield "ling-app", native, value
        yield "ling-app-roman", roman, value


COMPOUNDS = list(_compound_cases())


@pytest.mark.parametrize(
    ("source", "words", "value"), COMPOUNDS, ids=[f"{i}-{case[0]}" for i, case in enumerate(COMPOUNDS)]
)
def test_every_source_compound_parses_to_its_value(source: str, words: str, value: int) -> None:
    _assert_parses(words, value)


def test_multibhashi_telugu_21_to_99_compose() -> None:
    """Multibhashi lists every two-part number; the rows are tens plus units."""
    checked = 0
    for tens, (native_tens, roman_tens) in src.MULTIBHASHI_TELUGU_TENS.items():
        for unit, (native_unit, roman_unit) in src.MULTIBHASHI_TELUGU_UNITS_IN_COMPOUNDS.items():
            _assert_parses(f"{native_tens} {native_unit}", tens + unit)
            _assert_parses(f"{roman_tens} {roman_unit}", tens + unit)
            checked += 2
    assert checked == 144


@pytest.mark.parametrize(
    ("source", "words", "value"),
    src.HINDI_FRACTION_CASES,
    ids=[f"{i}-{c[0]}" for i, c in enumerate(src.HINDI_FRACTION_CASES)],
)
def test_hindi_fraction_words_match_the_references(source: str, words: str, value: object) -> None:
    _assert_parses(words, value)


@pytest.mark.parametrize(("words", "minutes", "kind"), src.HINDI_FRACTION_UNIT_CASES)
def test_hindi_fraction_words_with_time_units(words: str, minutes: int, kind: str) -> None:
    expressions = find_numbers(words)
    assert len(expressions) == 1, expressions
    assert expressions[0].kind.value == kind
    assert expressions[0].value == minutes


@pytest.mark.parametrize(("word", "value"), src.TELUGU_FRACTIONS)
def test_telugu_fraction_words_match_the_references(word: str, value: Fraction) -> None:
    _assert_parses(word, value)


@pytest.mark.parametrize(("text", "clock"), src.PREPLY_TELUGU_CLOCK)
def test_telugu_clock_phrases_from_the_reference(text: str, clock: str) -> None:
    expressions = find_numbers(text)
    assert len(expressions) == 1, expressions
    assert expressions[0].kind is NumberKind.CLOCK_TIME
    assert expressions[0].value == clock


@pytest.mark.parametrize(("text", "minutes", "clock"), src.PREPLY_TELUGU_HOURS_MINUTES)
def test_telugu_hours_and_minutes_carry_both_readings(text: str, minutes: int, clock: str) -> None:
    expressions = find_numbers(text)
    assert len(expressions) == 1, expressions
    assert expressions[0].kind is NumberKind.DURATION
    assert expressions[0].value == minutes
    assert expressions[0].alternate_clock == clock


@pytest.mark.parametrize(
    ("text", "minutes"),
    [("2 hours 30 minutes", 150), ("do ghante tees minute", 150), ("दो घंटे दस मिनट", 130)],
)
def test_hours_and_minutes_in_other_languages_are_one_duration(text: str, minutes: int) -> None:
    expressions = find_numbers(text)
    assert len(expressions) == 1, expressions
    assert expressions[0].kind is NumberKind.DURATION
    assert expressions[0].value == minutes
    assert expressions[0].alternate_clock is None


@pytest.mark.parametrize(
    ("text", "clock"),
    [("पांच बजकर दस मिनट", "05:10"), ("शाम पांच बजकर दस मिनट", "17:10"), ("paanch bajkar das minute", "05:10")],
)
def test_hindi_bajkar_with_minutes_is_a_clock_time(text: str, clock: str) -> None:
    expressions = find_numbers(text)
    assert len(expressions) == 1, expressions
    assert expressions[0].kind is NumberKind.CLOCK_TIME
    assert expressions[0].value == clock


@pytest.mark.parametrize(
    ("text", "clock"),
    [
        ("పదింటికి వస్తాను", "10:00"),
        ("ఐదింటికి వస్తాను", "05:00"),
        ("సాయంత్రం ఐదింటికి వస్తాను", "17:00"),
        ("ఉదయం తొమ్మిదింటికి వస్తాను", "09:00"),
        ("ఒంటిగంటకు వస్తాను", "01:00"),
        ("padintiki vastanu", "10:00"),
        ("sayantram aidintiki vastanu", "17:00"),
    ],
)
def test_telugu_at_n_oclock_words_are_clock_times(text: str, clock: str) -> None:
    expressions = find_numbers(text)
    assert len(expressions) == 1, expressions
    assert expressions[0].kind is NumberKind.CLOCK_TIME
    assert expressions[0].value == clock


COMMON_ROMAN_WORDS = [
    "hello",
    "namaskaram",
    "namaste",
    "namaskar",
    "thanks",
    "thank",
    "please",
    "sorry",
    "welcome",
    "regards",
    "sir",
    "madam",
    "garu",
    "ji",
    "bhai",
    "anna",
    "akka",
    "amma",
    "appa",
    "kaise",
    "kaisa",
    "kaisi",
    "hain",
    "hoon",
    "rahi",
    "raha",
    "rahe",
    "kya",
    "kyun",
    "kab",
    "kahan",
    "kaun",
    "kitna",
    "kitne",
    "kitni",
    "iska",
    "uska",
    "unka",
    "aapka",
    "aapki",
    "aapke",
    "mera",
    "meri",
    "mere",
    "hamara",
    "hamari",
    "madad",
    "sahayata",
    "jankari",
    "jaankari",
    "samay",
    "samaya",
    "baje",
    "din",
    "raat",
    "subah",
    "shaam",
    "dopahar",
    "aaj",
    "abhi",
    "jaldi",
    "turant",
    "thoda",
    "thodi",
    "kuch",
    "sab",
    "sabhi",
    "bahut",
    "zyada",
    "kam",
    "clinic",
    "hospital",
    "doctor",
    "nurse",
    "patient",
    "appointment",
    "booking",
    "consultation",
    "dental",
    "teeth",
    "root",
    "canal",
    "treatment",
    "checkup",
    "xray",
    "scan",
    "report",
    "medicine",
    "prescription",
    "fees",
    "charges",
    "price",
    "cost",
    "rate",
    "amount",
    "total",
    "payment",
    "card",
    "cash",
    "upi",
    "receipt",
    "bill",
    "invoice",
    "gst",
    "address",
    "location",
    "landmark",
    "pincode",
    "road",
    "street",
    "area",
    "city",
    "hyderabad",
    "secunderabad",
    "bangalore",
    "mumbai",
    "delhi",
    "chennai",
    "kondapur",
    "madhapur",
    "gachibowli",
    "banjara",
    "jubilee",
    "hitech",
    "timing",
    "timings",
    "hours",
    "minutes",
    "seconds",
    "week",
    "month",
    "year",
    "today",
    "tomorrow",
    "yesterday",
    "morning",
    "evening",
    "afternoon",
    "night",
    "confirm",
    "confirmed",
    "cancel",
    "cancelled",
    "reschedule",
    "available",
    "unavailable",
    "sure",
    "okay",
    "right",
    "correct",
    "wrong",
    "yes",
    "maybe",
    "definitely",
    "certainly",
    "exactly",
    "telugu",
    "hindi",
    "english",
    "language",
    "speak",
    "understand",
    "repeat",
    "again",
    "once",
    "more",
    "meeku",
    "naaku",
    "maaku",
    "manaku",
    "mee",
    "naa",
    "maa",
    "memu",
    "nenu",
    "meeru",
    "vaaru",
    "avaru",
    "emi",
    "enti",
    "enduku",
    "ela",
    "eppudu",
    "ekkada",
    "evaru",
    "entha",
    "enta",
    "ayindi",
    "avutundi",
    "untundi",
    "undi",
    "ledu",
    "kaadu",
    "avunu",
    "sare",
    "cheppandi",
    "chestanu",
    "chestamu",
    "vastanu",
    "vastamu",
    "vellandi",
    "randi",
    "ivvandi",
    "cheyandi",
    "teesukondi",
    "aagandi",
    "pettandi",
    "choodandi",
    "maatladandi",
    "adugutanu",
    "telusukuntanu",
    "abbayi",
    "ammayi",
    "pillalu",
    "peddalu",
    "kotha",
    "paatha",
    "manchi",
    "chedda",
    "ekkuva",
    "takkuva",
    "konchem",
    "chala",
    "anni",
    "emiti",
    "paisalu",
    "dabbulu",
    "kharchu",
    "dhara",
    "ghantalu",
    "nimishalu",
    "rojulu",
    "nela",
    "samvatsaram",
    "vijayawada",
    "visakhapatnam",
    "tirupati",
    "warangal",
    "guntur",
    "nellore",
    "kurnool",
    "karimnagar",
    "nizamabad",
    "khammam",
    "ramesh",
    "suresh",
    "mahesh",
    "ganesh",
    "lakshmi",
    "saraswathi",
    "parvathi",
    "krishna",
    "rama",
    "sita",
    "gita",
    "meena",
    "meera",
    "latha",
    "sudha",
    "radha",
    "rani",
    "devi",
    "sai",
    "srinivas",
    "venkat",
    "venkatesh",
    "ravi",
    "kumar",
    "reddy",
    "rao",
    "naidu",
    "sharma",
    "verma",
    "gupta",
    "singh",
    "yadav",
    "chowdary",
    "slot",
    "khali",
    "full",
    "booked",
    "waiting",
    "queue",
    "token",
    "number",
    "phone",
    "mobile",
    "whatsapp",
    "message",
    "callback",
    "wait",
    "hold",
    "moment",
    "second",
    "minute",
    "check",
    "checking",
    "verify",
    "verifying",
    "confirming",
    "insurance",
    "policy",
    "claim",
    "reimbursement",
    "tpa",
    "cashless",
    "approval",
    "documents",
    "aadhaar",
    "chicken",
    "mutton",
    "biryani",
    "hotel",
    "restaurant",
    "menu",
    "order",
    "delivery",
    "pickup",
    "takeaway",
    "service",
    "repair",
    "installation",
    "warranty",
    "guarantee",
    "replacement",
    "spare",
    "parts",
    "aapko",
    "batana",
    "hai",
    "sakti",
    "sakta",
    "sakte",
    "karna",
    "karenge",
    "karungi",
    "karunga",
    "dijiye",
    "kijiye",
    "batayein",
    "bataiye",
    "suniye",
    "dekhiye",
    "namaskaramandi",
    "dhanyavadalu",
    "dhanyavaad",
    "shukriya",
    "meherbani",
    "kripya",
    "khula",
    "khuli",
    "band",
    "bandh",
    "chalu",
    "shuru",
    "khatam",
    "poora",
    "poori",
    "adhura",
    "ledandi",
    "kadandi",
    "avunandi",
    "sarendi",
    "sareandi",
]

COMMON_TELUGU_WORDS = [
    "నమస్కారం",
    "నమస్తే",
    "ధన్యవాదాలు",
    "దయచేసి",
    "క్షమించండి",
    "సార్",
    "మేడమ్",
    "గారు",
    "అండీ",
    "అన్నయ్య",
    "అక్క",
    "అమ్మ",
    "నాన్న",
    "మీకు",
    "నాకు",
    "మాకు",
    "మనకు",
    "మీ",
    "నా",
    "మా",
    "మేము",
    "నేను",
    "మీరు",
    "వారు",
    "ఎవరు",
    "ఏమి",
    "ఎందుకు",
    "ఎలా",
    "ఎప్పుడు",
    "ఎక్కడ",
    "ఎంత",
    "అయింది",
    "అవుతుంది",
    "ఉంటుంది",
    "ఉంది",
    "లేదు",
    "కాదు",
    "అవును",
    "సరే",
    "చెప్పండి",
    "చేస్తాను",
    "చేస్తాము",
    "వస్తాను",
    "వస్తాము",
    "వెళ్ళండి",
    "రండి",
    "ఇవ్వండి",
    "చేయండి",
    "తీసుకోండి",
    "ఆగండి",
    "పెట్టండి",
    "చూడండి",
    "మాట్లాడండి",
    "అడుగుతాను",
    "క్లినిక్",
    "ఆసుపత్రి",
    "డాక్టర్",
    "నర్స్",
    "రోగి",
    "అపాయింట్మెంట్",
    "బుకింగ్",
    "కన్సల్టేషన్",
    "దంత",
    "పళ్ళు",
    "రూట్",
    "కెనాల్",
    "చికిత్స",
    "చెకప్",
    "స్కాన్",
    "రిపోర్ట్",
    "మందులు",
    "ఫీజు",
    "చార్జీలు",
    "ధర",
    "ఖర్చు",
    "మొత్తం",
    "చెల్లింపు",
    "కార్డు",
    "నగదు",
    "రసీదు",
    "బిల్లు",
    "అడ్రస్",
    "చిరునామా",
    "ల్యాండ్మార్క్",
    "పిన్కోడ్",
    "రోడ్డు",
    "వీధి",
    "ప్రాంతం",
    "హైదరాబాద్",
    "సికింద్రాబాద్",
    "మాధాపూర్",
    "గచ్చిబౌలి",
    "బంజారా",
    "తెరిచి",
    "మూసి",
    "సమయం",
    "సమయాలు",
    "ఇప్పుడు",
    "ఉదయం",
    "సాయంత్రం",
    "మధ్యాహ్నం",
    "రాత్రి",
    "ధృవీకరించండి",
    "నిర్ధారించండి",
    "రద్దు",
    "మార్పు",
    "అందుబాటులో",
    "ఖచ్చితంగా",
    "సరియైన",
    "తప్పు",
    "తెలుగు",
    "హిందీ",
    "ఇంగ్లీష్",
    "భాష",
    "మాట్లాడతాను",
    "అర్థం",
    "మళ్ళీ",
    "ఇంకోసారి",
    "నమస్కారములు",
    "శ్రీ",
    "సాయి",
    "మీరా",
    "అరోహ్హా",
    "అసిస్టెంట్",
    "మాట్లాడుతోంది",
    "కృతజ్ఞతలు",
    "వేచి",
    "తనిఖీ",
    "కనుక్కుని",
    "చెప్తాను",
    "పార్కింగ్",
    "డిస్కౌంట్",
    "ఇంటికి",
    "ఉచితం",
    "అప్పు",
    "ఇన్సూరెన్స్",
]

COMMON_HINDI_WORDS = [
    "नमस्ते",
    "नमस्कार",
    "धन्यवाद",
    "कृपया",
    "क्षमा",
    "माफ़",
    "सर",
    "मैडम",
    "जी",
    "भाई",
    "बहन",
    "माता",
    "पिता",
    "आप",
    "मैं",
    "हम",
    "तुम",
    "वह",
    "वे",
    "कौन",
    "क्या",
    "क्यों",
    "कब",
    "कहाँ",
    "कैसे",
    "कितना",
    "मेरा",
    "मेरी",
    "आपका",
    "आपकी",
    "हमारा",
    "हमारी",
    "बताइए",
    "बताएंगे",
    "करेंगे",
    "करूंगी",
    "करूँगा",
    "दीजिए",
    "कीजिए",
    "सुनिए",
    "देखिए",
    "लीजिए",
    "रुकिए",
    "चलिए",
    "जाइए",
    "आइए",
    "क्लिनिक",
    "अस्पताल",
    "डॉक्टर",
    "मरीज",
    "अपॉइंटमेंट",
    "बुकिंग",
    "परामर्श",
    "दांत",
    "इलाज",
    "जांच",
    "रिपोर्ट",
    "दवाई",
    "फीस",
    "शुल्क",
    "कीमत",
    "दाम",
    "कुल",
    "भुगतान",
    "कार्ड",
    "नकद",
    "बिल",
    "रसीद",
    "पार्किंग",
    "बीमा",
    "छूट",
    "घर",
    "मुफ्त",
    "उधार",
    "पता",
    "स्थान",
    "शहर",
    "सड़क",
    "गली",
    "इलाका",
    "हैदराबाद",
    "मुंबई",
    "दिल्ली",
    "बेंगलुरु",
    "समय",
    "सुबह",
    "शाम",
    "दोपहर",
    "रात",
    "अभी",
    "जल्दी",
    "खुला",
    "बंद",
    "पुष्टि",
    "रद्द",
    "बदलना",
    "उपलब्ध",
    "बिल्कुल",
    "सही",
    "गलत",
    "हाँ",
    "नहीं",
    "हिंदी",
    "तेलुगू",
    "अंग्रेज़ी",
    "भाषा",
    "समझ",
    "दोबारा",
    "फिर",
    "असिस्टेंट",
    "मीरा",
    "साई",
    "श्री",
    "बात",
    "रही",
    "हूँ",
    "सकती",
    "सकते",
    "मदद",
    "जानकारी",
]


@pytest.mark.parametrize("word", COMMON_ROMAN_WORDS + COMMON_TELUGU_WORDS + COMMON_HINDI_WORDS)
def test_common_words_are_not_near_misses_of_the_expanded_tables(word: str) -> None:
    assert not is_near_miss(normalize_word(word)), word


def test_no_number_word_means_two_different_numbers() -> None:
    """The table builder overwrites silently, so a collision would otherwise go unnoticed."""
    owners: dict[str, set[object]] = {}
    value_tables = (
        normalizer._HI_NATIVE,
        normalizer._HI_ROMAN,
        normalizer._TE_UNITS_NATIVE,
        normalizer._TE_TENS_NATIVE,
        normalizer._TE_UNITS_ROMAN,
        normalizer._TE_TENS_ROMAN,
    )
    for table in value_tables:
        for value, forms in table.items():
            for form in forms:
                owners.setdefault(normalize_word(form), set()).add(value)
    for fractions in (normalizer._FRACTION_CARDS, normalizer._ADD_FRACTIONS):
        for form, fraction in fractions.items():
            owners.setdefault(normalize_word(form), set()).add(fraction)
    for key, morph in normalizer._MORPHS.items():
        if key in owners:
            owners[key].add(morph[1])
    collisions = {key: values for key, values in owners.items() if len(values) > 1}
    assert len(owners) > 800
    assert not collisions, collisions
