"use client";

import { useEffect, useRef, useState } from "react";

import { VoiceTextarea } from "@/components/mic-input";
import type { CustomerAgent } from "@/lib/customer-api";

function defaultScript(brandName: string, persona: string, lang: "te-IN" | "hi-IN" | "en-IN"): string {
  if (lang === "te-IN") {
    return `నమస్కారం అండి! నేను ${brandName} నుంచి ${persona} మాట్లాడుతున్నాను. మా సేవలు మరియు అపాయింట్‌మెంట్ వివరాల కోసం ఎలా సహాయం చేయగలను?`;
  }
  if (lang === "hi-IN") {
    return `नमस्ते! मैं ${brandName} से ${persona} बोल रही हूँ। हमारी सेवाओं और अपॉइंटमेंट की जानकारी के लिए बताइए, मैं आपकी क्या मदद कर सकती हूँ?`;
  }
  return `Hello! I am ${persona} calling from ${brandName}. How can I help you with our services, pricing, or booking a slot today?`;
}

export function VoicePreviewClient({
  brandName,
  agents,
  initialAgentId,
}: {
  brandName: string;
  agents: CustomerAgent[];
  initialAgentId?: string;
}) {
  const initialAgent = agents.find((a) => a.agent_id === initialAgentId) ?? agents[0];
  const initialLang = (
    initialAgent?.primary_language === "hi-IN" || initialAgent?.primary_language === "en-IN"
      ? initialAgent.primary_language
      : "te-IN"
  ) as "te-IN" | "hi-IN" | "en-IN";

  const [agentId, setAgentId] = useState(initialAgent?.agent_id ?? "");
  const [language, setLanguage] = useState<"te-IN" | "hi-IN" | "en-IN">(initialLang);
  const [scriptText, setScriptText] = useState(() =>
    defaultScript(brandName, initialAgent?.persona_name ?? "Sri", initialLang),
  );
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [meta, setMeta] = useState<string | null>(null);
  const urlsRef = useRef<string[]>([]);

  useEffect(() => {
    const createdUrls = urlsRef.current;
    return () => {
      for (const u of createdUrls) URL.revokeObjectURL(u);
    };
  }, []);

  const selectedAgent = agents.find((a) => a.agent_id === agentId);

  const handleLanguageChange = (nextLang: "te-IN" | "hi-IN" | "en-IN") => {
    setLanguage(nextLang);
    setScriptText(defaultScript(brandName, selectedAgent?.persona_name ?? "Sri", nextLang));
  };

  const handleAgentChange = (nextId: string) => {
    setAgentId(nextId);
    const ag = agents.find((a) => a.agent_id === nextId);
    if (ag) {
      const nextLang = (
        ag.primary_language === "hi-IN" || ag.primary_language === "en-IN"
          ? ag.primary_language
          : "te-IN"
      ) as "te-IN" | "hi-IN" | "en-IN";
      setLanguage(nextLang);
      setScriptText(defaultScript(brandName, ag.persona_name, nextLang));
    }
  };

  const generateAudio = async () => {
    if (!scriptText.trim()) return;
    setLoading(true);
    setError(null);
    setMeta(null);
    try {
      const response = await fetch("/api/voice/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: scriptText.trim(),
          language,
          agent_id: agentId || undefined,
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
      if (secs || ttfb) {
        setMeta(`Audio length: ${secs ?? "?"}s • First audio: ${ttfb ?? "?"} ms`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not generate voice preview.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ display: "grid", gap: 14 }}>
      <div className="form-grid">
        {agents.length > 0 ? (
          <label className="field">
            <span>AI Agent to Preview</span>
            <select value={agentId} onChange={(e) => handleAgentChange(e.target.value)}>
              {agents.map((a) => (
                <option key={a.agent_id} value={a.agent_id}>
                  {a.name} ({a.persona_name} • {a.role})
                </option>
              ))}
            </select>
          </label>
        ) : null}
        <label className="field">
          <span>Preview Language</span>
          <select
            value={language}
            onChange={(e) => handleLanguageChange(e.target.value as "te-IN" | "hi-IN" | "en-IN")}
          >
            <option value="te-IN">Telugu (te-IN)</option>
            <option value="hi-IN">Hindi (hi-IN)</option>
            <option value="en-IN">Indian English (en-IN)</option>
          </select>
        </label>
      </div>

      <VoiceTextarea
        label="Type or Speak Any Custom Script / Greeting (up to 400 characters)"
        name="preview_script"
        rows={3}
        value={scriptText}
        onValueChange={setScriptText}
        defaultLang={language}
        hint="Speak via mic or paste any line from your sales pitch to hear how your plan's Sarvam voice sounds."
      />

      <div className="row" style={{ gap: 10, alignItems: "center" }}>
        <button
          type="button"
          className="btn btn-primary"
          onClick={generateAudio}
          disabled={loading || !scriptText.trim()}
        >
          {loading ? "Generating Audio..." : "Listen to Voice Preview"}
        </button>
        <button
          type="button"
          className="btn"
          onClick={() => handleLanguageChange(language)}
          disabled={loading}
        >
          Reset Sample Line
        </button>
      </div>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}

      {audioUrl ? (
        <div
          className="card"
          style={{ marginBottom: 0, background: "var(--surface-alt, #f8fafc)", display: "grid", gap: 8 }}
        >
          <strong style={{ fontSize: 14 }}>Voice Preview Output</strong>
          <audio controls autoPlay src={audioUrl} style={{ width: "100%" }} />
          {meta ? (
            <span className="mono muted" style={{ fontSize: 12 }}>
              {meta}
            </span>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
