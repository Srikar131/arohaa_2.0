import Link from "next/link";

import { CustomerCallProof } from "@/components/customer-call-proof";
import { ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import { getCallDetail } from "@/lib/customer-api";
import { formatDateTimeIST, formatDuration, formatRupeesFromPaise } from "@/lib/format";

export const dynamic = "force-dynamic";

function formatExtractionValue(val: unknown): string {
  if (val === null || val === undefined || val === "") return "—";
  if (typeof val === "boolean") return val ? "Yes" : "No";
  if (typeof val === "string" || typeof val === "number") return String(val);
  return JSON.stringify(val);
}

export default async function CustomerCallDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const loaded = await tryLoad(() => getCallDetail(id));
  const detail = loaded.data;
  const extractionEntries = detail
    ? Object.entries(detail.structured_extraction ?? {}).filter(([, value]) => value !== null && value !== "")
    : [];

  return (
    <>
      <PageHeader title="Call Proof & Transcript" subtitle={`Call ID: ${id}`}>
        <Link className="btn" href="/portal/calls">
          ← All Calls
        </Link>
      </PageHeader>

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}

      {detail ? (
        <div style={{ display: "grid", gap: 16 }}>
          <section className="card">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 14 }}>
              <div>
                <strong>{detail.caller_e164 ?? "Withheld Caller"}</strong>
                <div className="muted" style={{ fontSize: 13 }}>
                  {formatDateTimeIST(detail.started_at)} • {detail.direction} •{" "}
                  {formatDuration(detail.duration_seconds)}
                </div>
              </div>
              <StatusPill status={detail.call_status} />
            </div>
            <div className="row" style={{ gap: 24, fontSize: 14, flexWrap: "wrap" }}>
              <div>
                <span className="muted">Retail Charge:</span>{" "}
                <strong className="mono">{formatRupeesFromPaise(detail.charged_amount_paise)}</strong>
              </div>
              <div>
                <span className="muted">Languages:</span>{" "}
                <span className="mono">
                  {Array.isArray(detail.detected_languages) && detail.detected_languages.length > 0
                    ? detail.detected_languages.join(", ")
                    : "—"}
                </span>
              </div>
              <div>
                <span className="muted">p50 Latency:</span>{" "}
                <strong className="mono">
                  {detail.p50_turn_latency_ms !== null ? `${detail.p50_turn_latency_ms} ms` : "—"}
                </strong>
              </div>
              <div>
                <span className="muted">Zero-Guess Intercepts:</span> <strong>{detail.zero_guess_intercepts}</strong>
              </div>
              <div>
                <span className="muted">Barge-ins:</span> <strong>{detail.barge_in_count}</strong>
              </div>
            </div>
          </section>

          <CustomerCallProof
            callId={detail.call_id}
            entries={Array.isArray(detail.transcript_redacted) ? detail.transcript_redacted : []}
            hasRecording={Boolean(detail.has_recording)}
          />

          <section className="card">
            <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Structured Outcome Extracted</h2>
            {extractionEntries.length === 0 ? (
              <p className="muted" style={{ margin: 0, fontSize: 14 }}>
                No structured CRM fields were extracted for this call.
              </p>
            ) : (
              <div style={{ display: "grid", gap: 8 }}>
                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
                    gap: 10,
                  }}
                >
                  {extractionEntries.map(([key, value]) => (
                    <div
                      key={key}
                      style={{
                        padding: "8px 10px",
                        borderRadius: 8,
                        background: "var(--surface-alt)",
                        border: "1px solid var(--border)",
                      }}
                    >
                      <div className="muted" style={{ fontSize: 12, textTransform: "capitalize" }}>
                        {key.replaceAll("_", " ")}
                      </div>
                      <div style={{ fontSize: 14, fontWeight: 500, marginTop: 2 }}>
                        {formatExtractionValue(value)}
                      </div>
                    </div>
                  ))}
                </div>
                <details>
                  <summary className="muted" style={{ fontSize: 12, cursor: "pointer" }}>
                    Raw extraction JSON
                  </summary>
                  <pre
                    className="mono"
                    style={{
                      margin: "8px 0 0",
                      padding: 12,
                      borderRadius: 8,
                      background: "var(--page)",
                      overflowX: "auto",
                      fontSize: 12,
                    }}
                  >
                    {JSON.stringify(detail.structured_extraction, null, 2)}
                  </pre>
                </details>
              </div>
            )}
          </section>
        </div>
      ) : null}
    </>
  );
}
