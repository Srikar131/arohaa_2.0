// What the facts form shows when it opens: the business's own saved values, or nothing.
//
// The form saves a whole new fact list each time. A field that opened with a made-up value, or
// that could not show what was saved before, would put that value on live calls at the next
// save. So every field starts from the active fact list, and is empty when there is none.

import type { FactGraphVersion } from "@/lib/customer-api";

export type FormLanguage = "te-IN" | "hi-IN" | "en-IN";

export interface PolicyFormRow {
  key: string;
  decision: "yes" | "no" | "escalate";
  sentenceEn: string;
}

export interface FactFormInitial {
  personaName: string;
  primaryLanguage: FormLanguage | "";
  businessPhone: string;
  addressLine1: string;
  addressCity: string;
  addressState: string;
  addressPincode: string;
  openTime: string;
  closeTime: string;
  sundayOpen: boolean;
  callbackSlaMinutes: string;
  bargainingPolicy: "ZERO_DISCOUNT" | "ALLOW_UP_TO_X_PCT";
  maxDiscountPct: string;
  aboutText: string;
  policies: PolicyFormRow[];
}

export const EMPTY_FACT_FORM: FactFormInitial = {
  personaName: "",
  primaryLanguage: "",
  businessPhone: "",
  addressLine1: "",
  addressCity: "",
  addressState: "",
  addressPincode: "",
  openTime: "",
  closeTime: "",
  sundayOpen: false,
  callbackSlaMinutes: "",
  bargainingPolicy: "ZERO_DISCOUNT",
  maxDiscountPct: "",
  aboutText: "",
  policies: [],
};

const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat"] as const;
const LANGUAGES: readonly string[] = ["te-IN", "hi-IN", "en-IN"];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

// A stored fact is {fact_type, value}. Older rows may hold the bare value.
function factValue(factMap: unknown, key: string): string {
  if (!isRecord(factMap)) return "";
  const entry = factMap[key];
  const value = isRecord(entry) ? entry.value : entry;
  return typeof value === "string" || typeof value === "number" ? String(value) : "";
}

function firstWindow(weekly: unknown, day: string): [string, string] | null {
  if (!isRecord(weekly)) return null;
  const windows = weekly[day];
  if (!Array.isArray(windows) || windows.length === 0) return null;
  const first = windows[0];
  if (Array.isArray(first) && typeof first[0] === "string" && typeof first[1] === "string") {
    return [first[0], first[1]];
  }
  return null;
}

export function factFormInitial(graph: FactGraphVersion | undefined | null): FactFormInitial {
  if (!graph) return EMPTY_FACT_FORM;

  const form = isRecord(graph.form) ? graph.form : {};
  const address = isRecord(form.address) ? form.address : {};
  const text = (value: unknown) => (typeof value === "string" ? value : "");

  const weekly = isRecord(graph.hours_map) ? graph.hours_map.weekly : undefined;
  const weekdayWindow = WEEKDAYS.map((day) => firstWindow(weekly, day)).find((window) => window !== null);
  const sunday = firstWindow(weekly, "sun");

  const claims = isRecord(graph.policy_claim_map) ? graph.policy_claim_map : {};
  const policies: PolicyFormRow[] = Object.entries(claims)
    .filter(([key]) => key !== "max_discount_pct" && !key.endsWith("_details"))
    .map(([key, value]) => ({
      key,
      decision: value === true ? "yes" : value === false ? "no" : "escalate",
      sentenceEn: factValue(graph.fact_map, `FACT.say_${key}_en`),
    }));

  const language = text(form.primary_language);
  const maxDiscount = Number(graph.max_discount_pct ?? 0) || 0;
  const aboutLines = Array.isArray(form.about_lines) ? form.about_lines.filter((l) => typeof l === "string") : [];

  return {
    personaName: text(form.persona_name),
    primaryLanguage: LANGUAGES.includes(language) ? (language as FormLanguage) : "",
    businessPhone: factValue(graph.fact_map, "FACT.business_phone"),
    addressLine1: text(address.line1),
    addressCity: text(address.city),
    addressState: text(address.state),
    addressPincode: text(address.pincode),
    openTime: weekdayWindow ? weekdayWindow[0] : "",
    closeTime: weekdayWindow ? weekdayWindow[1] : "",
    sundayOpen: sunday !== null,
    callbackSlaMinutes: factValue(graph.fact_map, "FACT.callback_sla_minutes"),
    bargainingPolicy:
      graph.strict_bargaining_policy === "ALLOW_UP_TO_X_PCT" && maxDiscount > 0
        ? "ALLOW_UP_TO_X_PCT"
        : "ZERO_DISCOUNT",
    maxDiscountPct: maxDiscount > 0 ? String(maxDiscount) : "",
    aboutText: aboutLines.join("\n"),
    policies,
  };
}
