"use client";

import { useState } from "react";

import type { LiveToolConnector } from "@/lib/customer-api";

interface EditableTool extends LiveToolConnector {
  sampleArgsJson: string;
}

function emptyTool(): EditableTool {
  return {
    name: "lookup_order_status",
    description: "Fetch real-time order, appointment, or CRM record details from our backend.",
    endpoint_url: "",
    method: "POST",
    auth_token: "",
    hmac_secret: "",
    spoken_key: "",
    parameters: [
      {
        name: "query",
        description: "Order ID, booking code, phone number, or customer query",
        required: true,
      },
    ],
    sampleArgsJson: '{"query": "ORD-1001"}',
  };
}

export function AgentToolsEditor({
  agentId,
  initialTools,
  saveAction,
}: {
  agentId: string;
  initialTools: LiveToolConnector[];
  saveAction: (formData: FormData) => void | Promise<void>;
}) {
  const [tools, setTools] = useState<EditableTool[]>(() =>
    initialTools.map((t) => ({
      name: t.name,
      description: t.description || "",
      endpoint_url: t.endpoint_url || "",
      method: t.method === "GET" ? "GET" : "POST",
      auth_token: t.auth_token || "",
      hmac_secret: t.hmac_secret || "",
      spoken_key: t.spoken_key || "",
      parameters: Array.isArray(t.parameters) ? t.parameters : [],
      sampleArgsJson: JSON.stringify(
        Object.fromEntries((t.parameters ?? []).map((p) => [p.name, `test_${p.name}`])),
      ),
    })),
  );
  const [testingIndex, setTestingIndex] = useState<number | null>(null);
  const [testResult, setTestResult] = useState<Record<number, { ok: boolean; text: string }>>({});

  const updateTool = (idx: number, patch: Partial<EditableTool>) => {
    setTools((prev) => prev.map((item, i) => (i === idx ? { ...item, ...patch } : item)));
  };

  const runLiveTest = async (idx: number) => {
    const tool = tools[idx];
    if (!tool || !tool.endpoint_url.trim()) return;
    setTestingIndex(idx);
    try {
      let sampleArgs: Record<string, unknown> = {};
      try {
        sampleArgs = JSON.parse(tool.sampleArgsJson || "{}") as Record<string, unknown>;
      } catch {
        sampleArgs = {};
      }
      const res = await fetch(`/api/agents/${encodeURIComponent(agentId)}/test-tool`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          endpoint_url: tool.endpoint_url.trim(),
          method: tool.method,
          auth_token: tool.auth_token?.trim() || null,
          hmac_secret: tool.hmac_secret?.trim() || null,
          sample_args: sampleArgs,
        }),
      });
      const payload = (await res.json()) as {
        ok?: boolean;
        status_code?: number;
        latency_ms?: number;
        response?: unknown;
        error?: string;
      };
      if (!res.ok) {
        setTestResult((prev) => ({
          ...prev,
          [idx]: { ok: false, text: payload.error ?? `HTTP ${res.status}` },
        }));
      } else {
        setTestResult((prev) => ({
          ...prev,
          [idx]: {
            ok: Boolean(payload.ok),
            text: `HTTP ${payload.status_code ?? "?"} (${payload.latency_ms ?? 0}ms): ${
              typeof payload.response === "string"
                ? payload.response
                : JSON.stringify(payload.response)
            }`,
          },
        }));
      }
    } catch (err) {
      setTestResult((prev) => ({
        ...prev,
        [idx]: { ok: false, text: err instanceof Error ? err.message : "Test request failed" },
      }));
    } finally {
      setTestingIndex(null);
    }
  };

  const cleanSerialized = JSON.stringify(
    tools
      .filter((t) => t.name.trim() && t.endpoint_url.trim())
      .map((t) => ({
        name: t.name.trim().toLowerCase().replace(/[^a-z0-9_]+/g, "_"),
        description: t.description.trim() || "Fetch live business data for the caller",
        endpoint_url: t.endpoint_url.trim(),
        method: t.method,
        ...(t.auth_token?.trim() ? { auth_token: t.auth_token.trim() } : {}),
        ...(t.hmac_secret?.trim() ? { hmac_secret: t.hmac_secret.trim() } : {}),
        ...(t.spoken_key?.trim() ? { spoken_key: t.spoken_key.trim() } : {}),
        parameters: t.parameters.filter((p) => p.name.trim()),
      })),
  );

  return (
    <form action={saveAction} className="card" style={{ display: "grid", gap: 16 }}>
      <input type="hidden" name="agent_id" value={agentId} />
      <input type="hidden" name="live_tools_json" value={cleanSerialized} />

      <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
        <div>
          <strong style={{ fontSize: 16 }}>Live HTTP Tool Connectors (Real-Time Call Data)</strong>
          <div className="muted" style={{ fontSize: 13 }}>
            Connect HTTPS CRM, order tracking, inventory, or booking APIs. During a live call, the AI fetches
            live data from your endpoint and speaks the answer automatically in the caller&apos;s language.
          </div>
        </div>
        <button
          type="button"
          className="btn"
          onClick={() => setTools((prev) => [...prev, emptyTool()])}
        >
          + Add Live Connector
        </button>
      </div>

      {tools.length === 0 ? (
        <p className="muted" style={{ margin: 0, fontSize: 14 }}>
          No external connectors attached yet. Built-in lead capture, callback scheduling, and appointment
          booking are always enabled.
        </p>
      ) : (
        tools.map((tool, idx) => (
          <div
            key={idx}
            style={{
              border: "1px solid var(--border, #e2e8f0)",
              borderRadius: 10,
              padding: 14,
              display: "grid",
              gap: 10,
            }}
          >
            <div className="form-grid">
              <label className="field">
                <span>Tool Name (snake_case)</span>
                <input
                  value={tool.name}
                  placeholder="lookup_order_status"
                  onChange={(e) => updateTool(idx, { name: e.target.value })}
                />
              </label>
              <label className="field">
                <span>HTTP Method</span>
                <select
                  value={tool.method}
                  onChange={(e) => updateTool(idx, { method: e.target.value as "GET" | "POST" })}
                >
                  <option value="POST">POST (JSON)</option>
                  <option value="GET">GET (Query Params)</option>
                </select>
              </label>
              <label className="field">
                <span>HTTPS Endpoint URL</span>
                <input
                  type="url"
                  value={tool.endpoint_url}
                  placeholder="https://api.yourbusiness.in/arohha/order-status"
                  onChange={(e) => updateTool(idx, { endpoint_url: e.target.value })}
                />
              </label>
              <label className="field">
                <span>Response Field to Speak (optional dot path)</span>
                <input
                  value={tool.spoken_key || ""}
                  placeholder="data.summary (or leave blank to speak API response)"
                  onChange={(e) => updateTool(idx, { spoken_key: e.target.value })}
                />
              </label>
            </div>

            <label className="field">
              <span>When Should the AI Call This Tool?</span>
              <input
                value={tool.description}
                placeholder="Look up customer order delivery ETA, stock availability, or invoice balance"
                onChange={(e) => updateTool(idx, { description: e.target.value })}
              />
            </label>

            <div className="form-grid">
              <label className="field">
                <span>Bearer Auth Token (optional)</span>
                <input
                  type="password"
                  value={tool.auth_token || ""}
                  placeholder="Bearer token"
                  autoComplete="off"
                  onChange={(e) => updateTool(idx, { auth_token: e.target.value })}
                />
              </label>
              <label className="field">
                <span>HMAC Signing Secret (optional)</span>
                <input
                  type="password"
                  value={tool.hmac_secret || ""}
                  placeholder="X-Arohha-Signature secret"
                  autoComplete="off"
                  onChange={(e) => updateTool(idx, { hmac_secret: e.target.value })}
                />
              </label>
              <label className="field">
                <span>Test Payload JSON</span>
                <input
                  value={tool.sampleArgsJson}
                  onChange={(e) => updateTool(idx, { sampleArgsJson: e.target.value })}
                />
              </label>
            </div>

            <div className="row" style={{ gap: 8, justifyContent: "space-between", alignItems: "center" }}>
              <div className="row" style={{ gap: 8 }}>
                <button
                  type="button"
                  className="btn"
                  disabled={!tool.endpoint_url.trim() || testingIndex === idx}
                  onClick={() => void runLiveTest(idx)}
                >
                  {testingIndex === idx ? "Testing Endpoint…" : "Test Endpoint Now"}
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => setTools((prev) => prev.filter((_, i) => i !== idx))}
                >
                  Remove
                </button>
              </div>
              {testResult[idx] ? (
                <span
                  className="mono"
                  style={{
                    fontSize: 12,
                    color: testResult[idx].ok ? "var(--ok, #16a34a)" : "var(--bad, #dc2626)",
                  }}
                >
                  {testResult[idx].text}
                </span>
              ) : null}
            </div>
          </div>
        ))
      )}

      <div>
        <button className="btn btn-primary" type="submit">
          Save Live Connectors
        </button>
      </div>
    </form>
  );
}
