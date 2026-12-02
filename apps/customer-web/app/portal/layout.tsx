import Link from "next/link";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { PortalNav } from "@/components/portal-nav";
import { tryLoad } from "@/components/portal-ui";
import { CustomerApiError, getMe, listAgents, listEscalations } from "@/lib/customer-api";
import { formatRupeesFromPaise } from "@/lib/format";
import { clearCustomerSession, getCustomerTenantId, getCustomerToken } from "@/lib/session";

async function signOutAction() {
  "use server";
  await clearCustomerSession();
  redirect("/login");
}

export default async function PortalLayout({ children }: { children: ReactNode }) {
  const token = await getCustomerToken();
  if (!token) {
    redirect("/login");
  }
  const tenantId = await getCustomerTenantId();
  const me = await tryLoad(() => getMe());
  if (me.error instanceof CustomerApiError && (me.error.status === 401 || me.error.status === 404)) {
    redirect("/login");
  }
  const profile = me.data;

  const [agentsRes, escRes] = await Promise.all([
    tryLoad(() => listAgents()),
    tryLoad(() => listEscalations()),
  ]);
  const agents = (agentsRes.data ?? []).map((a) => ({
    agent_id: a.agent_id,
    persona_name: a.persona_name,
    name: a.name,
    is_active: a.is_active,
  }));
  const pendingEscalations = (escRes.data ?? []).filter((e) => e.status === "PENDING").length;

  const balancePaise = profile?.wallet_balance_paise ?? 0;
  const ratePerMin = profile?.plan.rate_per_minute_paise || 600;
  const approxMins = Math.max(0, Math.floor(balancePaise / ratePerMin));

  return (
    <div className="portal-shell">
      <aside className="sidebar">
        <div>
          <div className="brand">
            Arohha
            <span className="brand-sub">AI Voice Employees</span>
          </div>
          {profile ? (
            <div style={{ marginTop: 10, fontSize: 12 }}>
              <div style={{ fontWeight: 600 }}>{profile.spoken_brand_name}</div>
              {profile.user.email ? (
                <div className="mono muted" style={{ fontSize: 11, marginTop: 2 }}>
                  {profile.user.email}
                </div>
              ) : null}
            </div>
          ) : tenantId ? (
            <div className="mono muted" style={{ fontSize: 11, marginTop: 6 }}>
              Workspace {tenantId.slice(0, 8)}...
            </div>
          ) : null}
        </div>

        <PortalNav agents={agents} pendingEscalations={pendingEscalations} />

        <div style={{ marginTop: "auto", display: "grid", gap: 10 }}>
          {profile ? (
            <div className="sidebar-wallet">
              <div className="kpi-label">Credits</div>
              <div style={{ fontSize: 20, fontWeight: 700 }}>{formatRupeesFromPaise(balancePaise)}</div>
              <div className="muted" style={{ fontSize: 12 }}>
                ~{approxMins} min at {formatRupeesFromPaise(ratePerMin)}/min
              </div>
              <Link className="btn" href="/portal/billing" style={{ width: "100%", fontSize: 13 }}>
                + Add Credits
              </Link>
            </div>
          ) : null}
          <form action={signOutAction}>
            <button className="btn" type="submit" style={{ width: "100%" }}>
              Sign Out
            </button>
          </form>
        </div>
      </aside>
      <main className="portal-main">{children}</main>
    </div>
  );
}
