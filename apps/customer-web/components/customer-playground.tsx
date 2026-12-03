"use client";

import { Room, RoomEvent, Track, type RemoteTrack } from "livekit-client";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { CustomerAgent } from "@/lib/customer-api";
import { humanizeStatus } from "@/lib/format";

type Phase = "idle" | "starting" | "live" | "ended";

interface StartedPlaygroundCall {
  livekit_url: string;
  token: string;
  room: string;
  call_id: string | null;
}

interface TranscriptLine {
  kind: string;
  text?: string;
}

interface ChatTurn {
  id: string;
  userText: string;
  lang: string;
  reply?: string;
  model?: string;
  escalated?: boolean;
  msFirst?: number | null;
  error?: string;
  audioUrl?: string;
  audioLoading?: boolean;
}

const SAMPLE_QUESTIONS: Record<string, string[]> = {
  "te-IN": ["మీ సేవల ధరలు ఎంత అండి?", "మీరు ఏ టైమ్ నుండి ఏ టైమ్ వరకు ఉంటారు?"],
  "hi-IN": ["आपकी सेवाओं के दाम क्या हैं?", "आपका समय और पता क्या है?"],
  "en-IN": ["What are your service prices?", "What are your working hours and address?"],
};

function sampleQuestionsFor(code: string): string[] {
  return SAMPLE_QUESTIONS[code] ?? SAMPLE_QUESTIONS["en-IN"] ?? ["What are your service prices?"];
}

function firstSampleQuestion(code: string): string {
  return sampleQuestionsFor(code)[0] ?? "What are your service prices?";
}

function formatClock(totalSeconds: number): string {
  const mins = Math.floor(totalSeconds / 60);
  const secs = Math.floor(totalSeconds % 60);
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export function CustomerPlayground({
  brandName,
  hasFacts,
  agents,
  initialAgentId,
  ownerMobile,
}: {
  brandName: string;
  hasFacts: boolean;
  agents: CustomerAgent[];
  initialAgentId?: string;
  ownerMobile?: string;
}) {
  const defaultAgent =
    agents.find((a) => a.agent_id === initialAgentId) ??
    agents.find((a) => a.is_active) ??
    agents[0];

  const [selectedAgentId, setSelectedAgentId] = useState<string>(defaultAgent?.agent_id ?? "");
  const [channel, setChannel] = useState<"voice" | "chat">("voice");
  const [phoneCalling, setPhoneCalling] = useState(false);
  const [phoneNotice, setPhoneNotice] = useState<{ ok: boolean; text: string } | null>(null);

  const activeAgent = useMemo(
    () => agents.find((a) => a.agent_id === selectedAgentId),
    [agents, selectedAgentId],
  );
  const agentLang = activeAgent?.primary_language || "en-IN";
  const agentMode = activeAgent?.voice_config?.language_mode === "AUTO" ? "AUTO" : "STRICT";

  // Live WebRTC call state
  const [phase, setPhase] = useState<Phase>("idle");
  const [problem, setProblem] = useState<string | null>(null);
  const [lines, setLines] = useState<TranscriptLine[]>([]);
  const [callId, setCallId] = useState<string | null>(null);
  const [seconds, setSeconds] = useState(0);
  const roomRef = useRef<Room | null>(null);
  const audioRef = useRef<HTMLAudioElement>(null);

  // Text Chat + Voice Playback state
  const [chatLang, setChatLang] = useState<string>(agentLang);
  const [chatInput, setChatInput] = useState<string>(() => firstSampleQuestion(agentLang));
  const [chatSending, setChatSending] = useState(false);
  const [autoSpeak, setAutoSpeak] = useState(true);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const audioUrlsRef = useRef<string[]>([]);

  useEffect(() => {
    setChatLang(agentLang);
    setChatInput(firstSampleQuestion(agentLang));
  }, [agentLang]);

  useEffect(() => {
    if (phase !== "live") return;
    const started = Date.now();
    const timer = setInterval(() => setSeconds((Date.now() - started) / 1000), 500);
    return () => clearInterval(timer);
  }, [phase]);

  useEffect(
    () => () => {
      void roomRef.current?.disconnect();
      audioUrlsRef.current.forEach((url) => URL.revokeObjectURL(url));
    },
    [],
  );

  const hangUp = useCallback(() => void roomRef.current?.disconnect(), []);

  const startCall = useCallback(async () => {
    setPhase("starting");
    setProblem(null);
    setLines([]);
    setCallId(null);
    setSeconds(0);
    const live = new Room();
    roomRef.current = live;
    try {
      const response = await fetch("/api/playground/call", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ agent_id: selectedAgentId || null }),
      });
      const data = (await response.json().catch(() => null)) as
        | (StartedPlaygroundCall & { detail?: string; error?: string })
        | null;
      if (!response.ok || !data?.livekit_url || !data?.token) {
        throw new Error(data?.detail || data?.error || `Could not start call (HTTP ${response.status}).`);
      }
      setCallId(data.call_id ?? null);
      live.on(RoomEvent.TrackSubscribed, (track: RemoteTrack) => {
        if (track.kind === Track.Kind.Audio && audioRef.current) {
          track.attach(audioRef.current);
        }
      });
      live.on(RoomEvent.DataReceived, (payload: Uint8Array) => {
        try {
          const parsed = JSON.parse(new TextDecoder().decode(payload)) as TranscriptLine;
          if (parsed.kind === "ERROR" && parsed.text) {
            setProblem(parsed.text);
            return;
          }
          if (parsed.text) {
            setLines((prev) => [...prev, parsed]);
          }
        } catch {
          // Ignore non-JSON messages.
        }
      });
      live.on(RoomEvent.Disconnected, () => {
        setPhase((curr) => (curr === "live" ? "ended" : curr));
      });
      await live.connect(data.livekit_url, data.token);
      await live.localParticipant.setMicrophoneEnabled(true);
      await live.startAudio();
      setPhase("live");
    } catch (err) {
      await live.disconnect();
      const msg = err instanceof Error ? err.message : "Could not connect to Playground call.";
      setProblem(
        /permission|notallowed/i.test(msg)
          ? "Browser microphone permission was denied. Allow microphone access and try again."
          : msg,
      );
      setPhase("idle");
    }
  }, [selectedAgentId]);

  const playVoiceForTurn = useCallback(
    async (turnId: string, text: string, langCode: string) => {
      setTurns((prev) => prev.map((t) => (t.id === turnId ? { ...t, audioLoading: true } : t)));
      try {
        const speaker = activeAgent?.voice_config?.voices?.[langCode] ?? undefined;
        const response = await fetch("/api/voice/preview", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text, language: langCode, speaker }),
        });
        if (!response.ok) {
          throw new Error(`HTTP ${response.status}`);
        }
        const url = URL.createObjectURL(await response.blob());
        audioUrlsRef.current.push(url);
        setTurns((prev) => prev.map((t) => (t.id === turnId ? { ...t, audioUrl: url, audioLoading: false } : t)));
        const audio = new Audio(url);
        void audio.play().catch(() => undefined);
      } catch {
        setTurns((prev) => prev.map((t) => (t.id === turnId ? { ...t, audioLoading: false } : t)));
      }
    },
    [activeAgent],
  );

  const sendChat = useCallback(async () => {
    const trimmed = chatInput.trim();
    if (!trimmed || chatSending) return;
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    const history = turns.flatMap((t) => {
      const items: Array<{ role: "user" | "model"; text: string }> = [{ role: "user", text: t.userText }];
      if (t.reply) {
        items.push({ role: "model", text: t.reply });
      }
      return items;
    });
    setChatSending(true);
    setChatInput("");
    setTurns((prev) => [...prev, { id, userText: trimmed, lang: chatLang }]);
    try {
      const response = await fetch("/api/playground/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: trimmed,
          language: chatLang,
          agent_id: selectedAgentId || null,
          history,
        }),
      });
      const body = (await response.json().catch(() => null)) as
        | {
            detail?: string;
            model?: string;
            escalated?: boolean;
            spoken?: Array<{ text: string }>;
            model_output?: string;
            ms?: { first_checked?: number | null };
          }
        | null;
      if (!response.ok || !body) {
        throw new Error(body?.detail || `HTTP ${response.status}`);
      }
      const replyText =
        (body.spoken ?? []).map((s) => s.text).join(" ").trim() || body.model_output || "(empty reply)";
      setTurns((prev) =>
        prev.map((t) =>
          t.id === id
            ? {
                ...t,
                reply: replyText,
                model: body.model,
                escalated: body.escalated,
                msFirst: body.ms?.first_checked ?? null,
              }
            : t,
        ),
      );
      if (autoSpeak && replyText) {
        void playVoiceForTurn(id, replyText, chatLang);
      }
    } catch (err) {
      setTurns((prev) =>
        prev.map((t) => (t.id === id ? { ...t, error: err instanceof Error ? err.message : "Failed" } : t)),
      );
    } finally {
      setChatSending(false);
    }
  }, [chatInput, chatSending, chatLang, selectedAgentId, autoSpeak, playVoiceForTurn, turns]);

  const busy = phase === "starting" || phase === "live";

  const callMyPhone = useCallback(async () => {
    setPhoneCalling(true);
    setPhoneNotice(null);
    try {
      const response = await fetch("/api/playground/call-owner", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ agent_id: selectedAgentId || null }),
      });
      const body = (await response.json().catch(() => null)) as {
        detail?: string;
        error?: string;
        to_last4?: string;
      } | null;
      if (!response.ok) {
        throw new Error(body?.detail || body?.error || `HTTP ${response.status}`);
      }
      setPhoneNotice({
        ok: true,
        text: `Ringing your mobile ending in ${body?.to_last4 ?? "****"} now. Pick up to speak with your AI employee.`,
      });
    } catch (err) {
      setPhoneNotice({
        ok: false,
        text: err instanceof Error ? err.message : "Could not place test call.",
      });
    } finally {
      setPhoneCalling(false);
    }
  }, [selectedAgentId]);

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <section className="card" style={{ display: "grid", gap: 12 }}>
        <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
          <div style={{ minWidth: 260, flex: 1 }}>
            <label className="field">
              <span>Select AI Employee to Test ({brandName})</span>
              <select
                value={selectedAgentId}
                disabled={busy || agents.length === 0}
                onChange={(e) => setSelectedAgentId(e.target.value)}
              >
                {agents.length === 0 ? <option value="">Default Business Employee</option> : null}
                {agents.map((a) => (
                  <option key={a.agent_id} value={a.agent_id}>
                    {a.persona_name} — {a.name} ({a.primary_language}, {humanizeStatus(a.role)})
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="row" style={{ gap: 8, alignItems: "flex-end" }}>
            <button
              type="button"
              className="btn"
              disabled={!hasFacts || phoneCalling || busy}
              onClick={() => void callMyPhone()}
            >
              {phoneCalling
                ? "Dialing your phone…"
                : ownerMobile
                  ? `Call My Phone (${ownerMobile.slice(-4)})`
                  : "Call My Phone"}
            </button>
            <div className="segmented" role="group" aria-label="Playground Channel">
              <button type="button" aria-pressed={channel === "voice"} onClick={() => setChannel("voice")}>
                Live Browser Voice
              </button>
              <button type="button" aria-pressed={channel === "chat"} onClick={() => setChannel("chat")}>
                Text + Audio Rehearsal
              </button>
            </div>
          </div>
        </div>

        <div role="status" aria-live="polite" aria-atomic="true">
          {phoneNotice ? (
            <p className="notice" data-tone={phoneNotice.ok ? "ok" : "bad"} style={{ margin: 0 }}>
              {phoneNotice.text}
            </p>
          ) : null}
        </div>

        {activeAgent ? (
          <div className="row" style={{ gap: 8, flexWrap: "wrap", fontSize: 13 }}>
            <span className="badge" data-tone="ok">
              Language: {activeAgent.primary_language} ({agentMode === "STRICT" ? "Strict Script Lock" : "Auto"})
            </span>
            <span className="badge">Persona: {activeAgent.persona_name}</span>
            <span className="badge">
              Voice: {activeAgent.voice_config?.voices?.[activeAgent.primary_language] ?? "Plan Default"}
            </span>
            <span className="muted">
              Browser rehearsal runs free at ₹0.00; Call My Phone works 24×7 once KYC or call forwarding is verified (external customer calls default to 09:00–21:00 IST).
            </span>
          </div>
        ) : null}
      </section>

      {channel === "voice" ? (
        <section className="card" style={{ display: "grid", gap: 12 }}>
          <div className="row" style={{ gap: 12, alignItems: "center", flexWrap: "wrap" }}>
            {phase === "live" ? (
              <button type="button" className="btn" style={{ borderColor: "#dc2626", color: "#dc2626" }} onClick={hangUp}>
                Hang Up Call
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-primary"
                disabled={!hasFacts || phase === "starting"}
                onClick={startCall}
              >
                {phase === "starting" ? "Connecting Browser Call…" : phase === "ended" ? "Test Call Again" : "Start Live Test Call"}
              </button>
            )}
            <span className="mono" style={{ fontSize: 15, fontWeight: 600 }}>
              {formatClock(seconds)}
            </span>
            <span className="badge" data-tone={phase === "live" ? "ok" : undefined}>
              {phase === "live" ? "Live" : phase === "starting" ? "Connecting" : phase === "ended" ? "Ended" : "Ready"}
            </span>
          </div>
          <audio ref={audioRef} autoPlay />

          {problem ? (
            <p className="notice" role="alert">
              {problem}
            </p>
          ) : null}

          <div
            style={{
              minHeight: 220,
              maxHeight: 360,
              overflowY: "auto",
              padding: 12,
              borderRadius: 8,
              border: "1px solid var(--border)",
              background: "var(--page)",
              display: "grid",
              gap: 8,
            }}
          >
            {lines.length === 0 ? (
              <p className="muted" style={{ margin: 0 }}>
                {phase === "live" || phase === "starting"
                  ? "Connected. Wait for your AI agent to greet you, then speak into your microphone…"
                  : "Press Start Live Test Call and allow microphone access. Use headphones for the clearest barge-in testing."}
              </p>
            ) : (
              lines.map((line, i) => (
                <div key={i} style={{ fontSize: 14 }}>
                  <span className="mono muted" style={{ fontSize: 12, marginRight: 8 }}>
                    [{line.kind}]
                  </span>
                  <span lang={agentLang}>{line.text}</span>
                </div>
              ))
            )}
          </div>

          {phase === "ended" && callId ? (
            <div>
              <Link className="btn" href={`/portal/calls/${callId}`}>
                View Saved Recording &amp; Transcript →
              </Link>
            </div>
          ) : null}
        </section>
      ) : (
        <section className="card" style={{ display: "grid", gap: 12 }}>
          <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
            <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
              {sampleQuestionsFor(chatLang).map((q) => (
                <button key={q} type="button" className="btn" onClick={() => setChatInput(q)}>
                  {q}
                </button>
              ))}
            </div>
            <div className="row" style={{ gap: 10, alignItems: "center" }}>
              {turns.length > 0 ? (
                <button type="button" className="btn" onClick={() => setTurns([])}>
                  New Chat
                </button>
              ) : null}
              <label className="row" style={{ gap: 6, fontSize: 13 }}>
                <input type="checkbox" checked={autoSpeak} onChange={(e) => setAutoSpeak(e.target.checked)} />
                <span>Auto-play voice</span>
              </label>
            </div>
          </div>

          <div
            style={{
              minHeight: 220,
              maxHeight: 360,
              overflowY: "auto",
              padding: 12,
              borderRadius: 8,
              border: "1px solid var(--border)",
              background: "var(--page)",
              display: "grid",
              gap: 10,
            }}
          >
            {turns.length === 0 ? (
              <p className="muted" style={{ margin: 0 }}>
                Ask a customer question below to test your agent&apos;s facts, Zero-Guess policy, and native {chatLang}{" "}
                script &amp; Sarvam voice.
              </p>
            ) : (
              turns.map((turn) => (
                <div key={turn.id} className="card" style={{ marginBottom: 0, display: "grid", gap: 6 }}>
                  <div>
                    <span className="muted" style={{ fontSize: 12 }}>
                      Caller ({turn.lang}):{" "}
                    </span>
                    <span lang={turn.lang}>{turn.userText}</span>
                  </div>
                  {turn.error ? (
                    <p className="notice" role="alert" style={{ margin: 0 }}>
                      {turn.error}
                    </p>
                  ) : turn.reply ? (
                    (() => {
                      const replyText = turn.reply;
                      return (
                        <>
                          <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 6 }}>
                            <span className="muted" style={{ fontSize: 12 }}>
                              Agent reply{turn.msFirst !== null && turn.msFirst !== undefined ? ` · ${turn.msFirst} ms` : ""}
                              {turn.escalated ? " · Escalated to Needs You" : ""}
                            </span>
                            <button
                              type="button"
                              className="btn"
                              disabled={turn.audioLoading}
                              onClick={() => void playVoiceForTurn(turn.id, replyText, turn.lang)}
                            >
                              {turn.audioLoading ? "Generating Audio…" : "▶ Play Audio"}
                            </button>
                          </div>
                          <div lang={turn.lang} style={{ fontWeight: 500 }}>
                            {replyText}
                          </div>
                          {turn.audioUrl ? <audio controls src={turn.audioUrl} style={{ width: "100%", height: 34 }} /> : null}
                        </>
                      );
                    })()
                  ) : (
                    <span className="muted">Generating verified answer…</span>
                  )}
                </div>
              ))
            )}
          </div>

          <div className="row" style={{ gap: 8, alignItems: "flex-end" }}>
            <textarea
              rows={2}
              lang={chatLang}
              value={chatInput}
              onChange={(e) => setChatInput(e.target.value)}
              placeholder={`Ask a question in ${chatLang}…`}
              style={{
                flex: 1,
                padding: "8px 12px",
                borderRadius: 8,
                border: "1px solid var(--border)",
                background: "var(--page)",
                color: "var(--text)",
              }}
            />
            <button
              type="button"
              className="btn btn-primary"
              disabled={!hasFacts || chatSending || !chatInput.trim()}
              onClick={() => void sendChat()}
            >
              {chatSending ? "Testing…" : "Send & Test"}
            </button>
          </div>
        </section>
      )}
    </div>
  );
}
