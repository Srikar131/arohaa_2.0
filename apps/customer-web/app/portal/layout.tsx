import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { PortalNav } from "@/components/portal-nav";
import { tryLoad } from "@/components/portal-ui";
import { CustomerApiError, getMe } from "@/lib/customer-api";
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

  return (
    <div className="portal-shell">
      <aside className="sidebar">
        <div>
          <div className="brand">
            Arohha
            <span className="brand-sub">AI Voice Revenue Portal</span>
          </div>
          {profile ? (
            <div style={{ marginTop: 10, fontSize: 12 }}>
              <div style={{ fontWeight: 600 }}>{profile.spoken_brand_name}</div>
              <div className="muted">
                Plan: {profile.plan.display_name} • {formatRupeesFromPaise(profile.wallet_balance_paise)}
              </div>
              {profile.user.email ? (
                <div className="mono muted" style={{ fontSize: 11, marginTop: 2 }}>
                  {profile.user.email}
                </div>
              ) : null}
            </div>
          ) : tenantId ? (
            <div className="mono muted" style={{ fontSize: 11, marginTop: 6 }}>
              Tenant {tenantId.slice(0, 8)}...
            </div>
          ) : null}
        </div>
        <PortalNav />
        <form action={signOutAction} style={{ marginTop: "auto" }}>
          <button className="btn" type="submit" style={{ width: "100%" }}>
            Sign Out
          </button>
        </form>
      </aside>
      <main className="portal-main">{children}</main>
    </div>
  );
}
