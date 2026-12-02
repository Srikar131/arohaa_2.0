"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Badge } from "@/components/ui-client";
import { dateTime } from "@/lib/format";
import type { SystemLogEntry, SystemLogsResponse } from "@/lib/types";

const SOURCE_OPTIONS = [
  { value: "all", label: "All sources" },
  { value: "voice-worker", label: "Voice & SIP Worker" },
  { value: "api-gateway", label: "API Clicks & Gateway" },
  { value: "audit", label: "Audit Trail" },
] as const;

const LEVEL_OPTIONS = [
  { value: "ALL", label: "All levels" },
  { value: "WARN_ERROR", label: "Warnings & Errors" },
] as const;

function levelTone(level: string): "ok" | "warn" | "bad" | "accent" | "neutral" {
  const upper = level.toUpperCase();
  if (upper === "ERROR" || upper === "CRITICAL") return "bad";
  if (upper === "WARNING" || upper === "WARN") return "warn";
  return "neutral";
}

function sourceTone(source: SystemLogEntry["source"]): "ok" | "warn" | "bad" | "accent" | "neutral" {
  if (source === "voice-worker") return "accent";
  if (source === "api-gateway") return "ok";
  return "neutral";
}

export function LiveLogViewer({ initial }: { initial: SystemLogsResponse }) {
  const [logs, setLogs] = useState<SystemLogEntry[]>(initial.logs);
  const [workerReachable, setWorkerReachable] = useState<boolean>(initial.worker_reachable);
  const [source, setSource] = useState<string>("all");
  const [level, setLevel] = useState<string>("ALL");
  const [search, setSearch] = useState<string>("");
  const [paused, setPaused] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string>(() => new Date().toISOString());
  const requestSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  const fetchLogs = useCallback(async () => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const seq = ++requestSeqRef.current;
    setLoading(true);
    try {
      const qs = new URLSearchParams({ limit: "250", source, level });
      const res = await fetch(`/api/logs?${qs}`, { cache: "no-store", signal: controller.signal });
      const data = (await res.json().catch(() => null)) as
        | (SystemLogsResponse & { error?: string })
        | null;
      if (seq !== requestSeqRef.current) return;
      if (!res.ok || !data) {
        throw new Error(data?.error || `HTTP ${res.status}`);
      }
      setLogs(data.logs);
      setWorkerReachable(data.worker_reachable);
      setError(null);
      setLastUpdated(new Date().toISOString());
    } catch (err) {
      if (seq !== requestSeqRef.current) return;
      if (err instanceof DOMException && err.name === "AbortError") return;
      setError(err instanceof Error ? err.message : "Could not refresh logs.");
    } finally {
      if (seq === requestSeqRef.current) {
        setLoading(false);
      }
    }
  }, [source, level]);

  useEffect(() => {
    void fetchLogs();
    return () => {
      abortRef.current?.abort();
    };
  }, [fetchLogs]);

  useEffect(() => {
    if (paused) return;
    const timer = setInterval(() => {
      void fetchLogs();
    }, 2000);
    return () => clearInterval(timer);
  }, [paused, fetchLogs]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return logs;
    return logs.filter(
      (entry) =>
        entry.message.toLowerCase().includes(q) ||
        entry.logger.toLowerCase().includes(q) ||
        entry.source.toLowerCase().includes(q) ||
        (entry.fields ? JSON.stringify(entry.fields).toLowerCase().includes(q) : false),
    );
  }, [logs, search]);

  return (
    <div className="stack">
      <section className="panel">
        <div className="panel-body row" style={{ gap: 10, flexWrap: "wrap", justifyContent: "space-between" }}>
          <div className="row" style={{ gap: 8, flexWrap: "wrap", flex: 1 }}>
            <select
              className="input"
              style={{ width: 190 }}
              value={source}
              onChange={(e) => setSource(e.target.value)}
              aria-label="Filter by service"
            >
              {SOURCE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>

            <select
              className="input"
              style={{ width: 170 }}
              value={level}
              onChange={(e) => setLevel(e.target.value)}
              aria-label="Filter by severity"
            >
              {LEVEL_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>

            <input
              type="search"
              className="input"
              style={{ minWidth: 220, flex: 1 }}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter by tenant, path, room, event, or ₹ cost…"
              aria-label="Search logs"
            />
          </div>

          <div className="row" style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <Badge tone={workerReachable ? "ok" : "warn"}>
              {workerReachable ? "Worker stream live" : "Worker stream offline"}
            </Badge>
            <button
              type="button"
              className={`btn btn-small ${paused ? "" : "btn-primary"}`}
              onClick={() => setPaused((p) => !p)}
            >
              {paused ? "Paused — Resume (2s)" : "Live (2s) — Pause"}
            </button>
            <button type="button" className="btn btn-small" onClick={() => void fetchLogs()} disabled={loading}>
              {loading ? "Refreshing…" : "Refresh"}
            </button>
          </div>
        </div>
      </section>

      {error ? (
        <p className="notice" role="alert">
          <span>{error}</span>
        </p>
      ) : null}

      <section className="panel">
        <div className="panel-head">
          <h2>
            Stream ({filtered.length} events)
          </h2>
          <span className="muted mono" style={{ fontSize: 12 }}>
            Updated {dateTime(lastUpdated)} IST
          </span>
        </div>
        {filtered.length === 0 ? (
          <div className="panel-body">
            <p className="muted" style={{ margin: 0 }}>
              No matching events yet. Click around the workspace or start a test call to stream live events here.
            </p>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th style={{ width: 145 }}>Time (IST)</th>
                  <th style={{ width: 120 }}>Source</th>
                  <th style={{ width: 90 }}>Level</th>
                  <th style={{ width: 130 }}>Logger</th>
                  <th>Event &amp; Details</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((entry) => (
                  <tr key={`${entry.source}-${entry.id}`}>
                    <td className="mono" style={{ fontSize: 12, whiteSpace: "nowrap" }}>
                      {dateTime(entry.ts)}
                    </td>
                    <td>
                      <Badge tone={sourceTone(entry.source)}>{entry.source}</Badge>
                    </td>
                    <td>
                      <Badge tone={levelTone(entry.level)}>{entry.level}</Badge>
                    </td>
                    <td className="mono faint" style={{ fontSize: 12 }}>
                      {entry.logger}
                    </td>
                    <td>
                      <div className="mono" style={{ fontSize: 12.5, wordBreak: "break-word" }}>
                        {entry.message}
                      </div>
                      {entry.fields && Object.keys(entry.fields).length > 0 ? (
                        <details style={{ marginTop: 4 }}>
                          <summary className="muted" style={{ fontSize: 11.5, cursor: "pointer" }}>
                            Structured fields
                          </summary>
                          <pre
                            className="mono"
                            style={{
                              fontSize: 11,
                              margin: "6px 0 0",
                              padding: 8,
                              background: "var(--surface-2, rgba(0,0,0,0.03))",
                              borderRadius: 6,
                              overflowX: "auto",
                            }}
                          >
                            {JSON.stringify(entry.fields, null, 2)}
                          </pre>
                        </details>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
