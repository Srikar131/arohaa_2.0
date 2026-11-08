// Type-level tests run under tsc (the typecheck step); the runtime assertions run under vitest.
// A wrong shape below is a compile error, and a @ts-expect-error that stops being an error
// is also a compile error, so a generated type that loosens a rule fails the build.

import { readFileSync } from "node:fs";
import { describe, expect, expectTypeOf, it } from "vitest";

import type { billing, compiledMaps, controlHeader, factGraph } from "@arohha/shared-schemas";
import { REDIS_KEYSPACE, REDIS_KEYSPACE_VERSION } from "@arohha/shared-schemas";

type CompiledMapsV2 = compiledMaps.CompiledMapsV2;
type ControlHeaderV2 = controlHeader.ControlHeaderV2;
type FactGraphV2 = factGraph.FactGraphV2;
type ReserveResult = billing.ReserveResult;

const validHeader: ControlHeaderV2 = {
  status: "VERIFIED",
  item_price_claims: [{ item_id: "SRV_001", quoted_inr: [500, 300] }],
  policy_claims: { parking_available: true },
  escalation: false,
};

// @ts-expect-error status must be one of the allowed values
const badStatus: ControlHeaderV2 = { status: "MAYBE" };

// @ts-expect-error unknown fields are not part of the contract
const unknownField: ControlHeaderV2 = { status: "VERIFIED", confidence: 0.9 };

// @ts-expect-error quoted_inr holds numbers, not strings
const badQuote: ControlHeaderV2["item_price_claims"] = [{ item_id: "SRV_001", quoted_inr: ["500"] }];

const headerWithDiscounts: ControlHeaderV2 = {
  status: "VERIFIED",
  discount_claims: [{ item_id: "SRV_001", quoted_pct: 10 }, { quoted_pct: 5 }],
};

// @ts-expect-error quoted_pct is a whole number, not text
const discountAsText: ControlHeaderV2["discount_claims"] = [{ quoted_pct: "10" }];

// @ts-expect-error a discount claim must state its percentage
const discountWithoutPercent: ControlHeaderV2["discount_claims"] = [{ item_id: "SRV_001" }];

// @ts-expect-error bargaining_policy is ZERO_DISCOUNT or ALLOW_UP_TO_X_PCT (SC-062, SC-220)
const uncorrectedBargainingPolicy: CompiledMapsV2["bargaining_policy"] = "NEVER_DISCOUNT";

const fixedItem: factGraph.CatalogItem = {
  item_id: "SRV_001",
  name: "General Dental Consultation",
  synonyms: ["consultation"],
  price_type: "FIXED",
  exact_price_inr: 500,
  negotiable: false,
};

// @ts-expect-error a FIXED item must not carry a price range
const fixedWithRange: factGraph.CatalogItem = {
  item_id: "SRV_001",
  name: "General Dental Consultation",
  synonyms: ["consultation"],
  price_type: "FIXED",
  exact_price_inr: 500,
  min_price_inr: 400,
  negotiable: false,
};

const rangeItem: factGraph.CatalogItem = {
  item_id: "SRV_002",
  name: "Root Canal Treatment",
  synonyms: ["root canal"],
  price_type: "RANGE_REQUIRES_INSPECTION",
  min_price_inr: 4500,
  max_price_inr: 6500,
  negotiable: false,
};

// @ts-expect-error balance_paise is a whole number of paise, not a string
const badReserve: ReserveResult = { code: "PULSE_RESERVED_OK", balance_paise: "300", reserved_pulses: 1 };

const unusedExamples = [
  badStatus,
  unknownField,
  badQuote,
  discountAsText,
  discountWithoutPercent,
  uncorrectedBargainingPolicy,
  fixedWithRange,
  badReserve,
];

describe("generated TypeScript contract types", () => {
  it("expresses the control header claims with the right shapes", () => {
    expectTypeOf(validHeader.status).toEqualTypeOf<"VERIFIED" | "ESCALATE">();
    expectTypeOf<ControlHeaderV2["escalation"]>().toEqualTypeOf<boolean | undefined>();
    expect(validHeader.item_price_claims?.[0]?.quoted_inr).toEqual([500, 300]);
  });

  it("declares spoken discounts as whole-number percentages (SC-222)", () => {
    const claims = headerWithDiscounts.discount_claims;
    expectTypeOf(claims).toEqualTypeOf<Array<controlHeader.DiscountClaim> | undefined>();
    expect(claims?.[0]).toEqual({ item_id: "SRV_001", quoted_pct: 10 });
    expect(claims?.[1]?.item_id).toBeUndefined();
  });

  it("requires a bargaining policy on the compiled maps (SC-220)", () => {
    // A required field's type has no `undefined`, so an optional field would fail this line.
    expectTypeOf<CompiledMapsV2["bargaining_policy"]>().toEqualTypeOf<"ZERO_DISCOUNT" | "ALLOW_UP_TO_X_PCT">();
    expect(uncorrectedBargainingPolicy).toBe("NEVER_DISCOUNT");
  });

  it("accepts the fixed and range catalog item shapes", () => {
    expect(fixedItem.price_type).toBe("FIXED");
    expect(rangeItem.price_type).toBe("RANGE_REQUIRES_INSPECTION");
  });

  it("accepts the corrected Doc 03 fixture as a FactGraphV2", () => {
    const fixtureUrl = new URL("../tests/fixtures/doc03_fact_graph_corrected.json", import.meta.url);
    const document = JSON.parse(readFileSync(fixtureUrl, "utf-8")) as FactGraphV2;
    expect(document.catalog_and_pricing).toHaveLength(2);
    expect(document.commercial_guardrails.bargaining_policy).toBe("ZERO_DISCOUNT");
    expect(document.verified_policy_claims.max_discount_pct).toBe(0);
  });

  it("exposes the Redis keyspace as a typed constant", () => {
    expect(REDIS_KEYSPACE_VERSION).toBe(1);
    const walletKey = REDIS_KEYSPACE.find((key) => key.name === "wallet_balance");
    expect(walletKey?.pattern).toBe("wallet:{<tenant>}:bal");
    expect(walletKey?.ttlSeconds).toBeNull();
    const leaseKey = REDIS_KEYSPACE.find((key) => key.name === "call_lease");
    expect(leaseKey?.pattern).toBe("call:{<tenant>}:lease:<call>");
  });

  it("keeps the deliberately invalid examples referenced so tsc checks them", () => {
    expect(unusedExamples).toHaveLength(8);
  });
});
