"use client";

import {
  ArrowRight,
  type Icon,
  Lightning,
  Megaphone,
  PhoneIncoming,
  Plus,
  Trash,
} from "@phosphor-icons/react";
import { useState } from "react";
import { useFormStatus } from "react-dom";

import { VoiceTextarea } from "@/components/mic-input";

interface ServiceInput {
  name: string;
  priceInr: string;
}

type JobKey = "INSTANT" | "INBOUND" | "BULK";
type LanguageCode = "te-IN" | "hi-IN" | "en-IN";

interface JobMode {
  key: JobKey;
  title: string;
  desc: string;
  icon: Icon;
  defaultRole: string;
  defaultPersona: string;
  defaultPrompt: string;
}

const JOB_MODES: readonly [JobMode, ...JobMode[]] = [
  {
    key: "INSTANT",
    title: "Instant lead caller",
    desc: "Calls new website, ad or CRM leads within seconds, while they still remember you.",
    icon: Lightning,
    defaultRole: "Admissions & Lead Advisor",
    defaultPersona: "Kavya",
    defaultPrompt:
      "Call new enquiries warmly within seconds, share exact verified prices and timings, answer questions honestly, and book a callback or visit slot.",
  },
  {
    key: "INBOUND",
    title: "24/7 receptionist",
    desc: "Answers your business calls, quotes verified prices and books appointments.",
    icon: PhoneIncoming,
    defaultRole: "24/7 Front Desk Receptionist",
    defaultPersona: "Divya",
    defaultPrompt:
      "Greet callers politely, answer pricing, address, and opening-hours questions strictly from verified facts, and help book an appointment.",
  },
  {
    key: "BULK",
    title: "Campaign caller",
    desc: "Works through an uploaded list during calling hours, with retries.",
    icon: Megaphone,
    defaultRole: "Outbound Follow-up Specialist",
    defaultPersona: "Arjun",
    defaultPrompt:
      "Reach out to our contact list politely, explain our services and verified pricing clearly, and confirm if they want a demo or callback.",
  },
];

interface LanguageOption {
  code: LanguageCode;
  native: string;
  name: string;
}

const LANGUAGES: readonly [LanguageOption, ...LanguageOption[]] = [
  { code: "te-IN", native: "తెలుగు", name: "Telugu" },
  { code: "hi-IN", native: "हिन्दी", name: "Hindi" },
  { code: "en-IN", native: "English", name: "Indian English" },
];

function SubmitButton({ name }: { name: string }) {
  const { pending } = useFormStatus();
  return (
    <button className="btn btn-primary btn-lg btn-block" type="submit" disabled={pending} aria-busy={pending}>
      {pending ? "Hiring and preparing the test..." : `Hire ${name || "employee"} and test`}
      {pending ? null : <ArrowRight size={16} aria-hidden />}
    </button>
  );
}

export function QuickHireWizard({
  brandName,
  hasActiveFacts,
  hireAction,
}: {
  brandName: string;
  hasActiveFacts: boolean;
  hireAction: (formData: FormData) => void | Promise<void>;
}) {
  const [jobMode, setJobMode] = useState<JobKey>("INSTANT");
  const [language, setLanguage] = useState<LanguageCode>("te-IN");
  const [languageMode, setLanguageMode] = useState<"AUTO" | "STRICT">("AUTO");
  const [gender, setGender] = useState<"female" | "male">("female");
  const [employeeName, setEmployeeName] = useState("Kavya");
  const [roleTitle, setRoleTitle] = useState("Admissions & Lead Advisor");
  const [promptSummary, setPromptSummary] = useState<string>(JOB_MODES[0].defaultPrompt);
  const [services, setServices] = useState<ServiceInput[]>([{ name: "", priceInr: "" }]);
  const [websiteUrl, setWebsiteUrl] = useState("");

  const selectJob = (mode: (typeof JOB_MODES)[number]) => {
    setJobMode(mode.key);
    setRoleTitle(mode.defaultRole);
    setEmployeeName(mode.defaultPersona);
    setGender(mode.key === "BULK" ? "male" : "female");
    setPromptSummary(mode.defaultPrompt);
  };

  const listed = services.filter((s) => s.name.trim() && s.priceInr.trim() !== "");
  const serializedItems = JSON.stringify(
    listed.map((s) => ({
      name: s.name.trim(),
      price_inr: Math.max(0, Math.round(Number(s.priceInr) || 0)),
    })),
  );
  const job = JOB_MODES.find((m) => m.key === jobMode) ?? JOB_MODES[0];
  const lang = LANGUAGES.find((l) => l.code === language) ?? LANGUAGES[0];
  const displayName = employeeName.trim() || "Your employee";

  return (
    <form action={hireAction} className="grid-main-aside" style={{ gridTemplateColumns: "minmax(0, 1.7fr) minmax(280px, 1fr)" }}>
      <input type="hidden" name="job_mode" value={jobMode} />
      <input type="hidden" name="gender" value={gender} />
      <input type="hidden" name="items_json" value={serializedItems} />
      <input type="hidden" name="primary_language" value={language} />
      <input type="hidden" name="language_mode" value={languageMode} />

      <div className="stack-lg">
        <section className="panel" aria-labelledby="hire-job">
          <div className="panel-head">
            <div>
              <h2 className="panel-title" id="hire-job">
                <span className="step-index">1</span> Choose the job
              </h2>
              <p className="panel-sub">One employee does one job well. You can hire more at any time.</p>
            </div>
          </div>
          <div className="panel-body">
            <div className="choice-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))" }}>
              {JOB_MODES.map((m) => {
                const JobIcon = m.icon;
                return (
                  <button
                    key={m.key}
                    type="button"
                    className="template-card"
                    aria-pressed={jobMode === m.key}
                    onClick={() => selectJob(m)}
                  >
                    <span className="glyph" data-tone={jobMode === m.key ? "accent" : undefined} style={{ marginBottom: 8 }}>
                      <JobIcon size={16} weight={jobMode === m.key ? "fill" : "regular"} aria-hidden />
                    </span>
                    <strong style={{ fontSize: 14 }}>{m.title}</strong>
                    <span className="muted" style={{ fontSize: 12.5 }}>
                      {m.desc}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        </section>

        <section className="panel" aria-labelledby="hire-identity">
          <div className="panel-head">
            <div>
              <h2 className="panel-title" id="hire-identity">
                <span className="step-index">2</span> Name, language and voice
              </h2>
              <p className="panel-sub">Callers hear this name. Pick the language most of your customers speak.</p>
            </div>
          </div>
          <div className="panel-body stack">
            <div className="form-grid">
              <label className="field">
                <span>Name callers will hear</span>
                <input
                  name="employee_name"
                  value={employeeName}
                  onChange={(e) => setEmployeeName(e.target.value)}
                  required
                  maxLength={60}
                />
              </label>
              <label className="field">
                <span>Job title</span>
                <input name="role_title" value={roleTitle} onChange={(e) => setRoleTitle(e.target.value)} required />
              </label>
            </div>

            <fieldset className="stack-sm">
              <legend style={{ fontSize: 13, fontWeight: 500, marginBottom: 8 }}>Main language</legend>
              <div className="choice-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))" }}>
                {LANGUAGES.map((l) => (
                  <label key={l.code} className="choice">
                    <input
                      type="radio"
                      name="primary_language_choice"
                      value={l.code}
                      checked={language === l.code}
                      onChange={() => setLanguage(l.code)}
                    />
                    <strong style={{ fontSize: 16 }} lang={l.code}>
                      {l.native}
                    </strong>
                    <span className="muted" style={{ fontSize: 12.5 }}>
                      {l.name}
                    </span>
                  </label>
                ))}
              </div>
            </fieldset>

            <div className="form-grid">
              <div className="field">
                <span id="lang-mode-label">If a caller speaks another language</span>
                <div className="segmented" role="group" aria-labelledby="lang-mode-label">
                  <button type="button" aria-pressed={languageMode === "AUTO"} onClick={() => setLanguageMode("AUTO")}>
                    Switch to theirs
                  </button>
                  <button type="button" aria-pressed={languageMode === "STRICT"} onClick={() => setLanguageMode("STRICT")}>
                    Stay in {lang.name}
                  </button>
                </div>
              </div>
              <div className="field">
                <span id="voice-label">Voice</span>
                <div className="segmented" role="group" aria-labelledby="voice-label">
                  <button type="button" aria-pressed={gender === "female"} onClick={() => setGender("female")}>
                    Female
                  </button>
                  <button type="button" aria-pressed={gender === "male"} onClick={() => setGender("male")}>
                    Male
                  </button>
                </div>
              </div>
            </div>
          </div>
        </section>

        <section className="panel" aria-labelledby="hire-facts">
          <div className="panel-head">
            <div>
              <h2 className="panel-title" id="hire-facts">
                <span className="step-index">3</span> What {displayName} may say and quote
              </h2>
              <p className="panel-sub">
                {brandName} callers only hear prices you list. Anything unlisted goes to your Needs you inbox instead of
                being guessed.
              </p>
            </div>
          </div>
          <div className="panel-body stack">
            <VoiceTextarea
              label={`What should ${displayName} handle?`}
              name="prompt_summary"
              rows={3}
              value={promptSummary}
              defaultLang={language}
              onValueChange={setPromptSummary}
            />

            <div className="stack-sm">
              <div className="spread">
                <span style={{ fontSize: 13, fontWeight: 500 }}>Services and prices</span>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => setServices((prev) => [...prev, { name: "", priceInr: "" }])}
                >
                  <Plus size={14} aria-hidden /> Add a service
                </button>
              </div>
              <div className="inset stack-sm" style={{ padding: 10 }}>
                {services.map((svc, idx) => (
                  <div
                    key={idx}
                    style={{ display: "grid", gridTemplateColumns: "minmax(0, 2fr) minmax(110px, 1fr) auto", gap: 8 }}
                  >
                    <label className="field">
                      <span className="visually-hidden">Service {idx + 1}</span>
                      <input
                        value={svc.name}
                        placeholder={idx === 0 ? "e.g. Dental cleaning" : "Service or plan"}
                        onChange={(e) => {
                          const val = e.target.value;
                          setServices((prev) => prev.map((it, i) => (i === idx ? { ...it, name: val } : it)));
                        }}
                      />
                    </label>
                    <label className="field">
                      <span className="visually-hidden">Price in rupees for service {idx + 1}</span>
                      <input
                        type="number"
                        min={0}
                        inputMode="numeric"
                        placeholder="₹ price"
                        value={svc.priceInr}
                        onChange={(e) => {
                          const val = e.target.value;
                          setServices((prev) => prev.map((it, i) => (i === idx ? { ...it, priceInr: val } : it)));
                        }}
                      />
                    </label>
                    <button
                      type="button"
                      className="btn btn-ghost btn-icon"
                      aria-label={`Remove service ${idx + 1}`}
                      disabled={services.length <= 1}
                      onClick={() => setServices((prev) => prev.filter((_, i) => i !== idx))}
                    >
                      <Trash size={16} aria-hidden />
                    </button>
                  </div>
                ))}
              </div>
              <small className="muted" style={{ fontSize: 12 }}>
                Leave the price empty and the row is skipped. You can add timings, offers and policies later in
                Business knowledge.
              </small>
            </div>

            <div className="form-grid">
              <label className="field">
                <span>City</span>
                <input name="city" placeholder="e.g. Hyderabad" />
                <small>Optional</small>
              </label>
              <label className="field">
                <span>Website</span>
                <input
                  type="url"
                  name="website_url"
                  placeholder="https://yourbusiness.in"
                  value={websiteUrl}
                  onChange={(e) => setWebsiteUrl(e.target.value)}
                />
                <small>Optional. We read your services and prices from it.</small>
              </label>
            </div>

            {hasActiveFacts ? (
              <label className="check">
                <input type="checkbox" name="update_facts" />
                <span>Also add these services to my saved business knowledge</span>
              </label>
            ) : (
              <input type="hidden" name="update_facts" value="on" />
            )}
          </div>
        </section>
      </div>

      <aside style={{ position: "sticky", top: "calc(var(--topbar-h) + 16px)" }}>
        <div className="panel">
          <div className="panel-body stack">
            <div className="cluster" style={{ gap: 12, flexWrap: "nowrap" }}>
              <span className="avatar" data-size="lg" aria-hidden>
                {displayName.charAt(0).toUpperCase()}
              </span>
              <div style={{ minWidth: 0 }}>
                <div style={{ fontSize: 16, fontWeight: 600 }} className="truncate">
                  {displayName}
                </div>
                <div className="muted truncate" style={{ fontSize: 13 }}>
                  {roleTitle || job.title} at {brandName}
                </div>
              </div>
            </div>
            <dl className="kv" style={{ gridTemplateColumns: "max-content 1fr", gap: "8px 16px" }}>
              <dt>Job</dt>
              <dd>{job.title}</dd>
              <dt>Speaks</dt>
              <dd>
                {lang.name}
                {languageMode === "AUTO" ? ", switches when needed" : " only"}
              </dd>
              <dt>Voice</dt>
              <dd>{gender === "female" ? "Female" : "Male"}</dd>
              <dt>Prices listed</dt>
              <dd>
                {listed.length === 0 ? "None yet" : `${listed.length} ${listed.length === 1 ? "service" : "services"}`}
                {websiteUrl.trim() ? ", plus your website" : ""}
              </dd>
            </dl>
          </div>
          <div className="panel-foot" style={{ display: "grid", gap: 12, justifyContent: "stretch" }}>
            <ol className="muted" style={{ margin: 0, paddingLeft: 18, fontSize: 12.5, display: "grid", gap: 4 }}>
              <li>We create {displayName} with your prices as verified facts.</li>
              <li>You land on the test screen to hear {displayName} speak.</li>
              <li>Real customers are only called after you connect a number and verify your business.</li>
            </ol>
            <SubmitButton name={employeeName.trim()} />
          </div>
        </div>
      </aside>
    </form>
  );
}
