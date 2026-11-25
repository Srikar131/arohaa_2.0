import type { Metadata } from "next";
import { revalidatePath } from "next/cache";

import { attempt, Badge, PageHead, Problem } from "@/components/ui";
import {
  assignTenantPlan,
  getBillingPlans,
  getRateCards,
  getTenants,
  upsertBillingPlan,
} from "@/lib/backend";
import { dateTime, rupees } from "@/lib/format";

export const metadata: Metadata = { title: "Plans & Rate Cards" };
export const dynamic = "force-dynamic";

async function savePlanAction(form: FormData) {
  "use server";
  const rate = Number(form.get("rate_per_minute_paise"));
  if (!Number.isInteger(rate) || rate <= 0 || rate % 2 !== 0) {
    return;
  }
  await upsertBillingPlan({
    slug: String(form.get("slug") ?? "").trim(),
    display_name: String(form.get("display_name") ?? "").trim(),
    billing_mode: String(form.get("billing_mode") ?? "PREPAID_WALLET"),
    monthly_base_fee_paise: Math.max(0, Math.round(Number(form.get("monthly_base_fee_paise")) || 0)),
    rate_per_minute_paise: rate,
    included_minutes: Math.max(0, Math.round(Number(form.get("included_minutes")) || 0)),
    max_concurrent_calls: Math.max(1, Math.round(Number(form.get("max_concurrent_calls")) || 5)),
    max_agents: Math.max(1, Math.round(Number(form.get("max_agents")) || 3)),
    is_active: true,
  }).catch(() => undefined);
  revalidatePath("/plans");
}

async function assignPlanAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const planSlug = String(form.get("plan_slug") ?? "").trim();
  if (tenantId && planSlug) {
    await assignTenantPlan(tenantId, planSlug).catch(() => undefined);
  }
  revalidatePath("/plans");
}

export default async function PlansAndRateCardsPage() {
  const [plansRes, cardsRes, tenantsRes] = await Promise.all([
    attempt(() => getBillingPlans()),
    attempt(() => getRateCards()),
    attempt(() => getTenants()),
  ]);

  return (
    <>
      <PageHead
        title="Commercial Plans & Vendor Rate Cards"
        lead="Configure flexible INR whole-paise plans (per-minute rate must be even so 30s pulses are whole paise) and inspect internal vendor rate cards."
      />

      <section className="section">
        <div className="section-head">
          <h2>Create / Update Billing Plan</h2>
        </div>
        <form className="filters" action={savePlanAction}>
          <div className="field">
            <label htmlFor="slug">Plan Slug</label>
            <input id="slug" name="slug" className="input mono" placeholder="scale-400" required />
          </div>
          <div className="field">
            <label htmlFor="display_name">Display Name</label>
            <input id="display_name" name="display_name" className="input" placeholder="Scale ₹4/min" required />
          </div>
          <div className="field">
            <label htmlFor="billing_mode">Billing Mode</label>
            <select id="billing_mode" name="billing_mode" className="select">
              <option value="PREPAID_WALLET">PREPAID_WALLET</option>
              <option value="POSTPAID_ENTERPRISE">POSTPAID_ENTERPRISE</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="rate_per_minute_paise">Rate Paise / Min (Even)</label>
            <input
              id="rate_per_minute_paise"
              name="rate_per_minute_paise"
              type="number"
              step={2}
              min={100}
              defaultValue={450}
              className="input mono"
              required
            />
          </div>
          <div className="field">
            <label htmlFor="monthly_base_fee_paise">Monthly Fee (Paise)</label>
            <input
              id="monthly_base_fee_paise"
              name="monthly_base_fee_paise"
              type="number"
              min={0}
              defaultValue={999900}
              className="input mono"
            />
          </div>
          <div className="field">
            <label htmlFor="max_concurrent_calls">Max Concurrency</label>
            <input
              id="max_concurrent_calls"
              name="max_concurrent_calls"
              type="number"
              min={1}
              defaultValue={50}
              className="input mono"
            />
          </div>
          <div className="field" style={{ justifyContent: "flex-end" }}>
            <button className="btn btn-primary" type="submit">
              Save Plan
            </button>
          </div>
        </form>
      </section>

      <section className="section">
        <div className="section-head">
          <h2>Assign Plan to Tenant</h2>
        </div>
        <form className="filters" action={assignPlanAction}>
          <div className="field">
            <label htmlFor="assign_tenant">Tenant</label>
            <select id="assign_tenant" name="tenant_id" className="select" required>
              {(tenantsRes.data ?? []).map((t) => (
                <option key={t.tenant_id} value={t.tenant_id}>
                  {t.spoken_brand_name} ({t.slug})
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="assign_plan">Commercial Plan</label>
            <select id="assign_plan" name="plan_slug" className="select" required>
              {(plansRes.data ?? []).map((p) => (
                <option key={p.slug} value={p.slug}>
                  {p.display_name} ({rupees(p.rate_per_minute_paise)}/min)
                </option>
              ))}
            </select>
          </div>
          <div className="field" style={{ justifyContent: "flex-end" }}>
            <button className="btn btn-primary" type="submit">
              Assign Plan
            </button>
          </div>
        </form>
      </section>

      {plansRes.error ? <Problem error={plansRes.error} /> : null}
      {plansRes.data ? (
        <section className="section">
          <div className="section-head">
            <h2>Configured Plans</h2>
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Plan</th>
                  <th>Mode</th>
                  <th>Monthly</th>
                  <th>Rate / Min</th>
                  <th>30s Pulse</th>
                  <th>Concurrency / Agents</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {plansRes.data.map((p) => (
                  <tr key={p.plan_id}>
                    <td>
                      <strong>{p.display_name}</strong>
                      <div className="mono muted">{p.slug}</div>
                    </td>
                    <td>{p.billing_mode}</td>
                    <td className="mono">{rupees(p.monthly_base_fee_paise)}</td>
                    <td className="mono">{rupees(p.rate_per_minute_paise)}</td>
                    <td className="mono">{rupees(p.pulse_cost_paise)}</td>
                    <td className="mono">
                      {p.max_concurrent_calls} / {p.max_agents}
                    </td>
                    <td>
                      <Badge tone={p.is_active ? "ok" : "neutral"}>
                        {p.is_active ? "Active" : "Inactive"}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {cardsRes.error ? <Problem error={cardsRes.error} /> : null}
      {cardsRes.data ? (
        <section className="section">
          <div className="section-head">
            <h2>Internal Vendor Rate Cards</h2>
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Version</th>
                  <th>Effective</th>
                  <th>Active</th>
                  <th>Worker Subpaise/s</th>
                  <th>LiveKit Subpaise/min</th>
                  <th>Notes</th>
                </tr>
              </thead>
              <tbody>
                {cardsRes.data.map((c) => (
                  <tr key={c.rate_card_version}>
                    <td className="mono">{c.rate_card_version}</td>
                    <td className="mono">{dateTime(c.effective_from)}</td>
                    <td>
                      <Badge tone={c.is_active ? "ok" : "neutral"}>
                        {c.is_active ? "Active" : "Archived"}
                      </Badge>
                    </td>
                    <td className="mono">{c.infra_worker_subpaise_per_sec}</td>
                    <td className="mono">{c.livekit_subpaise_per_min}</td>
                    <td>{c.notes ?? "—"}</td>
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
