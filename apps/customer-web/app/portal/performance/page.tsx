import { ChartLineUp, DownloadSimple, Play, ShieldCheck } from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";

import { EmptyState, ErrorNotice, PageHeader, Panel, Stat, tryLoad } from "@/components/portal-ui";
import { VolumeChart } from "@/components/volume-chart";
import { getRoiReport, listAgents } from "@/lib/customer-api";
import { formatDuration, formatRupeesFromPaise, formatRupeesShort } from "@/lib/format";

export const dynamic = "force-dynamic";

const WINDOWS = [7, 30, 90] as const;

function pct(part: number, whole: number): number {
  return whole > 0 ? Math.round((part / whole) * 100) : 0;
}

function secondsText(ms: number): string {
  return ms > 0 ? `${(ms / 1000).toFixed(1)} s` : "Not measured";
}

export default async function PerformancePage({
  searchParams,
}: {
  searchParams: Promise<{ days?: string }>;
}) {
  const rawDays = Number((await searchParams).days);
  const days = WINDOWS.includes(rawDays as (typeof WINDOWS)[number]) ? rawDays : 30;
  const [loaded, agentsRes] = await Promise.all([tryLoad(() => getRoiReport(days)), tryLoad(() => listAgents())]);
  const report = loaded.data;
  const k = report?.kpis;
  const firstAgent = agentsRes.data?.[0];

  const endings = k
    ? [
        { label: "Resolved by your employees", count: k.resolved_calls, tone: "ok", href: "/portal/calls?status=COMPLETED_RESOLVED" },
        { label: "Sent to Needs you", count: k.escalated_calls, tone: "warn", href: "/portal/calls?status=ESCALATED_NEEDS_YOU" },
        { label: "Missed, then followed up on WhatsApp", count: k.missed_recovered_calls, tone: "accent", href: "/portal/calls?status=MISSED_1601_WA_SENT" },
        { label: "Not answered", count: k.no_answer_calls, tone: undefined, href: "/portal/calls?status=NO_ANSWER" },
        { label: "Stopped by compliance checks", count: k.compliance_blocked_calls, tone: "warn", href: "/portal/calls?status=BLOCKED_BY_COMPLIANCE" },
      ]
    : [];

  return (
    <>
      <PageHeader
        title="Performance"
        subtitle="What your AI employees did for the business, and how well they did it."
      >
        <div className="segmented" role="group" aria-label="Time window">
          {WINDOWS.map((w) => (
            <Link key={w} href={`/portal/performance?days=${w}`} aria-current={w === days ? "true" : undefined}>
              {w} days
            </Link>
          ))}
        </div>
        <a className="btn" href={`/api/export/roi?days=${days}`}>
          <DownloadSimple size={16} aria-hidden /> Download CSV
        </a>
      </PageHeader>

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}

      {report && k ? (
        <div className="stack-lg">
          <div className="stat-strip">
            <Stat
              label="Conversations"
              value={k.total_calls.toLocaleString("en-IN")}
              meta={k.total_calls > 0 ? `${k.answer_rate_pct}% answered` : `In the last ${days} days`}
              href="/portal/calls"
            />
            <Stat
              label="Leads won"
              value={k.converted_outcomes.toLocaleString("en-IN")}
              meta={
                k.converted_outcomes > 0
                  ? `${formatRupeesFromPaise(k.cost_per_conversion_paise)} each`
                  : "Bookings and qualified leads"
              }
              tone={k.converted_outcomes > 0 ? "ok" : undefined}
              href="/portal/leads?filter=qualified"
            />
            <Stat
              label="Resolved without you"
              value={`${pct(k.resolved_calls, k.total_calls)}%`}
              meta={`${k.resolved_calls} of ${k.total_calls} calls`}
            />
            <Stat
              label="Spend"
              value={formatRupeesShort(k.total_spend_paise)}
              meta={`Balance ${formatRupeesShort(report.wallet_balance_paise)}`}
              href="/portal/billing"
            />
          </div>

          <Panel
            title="Calls per day"
            icon={<ChartLineUp size={16} aria-hidden />}
            sub={`Last ${days} days, India time`}
          >
            <div className="stack">
              <VolumeChart report={report} />
              <div className="legend">
                <span>
                  <i /> All calls
                </span>
                <span>
                  <i data-series="part" /> Resolved by your employees
                </span>
              </div>
            </div>
          </Panel>

          {k.total_calls === 0 ? (
            <EmptyState
              icon={<Play size={20} />}
              title={`No calls in the last ${days} days`}
              detail="Numbers fill in as soon as your employees take or make calls. A browser test is free and shows up here too."
              action={
                <Link
                  className="btn btn-primary btn-sm"
                  href={firstAgent ? `/portal/agents/${firstAgent.agent_id}?tab=test` : "/portal/onboarding"}
                >
                  <Play size={14} weight="fill" aria-hidden /> {firstAgent ? `Test ${firstAgent.persona_name}` : "Hire an employee"}
                </Link>
              }
            />
          ) : (
            <div className="grid-2">
              <Panel title="How calls ended" sub="Share of all calls in this window" flush>
                <div className="list">
                  {endings.map((row) => (
                    <Link key={row.label} className="list-row" href={row.href}>
                      <span className="list-row-main">
                        <span className="spread" style={{ gap: 12 }}>
                          <span className="list-row-title" style={{ fontWeight: 500 }}>
                            {row.label}
                          </span>
                          <span className="tabular" style={{ fontSize: 13 }}>
                            {row.count} <span className="faint">· {pct(row.count, k.total_calls)}%</span>
                          </span>
                        </span>
                        <span className="meter" data-tone={row.tone} aria-hidden>
                          <span style={{ width: `${pct(row.count, k.total_calls)}%` }} />
                        </span>
                      </span>
                    </Link>
                  ))}
                </div>
              </Panel>

              <Panel title="Quality and safety" icon={<ShieldCheck size={16} aria-hidden />}>
                <dl className="kv">
                  <dt>Typical reply time</dt>
                  <dd className="tabular">{secondsText(k.median_turn_latency_ms)}</dd>
                  <dt>Slowest replies</dt>
                  <dd className="tabular">
                    {secondsText(k.p95_turn_latency_ms)}
                    {k.p95_turn_latency_ms > 0 ? <span className="faint"> for 1 in 20 replies</span> : null}
                  </dd>
                  <dt>Average call</dt>
                  <dd className="tabular">{formatDuration(k.avg_duration_seconds)}</dd>
                  <dt>Guesses refused</dt>
                  <dd className="tabular">
                    {k.zero_guess_intercepts}
                    <span className="faint"> times an answer was held back because it was not in your knowledge</span>
                  </dd>
                  <dt>Needs you</dt>
                  <dd className="tabular">
                    {k.resolved_escalations} answered, {k.pending_escalations} waiting
                    {k.pending_escalations > 0 ? (
                      <>
                        {" "}
                        <Link href="/portal/escalations" style={{ fontWeight: 600, textDecoration: "underline" }}>
                          Reply
                        </Link>
                      </>
                    ) : null}
                  </dd>
                </dl>
              </Panel>
            </div>
          )}
        </div>
      ) : null}
    </>
  );
}
