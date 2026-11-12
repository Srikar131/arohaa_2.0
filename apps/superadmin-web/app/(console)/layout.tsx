import { SignOut } from "@phosphor-icons/react/dist/ssr";
import type { ReactNode } from "react";

import { signOut } from "@/app/login/actions";
import { Nav } from "@/components/nav";
import { appEnvironment } from "@/lib/environment";

export default function ConsoleLayout({ children }: { children: ReactNode }) {
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <strong>Arohha</strong>
          <span>Control Room</span>
        </div>
        <Nav />
        <div className="sidebar-foot">
          <span className="env mono">{appEnvironment()}</span>
          <form action={signOut}>
            <button className="btn btn-quiet btn-small" type="submit">
              <SignOut size={15} />
              Sign out
            </button>
          </form>
        </div>
      </aside>
      <main className="main">{children}</main>
    </div>
  );
}
