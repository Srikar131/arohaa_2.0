"use client";

import {
  BellRinging,
  Buildings,
  ChartLineUp,
  CurrencyInr,
  Flask,
  PhoneOutgoing,
  PlugsConnected,
  SlidersHorizontal,
  TerminalWindow,
  Waveform,
} from "@phosphor-icons/react";
import Link from "next/link";
import { usePathname } from "next/navigation";

const GROUPS = [
  {
    title: "Command",
    items: [
      { href: "/", label: "Command Deck", icon: ChartLineUp, matchPrefix: false },
      { href: "/tenants", label: "Tenants 360°", icon: Buildings, matchPrefix: true },
    ],
  },
  {
    title: "Live Ops",
    items: [
      { href: "/calls", label: "Calls", icon: Waveform, matchPrefix: true },
      { href: "/needs-you", label: "Needs you", icon: BellRinging, matchPrefix: true },
      { href: "/leads", label: "Leads", icon: PhoneOutgoing, matchPrefix: true },
      { href: "/logs", label: "Live Logs", icon: TerminalWindow, matchPrefix: true },
    ],
  },
  {
    title: "Commercial",
    items: [
      { href: "/finops", label: "Wallets & FinOps", icon: CurrencyInr, matchPrefix: true },
      { href: "/plans", label: "Plans & Voice", icon: SlidersHorizontal, matchPrefix: true },
    ],
  },
  {
    title: "Infra & R&D",
    items: [
      { href: "/fleet", label: "Carrier fleet", icon: PlugsConnected, matchPrefix: true },
      {
        href: "/playground",
        label: "Voice & Agent Lab",
        icon: Flask,
        matchPrefix: true,
        aliases: ["/live", "/voices"],
      },
    ],
  },
] as const;

export function Nav() {
  const pathname = usePathname();
  return (
    <nav className="nav" aria-label="Sections">
      {GROUPS.map((group) => (
        <div key={group.title} style={{ display: "contents" }}>
          <div className="nav-group">{group.title}</div>
          {group.items.map((item) => {
            const aliases: readonly string[] = "aliases" in item ? item.aliases : [];
            const current =
              item.href === "/"
                ? pathname === "/"
                : pathname.startsWith(item.href) || aliases.some((a) => pathname.startsWith(a));
            const Icon = item.icon;
            return (
              <Link key={item.href} href={item.href} aria-current={current ? "page" : undefined}>
                <Icon size={17} weight={current ? "fill" : "regular"} />
                {item.label}
              </Link>
            );
          })}
        </div>
      ))}
    </nav>
  );
}
