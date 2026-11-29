import Link from "next/link";

import { EmptyState, ErrorNotice, KpiCard, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import {
  getMe,
  getRoiReport,
  getTelephonyOverview,
  listAgents,
  listCalls,
  listEscalations,
} from "@/lib/customer-api";
import { formatDateTimeIST, formatDuration, formatRupeesFromPaise } from "@/lib/format";

export const dynamic = "force-dynamic";

export default async function CustomerHomePage() {
  const [meRes, roiRes, agentsRes, telephonyRes, escRes, callsRes] = await Promise.all([
    tryLoad(() => getMe()),
    tryLoad(() => getRoiReport(30)),
    tryLoad(() => listAgents()),
    tryLoad(() => getTelephonyOverview()),
    tryLoad(() => listEscalations()),
    tryLoad(() => listCalls(undefined, 5)),
  ]);

  const me = meRes.data;
  const agents = agentsRes.data ?? [];
  const activeAgents = agents.filter((a) => a.is_active);
  const assignedNumbers = telephonyRes.data?.assigned_numbers ?? [];
  const hasNumber =
    assignedNumbers.length > 0 || Boolean(telephonyRes.data?.forwarding?.carrier_operator);
  const pendingEsc = (escRes.data ?? []).filter((e) => e.status === "PENDING");
  const totalCalls = roiRes.data?.kpis.total_calls ?? 0;
  const isVerified = me?.kyc_status === "VERIFIED";

  const firstAgent = activeAgents[0] ?? agents[0];

  return (
    <>
      <PageHeader
        title={`Welcome${me?.spoken_brand_name ? `, ${me.spoken_brand_name}` : ""}`}
        subtitle="Build an AI employee, test it with your starter credits, and connect a business number when you are ready to go live."
      >
        <div className="row" style={{ gap: 8 }}>
          <Link className="btn btn-primary" href="/portal/onboarding">
            + Hire AI Employee
          </Link>
          {firstAgent ? (
            <Link className="btn" href={`/portal/agents/${firstAgent.agent_id}?tab=test`}>
              Test Call
            </Link>
          ) : null}
        </div>
      </PageHeader>

      {roiRes.error ? <ErrorNotice error={roiRes.error} /> : null}

      <section className="card" style={{ display: "grid", gap: 10 }}>
        <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
          <strong style={{ fontSize: 15 }}>Go-Live Checklist</strong>
          {me ? (
            <span className="muted" style={{ fontSize: 13 }}>
              Credits: <strong>{formatRupeesFromPaise(me.wallet_balance_paise)}</strong> · Verification:{" "}
              <strong>{isVerified ? "Verified" : me.kyc_submitted ? "Under review" : "Not submitted"}</strong>
            </span>
          ) : null}
        </div>

        <div className="checklist-row">
          <div>
            <strong>1. Hire your first AI employee</strong>
            <div className="muted" style={{ fontSize: 13 }}>
              {agents.length > 0
                ? `${agents.length} AI employee(s) created (${activeAgents.length} live).`
                : "Pick Inbound, Instant Leads, or Bulk Calling and add your key services."}
            </div>
          </div>
          <div className="row" style={{ gap: 8 }}>
            <StatusPill status={agents.length > 0 ? "ACTIVE" : "PENDING"} />
            <Link
              className={agents.length === 0 ? "btn btn-primary" : "btn"}
              href={firstAgent ? `/portal/agents/${firstAgent.agent_id}` : "/portal/onboarding"}
            >
              {firstAgent ? `Open ${firstAgent.persona_name}` : "Hire Employee →"}
            </Link>
          </div>
        </div>

        <div className="checklist-row">
          <div>
            <strong>2. Run a test call (Browser or My Phone)</strong>
            <div className="muted" style={{ fontSize: 13 }}>
              {totalCalls > 0
                ? `${totalCalls} call(s) logged in the last 30 days.`
                : "Use your starter credits to ring your own mobile or rehearse free in browser."}
            </div>
          </div>
          <div className="row" style={{ gap: 8 }}>
            <StatusPill status={totalCalls > 0 ? "ACTIVE" : "PENDING"} />
            <Link
              className={agents.length > 0 && totalCalls === 0 ? "btn btn-primary" : "btn"}
              href={firstAgent ? `/portal/agents/${firstAgent.agent_id}?tab=test` : "/portal/playground"}
            >
              Test Now →
            </Link>
          </div>
        </div>

        <div className="checklist-row">
          <div>
            <strong>3. Attach a phone number &amp; complete verification</strong>
            <div className="muted" style={{ fontSize: 13 }}>
              {hasNumber && isVerified
                ? "Phone number and business verification are active."
                : "Claim an Indian DID or forward your existing mobile and submit KYC to call external leads."}
            </div>
          </div>
          <div className="row" style={{ gap: 8 }}>
            <StatusPill status={hasNumber && isVerified ? "ACTIVE" : "PENDING"} />
            <Link className={!hasNumber || !isVerified ? "btn btn-primary" : "btn"} href="/portal/numbers?tab=buy">
              Setup Number &amp; KYC →
            </Link>
          </div>
        </div>
      </section>

      {roiRes.data ? (
        <div className="kpi-grid">
          <KpiCard
            label="Total Calls (30d)"
            value={String(roiRes.data.kpis.total_calls)}
            hint={`${roiRes.data.kpis.answer_rate_pct}% answered`}
          />
          <KpiCard
            label="Qualified & Booked"
            value={String(roiRes.data.kpis.converted_outcomes)}
            hint={`${roiRes.data.kpis.resolved_calls} resolved`}
          />
          <KpiCard
            label="Needs You Waiting"
            value={String(pendingEsc.length)}
            hint="Questions AI refused to guess"
          />
          <KpiCard
            label="Credits Balance"
            value={formatRupeesFromPaise(roiRes.data.wallet_balance_paise)}
            hint={`30d spend: ${formatRupeesFromPaise(roiRes.data.kpis.total_spend_paise)}`}
          />
        </div>
      ) : null}

      <section className="card">
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>Recent Conversations</h2>
          <Link className="btn" href="/portal/calls">
            View All Conversations
          </Link>
        </div>
        {callsRes.error ? (
          <ErrorNotice error={callsRes.error} />
        ) : !callsRes.data || callsRes.data.length === 0 ? (
          <EmptyState
            title="No conversations yet"
            detail="Place your first test call inside any AI Employee's Test & Routing tab."
          />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Time (IST)</th>
                  <th>Direction</th>
                  <th>Caller</th>
                  <th>Status</th>
                  <th>Duration</th>
                  <th>Proof</th>
                </tr>
              </thead>
              <tbody>
                {callsRes.data.map((c) => (
                  <tr key={c.call_id}>
                    <td className="mono">{formatDateTimeIST(c.started_at)}</td>
                    <td>{c.direction}</td>
                    <td className="mono">{c.caller_e164 ?? "Withheld"}</td>
                    <td>
                      <StatusPill status={c.call_status} />
                    </td>
                    <td>{formatDuration(c.duration_seconds)}</td>
                    <td>
                      <Link href={`/portal/calls/${c.call_id}`} style={{ fontWeight: 600 }}>
                        Open →
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
