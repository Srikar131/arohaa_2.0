"use client";

import {
  FloppyDisk,
  Play,
  SpeakerHigh,
  Translate,
  Waveform,
} from "@phosphor-icons/react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useFormStatus } from "react-dom";

import { VoiceTextarea } from "@/components/mic-input";
import type { CustomerAgent, VoiceCatalogResponse } from "@/lib/customer-api";

type Lang = "te-IN" | "hi-IN" | "en-IN";

const LANG_ORDER: Array<{ code: Lang; label: string; native: string }> = [
  { code: "te-IN", label: "Telugu", native: "తెలుగు" },
  { code: "hi-IN", label: "Hindi", native: "हिन्दी" },
  { code: "en-IN", label: "English", native: "Indian English" },
];

const LANG_LABEL: Record<Lang, string> = {
  "te-IN": "Telugu",
  "hi-IN": "Hindi",
  "en-IN": "English",
};

const TONES = [
  { id: "WARM_FRIENDLY", label: "Warm and friendly" },
  { id: "CALM_PROFESSIONAL", label: "Calm and professional" },
  { id: "EMPATHETIC_SUPPORT", label: "Patient and caring" },
  { id: "ENERGETIC_SALES", label: "Energetic, for sales" },
];

const PACES = [
  { value: 0.9, label: "Relaxed" },
  { value: 1, label: "Natural" },
  { value: 1.08, label: "Brisk" },
];

function Section({
  icon,
  title,
  sub,
  children,
}: {
  icon: ReactNode;
  title: string;
  sub?: string;
  children: ReactNode;
}) {
  return (
    <fieldset className="editor-section">
      <legend className="editor-section-title">
        {icon}
        {title}
      </legend>
      {sub ? <p className="editor-section-sub">{sub}</p> : null}
      <div className="stack-sm" style={{ gap: 14 }}>
        {children}
      </div>
    </fieldset>
  );
}

function SaveButton() {
  const { pending } = useFormStatus();
  return (
    <button className="btn btn-primary" type="submit" disabled={pending}>
      <FloppyDisk size={16} aria-hidden />
      {pending ? "Saving..." : "Save voice and language"}
    </button>
  );
}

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
  ) as Lang;
  const initialGender = (
    agent.voice_config?.gender === "male" ? "male" : "female"
  ) as "male" | "female";
  const initialMode = (
    agent.voice_config?.language_mode === "AUTO" ||
    (agent.supported_languages?.length ?? 0) > 1
      ? "AUTO"
      : "STRICT"
  ) as "STRICT" | "AUTO";

  const [primaryLang, setPrimaryLang] = useState<Lang>(initialLang);
  const [languageMode, setLanguageMode] = useState<"STRICT" | "AUTO">(
    initialMode,
  );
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
    typeof agent.voice_config?.pace === "number"
      ? agent.voice_config.pace
      : 1.0,
  );
  const [bargeIn, setBargeIn] = useState<boolean>(
    agent.voice_config?.barge_in !== false,
  );
  const availableWorkerEngines = (catalog.engines ?? []).filter(
    (e) => e.available,
  );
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
      "te-IN":
        agent.voice_config?.voices?.["te-IN"] || preset["te-IN"] || "priya",
      "hi-IN":
        agent.voice_config?.voices?.["hi-IN"] || preset["hi-IN"] || "priya",
      "en-IN":
        agent.voice_config?.voices?.["en-IN"] || preset["en-IN"] || "priya",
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
        const body = (await response.json().catch(() => null)) as {
          error?: string;
        } | null;
        throw new Error(
          body?.error ??
            `The sample could not be made (HTTP ${response.status}).`,
        );
      }
      const nextUrl = URL.createObjectURL(await response.blob());
      urlsRef.current.push(nextUrl);
      setAudioUrl(nextUrl);
    } catch (err) {
      setPreviewError(
        err instanceof Error
          ? err.message
          : "The sample could not be played. Try again.",
      );
    } finally {
      setPreviewing(false);
    }
  };

  const ordered = [
    ...LANG_ORDER.filter((l) => l.code === primaryLang),
    ...LANG_ORDER.filter((l) => l.code !== primaryLang),
  ];

  const toggleSupportedLang = (code: Lang) => {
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
  const optionsForLang = (code: Lang) => {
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
    return active.map((v) => ({
      id: v.id,
      label: `${v.name}, ${v.gender}, ${v.style}`,
    }));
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

  const ambientPresets = catalog.ambient_presets ?? [
    { id: "NONE", label: "Silent", description: "" },
    { id: "OFFICE_AMBIENCE", label: "Soft office room tone", description: "" },
    { id: "OFFICE_TYPING", label: "Office with light typing", description: "" },
    { id: "CALL_CENTER_SOFT", label: "Gentle workspace hum", description: "" },
  ];

  return (
    <form action={saveAction} className="grid-main-aside">
      <input type="hidden" name="agent_id" value={agent.agent_id} />
      <input type="hidden" name="primary_language" value={primaryLang} />
      <input type="hidden" name="language_mode" value={languageMode} />
      <input type="hidden" name="voice_config_json" value={voicePayload} />
      <input
        type="hidden"
        name="supported_languages_json"
        value={JSON.stringify(normalizedSupported)}
      />

      <section className="panel">
        <div className="panel-body stack" style={{ gap: 0 }}>
          <Section
            icon={<Translate size={16} aria-hidden />}
            title="Language"
            sub={`The language ${agent.persona_name} greets callers in, and whether it follows a caller who switches.`}
          >
            <div className="field">
              <span id="lang-label">Speaks first in</span>
              <div
                className="segmented"
                role="group"
                aria-labelledby="lang-label"
              >
                {LANG_ORDER.map((l) => (
                  <button
                    key={l.code}
                    type="button"
                    aria-pressed={primaryLang === l.code}
                    onClick={() => {
                      setPrimaryLang(l.code);
                      setSupportedLangs((prev) =>
                        Array.from(new Set([l.code, ...prev])),
                      );
                    }}
                  >
                    {l.label}
                    <span
                      className="faint"
                      style={{ fontWeight: 400 }}
                      lang={l.code}
                    >
                      {l.code === "en-IN" ? "" : ` ${l.native}`}
                    </span>
                  </button>
                ))}
              </div>
            </div>
            <div className="field">
              <span id="mode-label">When a caller speaks another language</span>
              <div
                className="segmented"
                role="group"
                aria-labelledby="mode-label"
              >
                <button
                  type="button"
                  aria-pressed={languageMode === "AUTO"}
                  onClick={() => {
                    setLanguageMode("AUTO");
                    setSupportedLangs(["te-IN", "hi-IN", "en-IN"]);
                  }}
                >
                  Switch with them
                </button>
                <button
                  type="button"
                  aria-pressed={languageMode === "STRICT"}
                  onClick={() => setLanguageMode("STRICT")}
                >
                  Stay in {LANG_LABEL[primaryLang]}
                </button>
              </div>
            </div>
            {languageMode === "AUTO" ? (
              <div className="field">
                <span>Languages it can switch to</span>
                <div className="cluster" style={{ gap: 16 }}>
                  {LANG_ORDER.map((entry) => {
                    const checked =
                      entry.code === primaryLang ||
                      supportedLangs.includes(entry.code);
                    return (
                      <label key={entry.code} className="check">
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={entry.code === primaryLang}
                          onChange={() => toggleSupportedLang(entry.code)}
                        />
                        <span>
                          {entry.label}
                          {entry.code === primaryLang ? (
                            <span className="faint"> (first language)</span>
                          ) : null}
                        </span>
                      </label>
                    );
                  })}
                </div>
              </div>
            ) : null}
          </Section>

          <Section icon={<SpeakerHigh size={16} aria-hidden />} title="Voice">
            <div className="field">
              <span id="gender-label">Voice type</span>
              <div
                className="segmented"
                role="group"
                aria-labelledby="gender-label"
              >
                <button
                  type="button"
                  aria-pressed={gender === "female"}
                  onClick={() => applyGender("female")}
                >
                  Female
                </button>
                <button
                  type="button"
                  aria-pressed={gender === "male"}
                  onClick={() => applyGender("male")}
                >
                  Male
                </button>
              </div>
            </div>
            <div className="form-grid">
              <label className="field">
                <span>Voice engine</span>
                <select
                  className="select"
                  value={ttsEngine}
                  onChange={(e) => {
                    const nextEng = e.target.value;
                    setTtsEngine(nextEng);
                    const w = availableWorkerEngines.find(
                      (x) => x.id === nextEng,
                    );
                    const firstId =
                      w?.voices?.[primaryLang]?.[0]?.id ??
                      (nextEng === "sarvam"
                        ? (maleDefaults[primaryLang] ?? "tarun_te_narration")
                        : "priya");
                    if (nextEng !== "sarvam") {
                      setUnifiedVoice(true);
                      setVoices({
                        "te-IN": firstId,
                        "hi-IN": firstId,
                        "en-IN": firstId,
                      });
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
                      <option value="sarvam_v3">
                        Sarvam Bulbul v3, natural multilingual voices
                      </option>
                      <option value="sarvam">Sarvam Bulbul v4 Flash</option>
                    </>
                  )}
                </select>
              </label>
              {unifiedVoice ? (
                <label className="field">
                  <span>Voice</span>
                  <select
                    className="select"
                    value={voices[primaryLang] ?? ""}
                    onChange={(e) => {
                      const chosen = e.target.value;
                      setVoices({
                        "te-IN": chosen,
                        "hi-IN": chosen,
                        "en-IN": chosen,
                      });
                    }}
                  >
                    {optionsForLang(primaryLang).map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.label}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
            </div>
            <label className="check">
              <input
                type="checkbox"
                checked={unifiedVoice}
                onChange={(e) => {
                  const next = e.target.checked;
                  setUnifiedVoice(next);
                  if (next) {
                    const chosen = voices[primaryLang] ?? "priya";
                    setVoices({
                      "te-IN": chosen,
                      "hi-IN": chosen,
                      "en-IN": chosen,
                    });
                  }
                }}
              />
              <span>
                Keep the same voice when it switches language, so callers hear
                one person
              </span>
            </label>
            {unifiedVoice ? null : (
              <div className="form-grid">
                {ordered.map((entry) => (
                  <label className="field" key={entry.code}>
                    <span>
                      {entry.label} voice
                      {entry.code === primaryLang ? " (first language)" : ""}
                    </span>
                    <select
                      className="select"
                      value={voices[entry.code] ?? ""}
                      onChange={(e) =>
                        setVoices((prev) => ({
                          ...prev,
                          [entry.code]: e.target.value,
                        }))
                      }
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
          </Section>

          <Section icon={<Waveform size={16} aria-hidden />} title="Manner">
            <div className="form-grid">
              <label className="field">
                <span>Tone</span>
                <select
                  className="select"
                  value={emotion}
                  onChange={(e) => setEmotion(e.target.value)}
                >
                  {TONES.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </label>
              <div className="field">
                <span id="pace-label">Speed</span>
                <div
                  className="segmented"
                  role="group"
                  aria-labelledby="pace-label"
                >
                  {PACES.map((p) => (
                    <button
                      key={p.value}
                      type="button"
                      aria-pressed={pace === p.value}
                      onClick={() => setPace(p.value)}
                    >
                      {p.label}
                    </button>
                  ))}
                </div>
              </div>
            </div>
            <label className="check">
              <input
                type="checkbox"
                checked={bargeIn}
                onChange={(e) => setBargeIn(e.target.checked)}
              />
              <span>
                Stop talking as soon as the caller interrupts, then respond to
                what they said
              </span>
            </label>
            <div className="form-grid">
              <label className="field">
                <span>Background sound</span>
                <select
                  className="select"
                  value={ambientSound}
                  onChange={(e) => setAmbientSound(e.target.value)}
                >
                  {ambientPresets.map((preset) => (
                    <option key={preset.id} value={preset.id}>
                      {preset.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>
                  Background volume{" "}
                  <span className="faint tabular">
                    {Math.round(ambientVolume * 100)}%
                  </span>
                </span>
                <input
                  type="range"
                  min={0}
                  max={0.25}
                  step={0.01}
                  disabled={ambientSound === "NONE"}
                  value={ambientVolume}
                  onChange={(e) => setAmbientVolume(Number(e.target.value))}
                  style={{
                    width: "100%",
                    accentColor: "var(--accent)",
                    marginTop: 8,
                  }}
                />
              </label>
            </div>
          </Section>
        </div>
        <div className="panel-foot spread">
          <span className="faint" style={{ fontSize: 12.5 }}>
            Changes apply from the next call.
          </span>
          <SaveButton />
        </div>
      </section>

      <div className="stack">
        <section className="panel" aria-labelledby="hear-it-title">
          <div className="panel-head">
            <div>
              <h2 className="panel-title" id="hear-it-title">
                <Play size={16} weight="fill" aria-hidden /> Hear it
              </h2>
              <p className="panel-sub">
                Play a line with the choices on the left before you save.
              </p>
            </div>
          </div>
          <div className="panel-body stack-sm">
            <VoiceTextarea
              label={`Line to say in ${LANG_LABEL[primaryLang]}`}
              name="sample_preview"
              rows={3}
              value={sampleText}
              defaultLang={primaryLang}
              onValueChange={setSampleText}
            />
            <div>
              <button
                type="button"
                className="btn"
                disabled={previewing}
                onClick={() => void playPreview()}
              >
                <Play size={14} weight="fill" aria-hidden />
                {previewing ? "Making the sample..." : "Play sample"}
              </button>
            </div>
            {previewError ? (
              <p
                className="text-bad"
                role="alert"
                style={{ margin: 0, fontSize: 12.5 }}
              >
                {previewError}
              </p>
            ) : null}
            {audioUrl ? (
              <audio
                controls
                autoPlay
                src={audioUrl}
                style={{ width: "100%", height: 36 }}
              />
            ) : null}
          </div>
        </section>
      </div>
    </form>
  );
}
