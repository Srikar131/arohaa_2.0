"use client";

import Link from "next/link";
import { useState } from "react";

import { VoiceTextarea } from "@/components/mic-input";
import { EMPTY_FACT_FORM, type FactFormInitial } from "@/lib/fact-form";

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

// A new business starts with one blank row. Nothing here is ever a sample value: whatever the
// form shows when it opens is saved as a verified fact and spoken on calls.
const BLANK_ITEM: CatalogItemRow = { name: "", priceInr: "", durationMins: "", synonyms: "" };

export function KnowledgeStudio({
  brandName,
  ownerMobile,
  hasActiveFacts,
  initialItems,
  initial = EMPTY_FACT_FORM,
  saveManualFactsAction,
}: {
  brandName: string;
  ownerMobile: string;
  hasActiveFacts: boolean;
  initialItems?: CatalogItemRow[];
  initial?: FactFormInitial;
  saveManualFactsAction: (formData: FormData) => void | Promise<void>;
}) {
  const [primaryLang, setPrimaryLang] = useState<"te-IN" | "hi-IN" | "en-IN">(initial.primaryLanguage || "te-IN");
  const [items, setItems] = useState<CatalogItemRow[]>(
    initialItems && initialItems.length > 0 ? initialItems : [BLANK_ITEM],
  );
  const [policies, setPolicies] = useState<PolicyRow[]>(
    initial.policies,
  );

  const serializedItemsText = items
    .filter((it) => it.name.trim())
    .map(
      (it) =>
        `${it.name.trim()} | ${it.priceInr.trim() || "0"} | ${it.durationMins.trim()} | ${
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
            <input name="persona_name" defaultValue={initial.personaName} placeholder="e.g. Kavya" required />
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
            <input
              name="business_phone"
              defaultValue={initial.businessPhone || ownerMobile}
              placeholder="+919876543210"
            />
          </label>
        </div>

        <div className="form-grid">
          <label className="field">
            <span>Address Line</span>
            <input
              name="address_line1"
              defaultValue={initial.addressLine1}
              placeholder="Door number, street, area"
              required
            />
          </label>
          <label className="field">
            <span>City</span>
            <input name="address_city" defaultValue={initial.addressCity} required />
          </label>
          <label className="field">
            <span>State</span>
            <input name="address_state" defaultValue={initial.addressState} required />
          </label>
          <label className="field">
            <span>Pincode (6 digits)</span>
            <input name="address_pincode" defaultValue={initial.addressPincode} pattern="[1-9][0-9]{5}" required />
          </label>
        </div>

        <div className="form-grid">
          <label className="field">
            <span>Opens At (24h HH:MM)</span>
            <input
              name="open_time"
              defaultValue={initial.openTime}
              placeholder="09:30"
              pattern="([01][0-9]|2[0-3]):[0-5][0-9]"
              required
            />
          </label>
          <label className="field">
            <span>Closes At (24h HH:MM)</span>
            <input
              name="close_time"
              defaultValue={initial.closeTime}
              placeholder="20:00"
              pattern="([01][0-9]|2[0-3]):[0-5][0-9]"
              required
            />
          </label>
          <label className="field">
            <span>Open on Sundays?</span>
            <select name="sunday_open" defaultValue={initial.sundayOpen ? "yes" : "no"}>
              <option value="no">Closed on Sunday</option>
              <option value="yes">Open on Sunday</option>
            </select>
          </label>
          <label className="field">
            <span>Callback SLA (minutes)</span>
            <input
              type="number"
              name="callback_sla_minutes"
              defaultValue={initial.callbackSlaMinutes}
              placeholder="e.g. 60"
              min={5}
              max={1440}
              required
            />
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
                setItems((prev) => [...prev, { ...BLANK_ITEM }])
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
                  required={Boolean(row.name.trim())}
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
                  placeholder="The exact sentence callers should hear"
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
            <select name="bargaining_policy" defaultValue={initial.bargainingPolicy}>
              <option value="ZERO_DISCOUNT">Fixed Prices (No Discount)</option>
              <option value="ALLOW_UP_TO_X_PCT">Allow Discount up to %</option>
            </select>
          </label>
          <label className="field">
            <span>Max Discount % (if allowed)</span>
            <input type="number" name="max_discount_pct" defaultValue={initial.maxDiscountPct} min={0} max={50} />
          </label>
        </div>

        <VoiceTextarea
          label={`About Your Business (spoken overview in ${primaryLang}, no invented numbers)`}
          name="about_text"
          rows={3}
          defaultLang={primaryLang}
          defaultValue={initial.aboutText}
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
