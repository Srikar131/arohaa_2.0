"""The facts form can show a saved fact list back, so saving again changes nothing by accident."""

from __future__ import annotations

from fact_builder import build_manual_fact_graph, manual_form_source


def test_saved_address_assistant_and_about_lines_come_back() -> None:
    bundle = build_manual_fact_graph(
        {
            "brand_name": "Sunrise Clinic",
            "persona_name": "Kavya",
            "primary_language": "te-IN",
            "address": {
                "line1": "Plot 7, MG Road",
                "city": "Vijayawada",
                "state": "Andhra Pradesh",
                "pincode": "520010",
            },
            "items": [{"name": "Consultation", "price_inr": 400}],
            "about_lines": ["We are a family clinic.", "Walk-ins are welcome."],
            "callback_sla_minutes": 45,
        }
    )

    form = manual_form_source(bundle.canonical_json, bundle.compiled_prompt_prefix)

    assert form["persona_name"] == "Kavya"
    assert form["primary_language"] == "te-IN"
    assert form["address"] == {
        "line1": "Plot 7, MG Road",
        "city": "Vijayawada",
        "state": "Andhra Pradesh",
        "pincode": "520010",
    }
    assert form["about_lines"] == ["We are a family clinic.", "Walk-ins are welcome."]


def test_a_missing_document_gives_blanks_not_samples() -> None:
    form = manual_form_source(None, None)

    assert form["address"] == {"line1": "", "city": "", "state": "", "pincode": ""}
    assert form["about_lines"] == []
    assert form["persona_name"] == ""
