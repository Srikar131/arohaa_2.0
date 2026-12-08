"use client";

import {
  Check,
  FloppyDisk,
  Play,
  SpeakerHigh,
  Stop,
  Translate,
  Waveform,
} from "@phosphor-icons/react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useFormStatus } from "react-dom";

import { VoiceTextarea } from "@/components/mic-input";
import type {
  CustomerAgent,
  PlanVoice,
  VoiceCatalogResponse,
} from "@/lib/customer-api";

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

const GENDER_WORD: Record<string, string> = { female: "Female", male: "Male" };

/** "Telugu, Hindi and English", or the voice heard in a language this one does not speak. */
function languagesLine(
  voice: { languages: string[]; voice_names: Record<string, string> },
  langs: Lang[],
): string {
  const own = langs.filter((l) => voice.languages.includes(l));
  const paired = langs.filter((l) => !voice.languages.includes(l));
  const ownNames = own.map((l) => LANG_LABEL[l]);
  const ownText =
    ownNames.length > 1
      ? `${ownNames.slice(0, -1).join(", ")} and ${ownNames.slice(-1).join("")}`
      : ownNames.join("");
  const pairedText = paired
    .map((l) => `${LANG_LABEL[l]} in ${voice.voice_names[l] ?? "a partner voice"}'s voice`)
    .join(", ");
  if (!ownText) return pairedText;
  return pairedText ? `Speaks ${ownText}; ${pairedText}` : `Speaks ${ownText}`;
}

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
  const planVoices: PlanVoice[] = catalog.voices ?? [];
  const current = catalog.current;
  const currentCard = planVoices.find((v) => v.key === current?.key);

  const initialLang = (
    agent.primary_language === "te-IN" || agent.primary_language === "hi-IN"
      ? agent.primary_language
      : "en-IN"
  ) as Lang;
  const initialGender = (
    agent.voice_config?.gender === "male" ? "male" : "female"
  ) as "male" | "female";
  // The voice the business picked here; nothing is sent until it picks one.
  const [pickedKey, setPickedKey] = useState<string | null>(null);
  const [genderFilter, setGenderFilter] = useState<"all" | "female" | "male">(
    "all",
  );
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
  // How the employee refers to itself in Hindi, for a voice whose gender is not known.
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
  const [ambientSound, setAmbientSound] = useState<string>(
    String(agent.voice_config?.ambient_sound || "NONE"),
  );
  const [ambientVolume, setAmbientVolume] = useState<number>(
    typeof agent.voice_config?.ambient_volume === "number"
      ? agent.voice_config.ambient_volume
      : 0.08,
  );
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
  // The voice card playing a sample now, and the one still being made.
  const playerRef = useRef<HTMLAudioElement | null>(null);
  const [playingKey, setPlayingKey] = useState<string | null>(null);
  const [loadingKey, setLoadingKey] = useState<string | null>(null);
  const [cardError, setCardError] = useState<string | null>(null);

  useEffect(() => {
    const urls = urlsRef.current;
    return () => {
      playerRef.current?.pause();
      for (const u of urls) URL.revokeObjectURL(u);
    };
  }, []);

  const chosenKey = pickedKey ?? current?.key ?? null;
  const chosenCard = planVoices.find((v) => v.key === chosenKey);
  // A voice of known gender sets how the employee speaks of itself; otherwise the business says.
  const knownGender = chosenCard
    ? chosenCard.gender
    : (currentCard?.gender ?? current?.gender ?? "");
  const speaksAs = knownGender || gender;

  /** Make a sample in a plan voice (voice_key) or, without one, in the saved voice. */
  const fetchSample = async (voiceKey: string | null): Promise<string> => {
    const response = await fetch("/api/voice/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text: sampleText.trim(),
        language: primaryLang,
        ...(voiceKey ? { voice_key: voiceKey } : { agent_id: agent.agent_id }),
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
        body?.error ?? `The sample could not be made (HTTP ${response.status}).`,
      );
    }
    const nextUrl = URL.createObjectURL(await response.blob());
    urlsRef.current.push(nextUrl);
    return nextUrl;
  };

  const playCard = async (voice: PlanVoice) => {
    playerRef.current?.pause();
    if (playingKey === voice.key) {
      setPlayingKey(null);
      return;
    }
    setPlayingKey(null);
    setCardError(null);
    if (!sampleText.trim()) return;
    setLoadingKey(voice.key);
    try {
      const url = await fetchSample(voice.key);
      const player = new Audio(url);
      playerRef.current = player;
      player.onended = () => setPlayingKey(null);
      setPlayingKey(voice.key);
      await player.play();
    } catch (err) {
      setPlayingKey(null);
      setCardError(
        err instanceof Error
          ? `${voice.name}: ${err.message}`
          : `${voice.name} could not be played. Try again.`,
      );
    } finally {
      setLoadingKey(null);
    }
  };

  const playPreview = async () => {
    if (!sampleText.trim()) return;
    setPreviewing(true);
    setPreviewError(null);
    try {
      setAudioUrl(await fetchSample(chosenCard ? chosenCard.key : null));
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

  const spoken = normalizedSupported.filter((l): l is Lang =>
    ["te-IN", "hi-IN", "en-IN"].includes(l),
  );
  // The plan's voices that speak the first language themselves, by the gender asked for.
  const shown = planVoices.filter(
    (v) =>
      v.languages.includes(primaryLang) &&
      (genderFilter === "all" || v.gender === genderFilter),
  );
  const speakingFirst = planVoices.filter((v) =>
    v.languages.includes(primaryLang),
  ).length;

  // The engine and voices are set by Arohha from the voice picked here (voice_key).
  const voicePayload = JSON.stringify({
    ...(agent.voice_config ?? {}),
    gender: speaksAs,
    language_mode: languageMode,
    asr_language: languageMode === "STRICT" ? primaryLang : "auto",
    emotion,
    pace,
    barge_in: bargeIn,
    ambient_sound: ambientSound,
    ambient_volume: ambientVolume,
    ...(pickedKey ? { voice_key: pickedKey } : {}),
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

          <Section
            icon={<SpeakerHigh size={16} aria-hidden />}
            title="Voice"
            sub={`The voices your ${catalog.plan_name || "current"} plan offers. Play a few, then choose the one callers should hear.`}
          >
            {current ? (
              <div className="voice-now">
                <span className="faint">In use now</span>
                <strong>{current.name}</strong>
                <span className="faint">
                  {languagesLine(
                    currentCard ?? {
                      languages: [],
                      voice_names: current.voice_names,
                    },
                    spoken,
                  )}
                </span>
                {current.outside_india ? (
                  <span className="badge" data-tone="warn">
                    Hosted outside India
                  </span>
                ) : null}
                {current.on_plan ? null : (
                  <span className="faint" style={{ fontSize: 12.5 }}>
                    This voice is not one of your plan&apos;s voices. It
                    stays until you choose one below.
                  </span>
                )}
              </div>
            ) : null}

            <div className="spread" style={{ flexWrap: "wrap", gap: 10 }}>
              <span className="faint" style={{ fontSize: 13 }}>
                {speakingFirst === 1
                  ? `1 voice speaks ${LANG_LABEL[primaryLang]}.`
                  : `${speakingFirst} voices speak ${LANG_LABEL[primaryLang]}.`}{" "}
                Play uses the line under Hear it.
              </span>
              <div className="segmented" role="group" aria-label="Show voices">
                {(["all", "female", "male"] as const).map((g) => (
                  <button
                    key={g}
                    type="button"
                    aria-pressed={genderFilter === g}
                    onClick={() => setGenderFilter(g)}
                  >
                    {g === "all" ? "All" : GENDER_WORD[g]}
                  </button>
                ))}
              </div>
            </div>

            {shown.length === 0 ? (
              <p className="faint" style={{ margin: 0 }}>
                {speakingFirst === 0
                  ? `Your plan has no voice for ${LANG_LABEL[primaryLang]} yet. Arohha chooses the voices each plan offers; ask us to add one.`
                  : "No voice of this kind speaks this language on your plan. Show all voices."}
              </p>
            ) : (
              <div className="choice-grid voice-grid">
                {shown.map((v) => {
                  const chosen = v.key === chosenKey;
                  const inUse = v.key === current?.key;
                  const playing = playingKey === v.key;
                  const loading = loadingKey === v.key;
                  return (
                    <div
                      key={v.key}
                      className="choice voice-card"
                      data-chosen={chosen ? "true" : "false"}
                    >
                      <div className="spread" style={{ gap: 6 }}>
                        <strong>{v.name}</strong>
                        {inUse ? (
                          <span className="badge" data-tone="ok">
                            In use
                          </span>
                        ) : chosen ? (
                          <span className="badge" data-tone="accent">
                            Chosen
                          </span>
                        ) : null}
                      </div>
                      <span className="faint">
                        {[v.style, GENDER_WORD[v.gender]]
                          .filter(Boolean)
                          .join(" · ") || "\u00a0"}
                      </span>
                      <span className="faint" style={{ fontSize: 12.5 }}>
                        {languagesLine(v, spoken)}
                      </span>
                      {v.outside_india || v.clone ? (
                        <div className="cluster" style={{ gap: 6 }}>
                          {v.clone ? (
                            <span className="badge">Your own voice</span>
                          ) : null}
                          {v.outside_india ? (
                            <span className="badge" data-tone="warn">
                              Hosted outside India
                            </span>
                          ) : null}
                        </div>
                      ) : null}
                      <div className="cluster" style={{ gap: 8, marginTop: 6 }}>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={loading}
                          aria-label={`${playing ? "Stop" : "Play"} ${v.name}`}
                          onClick={() => void playCard(v)}
                        >
                          {playing ? (
                            <Stop size={13} weight="fill" aria-hidden />
                          ) : (
                            <Play size={13} weight="fill" aria-hidden />
                          )}
                          {loading ? "Loading..." : playing ? "Stop" : "Play"}
                        </button>
                        <button
                          type="button"
                          className={chosen ? "btn btn-sm btn-primary" : "btn btn-sm"}
                          aria-pressed={chosen}
                          onClick={() => setPickedKey(v.key)}
                        >
                          {chosen ? <Check size={13} weight="bold" aria-hidden /> : null}
                          {chosen ? "Chosen" : "Use this voice"}
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
            {cardError ? (
              <p className="text-bad" role="alert" style={{ margin: 0, fontSize: 12.5 }}>
                {cardError}
              </p>
            ) : null}
            {pickedKey && pickedKey !== current?.key && chosenCard ? (
              <p className="faint" style={{ margin: 0, fontSize: 13 }}>
                You chose <strong>{chosenCard.name}</strong>. Save to use it
                from the next call.
              </p>
            ) : null}
            {knownGender ? null : (
              <div className="field">
                <span id="speaks-as-label">
                  {agent.persona_name} speaks of itself as
                </span>
                <div
                  className="segmented"
                  role="group"
                  aria-labelledby="speaks-as-label"
                >
                  {(["female", "male"] as const).map((g) => (
                    <button
                      key={g}
                      type="button"
                      aria-pressed={gender === g}
                      onClick={() => setGender(g)}
                    >
                      {GENDER_WORD[g]}
                    </button>
                  ))}
                </div>
                <small className="faint">
                  This voice&apos;s gender is not known, and Hindi changes words
                  by gender.
                </small>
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
                Play your own line in the chosen voice, at the speed and
                background sound set on the left.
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
