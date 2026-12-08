"use client";

import {
  ArrowRight,
  ChatCircleText,
  Microphone,
  PaperPlaneRight,
  PhoneDisconnect,
  PhoneOutgoing,
  SpeakerHigh,
} from "@phosphor-icons/react";
import { Room, RoomEvent, Track, type RemoteTrack } from "livekit-client";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { EmployeeBrief, type LastTest } from "@/components/employee-brief";
import { EngineForm, type CallChoice } from "@/components/engine-form";
import { groupTurns, TurnBlock } from "@/components/transcript";
import { Badge, Notice, readJson } from "@/components/ui-client";
import { clock, duration, language, rupees } from "@/lib/format";
import {
  LAB_ROLES,
  presetEmployee,
  STANDARD_VOICES,
  sandboxPayload as toSandboxPayload,
  testTranscript,
  type LabEmployee,
  type LabLanguage,
} from "@/lib/lab-employee";
import type {
  AskResult,
  LabOptions,
  SpokenEntry,
  StartedCall,
  Tenant,
  TenantAgentSummary,
  TranscriptEntry,
} from "@/lib/types";

type Phase = "idle" | "starting" | "live" | "ended";
type PlaygroundMode = "sandbox" | "tenant";
type TestChannel = "voice" | "chat";

const PHASE_LABEL: Record<Phase, string> = {
  idle: "Ready",
  starting: "Connecting",
  live: "On the call",
  ended: "Call ended",
};

const SAMPLE_QUESTIONS: Record<string, string[]> = {
  "en-IN": ["How much is a general consultation?", "What are your clinic hours?"],
  "hi-IN": ["General consultation की fees कितनी है?", "क्लिनिक कितने बजे खुलता है?"],
  "te-IN": ["General consultation ఫీజు ఎంత అండి?", "క్లినిక్ ఏ టైమ్ నుండి ఏ టైమ్ వరకు ఉంటుంది?"],
};

function sampleQuestionsFor(code: string): string[] {
  return SAMPLE_QUESTIONS[code] ?? SAMPLE_QUESTIONS["en-IN"] ?? ["How much is a general consultation?"];
}

function firstSampleQuestion(code: string): string {
  return sampleQuestionsFor(code)[0] ?? "How much is a general consultation?";
}

interface ChatExchange {
  id: string;
  userText: string;
  lang: string;
  result?: AskResult;
  error?: string;
  audioUrl?: string;
  audioState?: "idle" | "loading" | "ready" | "error";
}

/** Shows the microphone's level on the bar, without going through React. Returns how to stop. */
function watchLevel(track: MediaStreamTrack, bar: HTMLElement): () => void {
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  analyser.fftSize = 512;
  context.createMediaStreamSource(new MediaStream([track])).connect(analyser);
  const samples = new Uint8Array(analyser.fftSize);
  let frame = 0;
  const tick = () => {
    analyser.getByteTimeDomainData(samples);
    let peak = 0;
    for (const sample of samples) peak = Math.max(peak, Math.abs(sample - 128));
    bar.style.transform = `scaleX(${Math.min(1, (peak / 128) * 1.6)})`;
    frame = requestAnimationFrame(tick);
  };
  frame = requestAnimationFrame(tick);
  return () => {
    cancelAnimationFrame(frame);
    bar.style.transform = "scaleX(0)";
    void context.close();
  };
}

export function LiveCall({
  options,
  tenants,
  fixedMode,
  initialTenant,
  initialAgentId,
}: {
  options: LabOptions;
  tenants: Tenant[];
  fixedMode?: PlaygroundMode;
  /** The business to start on (its slug), when a page names one, as the AI employees page's Test does. */
  initialTenant?: string;
  /** The employee of that business to start on. */
  initialAgentId?: string;
}) {
  const firstReady = tenants.find((tenant) => tenant.active_fact_version !== null);
  const named = tenants.find((tenant) => tenant.slug === initialTenant);
  const [mode, setMode] = useState<PlaygroundMode>(fixedMode ?? "sandbox");
  const [channel, setChannel] = useState<TestChannel>("voice");
  const [choice, setChoice] = useState<CallChoice>({
    tenant: (named ?? firstReady)?.slug ?? "",
    agentId: "",
    engine: options.defaults,
  });
  // Chosen once, when the named business's employees first load; after that the first one is.
  const wantedAgent = useRef(initialAgentId);

  // Sandbox configuration: the test employee, built from a brief above or edited in the form.
  const [employee, setEmployee] = useState<LabEmployee>(() => presetEmployee("te-IN"));
  const [sandboxDirty, setSandboxDirty] = useState(false);
  // What a caller of the built employee might say, for the chat.
  const [labQuestions, setLabQuestions] = useState<string[]>([]);
  const [sandboxPhone, setSandboxPhone] = useState<string>("");
  const sandboxLang = employee.primary_language;
  const sandboxLangMode = employee.language_mode;

  // Tenant simulator state
  const [agents, setAgents] = useState<TenantAgentSummary[]>([]);
  const [loadingAgents, setLoadingAgents] = useState(false);
  const [meterBilling, setMeterBilling] = useState(false);
  const [walletBalances, setWalletBalances] = useState<Record<string, number>>(() =>
    Object.fromEntries(tenants.map((t) => [t.tenant_id, t.wallet_balance_paise ?? 0])),
  );
  const [crediting, setCrediting] = useState(false);
  const [creditNotice, setCreditNotice] = useState<{ ok: boolean; text: string } | null>(null);

  // Voice call state
  const [phase, setPhase] = useState<Phase>("idle");
  const [problem, setProblem] = useState<string | null>(null);
  const [entries, setEntries] = useState<TranscriptEntry[]>([]);
  const [callId, setCallId] = useState<string | null>(null);
  const [seconds, setSeconds] = useState(0);
  const [ringing, setRinging] = useState(false);
  const [rang, setRang] = useState<{ ok: boolean; text: string } | null>(null);

  // Interactive text + audio chat state
  const [chatLang, setChatLang] = useState<string>("te-IN");
  const [chatInput, setChatInput] = useState<string>(() => firstSampleQuestion("te-IN"));
  const [chatSending, setChatSending] = useState(false);
  const [autoPlayChatAudio, setAutoPlayChatAudio] = useState(true);
  const [exchanges, setExchanges] = useState<ChatExchange[]>([]);

  const room = useRef<Room | null>(null);
  const speaker = useRef<HTMLAudioElement>(null);
  const meter = useRef<HTMLSpanElement>(null);
  const stopMeter = useRef<(() => void) | null>(null);
  const log = useRef<HTMLDivElement>(null);
  const chatAudioUrls = useRef<string[]>([]);
  const turns = useMemo(() => groupTurns(entries), [entries]);

  const applyAgentSettings = useCallback(
    (agent: TenantAgentSummary | undefined) => {
      if (!agent) return;
      const vc = (agent.voice_config ?? {}) as Record<string, unknown>;
      const langMode = vc.language_mode === "AUTO" ? "AUTO" : "STRICT";
      const vcVoices = (vc.voices && typeof vc.voices === "object" ? vc.voices : {}) as Record<string, string>;
      setChoice((current) => ({
        ...current,
        agentId: agent.agent_id,
        engine: {
          ...current.engine,
          asr_language: langMode === "STRICT" ? agent.primary_language : "auto",
          redetect_language: langMode === "AUTO",
          voices: { ...current.engine.voices, ...vcVoices },
        },
      }));
      const targetLang = agent.primary_language || "en-IN";
      setChatLang(targetLang);
      setChatInput(firstSampleQuestion(targetLang));
    },
    [],
  );

  // Load agents whenever selected tenant changes in tenant mode
  useEffect(() => {
    if (mode !== "tenant" || !choice.tenant) {
      setAgents([]);
      return;
    }
    let active = true;
    setLoadingAgents(true);
    fetch(`/api/tenants/${encodeURIComponent(choice.tenant)}/agents`)
      .then((res) => res.json() as Promise<{ agents?: TenantAgentSummary[] }>)
      .then((body) => {
        if (!active) return;
        const list = Array.isArray(body.agents) ? body.agents : [];
        setAgents(list);
        const wanted = list.find((agent) => agent.agent_id === wantedAgent.current);
        wantedAgent.current = undefined;
        if (list.length > 0) {
          applyAgentSettings(wanted ?? list[0]);
        }
      })
      .catch(() => {
        if (active) setAgents([]);
      })
      .finally(() => {
        if (active) setLoadingAgents(false);
      });
    return () => {
      active = false;
    };
  }, [mode, choice.tenant, applyAgentSettings]);

  // Sync Sandbox ASR lock with sandbox language & mode when in sandbox mode
  useEffect(() => {
    if (mode !== "sandbox") return;
    setChoice((current) => ({
      ...current,
      engine: {
        ...current.engine,
        asr_language: sandboxLangMode === "STRICT" ? sandboxLang : "auto",
        redetect_language: sandboxLangMode === "AUTO",
      },
    }));
    setChatLang(sandboxLang);
  }, [mode, sandboxLang, sandboxLangMode]);

  // The chat box starts with something a caller of this employee might say.
  useEffect(() => {
    if (mode !== "sandbox") return;
    setChatInput(labQuestions[0] ?? firstSampleQuestion(sandboxLang));
  }, [mode, sandboxLang, labQuestions]);

  useEffect(() => {
    if (phase !== "live") return;
    const started = Date.now();
    const timer = setInterval(() => setSeconds((Date.now() - started) / 1000), 500);
    return () => clearInterval(timer);
  }, [phase]);

  useEffect(() => {
    log.current?.scrollTo({ top: log.current.scrollHeight });
  }, [entries, exchanges]);

  useEffect(
    () => () => {
      stopMeter.current?.();
      void room.current?.disconnect();
      chatAudioUrls.current.forEach((url) => URL.revokeObjectURL(url));
    },
    [],
  );

  const selectedAgent = useMemo(
    () => agents.find((a) => a.agent_id === choice.agentId),
    [agents, choice.agentId],
  );
  const selectedTenant = useMemo(
    () => tenants.find((t) => t.slug === choice.tenant),
    [tenants, choice.tenant],
  );
  const liveWalletPaise = selectedTenant
    ? (walletBalances[selectedTenant.tenant_id] ?? selectedTenant.wallet_balance_paise ?? 0)
    : 0;

  const sandboxAgentCalls = employee.agent_role !== "INBOUND_RECEPTIONIST";
  const sandboxPayload = useMemo(() => toSandboxPayload(employee), [employee]);

  /** A change typed into the form. Once the form is edited, a language switch keeps the text. */
  const edit = useCallback((patch: Partial<LabEmployee>) => {
    setEmployee((current) => ({ ...current, ...patch }));
    setSandboxDirty(true);
  }, []);

  /** Put a built, changed or kept employee in the form, with a voice of its gender. */
  const applyEmployee = useCallback(
    (next: LabEmployee, questions: string[]) => {
      if (next.gender !== employee.gender) {
        // Only Sarvam's standard voices are switched; a cloned or other engine's voice is the founder's pick.
        setChoice((current) =>
          (current.engine.tts_engine ?? "sarvam") === "sarvam"
            ? {
                ...current,
                engine: { ...current.engine, voices: { ...current.engine.voices, ...STANDARD_VOICES[next.gender] } },
              }
            : current,
        );
      }
      setEmployee(next);
      setSandboxDirty(true);
      setLabQuestions(questions);
    },
    [employee.gender],
  );

  /** What the founder just heard, for the model to read when they ask for a change. */
  const lastTest = useMemo<LastTest | null>(() => {
    if (channel === "voice") {
      const spoken = entries.filter((entry): entry is SpokenEntry => entry.speaker !== "system");
      if (spoken.length === 0) return null;
      return { label: `the browser call, ${clock(seconds)}`, text: testTranscript(spoken) };
    }
    const answered = exchanges.filter((exchange) => exchange.result);
    if (answered.length === 0) return null;
    return {
      label: `the chat, ${answered.length} ${answered.length === 1 ? "question" : "questions"}`,
      text: testTranscript(
        answered.flatMap((exchange) => [
          { speaker: "caller" as const, text: exchange.userText },
          { speaker: "agent" as const, text: exchange.result?.spoken.map((part) => part.text).join(" ") ?? "" },
        ]),
      ),
    };
  }, [channel, entries, exchanges, seconds]);

  const hangUp = useCallback(() => void room.current?.disconnect(), []);

  const start = useCallback(async () => {
    setPhase("starting");
    setProblem(null);
    setEntries([]);
    setCallId(null);
    setSeconds(0);
    const live = new Room();
    room.current = live;
    try {
      const requestBody =
        mode === "sandbox"
          ? {
              sandbox: sandboxPayload,
              ...choice.engine,
              meter_billing: false,
            }
          : {
              tenant: choice.tenant,
              agent_id: choice.agentId || undefined,
              ...choice.engine,
              meter_billing: meterBilling,
            };

      const call = await readJson<StartedCall>(
        await fetch("/api/call/start", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify(requestBody),
        }),
      );
      setCallId(call.call_id);
      live.on(RoomEvent.TrackSubscribed, (track: RemoteTrack) => {
        if (track.kind === Track.Kind.Audio && speaker.current) track.attach(speaker.current);
      });
      live.on(RoomEvent.DataReceived, (payload: Uint8Array) => {
        try {
          const entry = JSON.parse(new TextDecoder().decode(payload)) as TranscriptEntry;
          if (entry.kind === "ERROR" && "text" in entry && typeof entry.text === "string") {
            setProblem(entry.text);
            return;
          }
          setEntries((previous) => [...previous, entry]);
        } catch {
          // Ignore non-JSON payloads.
        }
      });
      live.on(RoomEvent.Disconnected, () => {
        stopMeter.current?.();
        stopMeter.current = null;
        setPhase((current) => (current === "live" ? "ended" : current));
      });
      await live.connect(call.livekit_url, call.token);
      await live.localParticipant.setMicrophoneEnabled(true);
      await live.startAudio();
      const microphone = live.localParticipant.getTrackPublication(Track.Source.Microphone)?.track;
      if (microphone && meter.current) {
        stopMeter.current = watchLevel(microphone.mediaStreamTrack, meter.current);
      }
      setPhase("live");
    } catch (error) {
      await live.disconnect();
      const message = error instanceof Error ? error.message : "The call could not be started.";
      setProblem(
        /permission|notallowed/i.test(message)
          ? "The browser did not allow the microphone. Allow it for this page and start again."
          : /could not establish|signal|websocket/i.test(message)
            ? "The call server did not answer. Is the tunnel or LiveKit container running?"
            : message,
      );
      setPhase("idle");
    }
  }, [mode, sandboxPayload, choice, meterBilling]);

  const callOwner = useCallback(async () => {
    setRinging(true);
    setRang(null);
    try {
      const requestBody =
        mode === "sandbox"
          ? {
              mode: "sandbox",
              sandbox: sandboxPayload,
              phone_e164: sandboxPhone.trim(),
              ...choice.engine,
            }
          : {
              tenant: choice.tenant,
              agent_id: choice.agentId || undefined,
              meter_billing: meterBilling,
              ...choice.engine,
            };
      const placed = await readJson<{ to_last4: string | null }>(
        await fetch("/api/call/owner", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify(requestBody),
        }),
      );
      setRang({
        ok: true,
        text: `Placed call to the number ending ${placed.to_last4}. ${
          mode === "sandbox" ? "Runs unmetered in Sandbox mode." : "Appears under Calls when it ends."
        }`,
      });
    } catch (error) {
      setRang({ ok: false, text: error instanceof Error ? error.message : "The call could not be placed." });
    }
    setRinging(false);
  }, [mode, sandboxPayload, sandboxPhone, choice, meterBilling]);

  const addWalletCredit = useCallback(
    async (amountInr: number) => {
      if (!selectedTenant || crediting) return;
      setCrediting(true);
      setCreditNotice(null);
      try {
        const res = await readJson<{ wallet_balance_paise: number }>(
          await fetch(`/api/tenants/${encodeURIComponent(selectedTenant.slug)}/credit`, {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({ tenant_id: selectedTenant.tenant_id, amount_inr: amountInr }),
          }),
        );
        setWalletBalances((prev) => ({
          ...prev,
          [selectedTenant.tenant_id]: res.wallet_balance_paise,
        }));
        setCreditNotice({
          ok: true,
          text: `Added ₹${amountInr}. New balance: ${rupees(res.wallet_balance_paise)}.`,
        });
      } catch (error) {
        setCreditNotice({
          ok: false,
          text: error instanceof Error ? error.message : "Could not credit tenant wallet.",
        });
      } finally {
        setCrediting(false);
      }
    },
    [selectedTenant, crediting],
  );

  const speakExchange = useCallback(
    async (exchangeId: string, textToSpeak: string, langCode: string) => {
      setExchanges((prev) => prev.map((ex) => (ex.id === exchangeId ? { ...ex, audioState: "loading" } : ex)));
      try {
        const ttsId = choice.engine.tts_engine ?? "sarvam";
        const speakerId = choice.engine.voices[langCode] || choice.engine.voices["en-IN"] || "";
        const response = await fetch("/api/lab/speak", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({
            text: textToSpeak,
            language: langCode,
            speaker: speakerId,
            engine: ttsId,
            pace: choice.engine.pace ?? 1.0,
          }),
        });
        if (!response.ok) {
          throw new Error(`HTTP ${response.status}`);
        }
        const url = URL.createObjectURL(await response.blob());
        chatAudioUrls.current.push(url);
        setExchanges((prev) =>
          prev.map((ex) => (ex.id === exchangeId ? { ...ex, audioUrl: url, audioState: "ready" } : ex)),
        );
        const audio = new Audio(url);
        void audio.play().catch(() => undefined);
      } catch {
        setExchanges((prev) => prev.map((ex) => (ex.id === exchangeId ? { ...ex, audioState: "error" } : ex)));
      }
    },
    [choice.engine],
  );

  const sendChat = useCallback(async () => {
    const trimmed = chatInput.trim();
    if (!trimmed || chatSending) return;
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    setChatSending(true);
    setChatInput("");
    setExchanges((prev) => [...prev, { id, userText: trimmed, lang: chatLang, audioState: "idle" }]);

    try {
      const selectedVc = (selectedAgent?.voice_config ?? {}) as Record<string, unknown>;
      const enforceStrict =
        mode === "sandbox" ? sandboxLangMode === "STRICT" : selectedVc.language_mode !== "AUTO";
      const payload =
        mode === "sandbox"
          ? {
              sandbox: sandboxPayload,
              text: trimmed,
              language: chatLang,
              llm_model: choice.engine.llm_model,
              enforce_agent_language: enforceStrict,
            }
          : {
              tenant: choice.tenant,
              agent_id: choice.agentId || undefined,
              text: trimmed,
              language: chatLang,
              llm_model: choice.engine.llm_model,
              enforce_agent_language: enforceStrict,
            };
      const result = await readJson<AskResult>(
        await fetch("/api/lab/ask", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify(payload),
        }),
      );
      setExchanges((prev) => prev.map((ex) => (ex.id === id ? { ...ex, result } : ex)));
      const spokenText = result.spoken.map((s) => s.text).join(" ").trim();
      if (autoPlayChatAudio && spokenText) {
        void speakExchange(id, spokenText, chatLang);
      }
    } catch (error) {
      setExchanges((prev) =>
        prev.map((ex) =>
          ex.id === id ? { ...ex, error: error instanceof Error ? error.message : "Failed to get reply." } : ex,
        ),
      );
    } finally {
      setChatSending(false);
    }
  }, [
    chatInput,
    chatSending,
    chatLang,
    mode,
    sandboxLangMode,
    sandboxPayload,
    choice,
    selectedAgent,
    autoPlayChatAudio,
    speakExchange,
  ]);

  const busy = phase === "starting" || phase === "live";
  const canStartCall =
    phase !== "starting" && (mode === "sandbox" || Boolean(choice.tenant));
  const canSendChat =
    !chatSending && Boolean(chatInput.trim()) && (mode === "sandbox" || Boolean(choice.tenant));

  const chatSamples =
    mode === "sandbox" && labQuestions.length > 0 && chatLang === sandboxLang
      ? labQuestions.slice(0, 6)
      : sampleQuestionsFor(chatLang);

  return (
    <div className="split">
      {mode === "sandbox" ? (
        <EmployeeBrief employee={employee} disabled={busy} lastTest={lastTest} onUse={applyEmployee} />
      ) : null}
      <div className="panel">
        <div className="panel-head" style={{ flexWrap: "wrap", gap: 8 }}>
          <h2>
            {fixedMode === "sandbox"
              ? "Product settings"
              : fixedMode === "tenant"
                ? "Business and employee"
                : "Call settings"}
          </h2>
          {!fixedMode ? (
            <div className="segmented" role="group" aria-label="Playground mode">
              <button
                type="button"
                aria-pressed={mode === "sandbox"}
                disabled={busy}
                onClick={() => setMode("sandbox")}
              >
                Sandbox
              </button>
              <button
                type="button"
                aria-pressed={mode === "tenant"}
                disabled={busy}
                onClick={() => setMode("tenant")}
              >
                Business simulator
              </button>
            </div>
          ) : null}
        </div>

        <div className="panel-body stack">
          {mode === "sandbox" ? (
            <div className="stack" style={{ paddingBottom: 8, borderBottom: "1px solid var(--border)" }}>
              <div className="field">
                <label htmlFor="sb-brand">Business name</label>
                <input
                  id="sb-brand"
                  className="input"
                  value={employee.brand_name}
                  disabled={busy}
                  onChange={(e) => edit({ brand_name: e.target.value })}
                />
              </div>

              <div className="grid-2" style={{ gap: 10 }}>
                <div className="field">
                  <label htmlFor="sb-persona">Agent name</label>
                  <input
                    id="sb-persona"
                    className="input"
                    value={employee.persona_name}
                    disabled={busy}
                    onChange={(e) => edit({ persona_name: e.target.value })}
                  />
                </div>
                <div className="field">
                  <label htmlFor="sb-gender">Voice</label>
                  <select
                    id="sb-gender"
                    className="select"
                    value={employee.gender}
                    disabled={busy}
                    onChange={(e) =>
                      applyEmployee({ ...employee, gender: e.target.value as LabEmployee["gender"] }, labQuestions)
                    }
                  >
                    <option value="female">Female</option>
                    <option value="male">Male</option>
                  </select>
                </div>
              </div>

              <div className="grid-2" style={{ gap: 10 }}>
                <div className="field">
                  <label htmlFor="sb-lang">Primary language</label>
                  <select
                    id="sb-lang"
                    className="select"
                    value={sandboxLang}
                    disabled={busy}
                    onChange={(e) => {
                      const next = e.target.value as LabLanguage;
                      setEmployee((current) =>
                        sandboxDirty
                          ? { ...current, primary_language: next }
                          : {
                              ...presetEmployee(next),
                              agent_role: current.agent_role,
                              language_mode: current.language_mode,
                            },
                      );
                    }}
                  >
                    <option value="te-IN">Telugu (తెలుగు, te-IN)</option>
                    <option value="hi-IN">Hindi (हिन्दी, hi-IN)</option>
                    <option value="en-IN">Indian English (en-IN)</option>
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="sb-lang-mode">Language mode</label>
                  <select
                    id="sb-lang-mode"
                    className="select"
                    value={sandboxLangMode}
                    disabled={busy}
                    onChange={(e) =>
                      setEmployee((current) => ({ ...current, language_mode: e.target.value as "STRICT" | "AUTO" }))
                    }
                  >
                    <option value="STRICT">Strict (Lock to primary script)</option>
                    <option value="AUTO">Auto-Detect (Switch per turn)</option>
                  </select>
                </div>
              </div>

              <div className="field">
                <label htmlFor="sb-who">Who the agent is</label>
                <textarea
                  id="sb-who"
                  className="textarea"
                  rows={3}
                  lang={sandboxLang}
                  value={employee.persona_description}
                  disabled={busy}
                  onChange={(e) => edit({ persona_description: e.target.value })}
                />
              </div>

              <div className="field">
                <label htmlFor="sb-role">Call type</label>
                <select
                  id="sb-role"
                  className="select"
                  value={employee.agent_role}
                  disabled={busy}
                  onChange={(e) => setEmployee((current) => ({ ...current, agent_role: e.target.value }))}
                >
                  {LAB_ROLES.map((role) => (
                    <option key={role.value} value={role.value}>
                      {role.label}
                    </option>
                  ))}
                </select>
              </div>

              {sandboxAgentCalls ? (
                <div className="field">
                  <label htmlFor="sb-purpose">Why the agent is calling</label>
                  <textarea
                    id="sb-purpose"
                    className="textarea"
                    rows={2}
                    lang={sandboxLang}
                    value={employee.call_purpose}
                    disabled={busy}
                    onChange={(e) => edit({ call_purpose: e.target.value })}
                  />
                </div>
              ) : null}

              <div className="field">
                <label htmlFor="sb-greeting">Opening line</label>
                <textarea
                  id="sb-greeting"
                  className="textarea"
                  rows={2}
                  lang={sandboxLang}
                  value={employee.custom_greeting}
                  disabled={busy}
                  placeholder="Empty: the standard greeting. Write {persona} and {brand} for the names."
                  onChange={(e) => edit({ custom_greeting: e.target.value })}
                />
              </div>

              <div className="field">
                <label htmlFor="sb-about">About the business</label>
                <textarea
                  id="sb-about"
                  className="textarea"
                  rows={2}
                  lang={sandboxLang}
                  value={employee.about}
                  disabled={busy}
                  onChange={(e) => edit({ about: e.target.value })}
                />
              </div>

              <div className="field">
                <label htmlFor="sb-prompt">How it speaks and what it does</label>
                <textarea
                  id="sb-prompt"
                  className="textarea"
                  rows={5}
                  lang={sandboxLang}
                  value={employee.system_instructions}
                  disabled={busy}
                  onChange={(e) => edit({ system_instructions: e.target.value })}
                />
              </div>

              <details>
                <summary className="faint" style={{ cursor: "pointer", fontSize: 13 }}>
                  Services, prices, offers, hours and address
                </summary>
                <div className="stack" style={{ marginTop: 8 }}>
                  <div className="field">
                    <label htmlFor="sb-items">Services (name | rupees or low-high | minutes | other names)</label>
                    <textarea
                      id="sb-items"
                      className="textarea mono"
                      rows={4}
                      value={employee.items_text}
                      disabled={busy}
                      onChange={(e) => edit({ items_text: e.target.value })}
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="sb-offers">Offers, one per line</label>
                    <textarea
                      id="sb-offers"
                      className="textarea"
                      rows={2}
                      value={employee.offers_text}
                      disabled={busy}
                      onChange={(e) => edit({ offers_text: e.target.value })}
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="sb-policies">Yes or no facts (fact | yes or no)</label>
                    <textarea
                      id="sb-policies"
                      className="textarea mono"
                      rows={3}
                      value={employee.policies_text}
                      disabled={busy}
                      onChange={(e) => edit({ policies_text: e.target.value })}
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="sb-address">Address</label>
                    <input
                      id="sb-address"
                      className="input"
                      value={employee.address}
                      disabled={busy}
                      placeholder="Empty: the employee offers to find out"
                      onChange={(e) => edit({ address: e.target.value })}
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="sb-hours">Opening hours (days | times), one line per set of days</label>
                    <textarea
                      id="sb-hours"
                      className="textarea mono"
                      rows={3}
                      value={employee.hours_text}
                      disabled={busy}
                      placeholder={"Mon-Sat | 09:00-20:00\nSun | 10:00-14:00"}
                      onChange={(e) => edit({ hours_text: e.target.value })}
                    />
                    <small>
                      A break: 10:00-13:00, 17:00-21:00. A day on no line is closed. Empty: calls use sample hours,
                      09:30 to 20:00, Monday to Saturday.
                    </small>
                  </div>
                </div>
              </details>
            </div>
          ) : tenants.length === 0 ? (
            <Notice tone="warn">
              No business is registered yet. Use Sandbox Playground above or register a business in the Business Portal (port 3000).
            </Notice>
          ) : (
            <>
              {selectedTenant ? (
                <div
                  className="stack"
                  style={{
                    gap: 8,
                    padding: 10,
                    border: "1px solid var(--border)",
                    borderRadius: 8,
                    background: "var(--surface-alt, #f8fafc)",
                  }}
                >
                  <div className="row" style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                    <div style={{ fontSize: 13 }}>
                      <strong>{selectedTenant.spoken_brand_name}</strong> · Wallet:{" "}
                      <strong className="mono">{rupees(liveWalletPaise)}</strong> · KYC:{" "}
                      <span className="mono">{selectedTenant.kyc_status}</span>
                    </div>
                    <button
                      type="button"
                      className="btn btn-small btn-primary"
                      disabled={crediting}
                      onClick={() => void addWalletCredit(500)}
                    >
                      {crediting ? "Adding…" : "+ Add ₹500 Wallet"}
                    </button>
                  </div>
                  {creditNotice ? (
                    <Notice tone={creditNotice.ok ? "info" : "bad"}>{creditNotice.text}</Notice>
                  ) : null}
                </div>
              ) : null}
              {selectedAgent ? (
                <Notice tone={selectedAgent.is_active ? "info" : "warn"}>
                  {selectedAgent.is_active ? "Testing" : "Testing a paused employee"}:{" "}
                  <strong>{selectedAgent.persona_name}</strong> ({selectedAgent.name}) ·{" "}
                  {language(selectedAgent.primary_language)}
                  {selectedAgent.is_active
                    ? null
                    : ". It takes no real calls until it is turned on, but every test here runs it."}
                </Notice>
              ) : null}
              <label className="check">
                <input
                  type="checkbox"
                  checked={meterBilling}
                  disabled={busy}
                  onChange={(e) => setMeterBilling(e.target.checked)}
                />
                Charge tenant wallet during simulator call (off by default so ₹0 accounts still work)
              </label>
            </>
          )}

          <EngineForm
            options={options}
            tenants={tenants}
            agents={agents}
            loadingAgents={loadingAgents}
            showBusiness={mode === "tenant"}
            value={choice}
            onChange={setChoice}
            onSelectAgent={(id) => {
              const found = agents.find((a) => a.agent_id === id);
              if (found) {
                applyAgentSettings(found);
              } else {
                setChoice((c) => ({ ...c, agentId: "" }));
              }
            }}
            disabled={busy}
          />

          <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
            <button
              type="button"
              className="btn btn-quiet btn-small"
              disabled={busy}
              onClick={() => setChoice((current) => ({ ...current, engine: options.defaults }))}
            >
              Reset engines to defaults
            </button>
            <Link className="btn btn-quiet btn-small" href="/plans">
              Apply Voices &amp; Speed to Commercial Plans →
            </Link>
          </div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-head" style={{ flexWrap: "wrap", gap: 8 }}>
          <div className="segmented" role="group" aria-label="Test channel">
            <button
              type="button"
              aria-pressed={channel === "voice"}
              onClick={() => setChannel("voice")}
            >
              <Microphone size={14} /> Live Voice Call (WebRTC)
            </button>
            <button
              type="button"
              aria-pressed={channel === "chat"}
              onClick={() => setChannel("chat")}
            >
              <ChatCircleText size={14} /> Chat + Play Audio
            </button>
          </div>
          <Badge tone={mode === "sandbox" ? "accent" : "neutral"}>
            {mode === "sandbox" ? `Sandbox · ${language(sandboxLang)}` : `Tenant · ${choice.tenant || "none"}`}
          </Badge>
        </div>

        {channel === "voice" ? (
          <>
            <div className="call-state">
              {phase === "live" ? (
                <button className="btn btn-danger btn-large" type="button" onClick={hangUp}>
                  <PhoneDisconnect size={18} weight="fill" />
                  Hang up
                </button>
              ) : (
                <button
                  className="btn btn-primary btn-large"
                  type="button"
                  onClick={start}
                  disabled={!canStartCall}
                >
                  <Microphone size={18} weight="fill" />
                  {phase === "starting" ? "Connecting" : phase === "ended" ? "Call again" : "Start call"}
                </button>
              )}
              {options.can_call_owner && phase !== "live" ? (
                mode === "sandbox" ? (
                  <div className="row" style={{ gap: 6, flexWrap: "nowrap" }}>
                    <input
                      type="tel"
                      className="input mono"
                      placeholder="+919876543210"
                      value={sandboxPhone}
                      disabled={ringing || phase === "starting"}
                      onChange={(e) => setSandboxPhone(e.target.value)}
                      style={{ width: 155, height: 38 }}
                      aria-label="Test phone number"
                    />
                    <button
                      className="btn btn-large"
                      type="button"
                      onClick={callOwner}
                      disabled={ringing || phase === "starting" || !sandboxPhone.trim()}
                    >
                      <PhoneOutgoing size={18} />
                      {ringing ? "Ringing…" : "Dial Test Phone"}
                    </button>
                  </div>
                ) : (
                  <button
                    className="btn btn-large"
                    type="button"
                    onClick={callOwner}
                    disabled={ringing || phase === "starting" || !choice.tenant}
                  >
                    <PhoneOutgoing size={18} />
                    {ringing ? "Ringing your phone" : "Call my phone"}
                  </button>
                )
              ) : null}
              <span className="clock">{clock(seconds)}</span>
              <Badge tone={phase === "live" ? "accent" : "neutral"}>{PHASE_LABEL[phase]}</Badge>
              <div style={{ marginLeft: "auto" }} className="row">
                <span className="faint" style={{ fontSize: 12 }}>
                  Your microphone
                </span>
                <div className="meter" aria-hidden="true">
                  <span ref={meter} />
                </div>
              </div>
            </div>
            <audio ref={speaker} autoPlay />

            {problem ? (
              <div className="panel-body">
                <Notice>{problem}</Notice>
              </div>
            ) : null}
            {rang ? (
              <div className="panel-body">
                <Notice tone={rang.ok ? "info" : "bad"}>{rang.text}</Notice>
              </div>
            ) : null}

            <div className="live-log transcript" ref={log} aria-live="polite">
              {turns.length === 0 ? (
                <div className="panel-body muted" style={{ maxWidth: "62ch" }}>
                  {phase === "live" || phase === "starting" ? (
                    <p>Waiting for the greeting.</p>
                  ) : (
                    <>
                      <p>
                        Use headphones, press Start call and allow the microphone.{" "}
                        {mode === "sandbox"
                          ? "You talk to the employee described above. Nothing is charged to any business."
                          : "You talk to the business's own employee."}
                      </p>
                      <p style={{ marginTop: 8 }}>
                        Switch to Chat + Play Audio anytime to test LLM responses and TTS voices over text without opening
                        a microphone.
                      </p>
                    </>
                  )}
                </div>
              ) : (
                turns.map((turn) => <TurnBlock key={turn.number} turn={turn} />)
              )}
            </div>

            {phase === "ended" && callId ? (
              <div className="panel-body" style={{ borderTop: "1px solid var(--border)" }}>
                <Link className="btn" href={`/calls/${callId}`}>
                  Open the recording and full record
                  <ArrowRight size={14} />
                </Link>
              </div>
            ) : null}
          </>
        ) : (
          <div className="panel-body stack">
            <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
              <div className="segmented" role="group" aria-label="Chat language">
                {options.languages.map((code) => (
                  <button
                    key={code}
                    type="button"
                    aria-pressed={chatLang === code}
                    onClick={() => {
                      setChatLang(code);
                      setChatInput(firstSampleQuestion(code));
                    }}
                  >
                    {language(code)}
                  </button>
                ))}
              </div>
              <label className="check">
                <input
                  type="checkbox"
                  checked={autoPlayChatAudio}
                  onChange={(e) => setAutoPlayChatAudio(e.target.checked)}
                />
                Auto-play reply voice
              </label>
            </div>

            <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>
              {chatSamples.map((sample) => (
                <button
                  key={sample}
                  type="button"
                  className="btn btn-quiet btn-small"
                  onClick={() => setChatInput(sample)}
                >
                  {sample}
                </button>
              ))}
            </div>

            <div className="live-log stack" style={{ minHeight: 280, maxHeight: 420, overflowY: "auto" }}>
              {exchanges.length === 0 ? (
                <p className="muted">
                  Send a test question in {language(chatLang)} to verify the Zero-Guess pipeline, native script, latency,
                  and voice output.
                </p>
              ) : (
                exchanges.map((ex) => {
                  const replyText = ex.result?.spoken.map((s) => s.text).join(" ").trim() ?? "";
                  const firstChecked = ex.result?.ms?.first_checked ?? null;
                  return (
                    <div
                      key={ex.id}
                      className="stack"
                      style={{
                        padding: 12,
                        border: "1px solid var(--border)",
                        borderRadius: 8,
                        gap: 8,
                      }}
                    >
                      <div>
                        <span className="faint" style={{ fontSize: 12 }}>
                          Caller ({language(ex.lang)}):
                        </span>
                        <p lang={ex.lang}>{ex.userText}</p>
                      </div>
                      {ex.error ? <Notice tone="bad">{ex.error}</Notice> : null}
                      {ex.result ? (
                        <div className="stack" style={{ gap: 6 }}>
                          <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
                            <span className="faint" style={{ fontSize: 12 }}>
                              Agent ({ex.result.model} · first checked{" "}
                              {firstChecked !== null ? duration(firstChecked) : "n/a"}
                              {ex.result.escalated ? " · ESCALATED" : ""})
                            </span>
                            {replyText ? (
                              <button
                                type="button"
                                className="btn btn-small"
                                disabled={ex.audioState === "loading"}
                                onClick={() => void speakExchange(ex.id, replyText, ex.lang)}
                              >
                                <SpeakerHigh size={14} />
                                {ex.audioState === "loading" ? "Synthesizing…" : "Play Voice"}
                              </button>
                            ) : null}
                          </div>
                          <p lang={ex.lang} style={{ fontWeight: 500 }}>
                            {replyText || ex.result.model_output || "(empty reply)"}
                          </p>
                          {ex.audioUrl ? <audio controls src={ex.audioUrl} style={{ width: "100%" }} /> : null}
                        </div>
                      ) : !ex.error ? (
                        <p className="faint">Thinking…</p>
                      ) : null}
                    </div>
                  );
                })
              )}
            </div>

            <div className="row" style={{ gap: 8, alignItems: "flex-end" }}>
              <textarea
                className="textarea"
                rows={2}
                style={{ flex: 1 }}
                lang={chatLang}
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                placeholder={`Ask a question in ${language(chatLang)}…`}
              />
              <button
                type="button"
                className="btn btn-primary"
                disabled={!canSendChat}
                onClick={() => void sendChat()}
              >
                <PaperPlaneRight size={16} />
                {chatSending ? "Sending…" : "Send"}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
