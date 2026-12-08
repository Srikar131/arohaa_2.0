"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LAB_TABS = [
  { href: "/playground", label: "Sandbox" },
  { href: "/live", label: "Try a business" },
  { href: "/voices", label: "Compare voices and models" },
] as const;

export function LabTabs() {
  const pathname = usePathname();
  return (
    <nav className="tabs" aria-label="Voice lab tools">
      {LAB_TABS.map((t) => (
        <Link key={t.href} href={t.href} aria-current={pathname.startsWith(t.href) ? "page" : undefined}>
          {t.label}
        </Link>
      ))}
    </nav>
  );
}
