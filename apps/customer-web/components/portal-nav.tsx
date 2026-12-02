"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export interface NavAgentItem {
  agent_id: string;
  persona_name: string;
  name: string;
  is_active: boolean;
}

export function PortalNav({
  agents,
  pendingEscalations,
}: {
  agents: NavAgentItem[];
  pendingEscalations: number;
}) {
  const pathname = usePathname();

  const isCurrent = (href: string) =>
    href === "/portal" ? pathname === "/portal" : pathname === href || pathname.startsWith(`${href}/`);

  return (
    <nav className="nav-list" aria-label="Business workspace navigation">
      <Link href="/portal" className="nav-link" aria-current={pathname === "/portal" ? "page" : undefined}>
        Home
      </Link>

      <div className="nav-section">AI Employees</div>
      <Link
        href="/portal/agents"
        className="nav-link"
        aria-current={pathname === "/portal/agents" ? "page" : undefined}
      >
        All Employees ({agents.length})
      </Link>
      {agents.slice(0, 5).map((a) => {
        const href = `/portal/agents/${a.agent_id}`;
        return (
          <Link
            key={a.agent_id}
            href={href}
            className="nav-sublink"
            aria-current={pathname.startsWith(href) ? "page" : undefined}
          >
            <span>{a.persona_name}</span>
            <span className="muted" style={{ fontSize: 11 }}>
              {a.is_active ? "live" : "paused"}
            </span>
          </Link>
        );
      })}
      <Link
        href="/portal/onboarding"
        className="nav-link"
        aria-current={isCurrent("/portal/onboarding") ? "page" : undefined}
      >
        + Hire Employee
      </Link>

      <div className="nav-section">Results</div>
      <Link
        href="/portal/leads"
        className="nav-link"
        aria-current={isCurrent("/portal/leads") ? "page" : undefined}
      >
        Leads
      </Link>
      <Link
        href="/portal/calls"
        className="nav-link"
        aria-current={isCurrent("/portal/calls") ? "page" : undefined}
      >
        Conversations
      </Link>
      <Link
        href="/portal/performance"
        className="nav-link"
        aria-current={isCurrent("/portal/performance") ? "page" : undefined}
      >
        Performance
      </Link>
      <Link
        href="/portal/escalations"
        className="nav-link"
        style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}
        aria-current={isCurrent("/portal/escalations") ? "page" : undefined}
      >
        <span>Needs You</span>
        {pendingEscalations > 0 ? (
          <span className="badge" data-tone="warn">
            {pendingEscalations}
          </span>
        ) : null}
      </Link>

      <div className="nav-section">Calling &amp; Workspace</div>
      <Link
        href="/portal/campaigns"
        className="nav-link"
        aria-current={isCurrent("/portal/campaigns") ? "page" : undefined}
      >
        Campaigns
      </Link>
      <Link
        href="/portal/integrations"
        className="nav-link"
        aria-current={isCurrent("/portal/integrations") ? "page" : undefined}
      >
        Instant Leads &amp; API
      </Link>
      <Link
        href="/portal/numbers"
        className="nav-link"
        aria-current={isCurrent("/portal/numbers") ? "page" : undefined}
      >
        Phone Numbers
      </Link>
      <Link
        href="/portal/knowledge"
        className="nav-link"
        aria-current={isCurrent("/portal/knowledge") ? "page" : undefined}
      >
        Business Knowledge
      </Link>
      <Link
        href="/portal/billing"
        className="nav-link"
        aria-current={isCurrent("/portal/billing") ? "page" : undefined}
      >
        Credits &amp; Billing
      </Link>
    </nav>
  );
}
