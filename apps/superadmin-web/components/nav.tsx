"use client";

import {
  BellRinging,
  Buildings,
  ChartLineUp,
  CurrencyInr,
  Microphone,
  PhoneCall,
  PhoneOutgoing,
  PlugsConnected,
  SlidersHorizontal,
  Waveform,
} from "@phosphor-icons/react";
import Link from "next/link";
import { usePathname } from "next/navigation";

const ITEMS = [
  { href: "/", label: "Overview", icon: ChartLineUp },
  { href: "/live", label: "Live call", icon: Microphone },
  { href: "/calls", label: "Calls", icon: PhoneCall },
  { href: "/leads", label: "Leads", icon: PhoneOutgoing },
  { href: "/needs-you", label: "Needs you", icon: BellRinging },
  { href: "/voices", label: "Voices and models", icon: Waveform },
  { href: "/tenants", label: "Tenants", icon: Buildings },
  { href: "/finops", label: "FinOps & COGS", icon: CurrencyInr },
  { href: "/plans", label: "Plans & rates", icon: SlidersHorizontal },
  { href: "/fleet", label: "Carrier fleet", icon: PlugsConnected },
] as const;

export function Nav() {
  const pathname = usePathname();
  return (
    <nav className="nav" aria-label="Sections">
      {ITEMS.map(({ href, label, icon: Icon }) => {
        const current = href === "/" ? pathname === "/" : pathname.startsWith(href);
        return (
          <Link key={href} href={href} aria-current={current ? "page" : undefined}>
            <Icon size={17} weight={current ? "fill" : "regular"} />
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
