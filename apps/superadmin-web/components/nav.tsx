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
  UserSound,
  Waveform,
} from "@phosphor-icons/react";
import Link from "next/link";
import { usePathname } from "next/navigation";

const GROUPS = [
  {
    title: "Platform",
    items: [
      { href: "/", label: "Overview", icon: ChartLineUp, matchPrefix: false },
      { href: "/tenants", label: "Businesses", icon: Buildings, matchPrefix: true },
      { href: "/employees", label: "AI employees", icon: UserSound, matchPrefix: true },
    ],
  },
  {
    title: "Calls",
    items: [
      { href: "/calls", label: "Calls", icon: Waveform, matchPrefix: true },
      { href: "/needs-you", label: "Needs you", icon: BellRinging, matchPrefix: true },
      { href: "/leads", label: "Leads", icon: PhoneOutgoing, matchPrefix: true },
      { href: "/logs", label: "Live logs", icon: TerminalWindow, matchPrefix: true },
    ],
  },
  {
    title: "Money",
    items: [
      { href: "/finops", label: "Wallets and costs", icon: CurrencyInr, matchPrefix: true },
      { href: "/plans", label: "Plans and voice", icon: SlidersHorizontal, matchPrefix: true },
    ],
  },
  {
    title: "Build",
    items: [
      { href: "/fleet", label: "Phone lines", icon: PlugsConnected, matchPrefix: true },
      {
        href: "/playground",
        label: "Voice lab",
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
