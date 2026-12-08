"use client";

import { Microphone, Stop } from "@phosphor-icons/react";
import { useEffect, useRef, useState } from "react";

interface SpeechAlternative {
  transcript?: string;
}

interface SpeechResultItem {
  isFinal?: boolean;
  0?: SpeechAlternative;
}

interface SpeechRecognitionEventLike {
  resultIndex?: number;
  results: ArrayLike<SpeechResultItem>;
}

interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: { error?: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
}

type SpeechCtor = new () => SpeechRecognitionLike;

function getSpeechRecognitionCtor(): SpeechCtor | null {
  if (typeof window === "undefined") return null;
  const win = window as unknown as {
    SpeechRecognition?: SpeechCtor;
    webkitSpeechRecognition?: SpeechCtor;
  };
  return win.SpeechRecognition ?? win.webkitSpeechRecognition ?? null;
}

export function VoiceTextarea({
  label,
  name,
  defaultValue = "",
  value: controlledValue,
  onValueChange,
  rows = 3,
  placeholder,
  required,
  hint,
  defaultLang = "en-IN",
  appendSeparator = " ",
}: {
  label: string;
  name: string;
  defaultValue?: string;
  value?: string;
  onValueChange?: (next: string) => void;
  rows?: number;
  placeholder?: string;
  required?: boolean;
  hint?: string;
  defaultLang?: "en-IN" | "hi-IN" | "te-IN";
  appendSeparator?: string;
}) {
  const [internalValue, setInternalValue] = useState(defaultValue);
  const currentValue = controlledValue !== undefined ? controlledValue : internalValue;
  const currentRef = useRef(currentValue);
  currentRef.current = currentValue;

  const setValue = (next: string) => {
    if (controlledValue === undefined) {
      setInternalValue(next);
    }
    onValueChange?.(next);
  };

  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");
  const [lang, setLang] = useState<"en-IN" | "hi-IN" | "te-IN">(defaultLang);
  const [micNote, setMicNote] = useState<string | null>(null);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);

  useEffect(() => {
    if (!listening) {
      setLang(defaultLang);
    }
  }, [defaultLang, listening]);

  useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
    };
  }, []);

  const toggleMic = () => {
    if (listening) {
      recognitionRef.current?.stop();
      setListening(false);
      setInterim("");
      return;
    }
    const Ctor = getSpeechRecognitionCtor();
    if (!Ctor) {
      setMicNote("Voice dictation is supported in Chrome / Edge browsers over localhost or HTTPS.");
      return;
    }
    setMicNote(null);
    const rec = new Ctor();
    rec.lang = lang;
    rec.continuous = true;
    rec.interimResults = true;
    rec.onresult = (event) => {
      let finalized = "";
      let liveText = "";
      const startIdx = event.resultIndex ?? 0;
      for (let i = startIdx; i < event.results.length; i += 1) {
        const res = event.results[i];
        const piece = res?.[0]?.transcript?.trim() ?? "";
        if (!piece) continue;
        if (res?.isFinal) {
          finalized = finalized ? `${finalized} ${piece}` : piece;
        } else {
          liveText = liveText ? `${liveText} ${piece}` : piece;
        }
      }
      setInterim(liveText);
      if (finalized) {
        const prev = currentRef.current.trimEnd();
        const combined = prev ? `${prev}${appendSeparator}${finalized}` : finalized;
        setValue(combined);
      }
    };
    rec.onerror = (err) => {
      const code = err?.error ?? "unknown";
      setMicNote(
        code === "not-allowed"
          ? "Microphone permission denied. Allow microphone access in your browser."
          : `Microphone error: ${code}`,
      );
      setListening(false);
      setInterim("");
    };
    rec.onend = () => {
      setListening(false);
      setInterim("");
    };
    recognitionRef.current = rec;
    try {
      rec.start();
      setListening(true);
    } catch {
      setMicNote("Could not start microphone dictation.");
      setListening(false);
    }
  };

  return (
    <div className="field">
      <div className="spread" style={{ gap: 8 }}>
        <span>{label}</span>
        <div className="cluster" style={{ gap: 6 }}>
          <select
            aria-label={`${label} voice language`}
            value={lang}
            onChange={(e) => setLang(e.target.value as "en-IN" | "hi-IN" | "te-IN")}
            disabled={listening}
            style={{ width: "auto", minHeight: 30, height: 30, fontSize: 12.5, paddingTop: 4, paddingBottom: 4 }}
          >
            <option value="en-IN">Dictate in English</option>
            <option value="hi-IN">Dictate in Hindi</option>
            <option value="te-IN">Dictate in Telugu</option>
          </select>
          <button
            type="button"
            className={listening ? "btn btn-sm btn-primary" : "btn btn-sm"}
            onClick={toggleMic}
            aria-pressed={listening}
          >
            {listening ? <Stop size={14} weight="fill" aria-hidden /> : <Microphone size={14} aria-hidden />}
            {listening ? "Stop" : "Speak"}
          </button>
        </div>
      </div>
      <textarea
        name={name}
        rows={rows}
        lang={lang}
        value={currentValue}
        onChange={(e) => setValue(e.target.value)}
        placeholder={placeholder}
        required={required}
      />
      {interim ? (
        <small className="muted" style={{ fontSize: 12 }}>
          Hearing: &ldquo;{interim}&rdquo;
        </small>
      ) : null}
      {micNote ? (
        <small role="alert" style={{ color: "var(--bad, #b91c1c)", fontSize: 12 }}>
          {micNote}
        </small>
      ) : null}
      {hint ? (
        <small className="muted" style={{ fontSize: 12 }}>
          {hint}
        </small>
      ) : null}
    </div>
  );
}
