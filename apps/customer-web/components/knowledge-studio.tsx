"use client";

import Link from "next/link";
import { useState } from "react";

import { VoiceTextarea } from "@/components/mic-input";

export interface CatalogItemRow {
  name: string;
  priceInr: string;
  durationMins: string;
  synonyms: string;
}

export interface PolicyRow {
  key: string;
  decision: "yes" | "no" | "escalate";
  sentenceEn: string;
}

const DEFAULT_ITEMS: CatalogItemRow[] = [
  {
    name: "General Consultation",
    priceInr: "500",
    durationMins: "30",
    synonyms: "checkup, consultation, doctor visit",
  },
  {
    name: "Dental Scaling",
    priceInr: "1200",
    durationMins: "45",
    synonyms: "cleaning, scaling, polishing",
  },
];

const DEFAULT_POLICIES: PolicyRow[] = [
  {
    key: "parking_available",
    decision: "yes",
    sentenceEn: "Yes, free customer parking is available.",
  },
  {
    key: "home_visit",
    decision: "no",
    sentenceEn: "No, home visit is not available right now.",
  },
  {
    key: "upi_accepted",
    decision: "yes",
    sentenceEn: "Yes, we accept UPI and card payments.",
  },
];

export function KnowledgeStudio({
  brandName,
  ownerMobile,
  hasActiveFacts,
  initialItems,
  initialPolicies,
  saveManualFactsAction,
}: {
  brandName: string;
  ownerMobile: string;
  hasActiveFacts: boolean;
  initialItems?: CatalogItemRow[];
  initialPolicies?: PolicyRow[];
  saveManualFactsAction: (formData: FormData) => void | Promise<void>;
}) {
  const [primaryLang, setPrimaryLang] = useState<"te-IN" | "hi-IN" | "en-IN">("te-IN");
  const [items, setItems] = useState<CatalogItemRow[]>(
    initialItems && initialItems.length > 0 ? initialItems : DEFAULT_ITEMS,
  );
  const [policies, setPolicies] = useState<PolicyRow[]>(
    initialPolicies && initialPolicies.length > 0 ? initialPolicies : DEFAULT_POLICIES,
  );

  const serializedItemsText = items
    .filter((it) => it.name.trim())
    .map(
      (it) =>
        `${it.name.trim()} | ${it.priceInr.trim() || "0"} | ${it.durationMins.trim() || "30"} | ${
          it.synonyms.trim() || it.name.trim().toLowerCase()
        }`,
    )
    .join("\n");

  const serializedPoliciesText = policies
    .filter((p) => p.key.trim())
    .map((p) => `${p.key.trim().toLowerCase().replace(/[^a-z0-9_]+/g, "_")} | ${p.decision} | ${p.sentenceEn.trim()}`)
    .join("\n");

  return (
    <section className="card">
      <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>Enter Business Details, Catalog &amp; Policies</h2>
      <form action={saveManualFactsAction} style={{ display: "grid", gap: 14 }}>
        <input type="hidden" name="items_text" value={serializedItemsText} />
        <input type="hidden" name="policies_text" value={serializedPoliciesText} />

        <div className="form-grid">
          <label className="field">
            <span>Business Brand Name</span>
            <input name="brand_name" defaultValue={brandName} required />
          </label>
          <label className="field">
            <span>Default Assistant Name</span>
            <input name="persona_name" defaultValue="Sri" required />
          </label>
          <label className="field">
            <span>Primary Business Language</span>
            <select
              name="primary_language"
              value={primaryLang}
              onChange={(e) => setPrimaryLang(e.target.value as "te-IN" | "hi-IN" | "en-IN")}
            >
              <option value="te-IN">Telugu (తెలుగు — te-IN)</option>
              <option value="hi-IN">Hindi (हिन्दी — hi-IN)</option>
              <option value="en-IN">Indian English (en-IN)</option>
            </select>
          </label>
          <label className="field">
            <span>Public Contact Phone</span>
            <input name="business_phone" defaultValue={ownerMobile} placeholder="+919876543210" />
          </label>
        </div>

        <div className="form-grid">
          <label className="field">
            <span>Address Line</span>
            <input name="address_line1" defaultValue="Road No 12, Banjara Hills" required />
          </label>
          <label className="field">
            <span>City</span>
            <input name="address_city" defaultValue="Hyderabad" required />
          </label>
          <label className="field">
            <span>State</span>
            <input name="address_state" defaultValue="Telangana" required />
          </label>
          <label className="field">
            <span>Pincode (6 digits)</span>
            <input name="address_pincode" defaultValue="500034" pattern="[1-9][0-9]{5}" required />
          </label>
        </div>

        <div className="form-grid">
          <label className="field">
            <span>Opens At (24h HH:MM)</span>
            <input name="open_time" defaultValue="09:30" pattern="([01][0-9]|2[0-3]):[0-5][0-9]" required />
          </label>
          <label className="field">
            <span>Closes At (24h HH:MM)</span>
            <input name="close_time" defaultValue="20:00" pattern="([01][0-9]|2[0-3]):[0-5][0-9]" required />
          </label>
          <label className="field">
            <span>Open on Sundays?</span>
            <select name="sunday_open" defaultValue="no">
              <option value="no">Closed on Sunday</option>
              <option value="yes">Open on Sunday</option>
            </select>
          </label>
          <label className="field">
            <span>Callback SLA (minutes)</span>
            <input type="number" name="callback_sla_minutes" defaultValue={30} min={5} max={1440} />
          </label>
        </div>

        <div
          className="card"
          style={{ marginBottom: 0, background: "var(--surface-alt, #f8fafc)", display: "grid", gap: 10 }}
        >
          <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
            <div>
              <strong style={{ fontSize: 14 }}>Verified Services &amp; Prices (Zero-Guess Catalog)</strong>
              <div className="muted" style={{ fontSize: 12 }}>
                Callers get exact quotes in Rupees strictly from these saved rows.
              </div>
            </div>
            <button
              type="button"
              className="btn"
              onClick={() =>
                setItems((prev) => [...prev, { name: "", priceInr: "500", durationMins: "30", synonyms: "" }])
              }
            >
              + Add Service
            </button>
          </div>

          {items.map((row, idx) => (
            <div
              key={idx}
              style={{
                display: "grid",
                gridTemplateColumns: "minmax(160px, 1.5fr) minmax(90px, 0.7fr) minmax(90px, 0.7fr) minmax(160px, 1.5fr) auto",
                gap: 8,
                alignItems: "end",
              }}
            >
              <label className="field">
                <span>Service / Item Name</span>
                <input
                  value={row.name}
                  required={idx === 0}
                  placeholder="Consultation"
                  onChange={(e) => {
                    const val = e.target.value;
                    setItems((prev) => prev.map((it, i) => (i === idx ? { ...it, name: val } : it)));
                  }}
                />
              </label>
              <label className="field">
                <span>Price (INR)</span>
                <input
                  type="number"
                  min={0}
                  value={row.priceInr}
                  onChange={(e) => {
                    const val = e.target.value;
                    setItems((prev) => prev.map((it, i) => (i === idx ? { ...it, priceInr: val } : it)));
                  }}
                />
              </label>
              <label className="field">
                <span>Mins</span>
                <input
                  type="number"
                  min={5}
                  value={row.durationMins}
                  onChange={(e) => {
                    const val = e.target.value;
                    setItems((prev) => prev.map((it, i) => (i === idx ? { ...it, durationMins: val } : it)));
                  }}
                />
              </label>
              <label className="field">
                <span>Caller Keywords</span>
                <input
                  value={row.synonyms}
                  placeholder="checkup, fee, visit"
                  onChange={(e) => {
                    const val = e.target.value;
                    setItems((prev) => prev.map((it, i) => (i === idx ? { ...it, synonyms: val } : it)));
                  }}
                />
              </label>
              <button
                type="button"
                className="btn"
                disabled={items.length <= 1}
                onClick={() => setItems((prev) => prev.filter((_, i) => i !== idx))}
              >
                Remove
              </button>
            </div>
          ))}
        </div>

        <div
          className="card"
          style={{ marginBottom: 0, background: "var(--surface-alt, #f8fafc)", display: "grid", gap: 10 }}
        >
          <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
            <div>
              <strong style={{ fontSize: 14 }}>Business Policies (Yes / No / Escalate)</strong>
              <div className="muted" style={{ fontSize: 12 }}>
                Define crisp answers for parking, home visit, payment modes, warranty, or owner escalation.
              </div>
            </div>
            <button
              type="button"
              className="btn"
              onClick={() =>
                setPolicies((prev) => [...prev, { key: "", decision: "yes", sentenceEn: "" }])
              }
            >
              + Add Policy
            </button>
          </div>

          {policies.map((p, idx) => (
            <div
              key={idx}
              style={{
                display: "grid",
                gridTemplateColumns: "minmax(140px, 1fr) minmax(130px, 0.8fr) minmax(200px, 2fr) auto",
                gap: 8,
                alignItems: "end",
              }}
            >
              <label className="field">
                <span>Policy Key</span>
                <input
                  value={p.key}
                  placeholder="parking_available"
                  onChange={(e) => {
                    const val = e.target.value;
                    setPolicies((prev) => prev.map((row, i) => (i === idx ? { ...row, key: val } : row)));
                  }}
                />
              </label>
              <label className="field">
                <span>Policy Rule</span>
                <select
                  value={p.decision}
                  onChange={(e) => {
                    const val = e.target.value as "yes" | "no" | "escalate";
                    setPolicies((prev) => prev.map((row, i) => (i === idx ? { ...row, decision: val } : row)));
                  }}
                >
                  <option value="yes">Yes / Allowed</option>
                  <option value="no">No / Not Allowed</option>
                  <option value="escalate">Ask Owner (Escalate)</option>
                </select>
              </label>
              <label className="field">
                <span>Spoken Explanation</span>
                <input
                  value={p.sentenceEn}
                  placeholder="Yes, free customer parking is available."
                  onChange={(e) => {
                    const val = e.target.value;
                    setPolicies((prev) => prev.map((row, i) => (i === idx ? { ...row, sentenceEn: val } : row)));
                  }}
                />
              </label>
              <button
                type="button"
                className="btn"
                onClick={() => setPolicies((prev) => prev.filter((_, i) => i !== idx))}
              >
                Remove
              </button>
            </div>
          ))}
        </div>

        <div className="form-grid">
          <label className="field">
            <span>Discount Policy</span>
            <select name="bargaining_policy" defaultValue="ZERO_DISCOUNT">
              <option value="ZERO_DISCOUNT">Fixed Prices (No Discount)</option>
              <option value="ALLOW_UP_TO_X_PCT">Allow Discount up to %</option>
            </select>
          </label>
          <label className="field">
            <span>Max Discount % (if allowed)</span>
            <input type="number" name="max_discount_pct" defaultValue={0} min={0} max={50} />
          </label>
        </div>

        <VoiceTextarea
          label={`About Your Business (spoken overview in ${primaryLang}, no invented numbers)`}
          name="about_text"
          rows={3}
          defaultLang={primaryLang}
          defaultValue={
            "We provide specialist care with transparent pricing and warm service.\nCallers can book appointments in Telugu, Hindi, or English."
          }
          appendSeparator={"\n"}
          hint={`Click Speak (Mic) to describe your business in ${primaryLang}.`}
        />

        <div className="row" style={{ gap: 10 }}>
          <button className="btn btn-primary" type="submit">
            Save &amp; Activate Business Facts
          </button>
          {hasActiveFacts ? (
            <Link className="btn" href="/portal/agents">
              Next: Step 2 — Configure AI Agent Team →
            </Link>
          ) : null}
        </div>
      </form>
    </section>
  );
}
