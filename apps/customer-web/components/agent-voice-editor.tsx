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
  const availableWorkerEngines = (catalog.engines ?? []).filter((e) => e.available);
  const [ttsEngine, setTtsEngine] = useState<string>(
    String(agent.voice_config?.tts_engine || "sarvam_v3"),
  );
  const [unifiedVoice, setUnifiedVoice] = useState<boolean>(
    agent.voice_config?.unified_voice !== undefined
      ? Boolean(agent.voice_config.unified_voice)
      : true,
  );
  const [ambientSound, setAmbientSound] = useState<string>(
    String(agent.voice_config?.ambient_sound || "NONE"),
  );
  const [ambientVolume, setAmbientVolume] = useState<number>(
    typeof agent.voice_config?.ambient_volume === "number"
      ? agent.voice_config.ambient_volume
      : 0.08,
  );
  const [voices, setVoices] = useState<Record<string, string>>(() => {
    const preset = initialGender === "male" ? maleDefaults : femaleDefaults;
    return {
      "te-IN": agent.voice_config?.voices?.["te-IN"] || preset["te-IN"] || "priya",
      "hi-IN": agent.voice_config?.voices?.["hi-IN"] || preset["hi-IN"] || "priya",
      "en-IN": agent.voice_config?.voices?.["en-IN"] || preset["en-IN"] || "priya",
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
          engine: ttsEngine,
          pace,
          ambient_sound: ambientSound,
          ambient_volume: ambientVolume,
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

  const workerEngine = availableWorkerEngines.find((e) => e.id === ttsEngine);
  const optionsForLang = (code: "te-IN" | "hi-IN" | "en-IN") => {
    if (workerEngine?.voices?.[code]?.length) {
      return workerEngine.voices[code].map((v) => ({
        id: v.id,
        label: v.note ? `${v.name} (${v.note})` : v.name,
      }));
    }
    const list = catalog.voices[code] ?? [];
    const filtered =
      ttsEngine === "sarvam_v3"
        ? list.filter((v) => !v.engine || v.engine === "sarvam_v3")
        : ttsEngine === "sarvam"
          ? list.filter((v) => v.engine === "sarvam")
          : list;
    const active = filtered.length > 0 ? filtered : list;
    return active.map((v) => ({ id: v.id, label: `${v.name} (${v.gender} · ${v.style})` }));
  };

  const voicePayload = JSON.stringify({
    ...(agent.voice_config ?? {}),
    gender,
    voices: unifiedVoice
      ? {
          "te-IN": voices[primaryLang],
          "hi-IN": voices[primaryLang],
          "en-IN": voices[primaryLang],
        }
      : voices,
    language_mode: languageMode,
    asr_language: languageMode === "STRICT" ? primaryLang : "auto",
    emotion,
    pace,
    barge_in: bargeIn,
    tts_engine: ttsEngine,
    unified_voice: unifiedVoice,
    ambient_sound: ambientSound,
    ambient_volume: ambientVolume,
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
            <option value="ENERGETIC_SALES">Energetic Sales</option>
            <option value="CALM_PROFESSIONAL">Calm &amp; Professional</option>
            <option value="EMPATHETIC_SUPPORT">Empathetic Support</option>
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
        <label className="field">
          <span>Voice Engine &amp; Clones</span>
          <select
            value={ttsEngine}
            onChange={(e) => {
              const nextEng = e.target.value;
              setTtsEngine(nextEng);
              const w = availableWorkerEngines.find((x) => x.id === nextEng);
              const firstId =
                w?.voices?.[primaryLang]?.[0]?.id ??
                (nextEng === "sarvam" ? (maleDefaults[primaryLang] ?? "tarun_te_narration") : "priya");
              if (nextEng !== "sarvam") {
                setUnifiedVoice(true);
                setVoices({ "te-IN": firstId, "hi-IN": firstId, "en-IN": firstId });
              }
            }}
          >
            {availableWorkerEngines.length > 0 ? (
              availableWorkerEngines.map((eng) => (
                <option key={eng.id} value={eng.id}>
                  {eng.label}
                </option>
              ))
            ) : (
              <>
                <option value="sarvam_v3">Sarvam Bulbul v3 (Multilingual Human Voices)</option>
                <option value="sarvam">Sarvam Bulbul v4 Flash</option>
              </>
            )}
          </select>
        </label>
        <label className="field">
          <span>Background Office Ambience</span>
          <select value={ambientSound} onChange={(e) => setAmbientSound(e.target.value)}>
            {(
              catalog.ambient_presets ?? [
                { id: "NONE", label: "Silent (No Background)", description: "" },
                { id: "OFFICE_AMBIENCE", label: "Soft Office Room Tone", description: "" },
                { id: "OFFICE_TYPING", label: "Office + Subtle Typing", description: "" },
                { id: "CALL_CENTER_SOFT", label: "Gentle Workspace Hum", description: "" },
              ]
            ).map((preset) => (
              <option key={preset.id} value={preset.id}>
                {preset.label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Ambience Volume ({Math.round(ambientVolume * 100)}%)</span>
          <input
            type="range"
            min={0}
            max={0.25}
            step={0.01}
            disabled={ambientSound === "NONE"}
            value={ambientVolume}
            onChange={(e) => setAmbientVolume(Number(e.target.value))}
            style={{ width: "100%", accentColor: "var(--accent)", marginTop: 10 }}
          />
        </label>
      </div>

      <label className="row" style={{ gap: 8, fontSize: 13 }}>
        <input
          type="checkbox"
          checked={unifiedVoice}
          onChange={(e) => {
            const next = e.target.checked;
            setUnifiedVoice(next);
            if (next) {
              const chosen = voices[primaryLang] ?? "priya";
              setVoices({ "te-IN": chosen, "hi-IN": chosen, "en-IN": chosen });
            }
          }}
        />
        <span>Keep the exact same voice across Telugu, Hindi &amp; English mid-call switches</span>
      </label>

      {unifiedVoice ? (
        <label className="field">
          <span>Consistent Voice ({primaryLang} &amp; all switched languages)</span>
          <select
            value={voices[primaryLang] ?? ""}
            onChange={(e) => {
              const chosen = e.target.value;
              setVoices({ "te-IN": chosen, "hi-IN": chosen, "en-IN": chosen });
            }}
          >
            {optionsForLang(primaryLang).map((v) => (
              <option key={v.id} value={v.id}>
                {v.label}
              </option>
            ))}
          </select>
        </label>
      ) : (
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
                {optionsForLang(entry.code).map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.label}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
      )}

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
