import Link from "next/link";

import { EmptyState, ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import { listCalls } from "@/lib/customer-api";
import { formatDateTimeIST, formatDuration, formatRupeesFromPaise } from "@/lib/format";

export const dynamic = "force-dynamic";

const STATUS_FILTERS = [
  { key: "", label: "All" },
  { key: "COMPLETED_RESOLVED", label: "Resolved" },
  { key: "ESCALATED_NEEDS_YOU", label: "Escalated" },
  { key: "MISSED_1601_WA_SENT", label: "Missed Rescued" },
] as const;

export default async function CustomerCallsPage({
  searchParams,
}: {
  searchParams: Promise<{ status?: string }>;
}) {
  const status = (await searchParams).status ?? "";
  const loaded = await tryLoad(() => listCalls(status || undefined, 50));

  return (
    <>
      <PageHeader
        title="Call Proofs & Transcripts"
        subtitle="Audit every inbound and outbound conversation, latency metric, and extracted CRM outcome."
      >
        <div className="segmented">
          {STATUS_FILTERS.map((f) => (
            <Link
              key={f.label}
              href={f.key ? `/portal/calls?status=${encodeURIComponent(f.key)}` : "/portal/calls"}
              aria-current={status === f.key ? "true" : undefined}
            >
              {f.label}
            </Link>
          ))}
        </div>
      </PageHeader>

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}
      {loaded.data && loaded.data.length === 0 ? (
        <EmptyState
          title="No matching calls yet"
          detail="Calls appear here immediately once your agents handle inbound or speed-to-lead conversations."
        />
      ) : null}

      {loaded.data && loaded.data.length > 0 ? (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Time (IST)</th>
                <th>Direction</th>
                <th>Caller</th>
                <th>Status</th>
                <th>Duration</th>
                <th>Billed</th>
                <th>p50 Latency</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              {loaded.data.map((call) => (
                <tr key={call.call_id}>
                  <td className="mono">{formatDateTimeIST(call.started_at)}</td>
                  <td>{call.direction}</td>
                  <td className="mono">{call.caller_e164 ?? "Withheld"}</td>
                  <td>
                    <StatusPill status={call.call_status} />
                  </td>
                  <td>{formatDuration(call.duration_seconds)}</td>
                  <td className="mono">{formatRupeesFromPaise(call.charged_amount_paise)}</td>
                  <td className="mono">
                    {call.p50_turn_latency_ms !== null ? `${call.p50_turn_latency_ms} ms` : "—"}
                  </td>
                  <td>
                    <Link className="btn" href={`/portal/calls/${call.call_id}`}>
                      View proof
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </>
  );
}
