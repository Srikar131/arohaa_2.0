import Link from "next/link";
import { redirect } from "next/navigation";

import { exchangeApiKey, loginWithPassword } from "@/lib/customer-api";
import { setCustomerSession } from "@/lib/session";

export const dynamic = "force-dynamic";

async function passwordSignInAction(form: FormData) {
  "use server";
  const email = String(form.get("email") ?? "").trim();
  const password = String(form.get("password") ?? "");
  if (!email || !password) {
    redirect("/login?error=missing_credentials");
  }
  let ok = false;
  let msg = "Invalid email or password.";
  try {
    const session = await loginWithPassword(email, password);
    await setCustomerSession(session.access_token, session.tenant_id);
    ok = true;
  } catch (err) {
    msg = err instanceof Error ? err.message : msg;
  }
  if (!ok) {
    redirect(`/login?error=${encodeURIComponent(msg)}`);
  }
  redirect("/portal");
}

async function apiKeySignInAction(form: FormData) {
  "use server";
  const raw = form.get("api_key");
  const apiKey = typeof raw === "string" ? raw.trim() : "";
  if (!apiKey) {
    redirect("/login?error=Please%20enter%20an%20API%20key.");
  }
  let ok = false;
  let msg = "Could not verify that API key against the gateway.";
  try {
    const session = await exchangeApiKey(apiKey);
    await setCustomerSession(session.access_token, session.tenant_id);
    ok = true;
  } catch (err) {
    msg = err instanceof Error ? err.message : msg;
  }
  if (!ok) {
    redirect(`/login?error=${encodeURIComponent(msg)}`);
  }
  redirect("/portal");
}

export default async function CustomerLoginPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string }>;
}) {
  const { error } = await searchParams;

  return (
    <main style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24 }}>
      <section className="card" style={{ maxWidth: 460, width: "100%" }}>
        <h1 style={{ margin: "0 0 6px", fontSize: 22 }}>Arohha Business Portal</h1>
        <p className="muted" style={{ margin: "0 0 18px", fontSize: 14 }}>
          Sign in to configure your business facts, AI calling team, leads, and call recordings.
        </p>

        {error ? (
          <p className="notice" role="alert">
            {error === "missing_credentials"
              ? "Please enter both email and password."
              : error}
          </p>
        ) : null}

        <div style={{ display: "grid", gap: 10, marginBottom: 16 }}>
          <a
            href="/api/auth/google"
            className="btn"
            style={{ justifyContent: "center", fontWeight: 600 }}
          >
            Continue with Google
          </a>
          <div className="muted" style={{ textAlign: "center", fontSize: 12 }}>
            or sign in with email &amp; password
          </div>
        </div>

        <form action={passwordSignInAction} style={{ display: "grid", gap: 14 }}>
          <label className="field">
            <span>Business Email</span>
            <input type="email" name="email" placeholder="founder@yourbusiness.in" required autoComplete="email" />
          </label>
          <label className="field">
            <span>Password</span>
            <input type="password" name="password" placeholder="••••••••" required autoComplete="current-password" />
          </label>
          <button className="btn btn-primary" type="submit">
            Sign In
          </button>
        </form>

        <div style={{ marginTop: 16, fontSize: 14 }}>
          New business?{" "}
          <Link href="/register" style={{ fontWeight: 600 }}>
            Create a business account →
          </Link>
        </div>

        <details style={{ marginTop: 18 }}>
          <summary className="muted" style={{ cursor: "pointer", fontSize: 13 }}>
            Or sign in with a Business API Key (<span className="mono">arohha_live_...</span>)
          </summary>
          <form action={apiKeySignInAction} style={{ display: "grid", gap: 10, marginTop: 12 }}>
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
            <button className="btn" type="submit">
              Sign In with API Key
            </button>
          </form>
        </details>

        <div style={{ marginTop: 18, fontSize: 13 }} className="muted">
          <Link href="/">← Back to status page</Link>
        </div>
      </section>
    </main>
  );
}
