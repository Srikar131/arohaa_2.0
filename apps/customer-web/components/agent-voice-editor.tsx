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
  const initialMode = (
    agent.voice_config?.language_mode === "AUTO" || (agent.supported_languages?.length ?? 0) > 1
      ? "AUTO"
      : "STRICT"
  ) as "STRICT" | "AUTO";

  const [primaryLang, setPrimaryLang] = useState<"te-IN" | "hi-IN" | "en-IN">(initialLang);
  const [languageMode, setLanguageMode] = useState<"STRICT" | "AUTO">(initialMode);
  const [supportedLangs, setSupportedLangs] = useState<string[]>(() => {
    const existing = (agent.supported_languages ?? []).filter((l) =>
      ["te-IN", "hi-IN", "en-IN"].includes(l),
    );
    return existing.length > 0 ? existing : ["te-IN", "hi-IN", "en-IN"];
  });
  const [gender, setGender] = useState<"male" | "female">(initialGender);
  const [emotion, setEmotion] = useState<string>(
    String(agent.voice_config?.emotion || "WARM_FRIENDLY"),
  );
  const [pace, setPace] = useState<number>(
    typeof agent.voice_config?.pace === "number" ? agent.voice_config.pace : 1.0,
  );
  const [bargeIn, setBargeIn] = useState<boolean>(agent.voice_config?.barge_in !== false);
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

  const toggleSupportedLang = (code: "te-IN" | "hi-IN" | "en-IN") => {
    if (code === primaryLang) return;
    setSupportedLangs((prev) =>
      prev.includes(code) ? prev.filter((l) => l !== code) : [...prev, code],
    );
  };

  const normalizedSupported =
    languageMode === "STRICT"
      ? [primaryLang]
      : Array.from(new Set([primaryLang, ...supportedLangs]));

  const voicePayload = JSON.stringify({
    gender,
    voices,
    language_mode: languageMode,
    asr_language: languageMode === "STRICT" ? primaryLang : "auto",
    emotion,
    pace,
    barge_in: bargeIn,
  });

  return (
    <form action={saveAction} className="card" style={{ display: "grid", gap: 14 }}>
      <input type="hidden" name="agent_id" value={agent.agent_id} />
      <input type="hidden" name="voice_config_json" value={voicePayload} />
      <input type="hidden" name="supported_languages_json" value={JSON.stringify(normalizedSupported)} />

      <div className="form-grid">
        <label className="field">
          <span>Primary Spoken Language</span>
          <select
            name="primary_language"
            value={primaryLang}
            onChange={(e) => {
              const next = e.target.value as "te-IN" | "hi-IN" | "en-IN";
              setPrimaryLang(next);
              setSupportedLangs((prev) => Array.from(new Set([next, ...prev])));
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
            onChange={(e) => {
              const mode = e.target.value as "STRICT" | "AUTO";
              setLanguageMode(mode);
              if (mode === "AUTO") {
                setSupportedLangs(["te-IN", "hi-IN", "en-IN"]);
              }
            }}
          >
            <option value="AUTO">Multilingual Auto-Detect &amp; Switch (recognises caller speech)</option>
            <option value="STRICT">Single-Language Lock ({primaryLang} only)</option>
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

      {languageMode === "AUTO" ? (
        <div className="notice" data-tone="info" style={{ display: "grid", gap: 8 }}>
          <strong style={{ fontSize: 13 }}>Enabled Languages for Mid-Call Auto-Switch:</strong>
          <div className="row" style={{ gap: 16, flexWrap: "wrap" }}>
            {LANG_ORDER.map((entry) => {
              const checked = entry.code === primaryLang || supportedLangs.includes(entry.code);
              return (
                <label key={entry.code} className="row" style={{ gap: 6, fontSize: 13 }}>
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={entry.code === primaryLang}
                    onChange={() => toggleSupportedLang(entry.code)}
                  />
                  <span>{entry.label}</span>
                </label>
              );
            })}
          </div>
        </div>
      ) : null}

      <div className="form-grid">
        <label className="field">
          <span>Speaking Tone &amp; Emotion</span>
          <select value={emotion} onChange={(e) => setEmotion(e.target.value)}>
            <option value="WARM_FRIENDLY">Warm &amp; Friendly (Default)</option>
            <option value="CALM_EMPATHETIC">Calm &amp; Empathetic</option>
            <option value="CONFIDENT_CONSULTATIVE">Confident Consultative</option>
            <option value="ENERGETIC_SALES">Energetic Sales</option>
          </select>
        </label>
        <label className="field">
          <span>Speaking Speed (Pace)</span>
          <select value={String(pace)} onChange={(e) => setPace(Number(e.target.value))}>
            <option value="0.9">0.9x (Relaxed &amp; Clear)</option>
            <option value="1">1.0x (Natural Human Pace)</option>
            <option value="1.08">1.08x (Crisp &amp; Concise)</option>
          </select>
        </label>
        <label className="field">
          <span>Mid-Call Interruptions (Barge-In)</span>
          <div className="row" style={{ gap: 8, paddingTop: 6 }}>
            <input
              type="checkbox"
              checked={bargeIn}
              onChange={(e) => setBargeIn(e.target.checked)}
            />
            <span style={{ fontSize: 13 }}>
              Stop speaking immediately when caller interrupts &amp; adapt to caller emotion
            </span>
          </div>
        </label>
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
