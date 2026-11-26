"use client";

import { useEffect, useRef, useState } from "react";

import { VoiceTextarea } from "@/components/mic-input";
import type { CustomerAgent, SessionProfile, VoiceCatalogResponse } from "@/lib/customer-api";
import { humanizeStatus, statusTone } from "@/lib/format";

const ROLE_CARDS = [
  {
    key: "OUTBOUND_SALES",
    title: "Outbound Sales / Bulk Caller",
    description: "Calls uploaded phone lists, pitches verified offerings, and books appointments.",
    badge: "Bulk Calling",
    defaultName: "Outbound Sales Specialist",
    defaultPersona: "Sunny",
    defaultLang: "en-IN" as const,
    defaultGender: "male" as const,
    defaultInstructions:
      "Call prospect lists politely, introduce our business clearly, answer price and policy questions strictly from verified facts, and book a demo or visit slot.",
  },
  {
    key: "INBOUND_RECEPTIONIST",
    title: "24/7 Inbound Receptionist",
    description: "Answers incoming calls warmly, quotes verified prices/timings, and captures bookings.",
    badge: "Inbound",
    defaultName: "24/7 Inbound Receptionist",
    defaultPersona: "Divya",
    defaultLang: "te-IN" as const,
    defaultGender: "female" as const,
    defaultInstructions:
      "Greet incoming callers warmly, answer timings, pricing, address, and policy questions from verified facts, and capture booking or callback details.",
  },
  {
    key: "SPEED_TO_LEAD",
    title: "Speed-to-Lead (<30s)",
    description: "Instantly dials new website, WhatsApp, or ad enquiries within seconds.",
    badge: "Fast Reply",
    defaultName: "Instant Speed-to-Lead Caller",
    defaultPersona: "Ananya",
    defaultLang: "en-IN" as const,
    defaultGender: "female" as const,
    defaultInstructions:
      "Call new enquiries within seconds, confirm what they asked for, share verified business facts, and lock in a visit or demo slot.",
  },
  {
    key: "FOLLOW_UP",
    title: "Follow-Up Specialist",
    description: "Reaches back out to pending enquiries, clarifies details, and closes next steps.",
    badge: "Conversion",
    defaultName: "Follow-Up Specialist",
    defaultPersona: "Vikram",
    defaultLang: "hi-IN" as const,
    defaultGender: "male" as const,
    defaultInstructions:
      "Follow up warmly with leads who previously enquired, answer pending questions strictly from verified facts, and confirm their preferred next step.",
  },
  {
    key: "APPOINTMENT_REMINDER",
    title: "Appointment Reminder",
    description: "Confirms upcoming visits and helps customers reschedule slots smoothly.",
    badge: "Retention",
    defaultName: "Appointment Reminder Desk",
    defaultPersona: "Meera",
    defaultLang: "en-IN" as const,
    defaultGender: "female" as const,
    defaultInstructions:
      "Confirm upcoming appointments cleanly, share address and timings if asked, and help reschedule when needed.",
  },
  {
    key: "FEEDBACK_RECOVERY",
    title: "Feedback & Recovery",
    description: "Checks in after service/visits to collect customer feedback.",
    badge: "Care",
    defaultName: "Customer Feedback Caller",
    defaultPersona: "Rohan",
    defaultLang: "hi-IN" as const,
    defaultGender: "male" as const,
    defaultInstructions:
      "Thank recent customers, ask how their experience went, capture feedback cleanly, and schedule a follow-up if needed.",
  },
] as const;

const VERTICAL_OPTIONS = [
  { key: "GENERAL", label: "General Business" },
  { key: "REAL_ESTATE", label: "Real Estate" },
  { key: "CLINICS_HOSPITALS", label: "Clinics & Hospitals" },
  { key: "EDTECH_COACHING", label: "EdTech & Coaching" },
  { key: "AUTOMOTIVE_DEALERSHIPS", label: "Automotive Dealerships" },
  { key: "SALONS_LOCAL_SERVICES", label: "Salons & Local Services" },
  { key: "B2B_SAAS_AGENCIES", label: "B2B SaaS & Agencies" },
] as const;

function defaultScript(
  brandName: string,
  persona: string,
  lang: "te-IN" | "hi-IN" | "en-IN",
  gender: "male" | "female",
): string {
  const name = persona.trim() || "Sunny";
  if (lang === "te-IN") {
    return `నమస్కారం అండి! నేను ${brandName} నుంచి ${name} మాట్లాడుతున్నాను. మా సేవలు మరియు అపాయింట్‌మెంట్ వివరాల కోసం ఎలా సహాయం చేయగలను?`;
  }
  if (lang === "hi-IN") {
    const verb = gender === "male" ? "बोल रहा हूँ" : "बोल रही हूँ";
    const prep = gender === "male" ? "का" : "की";
    return `नमस्ते! मैं ${name} ${verb}, ${brandName} ${prep} AI assistant. हमारी सेवाओं और अपॉइंटमेंट की जानकारी के लिए बताइए, मैं आपकी क्या मदद कर सकता हूँ?`;
  }
  return `Hello! This is ${name} calling from ${brandName}. How can I help you with our services, pricing, or booking a slot today?`;
}

export function AgentStudio({
  brandName,
  plan,
  catalog,
  agents,
  saveAgentAction,
  toggleAgentAction,
  deleteAgentAction,
}: {
  brandName: string;
  plan: SessionProfile["plan"];
  catalog: VoiceCatalogResponse;
  agents: CustomerAgent[];
  saveAgentAction: (formData: FormData) => void | Promise<void>;
  toggleAgentAction: (formData: FormData) => void | Promise<void>;
  deleteAgentAction: (formData: FormData) => void | Promise<void>;
}) {
  const formRef = useRef<HTMLDivElement>(null);
  const maleDefaults = catalog.presets.male.voices;
  const femaleDefaults = catalog.presets.female.voices;

  const [editingId, setEditingId] = useState<string>("");
  const [name, setName] = useState("Outbound Sales Specialist");
  const [personaName, setPersonaName] = useState("Sunny");
  const [role, setRole] = useState("OUTBOUND_SALES");
  const [vertical, setVertical] = useState("GENERAL");
  const [primaryLang, setPrimaryLang] = useState<"te-IN" | "hi-IN" | "en-IN">("en-IN");
  const [gender, setGender] = useState<"male" | "female">("male");
  const [voices, setVoices] = useState<Record<string, string>>(() => ({
    "te-IN": maleDefaults["te-IN"] ?? "tarun_te_narration",
    "hi-IN": maleDefaults["hi-IN"] ?? "aditya_hi_sales",
    "en-IN": maleDefaults["en-IN"] ?? "dev_en_conversational",
  }));
  const [instructions, setInstructions] = useState(
    "Introduce our business warmly, answer price and policy questions strictly from verified facts, and confirm a booking or callback.",
  );

  const [scriptText, setScriptText] = useState(() => defaultScript(brandName, "Sunny", "en-IN", "male"));
  const [scriptDirty, setScriptDirty] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [audioMeta, setAudioMeta] = useState<string | null>(null);
  const urlsRef = useRef<string[]>([]);

  useEffect(() => {
    const created = urlsRef.current;
    return () => {
      for (const u of created) URL.revokeObjectURL(u);
    };
  }, []);

  const syncScriptIfClean = (
    nextPersona: string,
    nextLang: "te-IN" | "hi-IN" | "en-IN",
    nextGender: "male" | "female",
  ) => {
    if (!scriptDirty) {
      setScriptText(defaultScript(brandName, nextPersona, nextLang, nextGender));
    }
  };

  const applyGenderPreset = (nextGender: "male" | "female") => {
    setGender(nextGender);
    const presetVoices = nextGender === "male" ? maleDefaults : femaleDefaults;
    setVoices({ ...presetVoices });
    syncScriptIfClean(personaName, primaryLang, nextGender);
  };

  const applyRoleTemplate = (card: (typeof ROLE_CARDS)[number]) => {
    setEditingId("");
    setName(card.defaultName);
    setPersonaName(card.defaultPersona);
    setRole(card.key);
    setPrimaryLang(card.defaultLang);
    setGender(card.defaultGender);
    const presetVoices = card.defaultGender === "male" ? maleDefaults : femaleDefaults;
    setVoices({ ...presetVoices });
    setInstructions(card.defaultInstructions);
    setScriptDirty(false);
    setScriptText(defaultScript(brandName, card.defaultPersona, card.defaultLang, card.defaultGender));
    setAudioUrl(null);
    setPreviewError(null);
    formRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const startEditAgent = (agent: CustomerAgent) => {
    const lang = (
      agent.primary_language === "te-IN" || agent.primary_language === "hi-IN"
        ? agent.primary_language
        : "en-IN"
    ) as "te-IN" | "hi-IN" | "en-IN";
    const savedGender: "male" | "female" =
      agent.voice_config?.gender === "male" || agent.voice_config?.gender === "female"
        ? agent.voice_config.gender
        : "female";
    const basePreset = savedGender === "male" ? maleDefaults : femaleDefaults;
    const savedVoices = {
      "te-IN": agent.voice_config?.voices?.["te-IN"] || basePreset["te-IN"] || "kavitha_te_conversation",
      "hi-IN": agent.voice_config?.voices?.["hi-IN"] || basePreset["hi-IN"] || "simran_hi_conversation",
      "en-IN": agent.voice_config?.voices?.["en-IN"] || basePreset["en-IN"] || "simran_en_conversation",
    };

    setEditingId(agent.agent_id);
    setName(agent.name);
    setPersonaName(agent.persona_name);
    setRole(agent.role);
    setVertical(agent.vertical);
    setPrimaryLang(lang);
    setGender(savedGender);
    setVoices(savedVoices);
    setInstructions(agent.system_instructions ?? "");
    setScriptDirty(false);
    setScriptText(defaultScript(brandName, agent.persona_name, lang, savedGender));
    setAudioUrl(null);
    setPreviewError(null);
    formRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const resetForm = () => {
    setEditingId("");
    setName("Outbound Sales Specialist");
    setPersonaName("Sunny");
    setRole("OUTBOUND_SALES");
    setVertical("GENERAL");
    setPrimaryLang("en-IN");
    applyGenderPreset("male");
    setInstructions(
      "Introduce our business warmly, answer price and policy questions strictly from verified facts, and confirm a booking or callback.",
    );
    setScriptDirty(false);
    setScriptText(defaultScript(brandName, "Sunny", "en-IN", "male"));
  };

  const handleVoiceChange = (langKey: "te-IN" | "hi-IN" | "en-IN", voiceId: string) => {
    setVoices((prev) => ({ ...prev, [langKey]: voiceId }));
    const entry = (catalog.voices[langKey] ?? []).find((v) => v.id === voiceId);
    if (entry) {
      setGender(entry.gender);
      syncScriptIfClean(personaName, primaryLang, entry.gender);
    }
  };

  const runPreview = async () => {
    if (!scriptText.trim()) return;
    const speaker = voices[primaryLang];
    setPreviewing(true);
    setPreviewError(null);
    setAudioMeta(null);
    try {
      const response = await fetch("/api/voice/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: scriptText.trim(),
          language: primaryLang,
          speaker,
        }),
      });
      if (!response.ok) {
        const body = (await response.json().catch(() => null)) as { error?: string } | null;
        throw new Error(body?.error ?? `HTTP ${response.status}`);
      }
      const blob = await response.blob();
      const nextUrl = URL.createObjectURL(blob);
      urlsRef.current.push(nextUrl);
      setAudioUrl(nextUrl);
      const secs = response.headers.get("x-audio-seconds");
      const ttfb = response.headers.get("x-first-audio-ms");
      setAudioMeta(
        `Speaker: ${speaker}${secs ? ` • Length: ${secs}s` : ""}${ttfb ? ` • First audio: ${ttfb} ms` : ""}`,
      );
    } catch (err) {
      setPreviewError(err instanceof Error ? err.message : "Could not generate voice preview.");
    } finally {
      setPreviewing(false);
    }
  };

  const vp = plan.voice_profile;
  const voiceConfigPayload = JSON.stringify({ gender, voices });

  const voiceLabel = (langKey: string, voiceId?: string): string => {
    if (!voiceId) return "Plan default";
    const match = (catalog.voices[langKey] ?? []).find((v) => v.id === voiceId);
    return match ? `${match.name} (${match.gender})` : voiceId;
  };

  return (
    <div style={{ display: "grid", gap: 20 }}>
      <section className="card" style={{ marginBottom: 0 }}>
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>Quick Role Templates</h2>
          <span className="muted" style={{ fontSize: 12 }}>
            Click any role to load its script &amp; matching voice into the studio below
          </span>
        </div>
        <div className="kpi-grid">
          {ROLE_CARDS.map((card) => (
            <div key={card.key} className="card" style={{ marginBottom: 0 }}>
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
                <strong style={{ fontSize: 14 }}>{card.title}</strong>
                <span className="badge">{card.badge}</span>
              </div>
              <p className="muted" style={{ fontSize: 13, margin: "0 0 10px" }}>
                {card.description}
              </p>
              <button
                type="button"
                className={role === card.key && !editingId ? "btn btn-primary" : "btn"}
                onClick={() => applyRoleTemplate(card)}
              >
                Use {card.title}
              </button>
            </div>
          ))}
        </div>
      </section>

      <section className="card" ref={formRef} style={{ marginBottom: 0 }}>
        <div
          className="row"
          style={{ justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}
        >
          <div>
            <h2 style={{ margin: 0, fontSize: 16 }}>
              {editingId ? `Edit Agent & Voice: ${name}` : "Create AI Agent & Choose Voice"}
            </h2>
            <p className="muted" style={{ margin: "4px 0 0", fontSize: 13 }}>
              Plan: <strong>{plan.display_name}</strong> • Model:{" "}
              <span className="mono">{vp?.llm_model ?? "gemini-3.5-flash"}</span> • Speed:{" "}
              <span className="mono">{(vp?.pace ?? 1.0).toFixed(2)}x</span> • Tone:{" "}
              <span className="mono">{vp?.emotion ?? "WARM_FRIENDLY"}</span>
            </p>
          </div>
          {editingId ? (
            <button type="button" className="btn" onClick={resetForm}>
              Cancel Edit
            </button>
          ) : null}
        </div>

        <form action={saveAgentAction} style={{ display: "grid", gap: 16 }}>
          <input type="hidden" name="agent_id" value={editingId} />
          <input type="hidden" name="voice_config_json" value={voiceConfigPayload} />

          <div className="form-grid">
            <label className="field">
              <span>Agent Name</span>
              <input
                name="name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Outbound Sales Executive"
                required
              />
            </label>
            <label className="field">
              <span>Voice Persona Name</span>
              <input
                name="persona_name"
                value={personaName}
                onChange={(e) => {
                  const val = e.target.value;
                  setPersonaName(val);
                  syncScriptIfClean(val, primaryLang, gender);
                }}
                placeholder="Sunny"
                required
              />
            </label>
            <label className="field">
              <span>Role</span>
              <select name="role" value={role} onChange={(e) => setRole(e.target.value)}>
                <option value="OUTBOUND_SALES">Outbound Sales / Bulk Caller</option>
                <option value="INBOUND_RECEPTIONIST">Inbound Receptionist</option>
                <option value="SPEED_TO_LEAD">Speed to Lead (&lt;30s)</option>
                <option value="FOLLOW_UP">Follow Up</option>
                <option value="APPOINTMENT_REMINDER">Appointment Reminder</option>
                <option value="FEEDBACK_RECOVERY">Feedback Recovery</option>
                <option value="CUSTOM">Custom</option>
              </select>
            </label>
            <label className="field">
              <span>Primary Language</span>
              <select
                name="primary_language"
                value={primaryLang}
                onChange={(e) => {
                  const nextLang = e.target.value as "te-IN" | "hi-IN" | "en-IN";
                  setPrimaryLang(nextLang);
                  syncScriptIfClean(personaName, nextLang, gender);
                }}
              >
                <option value="en-IN">Indian English (en-IN)</option>
                <option value="hi-IN">Hindi (hi-IN)</option>
                <option value="te-IN">Telugu (te-IN)</option>
              </select>
            </label>
            <label className="field">
              <span>Industry Vertical</span>
              <select name="vertical" value={vertical} onChange={(e) => setVertical(e.target.value)}>
                {VERTICAL_OPTIONS.map((v) => (
                  <option key={v.key} value={v.key}>
                    {v.label}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div
            className="card"
            style={{
              marginBottom: 0,
              background: "var(--surface-alt, #f8fafc)",
              display: "grid",
              gap: 12,
            }}
          >
            <div
              className="row"
              style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}
            >
              <div>
                <strong style={{ fontSize: 14 }}>Agent Voice Selection (Sarvam Bulbul v4)</strong>
                <div className="muted" style={{ fontSize: 12 }}>
                  Pick Male or Female, choose per-language speakers, and test right here before saving.
                </div>
              </div>
              <div className="row" style={{ gap: 6 }}>
                <button
                  type="button"
                  className={gender === "male" ? "btn btn-primary" : "btn"}
                  onClick={() => applyGenderPreset("male")}
                >
                  Male Voices
                </button>
                <button
                  type="button"
                  className={gender === "female" ? "btn btn-primary" : "btn"}
                  onClick={() => applyGenderPreset("female")}
                >
                  Female Voices
                </button>
              </div>
            </div>

            <div className="form-grid">
              <label className="field">
                <span>English (en-IN) Voice</span>
                <select
                  value={voices["en-IN"] ?? ""}
                  onChange={(e) => handleVoiceChange("en-IN", e.target.value)}
                >
                  {(catalog.voices["en-IN"] ?? []).map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.name} — {v.gender === "male" ? "Male" : "Female"} ({v.style})
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Hindi (hi-IN) Voice</span>
                <select
                  value={voices["hi-IN"] ?? ""}
                  onChange={(e) => handleVoiceChange("hi-IN", e.target.value)}
                >
                  {(catalog.voices["hi-IN"] ?? []).map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.name} — {v.gender === "male" ? "Male" : "Female"} ({v.style})
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Telugu (te-IN) Voice</span>
                <select
                  value={voices["te-IN"] ?? ""}
                  onChange={(e) => handleVoiceChange("te-IN", e.target.value)}
                >
                  {(catalog.voices["te-IN"] ?? []).map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.name} — {v.gender === "male" ? "Male" : "Female"} ({v.style})
                    </option>
                  ))}
                </select>
              </label>
            </div>

            <VoiceTextarea
              label={`Test Sample Script in ${primaryLang} (Voice: ${voiceLabel(primaryLang, voices[primaryLang])})`}
              name="preview_script"
              rows={2}
              value={scriptText}
              onValueChange={(next) => {
                setScriptDirty(true);
                setScriptText(next);
              }}
              defaultLang={primaryLang}
            />

            <div className="row" style={{ gap: 10, alignItems: "center", flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn"
                onClick={runPreview}
                disabled={previewing || !scriptText.trim()}
              >
                {previewing ? "Generating Voice..." : "▶ Listen to Selected Voice"}
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setScriptDirty(false);
                  setScriptText(defaultScript(brandName, personaName, primaryLang, gender));
                }}
              >
                Reset Sample Line
              </button>
              {audioMeta ? (
                <span className="mono muted" style={{ fontSize: 12 }}>
                  {audioMeta}
                </span>
              ) : null}
            </div>

            {previewError ? (
              <p className="notice" role="alert" style={{ margin: 0 }}>
                {previewError}
              </p>
            ) : null}

            {audioUrl ? <audio controls autoPlay src={audioUrl} style={{ width: "100%" }} /> : null}
          </div>

          <VoiceTextarea
            label="Agent Role Instructions & Spoken Style"
            name="system_instructions"
            rows={3}
            value={instructions}
            onValueChange={setInstructions}
            placeholder="Explain how this agent should greet callers, pitch offerings, and confirm appointments."
            hint="Use Speak (Mic) to dictate your pitch or rules directly."
          />

          <div className="row" style={{ gap: 10 }}>
            <button className="btn btn-primary" type="submit">
              {editingId ? "Save Agent Changes" : "Save & Publish Agent"}
            </button>
          </div>
        </form>
      </section>

      {agents.length > 0 ? (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Agent</th>
                <th>Role &amp; Vertical</th>
                <th>Persona &amp; Language</th>
                <th>Assigned Voice</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {agents.map((agent) => {
                const vcGender = agent.voice_config?.gender;
                const vcPrimaryVoice = agent.voice_config?.voices?.[agent.primary_language];
                return (
                  <tr key={agent.agent_id}>
                    <td>
                      <strong>{agent.name}</strong>
                      <div className="muted" style={{ fontSize: 12 }}>
                        {agent.system_instructions.slice(0, 90)}
                      </div>
                    </td>
                    <td>
                      <div>{agent.role}</div>
                      <div className="muted" style={{ fontSize: 12 }}>
                        {agent.vertical}
                      </div>
                    </td>
                    <td>
                      <div>{agent.persona_name}</div>
                      <div className="mono muted" style={{ fontSize: 12 }}>
                        {agent.primary_language}
                      </div>
                    </td>
                    <td>
                      <div>
                        <span className="badge">
                          {vcGender === "male" ? "Male" : vcGender === "female" ? "Female" : "Default"}
                        </span>
                      </div>
                      <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
                        {voiceLabel(agent.primary_language, vcPrimaryVoice)}
                      </div>
                    </td>
                    <td>
                      <span className="badge" data-tone={statusTone(agent.is_active ? "ACTIVE" : "PAUSED")}>
                        {humanizeStatus(agent.is_active ? "ACTIVE" : "PAUSED")}
                      </span>
                    </td>
                    <td>
                      <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                        <button type="button" className="btn" onClick={() => startEditAgent(agent)}>
                          Edit
                        </button>
                        <form action={toggleAgentAction}>
                          <input type="hidden" name="agent_id" value={agent.agent_id} />
                          <input
                            type="hidden"
                            name="next_active"
                            value={agent.is_active ? "false" : "true"}
                          />
                          <button className="btn" type="submit">
                            {agent.is_active ? "Pause" : "Activate"}
                          </button>
                        </form>
                        <form
                          action={deleteAgentAction}
                          onSubmit={(e) => {
                            if (!window.confirm(`Delete agent "${agent.name}"?`)) {
                              e.preventDefault();
                            }
                          }}
                        >
                          <input type="hidden" name="agent_id" value={agent.agent_id} />
                          <button className="btn" type="submit">
                            Delete
                          </button>
                        </form>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}
