"use client";

import Link from "next/link";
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
      "ఎల్లప్పుడూ సహజమైన తెలుగులో (తెలుగు లిపిలో మాత్రమే) మాట్లాడండి. ధృవీకరించిన సేవల ధరలు, సమయాలు మరియు చిరునామా మాత్రమే చెప్పి appointment బుక్ చేయండి.",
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
      "हमेशा स्वाभाविक और विनम्र हिंदी (देवनागरी लिपि) में बात करें। पहले की गई पूछताछ पर फॉलो-अप करें और केवल verified जानकारी व दाम बताएं।",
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
      "हमेशा विनम्र हिंदी (देवनागरी लिपि) में बात करें। हाल की सेवा का अनुभव पूछें, feedback नोट करें और जरूरत पड़ने पर follow-up शेड्यूल करें।",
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

const DEFAULT_INSTRUCTIONS_BY_LANG: Record<"te-IN" | "hi-IN" | "en-IN", string> = {
  "en-IN":
    "Introduce our business warmly, answer price and policy questions strictly from verified facts, and confirm a booking or callback.",
  "hi-IN":
    "हमेशा स्वाभाविक और विनम्र हिंदी (देवनागरी लिपि) में बात करें। केवल verified सेवाओं के दाम, समय और नियम बताएं और appointment या callback बुक करने में मदद करें।",
  "te-IN":
    "ఎల్లప్పుడూ సహజమైన తెలుగులో (తెలుగు లిపిలో మాత్రమే) మాట్లాడండి. ధృవీకరించిన సేవల ధరలు, సమయాలు మరియు నియమాలు మాత్రమే చెప్పి appointment లేదా callback బుక్ చేయడంలో సహాయం చేయండి.",
};

const LANG_ORDER: Array<{ code: "te-IN" | "hi-IN" | "en-IN"; label: string }> = [
  { code: "en-IN", label: "English (en-IN) Voice" },
  { code: "hi-IN", label: "Hindi (hi-IN) Voice" },
  { code: "te-IN", label: "Telugu (te-IN) Voice" },
];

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
  const [languageMode, setLanguageMode] = useState<"STRICT" | "AUTO">("STRICT");
  const [gender, setGender] = useState<"male" | "female">("male");
  const [voices, setVoices] = useState<Record<string, string>>(() => ({
    "te-IN": maleDefaults["te-IN"] ?? "tarun_te_narration",
    "hi-IN": maleDefaults["hi-IN"] ?? "aditya_hi_sales",
    "en-IN": maleDefaults["en-IN"] ?? "dev_en_conversational",
  }));
  const [instructions, setInstructions] = useState(DEFAULT_INSTRUCTIONS_BY_LANG["en-IN"]);
  const [instructionsDirty, setInstructionsDirty] = useState(false);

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

  const handleLanguageChange = (nextLang: "te-IN" | "hi-IN" | "en-IN") => {
    setPrimaryLang(nextLang);
    // Lock strictly to selected language by default so Telugu/Hindi don't silently flip back to English.
    setLanguageMode("STRICT");
    syncScriptIfClean(personaName, nextLang, gender);
    if (!instructionsDirty) {
      setInstructions(DEFAULT_INSTRUCTIONS_BY_LANG[nextLang]);
    }
  };

  const applyRoleTemplate = (card: (typeof ROLE_CARDS)[number]) => {
    setEditingId("");
    setName(card.defaultName);
    setPersonaName(card.defaultPersona);
    setRole(card.key);
    setPrimaryLang(card.defaultLang);
    setLanguageMode("STRICT");
    setGender(card.defaultGender);
    const presetVoices = card.defaultGender === "male" ? maleDefaults : femaleDefaults;
    setVoices({ ...presetVoices });
    setInstructions(card.defaultInstructions);
    setInstructionsDirty(false);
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
    const savedMode: "STRICT" | "AUTO" =
      agent.voice_config?.language_mode === "AUTO" ||
      (agent.voice_config?.language_mode === undefined && (agent.supported_languages?.length ?? 0) > 1 && lang === "en-IN")
        ? "AUTO"
        : "STRICT";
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
    setLanguageMode(savedMode);
    setGender(savedGender);
    setVoices(savedVoices);
    setInstructions(agent.system_instructions ?? "");
    setInstructionsDirty(true);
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
    setLanguageMode("STRICT");
    applyGenderPreset("male");
    setInstructions(DEFAULT_INSTRUCTIONS_BY_LANG["en-IN"]);
    setInstructionsDirty(false);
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
  const voiceConfigPayload = JSON.stringify({
    gender,
    voices,
    language_mode: languageMode,
    asr_language: languageMode === "STRICT" ? primaryLang : "auto",
  });

  const orderedLangs = [
    ...LANG_ORDER.filter((l) => l.code === primaryLang),
    ...LANG_ORDER.filter((l) => l.code !== primaryLang),
  ];

  const voiceLabel = (langKey: string, voiceId?: string): string => {
    if (!voiceId) return "Plan default";
    const match = (catalog.voices[langKey] ?? []).find((v) => v.id === voiceId);
    return match ? `${match.name} (${match.gender})` : voiceId;
  };

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <section className="card">
        <div
          className="row"
          style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}
        >
          <div>
            <h2 style={{ margin: 0, fontSize: 16 }}>Plan Voice Engine Profile</h2>
            <p className="muted" style={{ margin: "4px 0 0", fontSize: 13 }}>
              Active tier: <strong>{plan.display_name}</strong> · Voice engine:{" "}
              <strong>{(vp?.tts_engine ?? "sarvam").toUpperCase()}</strong> · Pace:{" "}
              <strong>{vp?.pace ?? 1.0}x</strong>
            </p>
          </div>
          <span className="badge" data-tone="ok">
            {plan.rate_per_minute_paise / 100} INR/min
          </span>
        </div>
      </section>

      <section className="card">
        <h2 style={{ margin: "0 0 8px", fontSize: 16 }}>Quick-Start Agent Templates (Click to Prefill)</h2>
        <div className="template-grid">
          {ROLE_CARDS.map((card) => (
            <button
              key={card.key}
              type="button"
              onClick={() => applyRoleTemplate(card)}
              className="template-card"
              style={{ textAlign: "left", cursor: "pointer" }}
            >
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
                <strong style={{ fontSize: 14 }}>{card.title}</strong>
                <span className="badge">{card.badge}</span>
              </div>
              <p className="muted" style={{ margin: 0, fontSize: 12 }}>
                {card.description}
              </p>
            </button>
          ))}
        </div>
      </section>

      <section className="card" ref={formRef}>
        <div
          className="row"
          style={{ justifyContent: "space-between", alignItems: "center", marginBottom: 10, gap: 8 }}
        >
          <h2 style={{ margin: 0, fontSize: 16 }}>
            {editingId ? "Edit AI Agent & Voice Configuration" : "Create Custom AI Agent & Select Voice"}
          </h2>
          {editingId ? (
            <button type="button" className="btn" onClick={resetForm}>
              Cancel Edit (New Agent)
            </button>
          ) : null}
        </div>

        <form action={saveAgentAction} style={{ display: "grid", gap: 12 }}>
          <input type="hidden" name="agent_id" value={editingId} />
          <input type="hidden" name="voice_config_json" value={voiceConfigPayload} />
          <input type="hidden" name="language_mode" value={languageMode} />

          <div className="form-grid">
            <label className="field">
              <span>Agent Title</span>
              <input
                name="name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Outbound Sales Closer"
                required
              />
            </label>
            <label className="field">
              <span>Caller Persona Name</span>
              <input
                name="persona_name"
                value={personaName}
                onChange={(e) => {
                  const next = e.target.value;
                  setPersonaName(next);
                  syncScriptIfClean(next, primaryLang, gender);
                }}
                placeholder="Sunny"
                required
              />
            </label>
            <label className="field">
              <span>Role Type</span>
              <select name="role" value={role} onChange={(e) => setRole(e.target.value)}>
                {ROLE_CARDS.map((c) => (
                  <option key={c.key} value={c.key}>
                    {c.title}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Business Vertical</span>
              <select name="vertical" value={vertical} onChange={(e) => setVertical(e.target.value)}>
                {VERTICAL_OPTIONS.map((v) => (
                  <option key={v.key} value={v.key}>
                    {v.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Primary Language</span>
              <select
                name="primary_language"
                value={primaryLang}
                onChange={(e) => handleLanguageChange(e.target.value as "te-IN" | "hi-IN" | "en-IN")}
              >
                <option value="te-IN">Telugu (తెలుగు — te-IN)</option>
                <option value="hi-IN">Hindi (हिन्दी — hi-IN)</option>
                <option value="en-IN">Indian English (en-IN)</option>
              </select>
            </label>
            <label className="field">
              <span>Language Lock Behavior</span>
              <select
                value={languageMode}
                onChange={(e) => setLanguageMode(e.target.value as "STRICT" | "AUTO")}
              >
                <option value="STRICT">
                  Strict Lock (Always speak &amp; transcribe {primaryLang} in native script)
                </option>
                <option value="AUTO">
                  Multilingual Auto-Switch (Switch if caller changes language)
                </option>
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
                  Pick Male or Female, choose per-language speakers ({primaryLang} is primary), and listen right here.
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
              {orderedLangs.map((entry) => (
                <label className="field" key={entry.code}>
                  <span>
                    {entry.label}{" "}
                    {entry.code === primaryLang ? (
                      <strong style={{ color: "var(--accent, #2563eb)" }}>· Primary</strong>
                    ) : null}
                  </span>
                  <select
                    value={voices[entry.code] ?? ""}
                    onChange={(e) => handleVoiceChange(entry.code, e.target.value)}
                  >
                    {(catalog.voices[entry.code] ?? []).map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.name} — {v.gender === "male" ? "Male" : "Female"} ({v.style})
                      </option>
                    ))}
                  </select>
                </label>
              ))}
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
                {previewing ? "Generating Voice…" : "▶ Play Voice Preview"}
              </button>
              {audioMeta ? (
                <span className="muted" style={{ fontSize: 12 }}>
                  {audioMeta}
                </span>
              ) : null}
              {previewError ? (
                <span style={{ color: "#b91c1c", fontSize: 13 }}>{previewError}</span>
              ) : null}
            </div>

            {audioUrl ? <audio controls autoPlay src={audioUrl} style={{ width: "100%", height: 36 }} /> : null}
          </div>

          <VoiceTextarea
            label={`Agent Role Instructions & Spoken Style (${primaryLang} dictation & native script)`}
            name="system_instructions"
            rows={3}
            value={instructions}
            defaultLang={primaryLang}
            onValueChange={(next) => {
              setInstructionsDirty(true);
              setInstructions(next);
            }}
            placeholder="Explain how this agent should greet callers, pitch offerings, and confirm appointments."
            hint={`Dictation mic automatically matches ${primaryLang}.`}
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
                const isAuto =
                  agent.voice_config?.language_mode === "AUTO" ||
                  (agent.voice_config?.language_mode === undefined &&
                    (agent.supported_languages?.length ?? 0) > 1 &&
                    agent.primary_language === "en-IN");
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
                        {agent.primary_language} · {isAuto ? "Auto" : "Strict"}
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
                        <Link
                          className="btn btn-primary"
                          href={`/portal/playground?agent=${encodeURIComponent(agent.agent_id)}`}
                        >
                          Test in Playground
                        </Link>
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
