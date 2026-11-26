import type { Metadata } from "next";
import { revalidatePath } from "next/cache";
import Link from "next/link";
import { redirect } from "next/navigation";

import { attempt, Badge, Empty, PageHead, Problem } from "@/components/ui";
import { creditTenantWallet, getTenants, updateTenantCompliance } from "@/lib/backend";
import { dateTime, rupees } from "@/lib/format";

export const metadata: Metadata = { title: "Tenants" };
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
        title="Tenants"
        lead="Every signed-up business on the platform. Credit test wallet funds and approve KYC / outbound declaration before live lead calls."
      />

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

      {tenants.error ? <Problem error={tenants.error} /> : null}
      {tenants.data && tenants.data.length === 0 ? (
        <Empty title="No businesses registered yet">
          Sign up a fresh business in the Customer Portal (/register) or load a fact list on the server.
        </Empty>
      ) : null}
      {tenants.data && tenants.data.length > 0 ? (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Business</th>
                <th>Plan & Wallet</th>
                <th>KYC & Outbound A2P</th>
                <th className="num">Facts</th>
                <th className="num">Calls</th>
                <th>Credit Test Wallet</th>
                <th>Approve KYC / Outbound</th>
              </tr>
            </thead>
            <tbody>
              {tenants.data.map((tenant) => (
                <tr key={tenant.tenant_id}>
                  <td>
                    <strong style={{ fontWeight: 560 }}>{tenant.spoken_brand_name}</strong>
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
                      Balance: {rupees(tenant.wallet_balance_paise ?? 0)}
                    </div>
                    <div className="faint" style={{ fontSize: 11 }}>
                      {tenant.rate_per_minute_paise ? `${rupees(tenant.rate_per_minute_paise)}/min` : ""}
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
                      {tenant.a2p_declaration_ref ?? "No outbound ref"}
                    </div>
                  </td>
                  <td className="num">
                    {tenant.active_fact_version === null ? (
                      <Badge tone="bad">none</Badge>
                    ) : (
                      `v${tenant.active_fact_version}`
                    )}
                  </td>
                  <td className="num">
                    {tenant.calls > 0 ? (
                      <Link href={`/calls?tenant=${encodeURIComponent(tenant.slug)}`} style={{ color: "var(--accent)" }}>
                        {tenant.calls}
                      </Link>
                    ) : (
                      0
                    )}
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
                        style={{ width: 78, height: 30 }}
                        aria-label={`Credit INR for ${tenant.spoken_brand_name}`}
                      />
                      <button className="btn btn-small" type="submit">
                        + Credit ₹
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
                        style={{ width: 105, height: 30 }}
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
                        style={{ width: 135, height: 30 }}
                      />
                      <button className="btn btn-small btn-primary" type="submit">
                        Save
                      </button>
                    </form>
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
