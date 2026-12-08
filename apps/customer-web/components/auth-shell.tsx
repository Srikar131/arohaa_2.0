import Link from "next/link";
import type { ReactNode } from "react";

import { ArohhaLogo } from "@/components/brand";

/** Sign-in and sign-up frame: an ink brand panel on the left, the form on the right. The panel hides on phones. */
export function AuthShell({ aside, children }: { aside: ReactNode; children: ReactNode }) {
  return (
    <main className="auth">
      <aside className="auth-aside">
        <Link href="/" className="auth-brand" aria-label="Arohha home">
          <ArohhaLogo size={30} />
        </Link>
        <div className="auth-aside-body">{aside}</div>
        <p className="auth-langs">
          <span lang="te">తెలుగు</span> · <span lang="hi">हिन्दी</span> · <span lang="en">English</span>
        </p>
        <svg className="auth-peak" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
          <path d="M6 25V20.5H10V16H14V11.5H18V7L27 25Z" />
        </svg>
      </aside>
      <div className="auth-main">
        <div className="auth-form">
          <Link href="/" className="auth-mobile-brand" aria-label="Arohha home">
            <ArohhaLogo size={28} />
          </Link>
          {children}
        </div>
      </div>
    </main>
  );
}
