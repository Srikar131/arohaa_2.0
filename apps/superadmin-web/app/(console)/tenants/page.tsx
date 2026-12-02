import type { Metadata } from "next";
import { revalidatePath } from "next/cache";
import Link from "next/link";
import { redirect } from "next/navigation";

import { attempt, Badge, Empty, PageHead, Problem } from "@/components/ui";
import { creditTenantWallet, getTenants, updateTenantCompliance } from "@/lib/backend";
import { dateTime, rupees } from "@/lib/format";

export const metadata: Metadata = { title: "Tenants 360°" };
export const dynamic = "force-dynamic";

async function creditAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const amountInr = Number(form.get("amount_inr"));
  const amountPaise = Math.round(amountInr * 100);
  if (!tenantId || !Number.isFinite(amountInr) || amountPaise <= 0) {
    redirect("/tenants?error=Enter%20a%20positive%20INR%20amount%20to%20credit.");
  }
  let ok = false;
  let errMsg = "Could not credit wallet.";
  try {
    await creditTenantWallet(tenantId, amountPaise);
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/tenants?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/tenants");
  redirect(`/tenants?saved=${encodeURIComponent(`Credited ₹${amountInr}`)}`);
}

async function complianceAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const kycStatus = String(form.get("kyc_status") ?? "VERIFIED").trim();
  const declaration = String(form.get("a2p_declaration_ref") ?? "").trim();
  if (!tenantId) {
    redirect("/tenants?error=Missing%20tenant%20id.");
  }
  let ok = false;
  let errMsg = "Could not update compliance.";
  try {
    await updateTenantCompliance(tenantId, {
      kyc_status: kycStatus,
      a2p_declaration_ref: declaration || null,
    });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/tenants?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/tenants");
  redirect(`/tenants?saved=${encodeURIComponent(`Updated KYC (${kycStatus})`)}`);
}

export default async function TenantsPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; saved?: string }>;
}) {
  const { error, saved } = await searchParams;
  const tenants = await attempt(getTenants);

  return (
    <>
      <PageHead
        title="Tenants 360° Directory"
        lead="Every registered business. Click any business for complete God-View control, or open their Customer Workspace directly."
      />

      {error ? (
        <p className="notice" role="alert">
          <span>{error}</span>
        </p>
      ) : null}
      {saved ? (
        <p className="notice" data-tone="info" style={{ marginBottom: 14 }}>
          <span>{saved}.</span>
        </p>
      ) : null}

      {tenants.error ? <Problem error={tenants.error} /> : null}
      {tenants.data && tenants.data.length === 0 ? (
        <Empty title="No businesses registered yet">
          Sign up a business in Customer Web (/register) to see it here.
        </Empty>
      ) : null}
      {tenants.data && tenants.data.length > 0 ? (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Business</th>
                <th>Plan &amp; Wallet</th>
                <th>KYC &amp; Outbound</th>
                <th className="num">Team / Facts</th>
                <th className="num">Calls</th>
                <th>Quick Credit</th>
                <th>Quick Compliance</th>
                <th className="num">Command</th>
              </tr>
            </thead>
            <tbody>
              {tenants.data.map((tenant) => (
                <tr key={tenant.tenant_id}>
                  <td>
                    <Link
                      href={`/tenants/${tenant.tenant_id}`}
                      style={{ fontWeight: 600, color: "var(--accent)" }}
                    >
                      {tenant.spoken_brand_name}
                    </Link>
                    <div className="mono faint" style={{ fontSize: 12 }}>
                      {tenant.slug} {tenant.owner_last4 ? `• ***${tenant.owner_last4}` : ""}
                    </div>
                    <div className="muted" style={{ fontSize: 12 }}>
                      {tenant.industry_vertical.replaceAll("_", " ").toLowerCase()}
                    </div>
                  </td>
                  <td>
                    <div>{tenant.plan_name ?? tenant.plan_slug ?? "Pilot"}</div>
                    <div className="mono" style={{ fontSize: 12 }}>
                      {rupees(tenant.wallet_balance_paise ?? 0)}
                    </div>
                  </td>
                  <td>
                    <Badge
                      tone={
                        tenant.kyc_status === "VERIFIED"
                          ? "ok"
                          : tenant.kyc_status === "SUSPENDED"
                            ? "bad"
                            : "warn"
                      }
                    >
                      {tenant.kyc_status}
                    </Badge>
                    <div className="mono faint" style={{ fontSize: 11, marginTop: 4 }}>
                      {tenant.a2p_declaration_ref ?? "no outbound ref"}
                    </div>
                  </td>
                  <td className="num mono">
                    {tenant.agents_count ?? 0} emp ·{" "}
                    {tenant.active_fact_version === null ? "no facts" : `v${tenant.active_fact_version}`}
                  </td>
                  <td className="num">
                    <Link href={`/calls?tenant=${encodeURIComponent(tenant.slug)}`} style={{ color: "var(--accent)" }}>
                      {tenant.calls}
                    </Link>
                    <div className="faint" style={{ fontSize: 11 }}>
                      {dateTime(tenant.last_call_at) || "never"}
                    </div>
                  </td>
                  <td>
                    <form action={creditAction} className="row" style={{ gap: 6 }}>
                      <input type="hidden" name="tenant_id" value={tenant.tenant_id} />
                      <input
                        name="amount_inr"
                        type="number"
                        min={10}
                        step={10}
                        defaultValue={500}
                        className="input mono"
                        style={{ width: 72, height: 28 }}
                        aria-label={`Credit INR for ${tenant.spoken_brand_name}`}
                      />
                      <button
                        className="btn btn-small"
                        type="submit"
                        aria-label={`Credit wallet for ${tenant.spoken_brand_name}`}
                      >
                        Credit
                      </button>
                    </form>
                  </td>
                  <td>
                    <form action={complianceAction} className="row" style={{ gap: 6 }}>
                      <input type="hidden" name="tenant_id" value={tenant.tenant_id} />
                      <select
                        name="kyc_status"
                        defaultValue={tenant.kyc_status}
                        className="select"
                        style={{ width: 98, height: 28 }}
                      >
                        <option value="PENDING">PENDING</option>
                        <option value="VERIFIED">VERIFIED</option>
                        <option value="SUSPENDED">SUSPENDED</option>
                      </select>
                      <input
                        name="a2p_declaration_ref"
                        defaultValue={tenant.a2p_declaration_ref ?? "FOUNDER-PILOT-TEST"}
                        placeholder="A2P ref"
                        className="input mono"
                        style={{ width: 120, height: 28 }}
                      />
                      <button className="btn btn-small" type="submit">
                        Save
                      </button>
                    </form>
                  </td>
                  <td>
                    <div className="row" style={{ justifyContent: "flex-end", gap: 6 }}>
                      <Link className="btn btn-small btn-primary" href={`/tenants/${tenant.tenant_id}`}>
                        360° View
                      </Link>
                      <form action={`/api/tenants/${tenant.tenant_id}/impersonate`} method="POST" target="_blank">
                        <button className="btn btn-small" type="submit">
                          Open Portal ↗
                        </button>
                      </form>
                    </div>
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
