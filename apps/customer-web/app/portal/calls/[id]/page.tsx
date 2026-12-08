import {
  ArrowLeft,
  ChatCircleDots,
  ClipboardText,
  Flag,
  Info,
  WarningCircle,
} from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";
import { Fragment } from "react";

import { CustomerCallProof } from "@/components/customer-call-proof";
import { ErrorNotice, PageHeader, Panel, StatusPill, tryLoad } from "@/components/portal-ui";
import { getCallDetail, listAgents } from "@/lib/customer-api";
import {
  directionLabel,
  formatDateTimeIST,
  formatDuration,
  formatPhone,
  formatRupeesFromPaise,
  languageName,
  outcomeLabel,
  outcomeTone,
  readableSummary,
  sentimentLabel,
} from "@/lib/format";

export const dynamic = "force-dynamic";

function plainValue(val: unknown): string {
  if (val === null || val === undefined || val === "") return "Not given";
  if (typeof val === "boolean") return val ? "Yes" : "No";
  if (typeof val === "string" || typeof val === "number") return String(val);
  if (Array.isArray(val)) return val.map(plainValue).join(", ");
  if (typeof val === "object") {
    return Object.entries(val as Record<string, unknown>)
      .map(([k, v]) => `${labelOf(k)}: ${plainValue(v)}`)
      .join(", ");
  }
  return String(val);
}

function labelOf(key: string): string {
  const words = key.replaceAll("_", " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function seconds(ms: number | null | undefined): string | null {
  return typeof ms === "number" ? `${(ms / 1000).toFixed(1)} s` : null;
}

export default async function CustomerCallDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const [loaded, agentsRes] = await Promise.all([tryLoad(() => getCallDetail(id)), tryLoad(() => listAgents())]);
  const detail = loaded.data;
  const employee = detail?.agent_id ? (agentsRes.data ?? []).find((a) => a.agent_id === detail.agent_id) : undefined;

  if (!detail) {
    return (
      <>
        <PageHeader title="Conversation" subtitle={`Call ${id.slice(0, 8)}`}>
          <Link className="btn" href="/portal/calls">
            <ArrowLeft size={16} aria-hidden /> All conversations
          </Link>
        </PageHeader>
        {loaded.error ? <ErrorNotice error={loaded.error} /> : null}
      </>
    );
  }

  const ext = detail.structured_extraction ?? {};
  const outcome = outcomeLabel(ext.outcome);
  const talked = ext.outcome !== "VOICEMAIL_OR_NO_ANSWER";
  const score = talked && typeof ext.qualification_score === "number" ? ext.qualification_score : null;
  const sentiment = sentimentLabel(ext.sentiment);
  const summary = readableSummary(ext.summary_en);
  const nextAction = typeof ext.next_action === "string" && ext.next_action ? ext.next_action : null;
  const callbackAt = typeof ext.callback_at === "string" && ext.callback_at ? ext.callback_at : null;
  const slots =
    ext.captured_slots && typeof ext.captured_slots === "object" && !Array.isArray(ext.captured_slots)
      ? Object.entries(ext.captured_slots as Record<string, unknown>).filter(([, v]) => v !== null && v !== "")
      : [];
  const bookings = Array.isArray(ext.bookings) ? (ext.bookings as unknown[]) : [];
  const objections = Array.isArray(ext.objections) ? (ext.objections as unknown[]).map(String) : [];
  const whatsapp = Array.isArray(ext.whatsapp_requests) ? (ext.whatsapp_requests as unknown[]).map(String) : [];
  const known = new Set([
    "outcome",
    "qualification_score",
    "sentiment",
    "summary_en",
    "next_action",
    "callback_at",
    "captured_slots",
    "bookings",
    "objections",
    "whatsapp_requests",
    "do_not_call",
  ]);
  const otherFields = Object.entries(ext).filter(([k, v]) => !known.has(k) && v !== null && v !== "");
  const hasExtraction = Object.keys(ext).length > 0;

  const direction = (detail.direction ?? "").toUpperCase();
  const persona = employee?.persona_name ?? "your employee";
  const title = direction === "WEBRTC_SIM" ? "Test from your browser" : formatPhone(detail.caller_e164);
  const languages = detail.detected_languages.map((l) => languageName(l)).join(", ");
  const typical = seconds(detail.p50_turn_latency_ms);
  const slowest = seconds(detail.p95_turn_latency_ms);

  return (
    <>
      <PageHeader
        eyebrow={`${directionLabel(detail.direction)} call · ${formatDateTimeIST(detail.started_at)}`}
        title={title}
        subtitle={[`With ${persona}`, formatDuration(detail.duration_seconds), languages].filter(Boolean).join(" · ")}
      >
        <Link className="btn" href="/portal/calls">
          <ArrowLeft size={16} aria-hidden /> All conversations
        </Link>
        {employee ? (
          <Link className="btn" href={`/portal/agents/${employee.agent_id}`}>
            Open {employee.persona_name}
          </Link>
        ) : null}
      </PageHeader>

      {detail.call_status === "ESCALATED_NEEDS_YOU" ? (
        <div className="notice" data-tone="warn">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <span>
            {persona} was asked something it could not answer from your business knowledge, so it promised a callback
            instead of guessing.{" "}
            <Link href="/portal/escalations" style={{ fontWeight: 600, textDecoration: "underline" }}>
              Reply in Needs you
            </Link>
          </span>
        </div>
      ) : null}
      {detail.call_status === "MISSED_1601_WA_SENT" ? (
        <div className="notice" data-tone="warn">
          <ChatCircleDots size={18} weight="fill" aria-hidden />
          <span>This call was missed. The caller was sent a WhatsApp message so the conversation can continue.</span>
        </div>
      ) : null}
      {ext.do_not_call === true ? (
        <div className="notice" data-tone="bad">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <span>The caller asked not to be called again.</span>
        </div>
      ) : null}

      <div className="grid-main-aside">
        <CustomerCallProof
          callId={detail.call_id}
          entries={Array.isArray(detail.transcript_redacted) ? detail.transcript_redacted : []}
          hasRecording={Boolean(detail.has_recording)}
          employeeName={employee?.persona_name}
        />

        <div className="stack">
          <Panel
            title="Outcome"
            icon={<Flag size={16} aria-hidden />}
            foot={
              hasExtraction ? (
                <details className="disclosure" style={{ width: "100%" }}>
                  <summary>Raw data</summary>
                  <div className="disclosure-body">
                    <pre className="code-block" style={{ margin: 0 }}>
                      {JSON.stringify(detail.structured_extraction, null, 2)}
                    </pre>
                  </div>
                </details>
              ) : undefined
            }
          >
            {hasExtraction ? (
              <div className="stack-sm">
                <div className="cluster">
                  {outcome ? (
                    <span className="badge" data-tone={outcomeTone(ext.outcome)}>
                      {outcome}
                    </span>
                  ) : null}
                  {score !== null ? <span className="badge tabular">Lead score {score}/100</span> : null}
                  {sentiment ? <span className="badge">Mood: {sentiment}</span> : null}
                </div>
                {summary ? <p style={{ margin: 0, fontSize: 14 }}>{summary}</p> : null}
                <dl className="kv">
                  {nextAction ? (
                    <>
                      <dt>Next step</dt>
                      <dd>{nextAction}</dd>
                    </>
                  ) : null}
                  {callbackAt ? (
                    <>
                      <dt>Call back at</dt>
                      <dd>{formatDateTimeIST(callbackAt)}</dd>
                    </>
                  ) : null}
                </dl>
              </div>
            ) : (
              <p className="muted" style={{ margin: 0, fontSize: 14 }}>
                No outcome was recorded. Outcomes are written a few seconds after a call ends.
              </p>
            )}
          </Panel>

          <Panel title="What the caller shared" icon={<ClipboardText size={16} aria-hidden />}>
            {slots.length === 0 &&
            bookings.length === 0 &&
            objections.length === 0 &&
            whatsapp.length === 0 &&
            otherFields.length === 0 ? (
              <p className="muted" style={{ margin: 0, fontSize: 14 }}>
                No names, dates or requests were captured on this call.
              </p>
            ) : (
              <dl className="kv">
                {slots.map(([key, value]) => (
                  <Fragment key={key}>
                    <dt>{labelOf(key)}</dt>
                    <dd>{plainValue(value)}</dd>
                  </Fragment>
                ))}
                {bookings.length > 0 ? (
                  <>
                    <dt>Bookings</dt>
                    <dd>
                      {bookings.map((b, i) => (
                        <div key={i}>{plainValue(b)}</div>
                      ))}
                    </dd>
                  </>
                ) : null}
                {objections.length > 0 ? (
                  <>
                    <dt>Concerns raised</dt>
                    <dd>{objections.join(", ")}</dd>
                  </>
                ) : null}
                {whatsapp.length > 0 ? (
                  <>
                    <dt>Asked on WhatsApp for</dt>
                    <dd>{whatsapp.join(", ")}</dd>
                  </>
                ) : null}
                {otherFields.map(([key, value]) => (
                  <Fragment key={key}>
                    <dt>{labelOf(key)}</dt>
                    <dd>{plainValue(value)}</dd>
                  </Fragment>
                ))}
              </dl>
            )}
          </Panel>

          <Panel title="Call details" icon={<Info size={16} aria-hidden />}>
            <dl className="kv">
              <dt>Result</dt>
              <dd>
                <StatusPill status={detail.call_status} />
              </dd>
              <dt>Billed</dt>
              <dd className="tabular">{formatRupeesFromPaise(detail.charged_amount_paise)}</dd>
              <dt>Reply speed</dt>
              <dd className="tabular">
                {typical ? `${typical} typical${slowest ? `, ${slowest} slowest` : ""}` : "Not measured"}
              </dd>
              <dt>Guesses refused</dt>
              <dd className="tabular" title="Times the employee declined to answer something not in your business knowledge">
                {detail.zero_guess_intercepts}
              </dd>
              <dt>Interruptions</dt>
              <dd className="tabular">{detail.barge_in_count}</dd>
              {detail.did_or_trunk_e164?.startsWith("+") ? (
                <>
                  <dt>{direction === "INBOUND" ? "Number called" : "Called from"}</dt>
                  <dd className="tabular">{formatPhone(detail.did_or_trunk_e164)}</dd>
                </>
              ) : null}
              {detail.call_objective ? (
                <>
                  <dt>Goal</dt>
                  <dd>{detail.call_objective}</dd>
                </>
              ) : null}
              <dt>Call ID</dt>
              <dd className="tabular faint" title={detail.call_id}>
                {detail.call_id.slice(0, 8)}
              </dd>
            </dl>
          </Panel>
        </div>
      </div>
    </>
  );
}
