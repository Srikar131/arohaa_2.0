"use client";

import { DownloadSimple, Waveform } from "@phosphor-icons/react";
import { Fragment, useMemo, useRef, useState } from "react";

import type { CustomerTranscriptEntry } from "@/lib/customer-api";
import { downloadText, transcriptText } from "@/lib/transcript-text";

const SPEEDS = [1, 1.25, 1.5, 2] as const;

function formatClockMs(ms: number | undefined): string {
  if (typeof ms !== "number" || !Number.isFinite(ms) || ms < 0) return "0:00";
  const totalSec = Math.floor(ms / 1000);
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return `${mins}:${secs.toString().padStart(2, "0")}`;
}

interface GroupedTurn {
  turnNumber: number;
  lines: CustomerTranscriptEntry[];
  waitMs: number | null;
  escalated: boolean;
  reasons: string[];
  language: string | null;
}

function groupTranscriptTurns(entries: CustomerTranscriptEntry[]): {
  turns: GroupedTurn[];
  endedReason: string | null;
} {
  const map = new Map<number, GroupedTurn>();
  let endedReason: string | null = null;
  const ensureTurn = (n: number): GroupedTurn => {
    let item = map.get(n);
    if (!item) {
      item = { turnNumber: n, lines: [], waitMs: null, escalated: false, reasons: [], language: null };
      map.set(n, item);
    }
    return item;
  };
  for (const entry of entries) {
    if (entry.speaker === "system") {
      if (entry.kind === "ENDED" && typeof entry.reason === "string") {
        endedReason = entry.reason;
      } else if (entry.kind === "TURN" && typeof entry.turn === "number") {
        const t = ensureTurn(entry.turn);
        t.waitMs = entry.ms?.last_loud_frame_to_first_audio ?? entry.ms?.speech_end_to_first_audio ?? null;
        t.escalated = Boolean(entry.escalated);
        if (Array.isArray(entry.reasons)) t.reasons = entry.reasons;
        if (typeof entry.language === "string") t.language = entry.language;
      }
      continue;
    }
    if (entry.speaker === "caller" || entry.speaker === "agent") {
      const n = typeof entry.turn === "number" ? entry.turn : 0;
      const t = ensureTurn(n);
      t.lines.push(entry);
      if (!t.language && typeof entry.language === "string") t.language = entry.language;
    }
  }
  const turns = [...map.values()]
    .filter((t) => t.lines.length > 0)
    .sort((a, b) => a.turnNumber - b.turnNumber);
  return { turns, endedReason };
}

// The kinds of agent line the voice worker labels (apps/voice-orchestrator/call_session.py).
function humanKind(kind: string | undefined): string | null {
  switch (kind) {
    case undefined:
    case "SAY":
    case "FREE_TEXT":
    case "GEMINI_LIVE":
      return null;
    case "GREETING":
      return "Greeting";
    case "FILLER":
      return "Holding line";
    case "CLARIFY":
      return "Asked to repeat";
    case "CLOSING":
      return "Goodbye";
    case "ESCALATION":
      return "Offered a callback";
    default: {
      const words = kind.toLowerCase().replaceAll("_", " ");
      return words.charAt(0).toUpperCase() + words.slice(1);
    }
  }
}

// The reasons the worker gives when it ends a call, in plain words.
function endedText(raw: string): string {
  const reason = raw.trim().replace(/\.$/, "");
  switch (reason.toLowerCase()) {
    case "no caller audio arrived":
      return "No sound arrived from the caller's side.";
    case "caller left":
      return "The caller hung up.";
    case "room closed":
      return "The call was closed.";
    case "voicemail or carrier message":
      return "The call reached voicemail or a carrier message.";
    case "the call reached its time limit":
      return "The call reached its time limit.";
    case "the account balance ran out":
      return "Your credits ran out during the call.";
    case "the account balance cannot cover a call":
      return "There were not enough credits to start the call.";
    default:
      return `Ended: ${reason.charAt(0).toUpperCase()}${reason.slice(1)}.`;
  }
}

function reasonText(reason: string): string {
  const words = reason.toLowerCase().replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function CustomerCallProof({
  callId,
  entries,
  hasRecording,
  employeeName = "AI employee",
}: {
  callId: string;
  entries: CustomerTranscriptEntry[];
  hasRecording: boolean;
  employeeName?: string;
}) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const [speed, setSpeed] = useState<number>(1);
  const [activeMs, setActiveMs] = useState<number | null>(null);
  const [audioError, setAudioError] = useState<string | null>(null);

  const recordingSrc = `/api/calls/${encodeURIComponent(callId)}/recording`;
  const { turns, endedReason } = useMemo(() => groupTranscriptTurns(entries), [entries]);

  const handleSpeed = (nextSpeed: number) => {
    setSpeed(nextSpeed);
    if (audioRef.current) audioRef.current.playbackRate = nextSpeed;
  };

  const seekTo = (ms: number | undefined) => {
    if (!hasRecording || typeof ms !== "number" || !audioRef.current) return;
    audioRef.current.currentTime = Math.max(0, ms / 1000);
    setActiveMs(ms);
    void audioRef.current.play().catch(() => {
      setAudioError("Press play on the audio bar to start listening.");
    });
  };

  return (
    <div className="stack">
      <section className="panel">
        <div className="panel-head">
          <div>
            <h2 className="panel-title">
              <Waveform size={16} aria-hidden />
              Recording
            </h2>
            <p className="panel-sub">
              {endedReason ? `${endedText(endedReason)} ` : ""}
              {hasRecording ? "Select a time in the transcript to jump to that moment." : "No recording was saved for this call."}
            </p>
          </div>
          {hasRecording ? (
            <div className="segmented" role="group" aria-label="Playback speed">
              {SPEEDS.map((s) => (
                <button key={s} type="button" aria-pressed={speed === s} onClick={() => handleSpeed(s)}>
                  {s}x
                </button>
              ))}
            </div>
          ) : null}
        </div>
        {hasRecording ? (
          <div className="panel-body stack-sm">
            <audio
              ref={audioRef}
              controls
              preload="metadata"
              src={recordingSrc}
              style={{ width: "100%" }}
              onError={() => setAudioError("The recording could not be loaded. Try downloading it instead.")}
              onLoadedMetadata={() => {
                if (audioRef.current) audioRef.current.playbackRate = speed;
              }}
            />
            {audioError ? (
              <p className="notice" data-tone="bad" role="alert" style={{ margin: 0 }}>
                <span>{audioError}</span>
              </p>
            ) : null}
          </div>
        ) : null}
        {hasRecording || turns.length > 0 ? (
          <div className="panel-foot cluster">
            {turns.length > 0 ? (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => downloadText(`call-${callId}.txt`, transcriptText(callId, entries))}
              >
                <DownloadSimple size={14} aria-hidden /> Transcript (.txt)
              </button>
            ) : null}
            {hasRecording ? (
              <a className="btn btn-sm" href={recordingSrc} download={`call-${callId}.wav`}>
                <DownloadSimple size={14} aria-hidden /> Recording (.wav)
              </a>
            ) : null}
          </div>
        ) : null}
      </section>

      <section className="panel">
        <div className="panel-head">
          <div>
            <h2 className="panel-title">Transcript</h2>
            <p className="panel-sub">
              {turns.length} {turns.length === 1 ? "exchange" : "exchanges"}. Long numbers the caller said are masked.
            </p>
          </div>
        </div>
        <div className="panel-body">
          {turns.length === 0 ? (
            <div className="empty" style={{ padding: "28px 12px" }}>
              <strong>Nothing was said on this call</strong>
              <p>Missed calls and calls that never connected have no transcript.</p>
            </div>
          ) : (
            <div className="transcript">
              {turns.map((turn) => {
                const lastAgentIdx = turn.lines.map((l) => l.speaker).lastIndexOf("agent");
                return (
                  <Fragment key={turn.turnNumber}>
                    {turn.lines.map((line, idx) => {
                      const who = line.speaker === "agent" ? "agent" : "caller";
                      const badge = who === "agent" ? humanKind(line.kind) : null;
                      const isReply = who === "agent" && idx === lastAgentIdx;
                      const active = activeMs !== null && line.at_ms === activeMs;
                      return (
                        <div
                          key={`${turn.turnNumber}-${idx}-${line.at_ms ?? idx}`}
                          className="turn"
                          data-speaker={who}
                          data-flag={isReply && turn.escalated ? "escalated" : undefined}
                          data-active={active ? "true" : undefined}
                        >
                          <div className="turn-bubble" lang={line.language ?? turn.language ?? undefined}>
                            {line.text ?? ""}
                          </div>
                          <div className="turn-meta">
                            <span>{who === "agent" ? employeeName : "Caller"}</span>
                            {badge ? <span>{badge}</span> : null}
                            {isReply && typeof turn.waitMs === "number" ? (
                              <span className="tabular">Replied in {(turn.waitMs / 1000).toFixed(1)} s</span>
                            ) : null}
                            {isReply && turn.escalated ? (
                              <span className="text-warn">
                                Sent to Needs you
                                {turn.reasons.length > 0 ? `: ${turn.reasons.map(reasonText).join(", ")}` : ""}
                              </span>
                            ) : null}
                            {typeof line.at_ms === "number" ? (
                              <button
                                type="button"
                                className="turn-time"
                                disabled={!hasRecording}
                                onClick={() => seekTo(line.at_ms)}
                                aria-label={`Play from ${formatClockMs(line.at_ms)}`}
                              >
                                {formatClockMs(line.at_ms)}
                              </button>
                            ) : null}
                          </div>
                        </div>
                      );
                    })}
                  </Fragment>
                );
              })}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
