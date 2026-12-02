"use client";

import { useMemo, useRef, useState } from "react";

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

function humanKind(kind: string | undefined): string | null {
  if (!kind || kind === "SAY" || kind === "FREE_TEXT") return null;
  if (kind === "GREETING") return "Greeting";
  if (kind === "ESCALATION") return "Callback Escalation";
  return kind.replaceAll("_", " ");
}

export function CustomerCallProof({
  callId,
  entries,
  hasRecording,
}: {
  callId: string;
  entries: CustomerTranscriptEntry[];
  hasRecording: boolean;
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
      setAudioError("Press the play button in the audio bar to start playback.");
    });
  };

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <section className="card">
        <div className="row" style={{ justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 16 }}>Call Recording</h2>
            {endedReason ? (
              <div className="muted" style={{ fontSize: 12, marginTop: 2 }}>
                Call ended: {endedReason}
              </div>
            ) : null}
          </div>
          <div className="row" style={{ gap: 6, alignItems: "center" }}>
            {turns.length > 0 ? (
              <button
                type="button"
                className="btn"
                style={{ padding: "4px 10px", fontSize: 12 }}
                onClick={() => downloadText(`call-${callId}.txt`, transcriptText(callId, entries))}
              >
                Download transcript
              </button>
            ) : null}
          </div>
          {hasRecording ? (
            <div className="row" style={{ gap: 6, alignItems: "center" }}>
              {SPEEDS.map((s) => (
                <button
                  key={s}
                  type="button"
                  className={speed === s ? "btn btn-primary" : "btn"}
                  style={{ padding: "4px 10px", fontSize: 12 }}
                  onClick={() => handleSpeed(s)}
                >
                  {s}x
                </button>
              ))}
              <a
                className="btn"
                style={{ padding: "4px 10px", fontSize: 12 }}
                href={recordingSrc}
                download={`call-${callId}.wav`}
              >
                Download WAV
              </a>
            </div>
          ) : null}
        </div>
        {hasRecording ? (
          <>
            <audio
              ref={audioRef}
              controls
              preload="metadata"
              src={recordingSrc}
              style={{ width: "100%" }}
              onError={() => setAudioError("Recording file is not accessible for playback.")}
              onLoadedMetadata={() => {
                if (audioRef.current) audioRef.current.playbackRate = speed;
              }}
            />
            {audioError ? (
              <p style={{ margin: "8px 0 0", fontSize: 13, color: "var(--danger, #b91c1c)" }}>{audioError}</p>
            ) : (
              <p className="muted" style={{ margin: "6px 0 0", fontSize: 12 }}>
                Click any timestamp in the transcript below to jump directly to that moment.
              </p>
            )}
          </>
        ) : (
          <p className="muted" style={{ margin: 0, fontSize: 14 }}>
            No audio recording was saved for this session.
          </p>
        )}
      </section>

      <section className="card">
        <div className="row" style={{ justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>Conversation Transcript</h2>
          <span className="muted" style={{ fontSize: 12 }}>
            {turns.length} {turns.length === 1 ? "turn" : "turns"}
          </span>
        </div>

        {turns.length === 0 ? (
          <p className="muted" style={{ margin: 0, fontSize: 14 }}>
            No spoken transcript turns recorded for this call.
          </p>
        ) : (
          <div style={{ display: "grid", gap: 12 }}>
            {turns.map((turn) => (
              <div
                key={turn.turnNumber}
                style={{
                  padding: "12px 14px",
                  borderRadius: 10,
                  background: "var(--surface-alt)",
                  border: "1px solid var(--border)",
                  display: "grid",
                  gap: 8,
                }}
              >
                <div className="row" style={{ justifyContent: "space-between", alignItems: "center", fontSize: 12 }}>
                  <div className="row" style={{ gap: 8, alignItems: "center" }}>
                    <strong>{turn.turnNumber === 0 ? "Opening Greeting" : `Turn ${turn.turnNumber}`}</strong>
                    {turn.language ? <span className="mono muted">{turn.language}</span> : null}
                  </div>
                  <div className="row" style={{ gap: 8, alignItems: "center" }}>
                    {typeof turn.waitMs === "number" ? (
                      <span className="mono muted">Wait {(turn.waitMs / 1000).toFixed(2)}s</span>
                    ) : null}
                    {turn.escalated ? (
                      <span
                        className="mono"
                        style={{
                          padding: "2px 7px",
                          borderRadius: 999,
                          fontSize: 11,
                          background: "rgba(217, 119, 6, 0.14)",
                          color: "#b45309",
                        }}
                      >
                        Escalated
                      </span>
                    ) : null}
                  </div>
                </div>

                {turn.lines.map((line, idx) => {
                  const isAgent = line.speaker === "agent";
                  const badge = isAgent ? humanKind(line.kind) : null;
                  const isSelected = activeMs !== null && line.at_ms === activeMs;
                  return (
                    <div
                      key={`${turn.turnNumber}-${idx}-${line.at_ms ?? idx}`}
                      style={{
                        padding: "8px 10px",
                        borderRadius: 8,
                        background: isSelected ? "rgba(37, 99, 235, 0.08)" : "var(--page)",
                        border: "1px solid var(--border)",
                      }}
                    >
                      <div className="row" style={{ justifyContent: "space-between", fontSize: 12, marginBottom: 4 }}>
                        <div className="row" style={{ gap: 8, alignItems: "center" }}>
                          <strong>{isAgent ? "AI Employee" : "Caller"}</strong>
                          {badge ? (
                            <span className="muted mono" style={{ fontSize: 11 }}>
                              [{badge}]
                            </span>
                          ) : null}
                        </div>
                        {typeof line.at_ms === "number" ? (
                          <button
                            type="button"
                            className="btn"
                            style={{ padding: "2px 8px", fontSize: 11 }}
                            disabled={!hasRecording}
                            onClick={() => seekTo(line.at_ms)}
                          >
                            {formatClockMs(line.at_ms)}
                          </button>
                        ) : null}
                      </div>
                      <div style={{ fontSize: 14, lineHeight: 1.5 }}>{line.text ?? ""}</div>
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
