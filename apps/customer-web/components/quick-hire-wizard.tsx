"use client";

import { useState } from "react";

import { VoiceTextarea } from "@/components/mic-input";

interface ServiceInput {
  name: string;
  priceInr: string;
}

const JOB_MODES = [
  {
    key: "INSTANT" as const,
    title: "Instant Lead Caller",
    desc: "Calls new website, ad, or CRM leads within seconds while they remember you.",
    defaultRole: "Admissions & Lead Advisor",
    defaultPersona: "Kavya",
    defaultPrompt:
      "Call new enquiries warmly within seconds, share exact verified prices and timings, answer questions honestly, and book a callback or visit slot.",
  },
  {
    key: "INBOUND" as const,
    title: "24/7 Inbound Receptionist",
    desc: "Answers incoming business phone calls, quotes verified prices, and captures bookings.",
    defaultRole: "24/7 Front Desk Receptionist",
    defaultPersona: "Divya",
    defaultPrompt:
      "Greet callers politely, answer pricing, address, and opening-hours questions strictly from verified facts, and help book an appointment.",
  },
  {
    key: "BULK" as const,
    title: "Bulk Campaign Caller",
    desc: "Dials uploaded customer lists during calling hours with retries.",
    defaultRole: "Outbound Follow-up Specialist",
    defaultPersona: "Arjun",
    defaultPrompt:
      "Reach out to our contact list politely, explain our services and verified pricing clearly, and confirm if they want a demo or callback.",
  },
] as const;

export function QuickHireWizard({
  brandName,
  hasActiveFacts,
  hireAction,
}: {
  brandName: string;
  hasActiveFacts: boolean;
  hireAction: (formData: FormData) => void | Promise<void>;
}) {
  const [jobMode, setJobMode] = useState<"INSTANT" | "INBOUND" | "BULK">("INSTANT");
  const [language, setLanguage] = useState<"te-IN" | "hi-IN" | "en-IN">("te-IN");
  const [languageMode, setLanguageMode] = useState<"AUTO" | "STRICT">("AUTO");
  const [gender, setGender] = useState<"female" | "male">("female");
  const [employeeName, setEmployeeName] = useState("Kavya");
  const [roleTitle, setRoleTitle] = useState("Admissions & Lead Advisor");
  const [promptSummary, setPromptSummary] = useState<string>(JOB_MODES[0].defaultPrompt);
  const [services, setServices] = useState<ServiceInput[]>([
    { name: "", priceInr: "" },
  ]);

  const selectJob = (mode: (typeof JOB_MODES)[number]) => {
    setJobMode(mode.key);
    setRoleTitle(mode.defaultRole);
    setEmployeeName(mode.defaultPersona);
    setGender(mode.key === "BULK" ? "male" : "female");
    setPromptSummary(mode.defaultPrompt);
  };

  const serializedItems = JSON.stringify(
    services
      .filter((s) => s.name.trim() && s.priceInr.trim() !== "")
      .map((s) => ({
        name: s.name.trim(),
        price_inr: Math.max(0, Math.round(Number(s.priceInr) || 0)),
      })),
  );

  return (
    <form action={hireAction} style={{ display: "grid", gap: 18 }}>
      <input type="hidden" name="job_mode" value={jobMode} />
      <input type="hidden" name="gender" value={gender} />
      <input type="hidden" name="items_json" value={serializedItems} />

      <section className="card" style={{ marginBottom: 0, display: "grid", gap: 12 }}>
        <div>
          <strong style={{ fontSize: 15 }}>1. Pick One Job for This AI Employee</strong>
          <div className="muted" style={{ fontSize: 13 }}>
            One employee handles one focused job clearly. You can hire more anytime.
          </div>
        </div>
        <div className="template-grid">
          {JOB_MODES.map((m) => (
            <button
              key={m.key}
              type="button"
              className="template-card"
              aria-pressed={jobMode === m.key}
              style={{ textAlign: "left", cursor: "pointer" }}
              onClick={() => selectJob(m)}
            >
              <strong style={{ fontSize: 14 }}>{m.title}</strong>
              <p className="muted" style={{ margin: "4px 0 0", fontSize: 12 }}>
                {m.desc}
              </p>
            </button>
          ))}
        </div>
      </section>

      <section className="card" style={{ marginBottom: 0, display: "grid", gap: 12 }}>
        <strong style={{ fontSize: 15 }}>2. Name, Language &amp; Voice</strong>
        <div className="form-grid">
          <label className="field">
            <span>Employee Name (spoken on call)</span>
            <input
              name="employee_name"
              value={employeeName}
              onChange={(e) => setEmployeeName(e.target.value)}
              required
            />
          </label>
          <label className="field">
            <span>Job Title</span>
            <input
              name="role_title"
              value={roleTitle}
              onChange={(e) => setRoleTitle(e.target.value)}
              required
            />
          </label>
          <label className="field">
            <span>Primary Language</span>
            <select
              name="primary_language"
              value={language}
              onChange={(e) => setLanguage(e.target.value as "te-IN" | "hi-IN" | "en-IN")}
            >
              <option value="te-IN">Telugu (తెలుగు — te-IN)</option>
              <option value="hi-IN">Hindi (हिन्दी — hi-IN)</option>
              <option value="en-IN">Indian English (en-IN)</option>
            </select>
          </label>
          <label className="field">
            <span>Language Behaviour</span>
            <select
              name="language_mode"
              value={languageMode}
              onChange={(e) => setLanguageMode(e.target.value as "AUTO" | "STRICT")}
            >
              <option value="AUTO">Multilingual Auto-Detect &amp; Switch (Telugu / Hindi / English)</option>
              <option value="STRICT">Single-Language Lock (Speak Only {language})</option>
            </select>
          </label>
          <div className="field">
            <span>Voice Style</span>
            <div className="row" style={{ gap: 8 }}>
              <button
                type="button"
                className={gender === "female" ? "btn btn-primary" : "btn"}
                onClick={() => setGender("female")}
              >
                Female
              </button>
              <button
                type="button"
                className={gender === "male" ? "btn btn-primary" : "btn"}
                onClick={() => setGender("male")}
              >
                Male
              </button>
            </div>
          </div>
        </div>
      </section>

      <section className="card" style={{ marginBottom: 0, display: "grid", gap: 12 }}>
        <div>
          <strong style={{ fontSize: 15 }}>3. What Should {employeeName || "Your Employee"} Say &amp; Quote?</strong>
          <div className="muted" style={{ fontSize: 13 }}>
            {brandName} callers only hear prices you list here — if asked something unlisted, the question goes to your
            Needs You inbox.
          </div>
        </div>

        <VoiceTextarea
          label={`Describe what ${employeeName || "this employee"} should handle (${language})`}
          name="prompt_summary"
          rows={3}
          value={promptSummary}
          defaultLang={language}
          onValueChange={setPromptSummary}
        />

        <div style={{ display: "grid", gap: 8 }}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <strong style={{ fontSize: 13 }}>Key Services &amp; Prices (INR)</strong>
            <button
              type="button"
              className="btn"
              onClick={() => setServices((prev) => [...prev, { name: "", priceInr: "500" }])}
            >
              + Add Item
            </button>
          </div>
          {services.map((svc, idx) => (
            <div
              key={idx}
              style={{
                display: "grid",
                gridTemplateColumns: "minmax(180px, 2fr) minmax(100px, 1fr) auto",
                gap: 8,
                alignItems: "end",
              }}
            >
              <label className="field">
                <span>Service / Plan</span>
                <input
                  value={svc.name}
                  placeholder="Consultation / Course Fee"
                  onChange={(e) => {
                    const val = e.target.value;
                    setServices((prev) => prev.map((it, i) => (i === idx ? { ...it, name: val } : it)));
                  }}
                />
              </label>
              <label className="field">
                <span>Price (₹)</span>
                <input
                  type="number"
                  min={0}
                  value={svc.priceInr}
                  onChange={(e) => {
                    const val = e.target.value;
                    setServices((prev) => prev.map((it, i) => (i === idx ? { ...it, priceInr: val } : it)));
                  }}
                />
              </label>
              <button
                type="button"
                className="btn"
                disabled={services.length <= 1}
                onClick={() => setServices((prev) => prev.filter((_, i) => i !== idx))}
              >
                Remove
              </button>
            </div>
          ))}
        </div>

        <div className="form-grid">
          <label className="field">
            <span>City (optional)</span>
            <input name="city" placeholder="e.g. Hyderabad" />
          </label>
          <label className="field">
            <span>Website URL (optional, auto-imports services)</span>
            <input type="url" name="website_url" placeholder="https://yourbusiness.in" />
          </label>
        </div>

        {hasActiveFacts ? (
          <label className="row" style={{ fontSize: 13 }}>
            <input type="checkbox" name="update_facts" />
            <span>Also update my saved business catalog with the items above</span>
          </label>
        ) : (
          <input type="hidden" name="update_facts" value="on" />
        )}
      </section>

      <div className="row">
        <button className="btn btn-primary" type="submit">
          Create AI Employee &amp; Test Now →
        </button>
      </div>
    </form>
  );
}
