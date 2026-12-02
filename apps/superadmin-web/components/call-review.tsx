"use client";

import { Pause, Play } from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { groupTurns, TurnBlock } from "@/components/transcript";
import { Notice } from "@/components/ui-client";
import { clock } from "@/lib/format";
import { downloadText, transcriptText } from "@/lib/transcript-text";
import type { TranscriptEntry } from "@/lib/types";

const SPEEDS = [1, 1.5, 2];
const BAR_WIDTH = 3;

interface Peaks {
  caller: Float32Array;
  agent: Float32Array;
  seconds: number;
}

/** Read a 16-bit two-channel WAV and reduce each channel to one peak per bar. */
function readPeaks(buffer: ArrayBuffer, bars: number): Peaks | null {
  const view = new DataView(buffer);
  if (view.byteLength < 44 || view.getUint32(0, false) !== 0x52494646) return null;
  let offset = 12;
  let channels = 2;
  let rate = 16000;
  while (offset + 8 <= view.byteLength) {
    const id = view.getUint32(offset, false);
    const size = view.getUint32(offset + 4, true);
    if (id === 0x666d7420) {
      channels = view.getUint16(offset + 10, true);
      rate = view.getUint32(offset + 12, true);
    } else if (id === 0x64617461) {
      const frames = Math.floor(Math.min(size, view.byteLength - offset - 8) / (2 * channels));
      const caller = new Float32Array(bars);
      const agent = new Float32Array(bars);
      const perBar = Math.max(1, Math.floor(frames / bars));
      // Looking at every fourth frame is plenty for a peak and keeps a long call quick to draw.
      const stride = Math.max(1, Math.floor(perBar / 200)) * 4;
      for (let bar = 0; bar < bars; bar += 1) {
        let left = 0;
        let right = 0;
        const end = Math.min(frames, (bar + 1) * perBar);
        for (let frame = bar * perBar; frame < end; frame += stride) {
          const at = offset + 8 + frame * 2 * channels;
          left = Math.max(left, Math.abs(view.getInt16(at, true)));
          if (channels > 1) right = Math.max(right, Math.abs(view.getInt16(at + 2, true)));
        }
        caller[bar] = left / 32768;
        agent[bar] = right / 32768;
      }
      return { caller, agent, seconds: frames / rate };
    }
    offset += 8 + size + (size % 2);
  }
  return null;
}

export function CallReview({
  callId,
  entries,
  hasRecording,
}: {
  callId: string;
  entries: TranscriptEntry[];
  hasRecording: boolean;
}) {
  const turns = useMemo(() => groupTurns(entries), [entries]);
  const saveTranscript = () => downloadText(`call-${callId}.txt`, transcriptText(callId, entries));
  const lineTimes = useMemo(
    () => turns.flatMap((turn) => turn.lines.map((line) => line.at_ms)).sort((left, right) => left - right),
    [turns],
  );
  const audio = useRef<HTMLAudioElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const wave = useRef<ArrayBuffer | null>(null);
  const peaks = useRef<Peaks | null>(null);
  const [playing, setPlaying] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [length, setLength] = useState(0);
  const [speed, setSpeed] = useState(1);
  const [activeAt, setActiveAt] = useState<number | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const src = `/api/calls/${callId}/recording`;

  const draw = useCallback(() => {
    const element = canvas.current;
    if (!element) return;
    const ratio = window.devicePixelRatio || 1;
    const width = element.clientWidth;
    const height = element.clientHeight;
    if (element.width !== Math.round(width * ratio)) {
      element.width = Math.round(width * ratio);
      element.height = Math.round(height * ratio);
    }
    const bars = Math.max(1, Math.floor(width / BAR_WIDTH));
    if (wave.current && peaks.current?.caller.length !== bars) {
      peaks.current = readPeaks(wave.current, bars);
    }
    const context = element.getContext("2d");
    if (!context) return;
    const style = getComputedStyle(element);
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);
    const middle = height / 2;
    context.fillStyle = style.getPropertyValue("--border");
    context.fillRect(0, middle, width, 1);
    const data = peaks.current;
    const total = data?.seconds || audio.current?.duration || 0;
    const played = total > 0 ? ((audio.current?.currentTime ?? 0) / total) * width : 0;
    if (data) {
      const reach = middle - 6;
      for (let bar = 0; bar < data.caller.length; bar += 1) {
        const x = bar * BAR_WIDTH;
        context.globalAlpha = x <= played ? 1 : 0.5;
        // The square root lifts quiet speech so it is still visible beside a loud voice.
        const up = Math.sqrt(data.caller[bar] ?? 0) * reach;
        const down = Math.sqrt(data.agent[bar] ?? 0) * reach;
        context.fillStyle = style.getPropertyValue("--caller");
        if (up > 0.5) context.fillRect(x, middle - up, BAR_WIDTH - 1, up);
        context.fillStyle = style.getPropertyValue("--agent");
        if (down > 0.5) context.fillRect(x, middle + 1, BAR_WIDTH - 1, down);
      }
      context.globalAlpha = 1;
    }
    context.fillStyle = style.getPropertyValue("--text");
    context.fillRect(Math.min(width - 1, played), 0, 1, height);
  }, []);

  // The waveform is drawn from the file itself, fetched once.
  useEffect(() => {
    if (!hasRecording) return;
    const stop = new AbortController();
    fetch(src, { signal: stop.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("The recording could not be loaded.");
        wave.current = await response.arrayBuffer();
        draw();
      })
      .catch((error: unknown) => {
        if (!stop.signal.aborted) setProblem(error instanceof Error ? error.message : "The recording could not be loaded.");
      });
    return () => stop.abort();
  }, [src, hasRecording, draw]);

  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const observer = new ResizeObserver(draw);
    observer.observe(element);
    return () => observer.disconnect();
  }, [draw]);

  // While playing, move the playhead every frame and tell React only when the spoken line changes.
  useEffect(() => {
    if (!playing) return;
    let frame = 0;
    const tick = () => {
      const now = (audio.current?.currentTime ?? 0) * 1000;
      let current: number | null = null;
      for (const at of lineTimes) {
        if (at > now + 80) break;
        current = at;
      }
      setActiveAt((previous) => (previous === current ? previous : current));
      setSeconds((previous) => (Math.floor(previous) === Math.floor(now / 1000) ? previous : now / 1000));
      draw();
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, lineTimes, draw]);

  const seek = useCallback(
    (ms: number, play = true) => {
      const element = audio.current;
      if (!element) return;
      element.currentTime = Math.max(0, ms / 1000);
      setSeconds(element.currentTime);
      setActiveAt(ms);
      if (play) void element.play().catch(() => setProblem("The browser blocked playback. Press play."));
      draw();
    },
    [draw],
  );

  const toggle = () => {
    const element = audio.current;
    if (!element) return;
    if (element.paused) void element.play().catch(() => setProblem("The browser could not play this recording."));
    else element.pause();
  };

  return (
    <div className="panel">
      {hasRecording ? (
        <div className="player">
          <audio
            ref={audio}
            src={src}
            preload="metadata"
            onPlay={() => setPlaying(true)}
            onPause={() => setPlaying(false)}
            onEnded={() => setPlaying(false)}
            onLoadedMetadata={(event) => setLength(event.currentTarget.duration)}
            onError={() => setProblem("The recording could not be played.")}
          />
          <canvas
              ref={canvas}
              aria-label="Recording waveform. Click to move to a point in the call."
              onClick={(event) => {
                const box = event.currentTarget.getBoundingClientRect();
                const total = peaks.current?.seconds || length;
                seek(((event.clientX - box.left) / box.width) * total * 1000, !audio.current?.paused);
              }}
            />
          <div className="player-bar">
            <button className="btn btn-primary btn-small" type="button" onClick={toggle} style={{ width: 78 }}>
              {playing ? <Pause size={14} weight="fill" /> : <Play size={14} weight="fill" />}
              {playing ? "Pause" : "Play"}
            </button>
            <span className="time">
              {clock(seconds)} / {clock(length)}
            </span>
            <div className="segmented" role="group" aria-label="Playback speed">
              {SPEEDS.map((value) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={speed === value}
                  onClick={() => {
                    setSpeed(value);
                    if (audio.current) audio.current.playbackRate = value;
                  }}
                >
                  {value}x
                </button>
              ))}
            </div>
            <a className="btn btn-small" href={src} download={`call-${callId}.wav`}>
              Download recording
            </a>
            <button className="btn btn-small" type="button" onClick={saveTranscript}>
              Download transcript
            </button>
            <div className="legend">
              <span>
                <i style={{ background: "var(--caller)" }} />
                Caller
              </span>
              <span>
                <i style={{ background: "var(--agent)" }} />
                Agent
              </span>
            </div>
          </div>
        </div>
      ) : null}
      {problem ? (
        <div className="panel-body">
          <Notice>{problem}</Notice>
        </div>
      ) : null}
      {!hasRecording ? (
        <div className="panel-body">
          <Notice tone="info">
            This call has no recording. One is written when a call ends after the caller&apos;s audio arrived.
          </Notice>
          {turns.length > 0 ? (
            <button className="btn btn-small" type="button" onClick={saveTranscript} style={{ marginTop: 8 }}>
              Download transcript
            </button>
          ) : null}
        </div>
      ) : null}
      <div className="transcript">
        {turns.length === 0 ? (
          <p className="panel-body muted">Nothing was said on this call.</p>
        ) : (
          turns.map((turn) => (
            <TurnBlock key={turn.number} turn={turn} activeAt={activeAt} onSeek={hasRecording ? seek : undefined} />
          ))
        )}
      </div>
    </div>
  );
}
