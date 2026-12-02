"use client";

import { Badge } from "@/components/ui-client";
import { clock, duration, language, reason, WAIT_TARGET_MS, waitTone } from "@/lib/format";
import type { SpokenEntry, TranscriptEntry, TurnEntry } from "@/lib/types";

export interface Turn {
  number: number;
  lines: SpokenEntry[];
  summary: TurnEntry | null;
  /** The caller spoke over the agent and the agent stopped. */
  interrupted: boolean;
}

/** Group a call's entries by turn. Turn 0 is the greeting. */
export function groupTurns(entries: TranscriptEntry[]): Turn[] {
  const turns = new Map<number, Turn>();
  const turn = (number: number) => {
    let found = turns.get(number);
    if (!found) {
      found = { number, lines: [], summary: null, interrupted: false };
      turns.set(number, found);
    }
    return found;
  };
  for (const entry of entries) {
    if (entry.speaker === "system") {
      if (entry.kind === "TURN") turn(entry.turn).summary = entry;
      if (entry.kind === "INTERRUPTED") turn(entry.turn).interrupted = true;
    } else {
      turn(entry.turn ?? 0).lines.push(entry);
    }
  }
  return [...turns.values()].sort((left, right) => left.number - right.number);
}

interface Segment {
  label: string;
  ms: number;
  color: string;
}

/** Where the caller's wait went: listening for the end of speech, the model, the check, the voice. */
function segments(summary: TurnEntry): { total: number | null; parts: Segment[] } {
  const ms = summary.ms;
  const total = ms.last_loud_frame_to_first_audio ?? ms.speech_end_to_first_audio;
  const toAudio = ms.transcript_to_first_audio;
  const toText = ms.transcript_to_llm_first_text;
  const toChecked = ms.transcript_to_first_checked;
  const parts: Segment[] = [];
  const add = (label: string, value: number | null, color: string) => {
    if (value !== null && value > 0) parts.push({ label, ms: value, color });
  };
  add("End of speech and transcript", total !== null && toAudio !== null ? total - toAudio : null, "var(--seg-1)");
  add("Model first text", toText, "var(--seg-2)");
  add("Fact check", toText !== null && toChecked !== null ? toChecked - toText : null, "var(--seg-3)");
  add("Voice first audio", toChecked !== null && toAudio !== null ? toAudio - toChecked : null, "var(--seg-4)");
  return { total, parts };
}

function Timing({ summary }: { summary: TurnEntry }) {
  const { total, parts } = segments(summary);
  if (parts.length === 0) return null;
  const scale = Math.max(3000, total ?? 0);
  return (
    <div className="timing">
      <div
        className="timing-bar"
        role="img"
        aria-label={`The caller waited ${duration(total)}. Target ${duration(WAIT_TARGET_MS)}.`}
      >
        {parts.map((part) => (
          <span key={part.label} style={{ width: `${(part.ms / scale) * 100}%`, background: part.color }} />
        ))}
        <span className="target" style={{ left: `${(WAIT_TARGET_MS / scale) * 100}%` }} title="Target 1.2 s" />
      </div>
      <div className="timing-legend">
        {parts.map((part) => (
          <span key={part.label}>
            <i style={{ background: part.color }} />
            {part.label} <b>{duration(part.ms)}</b>
          </span>
        ))}
      </div>
    </div>
  );
}

/** One stage of a turn in the X-ray: what went in, what came out, and how long it took. */
function Stage({
  name,
  took,
  children,
}: {
  name: string;
  took?: number | null;
  children: React.ReactNode;
}) {
  return (
    <li>
      <div className="xray-stage">
        <b>{name}</b>
        {took !== null && took !== undefined && took >= 0 ? <span className="mono">{duration(took)}</span> : null}
      </div>
      <div className="xray-body">{children}</div>
    </li>
  );
}

/**
 * The turn stage by stage, in the order it happened: what was heard, what the model drafted,
 * what the tools returned, what the fact check decided, and what was spoken. Every value is one
 * the worker stored for this turn; nothing here is worked out again in the browser.
 */
function XRay({ turn, summary }: { turn: Turn; summary: TurnEntry }) {
  const ms = summary.ms;
  const caller = turn.lines.filter((line) => line.speaker === "caller");
  const agent = turn.lines.filter((line) => line.speaker === "agent");
  const tools = summary.tool_calls ?? [];
  const blocked = summary.escalated || summary.reasons.length > 0;
  const checkTook =
    ms.transcript_to_first_checked !== null && ms.transcript_to_llm_first_text !== null
      ? ms.transcript_to_first_checked - ms.transcript_to_llm_first_text
      : null;
  const voiceTook =
    ms.transcript_to_first_audio !== null && ms.transcript_to_first_checked !== null
      ? ms.transcript_to_first_audio - ms.transcript_to_first_checked
      : null;
  const detected = summary.asr_language;
  return (
    <details className="raw xray">
      <summary>
        {summary.reasons.length > 0
          ? `Why the safe script: ${summary.reasons.map(reason).join(", ")}`
          : "X-ray: heard, model, fact check, voice"}
      </summary>
      <ol className="xray-steps">
        <Stage name="Heard" took={ms.speech_end_to_transcript}>
          {caller.map((line, index) => (
            <p key={`${line.at_ms}-${index}`}>{line.text}</p>
          ))}
          {summary.heard_raw ? <p className="muted">Before repair: {summary.heard_raw}</p> : null}
          <p className="muted">
            {detected ? `Speech-to-text reported ${language(detected)}. ` : ""}
            Answered in {language(summary.language)}.
            {summary.caller_emotion && summary.caller_emotion !== "NEUTRAL"
              ? ` Caller mood: ${summary.caller_emotion.replaceAll("_", " ").toLowerCase()}.`
              : ""}
          </p>
        </Stage>
        <Stage name="Model draft" took={ms.transcript_to_llm_first_text}>
          {summary.llm_error ? <pre>{summary.llm_error}</pre> : null}
          {summary.model_output ? <pre>{summary.model_output}</pre> : <p className="muted">No draft.</p>}
          {summary.tokens ? (
            <p className="muted">
              Tokens: <span className="mono">{summary.tokens.prompt ?? 0}</span> in (
              <span className="mono">{summary.tokens.cached ?? 0}</span> cached),{" "}
              <span className="mono">{summary.tokens.output ?? 0}</span> out
            </p>
          ) : null}
        </Stage>
        {tools.length > 0 ? (
          <Stage name="Tools">
            {tools.map((tool, index) => (
              <p key={`${tool.name}-${index}`}>
                <span className="mono">{tool.name ?? "tool"}</span>{" "}
                <Badge tone={tool.ok ? "ok" : "bad"}>{tool.ok ? "returned" : "failed"}</Badge>{" "}
                {tool.summary ?? ""}
              </p>
            ))}
          </Stage>
        ) : null}
        <Stage name="Fact check" took={checkTook}>
          <p>
            <Badge tone={blocked ? "warn" : "ok"}>{blocked ? "blocked" : "passed"}</Badge>{" "}
            {summary.reasons.length > 0 ? summary.reasons.map(reason).join(", ") : null}
          </p>
        </Stage>
        <Stage name="Spoken" took={voiceTook}>
          {agent.length > 0 ? (
            agent.map((line, index) => (
              <p key={`${line.at_ms}-${index}`}>
                {line.text}{" "}
                {line.kind && line.kind !== "SAY" ? (
                  <Badge>{line.kind.replaceAll("_", " ").toLowerCase()}</Badge>
                ) : null}
              </p>
            ))
          ) : (
            <p className="muted">Nothing was spoken.</p>
          )}
        </Stage>
      </ol>
    </details>
  );
}

export function TurnBlock({
  turn,
  activeAt,
  onSeek,
}: {
  turn: Turn;
  activeAt?: number | null;
  onSeek?: (ms: number) => void;
}) {
  const summary = turn.summary;
  const wait = summary ? (summary.ms.last_loud_frame_to_first_audio ?? summary.ms.speech_end_to_first_audio) : null;
  return (
    <div className="turn">
      <div className="turn-head">
        <span>{turn.number === 0 ? "Greeting" : `Turn ${turn.number}`}</span>
        {summary ? <span>{language(summary.language)}</span> : null}
        {wait !== null ? <Badge tone={waitTone(wait)}>waited {duration(wait)}</Badge> : null}
        {turn.interrupted ? <Badge tone="accent">caller interrupted</Badge> : null}
        {summary?.escalated ? <Badge tone="warn">safe script</Badge> : null}
        {summary?.llm_error ? <Badge tone="bad">model failed</Badge> : null}
      </div>
      {turn.lines.map((line, index) => (
        <button
          key={`${line.at_ms}-${index}`}
          type="button"
          className="line"
          data-speaker={line.speaker}
          data-active={activeAt === line.at_ms ? "true" : undefined}
          onClick={() => onSeek?.(line.at_ms)}
          disabled={!onSeek}
          style={onSeek ? undefined : { cursor: "default" }}
        >
          <span className="at">{clock(line.at_ms / 1000)}</span>
          <span className="who">{line.speaker === "agent" ? "Agent" : "Caller"}</span>
          <span className="said">
            {line.text}
            {line.speaker === "agent" && line.kind && line.kind !== "SAY" && line.kind !== "GREETING" ? (
              <Badge>{line.kind.replaceAll("_", " ").toLowerCase()}</Badge>
            ) : null}
          </span>
        </button>
      ))}
      {summary ? <Timing summary={summary} /> : null}
      {summary ? <XRay turn={turn} summary={summary} /> : null}
    </div>
  );
}
