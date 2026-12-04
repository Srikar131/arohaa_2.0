import type { Metadata } from "next";
import { revalidatePath } from "next/cache";
import Link from "next/link";
import { redirect } from "next/navigation";

import { attempt, Badge, Empty, Metric, PageHead, Problem } from "@/components/ui";
import {
  creditTenantWallet,
  getFinOpsAlerts,
  getFinOpsCalls,
  getFinOpsPnl,
  getRateCards,
  getTenants,
} from "@/lib/backend";
import { dateTime, percent, rupees, rupeesFromSubpaise } from "@/lib/format";

export const metadata: Metadata = { title: "Wallets and costs" };
export const dynamic = "force-dynamic";

const WINDOWS = [7, 30, 90] as const;

async function creditWalletAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const amountInr = Number(form.get("amount_inr"));
  const amountPaise = Math.round(amountInr * 100);
  if (!tenantId || !Number.isFinite(amountInr) || amountPaise <= 0) {
    redirect("/finops?error=Enter%20a%20positive%20INR%20amount%20to%20credit.");
  }
  let ok = false;
  let errMsg = "Could not add funds to wallet.";
  try {
    await creditTenantWallet(tenantId, amountPaise);
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/finops?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/finops");
  revalidatePath("/tenants");
  redirect(`/finops?saved=${encodeURIComponent(`Added ₹${amountInr} to tenant wallet`)}`);
}

export default async function FinOpsPage({
  searchParams,
}: {
  searchParams: Promise<{ days?: string; error?: string; saved?: string }>;
}) {
  const { days: daysParam, error, saved } = await searchParams;
  const asked = Number(daysParam);
  const days = WINDOWS.includes(asked as (typeof WINDOWS)[number]) ? rawValidDays(asked) : 30;
  const [pnlRes, alertsRes, callsRes, tenantsRes, cardsRes] = await Promise.all([
    attempt(() => getFinOpsPnl(days)),
    attempt(() => getFinOpsAlerts(20)),
    attempt(() => getFinOpsCalls(30)),
    attempt(() => getTenants()),
    attempt(() => getRateCards()),
  ]);

  const s = pnlRes.data?.summary;
  const activeCard = cardsRes.data?.find((c) => c.is_active) ?? null;
  const displayedCard = activeCard ?? cardsRes.data?.[0] ?? null;
  const avgCogsPerMinInr =
    s && s.total_seconds > 0
      ? s.total_cogs_subpaise / 1_000_000 / (s.total_seconds / 60)
      : 4.2;
  const hasMeasuredCalls = Boolean(s && s.total_seconds > 0);

  return (
    <>
      <PageHead
        title="Wallets and costs"
        lead="Add call credit to a business wallet, and see what every call costs us from each vendor. Costs smaller than a paisa are kept in subpaise: 10,000 subpaise make 1 paisa."
      >
        <div className="segmented" role="group" aria-label="Window">
          {WINDOWS.map((w) => (
            <Link key={w} href={`/finops?days=${w}`} aria-current={w === days ? "true" : undefined}>
              {w}d
            </Link>
          ))}
        </div>
      </PageHead>

      {error ? (
        <p className="notice" role="alert">
          <span>{error}</span>
        </p>
      ) : null}
      {saved ? (
        <p className="notice" style={{ borderColor: "var(--ok, #16a34a)" }}>
          <span>{saved}.</span>
        </p>
      ) : null}

      <section className="section">
        <div className="section-head">
          <h2>Add credit to a wallet</h2>
          <Link className="btn btn-small" href="/tenants">
            Manage KYC &amp; Tenants →
          </Link>
        </div>
        {tenantsRes.error ? <Problem error={tenantsRes.error} /> : null}
        {tenantsRes.data && tenantsRes.data.length === 0 ? (
          <Empty title="No tenants registered yet">
            Signed-up businesses will appear here for wallet funding.
          </Empty>
        ) : null}
        {tenantsRes.data && tenantsRes.data.length > 0 ? (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Business</th>
                  <th>Plan &amp; Mode</th>
                  <th>Wallet balance</th>
                  <th>KYC</th>
                  <th>Add Funds to Wallet</th>
                </tr>
              </thead>
              <tbody>
                {tenantsRes.data.map((t) => (
                  <tr key={t.tenant_id}>
                    <td>
                      <strong>{t.spoken_brand_name}</strong>
                      <div className="mono faint" style={{ fontSize: 12 }}>
                        {t.slug}
                      </div>
                    </td>
                    <td>
                      <div>{t.plan_name ?? t.plan_slug ?? "Pilot"}</div>
                      <div className="mono faint" style={{ fontSize: 11 }}>
                        {t.billing_mode ?? "PREPAID_WALLET"}
                      </div>
                    </td>
                    <td className="mono">
                      <strong>{rupees(t.wallet_balance_paise ?? 0)}</strong>
                    </td>
                    <td>
                      <Badge tone={t.kyc_status === "VERIFIED" ? "ok" : "warn"}>{t.kyc_status}</Badge>
                    </td>
                    <td>
                      <form action={creditWalletAction} className="row" style={{ gap: 8 }}>
                        <input type="hidden" name="tenant_id" value={t.tenant_id} />
                        <input
                          name="amount_inr"
                          type="number"
                          min={10}
                          step={50}
                          defaultValue={500}
                          className="input mono"
                          style={{ width: 96, height: 32 }}
                          aria-label={`Amount INR for ${t.spoken_brand_name}`}
                        />
                        <button className="btn btn-primary btn-small" type="submit">
                          + Add Wallet Funds
                        </button>
                      </form>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </section>

      {pnlRes.error ? <Problem error={pnlRes.error} /> : null}

      {s ? (
        <>
          <dl className="metrics">
            <Metric
              label="Gross margin"
              value={percent(s.gross_margin_pct)}
              tone={s.gross_margin_pct >= 35 ? "ok" : s.gross_margin_pct >= 20 ? "warn" : "bad"}
              note={`${s.total_calls} calls • ${s.total_pulses} pulses`}
            />
            <Metric
              label="Retail revenue"
              value={rupees(s.total_revenue_paise)}
              note={`${Math.round(s.total_seconds / 60)} total min`}
            />
            <Metric
              label="Vendor cost"
              value={rupeesFromSubpaise(s.total_cogs_subpaise)}
              note="All 6 layers summed"
            />
            <Metric
              label="Gross profit"
              value={rupeesFromSubpaise(s.total_revenue_paise * 10_000 - s.total_cogs_subpaise)}
              note="Exact subpaise delta"
            />
            <Metric
              label="Average cost a minute"
              value={hasMeasuredCalls ? `₹${avgCogsPerMinInr.toFixed(2)}/m` : "₹4.20/m est."}
              note={hasMeasuredCalls ? `Across ${Math.max(1, Math.round(s.total_seconds / 60))} real min` : "Baseline until first measured call"}
            />
          </dl>

          <section className="section">
            <div className="section-head">
              <h2>Price and margin calculator, before 18% GST</h2>
              <span className="muted" style={{ fontSize: 12 }}>
                Based on {hasMeasuredCalls ? `a measured cost of ₹${avgCogsPerMinInr.toFixed(2)} a minute` : "the ₹4.20 a minute Gemini Flash baseline"}
              </span>
            </div>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Retail Price / Min</th>
                    <th>Per 30s Pulse</th>
                    <th>Your cost a minute</th>
                    <th>Net Profit / Min</th>
                    <th>Gross margin</th>
                    <th>Customer pays (incl. 18% GST)</th>
                  </tr>
                </thead>
                <tbody>
                  {[6, 8, 10, 12].map((retail) => {
                    const profit = retail - avgCogsPerMinInr;
                    const margin = (profit / retail) * 100;
                    return (
                      <tr key={retail}>
                        <td className="mono"><strong>₹{retail.toFixed(2)}/min</strong></td>
                        <td className="mono">₹{(retail / 2).toFixed(2)}</td>
                        <td className="mono">₹{avgCogsPerMinInr.toFixed(4)}</td>
                        <td className="mono">₹{profit.toFixed(2)}</td>
                        <td>
                          <Badge tone={margin >= 45 ? "ok" : margin >= 25 ? "warn" : "bad"}>
                            {percent(margin)}
                          </Badge>
                        </td>
                        <td className="mono">₹{(retail * 1.18).toFixed(2)}/min</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          <section className="section">
            <div className="section-head">
              <h2>Cost by vendor layer</h2>
            </div>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Layer</th>
                    <th>Exact subpaise</th>
                    <th>INR Equivalent</th>
                    <th>Share of cost</th>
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
          <h2>Calls under 20% margin</h2>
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
                  <th>Vendor cost</th>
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
            <h2>Profit and loss by business</h2>
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Business</th>
                  <th>Plan / Rate</th>
                  <th>Calls</th>
                  <th>Revenue</th>
                  <th>Vendor cost</th>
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
                      {t.rate_per_minute_paise !== null ? `${rupees(t.rate_per_minute_paise)}/m` : "not set"}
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
            <h2>Cost of recent calls</h2>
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
                  <th>Total cost</th>
                  <th>Real ₹/Min</th>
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
                    <td className="mono">
                      <strong>
                        {rupeesFromSubpaise(c.total_cogs_subpaise / Math.max(c.call_duration_seconds / 60, 1 / 60))}
                      </strong>
                    </td>
                    <td className="mono">{percent(c.gross_margin_percentage)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {displayedCard ? (
        <section className="section">
          <div className="section-head">
            <h2>
              {activeCard
                ? `Vendor rate card in use (${displayedCard.rate_card_version})`
                : `Archived vendor rate card (${displayedCard.rate_card_version}), worker defaults in use`}
            </h2>
          </div>
          <div className="panel">
            <div className="panel-body">
              <dl className="kv">
                <dt>Plivo Inbound / Outbound</dt>
                <dd className="mono">
                  {rupeesFromSubpaise(displayedCard.telco_rates_subpaise.PLIVO_INBOUND ?? 0)} / min
                </dd>
                <dt>Sarvam ASR</dt>
                <dd className="mono">
                  {rupeesFromSubpaise((displayedCard.asr_rates_subpaise_per_sec["saaras:v3-realtime"] ?? 0) * 60)} / min
                </dd>
                <dt>Sarvam TTS</dt>
                <dd className="mono">
                  {rupeesFromSubpaise((displayedCard.tts_rates_subpaise_per_char.sarvam ?? 0) * 1000)} / 1k chars
                </dd>
                <dt>Infra + LiveKit</dt>
                <dd className="mono">
                  {rupeesFromSubpaise(displayedCard.infra_worker_subpaise_per_sec * 60 + displayedCard.livekit_subpaise_per_min)} / min
                </dd>
              </dl>
            </div>
          </div>
        </section>
      ) : null}
    </>
  );
}

function rawValidDays(days: number): (typeof WINDOWS)[number] {
  return WINDOWS.includes(days as (typeof WINDOWS)[number]) ? (days as (typeof WINDOWS)[number]) : 30;
}
