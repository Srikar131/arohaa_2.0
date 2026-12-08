"""Phase 3 tests: offers storage, Golden Data readiness gate, & voice-first heuristic extractor."""

from __future__ import annotations

import json

from fact_builder import build_manual_fact_graph, compute_golden_data_readiness, manual_form_source
from knowledge_extractor import extract_business_brain_heuristic


def test_offers_compile_and_round_trip_in_manual_fact_graph() -> None:
    bundle = build_manual_fact_graph(
        {
            "brand_name": "Sri Sai Dental",
            "persona_name": "Kavya",
            "primary_language": "te-IN",
            "address": {
                "line1": "Plot 12, Madhapur",
                "city": "Hyderabad",
                "state": "Telangana",
                "pincode": "500081",
            },
            "items": [{"name": "Consultation", "price_inr": 500, "synonyms": ["checkup"]}],
            "offers": [
                {
                    "title": "New Patient 20% Off",
                    "discount_pct": 20,
                    "promo_code": "welcome20",
                    "details": "Valid on first dental cleaning booking",
                    "valid_until": "31 Dec 2026",
                    "is_active": True,
                }
            ],
            "about_lines": ["Gentle family dental care with zero wait time."],
        }
    )

    assert "FACT.active_offers" in bundle.fact_map
    saved_offers = json.loads(bundle.fact_map["FACT.active_offers"]["value"])
    assert len(saved_offers) == 1
    assert saved_offers[0]["promo_code"] == "WELCOME20"
    assert saved_offers[0]["discount_pct"] == 20

    form = manual_form_source(bundle.canonical_json, bundle.compiled_prompt_prefix, bundle.fact_map)
    assert len(form["offers"]) == 1
    assert form["offers"][0]["title"] == "New Patient 20% Off"


def test_golden_data_readiness_gates_missing_info() -> None:
    empty = compute_golden_data_readiness(None)
    assert empty["ready"] is False
    assert empty["score_pct"] == 0
    assert "Active Business Fact-Graph" in empty["missing_required"]

    partial = build_manual_fact_graph(
        {
            "brand_name": "Demo Shop",
            "persona_name": "Sri",
            "address": {"line1": "Main Rd", "city": "Hyderabad", "state": "Telangana", "pincode": "500081"},
            "items": [],
            "about_lines": [],
        }
    )
    partial_res = compute_golden_data_readiness(
        {
            "entity_price_map": partial.entity_price_map,
            "policy_claim_map": partial.policy_claim_map,
            "hours_map": partial.hours_map,
            "fact_map": partial.fact_map,
            "canonical_json": partial.canonical_json,
            "compiled_prompt_prefix": partial.compiled_prompt_prefix,
        }
    )
    assert partial_res["ready"] is False
    assert "Services & Verified Prices" in partial_res["missing_required"]
    assert "Business Pitch / Overview" in partial_res["missing_required"]

    complete = build_manual_fact_graph(
        {
            "brand_name": "Demo Shop",
            "persona_name": "Kavya",
            "address": {
                "line1": "Road 12 Banjara Hills",
                "city": "Hyderabad",
                "state": "Telangana",
                "pincode": "500034",
            },
            "items": [{"name": "Consultation", "price_inr": 500}],
            "policies": [{"key": "parking_available", "value": True}],
            "offers": [{"title": "10% Off First Visit", "discount_pct": 10, "is_active": True}],
            "about_lines": ["Trusted Hyderabad clinic serving families since many years."],
        }
    )
    full_res = compute_golden_data_readiness(
        {
            "entity_price_map": complete.entity_price_map,
            "policy_claim_map": complete.policy_claim_map,
            "hours_map": complete.hours_map,
            "fact_map": complete.fact_map,
            "canonical_json": complete.canonical_json,
            "compiled_prompt_prefix": complete.compiled_prompt_prefix,
        },
        agents_count=2,
    )
    assert full_res["ready"] is True
    assert full_res["score_pct"] == 100
    assert full_res["counts"]["active_offers"] == 1
    assert full_res["counts"]["agents"] == 2


def test_heuristic_business_brain_extractor_no_website() -> None:
    transcript = (
        "Hello, మా clinic Hyderabad Madhapur 500081 lo undi. Phone 9848012345. "
        "Consultation is Rs 500 and Root Canal 3500 to 5000. "
        "Festival 15% discount on cleaning with code SMILE15. "
        "Open 9:30 am to 8:00 pm daily, Sunday closed. Car parking and UPI accepted."
    )
    draft = extract_business_brain_heuristic(transcript, brand_name="Sri Sai Dental")
    assert draft["primary_language"] == "te-IN"
    assert draft["address"]["city"] == "Hyderabad"
    assert draft["address"]["state"] == "Telangana"
    assert draft["address"]["pincode"] == "500081"
    assert draft["business_phone"] == "+919848012345"
    assert draft["open_time"] == "09:30"
    assert draft["close_time"] == "20:00"
    assert draft["sunday_open"] is False
    assert any(
        it["name"] == "Root Canal" and it["min_price_inr"] == 3500 and it["max_price_inr"] == 5000
        for it in draft["items"]
    )
    assert any(it["name"] == "Consultation" and it["price_inr"] == 500 for it in draft["items"])
    assert any(of["discount_pct"] == 15 and of["promo_code"] == "SMILE15" for of in draft["offers"])
    assert {p["key"] for p in draft["policies"]} >= {"parking_available", "upi_accepted"}
