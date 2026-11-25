import Link from "next/link";
import { redirect } from "next/navigation";

import { exchangeApiKey } from "@/lib/customer-api";
import { setCustomerSession } from "@/lib/session";

export const dynamic = "force-dynamic";

async function signInAction(form: FormData) {
  "use server";
  const raw = form.get("api_key");
  const apiKey = typeof raw === "string" ? raw.trim() : "";
  if (!apiKey) {
    redirect("/login?error=missing_key");
  }
  let ok = false;
  try {
    const session = await exchangeApiKey(apiKey);
    await setCustomerSession(session.access_token, session.tenant_id);
    ok = true;
  } catch {
    redirect("/login?error=invalid_key");
  }
  if (ok) {
    redirect("/portal");
  }
}

export default async function CustomerLoginPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string }>;
}) {
  const { error } = await searchParams;

  return (
    <main style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24 }}>
      <section className="card" style={{ maxWidth: 440, width: "100%" }}>
        <h1 style={{ margin: "0 0 6px", fontSize: 22 }}>Arohha Business Portal</h1>
        <p className="muted" style={{ margin: "0 0 18px", fontSize: 14 }}>
          Sign in using your tenant API key (<span className="mono">arohha_live_...</span>) to manage your AI
          calling agents, CRM automations, Fact-Graph knowledge, and ROI reports.
        </p>

        {error ? (
          <p className="notice" role="alert">
            {error === "missing_key"
              ? "Please enter an API key."
              : "Could not verify that API key against the gateway."}
          </p>
        ) : null}

        <form action={signInAction} style={{ display: "grid", gap: 14 }}>
          <label className="field">
            <span>Business API Key</span>
            <input
              type="password"
              name="api_key"
              placeholder="arohha_live_..."
              required
              autoComplete="off"
            />
          </label>
          <button className="btn btn-primary" type="submit">
            Sign In to Business Portal
          </button>
        </form>

        <div style={{ marginTop: 18, fontSize: 13 }} className="muted">
          <Link href="/">← Back to status page</Link>
        </div>
      </section>
    </main>
  );
}
