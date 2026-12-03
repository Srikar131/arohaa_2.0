"use client";

import Link from "next/link";
import { useState } from "react";

import { VoiceTextarea } from "@/components/mic-input";
import type { ExtractedBusinessDraft, KnowledgeReadiness } from "@/lib/customer-api";
import {
  EMPTY_FACT_FORM,
  type FactFormInitial,
  type OfferFormRow,
} from "@/lib/fact-form";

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

type StudioTab = "intake" | "catalog" | "offers" | "details" | "policies";

const TAB_LABELS: Array<{ id: StudioTab; label: string }> = [
  { id: "intake", label: "1. Speak / Paste (AI Intake)" },
  { id: "catalog", label: "2. Services & Prices" },
  { id: "offers", label: "3. Offers & Promotions" },
  { id: "details", label: "4. Details & Hours" },
  { id: "policies", label: "5. Policies & FAQs" },
];

const BLANK_ITEM: CatalogItemRow = { name: "", priceInr: "", durationMins: "", synonyms: "" };
const BLANK_OFFER: OfferFormRow = {
  title: "",
  discountPct: "",
  promoCode: "",
  details: "",
  validUntil: "",
  isActive: true,
};

export function KnowledgeStudio({
  brandName,
  ownerMobile,
  hasActiveFacts,
  initialItems,
  initial = EMPTY_FACT_FORM,
  readiness,
  initialTab,
  saveManualFactsAction,
}: {
  brandName: string;
  ownerMobile: string;
  hasActiveFacts: boolean;
  initialItems?: CatalogItemRow[];
  initial?: FactFormInitial;
  readiness?: KnowledgeReadiness | null;
  initialTab?: string;
  saveManualFactsAction: (formData: FormData) => void | Promise<void>;
}) {
  const validTab = (raw?: string): StudioTab =>
    raw === "catalog" || raw === "offers" || raw === "details" || raw === "policies"
      ? raw
      : "intake";

  const [activeTab, setActiveTab] = useState<StudioTab>(validTab(initialTab));
  const [brand, setBrand] = useState(brandName);
  const [personaName, setPersonaName] = useState(initial.personaName || "Kavya");
  const [primaryLang, setPrimaryLang] = useState<"te-IN" | "hi-IN" | "en-IN">(
    initial.primaryLanguage || "te-IN",
  );
  const [businessPhone, setBusinessPhone] = useState(initial.businessPhone || ownerMobile);
  const [addressLine1, setAddressLine1] = useState(initial.addressLine1);
  const [addressCity, setAddressCity] = useState(initial.addressCity);
  const [addressState, setAddressState] = useState(initial.addressState);
  const [addressPincode, setAddressPincode] = useState(initial.addressPincode);
  const [openTime, setOpenTime] = useState(initial.openTime || "09:30");
  const [closeTime, setCloseTime] = useState(initial.closeTime || "20:00");
  const [sundayOpen, setSundayOpen] = useState<"yes" | "no">(initial.sundayOpen ? "yes" : "no");
  const [callbackSla, setCallbackSla] = useState(initial.callbackSlaMinutes || "60");
  const [bargainingPolicy, setBargainingPolicy] = useState<"ZERO_DISCOUNT" | "ALLOW_UP_TO_X_PCT">(
    initial.bargainingPolicy,
  );
  const [maxDiscountPct, setMaxDiscountPct] = useState(initial.maxDiscountPct || "0");
  const [aboutText, setAboutText] = useState(initial.aboutText);

  const [items, setItems] = useState<CatalogItemRow[]>(
    initialItems && initialItems.length > 0 ? initialItems : [BLANK_ITEM],
  );
  const [offers, setOffers] = useState<OfferFormRow[]>(
    initial.offers && initial.offers.length > 0 ? initial.offers : [BLANK_OFFER],
  );
  const [policies, setPolicies] = useState<PolicyRow[]>(initial.policies);

  // Voice-First AI Intake state
  const [intakeText, setIntakeText] = useState("");
  const [intakeUrl, setIntakeUrl] = useState("");
  const [extracting, setExtracting] = useState(false);
  const [extractError, setExtractError] = useState<string | null>(null);
  const [extractNotice, setExtractNotice] = useState<string | null>(null);
  const [missingQuestions, setMissingQuestions] = useState<string[]>([]);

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
    .map(
      (p) =>
        `${p.key.trim().toLowerCase().replace(/[^a-z0-9_]+/g, "_")} | ${p.decision} | ${p.sentenceEn.trim()}`,
    )
    .join("\n");

  const serializedOffersJson = JSON.stringify(
    offers
      .filter((o) => o.title.trim() || o.details.trim())
      .map((o) => ({
        title: o.title.trim(),
        discount_pct: o.discountPct.trim() ? Number(o.discountPct.trim()) : null,
        promo_code: o.promoCode.trim().toUpperCase(),
        details: o.details.trim(),
        valid_until: o.validUntil.trim(),
        is_active: o.isActive,
      })),
  );

  const runAiExtraction = async () => {
    if (!intakeText.trim() && !intakeUrl.trim()) {
      setExtractError("Speak or type about your business, or paste your website URL first.");
      return;
    }
    setExtracting(true);
    setExtractError(null);
    setExtractNotice(null);
    try {
      const response = await fetch("/api/knowledge/extract", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          raw_text: intakeText.trim(),
          website_url: intakeUrl.trim() || undefined,
          primary_language: primaryLang,
        }),
      });
      const data = (await response.json().catch(() => null)) as
        | { extracted?: ExtractedBusinessDraft; method?: string; error?: string }
        | null;
      if (!response.ok || !data?.extracted) {
        throw new Error(data?.error ?? `Extraction failed (HTTP ${response.status})`);
      }
      const draft = data.extracted;
      if (draft.brand_name && !brand.trim()) setBrand(draft.brand_name);
      if (draft.persona_name) setPersonaName(draft.persona_name);
      if (draft.primary_language) setPrimaryLang(draft.primary_language);
      if (draft.business_phone) setBusinessPhone(draft.business_phone);
      if (draft.address?.line1) setAddressLine1(draft.address.line1);
      if (draft.address?.city) setAddressCity(draft.address.city);
      if (draft.address?.state) setAddressState(draft.address.state);
      if (draft.address?.pincode) setAddressPincode(draft.address.pincode);
      if (draft.open_time) setOpenTime(draft.open_time);
      if (draft.close_time) setCloseTime(draft.close_time);
      setSundayOpen(draft.sunday_open ? "yes" : "no");
      if (draft.bargaining_policy) setBargainingPolicy(draft.bargaining_policy);
      if (typeof draft.max_discount_pct === "number" && draft.max_discount_pct > 0) {
        setMaxDiscountPct(String(draft.max_discount_pct));
      }

      if (draft.items?.length) {
        const mappedItems: CatalogItemRow[] = draft.items.map((it) => ({
          name: it.name,
          priceInr:
            typeof it.min_price_inr === "number" &&
            typeof it.max_price_inr === "number" &&
            it.max_price_inr > it.min_price_inr
              ? `${it.min_price_inr}-${it.max_price_inr}`
              : String(it.price_inr ?? 0),
          durationMins: it.duration_mins ? String(it.duration_mins) : "",
          synonyms: (it.synonyms ?? []).join(", "),
        }));
        setItems((prev) => {
          const existing = prev.filter((p) => p.name.trim());
          const seen = new Set(existing.map((e) => e.name.trim().toLowerCase()));
          const merged = [...existing, ...mappedItems.filter((m) => !seen.has(m.name.toLowerCase()))];
          return merged.length > 0 ? merged : [BLANK_ITEM];
        });
      }

      if (draft.offers?.length) {
        const mappedOffers: OfferFormRow[] = draft.offers.map((o) => ({
          title: o.title,
          discountPct: typeof o.discount_pct === "number" ? String(o.discount_pct) : "",
          promoCode: o.promo_code || "",
          details: o.details || "",
          validUntil: o.valid_until || "",
          isActive: o.is_active !== false,
        }));
        setOffers((prev) => {
          const existing = prev.filter((o) => o.title.trim() || o.details.trim());
          const seen = new Set(existing.map((e) => e.title.trim().toLowerCase()));
          const merged = [...existing, ...mappedOffers.filter((m) => !seen.has(m.title.toLowerCase()))];
          return merged.length > 0 ? merged : [BLANK_OFFER];
        });
      }

      if (draft.policies?.length) {
        setPolicies((prev) => {
          const seen = new Set(prev.map((p) => p.key.trim().toLowerCase()));
          const added: PolicyRow[] = draft.policies
            .filter((p) => !seen.has(p.key.toLowerCase()))
            .map((p) => ({ key: p.key, decision: p.decision, sentenceEn: p.sentence_en }));
          return [...prev, ...added];
        });
      }

      if (draft.about_lines?.length) {
        setAboutText((prev) => {
          const existingLines = prev
            .split(/\r?\n/)
            .map((l) => l.trim())
            .filter(Boolean);
          const merged = [...existingLines];
          for (const line of draft.about_lines) {
            if (!merged.includes(line)) merged.push(line);
          }
          return merged.join("\n");
        });
      }

      setMissingQuestions(draft.missing_questions ?? []);
      setExtractNotice(
        `Auto-filled via ${data.method === "gemini" ? "Gemini Business Brain" : "Smart Rule Extractor"}: ` +
          `${draft.items?.length ?? 0} service(s), ${draft.offers?.length ?? 0} offer(s), ` +
          `${draft.policies?.length ?? 0} policy rule(s). Review each tab and click Save & Activate.`,
      );
    } catch (err) {
      setExtractError(err instanceof Error ? err.message : "Could not extract knowledge.");
    } finally {
      setExtracting(false);
    }
  };

  const activeOffersCount = offers.filter((o) => (o.title.trim() || o.details.trim()) && o.isActive).length;
  const namedItemsCount = items.filter((i) => i.name.trim()).length;

  return (
    <div style={{ display: "grid", gap: 16 }}>
      {readiness ? (
        <section
          className="card"
          style={{
            marginBottom: 0,
            borderColor: readiness.ready ? "var(--ok, #16a34a)" : "var(--warn, #d97706)",
            display: "grid",
            gap: 10,
          }}
        >
          <div className="row" style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap" }}>
            <div>
              <strong style={{ fontSize: 15 }}>
                Golden Data Readiness: {readiness.score_pct}%
              </strong>
              <div className="muted" style={{ fontSize: 12 }}>
                {readiness.ready
                  ? "All required business knowledge is active. Your AI agents can place and receive live calls with zero hallucination."
                  : "Complete all required Golden Data items before placing your first test call or launching an outbound campaign."}
              </div>
            </div>
            <span className="badge" data-tone={readiness.ready ? "ok" : "warn"}>
              {readiness.ready ? "Ready for Live Calls" : "Setup Incomplete"}
            </span>
          </div>
          <div style={{ width: "100%", height: 8, background: "var(--border)", borderRadius: 999, overflow: "hidden" }}>
            <div
              style={{
                width: `${Math.max(4, Math.min(100, readiness.score_pct))}%`,
                height: "100%",
                background: readiness.ready ? "var(--ok, #16a34a)" : "var(--warn, #d97706)",
                transition: "width 200ms ease",
              }}
            />
          </div>
          <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
            {readiness.checks.map((chk) => (
              <button
                key={chk.id}
                type="button"
                className="btn"
                onClick={() => setActiveTab(chk.tab)}
                title={chk.hint}
                style={{
                  fontSize: 12,
                  padding: "4px 10px",
                  borderColor: chk.passed
                    ? "var(--ok, #16a34a)"
                    : chk.required
                      ? "var(--bad, #dc2626)"
                      : "var(--border)",
                }}
              >
                {chk.passed ? "✓" : chk.required ? "!" : "○"} {chk.label}
              </button>
            ))}
          </div>
        </section>
      ) : null}

      <section className="card" style={{ marginBottom: 0 }}>
        <div className="row" style={{ gap: 8, flexWrap: "wrap", marginBottom: 16 }}>
          {TAB_LABELS.map((tab) => {
            const selected = activeTab === tab.id;
            const suffix =
              tab.id === "catalog"
                ? ` (${namedItemsCount})`
                : tab.id === "offers"
                  ? ` (${activeOffersCount})`
                  : tab.id === "policies"
                    ? ` (${policies.length})`
                    : "";
            return (
              <button
                key={tab.id}
                type="button"
                className={selected ? "btn btn-primary" : "btn"}
                onClick={() => setActiveTab(tab.id)}
              >
                {tab.label}
                {suffix}
              </button>
            );
          })}
        </div>

        <form action={saveManualFactsAction} style={{ display: "grid", gap: 16 }}>
          {/* Controlled state mirrors so submitting from any tab saves all 5 tabs atomically */}
          <input type="hidden" name="brand_name" value={brand} />
          <input type="hidden" name="persona_name" value={personaName} />
          <input type="hidden" name="primary_language" value={primaryLang} />
          <input type="hidden" name="business_phone" value={businessPhone} />
          <input type="hidden" name="address_line1" value={addressLine1} />
          <input type="hidden" name="address_city" value={addressCity} />
          <input type="hidden" name="address_state" value={addressState} />
          <input type="hidden" name="address_pincode" value={addressPincode} />
          <input type="hidden" name="open_time" value={openTime} />
          <input type="hidden" name="close_time" value={closeTime} />
          <input type="hidden" name="sunday_open" value={sundayOpen} />
          <input type="hidden" name="callback_sla_minutes" value={callbackSla} />
          <input type="hidden" name="bargaining_policy" value={bargainingPolicy} />
          <input type="hidden" name="max_discount_pct" value={maxDiscountPct} />
          <input type="hidden" name="about_text" value={aboutText} />
          <input type="hidden" name="items_text" value={serializedItemsText} />
          <input type="hidden" name="policies_text" value={serializedPoliciesText} />
          <input type="hidden" name="offers_json" value={serializedOffersJson} />

          {activeTab === "intake" ? (
            <div style={{ display: "grid", gap: 14 }}>
              <div className="notice" data-tone="info">
                <strong>No website needed — just talk or paste freely!</strong> Click{" "}
                <em>Speak (Mic)</em> below and explain your business in Telugu, Hindi, or English
                (services, prices, offers, timings, address, and rules). AI will structure everything into the tabs automatically.
              </div>

              <VoiceTextarea
                label="Speak or Paste Anything About Your Business"
                name="intake_raw_preview"
                rows={5}
                value={intakeText}
                onValueChange={setIntakeText}
                defaultLang={primaryLang}
                placeholder={
                  "Example: Namaste! This is Sri Sai Dental Care in Madhapur Hyderabad 500081. " +
                  "Consultation is 500 rupees, cleaning is 1500 rupees, root canal 3500 to 5000. " +
                  "We have a 20% off new patient offer with code WELCOME20. Open 9:30 am to 8 pm, Sunday closed. Parking and UPI available."
                }
              />

              <label className="field">
                <span>Optional Website / Brochure Page URL</span>
                <input
                  type="url"
                  value={intakeUrl}
                  onChange={(e) => setIntakeUrl(e.target.value)}
                  placeholder="https://yourbusiness.in/services (leave blank if you have no website)"
                />
              </label>

              <div className="row" style={{ gap: 10, alignItems: "center", flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={extracting}
                  onClick={() => void runAiExtraction()}
                >
                  {extracting ? "Extracting Golden Data…" : "Auto-Fill Knowledge with AI"}
                </button>
                <span className="muted" style={{ fontSize: 12 }}>
                  Review Services, Offers, and Address tabs after auto-fill before saving live.
                </span>
              </div>

              {extractError ? (
                <p className="notice" role="alert">
                  {extractError}
                </p>
              ) : null}
              {extractNotice ? <p className="notice">{extractNotice}</p> : null}
              {missingQuestions.length > 0 ? (
                <div className="card" style={{ marginBottom: 0, background: "var(--surface-alt, #f8fafc)" }}>
                  <strong style={{ fontSize: 13 }}>Quick Questions to Complete Your Golden Data:</strong>
                  <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: 13 }}>
                    {missingQuestions.map((q, i) => (
                      <li key={i}>{q}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          ) : null}

          {activeTab === "catalog" ? (
            <div style={{ display: "grid", gap: 14 }}>
              <div
                className="card"
                style={{ marginBottom: 0, background: "var(--surface-alt, #f8fafc)", display: "grid", gap: 10 }}
              >
                <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
                  <div>
                    <strong style={{ fontSize: 14 }}>Verified Services &amp; Prices (Zero-Guess Catalog)</strong>
                    <div className="muted" style={{ fontSize: 12 }}>
                      Use whole numbers (`500`) or ranges (`1500-2500`). Callers only receive verified quotes saved here.
                    </div>
                  </div>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => setItems((prev) => [...prev, { ...BLANK_ITEM }])}
                  >
                    + Add Service
                  </button>
                </div>

                {items.map((row, idx) => (
                  <div
                    key={idx}
                    style={{
                      display: "grid",
                      gridTemplateColumns:
                        "minmax(160px, 1.5fr) minmax(100px, 0.8fr) minmax(80px, 0.6fr) minmax(150px, 1.4fr) auto",
                      gap: 8,
                      alignItems: "end",
                    }}
                  >
                    <label className="field">
                      <span>Service / Item Name</span>
                      <input
                        value={row.name}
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
                        value={row.priceInr}
                        placeholder="500 or 500-1000"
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
                          setItems((prev) =>
                            prev.map((it, i) => (i === idx ? { ...it, durationMins: val } : it)),
                          );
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

              <div className="form-grid">
                <label className="field">
                  <span>General Bargaining Policy</span>
                  <select
                    value={bargainingPolicy}
                    onChange={(e) =>
                      setBargainingPolicy(e.target.value as "ZERO_DISCOUNT" | "ALLOW_UP_TO_X_PCT")
                    }
                  >
                    <option value="ZERO_DISCOUNT">Fixed Prices (No Unlisted Discount)</option>
                    <option value="ALLOW_UP_TO_X_PCT">Allow Negotiation Discount up to %</option>
                  </select>
                </label>
                <label className="field">
                  <span>Max Negotiation Discount % (0–50)</span>
                  <input
                    type="number"
                    min={0}
                    max={50}
                    value={maxDiscountPct}
                    onChange={(e) => setMaxDiscountPct(e.target.value)}
                  />
                </label>
              </div>
            </div>
          ) : null}

          {activeTab === "offers" ? (
            <div style={{ display: "grid", gap: 14 }}>
              <div className="notice" data-tone="info">
                <strong>Zero Unmentioned Offers Guard:</strong> Active offers saved here are proactively
                pitched by your AI sales &amp; receptionist agents to convert callers. Anything NOT listed
                here can never be promised by the AI.
              </div>

              <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
                <strong style={{ fontSize: 14 }}>Active Offers &amp; Promotions ({activeOffersCount} active)</strong>
                <button
                  type="button"
                  className="btn"
                  onClick={() => setOffers((prev) => [...prev, { ...BLANK_OFFER }])}
                >
                  + Add Offer
                </button>
              </div>

              {offers.map((offer, idx) => (
                <div
                  key={idx}
                  className="card"
                  style={{
                    marginBottom: 0,
                    background: "var(--surface-alt, #f8fafc)",
                    display: "grid",
                    gap: 10,
                  }}
                >
                  <div className="form-grid">
                    <label className="field">
                      <span>Offer Headline</span>
                      <input
                        value={offer.title}
                        placeholder="e.g. Festival 20% Off New Patient Package"
                        onChange={(e) => {
                          const val = e.target.value;
                          setOffers((prev) => prev.map((o, i) => (i === idx ? { ...o, title: val } : o)));
                        }}
                      />
                    </label>
                    <label className="field">
                      <span>Discount % (optional)</span>
                      <input
                        type="number"
                        min={0}
                        max={90}
                        placeholder="20"
                        value={offer.discountPct}
                        onChange={(e) => {
                          const val = e.target.value;
                          setOffers((prev) =>
                            prev.map((o, i) => (i === idx ? { ...o, discountPct: val } : o)),
                          );
                        }}
                      />
                    </label>
                    <label className="field">
                      <span>Promo / Referral Code</span>
                      <input
                        value={offer.promoCode}
                        placeholder="WELCOME20"
                        onChange={(e) => {
                          const val = e.target.value;
                          setOffers((prev) =>
                            prev.map((o, i) => (i === idx ? { ...o, promoCode: val } : o)),
                          );
                        }}
                      />
                    </label>
                    <label className="field">
                      <span>Valid Until</span>
                      <input
                        value={offer.validUntil}
                        placeholder="31 Dec 2026"
                        onChange={(e) => {
                          const val = e.target.value;
                          setOffers((prev) =>
                            prev.map((o, i) => (i === idx ? { ...o, validUntil: val } : o)),
                          );
                        }}
                      />
                    </label>
                  </div>

                  <div className="row" style={{ gap: 12, alignItems: "end", flexWrap: "wrap" }}>
                    <label className="field" style={{ flex: 1, minWidth: 260 }}>
                      <span>Exact Terms Caller Should Hear</span>
                      <input
                        value={offer.details}
                        placeholder="Valid on first consultation + cleaning booking this week"
                        onChange={(e) => {
                          const val = e.target.value;
                          setOffers((prev) =>
                            prev.map((o, i) => (i === idx ? { ...o, details: val } : o)),
                          );
                        }}
                      />
                    </label>
                    <label className="row" style={{ gap: 6, fontSize: 13, paddingBottom: 8 }}>
                      <input
                        type="checkbox"
                        checked={offer.isActive}
                        onChange={(e) => {
                          const checked = e.target.checked;
                          setOffers((prev) =>
                            prev.map((o, i) => (i === idx ? { ...o, isActive: checked } : o)),
                          );
                        }}
                      />
                      <span>Active (Pitch on calls)</span>
                    </label>
                    <button
                      type="button"
                      className="btn"
                      onClick={() =>
                        setOffers((prev) =>
                          prev.length <= 1 ? [{ ...BLANK_OFFER }] : prev.filter((_, i) => i !== idx),
                        )
                      }
                    >
                      Remove
                    </button>
                  </div>
                </div>
              ))}
            </div>
          ) : null}

          {activeTab === "details" ? (
            <div style={{ display: "grid", gap: 14 }}>
              <div className="form-grid">
                <label className="field">
                  <span>Business Brand Name</span>
                  <input value={brand} onChange={(e) => setBrand(e.target.value)} required />
                </label>
                <label className="field">
                  <span>Default Assistant Name</span>
                  <input
                    value={personaName}
                    placeholder="e.g. Kavya"
                    onChange={(e) => setPersonaName(e.target.value)}
                    required
                  />
                </label>
                <label className="field">
                  <span>Primary Business Language</span>
                  <select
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
                    value={businessPhone}
                    onChange={(e) => setBusinessPhone(e.target.value)}
                    placeholder="+919876543210"
                  />
                </label>
              </div>

              <div className="form-grid">
                <label className="field">
                  <span>Address Line</span>
                  <input
                    value={addressLine1}
                    placeholder="Door number, street, area"
                    onChange={(e) => setAddressLine1(e.target.value)}
                    required
                  />
                </label>
                <label className="field">
                  <span>City</span>
                  <input value={addressCity} onChange={(e) => setAddressCity(e.target.value)} required />
                </label>
                <label className="field">
                  <span>State</span>
                  <input value={addressState} onChange={(e) => setAddressState(e.target.value)} required />
                </label>
                <label className="field">
                  <span>Pincode (6 digits)</span>
                  <input
                    value={addressPincode}
                    pattern="[1-9][0-9]{5}"
                    onChange={(e) => setAddressPincode(e.target.value)}
                    required
                  />
                </label>
              </div>

              <div className="form-grid">
                <label className="field">
                  <span>Opens At (24h HH:MM)</span>
                  <input
                    value={openTime}
                    placeholder="09:30"
                    pattern="([01][0-9]|2[0-3]):[0-5][0-9]"
                    onChange={(e) => setOpenTime(e.target.value)}
                    required
                  />
                </label>
                <label className="field">
                  <span>Closes At (24h HH:MM)</span>
                  <input
                    value={closeTime}
                    placeholder="20:00"
                    pattern="([01][0-9]|2[0-3]):[0-5][0-9]"
                    onChange={(e) => setCloseTime(e.target.value)}
                    required
                  />
                </label>
                <label className="field">
                  <span>Open on Sundays?</span>
                  <select
                    value={sundayOpen}
                    onChange={(e) => setSundayOpen(e.target.value as "yes" | "no")}
                  >
                    <option value="no">Closed on Sunday</option>
                    <option value="yes">Open on Sunday</option>
                  </select>
                </label>
                <label className="field">
                  <span>Callback SLA (minutes)</span>
                  <input
                    type="number"
                    value={callbackSla}
                    onChange={(e) => setCallbackSla(e.target.value)}
                    placeholder="e.g. 60"
                    min={5}
                    max={1440}
                    required
                  />
                </label>
              </div>

              <VoiceTextarea
                label={`About Your Business & Key Sales Pitch (spoken overview in ${primaryLang})`}
                name="about_text_editor"
                rows={4}
                defaultLang={primaryLang}
                value={aboutText}
                onValueChange={setAboutText}
                appendSeparator={"\n"}
                hint="Describe what makes your business stand out, trust signals, specializations, and why callers should book."
              />
            </div>
          ) : null}

          {activeTab === "policies" ? (
            <div
              className="card"
              style={{ marginBottom: 0, background: "var(--surface-alt, #f8fafc)", display: "grid", gap: 10 }}
            >
              <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
                <div>
                  <strong style={{ fontSize: 14 }}>Business Policies &amp; FAQs (Yes / No / Escalate)</strong>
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

              {policies.length === 0 ? (
                <p className="muted" style={{ fontSize: 13 }}>
                  No custom policy rules yet. Click <strong>+ Add Policy</strong> or use{" "}
                  <strong>Speak / Paste (AI Intake)</strong>.
                </p>
              ) : null}

              {policies.map((p, idx) => (
                <div
                  key={idx}
                  style={{
                    display: "grid",
                    gridTemplateColumns:
                      "minmax(140px, 1fr) minmax(130px, 0.8fr) minmax(200px, 2fr) auto",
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
                        setPolicies((prev) =>
                          prev.map((row, i) => (i === idx ? { ...row, decision: val } : row)),
                        );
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
                        setPolicies((prev) =>
                          prev.map((row, i) => (i === idx ? { ...row, sentenceEn: val } : row)),
                        );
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
          ) : null}

          <div className="row" style={{ gap: 10, paddingTop: 4, flexWrap: "wrap" }}>
            <button className="btn btn-primary" type="submit">
              Save &amp; Activate Business Knowledge
            </button>
            {hasActiveFacts ? (
              <Link className="btn" href="/portal/agents">
                Next: Configure AI Agent Team →
              </Link>
            ) : null}
          </div>
        </form>
      </section>
    </div>
  );
}
