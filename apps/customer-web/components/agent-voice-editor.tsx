"use client";

import { useEffect, useRef, useState } from "react";

import { VoiceTextarea } from "@/components/mic-input";
import type { CustomerAgent, VoiceCatalogResponse } from "@/lib/customer-api";

const LANG_ORDER: Array<{ code: "te-IN" | "hi-IN" | "en-IN"; label: string }> = [
  { code: "te-IN", label: "Telugu (te-IN)" },
  { code: "hi-IN", label: "Hindi (hi-IN)" },
  { code: "en-IN", label: "Indian English (en-IN)" },
];

export function AgentVoiceEditor({
  brandName,
  agent,
  catalog,
  saveAction,
}: {
  brandName: string;
  agent: CustomerAgent;
  catalog: VoiceCatalogResponse;
  saveAction: (formData: FormData) => void | Promise<void>;
}) {
  const maleDefaults = catalog.presets.male.voices;
  const femaleDefaults = catalog.presets.female.voices;

  const initialLang = (
    agent.primary_language === "te-IN" || agent.primary_language === "hi-IN"
      ? agent.primary_language
      : "en-IN"
  ) as "te-IN" | "hi-IN" | "en-IN";
  const initialGender = (agent.voice_config?.gender === "male" ? "male" : "female") as "male" | "female";
  const initialMode = (agent.voice_config?.language_mode === "AUTO" ? "AUTO" : "STRICT") as "STRICT" | "AUTO";

  const [primaryLang, setPrimaryLang] = useState<"te-IN" | "hi-IN" | "en-IN">(initialLang);
  const [languageMode, setLanguageMode] = useState<"STRICT" | "AUTO">(initialMode);
  const [gender, setGender] = useState<"male" | "female">(initialGender);
  const [voices, setVoices] = useState<Record<string, string>>(() => {
    const preset = initialGender === "male" ? maleDefaults : femaleDefaults;
    return {
      "te-IN": agent.voice_config?.voices?.["te-IN"] || preset["te-IN"] || "kavitha_te_conversation",
      "hi-IN": agent.voice_config?.voices?.["hi-IN"] || preset["hi-IN"] || "simran_hi_conversation",
      "en-IN": agent.voice_config?.voices?.["en-IN"] || preset["en-IN"] || "simran_en_conversation",
    };
  });
  const [sampleText, setSampleText] = useState(
    initialLang === "te-IN"
      ? `నమస్కారం అండి! నేను ${brandName} నుంచి ${agent.persona_name} మాట్లాడుతున్నాను. మీకు ఎలా సహాయం చేయగలను?`
      : initialLang === "hi-IN"
        ? `नमस्ते! मैं ${brandName} से ${agent.persona_name} बोल रहा हूँ। बताइए मैं आपकी क्या मदद कर सकता हूँ?`
        : `Hello! This is ${agent.persona_name} calling from ${brandName}. How can I help you today?`,
  );
  const [previewing, setPreviewing] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const urlsRef = useRef<string[]>([]);

  useEffect(() => {
    const urls = urlsRef.current;
    return () => {
      for (const u of urls) URL.revokeObjectURL(u);
    };
  }, []);

  const applyGender = (next: "male" | "female") => {
    setGender(next);
    setVoices({ ...(next === "male" ? maleDefaults : femaleDefaults) });
  };

  const playPreview = async () => {
    if (!sampleText.trim()) return;
    setPreviewing(true);
    setPreviewError(null);
    try {
      const response = await fetch("/api/voice/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: sampleText.trim(),
          language: primaryLang,
          speaker: voices[primaryLang],
        }),
      });
      if (!response.ok) {
        const body = (await response.json().catch(() => null)) as { error?: string } | null;
        throw new Error(body?.error ?? `HTTP ${response.status}`);
      }
      const nextUrl = URL.createObjectURL(await response.blob());
      urlsRef.current.push(nextUrl);
      setAudioUrl(nextUrl);
    } catch (err) {
      setPreviewError(err instanceof Error ? err.message : "Could not play voice preview.");
    } finally {
      setPreviewing(false);
    }
  };

  const ordered = [
    ...LANG_ORDER.filter((l) => l.code === primaryLang),
    ...LANG_ORDER.filter((l) => l.code !== primaryLang),
  ];

  const voicePayload = JSON.stringify({
    gender,
    voices,
    language_mode: languageMode,
    asr_language: languageMode === "STRICT" ? primaryLang : "auto",
  });

  return (
    <form action={saveAction} className="card" style={{ display: "grid", gap: 14 }}>
      <input type="hidden" name="agent_id" value={agent.agent_id} />
      <input type="hidden" name="voice_config_json" value={voicePayload} />

      <div className="form-grid">
        <label className="field">
          <span>Primary Spoken Language</span>
          <select
            name="primary_language"
            value={primaryLang}
            onChange={(e) => {
              setPrimaryLang(e.target.value as "te-IN" | "hi-IN" | "en-IN");
              setLanguageMode("STRICT");
            }}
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
            onChange={(e) => setLanguageMode(e.target.value as "STRICT" | "AUTO")}
          >
            <option value="STRICT">Strict Script Lock ({primaryLang} always)</option>
            <option value="AUTO">Auto-Switch if caller changes language</option>
          </select>
        </label>
        <div className="field">
          <span>Voice Gender Preset</span>
          <div className="row" style={{ gap: 8 }}>
            <button
              type="button"
              className={gender === "female" ? "btn btn-primary" : "btn"}
              onClick={() => applyGender("female")}
            >
              Female
            </button>
            <button
              type="button"
              className={gender === "male" ? "btn btn-primary" : "btn"}
              onClick={() => applyGender("male")}
            >
              Male
            </button>
          </div>
        </div>
      </div>

      <div className="form-grid">
        {ordered.map((entry) => (
          <label className="field" key={entry.code}>
            <span>
              {entry.label} {entry.code === primaryLang ? "· Primary" : ""}
            </span>
            <select
              value={voices[entry.code] ?? ""}
              onChange={(e) => setVoices((prev) => ({ ...prev, [entry.code]: e.target.value }))}
            >
              {(catalog.voices[entry.code] ?? []).map((v) => (
                <option key={v.id} value={v.id}>
                  {v.name} ({v.gender} · {v.style})
                </option>
              ))}
            </select>
          </label>
        ))}
      </div>

      <VoiceTextarea
        label={`Test Voice Greeting (${primaryLang})`}
        name="sample_preview"
        rows={2}
        value={sampleText}
        defaultLang={primaryLang}
        onValueChange={setSampleText}
      />

      <div className="row" style={{ gap: 10, alignItems: "center" }}>
        <button type="button" className="btn" disabled={previewing} onClick={() => void playPreview()}>
          {previewing ? "Generating Audio…" : "Play Voice Sample"}
        </button>
        <button className="btn btn-primary" type="submit">
          Save Voice &amp; Language
        </button>
        {previewError ? <span style={{ color: "var(--bad)", fontSize: 13 }}>{previewError}</span> : null}
      </div>

      {audioUrl ? <audio controls autoPlay src={audioUrl} style={{ width: "100%", height: 36 }} /> : null}
    </form>
  );
}
