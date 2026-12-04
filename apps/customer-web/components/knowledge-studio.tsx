"use client";

import {
  ArrowRight,
  Check,
  CheckCircle,
  Circle,
  ListChecks,
  MagicWand,
  Microphone,
  Percent,
  Plus,
  Storefront,
  Tag,
  Trash,
  WarningCircle,
} from "@phosphor-icons/react";
import Link from "next/link";
import { type ReactNode, useState } from "react";
import { useFormStatus } from "react-dom";

import { VoiceTextarea } from "@/components/mic-input";
import type { ExtractedBusinessDraft, KnowledgeReadiness } from "@/lib/customer-api";
import {
  EMPTY_FACT_FORM,
  type FactFormInitial,
  type OfferFormRow,
} from "@/lib/fact-form";
import { READINESS_LABELS } from "@/lib/format";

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

const TAB_LABELS: Array<{ id: StudioTab; label: string; icon: ReactNode }> = [
  { id: "intake", label: "Describe it", icon: <Microphone size={15} aria-hidden /> },
  { id: "catalog", label: "Services", icon: <Tag size={15} aria-hidden /> },
  { id: "offers", label: "Offers", icon: <Percent size={15} aria-hidden /> },
  { id: "details", label: "Hours and address", icon: <Storefront size={15} aria-hidden /> },
  { id: "policies", label: "Policies", icon: <ListChecks size={15} aria-hidden /> },
];

// Plain names for the readiness checks the gateway sends (apps/api-gateway/fact_builder.py).
function SaveButton() {
  const { pending } = useFormStatus();
  return (
    <button className="btn btn-primary" type="submit" disabled={pending}>
      <Check size={16} weight="bold" aria-hidden />
      {pending ? "Saving and going live..." : "Save and make live"}
    </button>
  );
}

/** Field label shown on the first repeated row (and on small screens), and read aloud on every row. */
function RowLabel({ first, children }: { first: boolean; children: ReactNode }) {
  return <span className={first ? undefined : "visually-hidden"}>{children}</span>;
}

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
  aside,
}: {
  brandName: string;
  ownerMobile: string;
  hasActiveFacts: boolean;
  initialItems?: CatalogItemRow[];
  initial?: FactFormInitial;
  readiness?: KnowledgeReadiness | null;
  initialTab?: string;
  saveManualFactsAction: (formData: FormData) => void | Promise<void>;
  aside?: ReactNode;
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
      setExtractError("Say or type something about your business, or add a web page, first.");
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
      const n = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;
      setExtractNotice(
        `Filled in ${n(draft.items?.length ?? 0, "service", "services")}, ${n(draft.offers?.length ?? 0, "offer", "offers")} ` +
          `and ${n(draft.policies?.length ?? 0, "policy", "policies")}${data.method === "gemini" ? " using AI" : ""}. ` +
          "Check each tab, then save to make it live.",
      );
    } catch (err) {
      setExtractError(err instanceof Error ? err.message : "Could not extract knowledge.");
    } finally {
      setExtracting(false);
    }
  };

  const activeOffersCount = offers.filter((o) => (o.title.trim() || o.details.trim()) && o.isActive).length;
  const namedItemsCount = items.filter((i) => i.name.trim()).length;

  const counts: Partial<Record<StudioTab, number>> = {
    catalog: namedItemsCount,
    offers: activeOffersCount,
    policies: policies.length,
  };

  return (
    <div className="grid-main-aside">
      <section className="panel">
        <div className="tabs" role="tablist" aria-label="Business knowledge sections">
          {TAB_LABELS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              className="tab-link"
              aria-selected={activeTab === tab.id}
              onClick={() => setActiveTab(tab.id)}
            >
              {tab.icon}
              {tab.label}
              {typeof counts[tab.id] === "number" ? <span className="nav-count">{counts[tab.id]}</span> : null}
            </button>
          ))}
        </div>

        <form action={saveManualFactsAction}>
          {/* Every tab writes to these, so saving from any tab saves all five together. */}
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

          <div className="panel-body stack">
            {activeTab === "intake" ? (
              <>
                <p className="muted" style={{ margin: 0, fontSize: 14 }}>
                  No website needed. Press the microphone and talk about your business in Telugu, Hindi or English, or
                  paste a brochure. Arohha sorts it into services, offers, hours and policies for you to check.
                </p>
                <VoiceTextarea
                  label="About your business"
                  name="intake_raw_preview"
                  rows={6}
                  value={intakeText}
                  onValueChange={setIntakeText}
                  defaultLang={primaryLang}
                  placeholder={
                    "Namaste, this is Sri Sai Dental Care in Madhapur, Hyderabad 500081. Consultation is ₹500, " +
                    "cleaning ₹1,500, root canal ₹3,500 to ₹5,000. New patients get 20% off with code WELCOME20. " +
                    "Open 9:30 am to 8 pm, closed Sunday. Parking and UPI available."
                  }
                />
                <label className="field">
                  <span>A web page to read too (optional)</span>
                  <input
                    className="input"
                    type="url"
                    value={intakeUrl}
                    onChange={(e) => setIntakeUrl(e.target.value)}
                    placeholder="https://yourbusiness.in/services"
                  />
                </label>
                <div className="cluster">
                  <button
                    type="button"
                    className="btn btn-accent"
                    disabled={extracting}
                    onClick={() => void runAiExtraction()}
                  >
                    <MagicWand size={16} aria-hidden />
                    {extracting ? "Reading your business..." : "Fill in the sections for me"}
                  </button>
                  <span className="faint" style={{ fontSize: 12.5 }}>
                    Nothing goes live until you save.
                  </span>
                </div>
                {extractError ? (
                  <p className="notice" data-tone="bad" role="alert" style={{ margin: 0 }}>
                    <WarningCircle size={18} weight="fill" aria-hidden />
                    <span>{extractError}</span>
                  </p>
                ) : null}
                {extractNotice ? (
                  <p className="notice" data-tone="ok" style={{ margin: 0 }}>
                    <CheckCircle size={18} weight="fill" aria-hidden />
                    <span>{extractNotice}</span>
                  </p>
                ) : null}
                {missingQuestions.length > 0 ? (
                  <div className="inset">
                    <strong style={{ fontSize: 13.5 }}>A few things callers will ask that we could not find</strong>
                    <ul style={{ margin: "8px 0 0", paddingLeft: 18, fontSize: 13.5, display: "grid", gap: 4 }}>
                      {missingQuestions.map((q, i) => (
                        <li key={i}>{q}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </>
            ) : null}

            {activeTab === "catalog" ? (
              <>
                <div className="spread">
                  <p className="muted" style={{ margin: 0, fontSize: 14 }}>
                    Your employees quote only these prices. Use a single amount like 500 or a range like 1500-2500.
                  </p>
                  <button type="button" className="btn btn-sm" onClick={() => setItems((prev) => [...prev, { ...BLANK_ITEM }])}>
                    <Plus size={14} aria-hidden /> Add a service
                  </button>
                </div>
                <div className="repeat-rows">
                  {items.map((row, idx) => (
                    <div key={idx} className="repeat-row">
                      <label className="field">
                        <RowLabel first={idx === 0}>Service</RowLabel>
                        <input
                          className="input"
                          value={row.name}
                          placeholder="Consultation"
                          onChange={(e) => {
                            const val = e.target.value;
                            setItems((prev) => prev.map((it, i) => (i === idx ? { ...it, name: val } : it)));
                          }}
                        />
                      </label>
                      <label className="field">
                        <RowLabel first={idx === 0}>Price in ₹</RowLabel>
                        <input
                          className="input tabular"
                          value={row.priceInr}
                          placeholder="500"
                          inputMode="numeric"
                          onChange={(e) => {
                            const val = e.target.value;
                            setItems((prev) => prev.map((it, i) => (i === idx ? { ...it, priceInr: val } : it)));
                          }}
                        />
                      </label>
                      <label className="field">
                        <RowLabel first={idx === 0}>Minutes</RowLabel>
                        <input
                          className="input tabular"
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
                        <RowLabel first={idx === 0}>Words callers use</RowLabel>
                        <input
                          className="input"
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
                        className="btn btn-ghost btn-icon"
                        aria-label={`Remove ${row.name || "this service"}`}
                        disabled={items.length <= 1}
                        onClick={() => setItems((prev) => prev.filter((_, i) => i !== idx))}
                      >
                        <Trash size={16} aria-hidden />
                      </button>
                    </div>
                  ))}
                </div>
                <div className="form-grid">
                  <label className="field">
                    <span>Discounts on the phone</span>
                    <select
                      className="select"
                      value={bargainingPolicy}
                      onChange={(e) => setBargainingPolicy(e.target.value as "ZERO_DISCOUNT" | "ALLOW_UP_TO_X_PCT")}
                    >
                      <option value="ZERO_DISCOUNT">Prices are fixed, no discounts</option>
                      <option value="ALLOW_UP_TO_X_PCT">Can offer a discount up to a limit</option>
                    </select>
                  </label>
                  <label className="field">
                    <span>Largest discount allowed, in %</span>
                    <input
                      className="input tabular"
                      type="number"
                      min={0}
                      max={50}
                      value={maxDiscountPct}
                      disabled={bargainingPolicy === "ZERO_DISCOUNT"}
                      onChange={(e) => setMaxDiscountPct(e.target.value)}
                    />
                  </label>
                </div>
              </>
            ) : null}

            {activeTab === "offers" ? (
              <>
                <div className="spread">
                  <p className="muted" style={{ margin: 0, fontSize: 14 }}>
                    Active offers are mentioned to callers when they fit. Your employees never promise an offer that is not here.
                  </p>
                  <button type="button" className="btn btn-sm" onClick={() => setOffers((prev) => [...prev, { ...BLANK_OFFER }])}>
                    <Plus size={14} aria-hidden /> Add an offer
                  </button>
                </div>
                {offers.map((offer, idx) => (
                  <div key={idx} className="inset stack-sm" style={{ opacity: offer.isActive ? 1 : 0.7 }}>
                    <div className="form-grid">
                      <label className="field">
                        <span>Offer</span>
                        <input
                          className="input"
                          value={offer.title}
                          placeholder="20% off for new patients"
                          onChange={(e) => {
                            const val = e.target.value;
                            setOffers((prev) => prev.map((o, i) => (i === idx ? { ...o, title: val } : o)));
                          }}
                        />
                      </label>
                      <label className="field">
                        <span>Discount in % (optional)</span>
                        <input
                          className="input tabular"
                          type="number"
                          min={0}
                          max={90}
                          placeholder="20"
                          value={offer.discountPct}
                          onChange={(e) => {
                            const val = e.target.value;
                            setOffers((prev) => prev.map((o, i) => (i === idx ? { ...o, discountPct: val } : o)));
                          }}
                        />
                      </label>
                      <label className="field">
                        <span>Code</span>
                        <input
                          className="input"
                          value={offer.promoCode}
                          placeholder="WELCOME20"
                          onChange={(e) => {
                            const val = e.target.value;
                            setOffers((prev) => prev.map((o, i) => (i === idx ? { ...o, promoCode: val } : o)));
                          }}
                        />
                      </label>
                      <label className="field">
                        <span>Valid until</span>
                        <input
                          className="input"
                          value={offer.validUntil}
                          placeholder="31 Dec 2026"
                          onChange={(e) => {
                            const val = e.target.value;
                            setOffers((prev) => prev.map((o, i) => (i === idx ? { ...o, validUntil: val } : o)));
                          }}
                        />
                      </label>
                    </div>
                    <label className="field">
                      <span>Exact terms callers should hear</span>
                      <input
                        className="input"
                        value={offer.details}
                        placeholder="On the first consultation and cleaning booked this week"
                        onChange={(e) => {
                          const val = e.target.value;
                          setOffers((prev) => prev.map((o, i) => (i === idx ? { ...o, details: val } : o)));
                        }}
                      />
                    </label>
                    <div className="spread">
                      <label className="check">
                        <input
                          type="checkbox"
                          checked={offer.isActive}
                          onChange={(e) => {
                            const checked = e.target.checked;
                            setOffers((prev) => prev.map((o, i) => (i === idx ? { ...o, isActive: checked } : o)));
                          }}
                        />
                        <span>Mention this offer on calls</span>
                      </label>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={() =>
                          setOffers((prev) => (prev.length <= 1 ? [{ ...BLANK_OFFER }] : prev.filter((_, i) => i !== idx)))
                        }
                      >
                        <Trash size={14} aria-hidden /> Remove
                      </button>
                    </div>
                  </div>
                ))}
              </>
            ) : null}

            {activeTab === "details" ? (
              <>
                <div className="form-grid">
                  <label className="field">
                    <span>Business name as callers hear it</span>
                    <input className="input" value={brand} onChange={(e) => setBrand(e.target.value)} required />
                  </label>
                  <label className="field">
                    <span>Default employee name</span>
                    <input
                      className="input"
                      value={personaName}
                      placeholder="Kavya"
                      onChange={(e) => setPersonaName(e.target.value)}
                      required
                    />
                  </label>
                  <label className="field">
                    <span>Main language</span>
                    <select
                      className="select"
                      value={primaryLang}
                      onChange={(e) => setPrimaryLang(e.target.value as "te-IN" | "hi-IN" | "en-IN")}
                    >
                      <option value="te-IN">Telugu (తెలుగు)</option>
                      <option value="hi-IN">Hindi (हिन्दी)</option>
                      <option value="en-IN">English (India)</option>
                    </select>
                  </label>
                  <label className="field">
                    <span>Phone number callers can use</span>
                    <input
                      className="input tabular"
                      value={businessPhone}
                      onChange={(e) => setBusinessPhone(e.target.value)}
                      placeholder="+91 98765 43210"
                      inputMode="tel"
                    />
                  </label>
                </div>
                <div className="form-grid">
                  <label className="field">
                    <span>Address</span>
                    <input
                      className="input"
                      value={addressLine1}
                      placeholder="Door number, street, area"
                      onChange={(e) => setAddressLine1(e.target.value)}
                      required
                    />
                  </label>
                  <label className="field">
                    <span>City</span>
                    <input className="input" value={addressCity} onChange={(e) => setAddressCity(e.target.value)} required />
                  </label>
                  <label className="field">
                    <span>State</span>
                    <input className="input" value={addressState} onChange={(e) => setAddressState(e.target.value)} required />
                  </label>
                  <label className="field">
                    <span>PIN code</span>
                    <input
                      className="input tabular"
                      value={addressPincode}
                      pattern="[1-9][0-9]{5}"
                      inputMode="numeric"
                      title="Six digits, for example 500081"
                      onChange={(e) => setAddressPincode(e.target.value)}
                      required
                    />
                  </label>
                </div>
                <div className="form-grid">
                  <label className="field">
                    <span>Opens at</span>
                    <input
                      className="input tabular"
                      value={openTime}
                      placeholder="09:30"
                      pattern="([01][0-9]|2[0-3]):[0-5][0-9]"
                      title="24-hour time, for example 09:30"
                      onChange={(e) => setOpenTime(e.target.value)}
                      required
                    />
                  </label>
                  <label className="field">
                    <span>Closes at</span>
                    <input
                      className="input tabular"
                      value={closeTime}
                      placeholder="20:00"
                      pattern="([01][0-9]|2[0-3]):[0-5][0-9]"
                      title="24-hour time, for example 20:00"
                      onChange={(e) => setCloseTime(e.target.value)}
                      required
                    />
                  </label>
                  <label className="field">
                    <span>Sundays</span>
                    <select className="select" value={sundayOpen} onChange={(e) => setSundayOpen(e.target.value as "yes" | "no")}>
                      <option value="no">Closed on Sunday</option>
                      <option value="yes">Open on Sunday</option>
                    </select>
                  </label>
                  <label className="field">
                    <span>You call back within (minutes)</span>
                    <input
                      className="input tabular"
                      type="number"
                      value={callbackSla}
                      onChange={(e) => setCallbackSla(e.target.value)}
                      placeholder="60"
                      min={5}
                      max={1440}
                      required
                    />
                  </label>
                </div>
                <VoiceTextarea
                  label="What makes you the right choice"
                  name="about_text_editor"
                  rows={4}
                  defaultLang={primaryLang}
                  value={aboutText}
                  onValueChange={setAboutText}
                  appendSeparator={"\n"}
                  hint="One point per line: specialities, years in business, awards, what callers like about you."
                />
              </>
            ) : null}

            {activeTab === "policies" ? (
              <>
                <div className="spread">
                  <p className="muted" style={{ margin: 0, fontSize: 14 }}>
                    Clear answers for the questions callers repeat: parking, home visits, payment, warranty. Choose
                    &ldquo;Ask me first&rdquo; and the question comes to Needs you.
                  </p>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => setPolicies((prev) => [...prev, { key: "", decision: "yes", sentenceEn: "" }])}
                  >
                    <Plus size={14} aria-hidden /> Add a policy
                  </button>
                </div>
                {policies.length === 0 ? (
                  <div className="empty" style={{ padding: "24px 12px" }}>
                    <strong>No policies yet</strong>
                    <p>Add one here, or describe your rules on the first tab and they are filled in for you.</p>
                  </div>
                ) : (
                  <div className="repeat-rows">
                    {policies.map((p, idx) => (
                      <div key={idx} className="repeat-row" data-cols="policy">
                        <label className="field">
                          <RowLabel first={idx === 0}>Topic</RowLabel>
                          <input
                            className="input"
                            value={p.key.replaceAll("_", " ")}
                            placeholder="Parking available"
                            onChange={(e) => {
                              const val = e.target.value;
                              setPolicies((prev) => prev.map((row, i) => (i === idx ? { ...row, key: val } : row)));
                            }}
                          />
                        </label>
                        <label className="field">
                          <RowLabel first={idx === 0}>Answer</RowLabel>
                          <select
                            className="select"
                            value={p.decision}
                            onChange={(e) => {
                              const val = e.target.value as "yes" | "no" | "escalate";
                              setPolicies((prev) => prev.map((row, i) => (i === idx ? { ...row, decision: val } : row)));
                            }}
                          >
                            <option value="yes">Yes</option>
                            <option value="no">No</option>
                            <option value="escalate">Ask me first</option>
                          </select>
                        </label>
                        <label className="field">
                          <RowLabel first={idx === 0}>What callers hear</RowLabel>
                          <input
                            className="input"
                            value={p.sentenceEn}
                            placeholder="Yes, free parking is right outside."
                            onChange={(e) => {
                              const val = e.target.value;
                              setPolicies((prev) => prev.map((row, i) => (i === idx ? { ...row, sentenceEn: val } : row)));
                            }}
                          />
                        </label>
                        <button
                          type="button"
                          className="btn btn-ghost btn-icon"
                          aria-label={`Remove ${p.key || "this policy"}`}
                          onClick={() => setPolicies((prev) => prev.filter((_, i) => i !== idx))}
                        >
                          <Trash size={16} aria-hidden />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </>
            ) : null}
          </div>

          <div className="panel-foot spread">
            <span className="muted" style={{ fontSize: 13 }}>
              Saving all five sections creates a new version and puts it live on every call.
            </span>
            <div className="cluster">
              {hasActiveFacts ? (
                <Link className="btn btn-ghost" href="/portal/agents">
                  Your employees <ArrowRight size={14} aria-hidden />
                </Link>
              ) : null}
              <SaveButton />
            </div>
          </div>
        </form>
      </section>

      <div className="stack">
        {readiness ? (
          <section className="panel">
            <div className="panel-head">
              <div>
                <h2 className="panel-title">Ready for real calls?</h2>
                <p className="panel-sub">
                  {readiness.ready
                    ? "Everything callers usually ask is covered."
                    : "Finish the required items before your first live call or campaign."}
                </p>
              </div>
              <span className="badge" data-tone={readiness.ready ? "ok" : "warn"}>
                {readiness.score_pct}%
              </span>
            </div>
            <div className="panel-body stack-sm">
              <span className="meter" data-tone={readiness.ready ? "ok" : "accent"} aria-hidden>
                <span style={{ width: `${Math.max(2, Math.min(100, readiness.score_pct))}%` }} />
              </span>
              <ul className="check-list">
                {readiness.checks.map((chk) => (
                  <li key={chk.id}>
                    <button type="button" className="check-item" onClick={() => setActiveTab(chk.tab)} title={chk.hint}>
                      {chk.passed ? (
                        <CheckCircle size={16} weight="fill" className="text-ok" aria-hidden />
                      ) : chk.required ? (
                        <WarningCircle size={16} weight="fill" className="text-warn" aria-hidden />
                      ) : (
                        <Circle size={16} className="faint" aria-hidden />
                      )}
                      <span>
                        {READINESS_LABELS[chk.id] ?? chk.label}
                        <span className="visually-hidden">
                          {chk.passed ? ", done" : chk.required ? ", required" : ", recommended"}
                        </span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </section>
        ) : null}
        {aside}
      </div>
    </div>
  );
}
