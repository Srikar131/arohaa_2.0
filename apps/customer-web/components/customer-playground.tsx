"use client";

import { Room, RoomEvent, Track, type RemoteTrack } from "livekit-client";
import {
  ArrowRight,
  ChatText,
  Microphone,
  PaperPlaneRight,
  Phone,
  PhoneCall,
  PhoneDisconnect,
  SpeakerHigh,
  Warning,
} from "@phosphor-icons/react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { CustomerAgent } from "@/lib/customer-api";
import { languageName } from "@/lib/format";

type Phase = "idle" | "starting" | "live" | "ended";

interface StartedPlaygroundCall {
  livekit_url: string;
  token: string;
  room: string;
  call_id: string | null;
}

// One line from the voice worker's "transcript" data channel (apps/voice-orchestrator/call_session.py):
// caller and agent lines carry `speaker`, and system lines carry `kind` (ERROR, TURN, ENGINE).
interface TranscriptLine {
  speaker?: string;
  kind?: string;
  text?: string;
  language?: string;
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
          ? "The browser blocked the microphone. Allow microphone access for this site and try again."
          : /failed to fetch|networkerror|websocket|could not establish|signal connection/i.test(msg)
            ? "Could not reach the call server. Check your internet connection and try again."
            : msg,
      );
      setPhase("idle");
    }
  }, [selectedAgentId]);

  const playVoiceForTurn = useCallback(
    async (turnId: string, text: string, langCode: string) => {
      setTurns((prev) => prev.map((t) => (t.id === turnId ? { ...t, audioLoading: true } : t)));
      try {
        // The employee's saved voice, looked up by Arohha (engine and voice stay on the server).
        const response = await fetch("/api/voice/preview", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text, language: langCode, agent_id: activeAgent?.agent_id }),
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

  const speakerOf = (line: TranscriptLine): "agent" | "caller" | "system" => {
    const who = (line.speaker ?? "").toLowerCase();
    if (who === "agent" || who === "caller") return who;
    return "system";
  };
  const voiceId = activeAgent?.voice_config?.voices?.[activeAgent.primary_language];
  const voiceStem = voiceId?.split(/[_-]/)[0];
  // Sarvam voice ids start with the voice's name; other vendors' ids are codes.
  const sarvamVoice = (activeAgent?.voice_config?.tts_engine ?? "sarvam").startsWith("sarvam");
  const voiceName =
    activeAgent?.voice_config?.voice_name ??
    (!voiceStem
      ? "Plan default"
      : sarvamVoice
        ? voiceStem.replace(/^./, (c) => c.toUpperCase())
        : "Custom voice");
  const persona = activeAgent?.persona_name ?? "your employee";

  return (
    <section className="panel">
      <div className="panel-head" style={{ flexWrap: "wrap" }}>
        <div>
          <h2 className="panel-title">Test {persona}</h2>
          <p className="panel-sub">
            {activeAgent
              ? `${languageName(agentLang)}${agentMode === "AUTO" ? ", switches language" : " only"} · ${voiceName} voice · ${brandName}`
              : brandName}
          </p>
        </div>
        <div className="segmented" role="group" aria-label="How to test">
          <button type="button" aria-pressed={channel === "voice"} onClick={() => setChannel("voice")}>
            <Microphone size={14} aria-hidden /> Talk in browser
          </button>
          <button type="button" aria-pressed={channel === "chat"} onClick={() => setChannel("chat")}>
            <ChatText size={14} aria-hidden /> Type and listen
          </button>
        </div>
      </div>

      <div className="panel-body stack">
        <div className="spread" style={{ alignItems: "flex-end" }}>
          {agents.length > 1 ? (
            <label className="field" style={{ minWidth: 240, flex: "1 1 260px", maxWidth: 420 }}>
              <span>Employee</span>
              <select
                value={selectedAgentId}
                disabled={busy}
                onChange={(e) => setSelectedAgentId(e.target.value)}
              >
                {agents.map((a) => (
                  <option key={a.agent_id} value={a.agent_id}>
                    {a.persona_name}, {a.name} ({languageName(a.primary_language)})
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <p className="muted" style={{ fontSize: 13, maxWidth: "60ch" }}>
              Browser tests are free. Ringing your own phone uses starter credits, so you can hear exactly what a
              caller hears.
            </p>
          )}
          <button
            type="button"
            className="btn"
            disabled={!hasFacts || phoneCalling || busy}
            onClick={() => void callMyPhone()}
          >
            <PhoneCall size={16} aria-hidden />
            {phoneCalling
              ? "Ringing your phone..."
              : ownerMobile
                ? `Ring my phone (ending ${ownerMobile.slice(-4)})`
                : "Ring my phone"}
          </button>
        </div>

        {!hasFacts ? (
          <p className="notice" data-tone="warn">
            <Warning size={18} weight="fill" aria-hidden />
            <span>
              Add your services and prices in Business knowledge first. {persona} only speaks from verified facts.
            </span>
          </p>
        ) : null}

        <div role="status" aria-live="polite" aria-atomic="true">
          {phoneNotice ? (
            <p className="notice" data-tone={phoneNotice.ok ? "ok" : "bad"} style={{ margin: 0 }}>
              {phoneNotice.ok ? <PhoneCall size={18} weight="fill" aria-hidden /> : <Warning size={18} weight="fill" aria-hidden />}
              <span>{phoneNotice.text}</span>
            </p>
          ) : null}
        </div>

        {channel === "voice" ? (
          <div className="stack">
            <div
              className="inset spread"
              style={{ padding: "14px 16px", background: phase === "live" ? "var(--ok-soft)" : undefined }}
            >
              <div className="cluster" style={{ gap: 14 }}>
                <span className="mono tabular" style={{ fontSize: 22, fontWeight: 600, letterSpacing: "-0.02em" }}>
                  {formatClock(seconds)}
                </span>
                <span>
                  {phase === "live" ? (
                    <span className="live">On the call</span>
                  ) : (
                    <span className="live" data-off="true">
                      {phase === "starting" ? "Connecting" : phase === "ended" ? "Call ended" : "Ready"}
                    </span>
                  )}
                  <span className="muted" style={{ display: "block", fontSize: 12.5 }}>
                    {phase === "live"
                      ? `Speak naturally. You can interrupt ${persona} at any time.`
                      : "Allow the microphone when asked. Headphones give the cleanest test."}
                  </span>
                </span>
              </div>
              {phase === "live" ? (
                <button type="button" className="btn btn-danger" onClick={hangUp}>
                  <PhoneDisconnect size={16} weight="fill" aria-hidden /> Hang up
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={!hasFacts || phase === "starting"}
                  onClick={startCall}
                >
                  <Phone size={16} weight="fill" aria-hidden />
                  {phase === "starting" ? "Connecting..." : phase === "ended" ? "Call again" : "Start test call"}
                </button>
              )}
            </div>
            <audio ref={audioRef} autoPlay />

            {problem ? (
              <p className="notice" role="alert">
                <Warning size={18} weight="fill" aria-hidden />
                <span>{problem}</span>
              </p>
            ) : null}

            <div className="transcript" style={{ minHeight: 200, maxHeight: 380, overflowY: "auto", padding: 4 }} aria-live="polite">
              {lines.length === 0 ? (
                <p className="muted" style={{ fontSize: 13.5, padding: "48px 0", textAlign: "center" }}>
                  {phase === "starting"
                    ? `Connecting to ${persona}...`
                    : phase === "live"
                    ? `Connected. ${persona} will greet you first.`
                    : `The live transcript of your test appears here.`}
                </p>
              ) : (
                lines.map((line, i) => {
                  const who = speakerOf(line);
                  return who === "system" ? (
                    <div key={i} className="turn-system">
                      {line.text}
                    </div>
                  ) : (
                    <div key={i} className="turn" data-speaker={who}>
                      <div className="turn-bubble" lang={line.language || agentLang}>
                        {line.text}
                      </div>
                      <div className="turn-meta">{who === "agent" ? persona : "You"}</div>
                    </div>
                  );
                })
              )}
            </div>

            {phase === "ended" && callId ? (
              <div>
                <Link className="btn" href={`/portal/calls/${callId}`}>
                  Open the saved recording and transcript <ArrowRight size={14} aria-hidden />
                </Link>
              </div>
            ) : null}
          </div>
        ) : (
          <div className="stack">
            <div className="spread">
              <div className="cluster">
                {sampleQuestionsFor(chatLang).map((q) => (
                  <button key={q} type="button" className="btn btn-sm" lang={chatLang} onClick={() => setChatInput(q)}>
                    {q}
                  </button>
                ))}
              </div>
              <div className="cluster" style={{ gap: 12 }}>
                <label className="check" style={{ fontSize: 13 }}>
                  <input type="checkbox" checked={autoSpeak} onChange={(e) => setAutoSpeak(e.target.checked)} />
                  <span>Play replies aloud</span>
                </label>
                {turns.length > 0 ? (
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => setTurns([])}>
                    Clear
                  </button>
                ) : null}
              </div>
            </div>

            <div className="transcript" style={{ minHeight: 200, maxHeight: 420, overflowY: "auto", padding: 4 }}>
              {turns.length === 0 ? (
                <p className="muted" style={{ fontSize: 13.5, padding: "48px 0", textAlign: "center" }}>
                  Ask what a customer would ask. You will see the answer, hear it in {persona}&apos;s voice, and see
                  when a question is sent to you instead of being guessed.
                </p>
              ) : (
                turns.map((turn) => (
                  <div key={turn.id} className="stack-sm">
                    <div className="turn" data-speaker="caller">
                      <div className="turn-bubble" lang={turn.lang}>
                        {turn.userText}
                      </div>
                    </div>
                    {turn.error ? (
                      <p className="notice" role="alert" style={{ margin: 0 }}>
                        <Warning size={18} weight="fill" aria-hidden />
                        <span>{turn.error}</span>
                      </p>
                    ) : turn.reply ? (
                      (() => {
                        const replyText = turn.reply;
                        return (
                          <div className="turn" data-speaker="agent" data-flag={turn.escalated ? "escalated" : undefined}>
                            <div className="turn-bubble" lang={turn.lang}>
                              {replyText}
                            </div>
                            <div className="turn-meta">
                              <span>{persona}</span>
                              {turn.msFirst !== null && turn.msFirst !== undefined ? <span>{turn.msFirst} ms</span> : null}
                              {turn.escalated ? <span className="text-warn">Sent to Needs you</span> : null}
                              <button
                                type="button"
                                className="btn btn-ghost btn-sm"
                                style={{ height: 24, padding: "0 6px" }}
                                disabled={turn.audioLoading}
                                onClick={() => void playVoiceForTurn(turn.id, replyText, turn.lang)}
                              >
                                <SpeakerHigh size={13} aria-hidden />
                                {turn.audioLoading ? "Preparing audio..." : "Play"}
                              </button>
                            </div>
                            {turn.audioUrl ? (
                              <audio controls src={turn.audioUrl} style={{ width: "100%", height: 34 }} />
                            ) : null}
                          </div>
                        );
                      })()
                    ) : (
                      <div className="turn" data-speaker="agent">
                        <div className="turn-bubble muted">Checking verified facts...</div>
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>

            <form
              className="cluster"
              style={{ alignItems: "flex-end", flexWrap: "nowrap" }}
              onSubmit={(e) => {
                e.preventDefault();
                void sendChat();
              }}
            >
              <label className="field" style={{ flex: 1 }}>
                <span className="visually-hidden">Your question</span>
                <textarea
                  rows={2}
                  lang={chatLang}
                  value={chatInput}
                  onChange={(e) => setChatInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      void sendChat();
                    }
                  }}
                  placeholder={`Ask in ${languageName(chatLang)}`}
                  style={{ minHeight: 44 }}
                />
              </label>
              <button
                type="submit"
                className="btn btn-primary"
                style={{ height: 44 }}
                disabled={!hasFacts || chatSending || !chatInput.trim()}
              >
                <PaperPlaneRight size={16} weight="fill" aria-hidden />
                {chatSending ? "Asking..." : "Ask"}
              </button>
            </form>
          </div>
        )}
      </div>
    </section>
  );
}
