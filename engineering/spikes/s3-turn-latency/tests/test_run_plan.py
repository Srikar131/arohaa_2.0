"""The run plan: alternating models are grouped, configurations are named by what they vary, and costs add up."""

from __future__ import annotations

from decimal import Decimal

import pytest
from run_s3 import build_groups, projected_cost_inr, tts_vendor_model
from s3_pricing import VENDOR_CARTESIA, VENDOR_SARVAM

LLM_MODELS = ["gemini-3.5-flash-lite", "gemini-3.5-flash"]


def make_groups(**overrides) -> list:
    kwargs = {
        "stop_secs": [0.2],
        "asr_models": ["saaras:v3-realtime"],
        "tts_vendors": [VENDOR_SARVAM],
        "llm_models": LLM_MODELS,
        "header_styles": ["full"],
        "cache_mode": "implicit",
        "detector": "silero_smart_turn_v3",
        "asr_endpoint": "realtime",
        "asr_chunk_ms": 20,
    }
    kwargs.update(overrides)
    return build_groups(
        kwargs["stop_secs"],
        kwargs["asr_models"],
        kwargs["tts_vendors"],
        kwargs["llm_models"],
        kwargs["header_styles"],
        kwargs["cache_mode"],
        detector=kwargs["detector"],
        asr_endpoint=kwargs["asr_endpoint"],
        asr_chunk_ms=kwargs["asr_chunk_ms"],
    )


def test_each_group_holds_the_models_that_alternate() -> None:
    groups = make_groups()
    assert len(groups) == 1
    assert [config.llm_model for config in groups[0]] == LLM_MODELS


def test_settings_other_than_the_model_multiply_into_groups() -> None:
    groups = make_groups(
        stop_secs=[0.2, 0.1],
        asr_models=["saaras:v3-realtime", "saaras:v4"],
        tts_vendors=[VENDOR_SARVAM, VENDOR_CARTESIA],
        header_styles=["full", "claims_only"],
    )
    assert len(groups) == 2 * 2 * 2 * 2
    assert all(len(group) == 2 for group in groups)


def test_config_ids_name_what_varies_and_are_unique() -> None:
    groups = make_groups(header_styles=["full", "claims_only"], tts_vendors=[VENDOR_SARVAM, VENDOR_CARTESIA])
    ids = [config.config_id for group in groups for config in group]
    assert len(ids) == len(set(ids))
    assert any("header_claims_only" in config_id for config_id in ids)
    assert any("gemini-3.5-flash-lite" in config_id for config_id in ids)


def test_a_model_group_has_the_same_settings_apart_from_the_model() -> None:
    group = make_groups()[0]
    first, second = group
    assert first.vad_stop_secs == second.vad_stop_secs
    assert first.asr_model == second.asr_model
    assert first.tts_vendor == second.tts_vendor
    assert first.header_style == second.header_style
    assert first.llm_model != second.llm_model


def test_tts_model_lookup() -> None:
    assert tts_vendor_model(VENDOR_SARVAM) == "bulbul:v4-flash"
    assert tts_vendor_model(VENDOR_CARTESIA) == "sonic-3.6-2026-08-27"


@pytest.mark.parametrize("cache_mode", ["implicit", "no_cache", "explicit"])
def test_projected_cost_is_positive_and_scales_with_turns(cache_mode: str) -> None:
    groups = make_groups(cache_mode=cache_mode)
    configs = [config for group in groups for config in group]
    one = projected_cost_inr(configs, 1, cache_mode)
    hundred = projected_cost_inr(configs, 100, cache_mode)
    assert one > Decimal(0)
    assert hundred == one * 100


def test_implicit_cache_projects_cheaper_than_no_cache() -> None:
    groups = make_groups()
    configs = [config for group in groups for config in group]
    assert projected_cost_inr(configs, 10, "implicit") < projected_cost_inr(configs, 10, "no_cache")
