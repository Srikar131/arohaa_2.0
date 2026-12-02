"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LAB_TABS = [
  { href: "/playground", label: "Sandbox Lab" },
  { href: "/live", label: "Tenant Live Simulator" },
  { href: "/voices", label: "Voice & Model Benchmark" },
] as const;

export function LabTabs() {
  const pathname = usePathname();
  return (
    <nav className="tabs" aria-label="R&D Lab tools">
      {LAB_TABS.map((t) => (
        <Link key={t.href} href={t.href} aria-current={pathname.startsWith(t.href) ? "page" : undefined}>
          {t.label}
        </Link>
      ))}
    </nav>
  );
}
