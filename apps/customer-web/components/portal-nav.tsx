"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const PORTAL_ITEMS = [
  { href: "/portal", label: "ROI & Proofs" },
  { href: "/portal/knowledge", label: "Business & Facts" },
  { href: "/portal/agents", label: "AI Agent Team" },
  { href: "/portal/leads", label: "Leads & Test Call" },
  { href: "/portal/calls", label: "Calls & Transcripts" },
  { href: "/portal/campaigns", label: "Campaigns & DIDs" },
  { href: "/portal/escalations", label: "Needs You" },
  { href: "/portal/integrations", label: "CRM & Webhooks" },
  { href: "/portal/billing", label: "Wallet & Billing" },
] as const;

export function PortalNav() {
  const pathname = usePathname();
  return (
    <nav className="nav-list" aria-label="Business portal navigation">
      {PORTAL_ITEMS.map(({ href, label }) => {
        const current = href === "/portal" ? pathname === "/portal" : pathname.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            className="nav-link"
            aria-current={current ? "page" : undefined}
          >
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
