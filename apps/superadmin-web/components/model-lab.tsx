"use client";

import { PaperPlaneRight } from "@phosphor-icons/react";
import { useState } from "react";

import { Badge, Notice, readJson } from "@/components/ui-client";
import { duration, language, reason } from "@/lib/format";
import type { AskResult, LabOptions, Tenant } from "@/lib/types";

const QUESTION: Record<string, string> = {
  "te-IN": "నిమిషానికి ఎంత charge చేస్తారు?",
  "hi-IN": "एक मिनट का कितना charge है?",
  "en-IN": "How much do you charge per minute?",
};
const REPEATS = [1, 5, 10];
// The worker gives up on the model after this long and speaks the safe script.
const GIVE_UP_MS = 4000;

interface Run {
  result?: AskResult;
  error?: string;
}

interface ModelRuns {
  model: string;
  runs: Run[];
}

interface SimTurn {
  userText: string;
  language: string;
  result?: AskResult;
  error?: string;
}

function percentile(values: number[], fraction: number): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((left, right) => left - right);
  return sorted[Math.max(0, Math.ceil(sorted.length * fraction) - 1)] ?? null;
}

export function ModelLab({ options, tenants }: { options: LabOptions; tenants: Tenant[] }) {
  const ready = tenants.filter((tenant) => tenant.active_fact_version !== null);
  const [tenant, setTenant] = useState(ready[0]?.slug ?? "");
  const [code, setCode] = useState(options.languages[0] ?? "te-IN");
  const [mode, setMode] = useState<"benchmark" | "chat">("chat");
  const [guardrailMode, setGuardrailMode] = useState<"CONVERSATIONAL_GROUNDED" | "STRICT_TEMPLATE">(
    "CONVERSATIONAL_GROUNDED",
  );
  const [text, setText] = useState(QUESTION[code] ?? "");
  const [repeats, setRepeats] = useState(1);
  const [results, setResults] = useState<ModelRuns[]>([]);
  const [running, setRunning] = useState(false);

  const models = options.llm.filter((model) => model.available).map((model) => model.id);
  const [chatModel, setChatModel] = useState(models[0] ?? options.defaults.llm_model);
  const [chatTurns, setChatTurns] = useState<SimTurn[]>([]);

  const ask = async () => {
    setRunning(true);
    setResults(models.map((model) => ({ model, runs: [] })));
    for (let round = 0; round < repeats; round += 1) {
      for (const model of models) {
        let run: Run;
        try {
          const response = await fetch("/api/lab/ask", {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({
              tenant,
              text,
              language: code,
              llm_model: model,
              guardrail_mode: guardrailMode,
            }),
          });
          run = { result: await readJson<AskResult>(response) };
        } catch (error) {
          run = { error: error instanceof Error ? error.message : "Failed" };
        }
        setResults((current) =>
          current.map((entry) => (entry.model === model ? { ...entry, runs: [...entry.runs, run] } : entry)),
        );
      }
    }
    setRunning(false);
  };

  const sendSimTurn = async () => {
    const trimmed = text.trim();
    if (!trimmed || running || !tenant) return;
    const history = chatTurns.flatMap((turn) => {
      const items: Array<{ role: "user" | "model"; text: string }> = [{ role: "user", text: turn.userText }];
      const reply = turn.result?.spoken.map((p) => p.text).join(" ").trim();
      if (reply) {
        items.push({ role: "model", text: reply });
      }
      return items;
    });
    setRunning(true);
    setText("");
    const idx = chatTurns.length;
    setChatTurns((prev) => [...prev, { userText: trimmed, language: code }]);
    try {
      const response = await fetch("/api/lab/ask", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          tenant,
          text: trimmed,
          language: code,
          llm_model: chatModel,
          guardrail_mode: guardrailMode,
          history,
        }),
      });
      const result = await readJson<AskResult>(response);
      setChatTurns((prev) => prev.map((entry, i) => (i === idx ? { ...entry, result } : entry)));
    } catch (error) {
      const msg = error instanceof Error ? error.message : "Failed";
      setChatTurns((prev) => prev.map((entry, i) => (i === idx ? { ...entry, error: msg } : entry)));
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="panel">
      <div className="panel-head">
        <div className="row" style={{ gap: 10, alignItems: "center" }}>
          <h2>Models &amp; Sales Simulator</h2>
          <div className="segmented" role="group" aria-label="Lab Mode">
            <button type="button" aria-pressed={mode === "chat"} onClick={() => setMode("chat")}>
              Multi-turn Chat
            </button>
            <button type="button" aria-pressed={mode === "benchmark"} onClick={() => setMode("benchmark")}>
              Benchmark
            </button>
          </div>
        </div>
        <div className="segmented" role="group" aria-label="Language">
          {options.languages.map((entry) => (
            <button
              key={entry}
              type="button"
              aria-pressed={entry === code}
              onClick={() => {
                setCode(entry);
                if (mode === "benchmark" || chatTurns.length === 0) {
                  setText(QUESTION[entry] ?? "");
                }
              }}
            >
              {language(entry)}
            </button>
          ))}
        </div>
      </div>
      <div className="panel-body stack">
        {ready.length === 0 ? <Notice tone="warn">No business has an active fact list to answer from.</Notice> : null}
        <div className="row" style={{ alignItems: "flex-end", flexWrap: "wrap" }}>
          <div className="field" style={{ width: 200 }}>
            <label htmlFor="model-tenant">Business</label>
            <select
              id="model-tenant"
              className="select"
              value={tenant}
              onChange={(event) => {
                setTenant(event.target.value);
                setChatTurns([]);
              }}
            >
              {ready.map((entry) => (
                <option key={entry.slug} value={entry.slug}>
                  {entry.spoken_brand_name}
                </option>
              ))}
            </select>
          </div>
          <div className="field" style={{ width: 250 }}>
            <label htmlFor="model-guardrail">Guardrail Mode</label>
            <select
              id="model-guardrail"
              className="select"
              value={guardrailMode}
              onChange={(event) =>
                setGuardrailMode(
                  event.target.value === "STRICT_TEMPLATE" ? "STRICT_TEMPLATE" : "CONVERSATIONAL_GROUNDED",
                )
              }
            >
              <option value="CONVERSATIONAL_GROUNDED">Conversational Grounded (Sales)</option>
              <option value="STRICT_TEMPLATE">Strict Template Only</option>
            </select>
          </div>
          {mode === "chat" ? (
            <>
              <div className="field" style={{ width: 210 }}>
                <label htmlFor="sim-model">Model</label>
                <select
                  id="sim-model"
                  className="select"
                  value={chatModel}
                  onChange={(event) => setChatModel(event.target.value)}
                >
                  {models.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </div>
              {chatTurns.length > 0 ? (
                <button type="button" className="btn" onClick={() => setChatTurns([])}>
                  Reset Chat
                </button>
              ) : null}
            </>
          ) : (
            <div className="field">
              <span className="label">Ask each model</span>
              <div className="segmented" role="group" aria-label="Number of times to ask">
                {REPEATS.map((count) => (
                  <button key={count} type="button" aria-pressed={count === repeats} onClick={() => setRepeats(count)}>
                    {count === 1 ? "once" : `${count} times`}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        {mode === "chat" && chatTurns.length > 0 ? (
          <div
            style={{
              display: "grid",
              gap: 10,
              padding: 12,
              borderRadius: 8,
              border: "1px solid var(--border)",
              maxHeight: 380,
              overflowY: "auto",
            }}
          >
            {chatTurns.map((turn, idx) => (
              <div key={idx} style={{ borderBottom: "1px solid var(--border)", paddingBottom: 10 }}>
                <p style={{ margin: 0, fontSize: 13 }} className="muted">
                  Caller ({turn.language}): <span style={{ color: "var(--ink)" }}>{turn.userText}</span>
                </p>
                {turn.error ? (
                  <Notice>{turn.error}</Notice>
                ) : turn.result ? (
                  <div style={{ marginTop: 6 }}>
                    <p style={{ margin: 0, fontSize: 15, lineHeight: 1.55 }} lang={turn.language}>
                      {turn.result.spoken.map((p) => p.text).join(" ")}
                    </p>
                    <p className="row muted" style={{ fontSize: 12, marginTop: 4, gap: 10 }}>
                      <span>
                        Checked <b className="mono">{duration(turn.result.ms.first_checked)}</b>
                      </span>
                      <span>
                        Total <b className="mono">{duration(turn.result.ms.total)}</b>
                      </span>
                      {turn.result.escalated ? (
                        <Badge tone="warn">flagged: {turn.result.reasons.map(reason).join(", ")}</Badge>
                      ) : (
                        <Badge tone="accent">passed</Badge>
                      )}
                    </p>
                  </div>
                ) : (
                  <p className="muted" style={{ margin: "4px 0 0", fontSize: 13 }}>
                    Thinking…
                  </p>
                )}
              </div>
            ))}
          </div>
        ) : null}

        <div className="field">
          <label htmlFor="model-text">
            {mode === "chat" ? "Simulate caller message" : "What the caller asks"}
          </label>
          <div className="row" style={{ gap: 8, alignItems: "flex-end" }}>
            <textarea
              id="model-text"
              className="textarea"
              style={{ minHeight: 56, flex: 1 }}
              value={text}
              maxLength={400}
              onChange={(event) => setText(event.target.value)}
              lang={code}
            />
            <button
              className="btn btn-primary"
              type="button"
              onClick={mode === "chat" ? sendSimTurn : ask}
              disabled={running || !tenant || text.trim().length === 0}
            >
              <PaperPlaneRight size={15} weight="fill" />
              {running ? "Running" : mode === "chat" ? "Send" : "Ask"}
            </button>
          </div>
          <small>
            Typed, so speech recognition plays no part. Runs through the same{" "}
            <span className="mono">{guardrailMode}</span> pipeline as a live call.
          </small>
        </div>

        {mode === "benchmark" &&
          results.map(({ model, runs }) => {
            const last = runs.at(-1);
            const firsts = runs.flatMap((run) => (run.result?.ms.first_text != null ? [run.result.ms.first_text] : []));
            const failed = runs.filter((run) => run.error || run.result?.llm_error).length;
            const tallest = Math.max(GIVE_UP_MS, ...firsts);
            return (
              <div key={model} style={{ borderTop: "1px solid var(--border)", paddingTop: 14 }}>
                <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-end" }}>
                  <div>
                    <strong className="mono" style={{ fontWeight: 560 }}>
                      {model}
                    </strong>
                    <p className="muted" style={{ fontSize: 13 }}>
                      {runs.length === 0
                        ? "Waiting"
                        : `First text P50 ${duration(percentile(firsts, 0.5))}, slowest ${duration(percentile(firsts, 1))}, ${failed} of ${runs.length} failed`}
                    </p>
                  </div>
                  {runs.length > 1 ? (
                    <div className="runs" role="img" aria-label={`First text time of ${runs.length} runs`}>
                      {runs.map((run, index) => {
                        const ms = run.result?.ms.first_text;
                        const bad = ms == null || Boolean(run.result?.llm_error);
                        return (
                          <span
                            key={index}
                            data-tone={bad ? "bad" : undefined}
                            title={bad ? "failed" : duration(ms)}
                            style={{ height: `${bad ? 100 : Math.max(6, (ms / tallest) * 100)}%` }}
                          />
                        );
                      })}
                    </div>
                  ) : null}
                </div>
                {last?.error ? (
                  <div style={{ marginTop: 10 }}>
                    <Notice>{last.error}</Notice>
                  </div>
                ) : null}
                {last?.result ? (
                  <div style={{ marginTop: 10 }}>
                    {last.result.spoken.map((part, index) => (
                      <p key={index} style={{ fontSize: 15, lineHeight: 1.6 }} lang={code}>
                        {part.text}{" "}
                        {part.kind !== "SAY" ? <Badge>{part.kind.replaceAll("_", " ").toLowerCase()}</Badge> : null}
                      </p>
                    ))}
                    <p className="row muted" style={{ fontSize: 13, marginTop: 8, gap: 14 }}>
                      <span>
                        First text <b className="mono">{duration(last.result.ms.first_text)}</b>
                      </span>
                      <span>
                        Checked <b className="mono">{duration(last.result.ms.first_checked)}</b>
                      </span>
                      <span>
                        Done <b className="mono">{duration(last.result.ms.total)}</b>
                      </span>
                      {last.result.tokens ? (
                        <span>
                          Tokens <b className="mono">{last.result.tokens.prompt ?? 0}</b> in,{" "}
                          <b className="mono">{last.result.tokens.cached ?? 0}</b> cached,{" "}
                          <b className="mono">{last.result.tokens.output ?? 0}</b> out
                        </span>
                      ) : null}
                      {last.result.escalated ? (
                        <Badge tone="warn">safe script: {last.result.reasons.map(reason).join(", ")}</Badge>
                      ) : null}
                    </p>
                    <details className="raw" style={{ paddingLeft: 0 }}>
                      <summary>What the model wrote</summary>
                      {last.result.llm_error ? <pre>{last.result.llm_error}</pre> : null}
                      <pre>{last.result.model_output || "(nothing)"}</pre>
                    </details>
                  </div>
                ) : null}
              </div>
            );
          })}
      </div>
    </div>
  );
}
