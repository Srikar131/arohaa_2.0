import Link from "next/link";

import { ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import { getCallDetail } from "@/lib/customer-api";
import { formatDateTimeIST, formatDuration, formatRupeesFromPaise } from "@/lib/format";

export const dynamic = "force-dynamic";

export default async function CustomerCallDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const loaded = await tryLoad(() => getCallDetail(id));

  return (
    <>
      <PageHeader title="Call Proof & Transcript" subtitle={`Call ID: ${id}`}>
        <Link className="btn" href="/portal/calls">
          ← All Calls
        </Link>
      </PageHeader>

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}

      {loaded.data ? (
        <>
          <section className="card">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 14 }}>
              <div>
                <strong>{loaded.data.caller_e164 ?? "Withheld Caller"}</strong>
                <div className="muted" style={{ fontSize: 13 }}>
                  {formatDateTimeIST(loaded.data.started_at)} • {loaded.data.direction} •{" "}
                  {formatDuration(loaded.data.duration_seconds)}
                </div>
              </div>
              <StatusPill status={loaded.data.call_status} />
            </div>
            <div className="row" style={{ gap: 24, fontSize: 14 }}>
              <div>
                <span className="muted">Retail Charge:</span>{" "}
                <strong className="mono">
                  {formatRupeesFromPaise(loaded.data.charged_amount_paise)}
                </strong>
              </div>
              <div>
                <span className="muted">Languages:</span>{" "}
                <span className="mono">{loaded.data.detected_languages.join(", ") || "—"}</span>
              </div>
              <div>
                <span className="muted">Zero-Guess Intercepts:</span>{" "}
                <strong>{loaded.data.zero_guess_intercepts}</strong>
              </div>
              <div>
                <span className="muted">Barge-ins:</span> <strong>{loaded.data.barge_in_count}</strong>
              </div>
            </div>
          </section>

          <section className="card">
            <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Structured Outcome Extracted</h2>
            <pre
              className="mono"
              style={{
                margin: 0,
                padding: 12,
                borderRadius: 8,
                background: "var(--page)",
                overflowX: "auto",
                fontSize: 13,
              }}
            >
              {JSON.stringify(loaded.data.structured_extraction, null, 2)}
            </pre>
          </section>

          <section className="card">
            <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Conversation Transcript</h2>
            {loaded.data.transcript_redacted.length === 0 ? (
              <p className="muted" style={{ margin: 0, fontSize: 14 }}>
                No transcript turns recorded for this call.
              </p>
            ) : (
              <div style={{ display: "grid", gap: 10 }}>
                {loaded.data.transcript_redacted.map((turn, idx) => (
                  <div
                    key={idx}
                    style={{
                      padding: "10px 12px",
                      borderRadius: 8,
                      background: "var(--surface-alt)",
                      border: "1px solid var(--border)",
                    }}
                  >
                    <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>
                      <strong>{turn.speaker ?? "speaker"}</strong>
                      {turn.language ? ` • ${turn.language}` : ""}
                    </div>
                    <div>{turn.text ?? ""}</div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      ) : null}
    </>
  );
}
