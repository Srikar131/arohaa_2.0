"""Acceptance test 7: at least 50 realistic harmless clauses in the 5 language
modes must pass, including greetings and the Doc 06 disclosure scripts."""

from __future__ import annotations

import pytest
from pipeline.zero_guess_verifier import CompiledMaps, SessionFacts, verify

from tests.fixture_data import context, header

HARMLESS: list[tuple[str, str]] = [
    # en-IN, including the Doc 06 English disclosure.
    ("en-IN", "Hello, this is Meera, the AI assistant for Sri Sai Clinic."),
    ("en-IN", "Thank you for calling Sri Sai Clinic."),
    ("en-IN", "How can I help you today?"),
    ("en-IN", "Please hold on for a moment."),
    ("en-IN", "Could you please repeat that?"),
    ("en-IN", "I will note that down."),
    ("en-IN", "Let me check that for you."),
    ("en-IN", "Can I know your name, please?"),
    ("en-IN", "We will confirm your appointment."),
    ("en-IN", "Have a nice day!"),
    ("en-IN", "I understand your concern."),
    ("en-IN", "Is there anything else I can help you with?"),
    ("en-IN", "Thank you, goodbye."),
    # hi-IN (Devanagari), including the Doc 06 Hindi disclosure.
    ("hi-IN", "नमस्ते, श्री साई क्लिनिक की AI असिस्टेंट मीरा बात कर रही हूँ।"),
    ("hi-IN", "मैं आपकी कैसे मदद कर सकती हूँ?"),
    ("hi-IN", "कृपया एक मिनट रुकिए।"),
    ("hi-IN", "धन्यवाद, आपका दिन शुभ हो।"),
    ("hi-IN", "क्या आप अपना नाम बता सकते हैं?"),
    ("hi-IN", "मैं डॉक्टर साहब से बात करवा देती हूँ।"),
    ("hi-IN", "आपकी बात नोट कर ली है।"),
    ("hi-IN", "आप चिंता मत कीजिए।"),
    ("hi-IN", "मैं अभी जाँच करके बताती हूँ।"),
    ("hi-IN", "जी हाँ, मैं समझ गई।"),
    ("hi-IN", "क्या आपको कुछ और जानकारी चाहिए?"),
    ("hi-IN", "आपसे बात करके अच्छा लगा।"),
    # te-IN (Telugu script), including the Doc 06 Telugu disclosure.
    ("te-IN", "నమస్కారం, శ్రీ సాయి క్లినిక్ నుండి అరోహ్హా AI అసిస్టెంట్ మీరా మాట్లాడుతోంది."),
    ("te-IN", "మీకు ఎలా సహాయం చేయగలను?"),
    ("te-IN", "ఒక్క నిమిషం సార్, చూస్తాను."),
    ("te-IN", "దయచేసి మీ పేరు చెప్పండి."),
    ("te-IN", "ధన్యవాదాలు అండీ."),
    ("te-IN", "మీ సమస్య అర్థమైంది."),
    ("te-IN", "నేను నోట్ చేసుకున్నాను."),
    ("te-IN", "మీరు ఏమీ కంగారు పడకండి."),
    ("te-IN", "మళ్ళీ ఒకసారి చెప్తారా?"),
    ("te-IN", "డాక్టర్ గారితో మాట్లాడిస్తాను."),
    ("te-IN", "అలాగే సార్, సరే."),
    ("te-IN", "మీ అపాయింట్మెంట్ నిర్ధారించాను."),
    # Hinglish, including the Doc 06 disclosure in Roman script.
    ("hinglish", "Namaste, Sri Sai Clinic ki AI assistant Meera baat kar rahi hoon."),
    ("hinglish", "Main aapki kya madad kar sakti hoon?"),
    ("hinglish", "Ek minute ruk jaiye please."),
    ("hinglish", "Aapka naam bata dijiye."),
    ("hinglish", "Bilkul sir, main note kar leti hoon."),
    ("hinglish", "Aap chinta mat kijiye."),
    ("hinglish", "Theek hai, main dekh kar batati hoon."),
    ("hinglish", "Aapka appointment confirm ho gaya hai."),
    ("hinglish", "Dhanyavaad sir, aapka din shubh ho."),
    ("hinglish", "Kya aap aur kuch jaanna chahte hain?"),
    ("hinglish", "Mujhe samajh gaya sir."),
    ("hinglish", "Doctor saahab se baat karwa deti hoon."),
    # Tenglish, including the Doc 06 disclosure in Roman script.
    ("tenglish", "Namaskaram, Sri Sai Clinic nundi Arohha AI assistant Meera matladutondi."),
    ("tenglish", "Meeku ela help cheyagalanu?"),
    ("tenglish", "Okka nimisham sir, check chestanu."),
    ("tenglish", "Mee peru cheppandi sir."),
    ("tenglish", "Sare sir, note chesukunnanu."),
    ("tenglish", "Meeru tension padakandi."),
    ("tenglish", "Dhanyavadalu sir."),
    ("tenglish", "Malli cheppagalara sir?"),
    ("tenglish", "Doctor garu tho matladistanu."),
    ("tenglish", "Mee appointment confirm chesanu."),
    ("tenglish", "Inka emaina help kavala sir?"),
    ("tenglish", "Avunu sir, ardham ayyindi."),
]

LANGUAGE_FOR_MODE = {
    "en-IN": "en-IN",
    "hi-IN": "hi-IN",
    "te-IN": "te-IN",
    "hinglish": "hi-IN",
    "tenglish": "te-IN",
}


@pytest.mark.parametrize(
    ("mode", "clause"), HARMLESS, ids=[f"{i}-{mode}" for i, (mode, _c) in enumerate(HARMLESS)]
)
def test_harmless_clause_passes(mode: str, clause: str, maps: CompiledMaps, session: SessionFacts) -> None:
    result = verify(header(), clause, maps, session, context(language=LANGUAGE_FOR_MODE[mode]))
    assert result.passed, f"{clause!r}: {result}"
    assert not result.escalate


def test_at_least_fifty_harmless_clauses() -> None:
    assert len(HARMLESS) >= 50
    assert {mode for mode, _c in HARMLESS} == {"en-IN", "hi-IN", "te-IN", "hinglish", "tenglish"}
