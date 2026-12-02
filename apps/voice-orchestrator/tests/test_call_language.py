"""Which language a call is in, which voice speaks a sentence, and what counts as "hmm"."""

from __future__ import annotations

import pytest
from call_session import _call_language, _is_acknowledgement, _voice_language


@pytest.mark.parametrize(
    ("text", "current", "expected"),
    [
        # Script decides at once, English words mixed in or not.
        ("మీరు అసలు ఏం services provide చేస్తారు?", "en-IN", "te-IN"),
        ("अच्छा फिर इसका pricing क्या है", "te-IN", "hi-IN"),
        # A short word says nothing about the language. These are from a real call.
        ("Oh", "te-IN", "te-IN"),
        ("Okay.", "hi-IN", "hi-IN"),
        ("Dham ka matlab", "hi-IN", "hi-IN"),
        # Hindi or Telugu typed in English letters keeps the call where it is.
        ("aap ka price kya hai bolo", "hi-IN", "hi-IN"),
        ("meeru entha charge chestaru cheppandi", "te-IN", "te-IN"),
        # A real English sentence moves the call to English, and English stays English.
        ("But I haven't spoken English, right?", "te-IN", "en-IN"),
        ("What else do you provide as services?", "hi-IN", "en-IN"),
        ("Oh", "en-IN", "en-IN"),
        ("", "te-IN", "te-IN"),
    ],
)
def test_the_call_language_moves_only_on_real_evidence(text: str, current: str, expected: str) -> None:
    assert _call_language(text, current) == expected


def test_a_whole_answer_keeps_the_turn_voice_unless_the_script_is_another() -> None:
    assert _voice_language("Okay, sure.", "te-IN") == "te-IN"
    assert _voice_language("Arohha మీ calls కి answer చేస్తుంది అండి.", "te-IN") == "te-IN"
    assert _voice_language("एक minute का charge 6 रुपये है।", "te-IN") == "hi-IN"
    assert _voice_language("Call charge per minute is 6 rupees.", "en-IN") == "en-IN"


@pytest.mark.parametrize("text", ["Hmm", "okay", "Haan ji.", "అవును", "हाँ", "Oh, okay", "yeah yeah"])
def test_listening_sounds_are_acknowledgements(text: str) -> None:
    assert _is_acknowledgement(text)


@pytest.mark.parametrize(
    "text", ["", "wait", "okay but what about GST", "no", "ఆగండి", "रुकिए", "I can hire an"]
)
def test_anything_else_takes_the_floor(text: str) -> None:
    assert not _is_acknowledgement(text)


def test_strict_single_language_lock_ignores_english_latin_drift() -> None:
    assert (
        _call_language("What else do you provide as services?", "te-IN", allowed_languages=("te-IN",))
        == "te-IN"
    )
    assert (
        _call_language("Hello how much is consultation fee?", "hi-IN", allowed_languages=("hi-IN",))
        == "hi-IN"
    )


def test_sarvam_language_hint_preserves_indic_turn() -> None:
    assert _call_language("general consultation fee entha", "te-IN", sarvam_language="te-IN") == "te-IN"


def test_explicit_language_switch_and_multilingual_auto_shift() -> None:
    allowed = ("en-IN", "te-IN", "hi-IN")
    assert _call_language("Can we speak in Telugu please?", "en-IN", allowed_languages=allowed) == "te-IN"
    assert _call_language("Hindi mein baat kijiye", "en-IN", allowed_languages=allowed) == "hi-IN"
    assert _call_language("Telugu lo matladandi", "hi-IN", allowed_languages=allowed) == "te-IN"
    assert _call_language("Talk in English please", "te-IN", allowed_languages=allowed) == "en-IN"
    assert (
        _call_language(
            "meeru consultation details cheppandi please",
            "en-IN",
            sarvam_language="te-IN",
            allowed_languages=allowed,
        )
        == "te-IN"
    )
    assert (
        _call_language(
            "I don't speak Telugu. Speak English please.",
            "te-IN",
            allowed_languages=allowed,
        )
        == "en-IN"
    )
