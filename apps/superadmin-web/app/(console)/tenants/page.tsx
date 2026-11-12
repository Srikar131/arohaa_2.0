import type { Metadata } from "next";
import Link from "next/link";

import { attempt, Badge, Empty, PageHead, Problem } from "@/components/ui";
import { getTenants } from "@/lib/backend";
import { dateTime, day } from "@/lib/format";

export const metadata: Metadata = { title: "Tenants" };
export const dynamic = "force-dynamic";

export default async function TenantsPage() {
  const tenants = await attempt(getTenants);
  return (
    <>
      <PageHead title="Tenants" lead="Each business on the platform and the fact list its calls answer from." />
      {tenants.error ? <Problem error={tenants.error} /> : null}
      {tenants.data && tenants.data.length === 0 ? (
        <Empty title="No tenants yet">
          A tenant is created the first time its fact list is loaded with infra/mumbai/load-facts.sh.
        </Empty>
      ) : null}
      {tenants.data && tenants.data.length > 0 ? (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Business</th>
                <th>Slug</th>
                <th>Industry</th>
                <th>Account</th>
                <th>KYC</th>
                <th className="num">Fact list</th>
                <th className="num">Calls</th>
                <th>Last call (IST)</th>
                <th>Created</th>
              </tr>
            </thead>
            <tbody>
              {tenants.data.map((tenant) => (
                <tr key={tenant.tenant_id}>
                  <td>
                    <strong style={{ fontWeight: 560 }}>{tenant.spoken_brand_name}</strong>
                    <div className="faint" style={{ fontSize: 12 }}>
                      {tenant.legal_business_name}
                    </div>
                  </td>
                  <td className="mono">{tenant.slug}</td>
                  <td className="muted">{tenant.industry_vertical.replaceAll("_", " ").toLowerCase()}</td>
                  <td>
                    <Badge tone={tenant.account_status === "ACTIVE" ? "ok" : "neutral"}>
                      {tenant.account_status === "ACTIVE" ? "Active" : "Offboarded"}
                    </Badge>
                  </td>
                  <td>
                    <Badge tone={tenant.kyc_status === "VERIFIED" ? "ok" : tenant.kyc_status === "SUSPENDED" ? "bad" : "warn"}>
                      {tenant.kyc_status === "VERIFIED" ? "Verified" : tenant.kyc_status === "SUSPENDED" ? "Suspended" : "Pending"}
                    </Badge>
                  </td>
                  <td className="num">
                    {tenant.active_fact_version === null ? (
                      <Badge tone="bad">none active</Badge>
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
                  </td>
                  <td className="mono muted">{dateTime(tenant.last_call_at) || "never"}</td>
                  <td className="muted">{day(tenant.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </>
  );
}
