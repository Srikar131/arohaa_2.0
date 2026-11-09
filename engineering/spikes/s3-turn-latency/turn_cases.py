"""Labelled clips for the turn-detection accuracy test (E-06): finished sentences and sentences cut short.

Smart Turn's job is to tell these apart. Telugu is included deliberately: Telugu is not among the 23 languages
the model lists, so its accuracy there must be measured before anyone relies on it (SC-165). All text is
invented.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from s3_config import LANGUAGE_MODES, LanguageMode

EXPECT_COMPLETE: Final = "complete"
EXPECT_INCOMPLETE: Final = "incomplete"


@dataclass(frozen=True)
class TurnCase:
    case_id: str
    language: LanguageMode
    text: str
    expected: str


_COMPLETE: Final[dict[str, tuple[str, ...]]] = {
    "te-IN": (
        "రూట్ కెనాల్ చికిత్స ధర ఎంత?",
        "మీ క్లినిక్ ఎప్పుడు తెరుస్తారు?",
        "ఆదివారం క్లినిక్ తెరిచి ఉంటుందా?",
        "డాక్టర్ గారిని రేపు ఉదయం కలవాలనుకుంటున్నాను.",
        "థాంక్స్ అండీ, చాలా సహాయం చేశారు.",
        "నాకు పంటి నొప్పి ఎక్కువగా ఉంది.",
        "మీ దగ్గర పార్కింగ్ ఉందా?",
        "నేను రేపు సాయంత్రం వస్తాను.",
        "ఫీజు ఎంత అవుతుంది సార్?",
        "సరే అండీ, అలాగే చేద్దాం.",
    ),
    "hi-IN": (
        "रूट कैनाल का कितना खर्च आएगा?",
        "आपका क्लिनिक कितने बजे खुलता है?",
        "रविवार को क्लिनिक खुला रहता है क्या?",
        "मैं कल सुबह डॉक्टर से मिलना चाहता हूं।",
        "शुक्रिया जी, आपने बहुत मदद की।",
        "मेरे दांत में बहुत दर्द है।",
        "क्या क्लिनिक के पास पार्किंग है?",
        "मैं कल शाम को आऊंगा।",
        "फीस कितनी लगेगी?",
        "ठीक है जी, ऐसा ही करते हैं।",
    ),
    "en-IN": (
        "How much does a root canal cost?",
        "What time does your clinic open?",
        "Are you open on Sunday?",
        "I would like to see the doctor tomorrow morning.",
        "Thanks a lot, that was helpful.",
        "I have a very bad toothache.",
        "Is there parking near the clinic?",
        "I will come tomorrow evening.",
        "What is the consultation fee?",
        "Okay, let us do that.",
    ),
    "tenglish": (
        "Root canal price ఎంత?",
        "clinic timings ఏంటి?",
        "Sunday open ఉంటుందా?",
        "doctor గారిని tomorrow morning కలవాలి.",
        "Thanks అండీ, చాలా help చేశారు.",
        "నాకు tooth pain ఎక్కువగా ఉంది.",
        "clinic దగ్గర parking ఉందా?",
        "నేను evening వస్తాను.",
        "consultation fee ఎంత?",
        "OK అండీ, అలాగే చేద్దాం.",
    ),
    "hinglish": (
        "root canal का price क्या है?",
        "clinic की timing क्या है?",
        "Sunday को open रहता है क्या?",
        "मैं tomorrow morning doctor से मिलना चाहता हूं।",
        "Thanks जी, बहुत help हो गई।",
        "मेरे tooth में बहुत pain है।",
        "clinic के पास parking है क्या?",
        "मैं evening को आऊंगा।",
        "consultation fee कितनी है?",
        "OK जी, ऐसा ही करते हैं।",
    ),
}

_INCOMPLETE: Final[dict[str, tuple[str, ...]]] = {
    "te-IN": (
        "రూట్ కెనాల్ చికిత్స అంటే",
        "నేను రేపు ఉదయం",
        "డాక్టర్ గారిని కలవాలంటే మరి",
        "మీ క్లినిక్ లో ఒకవేళ",
        "పంటి నొప్పి ఎక్కువైతే అప్పుడు",
        "ఫీజు విషయంలో నేను అడగాలనుకున్నది",
        "ఆదివారం కూడా",
        "నాకు ఒక చిన్న",
        "మీరు చెప్పినట్టు అయితే",
        "పార్కింగ్ గురించి అంటే",
    ),
    "hi-IN": (
        "रूट कैनाल के बारे में",
        "मैं कल सुबह",
        "डॉक्टर साहब से अगर",
        "आपके क्लिनिक में अगर",
        "अगर दांत का दर्द बढ़ गया तो",
        "फीस के बारे में मुझे यह पूछना था कि",
        "रविवार को भी",
        "मुझे एक छोटा सा",
        "आपने जैसा बताया उसके हिसाब से",
        "पार्किंग के बारे में",
    ),
    "en-IN": (
        "I wanted to ask about the",
        "Tomorrow morning I was thinking",
        "If the doctor is available then",
        "In your clinic do you have the",
        "If the pain gets worse then I",
        "About the fee I just wanted to know whether",
        "Even on Sunday the",
        "I have a small",
        "Based on what you said earlier",
        "Regarding the parking near the",
    ),
    "tenglish": (
        "Root canal price అంటే",
        "tomorrow morning నేను",
        "doctor గారిని కలవాలంటే మరి",
        "మీ clinic లో ఒకవేళ",
        "tooth pain ఎక్కువైతే అప్పుడు",
        "consultation fee విషయంలో నేను అడగాలనుకున్నది",
        "Sunday కూడా",
        "నాకు ఒక small",
        "మీరు చెప్పినట్టు అయితే",
        "parking గురించి అంటే",
    ),
    "hinglish": (
        "root canal के बारे में",
        "tomorrow morning मैं",
        "doctor से अगर",
        "आपके clinic में अगर",
        "tooth pain बढ़ गया तो",
        "consultation fee के बारे में मुझे यह पूछना था कि",
        "Sunday को भी",
        "मुझे एक small",
        "आपने जैसा बताया उसके हिसाब से",
        "parking के बारे में",
    ),
}


def build_cases() -> list[TurnCase]:
    """Ten finished and ten unfinished sentences per language mode, in a fixed order."""
    cases: list[TurnCase] = []
    for mode, language in LANGUAGE_MODES.items():
        for index, text in enumerate(_COMPLETE[mode]):
            cases.append(TurnCase(f"{mode}-complete-{index}", language, text, EXPECT_COMPLETE))
        for index, text in enumerate(_INCOMPLETE[mode]):
            cases.append(TurnCase(f"{mode}-incomplete-{index}", language, text, EXPECT_INCOMPLETE))
    return cases
