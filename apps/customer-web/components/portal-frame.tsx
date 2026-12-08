"use client";

import { CaretRight, List, X } from "@phosphor-icons/react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useEffect, useRef, useState } from "react";

interface CrumbAgent {
  agent_id: string;
  persona_name: string;
}

const SECTION_LABELS: Record<string, { label: string; href: string; parent?: { label: string; href: string } }> = {
  agents: { label: "Employees", href: "/portal/agents" },
  onboarding: { label: "Hire", href: "/portal/onboarding", parent: { label: "Employees", href: "/portal/agents" } },
  playground: {
    label: "Practice call",
    href: "/portal/playground",
    parent: { label: "Employees", href: "/portal/agents" },
  },
  knowledge: { label: "Business knowledge", href: "/portal/knowledge" },
  calls: { label: "Conversations", href: "/portal/calls" },
  leads: { label: "Leads", href: "/portal/leads" },
  performance: { label: "Performance", href: "/portal/performance" },
  escalations: { label: "Needs you", href: "/portal/escalations" },
  numbers: { label: "Phone numbers", href: "/portal/numbers" },
  campaigns: { label: "Campaigns", href: "/portal/campaigns" },
  integrations: { label: "Instant leads and API", href: "/portal/integrations" },
  billing: { label: "Credits and billing", href: "/portal/billing" },
  "voice-preview": { label: "Voice preview", href: "/portal/voice-preview" },
};

/** A malformed address must not break the frame around the page that reports it. */
function safeDecode(part: string) {
  try {
    return decodeURIComponent(part);
  } catch {
    return part;
  }
}

function buildCrumbs(pathname: string, agents: CrumbAgent[]) {
  const [first, second] = pathname.replace(/^\/portal\/?/, "").split("/").filter(Boolean);
  if (!first) return [{ label: "Home", href: "/portal" }];
  const section = SECTION_LABELS[first];
  if (!section) return [{ label: "Home", href: "/portal" }];
  const crumbs: Array<{ label: string; href: string }> = [];
  if (section.parent) crumbs.push(section.parent);
  crumbs.push({ label: section.label, href: section.href });
  if (second) {
    const id = safeDecode(second);
    if (first === "agents") {
      const agent = agents.find((a) => a.agent_id === id);
      crumbs.push({ label: agent?.persona_name ?? "Employee", href: pathname });
    } else if (first === "calls") {
      crumbs.push({ label: `Call ${id.slice(0, 8)}`, href: pathname });
    } else {
      crumbs.push({ label: id, href: pathname });
    }
  }
  return crumbs;
}

export function PortalFrame({
  sidebar,
  actions,
  agents,
  children,
}: {
  sidebar: ReactNode;
  actions: ReactNode;
  agents: CrumbAgent[];
  children: ReactNode;
}) {
  const pathname = usePathname();
  // The drawer remembers which page it was opened on, so any navigation closes it.
  const [openOn, setOpenOn] = useState<string | null>(null);
  const open = openOn === pathname;
  const sheetRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    sheetRef.current?.scrollTo({ top: 0 });
  }, [pathname]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpenOn(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const crumbs = buildCrumbs(pathname, agents);

  return (
    <div className="app" data-nav-open={open ? "true" : undefined}>
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <aside className="app-sidebar" id="portal-sidebar" aria-label="Workspace">
        {open ? (
          <button
            type="button"
            className="icon-btn"
            style={{ position: "absolute", top: 14, right: 10 }}
            aria-label="Close menu"
            onClick={() => setOpenOn(null)}
          >
            <X size={18} />
          </button>
        ) : null}
        {sidebar}
      </aside>
      <button
        type="button"
        className="app-scrim"
        aria-label="Close menu"
        tabIndex={-1}
        onClick={() => setOpenOn(null)}
      />
      <div className="app-sheet" ref={sheetRef} style={{ scrollPaddingTop: "var(--topbar-h)" }}>
        <header className="app-topbar">
          <button
            type="button"
            className="icon-btn topbar-menu"
            aria-label="Open menu"
            aria-expanded={open}
            aria-controls="portal-sidebar"
            onClick={() => setOpenOn(pathname)}
          >
            <List size={20} />
          </button>
          <nav className="crumbs" aria-label="Breadcrumb">
            {crumbs.map((crumb, index) => {
              const last = index === crumbs.length - 1;
              return (
                <span key={crumb.href + crumb.label} className={last ? "truncate" : "crumb-parent"}>
                  {last ? (
                    <span aria-current="page">{crumb.label}</span>
                  ) : (
                    <span className="cluster" style={{ gap: 6, flexWrap: "nowrap" }}>
                      <Link href={crumb.href}>{crumb.label}</Link>
                      <CaretRight className="sep" size={12} aria-hidden />
                    </span>
                  )}
                </span>
              );
            })}
          </nav>
          <div className="topbar-actions">{actions}</div>
        </header>
        <main id="main" className="app-content" tabIndex={-1}>
          {children}
        </main>
      </div>
    </div>
  );
}
