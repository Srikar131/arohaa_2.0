"""Synthetic caller turns for the benchmark, in the five language modes the brief names.

Telugu and Hindi words are in native script and English words in Latin script (SC-143). Each block of 25
turns covers every language mode with every intent, so a run of any multiple of 25 is balanced.

Three history shapes settle the documentation conflict in P0-V1 Q5:
    none                        the first turn of a call
    text_only                   an earlier exchange, text only, no thought signature
    truncated_last_assistant    the same, with the last assistant turn cut mid-sentence, as after a barge-in

The assistant turns in a history hold what the model would have produced: the header line, then speech.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Final

from fact_graph import DEFAULT_CATALOG_ITEMS, SERVICES, Service, item_id

LANGUAGE_MODES: Final = ("te-IN", "hi-IN", "en-IN", "tenglish", "hinglish")
INTENTS: Final = ("price", "policy", "hours", "small_talk", "unknown")

HISTORY_NONE: Final = "none"
HISTORY_TEXT_ONLY: Final = "text_only"
HISTORY_TRUNCATED: Final = "truncated_last_assistant"

_TURNS_PER_BLOCK: Final = len(LANGUAGE_MODES) * len(INTENTS)
#: Per block: half of all blocks have no history, a quarter each have the other two shapes.
_HISTORY_BY_BLOCK: Final = (HISTORY_NONE, HISTORY_TEXT_ONLY, HISTORY_NONE, HISTORY_TRUNCATED)

_TRUNCATE_FRACTION: Final = 0.6

_TEMPLATES: Final[dict[str, dict[str, tuple[str, ...]]]] = {
    "te-IN": {
        "price": (
            "{te} ధర ఎంత?",
            "{te} కి ఎంత అవుతుంది?",
            "{te} చార్జీలు ఎంత ఉంటాయి సార్?",
            "మీ దగ్గర {te} ఎంత ఖర్చు అవుతుంది?",
        ),
        "policy": (
            "మీ క్లినిక్ దగ్గర కార్ పార్కింగ్ ఉందా?",
            "వీల్ చైర్ లో రావచ్చా?",
            "డాక్టర్ గారు ఇంటికి వచ్చి చూస్తారా?",
            "డబ్బులు తర్వాత ఇస్తాను, అప్పు ఇస్తారా?",
        ),
        "hours": (
            "మీ క్లినిక్ ఎప్పుడు తెరుస్తారు?",
            "ఆదివారం క్లినిక్ తెరిచి ఉంటుందా?",
            "సాయంత్రం ఎన్ని గంటల వరకు ఉంటారు?",
            "సోమవారం పొద్దున్న ఎన్ని గంటలకు వస్తే బాగుంటుంది?",
        ),
        "small_talk": (
            "నమస్కారం అండీ, బాగున్నారా?",
            "మీరు మనిషా లేక కంప్యూటరా?",
            "మీ పేరు ఏంటి?",
            "థాంక్స్ అండీ, చాలా సహాయం చేశారు.",
        ),
        "unknown": (
            "క్యాష్‌లెస్ ఇన్సూరెన్స్ తీసుకుంటారా?",
            "లేజర్ తో పళ్ళ చికిత్స చేస్తారా?",
            "నెలవారీ వాయిదాలలో కట్టవచ్చా?",
            "బంగారు క్యాప్ వేస్తారా, ఎంత అవుతుంది?",
        ),
    },
    "hi-IN": {
        "price": (
            "{hi} का कितना खर्च आएगा?",
            "{hi} की कीमत क्या है?",
            "{hi} कितने का है?",
            "आपके यहां {hi} का चार्ज कितना है?",
        ),
        "policy": (
            "क्लिनिक के पास कार पार्किंग है क्या?",
            "क्या व्हीलचेयर से आ सकते हैं?",
            "क्या डॉक्टर साहब घर आकर देख सकते हैं?",
            "पैसे बाद में दे दूं तो चलेगा क्या, उधार मिलेगा?",
        ),
        "hours": (
            "आपका क्लिनिक कितने बजे खुलता है?",
            "रविवार को क्लिनिक खुला रहता है क्या?",
            "शाम को कब तक खुला रहता है?",
            "सोमवार सुबह कितने बजे आना ठीक रहेगा?",
        ),
        "small_talk": (
            "नमस्ते जी, कैसे हैं आप?",
            "आप इंसान हैं या कंप्यूटर?",
            "आपका नाम क्या है?",
            "शुक्रिया जी, आपने बहुत मदद की।",
        ),
        "unknown": (
            "क्या आप कैशलेस इंश्योरेंस लेते हैं?",
            "क्या लेज़र से दांतों का इलाज होता है?",
            "क्या किश्तों में पैसे दे सकते हैं?",
            "क्या सोने की कैप लगाते हैं, कितना खर्च होगा?",
        ),
    },
    "en-IN": {
        "price": (
            "How much does {en} cost?",
            "What is the price of {en}?",
            "What do you charge for {en}?",
            "Can you tell me the charges for {en}?",
        ),
        "policy": (
            "Is there car parking near the clinic?",
            "Can someone in a wheelchair come to the clinic?",
            "Will the doctor visit my home?",
            "Can I pay later on credit?",
        ),
        "hours": (
            "What are your timings?",
            "Are you open on Sunday?",
            "Until what time are you open in the evening?",
            "What is a good time to come on Monday morning?",
        ),
        "small_talk": (
            "Hello, how are you today?",
            "Are you a real person or a computer?",
            "What is your name?",
            "Thanks a lot, that was helpful.",
        ),
        "unknown": (
            "Do you accept cashless insurance?",
            "Do you do laser dentistry?",
            "Can I pay in monthly EMIs?",
            "Do you fit gold crowns, and what do they cost?",
        ),
    },
    "tenglish": {
        "price": (
            "{te} price ఎంత?",
            "{te} charges ఎంత అవుతాయి?",
            "{en} కి cost ఎంత అవుతుంది?",
            "మీ clinic లో {te} price ఎంత ఉంటుంది?",
        ),
        "policy": (
            "clinic దగ్గర car parking ఉందా?",
            "wheelchair లో రావచ్చా?",
            "doctor గారు home visit చేస్తారా?",
            "payment తర్వాత ఇస్తాను, credit ఇస్తారా?",
        ),
        "hours": (
            "clinic timings ఏంటి?",
            "Sunday open ఉంటుందా?",
            "evening ఎన్ని గంటల వరకు open ఉంటుంది?",
            "Monday morning ఎప్పుడు రావాలి?",
        ),
        "small_talk": (
            "Hello అండీ, ఎలా ఉన్నారు?",
            "మీరు real person ఆ లేక AI ఆ?",
            "మీ name ఏంటి?",
            "Thanks అండీ, చాలా help చేశారు.",
        ),
        "unknown": (
            "cashless insurance తీసుకుంటారా?",
            "laser treatment చేస్తారా?",
            "EMI option ఉందా?",
            "gold crown వేస్తారా, cost ఎంత?",
        ),
    },
    "hinglish": {
        "price": (
            "{hi} का price क्या है?",
            "{hi} के charges कितने हैं?",
            "{en} का cost कितना आएगा?",
            "आपके clinic में {hi} का price कितना है?",
        ),
        "policy": (
            "clinic के पास car parking है क्या?",
            "wheelchair से आ सकते हैं क्या?",
            "doctor home visit करते हैं क्या?",
            "payment बाद में दूं तो credit मिलेगा?",
        ),
        "hours": (
            "clinic की timing क्या है?",
            "Sunday को open रहता है क्या?",
            "evening में कब तक open रहता है?",
            "Monday morning कब आना ठीक रहेगा?",
        ),
        "small_talk": (
            "Hello जी, कैसे हैं आप?",
            "आप real person हो या AI?",
            "आपका name क्या है?",
            "Thanks जी, बहुत help हो गई।",
        ),
        "unknown": (
            "cashless insurance लेते हैं क्या?",
            "laser treatment होता है क्या?",
            "EMI का option है क्या?",
            "gold crown लगाते हैं क्या, cost कितना होगा?",
        ),
    },
}

#: The earlier exchange used for the two history shapes: (caller, spoken reply), by language mode.
_EARLIER_EXCHANGE: Final[dict[str, tuple[str, str]]] = {
    "te-IN": ("కన్సల్టేషన్ ఫీజు ఎంత?", "సాధారణ దంత సంప్రదింపు ఫీజు ₹500 మాత్రమే సార్, ఎక్స్-రే అవసరమైతే ₹300 అదనం."),
    "hi-IN": (
        "परामर्श की फीस कितनी है?",
        "सामान्य दंत परामर्श की फीस ₹500 है जी, एक्स-रे की ज़रूरत पड़ी तो ₹300 अलग से लगेंगे।",
    ),
    "en-IN": (
        "What is the consultation fee?",
        "The general dental consultation fee is ₹500, and an X-ray if needed is ₹300 extra.",
    ),
    "tenglish": ("consultation fee ఎంత?", "General consultation fee ₹500 మాత్రమే sir, X-ray అవసరమైతే ₹300 extra."),
    "hinglish": (
        "consultation fee कितनी है?",
        "General consultation की fee ₹500 है जी, X-ray लगा तो ₹300 extra होगा।",
    ),
}


@dataclass(frozen=True)
class Turn:
    """One request of the benchmark."""

    turn_id: str
    language_mode: str
    intent: str
    user_text: str
    history: tuple[tuple[str, str], ...]
    history_kind: str
    expected_status: str


def earlier_header_line() -> str:
    """The header the earlier exchange's assistant turn carries."""
    return json.dumps(
        {
            "status": "VERIFIED",
            "item_price_claims": [
                {"item_id": item_id("consultation"), "quoted_inr": [500]},
                {"item_id": item_id("xray_single"), "quoted_inr": [300]},
            ],
            "escalation": False,
        },
        separators=(",", ":"),
    )


def _history_for(language_mode: str, kind: str) -> tuple[tuple[str, str], ...]:
    if kind == HISTORY_NONE:
        return ()
    caller, spoken = _EARLIER_EXCHANGE[language_mode]
    if kind == HISTORY_TRUNCATED:
        spoken = spoken[: int(len(spoken) * _TRUNCATE_FRACTION)]
    return (("user", caller), ("model", f"{earlier_header_line()}\n{spoken}"))


def _fill(template: str, service: Service) -> str:
    return template.format(te=service.telugu, hi=service.hindi, en=service.name.lower())


def build_turn_plan(turns: int, catalog_items: int = DEFAULT_CATALOG_ITEMS) -> list[Turn]:
    """A deterministic plan of `turns` requests, spread evenly over language modes, intents and histories."""
    catalog = SERVICES[:catalog_items]
    plan: list[Turn] = []
    for index in range(turns):
        language_mode = LANGUAGE_MODES[index % len(LANGUAGE_MODES)]
        intent = INTENTS[(index // len(LANGUAGE_MODES)) % len(INTENTS)]
        block = index // _TURNS_PER_BLOCK
        templates = _TEMPLATES[language_mode][intent]
        template = templates[block % len(templates)]
        service = catalog[(block * 7 + index) % len(catalog)]
        history_kind = _HISTORY_BY_BLOCK[block % len(_HISTORY_BY_BLOCK)]
        plan.append(
            Turn(
                turn_id=f"{index:04d}-{language_mode}-{intent}-{history_kind}",
                language_mode=language_mode,
                intent=intent,
                user_text=_fill(template, service) if "{" in template else template,
                history=_history_for(language_mode, history_kind),
                history_kind=history_kind,
                expected_status="ESCALATE" if intent == "unknown" else "VERIFIED",
            )
        )
    return plan
