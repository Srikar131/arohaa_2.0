import type { Metadata } from "next";
import Link from "next/link";

import { attempt, Badge, Empty, Metric, PageHead, Problem } from "@/components/ui";
import { getFinOpsAlerts, getFinOpsCalls, getFinOpsPnl } from "@/lib/backend";
import { dateTime, percent, rupees, rupeesFromSubpaise } from "@/lib/format";

export const metadata: Metadata = { title: "FinOps & COGS" };
export const dynamic = "force-dynamic";

const WINDOWS = [7, 30, 90] as const;

export default async function FinOpsPage({
  searchParams,
}: {
  searchParams: Promise<{ days?: string }>;
}) {
  const asked = Number((await searchParams).days);
  const days = WINDOWS.includes(asked as (typeof WINDOWS)[number]) ? rawValidDays(asked) : 30;
  const [pnlRes, alertsRes, callsRes] = await Promise.all([
    attempt(() => getFinOpsPnl(days)),
    attempt(() => getFinOpsAlerts(20)),
    attempt(() => getFinOpsCalls(30)),
  ]);

  const s = pnlRes.data?.summary;

  return (
    <>
      <PageHead
        title="FinOps & Paisa-to-Paisa COGS"
        lead="Internal vendor unit economics (1 paisa = 10,000 subpaise). Never visible on tenant surfaces."
      >
        <div className="segmented" role="group" aria-label="Window">
          {WINDOWS.map((w) => (
            <Link key={w} href={`/finops?days=${w}`} aria-current={w === days ? "true" : undefined}>
              {w}d
            </Link>
          ))}
        </div>
      </PageHead>

      {pnlRes.error ? <Problem error={pnlRes.error} /> : null}

      {s ? (
        <>
          <dl className="metrics">
            <Metric
              label="Gross Margin"
              value={percent(s.gross_margin_pct)}
              tone={s.gross_margin_pct >= 35 ? "ok" : s.gross_margin_pct >= 20 ? "warn" : "bad"}
              note={`${s.total_calls} calls • ${s.total_pulses} pulses`}
            />
            <Metric
              label="Retail Revenue"
              value={rupees(s.total_revenue_paise)}
              note={`${Math.round(s.total_seconds / 60)} total min`}
            />
            <Metric
              label="Exact Vendor COGS"
              value={rupeesFromSubpaise(s.total_cogs_subpaise)}
              note="All 6 layers summed"
            />
            <Metric
              label="Gross Profit"
              value={rupeesFromSubpaise(s.total_revenue_paise * 10_000 - s.total_cogs_subpaise)}
              note="Exact subpaise delta"
            />
          </dl>

          <section className="section">
            <div className="section-head">
              <h2>6-Layer Vendor Cost Breakdown</h2>
            </div>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Layer</th>
                    <th>Exact Subpaise</th>
                    <th>INR Equivalent</th>
                    <th>Share of COGS</th>
                  </tr>
                </thead>
                <tbody>
                  {(
                    [
                      ["Telco / SIP Trunk", s.layers_subpaise.telco],
                      ["Streaming ASR (Sarvam)", s.layers_subpaise.asr],
                      ["LLM Inference", s.layers_subpaise.llm],
                      ["Streaming TTS", s.layers_subpaise.tts],
                      ["GCP Worker & LiveKit", s.layers_subpaise.infra],
                      ["WhatsApp Business Templates", s.layers_subpaise.whatsapp],
                    ] as const
                  ).map(([name, val]) => (
                    <tr key={name}>
                      <td>{name}</td>
                      <td className="mono">{val.toLocaleString("en-IN")}</td>
                      <td className="mono">{rupeesFromSubpaise(val)}</td>
                      <td className="mono">
                        {s.total_cogs_subpaise > 0
                          ? percent((val / s.total_cogs_subpaise) * 100)
                          : "0.00%"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      ) : null}

      <section className="section">
        <div className="section-head">
          <h2>Margin Anomaly Alerts (&lt;20% margin)</h2>
        </div>
        {alertsRes.error ? <Problem error={alertsRes.error} /> : null}
        {alertsRes.data && alertsRes.data.length === 0 ? (
          <Empty title="All calls healthy">
            No call sessions fell below the 20% gross margin threshold.
          </Empty>
        ) : null}
        {alertsRes.data && alertsRes.data.length > 0 ? (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Time (IST)</th>
                  <th>Tenant</th>
                  <th>Revenue</th>
                  <th>Vendor COGS</th>
                  <th>Margin</th>
                  <th>Models</th>
                </tr>
              </thead>
              <tbody>
                {alertsRes.data.map((a) => (
                  <tr key={a.call_id}>
                    <td className="mono">{dateTime(a.created_at)}</td>
                    <td>{a.spoken_brand_name}</td>
                    <td className="mono">{rupees(a.retail_revenue_paise)}</td>
                    <td className="mono">{rupeesFromSubpaise(a.total_cogs_subpaise)}</td>
                    <td>
                      <Badge tone={a.gross_margin_percentage < 0 ? "bad" : "warn"}>
                        {percent(a.gross_margin_percentage)}
                      </Badge>
                    </td>
                    <td className="mono">
                      {a.llm_model_id} / {a.tts_provider}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </section>

      {pnlRes.data && pnlRes.data.by_tenant.length > 0 ? (
        <section className="section">
          <div className="section-head">
            <h2>Per-Tenant P&amp;L</h2>
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Business</th>
                  <th>Plan / Rate</th>
                  <th>Calls</th>
                  <th>Revenue</th>
                  <th>Vendor COGS</th>
                  <th>Margin</th>
                </tr>
              </thead>
              <tbody>
                {pnlRes.data.by_tenant.map((t) => (
                  <tr key={t.tenant_id}>
                    <td>
                      <strong>{t.spoken_brand_name}</strong>
                      <div className="muted" style={{ fontSize: 12 }}>
                        {t.legal_business_name}
                      </div>
                    </td>
                    <td className="mono">
                      {t.plan_slug ?? "custom"} •{" "}
                      {t.rate_per_minute_paise !== null ? `${rupees(t.rate_per_minute_paise)}/m` : "—"}
                    </td>
                    <td className="mono">{t.calls}</td>
                    <td className="mono">{rupees(t.revenue_paise)}</td>
                    <td className="mono">{rupeesFromSubpaise(t.cogs_subpaise)}</td>
                    <td>
                      <Badge tone={t.gross_margin_pct >= 30 ? "ok" : "warn"}>
                        {percent(t.gross_margin_pct)}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {callsRes.data && callsRes.data.length > 0 ? (
        <section className="section">
          <div className="section-head">
            <h2>Recent Per-Call COGS Audit</h2>
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Call</th>
                  <th>Duration</th>
                  <th>Revenue</th>
                  <th>Telco</th>
                  <th>ASR+LLM+TTS</th>
                  <th>Infra+WA</th>
                  <th>Total COGS</th>
                  <th>Margin</th>
                </tr>
              </thead>
              <tbody>
                {callsRes.data.map((c) => (
                  <tr key={c.call_id}>
                    <td className="mono">
                      <Link href={`/calls/${c.call_id}`}>{c.call_id.slice(0, 8)}</Link>
                    </td>
                    <td className="mono">{c.call_duration_seconds}s</td>
                    <td className="mono">{rupees(c.retail_revenue_paise)}</td>
                    <td className="mono">{rupeesFromSubpaise(c.telco_cost_subpaise)}</td>
                    <td className="mono">
                      {rupeesFromSubpaise(c.asr_cost_subpaise + c.llm_cost_subpaise + c.tts_cost_subpaise)}
                    </td>
                    <td className="mono">
                      {rupeesFromSubpaise(c.infra_cost_subpaise + c.whatsapp_cost_subpaise)}
                    </td>
                    <td className="mono">{rupeesFromSubpaise(c.total_cogs_subpaise)}</td>
                    <td className="mono">{percent(c.gross_margin_percentage)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}
    </>
  );
}

function rawValidDays(days: number): (typeof WINDOWS)[number] {
  return WINDOWS.includes(days as (typeof WINDOWS)[number]) ? (days as (typeof WINDOWS)[number]) : 30;
}
