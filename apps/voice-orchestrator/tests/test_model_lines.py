"""How one line of model output is read before it is checked."""

from __future__ import annotations

from voice_loop import _segments_in


def test_json_lines_are_read_as_they_are() -> None:
    assert _segments_in('{"template": "PRICE", "item_id": "X"}') == [{"template": "PRICE", "item_id": "X"}]
    assert _segments_in('{"say": "Hello."}, {"template": "ADDRESS"}') == [
        {"say": "Hello."},
        {"template": "ADDRESS"},
    ]


def test_a_bare_sentence_is_the_models_own_words() -> None:
    # Sarvam's chat models often leave the wrapper out. The words still go through the free-text check.
    assert _segments_in("Sorry, clear ga cheptanu.") == [{"say": "Sorry, clear ga cheptanu."}]


def test_noise_is_dropped_and_broken_json_stays_bad() -> None:
    assert _segments_in("") == []
    assert _segments_in("```json") == []
    assert _segments_in("[") == []
    assert _segments_in('{"say": "unfinished') == ['{"say": "unfinished']
