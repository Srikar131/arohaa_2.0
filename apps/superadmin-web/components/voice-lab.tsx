"use client";

import { SpeakerHigh } from "@phosphor-icons/react";
import { useEffect, useMemo, useRef, useState } from "react";

import { Badge, Notice } from "@/components/ui-client";
import { duration, language } from "@/lib/format";
import type { LabOptions } from "@/lib/types";

const SAMPLE: Record<string, string> = {
  "te-IN": "నమస్కారం అండి, మీ business calls కి మా AI answer చేస్తుంది. నిమిషానికి ధర 6 రూపాయలు అండి.",
  "hi-IN": "नमस्ते, आपके business calls हमारा AI answer करता है। एक मिनट का price 6 रुपये है।",
  "en-IN": "Hello, our AI answers your business calls. The price is 6 rupees a minute.",
};
const MOST_AT_ONCE = 6;

interface Take {
  voice: string;
  state: "waiting" | "done" | "failed";
  url?: string;
  firstAudioMs?: number;
  totalMs?: number;
  audioSeconds?: number;
  error?: string;
}

export function VoiceLab({ options }: { options: LabOptions }) {
  const [code, setCode] = useState(options.languages[0] ?? "te-IN");
  const [text, setText] = useState(SAMPLE[code] ?? "");
  const [filter, setFilter] = useState("");
  const [picked, setPicked] = useState<string[]>(() => [options.defaults.voices[code] ?? ""].filter(Boolean));
  const [takes, setTakes] = useState<Take[]>([]);
  const [running, setRunning] = useState(false);
  const urls = useRef<string[]>([]);
  const voices = useMemo(
    () => (options.voices[code] ?? []).filter((voice) => voice.includes(filter.trim().toLowerCase())),
    [options.voices, code, filter],
  );

  // Audio made in the browser is released when the page is left.
  useEffect(() => () => urls.current.forEach((url) => URL.revokeObjectURL(url)), []);

  const switchLanguage = (next: string) => {
    setCode(next);
    setText(SAMPLE[next] ?? "");
    setFilter("");
    setPicked([options.defaults.voices[next] ?? ""].filter(Boolean));
    setTakes([]);
  };

  const toggle = (voice: string) =>
    setPicked((current) =>
      current.includes(voice)
        ? current.filter((name) => name !== voice)
        : current.length < MOST_AT_ONCE
          ? [...current, voice]
          : current,
    );

  const run = async () => {
    setRunning(true);
    setTakes(picked.map((voice) => ({ voice, state: "waiting" })));
    // One after another: the worker allows two lab requests at a time and each costs money.
    for (const voice of picked) {
      let take: Take;
      try {
        const response = await fetch("/api/lab/speak", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ text, language: code, speaker: voice }),
        });
        if (!response.ok) {
          const body = (await response.json().catch(() => null)) as { error?: string } | null;
          throw new Error(body?.error ?? `HTTP ${response.status}`);
        }
        const url = URL.createObjectURL(await response.blob());
        urls.current.push(url);
        take = {
          voice,
          state: "done",
          url,
          firstAudioMs: Number(response.headers.get("x-first-audio-ms")),
          totalMs: Number(response.headers.get("x-total-ms")),
          audioSeconds: Number(response.headers.get("x-audio-seconds")),
        };
      } catch (error) {
        take = { voice, state: "failed", error: error instanceof Error ? error.message : "Failed" };
      }
      setTakes((current) => current.map((entry) => (entry.voice === voice ? take : entry)));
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
            <span className="mono">{text.length}</span> of 400 characters. Sarvam bills each character, for every voice
            you play.
          </small>
        </div>

        <div className="field">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <span className="label">
              Voices on <span className="mono">{options.tts_model}</span>, {picked.length} of {MOST_AT_ONCE} chosen
            </span>
            {(options.voices[code] ?? []).length > 12 ? (
              <input
                className="input"
                style={{ width: 200, height: 28 }}
                placeholder="Filter by name or style"
                aria-label="Filter voices"
                value={filter}
                onChange={(event) => setFilter(event.target.value)}
              />
            ) : null}
          </div>
          <div className="voice-list">
            {voices.map((voice) => (
              <label className="check" key={voice}>
                <input
                  type="checkbox"
                  checked={picked.includes(voice)}
                  disabled={!picked.includes(voice) && picked.length >= MOST_AT_ONCE}
                  onChange={() => toggle(voice)}
                />
                {voice}
              </label>
            ))}
            {voices.length === 0 ? <span className="muted">No voice matches that filter.</span> : null}
          </div>
        </div>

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
                  <th>Listen</th>
                  <th className="num">First audio</th>
                  <th className="num">All audio</th>
                  <th className="num">Length</th>
                </tr>
              </thead>
              <tbody>
                {takes.map((take) => (
                  <tr key={take.voice}>
                    <td className="mono">
                      {take.voice}
                      {take.voice === options.defaults.voices[code] ? (
                        <>
                          {" "}
                          <Badge tone="accent">on the phone line</Badge>
                        </>
                      ) : null}
                    </td>
                    <td>
                      {take.state === "waiting" ? (
                        <div className="skeleton" style={{ width: 220, height: 28 }} />
                      ) : take.state === "failed" ? (
                        <Badge tone="bad">{take.error}</Badge>
                      ) : (
                        <audio className="inline" controls src={take.url} />
                      )}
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
        {takes.some((take) => take.state === "failed") ? (
          <Notice tone="warn">A voice that fails here would also fail on a call. Check the name against Sarvam&apos;s list.</Notice>
        ) : null}
      </div>
    </div>
  );
}
