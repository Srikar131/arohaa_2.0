"use client";

import { SpeakerHigh, X } from "@phosphor-icons/react";
import { useEffect, useMemo, useRef, useState } from "react";

import { Badge, Notice } from "@/components/ui-client";
import { duration, language } from "@/lib/format";
import type { LabOptions, TtsEngineOption } from "@/lib/types";

const SAMPLE: Record<string, string> = {
  "te-IN": "నమస్కారం అండి, మీ business calls కి మా AI answer చేస్తుంది. ఒక minute కి charge 6 రూపాయలు అండి.",
  "hi-IN": "नमस्ते, आपके business calls हमारा AI answer करता है। एक minute का charge 6 रुपये है।",
  "en-IN": "Hello, our AI answers your business calls. The charge is 6 rupees a minute.",
};
const MOST_AT_ONCE = 8;

interface Pick {
  engine: string;
  id: string;
  name: string;
}

interface Take extends Pick {
  state: "waiting" | "done" | "failed";
  url?: string;
  firstAudioMs?: number;
  totalMs?: number;
  audioSeconds?: number;
  error?: string;
}

const key = (pick: Pick) => `${pick.engine}:${pick.id}`;

export function VoiceLab({ options }: { options: LabOptions }) {
  const engines = options.tts_engines;
  const [code, setCode] = useState(options.languages[0] ?? "te-IN");
  const [engineId, setEngineId] = useState(engines.find((engine) => engine.available)?.id ?? "sarvam");
  const [text, setText] = useState(SAMPLE[code] ?? "");
  const [pace, setPace] = useState(options.pace_range?.default ?? 1.0);
  const [ambientSound, setAmbientSound] = useState("NONE");
  const [ambientVolume, setAmbientVolume] = useState(options.ambient_volume_range?.default ?? 0.08);
  const [customSpeaker, setCustomSpeaker] = useState("");
  const [filter, setFilter] = useState("");
  const [picked, setPicked] = useState<Pick[]>([]);
  const [takes, setTakes] = useState<Take[]>([]);
  const [running, setRunning] = useState(false);
  const urls = useRef<string[]>([]);
  const engine: TtsEngineOption | undefined = engines.find((entry) => entry.id === engineId);
  const label = (id: string) => engines.find((entry) => entry.id === id)?.label ?? id;
  const all = useMemo(() => engine?.voices[code] ?? [], [engine, code]);
  const shown = useMemo(() => {
    const wanted = filter.trim().toLowerCase();
    return wanted ? all.filter((voice) => `${voice.name} ${voice.note}`.toLowerCase().includes(wanted)) : all;
  }, [all, filter]);

  // Audio made in the browser is released when the page is left.
  useEffect(() => () => urls.current.forEach((url) => URL.revokeObjectURL(url)), []);

  const switchLanguage = (next: string) => {
    setCode(next);
    setText(SAMPLE[next] ?? "");
    setFilter("");
    setPicked([]);
    setTakes([]);
  };

  const toggle = (pick: Pick) =>
    setPicked((current) =>
      current.some((entry) => key(entry) === key(pick))
        ? current.filter((entry) => key(entry) !== key(pick))
        : current.length < MOST_AT_ONCE
          ? [...current, pick]
          : current,
    );

  const run = async () => {
    setRunning(true);
    setTakes(picked.map((pick) => ({ ...pick, state: "waiting" })));
    // One after another: the worker allows two lab requests at a time and each costs money.
    for (const pick of picked) {
      let take: Take;
      try {
        const response = await fetch("/api/lab/speak", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({
            text,
            language: code,
            speaker: pick.id,
            engine: pick.engine,
            pace,
            ambient_sound: ambientSound,
            ambient_volume: ambientVolume,
          }),
        });
        if (!response.ok) {
          const body = (await response.json().catch(() => null)) as { error?: string } | null;
          throw new Error(body?.error ?? `HTTP ${response.status}`);
        }
        const url = URL.createObjectURL(await response.blob());
        urls.current.push(url);
        take = {
          ...pick,
          state: "done",
          url,
          firstAudioMs: Number(response.headers.get("x-first-audio-ms")),
          totalMs: Number(response.headers.get("x-total-ms")),
          audioSeconds: Number(response.headers.get("x-audio-seconds")),
        };
      } catch (error) {
        take = { ...pick, state: "failed", error: error instanceof Error ? error.message : "Failed" };
      }
      setTakes((current) => current.map((entry) => (key(entry) === key(pick) ? take : entry)));
    }
    setRunning(false);
  };

  return (
    <div className="panel">
      <div className="panel-head">
        <h2>Voices</h2>
        <div className="segmented" role="group" aria-label="Language">
          {options.languages.map((entry) => (
            <button key={entry} type="button" aria-pressed={entry === code} onClick={() => switchLanguage(entry)}>
              {language(entry)}
            </button>
          ))}
        </div>
      </div>
      <div className="panel-body stack">
        <div className="field">
          <label htmlFor="voice-text">Sentence to read</label>
          <textarea
            id="voice-text"
            className="textarea"
            value={text}
            maxLength={400}
            onChange={(event) => setText(event.target.value)}
            lang={code}
          />
          <small>
            <span className="mono">{text.length}</span> of 400 characters. Each vendor bills every character, for every
            voice you play.
          </small>
        </div>

        <div className="field">
          <label htmlFor="voice-pace">Speaking speed (pace)</label>
          <div className="row" style={{ flexWrap: "nowrap" }}>
            <input
              id="voice-pace"
              type="range"
              min={options.pace_range?.min ?? 0.75}
              max={options.pace_range?.max ?? 1.35}
              step={options.pace_range?.step ?? 0.05}
              value={pace}
              onChange={(event) => setPace(Number(event.target.value))}
              style={{ flex: 1, accentColor: "var(--accent)" }}
            />
            <span className="mono" style={{ width: 62, textAlign: "right" }}>
              {pace.toFixed(2)}x
            </span>
          </div>
        </div>

        <div className="grid-2" style={{ gap: 10 }}>
          <div className="field">
            <label htmlFor="voice-ambient">Background ambient noise</label>
            <select
              id="voice-ambient"
              className="select"
              value={ambientSound}
              onChange={(event) => setAmbientSound(event.target.value)}
            >
              {(
                options.ambient_presets ?? [
                  { id: "NONE", label: "Silent (No Background)", description: "" },
                  { id: "OFFICE_AMBIENCE", label: "Soft office room tone", description: "" },
                  { id: "OFFICE_TYPING", label: "Office + Subtle Typing", description: "" },
                  { id: "CALL_CENTER_SOFT", label: "Gentle workspace hum", description: "" },
                ]
              ).map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="voice-ambient-vol">Ambient volume ({Math.round(ambientVolume * 100)}%)</label>
            <input
              id="voice-ambient-vol"
              type="range"
              min={options.ambient_volume_range?.min ?? 0}
              max={options.ambient_volume_range?.max ?? 0.25}
              step={options.ambient_volume_range?.step ?? 0.01}
              value={ambientVolume}
              disabled={ambientSound === "NONE"}
              onChange={(event) => setAmbientVolume(Number(event.target.value))}
              style={{ width: "100%", accentColor: "var(--accent)", marginTop: 8 }}
            />
          </div>
        </div>

        <div className="field">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <div className="segmented" role="group" aria-label="Voice engine">
              {engines.map((entry) => (
                <button
                  key={entry.id}
                  type="button"
                  aria-pressed={entry.id === engineId}
                  onClick={() => {
                    setEngineId(entry.id);
                    setFilter("");
                  }}
                >
                  {entry.label}
                </button>
              ))}
            </div>
            {all.length > 12 ? (
              <input
                className="input"
                style={{ width: 200, height: 28 }}
                placeholder="Filter by name"
                aria-label="Filter voices"
                value={filter}
                onChange={(event) => setFilter(event.target.value)}
              />
            ) : null}
          </div>
          {engine ? (
            <small>
              <span className="mono">{engine.model}</span>,{" "}
              {engine.india
                ? "processed in India."
                : "processed outside India (enabled for Voice Lab and live calls)."}
              {engine.id === "sarvam_clone"
                ? " Cloned voice reference audio in Sarvam must be under 15 seconds."
                : ""}
            </small>
          ) : null}
          <div className="row" style={{ gap: 6, marginTop: 6 }}>
            <input
              className="input mono"
              style={{ flex: 1, height: 30 }}
              placeholder="Custom speaker or clone voice ID (e.g. priya, svc-..., voice UUID)"
              aria-label="Custom speaker ID"
              value={customSpeaker}
              onChange={(event) => setCustomSpeaker(event.target.value)}
            />
            <button
              type="button"
              className="btn btn-small"
              disabled={!customSpeaker.trim() || picked.length >= MOST_AT_ONCE}
              onClick={() => {
                const trimmed = customSpeaker.trim();
                if (!trimmed) return;
                toggle({ engine: engineId, id: trimmed, name: trimmed });
                setCustomSpeaker("");
              }}
            >
              + Add Custom ID
            </button>
          </div>
          {engine && !engine.available ? (
            <Notice tone="warn">{engine.reason ?? "This engine cannot be used on this server."}</Notice>
          ) : (
            <div className="voice-list">
              {shown.map((voice) => {
                const pick = { engine: engineId, id: voice.id, name: voice.name };
                const chosen = picked.some((entry) => key(entry) === key(pick));
                return (
                  <label className="check" key={voice.id}>
                    <input
                      type="checkbox"
                      checked={chosen}
                      disabled={!chosen && picked.length >= MOST_AT_ONCE}
                      onChange={() => toggle(pick)}
                    />
                    <span>
                      {voice.name}
                      {voice.note ? <span className="faint"> {voice.note}</span> : null}
                    </span>
                  </label>
                );
              })}
              {shown.length === 0 ? <span className="muted">No voice matches that filter.</span> : null}
            </div>
          )}
        </div>

        {picked.length > 0 ? (
          <div className="row" style={{ gap: 6 }}>
            <span className="muted" style={{ fontSize: 13 }}>
              To compare ({picked.length} of {MOST_AT_ONCE}):
            </span>
            {picked.map((pick) => (
              <button
                key={key(pick)}
                type="button"
                className="btn btn-small"
                onClick={() => toggle(pick)}
                aria-label={`Remove ${pick.name}`}
              >
                {pick.name}
                <span className="faint">{label(pick.engine)}</span>
                <X size={12} />
              </button>
            ))}
          </div>
        ) : (
          <p className="muted" style={{ fontSize: 13 }}>
            Tick voices from any engine, then play them one after another on the same sentence.
          </p>
        )}

        <div>
          <button
            className="btn btn-primary"
            type="button"
            onClick={run}
            disabled={running || picked.length === 0 || text.trim().length === 0}
          >
            <SpeakerHigh size={15} weight="fill" />
            {running ? "Reading" : picked.length > 1 ? `Read in ${picked.length} voices` : "Read it"}
          </button>
        </div>

        {takes.length > 0 ? (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Voice</th>
                  <th>Engine</th>
                  <th>Listen</th>
                  <th className="num">First audio</th>
                  <th className="num">All audio</th>
                  <th className="num">Length</th>
                </tr>
              </thead>
              <tbody>
                {takes.map((take) => (
                  <tr key={key(take)}>
                    <td>
                      {take.name}
                      {take.engine === "sarvam" && take.id === options.defaults.voices[code] ? (
                        <>
                          {" "}
                          <Badge tone="accent">on the phone line</Badge>
                        </>
                      ) : null}
                    </td>
                    <td className="muted">{label(take.engine)}</td>
                    <td style={{ whiteSpace: "normal" }}>
                      {take.state === "waiting" ? (
                        <div className="skeleton" style={{ width: 220, height: 28 }} />
                      ) : take.state === "failed" ? (
                        <Badge tone="bad">failed</Badge>
                      ) : (
                        <audio className="inline" controls src={take.url} />
                      )}
                      {take.state === "failed" ? (
                        <div style={{ color: "var(--bad, #b91c1c)", fontSize: 12, maxWidth: 360, marginTop: 4 }}>
                          {take.error}
                        </div>
                      ) : null}
                    </td>
                    <td className="num">{take.state === "done" ? duration(take.firstAudioMs) : ""}</td>
                    <td className="num">{take.state === "done" ? duration(take.totalMs) : ""}</td>
                    <td className="num">{take.state === "done" ? `${take.audioSeconds?.toFixed(1)} s` : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </div>
    </div>
  );
}
