import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { PortalNav } from "@/components/portal-nav";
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

  return (
    <div className="portal-shell">
      <aside className="sidebar">
        <div>
          <div className="brand">
            Arohha
            <span className="brand-sub">AI Voice Revenue Portal</span>
          </div>
          {tenantId ? (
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
