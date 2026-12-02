import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import type { FactGraphVersion } from "@/lib/customer-api";
import { EMPTY_FACT_FORM, factFormInitial } from "@/lib/fact-form";

const saved: FactGraphVersion = {
  fact_graph_id: "g1",
  version_number: 3,
  status: "ACTIVE",
  entity_price_map: {},
  hours_map: {
    timezone: "Asia/Kolkata",
    weekly: { mon: [["10:00", "19:00"]], tue: [["10:00", "19:00"]], sun: [] },
  },
  fact_map: {
    "FACT.business_phone": { fact_type: "PHONE", value: "+919876543210" },
    "FACT.callback_sla_minutes": { fact_type: "DURATION_MINUTES", value: 45 },
    "FACT.say_parking_available_en": { fact_type: "TEXT", value: "Yes, parking is available." },
  },
  policy_claim_map: { max_discount_pct: 0, parking_available: true, home_visit: "UNSPECIFIED_ESCALATE" },
  strict_bargaining_policy: "ZERO_DISCOUNT",
  max_discount_pct: 0,
  form: {
    persona_name: "Kavya",
    primary_language: "te-IN",
    address: { line1: "Plot 7, MG Road", city: "Vijayawada", state: "Andhra Pradesh", pincode: "520010" },
    about_lines: ["We are a family clinic.", "Walk-ins are welcome."],
  },
  created_at: "2026-12-01T00:00:00Z",
};

describe("the facts form's starting values", () => {
  it("is empty for a business with no saved fact list", () => {
    expect(factFormInitial(undefined)).toEqual(EMPTY_FACT_FORM);
    expect(EMPTY_FACT_FORM.addressLine1).toBe("");
    expect(EMPTY_FACT_FORM.openTime).toBe("");
    expect(EMPTY_FACT_FORM.policies).toEqual([]);
  });

  it("shows the saved values, so saving again resets nothing", () => {
    const initial = factFormInitial(saved);
    expect(initial.addressLine1).toBe("Plot 7, MG Road");
    expect(initial.addressPincode).toBe("520010");
    expect([initial.openTime, initial.closeTime, initial.sundayOpen]).toEqual(["10:00", "19:00", false]);
    expect(initial.callbackSlaMinutes).toBe("45");
    expect(initial.businessPhone).toBe("+919876543210");
    expect(initial.aboutText).toBe("We are a family clinic.\nWalk-ins are welcome.");
    expect(initial.policies).toEqual([
      { key: "parking_available", decision: "yes", sentenceEn: "Yes, parking is available." },
      { key: "home_visit", decision: "escalate", sentenceEn: "" },
    ]);
  });

  it("ships no sample business in the form itself", () => {
    const source = readFileSync(resolve(__dirname, "../components/knowledge-studio.tsx"), "utf8");
    for (const sample of ["Banjara", "500034", "Dental", "free customer parking", "specialist care"]) {
      expect(source).not.toContain(sample);
    }
  });
});
