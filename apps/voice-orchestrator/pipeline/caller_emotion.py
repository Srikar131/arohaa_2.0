"""Lightweight per-turn caller emotion & pace detector for adaptive phone conversations."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CallerEmotion:
    mood: str
    prompt_hint: str
    pace_delta: float


_FRUSTRATED_MARKERS = (
    "not working",
    "wrong",
    "waste",
    "irritating",
    "angry",
    "useless",
    "bad service",
    "worst",
    "stop calling",
    "bekar",
    "galat",
    "bakwas",
    "pareshan",
    "gussa",
    "बेकार",
    "गलत",
    "परेशान",
    "బేకార్",
    "తప్పు",
    "విసుగు",
    "సరిగ్గా చెప్పండి",
    "ardham kavatledu",
    "pani cheyatledu",
)

_URGENT_MARKERS = (
    "urgent",
    "quickly",
    "hurry",
    "fast",
    "immediately",
    "busy right now",
    "jaldi",
    "turant",
    "fatafat",
    "जल्दी",
    "तुरंत",
    "త్వరగా",
    "వెంటనే",
    "twaraga",
    "ventane",
)

_CONFUSED_MARKERS = (
    "confused",
    "didn't understand",
    "did not understand",
    "what do you mean",
    "explain again",
    "repeat",
    "samajh nahi",
    "matlab kya",
    "समझ नहीं",
    "అర్థం కాలేదు",
    "మళ్ళీ చెప్పండి",
    "ardham kaledu",
    "malli cheppandi",
)

_WARM_MARKERS = (
    "thank you",
    "thanks",
    "wonderful",
    "awesome",
    "perfect",
    "sounds great",
    "dhanyavad",
    "bahut accha",
    "धन्यवाद",
    "చాలా బాగుంది",
    "ధన్యవాదాలు",
    "chala bagundi",
    "super andi",
)


def detect_caller_emotion(text: str, *, consecutive_barge_ins: int = 0) -> CallerEmotion:
    """Detect caller mood in <0.2ms from transcript + interruption cadence."""
    lowered = text.lower().strip()
    if consecutive_barge_ins >= 2 or any(marker in lowered for marker in _FRUSTRATED_MARKERS):
        return CallerEmotion(
            mood="FRUSTRATED_UPSET",
            prompt_hint=(
                "caller sounds frustrated; acknowledge briefly and warmly without arguing, "
                "then answer directly"
            ),
            pace_delta=-0.07,
        )
    if any(marker in lowered for marker in _URGENT_MARKERS):
        return CallerEmotion(
            mood="URGENT_HURRIED",
            prompt_hint="caller is in a hurry; skip pleasantries and answer crisply in one short line",
            pace_delta=0.08,
        )
    if any(marker in lowered for marker in _CONFUSED_MARKERS):
        return CallerEmotion(
            mood="CONFUSED_HESITANT",
            prompt_hint="caller is confused; reassure gently and explain in simple everyday words",
            pace_delta=-0.06,
        )
    if any(marker in lowered for marker in _WARM_MARKERS):
        return CallerEmotion(
            mood="WARM_INTERESTED",
            prompt_hint="caller is warm and engaged; match their friendly, upbeat tone naturally",
            pace_delta=0.0,
        )
    return CallerEmotion(mood="NEUTRAL", prompt_hint="", pace_delta=0.0)
