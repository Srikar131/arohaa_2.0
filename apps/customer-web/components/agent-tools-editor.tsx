"use client";

import {
  CheckCircle,
  FloppyDisk,
  Play,
  PlugsConnected,
  Plus,
  ShieldCheck,
  Trash,
  WarningCircle,
  X,
} from "@phosphor-icons/react";
import { useState } from "react";
import { useFormStatus } from "react-dom";

import { SecretField } from "@/components/secret-field";
import type { LiveToolConnector } from "@/lib/customer-api";

/** Call skills the voice orchestrator has built in, in words an owner knows. Keys match its tool names. */
const BUILT_IN_SKILLS: Record<string, string> = {
  capture_lead_details: "Notes the caller's name, need, budget and timeline",
  book_appointment: "Takes appointment and visit requests",
  schedule_callback: "Schedules a callback when asked",
  request_human_transfer: "Hands difficult calls to a person",
  mark_do_not_call: "Stops calling anyone who asks",
  send_whatsapp_info: "Queues details to send on WhatsApp",
};

/** Limits the orchestrator applies to every lookup. */
const MAX_DETAILS = 8;
const CALL_WAIT_MS = 3500;

interface Detail {
  name: string;
  description: string;
  required: boolean;
  sample: string;
}

interface Lookup {
  id: number;
  name: string;
  description: string;
  endpoint_url: string;
  method: "GET" | "POST";
  auth_token: string;
  hmac_secret: string;
  /** Saved by an earlier version of this screen. Calls never read it; it is kept so saving loses nothing. */
  spoken_key?: string;
  details: Detail[];
}

type TestState =
  | { phase: "running" }
  | {
      phase: "done";
      ok: boolean;
      status?: number;
      ms?: number;
      response: unknown;
    }
  | { phase: "error"; message: string };

type Tone = "ok" | "warn" | "bad";

let lookupSeq = 0;
const nextLookupId = () => ++lookupSeq;

function blankDetail(): Detail {
  return { name: "", description: "", required: true, sample: "" };
}

function blankLookup(): Lookup {
  return {
    id: nextLookupId(),
    name: "",
    description: "",
    endpoint_url: "",
    method: "POST",
    auth_token: "",
    hmac_secret: "",
    details: [blankDetail()],
  };
}

/** The same clean-up calls apply, so the name you see is the name that is used. */
function cleanName(raw: string, max = 48) {
  return raw
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, max);
}

function nameProblem(lookups: Lookup[], index: number): string | null {
  const current = lookups[index];
  if (!current) return null;
  const name = cleanName(current.name);
  if (!name) return "Give this lookup a name, like check_order_status.";
  if (name.length < 2 || !/^[a-z]/.test(name))
    return "Start the name with a letter and use at least two characters.";
  if (name in BUILT_IN_SKILLS)
    return "A built-in skill already uses this name. Pick another.";
  if (lookups.some((l, i) => i < index && cleanName(l.name) === name))
    return "Another lookup already uses this name.";
  return null;
}

const PRIVATE_V4 = [
  /^0\./,
  /^10\./,
  /^127\./,
  /^169\.254\./,
  /^192\.168\./,
  /^172\.(1[6-9]|2\d|3[01])\./,
];

/** A friendly early warning. Arohha checks every address again on the server and during calls. */
function addressProblem(raw: string): string | null {
  const value = raw.trim();
  if (!value) return null;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return "Enter the full address, starting with https://";
  }
  if (url.protocol !== "https:")
    return "Calls only use secure addresses that start with https://";
  const host = url.hostname.toLowerCase().replace(/\.$/, "");
  const v6 = host.startsWith("[") ? host.slice(1, -1) : null;
  const internal =
    v6 !== null
      ? v6 === "::1" || v6 === "::" || /^(fe[89ab]|fc|fd)/.test(v6)
      : host === "localhost" ||
        host.endsWith(".local") ||
        host.endsWith(".internal") ||
        !host.includes(".") ||
        PRIVATE_V4.some((re) => re.test(host));
  return internal
    ? "Use an address that works from the internet, not one inside your own network."
    : null;
}

function hostOf(raw: string): string | null {
  try {
    return new URL(raw.trim()).host;
  } catch {
    return null;
  }
}

function withStop(text: string) {
  return /[.?!।]$/.test(text) ? text : `${text}.`;
}

/** The English line your employee gets back from a reply, worked out the way live calls do it. */
function spokenSummary(name: string, data: unknown): string {
  const obj: Record<string, unknown> =
    data && typeof data === "object" && !Array.isArray(data)
      ? (data as Record<string, unknown>)
      : Array.isArray(data)
        ? { count: data.length, items: data }
        : { result: String(data ?? "") };
  for (const key of ["spoken_en", "spoken", "voice_reply", "message"]) {
    const value = obj[key];
    if (typeof value === "string" && value.trim())
      return withStop(value.trim().split(/\s+/).join(" ").slice(0, 260));
  }
  const facts = Object.entries(obj)
    .filter(
      ([k, v]) =>
        !k.startsWith("_") &&
        ["string", "number", "boolean"].includes(typeof v) &&
        String(v).trim(),
    )
    .slice(0, 4);
  if (facts.length === 0)
    return `I fetched the live ${name.replaceAll("_", " ")} details for you.`;
  return `Here are the live details: ${facts.map(([k, v]) => `${k.replaceAll("_", " ")} is ${String(v).trim()}`).join(", ")}.`;
}

function pretty(data: unknown): string {
  if (typeof data === "string") return data || "(empty reply)";
  try {
    return JSON.stringify(data, null, 2);
  } catch {
    return String(data);
  }
}

function verdictFor(
  test: TestState | undefined,
  lookup: Lookup,
): { tone: Tone; title: string; detail: string } | null {
  if (!test || test.phase === "running") return null;
  if (test.phase === "error")
    return {
      tone: "bad",
      title: "The test did not run.",
      detail: test.message,
    };
  if (!test.ok) {
    return {
      tone: "bad",
      title: "It did not work.",
      detail: test.status
        ? `HTTP ${test.status}. The reply is below.`
        : "The reply is below.",
    };
  }
  const problem = addressProblem(lookup.endpoint_url);
  if (problem)
    return {
      tone: "warn",
      title: "It answered, but calls cannot use this address.",
      detail: problem,
    };
  if (typeof test.response === "string") {
    return {
      tone: "warn",
      title: "It answered, but not with JSON.",
      detail:
        "Calls need a JSON reply sent with Content-Type: application/json.",
    };
  }
  const ms = test.ms ?? 0;
  if (ms > CALL_WAIT_MS) {
    return {
      tone: "warn",
      title: "It works, but too slowly for calls.",
      detail: `It took ${(ms / 1000).toFixed(1)} seconds. Calls stop waiting after 3.5 seconds.`,
    };
  }
  return { tone: "ok", title: "It works.", detail: `Answered in ${ms} ms.` };
}

function fromSaved(tool: LiveToolConnector): Lookup {
  const params = Array.isArray(tool.parameters)
    ? (tool.parameters as unknown[])
    : [];
  return {
    id: nextLookupId(),
    name: tool.name ?? "",
    description: tool.description ?? "",
    endpoint_url: tool.endpoint_url ?? "",
    method: tool.method === "GET" ? "GET" : "POST",
    auth_token: tool.auth_token ?? "",
    hmac_secret: tool.hmac_secret ?? "",
    spoken_key: tool.spoken_key,
    details: params.map((p) =>
      typeof p === "string"
        ? { name: p, description: "", required: false, sample: "" }
        : {
            name: String((p as { name?: unknown })?.name ?? ""),
            description: String(
              (p as { description?: unknown })?.description ?? "",
            ),
            required: Boolean((p as { required?: unknown })?.required),
            sample: "",
          },
    ),
  };
}

function serialize(lookups: Lookup[]) {
  return JSON.stringify(
    lookups
      .filter((l) => l.endpoint_url.trim())
      .map((l) => ({
        name: cleanName(l.name),
        description:
          l.description.trim() || "Look up live details for the caller",
        endpoint_url: l.endpoint_url.trim(),
        method: l.method,
        ...(l.auth_token.trim() ? { auth_token: l.auth_token.trim() } : {}),
        ...(l.hmac_secret.trim() ? { hmac_secret: l.hmac_secret.trim() } : {}),
        ...(l.spoken_key?.trim() ? { spoken_key: l.spoken_key.trim() } : {}),
        parameters: l.details
          .filter((d) => cleanName(d.name, 40))
          .slice(0, MAX_DETAILS)
          .map((d) => ({
            name: cleanName(d.name, 40),
            description: d.description.trim().slice(0, 160),
            required: d.required,
          })),
      })),
  );
}

function SaveButton({ blocked }: { blocked: boolean }) {
  const { pending } = useFormStatus();
  return (
    <button
      className="btn btn-primary"
      type="submit"
      disabled={blocked || pending}
    >
      <FloppyDisk size={16} aria-hidden />
      {pending ? "Saving..." : "Save lookups"}
    </button>
  );
}

export function AgentToolsEditor({
  agentId,
  personaName,
  builtInTools,
  initialTools,
  saveAction,
}: {
  agentId: string;
  personaName: string;
  builtInTools: string[];
  initialTools: LiveToolConnector[];
  saveAction: (formData: FormData) => void | Promise<void>;
}) {
  const [lookups, setLookups] = useState<Lookup[]>(() =>
    initialTools.map(fromSaved),
  );
  const [tests, setTests] = useState<Record<number, TestState>>({});

  const clearTest = (id: number) =>
    setTests((prev) => {
      if (!(id in prev)) return prev;
      const next = { ...prev };
      delete next[id];
      return next;
    });

  const patch = (id: number, change: Partial<Lookup>) => {
    setLookups((prev) =>
      prev.map((l) => (l.id === id ? { ...l, ...change } : l)),
    );
    if (
      "endpoint_url" in change ||
      "method" in change ||
      "auth_token" in change ||
      "hmac_secret" in change
    ) {
      clearTest(id);
    }
  };

  const patchDetails = (
    id: number,
    update: (details: Detail[]) => Detail[],
  ) => {
    setLookups((prev) =>
      prev.map((l) => (l.id === id ? { ...l, details: update(l.details) } : l)),
    );
    clearTest(id);
  };

  const removeLookup = (id: number) => {
    setLookups((prev) => prev.filter((l) => l.id !== id));
    clearTest(id);
  };

  const runTest = async (lookup: Lookup) => {
    const url = lookup.endpoint_url.trim();
    if (!url) return;
    setTests((prev) => ({ ...prev, [lookup.id]: { phase: "running" } }));
    const sample = Object.fromEntries(
      lookup.details
        .map((d) => [cleanName(d.name, 40), d.sample.trim()] as const)
        .filter(([key]) => key),
    );
    let result: TestState;
    try {
      const res = await fetch(
        `/api/agents/${encodeURIComponent(agentId)}/test-tool`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            endpoint_url: url,
            method: lookup.method,
            auth_token: lookup.auth_token.trim() || null,
            hmac_secret: lookup.hmac_secret.trim() || null,
            sample_args: sample,
          }),
        },
      );
      const payload = (await res.json().catch(() => null)) as {
        ok?: boolean;
        status_code?: number;
        latency_ms?: number;
        response?: unknown;
        error?: string;
      } | null;
      result =
        !res.ok || !payload
          ? {
              phase: "error",
              message:
                payload?.error ??
                `The test could not run (HTTP ${res.status}).`,
            }
          : {
              phase: "done",
              ok: Boolean(payload.ok),
              status: payload.status_code,
              ms: payload.latency_ms,
              response: payload.response,
            };
    } catch {
      result = {
        phase: "error",
        message:
          "The test could not reach Arohha. Check your connection and try again.",
      };
    }
    setTests((prev) => ({ ...prev, [lookup.id]: result }));
  };

  const problems = lookups.map((l, i) =>
    l.endpoint_url.trim()
      ? (nameProblem(lookups, i) ?? addressProblem(l.endpoint_url))
      : null,
  );
  const blocked = problems.some(Boolean);
  const withoutAddress = lookups.filter((l) => !l.endpoint_url.trim()).length;
  const skills = builtInTools.filter((t) => t in BUILT_IN_SKILLS);
  const showFoot = lookups.length > 0 || initialTools.length > 0;

  return (
    <form action={saveAction} className="grid-main-aside">
      <input type="hidden" name="agent_id" value={agentId} />
      <input type="hidden" name="live_tools_json" value={serialize(lookups)} />

      <section className="panel" aria-labelledby="lookups-title">
        <div className="panel-head">
          <div>
            <h2 className="panel-title" id="lookups-title">
              <PlugsConnected size={16} aria-hidden /> Live lookups
            </h2>
            <p className="panel-sub">
              Let {personaName} check your own systems during a call, like order
              status, free slots or stock, and answer with what it finds.
            </p>
          </div>
          {lookups.length > 0 ? (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setLookups((prev) => [...prev, blankLookup()])}
            >
              <Plus size={14} aria-hidden /> Add a lookup
            </button>
          ) : null}
        </div>

        <div className="panel-body">
          {lookups.length === 0 ? (
            <div className="empty">
              <span className="empty-icon" aria-hidden>
                <PlugsConnected size={20} />
              </span>
              <strong>No lookups yet</strong>
              <p>
                {personaName} answers from your business knowledge. Add a lookup
                when callers ask about things that change by the minute, like an
                order, a booking or what is in stock.
              </p>
              <div className="cluster">
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => setLookups([blankLookup()])}
                >
                  <Plus size={14} aria-hidden /> Add a lookup
                </button>
              </div>
            </div>
          ) : (
            <div className="stack">
              {lookups.map((lookup, index) => {
                const showName = Boolean(
                  lookup.name.trim() || lookup.endpoint_url.trim(),
                );
                const nameErr = showName ? nameProblem(lookups, index) : null;
                const addressErr = addressProblem(lookup.endpoint_url);
                const test = tests[lookup.id];
                const verdict = verdictFor(test, lookup);
                const title = cleanName(lookup.name) || "New lookup";
                const host = hostOf(lookup.endpoint_url);
                const hasSecurity = Boolean(
                  lookup.auth_token.trim() || lookup.hmac_secret.trim(),
                );
                const headBadge: { tone: Tone; label: string } | null =
                  problems[index]
                    ? { tone: "bad", label: "Needs a fix" }
                    : verdict
                      ? {
                          tone: verdict.tone,
                          label:
                            verdict.tone === "ok"
                              ? "Works"
                              : verdict.tone === "warn"
                                ? "Check the test"
                                : "Test failed",
                        }
                      : null;

                return (
                  <article
                    key={lookup.id}
                    className="tool-block"
                    data-problem={problems[index] ? "true" : undefined}
                    aria-label={title}
                  >
                    <header className="tool-block-head">
                      <span
                        className="glyph"
                        data-tone={headBadge?.tone === "ok" ? "ok" : undefined}
                        aria-hidden
                      >
                        <PlugsConnected size={16} />
                      </span>
                      <span className="list-row-main">
                        <span className="list-row-title mono">{title}</span>
                        <span className="list-row-sub">
                          {host
                            ? `${lookup.method} to ${host}`
                            : "No web address yet"}
                          {hasSecurity ? " · secured" : ""}
                        </span>
                      </span>
                      {headBadge ? (
                        <span className="badge" data-tone={headBadge.tone}>
                          {headBadge.label}
                        </span>
                      ) : null}
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={() => removeLookup(lookup.id)}
                        aria-label={`Remove ${title}`}
                      >
                        <Trash size={14} aria-hidden /> Remove
                      </button>
                    </header>

                    <div className="tool-block-body">
                      <div className="form-grid">
                        <label className="field">
                          <span>Name</span>
                          <input
                            className="input mono"
                            value={lookup.name}
                            maxLength={48}
                            placeholder="check_order_status"
                            spellCheck={false}
                            aria-invalid={nameErr ? true : undefined}
                            onChange={(e) =>
                              patch(lookup.id, { name: e.target.value })
                            }
                          />
                          {nameErr ? (
                            <span className="field-error">{nameErr}</span>
                          ) : (
                            <span className="field-hint">
                              Lowercase letters, numbers and underscores.
                            </span>
                          )}
                        </label>
                        <label className="field">
                          <span>When to use it</span>
                          <input
                            value={lookup.description}
                            maxLength={240}
                            placeholder="When a caller asks where their order is"
                            onChange={(e) =>
                              patch(lookup.id, { description: e.target.value })
                            }
                          />
                          <span className="field-hint">
                            {personaName} reads this to decide when to look
                            something up.
                          </span>
                        </label>
                      </div>

                      <div className="tool-address">
                        <div className="field">
                          <span>Method</span>
                          <div
                            className="segmented"
                            role="group"
                            aria-label={`Request method for ${title}`}
                          >
                            {(["POST", "GET"] as const).map((m) => (
                              <button
                                key={m}
                                type="button"
                                aria-pressed={lookup.method === m}
                                onClick={() => patch(lookup.id, { method: m })}
                              >
                                {m}
                              </button>
                            ))}
                          </div>
                        </div>
                        <label className="field">
                          <span>Web address</span>
                          <input
                            className="input mono"
                            type="url"
                            inputMode="url"
                            value={lookup.endpoint_url}
                            placeholder="https://api.yourbusiness.in/order-status"
                            spellCheck={false}
                            aria-invalid={addressErr ? true : undefined}
                            onChange={(e) =>
                              patch(lookup.id, { endpoint_url: e.target.value })
                            }
                          />
                          {addressErr ? (
                            <span className="field-error">{addressErr}</span>
                          ) : (
                            <span className="field-hint">
                              {lookup.method === "POST"
                                ? "Arohha sends the details as a JSON body."
                                : "Arohha adds the details to the address as query parameters."}
                              {lookup.endpoint_url.trim()
                                ? ""
                                : " Lookups without an address are not saved."}
                            </span>
                          )}
                        </label>
                      </div>

                      <div className="field">
                        <span>Details to collect first</span>
                        <span className="field-hint" style={{ marginTop: -2 }}>
                          {personaName} asks the caller for these, then sends
                          them to your address. Every call also sends{" "}
                          <code>caller_phone</code>, the caller&apos;s number.
                        </span>
                        <div className="repeat-rows" style={{ marginTop: 6 }}>
                          {lookup.details.map((detail, di) => (
                            <div
                              className="repeat-row"
                              data-cols="param"
                              key={di}
                            >
                              <label className="field">
                                <span
                                  className={
                                    di === 0 ? undefined : "visually-hidden"
                                  }
                                >
                                  Detail
                                </span>
                                <input
                                  className="input mono"
                                  value={detail.name}
                                  maxLength={40}
                                  placeholder="order_id"
                                  spellCheck={false}
                                  onChange={(e) =>
                                    patchDetails(lookup.id, (ds) =>
                                      ds.map((d, i) =>
                                        i === di
                                          ? { ...d, name: e.target.value }
                                          : d,
                                      ),
                                    )
                                  }
                                />
                              </label>
                              <label className="field">
                                <span
                                  className={
                                    di === 0 ? undefined : "visually-hidden"
                                  }
                                >
                                  What it is
                                </span>
                                <input
                                  value={detail.description}
                                  maxLength={160}
                                  placeholder="The order number on their receipt"
                                  onChange={(e) =>
                                    patchDetails(lookup.id, (ds) =>
                                      ds.map((d, i) =>
                                        i === di
                                          ? {
                                              ...d,
                                              description: e.target.value,
                                            }
                                          : d,
                                      ),
                                    )
                                  }
                                />
                              </label>
                              <label className="field">
                                <span
                                  className={
                                    di === 0 ? undefined : "visually-hidden"
                                  }
                                >
                                  Sample for the test
                                </span>
                                <input
                                  value={detail.sample}
                                  placeholder="ORD-1001"
                                  onChange={(e) =>
                                    patchDetails(lookup.id, (ds) =>
                                      ds.map((d, i) =>
                                        i === di
                                          ? { ...d, sample: e.target.value }
                                          : d,
                                      ),
                                    )
                                  }
                                />
                              </label>
                              <label className="check">
                                <input
                                  type="checkbox"
                                  checked={detail.required}
                                  onChange={(e) =>
                                    patchDetails(lookup.id, (ds) =>
                                      ds.map((d, i) =>
                                        i === di
                                          ? { ...d, required: e.target.checked }
                                          : d,
                                      ),
                                    )
                                  }
                                />
                                <span>Required</span>
                              </label>
                              <button
                                type="button"
                                className="btn btn-ghost btn-sm"
                                aria-label={`Remove detail ${detail.name || di + 1}`}
                                onClick={() =>
                                  patchDetails(lookup.id, (ds) =>
                                    ds.filter((_, i) => i !== di),
                                  )
                                }
                                style={{ minHeight: 36 }}
                              >
                                <X size={14} aria-hidden />
                              </button>
                            </div>
                          ))}
                        </div>
                        <div style={{ marginTop: 8 }}>
                          {lookup.details.length < MAX_DETAILS ? (
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() =>
                                patchDetails(lookup.id, (ds) => [
                                  ...ds,
                                  blankDetail(),
                                ])
                              }
                            >
                              <Plus size={14} aria-hidden /> Add a detail
                            </button>
                          ) : (
                            <span className="field-hint">
                              That is the most a lookup can collect.
                            </span>
                          )}
                        </div>
                      </div>

                      <details
                        className="disclosure"
                        open={hasSecurity || undefined}
                      >
                        <summary>
                          <span className="cluster" style={{ gap: 8 }}>
                            <ShieldCheck size={16} aria-hidden />
                            Prove requests come from Arohha
                            {hasSecurity ? (
                              <span className="badge" data-tone="ok">
                                On
                              </span>
                            ) : (
                              <span
                                className="faint"
                                style={{ fontWeight: 400 }}
                              >
                                Optional
                              </span>
                            )}
                          </span>
                        </summary>
                        <div className="disclosure-body form-grid">
                          <SecretField
                            label="Access token"
                            value={lookup.auth_token}
                            onValueChange={(v) =>
                              patch(lookup.id, { auth_token: v })
                            }
                            hint="Sent with every request as Authorization: Bearer and the token."
                          />
                          <SecretField
                            label="Signing secret"
                            value={lookup.hmac_secret}
                            onValueChange={(v) =>
                              patch(lookup.id, { hmac_secret: v })
                            }
                            hint="Signs POST requests. X-Arohha-Signature is the hex HMAC-SHA256 of X-Arohha-Timestamp, a full stop and the body."
                          />
                        </div>
                      </details>

                      <div className="stack-sm">
                        <div className="cluster" style={{ gap: 10 }}>
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={
                              !lookup.endpoint_url.trim() ||
                              test?.phase === "running"
                            }
                            onClick={() => void runTest(lookup)}
                          >
                            <Play size={14} weight="fill" aria-hidden />
                            {test?.phase === "running"
                              ? "Testing..."
                              : "Test this lookup"}
                          </button>
                          <span className="faint" style={{ fontSize: 12.5 }}>
                            Sends the sample details to your address now.
                            Nothing is saved.
                          </span>
                        </div>

                        <div aria-live="polite" className="stack-sm">
                          {verdict ? (
                            <p
                              className="notice"
                              data-tone={verdict.tone}
                              style={{ margin: 0 }}
                            >
                              {verdict.tone === "ok" ? (
                                <CheckCircle
                                  size={18}
                                  weight="fill"
                                  aria-hidden
                                />
                              ) : (
                                <WarningCircle
                                  size={18}
                                  weight="fill"
                                  aria-hidden
                                />
                              )}
                              <span>
                                <strong>{verdict.title}</strong>{" "}
                                {verdict.detail}
                              </span>
                            </p>
                          ) : null}
                          {test?.phase === "done" &&
                          test.ok &&
                          typeof test.response !== "string" ? (
                            <div className="inset" style={{ fontSize: 13.5 }}>
                              <span
                                className="faint"
                                style={{
                                  display: "block",
                                  fontSize: 12,
                                  marginBottom: 2,
                                }}
                              >
                                {personaName} gets back
                              </span>
                              {spokenSummary(
                                cleanName(lookup.name) || "lookup",
                                test.response,
                              )}
                            </div>
                          ) : null}
                          {test?.phase === "done" ? (
                            <div className="code-block">
                              <div className="code-block-head">
                                <span>Reply from your address</span>
                                <span className="tabular">
                                  {test.status ? `HTTP ${test.status}` : ""}
                                  {typeof test.ms === "number"
                                    ? ` · ${test.ms} ms`
                                    : ""}
                                </span>
                              </div>
                              <pre>
                                <code>{pretty(test.response)}</code>
                              </pre>
                            </div>
                          ) : null}
                        </div>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </div>

        {showFoot ? (
          <div className="panel-foot spread">
            <span
              className={blocked ? "text-bad" : "faint"}
              style={{ fontSize: 12.5 }}
            >
              {blocked
                ? "Fix the marked fields to save."
                : withoutAddress > 0
                  ? `${withoutAddress} ${withoutAddress === 1 ? "lookup has" : "lookups have"} no web address and will not be saved.`
                  : `${personaName} uses saved lookups from the next call.`}
            </span>
            <SaveButton blocked={blocked} />
          </div>
        ) : null}
      </section>

      <div className="stack">
        <section className="panel" aria-labelledby="lookup-rules-title">
          <div className="panel-head">
            <div>
              <h2 className="panel-title" id="lookup-rules-title">
                What your address needs to do
              </h2>
              <p className="panel-sub">
                Share this with whoever runs your software.
              </p>
            </div>
          </div>
          <div className="panel-body stack-sm">
            <ol className="plain-steps">
              <li>
                Accept a POST with the details as JSON, or a GET with them in
                the address.
              </li>
              <li>Reply within 3.5 seconds, as JSON.</li>
              <li>
                Put the exact sentence in <code>spoken_en</code>,{" "}
                <code>spoken_hi</code> or <code>spoken_te</code> for each
                language, or in <code>message</code> for all. Without one,{" "}
                {personaName} uses up to four simple fields.
              </li>
            </ol>
            <div className="code-block">
              <div className="code-block-head">
                <span>Example reply</span>
              </div>
              <pre style={{ whiteSpace: "pre-wrap" }}>
                <code>{`{\n  "spoken_en": "It ships on Friday.",\n  "status": "shipped",\n  "eta": "Friday"\n}`}</code>
              </pre>
            </div>
          </div>
        </section>

        <section className="panel" aria-labelledby="built-in-title">
          <div className="panel-head">
            <div>
              <h2 className="panel-title" id="built-in-title">
                Already built in
              </h2>
              <p className="panel-sub">
                {personaName} does these on calls with no setup.
              </p>
            </div>
          </div>
          <div className="panel-body">
            {skills.length > 0 ? (
              <ul
                className="stack-sm"
                style={{ listStyle: "none", margin: 0, padding: 0, gap: 8 }}
              >
                {skills.map((skill) => (
                  <li
                    key={skill}
                    className="cluster"
                    style={{ gap: 8, flexWrap: "nowrap", fontSize: 13.5 }}
                  >
                    <CheckCircle
                      size={16}
                      weight="fill"
                      className="text-ok"
                      aria-hidden
                      style={{ flexShrink: 0 }}
                    />
                    {BUILT_IN_SKILLS[skill]}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted" style={{ margin: 0, fontSize: 13.5 }}>
                None turned on for {personaName}.
              </p>
            )}
          </div>
        </section>
      </div>
    </form>
  );
}
