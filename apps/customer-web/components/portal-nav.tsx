"use client";

import {
  BookOpenText,
  ChartLineUp,
  ChatCircleDots,
  Funnel,
  House,
  type Icon,
  Lightning,
  Megaphone,
  Phone,
  SimCard,
  UserPlus,
  UsersThree,
  Wallet,
} from "@phosphor-icons/react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

export interface NavAgentItem {
  agent_id: string;
  persona_name: string;
  name: string;
  is_active: boolean;
}

function NavItem({
  href,
  icon: IconComponent,
  label,
  current,
  trailing,
}: {
  href: string;
  icon: Icon;
  label: string;
  current: boolean;
  trailing?: ReactNode;
}) {
  return (
    <Link href={href} className="nav-link" aria-current={current ? "page" : undefined}>
      <IconComponent size={18} weight={current ? "fill" : "regular"} aria-hidden />
      <span className="nav-label">{label}</span>
      {trailing}
    </Link>
  );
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
    <nav className="nav-list" aria-label="Workspace navigation">
      <NavItem href="/portal" icon={House} label="Home" current={pathname === "/portal"} />
      <NavItem
        href="/portal/escalations"
        icon={ChatCircleDots}
        label="Needs you"
        current={isCurrent("/portal/escalations")}
        trailing={
          pendingEscalations > 0 ? (
            <span className="nav-badge" aria-label={`${pendingEscalations} waiting`}>
              {pendingEscalations}
            </span>
          ) : null
        }
      />

      <div className="nav-section">AI employees</div>
      <NavItem
        href="/portal/agents"
        icon={UsersThree}
        label="Employees"
        current={pathname === "/portal/agents"}
        trailing={<span className="nav-count">{agents.length}</span>}
      />
      {agents.slice(0, 6).map((a) => {
        const href = `/portal/agents/${a.agent_id}`;
        return (
          <Link
            key={a.agent_id}
            href={href}
            className="nav-sublink"
            aria-current={pathname.startsWith(href) ? "page" : undefined}
          >
            <span className="truncate">{a.persona_name}</span>
            <span className="state" data-live={a.is_active ? "true" : undefined}>
              {a.is_active ? "Live" : "Paused"}
            </span>
          </Link>
        );
      })}
      <NavItem
        href="/portal/knowledge"
        icon={BookOpenText}
        label="Business knowledge"
        current={isCurrent("/portal/knowledge")}
      />
      <NavItem href="/portal/onboarding" icon={UserPlus} label="Hire an employee" current={isCurrent("/portal/onboarding")} />

      <div className="nav-section">Results</div>
      <NavItem href="/portal/calls" icon={Phone} label="Conversations" current={isCurrent("/portal/calls")} />
      <NavItem href="/portal/leads" icon={Funnel} label="Leads" current={isCurrent("/portal/leads")} />
      <NavItem
        href="/portal/performance"
        icon={ChartLineUp}
        label="Performance"
        current={isCurrent("/portal/performance")}
      />

      <div className="nav-section">Channels</div>
      <NavItem href="/portal/numbers" icon={SimCard} label="Phone numbers" current={isCurrent("/portal/numbers")} />
      <NavItem href="/portal/campaigns" icon={Megaphone} label="Campaigns" current={isCurrent("/portal/campaigns")} />
      <NavItem
        href="/portal/integrations"
        icon={Lightning}
        label="Instant leads and API"
        current={isCurrent("/portal/integrations")}
      />

      <div className="nav-section">Account</div>
      <NavItem href="/portal/billing" icon={Wallet} label="Credits and billing" current={isCurrent("/portal/billing")} />
    </nav>
  );
}
