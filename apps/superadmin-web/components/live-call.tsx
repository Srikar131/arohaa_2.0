"use client";

import { ArrowRight, Microphone, PhoneDisconnect, PhoneOutgoing } from "@phosphor-icons/react";
import { Room, RoomEvent, Track, type RemoteTrack } from "livekit-client";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { EngineForm, type CallChoice } from "@/components/engine-form";
import { groupTurns, TurnBlock } from "@/components/transcript";
import { Badge, Notice, readJson } from "@/components/ui-client";
import { clock } from "@/lib/format";
import type { LabOptions, StartedCall, Tenant, TranscriptEntry } from "@/lib/types";

type Phase = "idle" | "starting" | "live" | "ended";

const PHASE_LABEL: Record<Phase, string> = {
  idle: "Ready",
  starting: "Connecting",
  live: "On the call",
  ended: "Call ended",
};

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

export function LiveCall({ options, tenants }: { options: LabOptions; tenants: Tenant[] }) {
  const firstReady = tenants.find((tenant) => tenant.active_fact_version !== null);
  const [choice, setChoice] = useState<CallChoice>({ tenant: firstReady?.slug ?? "", engine: options.defaults });
  const [phase, setPhase] = useState<Phase>("idle");
  const [problem, setProblem] = useState<string | null>(null);
  const [entries, setEntries] = useState<TranscriptEntry[]>([]);
  const [callId, setCallId] = useState<string | null>(null);
  const [seconds, setSeconds] = useState(0);
  const [ringing, setRinging] = useState(false);
  const [rang, setRang] = useState<{ ok: boolean; text: string } | null>(null);
  const room = useRef<Room | null>(null);
  const speaker = useRef<HTMLAudioElement>(null);
  const meter = useRef<HTMLSpanElement>(null);
  const stopMeter = useRef<(() => void) | null>(null);
  const log = useRef<HTMLDivElement>(null);
  const turns = useMemo(() => groupTurns(entries), [entries]);

  // The call clock.
  useEffect(() => {
    if (phase !== "live") return;
    const started = Date.now();
    const timer = setInterval(() => setSeconds((Date.now() - started) / 1000), 500);
    return () => clearInterval(timer);
  }, [phase]);

  // Keep the newest line in view.
  useEffect(() => {
    log.current?.scrollTo({ top: log.current.scrollHeight });
  }, [entries]);

  // Leave the room if the page is closed mid-call.
  useEffect(
    () => () => {
      stopMeter.current?.();
      void room.current?.disconnect();
    },
    [],
  );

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
      const call = await readJson<StartedCall>(
        await fetch("/api/call/start", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ tenant: choice.tenant, ...choice.engine }),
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
          // A line that is not JSON is not part of the transcript.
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
            ? "The call server did not answer. Is the tunnel script still running?"
            : message,
      );
      setPhase("idle");
    }
  }, [choice]);

  const callOwner = useCallback(async () => {
    setRinging(true);
    setRang(null);
    try {
      const placed = await readJson<{ to_last4: string | null }>(
        await fetch("/api/call/owner", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ tenant: choice.tenant, ...choice.engine }),
        }),
      );
      setRang({ ok: true, text: `You answered on the number ending ${placed.to_last4}. The call appears under Calls when it ends.` });
    } catch (error) {
      setRang({ ok: false, text: error instanceof Error ? error.message : "The call could not be placed." });
    }
    setRinging(false);
  }, [choice]);

  const busy = phase === "starting" || phase === "live";
  return (
    <div className="split">
      <div className="panel">
        <div className="panel-head">
          <h2>Call settings</h2>
        </div>
        <div className="panel-body stack">
          {tenants.length === 0 ? (
            <Notice tone="warn">
              No business has a fact list yet. Register a business and save Business & Facts in the Business Portal (port 3000).
            </Notice>
          ) : (
            <EngineForm options={options} tenants={tenants} value={choice} onChange={setChoice} disabled={busy} />
          )}
          <button
            type="button"
            className="btn btn-quiet btn-small"
            style={{ alignSelf: "flex-start" }}
            disabled={busy}
            onClick={() => setChoice((current) => ({ ...current, engine: options.defaults }))}
          >
            Reset to the phone line&apos;s settings
          </button>
        </div>
      </div>

      <div className="panel">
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
              disabled={phase === "starting" || !choice.tenant}
            >
              <Microphone size={18} weight="fill" />
              {phase === "starting" ? "Connecting" : phase === "ended" ? "Call again" : "Start call"}
            </button>
          )}
          {options.can_call_owner && phase !== "live" ? (
            <button className="btn btn-large" type="button" onClick={callOwner} disabled={ringing || phase === "starting"}>
              <PhoneOutgoing size={18} />
              {ringing ? "Ringing your phone" : "Call my phone"}
            </button>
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
                    Use headphones, press Start call and allow the microphone. The agent greets you first. After the
                    greeting you can speak over it at any time and it stops to listen. Without headphones it may hear
                    its own voice from your speakers and stop by itself.
                  </p>
                  <p style={{ marginTop: 8 }}>
                    Each turn shows how long you waited and where that time went. The call is recorded and saved under
                    Calls.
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
      </div>
    </div>
  );
}
