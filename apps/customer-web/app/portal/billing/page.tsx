import { revalidatePath } from "next/cache";

import { ErrorNotice, KpiCard, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import { createTopupOrder, getBillingSummary } from "@/lib/customer-api";
import { formatDateTimeIST, formatRupeesFromPaise } from "@/lib/format";

export const dynamic = "force-dynamic";

async function topupAction(form: FormData) {
  "use server";
  const rupees = Number(form.get("rupees"));
  if (Number.isFinite(rupees) && rupees >= 100) {
    const amountPaise = Math.round(rupees) * 100;
    await createTopupOrder(amountPaise).catch(() => undefined);
  }
  revalidatePath("/portal/billing");
}

export default async function CustomerBillingPage() {
  const loaded = await tryLoad(() => getBillingSummary());

  return (
    <>
      <PageHeader
        title="Wallet, Plans & GST Invoices"
        subtitle="Whole-paise prepaid/postpaid billing with transparent per-minute rates and automated GST tax invoices."
      />

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}

      {loaded.data ? (
        <>
          <div className="kpi-grid">
            <KpiCard
              label="Ledger Wallet Balance"
              value={formatRupeesFromPaise(loaded.data.wallet_balance_paise)}
              hint="Live ledger balance"
            />
            <KpiCard
              label="Current Rate"
              value={
                loaded.data.account
                  ? `${formatRupeesFromPaise(loaded.data.account.rate_per_minute_paise)} / min`
                  : "—"
              }
              hint={
                loaded.data.account
                  ? `${formatRupeesFromPaise(loaded.data.account.pulse_cost_paise)} per 30s pulse (${loaded.data.account.billing_mode})`
                  : undefined
              }
            />
            <KpiCard
              label="Auto-Recharge"
              value={loaded.data.account?.auto_recharge_enabled ? "Enabled" : "Off"}
              hint={loaded.data.account?.gstin ? `GSTIN: ${loaded.data.account.gstin}` : "No GSTIN on file"}
            />
          </div>

          <section className="card">
            <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>Create Razorpay Wallet Top-Up Order</h2>
            <form action={topupAction} className="row">
              <input
                name="rupees"
                type="number"
                min={100}
                step={100}
                defaultValue={2500}
                required
                style={{
                  width: 180,
                  padding: "8px 12px",
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: "var(--page)",
                  color: "var(--text)",
                }}
              />
              <button className="btn btn-primary" type="submit">
                Generate Razorpay Order (INR)
              </button>
            </form>
          </section>

          <section className="card">
            <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Available Commercial Plans</h2>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Plan</th>
                    <th>Mode</th>
                    <th>Monthly Fee</th>
                    <th>Per-Minute Rate</th>
                    <th>Included Min</th>
                    <th>Concurrency / Agents</th>
                  </tr>
                </thead>
                <tbody>
                  {loaded.data.available_plans.map((p) => (
                    <tr key={p.plan_id}>
                      <td>
                        <strong>{p.display_name}</strong>
                        <div className="mono muted" style={{ fontSize: 12 }}>
                          {p.slug}
                        </div>
                      </td>
                      <td>{p.billing_mode}</td>
                      <td className="mono">{formatRupeesFromPaise(p.monthly_base_fee_paise)}</td>
                      <td className="mono">{formatRupeesFromPaise(p.rate_per_minute_paise)}/min</td>
                      <td>{p.included_minutes}</td>
                      <td>
                        {p.max_concurrent_calls} calls • {p.max_agents} agents
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="card">
            <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Recent Payments &amp; GST Invoices</h2>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Order / Reference</th>
                    <th>Purpose</th>
                    <th>Amount</th>
                    <th>Status</th>
                    <th>Date (IST)</th>
                  </tr>
                </thead>
                <tbody>
                  {loaded.data.recent_payments.map((pay) => (
                    <tr key={pay.payment_id}>
                      <td className="mono">{pay.provider_order_id ?? pay.payment_id.slice(0, 8)}</td>
                      <td>{pay.purpose}</td>
                      <td className="mono">{formatRupeesFromPaise(pay.amount_paise)}</td>
                      <td>
                        <StatusPill status={pay.status} />
                      </td>
                      <td className="mono">{formatDateTimeIST(pay.created_at)}</td>
                    </tr>
                  ))}
                  {loaded.data.gst_invoices.map((inv) => (
                    <tr key={inv.invoice_id}>
                      <td className="mono">{inv.invoice_number}</td>
                      <td>
                        GST Invoice ({inv.period_start} → {inv.period_end})
                      </td>
                      <td className="mono">{formatRupeesFromPaise(inv.total_paise)}</td>
                      <td>
                        <StatusPill status={inv.status} />
                      </td>
                      <td className="mono">{inv.period_end}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      ) : null}
    </>
  );
}
