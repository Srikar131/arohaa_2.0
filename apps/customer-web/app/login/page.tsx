import { ArrowLeft, GoogleLogo, WarningCircle } from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";
import { redirect } from "next/navigation";

import { AuthShell } from "@/components/auth-shell";
import { SignInForm, type SignInState } from "@/components/sign-in-form";
import { CustomerApiError, loginWithPassword } from "@/lib/customer-api";
import { setCustomerSession } from "@/lib/session";

export const dynamic = "force-dynamic";

const WRONG_CREDENTIALS = "That email and password do not match. Check both and try again.";

async function passwordSignInAction(_prev: SignInState, form: FormData): Promise<SignInState> {
  "use server";
  const email = String(form.get("email") ?? "").trim();
  const password = String(form.get("password") ?? "");
  if (!email || !password) {
    return { error: "Enter your email and your password.", email };
  }
  try {
    const session = await loginWithPassword(email, password);
    await setCustomerSession(session.access_token, session.tenant_id);
  } catch (err) {
    // 422 means the gateway could not even read what was typed: to the owner, that is a wrong sign-in too.
    if (err instanceof CustomerApiError && (err.status === 401 || err.status === 422)) {
      return { error: WRONG_CREDENTIALS, email };
    }
    console.error("customer sign-in failed", err instanceof Error ? err.message : err);
    return { error: "Sign-in is not working right now. Try again in a minute.", email };
  }
  redirect("/portal");
}

/**
 * Codes the Google sign-in routes send back. Only these are shown, so a crafted link
 * cannot put its own words on this page.
 */
const ERROR_TEXT: Record<string, string> = {
  google_unavailable: "Google sign-in is not available right now. Use your email and password.",
  google_cancelled: "Google sign-in was cancelled. Try again, or use your email.",
  google_expired: "Your Google sign-in timed out. Continue with Google again.",
  google_email_taken:
    "An account with this email already exists. Sign in with your password, then use Continue with Google to link it.",
  google_linked_elsewhere: "That Google account is already linked to a different Arohha sign-in.",
  google_email_mismatch: "Use the Google account that has the same email as your Arohha sign-in.",
  google_failed: "Google sign-in did not work. Try again, or use your email.",
};

export default async function CustomerLoginPage({ searchParams }: { searchParams: Promise<{ error?: string }> }) {
  const { error } = await searchParams;
  const pageError = error ? (ERROR_TEXT[error] ?? "Sign-in did not work. Try again.") : null;

  return (
    <AuthShell
      aside={
        <>
          <h2>Your calls, leads and open questions, in one place.</h2>
          <p>
            See what your AI employees handled, read any conversation, and answer the questions they saved for you.
          </p>
        </>
      }
    >
      <div className="auth-intro">
        <h1>Sign in</h1>
        <p>Use the email you registered your business with.</p>
      </div>

      {pageError ? (
        <p className="notice" data-tone="bad" role="alert">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <span>{pageError}</span>
        </p>
      ) : null}

      <a href="/api/auth/google" className="btn btn-lg btn-block">
        <GoogleLogo size={18} weight="bold" aria-hidden />
        Continue with Google
      </a>

      <div className="divider-text">or use your email</div>

      <SignInForm action={passwordSignInAction} />

      <p className="auth-switch">
        New to Arohha? <Link href="/register">Create a business account</Link>
      </p>

      <Link href="/" className="cluster faint" style={{ gap: 6, fontSize: 13, textDecoration: "none" }}>
        <ArrowLeft size={14} aria-hidden /> Back to home
      </Link>
    </AuthShell>
  );
}
