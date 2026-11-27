import Link from "next/link";

import { EmptyState, ErrorNotice, KpiCard, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import { getMe, getRoiReport, getTelephonyOverview, listAgents, listCampaigns } from "@/lib/customer-api";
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
  const [loaded, meRes, agentsRes, campaignsRes, telephonyRes] = await Promise.all([
    tryLoad(() => getRoiReport(days)),
    tryLoad(() => getMe()),
    tryLoad(() => listAgents()),
    tryLoad(() => listCampaigns()),
    tryLoad(() => getTelephonyOverview()),
  ]);

  const me = meRes.data;
  const agents = agentsRes.data ?? [];
  const activeAgents = agents.filter((a) => a.is_active);
  const campaigns = campaignsRes.data ?? [];
  const runningCampaigns = campaigns.filter((c) => c.status === "RUNNING");
  const assignedNumbers = telephonyRes.data?.assigned_numbers ?? [];
  const hasForwardingOrNumber =
    assignedNumbers.length > 0 || Boolean(telephonyRes.data?.forwarding?.carrier_operator);

  const hasFacts = Boolean(me && me.active_fact_version !== null);
  const hasAgents = agents.length > 0;
  const hasActiveAgent = activeAgents.length > 0;
  const hasCampaignOrCalls = campaigns.length > 0 || (loaded.data?.kpis.total_calls ?? 0) > 0;

  const maxDailyCalls = loaded.data
    ? Math.max(1, ...loaded.data.daily_series.map((row) => row.calls))
    : 1;

  return (
    <>
      <PageHeader
        title="Business Dashboard & Launch Flow"
        subtitle="Complete these 5 steps: add verified business facts, configure & lock your AI agent's language/voice, test in Playground, claim/forward a phone number, and launch calls."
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

      <section className="card" style={{ marginBottom: 20 }}>
        <div className="row" style={{ justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>5-Step Launch &amp; Calling Flow</h2>
          {me ? (
            <span className="muted" style={{ fontSize: 13 }}>
              Plan: <strong>{me.plan.display_name}</strong> • KYC: <strong>{me.kyc_status}</strong> • A2P:{" "}
              <strong>{me.a2p_declaration_ref ? "Approved" : "Pending in Control Room"}</strong>
            </span>
          ) : null}
        </div>
        <div className="kpi-grid">
          <div className="card" style={{ marginBottom: 0 }}>
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
              <strong>1. Business &amp; Facts</strong>
              <StatusPill status={hasFacts ? "ACTIVE" : "PENDING"} />
            </div>
            <p className="muted" style={{ fontSize: 13, margin: "0 0 12px" }}>
              {hasFacts
                ? `Fact-Graph v${me?.active_fact_version} is live. Add or speak prices, timings, and policies.`
                : "Add your services, prices, address, and policies so the AI never guesses."}
            </p>
            <Link className={hasFacts ? "btn" : "btn btn-primary"} href="/portal/knowledge">
              {hasFacts ? "Edit Business Facts" : "Start Step 1 →"}
            </Link>
          </div>

          <div className="card" style={{ marginBottom: 0 }}>
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
              <strong>2. AI Agent Team &amp; Voices</strong>
              <StatusPill status={hasAgents && hasActiveAgent ? "ACTIVE" : "PENDING"} />
            </div>
            <p className="muted" style={{ fontSize: 13, margin: "0 0 12px" }}>
              {hasAgents
                ? `${agents.length} agent(s) configured (${activeAgents.length} active). Lock Telugu/Hindi/English & pick voices.`
                : "Choose Outbound Sales or Receptionist, lock language & Sarvam voice, and publish."}
            </p>
            <Link className={hasFacts && !hasAgents ? "btn btn-primary" : "btn"} href="/portal/agents">
              {hasAgents ? "Manage Team & Voices" : "Configure Agents →"}
            </Link>
          </div>

          <div className="card" style={{ marginBottom: 0 }}>
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
              <strong>3. Agent Playground</strong>
              <StatusPill status={hasFacts && hasAgents ? "ACTIVE" : "DRAFT"} />
            </div>
            <p className="muted" style={{ fontSize: 13, margin: "0 0 12px" }}>
              Talk live from your browser mic or chat with voice playback to verify native script before dialing.
            </p>
            <Link className={hasFacts && hasAgents ? "btn btn-primary" : "btn"} href="/portal/playground">
              Open Playground →
            </Link>
          </div>

          <div className="card" style={{ marginBottom: 0 }}>
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
              <strong>4. Phone Numbers &amp; BYOC</strong>
              <StatusPill status={hasForwardingOrNumber ? "ACTIVE" : "PENDING"} />
            </div>
            <p className="muted" style={{ fontSize: 13, margin: "0 0 12px" }}>
              {assignedNumbers.length > 0
                ? `${assignedNumbers.length} dedicated number(s) active. Manage agent binding or BYOC.`
                : "Claim an Indian DID, set up DoT call forwarding, or connect Exotel/Plivo/Tata SIP."}
            </p>
            <Link className={!hasForwardingOrNumber ? "btn btn-primary" : "btn"} href="/portal/numbers">
              Setup Phone Numbers →
            </Link>
          </div>

          <div className="card" style={{ marginBottom: 0 }}>
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
              <strong>5. Bulk Calling &amp; Test Calls</strong>
              <StatusPill status={hasCampaignOrCalls ? "ACTIVE" : "DRAFT"} />
            </div>
            <p className="muted" style={{ fontSize: 13, margin: "0 0 12px" }}>
              {campaigns.length > 0
                ? `${campaigns.length} campaign(s) (${runningCampaigns.length} running). Upload CSV/lists or test a single call.`
                : "Upload a phone number list for Outbound Sales or dial one test number now."}
            </p>
            <div className="row" style={{ gap: 8 }}>
              <Link className="btn btn-primary" href="/portal/campaigns">
                Bulk Campaigns
              </Link>
              <Link className="btn" href="/portal/leads">
                Test Call
              </Link>
            </div>
          </div>
        </div>
      </section>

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
              Daily Call Volume &amp; Resolutions ({days} days)
            </h2>
            {loaded.data.daily_series.length === 0 ? (
              <EmptyState
                title="No calls recorded in this window"
                detail="Complete Steps 1–4 above to start placing real outbound calls or browser tests."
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
