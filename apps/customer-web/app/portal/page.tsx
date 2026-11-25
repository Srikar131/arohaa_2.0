import Link from "next/link";

import { EmptyState, ErrorNotice, KpiCard, PageHeader, tryLoad } from "@/components/portal-ui";
import { getRoiReport } from "@/lib/customer-api";
import { formatDuration, formatRupeesFromPaise } from "@/lib/format";

export const dynamic = "force-dynamic";

const WINDOWS = [7, 30, 90] as const;

export default async function CustomerRoiPage({
  searchParams,
}: {
  searchParams: Promise<{ days?: string }>;
}) {
  const rawDays = Number((await searchParams).days);
  const days = WINDOWS.includes(rawDays as (typeof WINDOWS)[number]) ? rawDays : 30;
  const loaded = await tryLoad(() => getRoiReport(days));

  const maxDailyCalls = loaded.data
    ? Math.max(1, ...loaded.data.daily_series.map((row) => row.calls))
    : 1;

  return (
    <>
      <PageHeader
        title="ROI & Performance Proofs"
        subtitle="Verified call conversion outcomes, response latency, and billing transparency."
      >
        <div className="row">
          <div className="segmented" role="group" aria-label="Timeframe">
            {WINDOWS.map((w) => (
              <Link
                key={w}
                href={`/portal?days=${w}`}
                aria-current={w === days ? "true" : undefined}
              >
                {w}d
              </Link>
            ))}
          </div>
          <a className="btn" href={`/api/export/roi?days=${days}`}>
            Export CSV
          </a>
        </div>
      </PageHeader>

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}

      {loaded.data ? (
        <>
          <div className="kpi-grid">
            <KpiCard
              label="Total Calls"
              value={String(loaded.data.kpis.total_calls)}
              hint={`${loaded.data.kpis.answer_rate_pct}% handled / answered`}
            />
            <KpiCard
              label="Qualified & Booked"
              value={String(loaded.data.kpis.converted_outcomes)}
              hint={`${formatRupeesFromPaise(loaded.data.kpis.cost_per_conversion_paise)} per outcome`}
            />
            <KpiCard
              label="Avg Latency (p50 / p95)"
              value={`${loaded.data.kpis.median_turn_latency_ms} ms`}
              hint={`p95: ${loaded.data.kpis.p95_turn_latency_ms} ms • Avg ${formatDuration(loaded.data.kpis.avg_duration_seconds)}`}
            />
            <KpiCard
              label="Wallet Balance"
              value={formatRupeesFromPaise(loaded.data.wallet_balance_paise)}
              hint={`Period spend: ${formatRupeesFromPaise(loaded.data.kpis.total_spend_paise)}`}
            />
          </div>

          <div className="kpi-grid">
            <KpiCard
              label="Resolved Calls"
              value={String(loaded.data.kpis.resolved_calls)}
              hint="Zero-guess fact-verified completions"
            />
            <KpiCard
              label="Needs-You Pending"
              value={String(loaded.data.kpis.pending_escalations)}
              hint={`${loaded.data.kpis.resolved_escalations} resolved by owner`}
            />
            <KpiCard
              label="Missed Calls Rescued"
              value={String(loaded.data.kpis.missed_recovered_calls)}
              hint="Instant WhatsApp recovery sent"
            />
            <KpiCard
              label="Zero-Guess Intercepts"
              value={String(loaded.data.kpis.zero_guess_intercepts)}
              hint="Unsafe prices/claims blocked safely"
            />
          </div>

          <section className="card">
            <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>
              Daily Call Volume & Resolutions ({days} days)
            </h2>
            {loaded.data.daily_series.length === 0 ? (
              <EmptyState
                title="No calls recorded in this window"
                detail="Connect a CRM webhook or trigger an outbound campaign to start seeing live ROI data."
              />
            ) : (
              <div style={{ display: "grid", gap: 8 }}>
                {loaded.data.daily_series.map((row) => {
                  const pct = Math.max(4, Math.round((row.calls / maxDailyCalls) * 100));
                  return (
                    <div
                      key={row.day}
                      style={{
                        display: "grid",
                        gridTemplateColumns: "100px 1fr 160px",
                        alignItems: "center",
                        gap: 12,
                        fontSize: 13,
                      }}
                    >
                      <span className="mono muted">{row.day}</span>
                      <div
                        style={{
                          height: 12,
                          borderRadius: 999,
                          background: "var(--surface-alt)",
                          overflow: "hidden",
                        }}
                      >
                        <div
                          style={{
                            width: `${pct}%`,
                            height: "100%",
                            background: "var(--accent)",
                          }}
                        />
                      </div>
                      <span className="mono" style={{ textAlign: "right" }}>
                        {row.calls} calls • {row.resolved} resolved
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        </>
      ) : null}
    </>
  );
}
