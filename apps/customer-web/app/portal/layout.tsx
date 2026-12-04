import { ChatCircleDots, SignOut, Wallet } from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { ArohhaLogo } from "@/components/brand";
import { PortalFrame } from "@/components/portal-frame";
import { PortalNav } from "@/components/portal-nav";
import { Avatar, tryLoad } from "@/components/portal-ui";
import { ThemeToggle } from "@/components/theme-toggle";
import { CustomerApiError, getMe, listAgents, listEscalations } from "@/lib/customer-api";
import { formatRupeesFromPaise } from "@/lib/format";
import { clearCustomerSession, getCustomerTenantId, getCustomerToken } from "@/lib/session";

async function signOutAction() {
  "use server";
  await clearCustomerSession();
  redirect("/login");
}

/** Minutes of talk time left below which the wallet chip turns to a warning. */
const LOW_BALANCE_MINUTES = 10;

function verificationLabel(kycStatus: string | undefined, submitted: boolean | undefined) {
  if (kycStatus === "VERIFIED") return "Verified business";
  if (submitted) return "Verification in review";
  return "Not verified yet";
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
  const lowBalance = profile ? approxMins < LOW_BALANCE_MINUTES : false;
  const ownerName = profile?.user.full_name || profile?.spoken_brand_name || "Owner";

  const sidebar = (
    <>
      <div className="side-brand">
        <Link href="/portal" aria-label="Arohha home">
          <ArohhaLogo size={26} />
        </Link>
      </div>

      {profile ? (
        <div className="side-workspace">
          <strong className="truncate">{profile.spoken_brand_name}</strong>
          <span>
            {profile.plan.display_name} · {verificationLabel(profile.kyc_status, profile.kyc_submitted)}
          </span>
        </div>
      ) : tenantId ? (
        <div className="side-workspace">
          <strong>Workspace</strong>
          <span className="mono">{tenantId.slice(0, 8)}</span>
        </div>
      ) : null}

      <PortalNav agents={agents} pendingEscalations={pendingEscalations} />

      <div className="side-foot">
        <div className="account-row">
          <Avatar name={ownerName} size="sm" />
          <div className="who">
            <strong className="truncate">{ownerName}</strong>
            {profile?.user.email ? <span className="truncate">{profile.user.email}</span> : null}
          </div>
          <form action={signOutAction}>
            <button className="icon-btn" type="submit" aria-label="Sign out" title="Sign out">
              <SignOut size={18} />
            </button>
          </form>
        </div>
      </div>
    </>
  );

  const actions = (
    <>
      {pendingEscalations > 0 ? (
        <Link className="chip-link" data-tone="warn" href="/portal/escalations">
          <ChatCircleDots size={16} weight="fill" aria-hidden />
          <span>
            {pendingEscalations} <span className="chip-meta">waiting for you</span>
          </span>
        </Link>
      ) : null}
      {profile ? (
        <Link
          className="chip-link"
          data-tone={lowBalance ? "warn" : undefined}
          href="/portal/billing"
          title={`About ${approxMins} minutes of calls at ${formatRupeesFromPaise(ratePerMin)} a minute`}
        >
          <Wallet size={16} aria-hidden />
          <span className="tabular">{formatRupeesFromPaise(balancePaise)}</span>
          <span className="chip-meta tabular">{approxMins} min left</span>
        </Link>
      ) : null}
      <ThemeToggle />
    </>
  );

  return (
    <PortalFrame sidebar={sidebar} actions={actions} agents={agents}>
      {children}
    </PortalFrame>
  );
}
