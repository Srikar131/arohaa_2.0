import { GoogleLogo, WarningCircle } from "@phosphor-icons/react/dist/ssr";
import { cookies } from "next/headers";
import Link from "next/link";
import { redirect } from "next/navigation";

import { AuthShell } from "@/components/auth-shell";
import { RegisterForm, type RegisterState } from "@/components/register-form";
import { googleRegisterBusiness, registerBusiness } from "@/lib/customer-api";
import { decodeGooglePendingCookie, GOOGLE_PENDING_COOKIE } from "@/lib/google-oauth";
import { setCustomerSession } from "@/lib/session";

export const dynamic = "force-dynamic";

/** Keys are the gateway's industry verticals; only these are sent. */
const VERTICALS = [
  { key: "CLINICS_HOSPITALS", label: "Clinic or hospital" },
  { key: "REAL_ESTATE", label: "Real estate" },
  { key: "EDTECH_COACHING", label: "Coaching or education" },
  { key: "AUTOMOTIVE_DEALERSHIPS", label: "Car or bike dealership" },
  { key: "SALONS_LOCAL_SERVICES", label: "Salon or local service" },
  { key: "B2B_SAAS_AGENCIES", label: "Software or agency" },
  { key: "GENERAL", label: "Something else" },
] as const;

const VERTICAL_KEYS = new Set<string>(VERTICALS.map((v) => v.key));

function read(form: FormData, key: string) {
  return String(form.get(key) ?? "").trim();
}

function typedValues(form: FormData): NonNullable<RegisterState["values"]> {
  const vertical = read(form, "industry_vertical");
  return {
    business_name: read(form, "business_name"),
    legal_name: read(form, "legal_name"),
    owner_name: read(form, "owner_name"),
    owner_mobile_e164: read(form, "owner_mobile_e164"),
    email: read(form, "email"),
    industry_vertical: VERTICAL_KEYS.has(vertical) ? vertical : "GENERAL",
  };
}

/** Gateway messages are written for developers; say the same thing for an owner. */
function friendly(message: string): Pick<RegisterState, "error" | "duplicate"> {
  if (/indian mobile/i.test(message)) return { error: "Enter an Indian mobile number, like 98765 43210." };
  if (/already exists/i.test(message)) return { error: message, duplicate: true };
  return { error: message || "Your account could not be created. Try again in a minute." };
}

async function registerAction(_prev: RegisterState, form: FormData): Promise<RegisterState> {
  "use server";
  const values = typedValues(form);
  const password = String(form.get("password") ?? "");
  if (!values.business_name || !values.owner_name || !values.email || !values.owner_mobile_e164) {
    return { error: "Fill in your business name, your name, your mobile number and your email.", values };
  }
  if (password.length < 8) {
    return { error: "Use at least 8 characters for your password.", values };
  }
  try {
    const created = await registerBusiness({
      business_name: values.business_name,
      legal_name: values.legal_name || values.business_name,
      owner_name: values.owner_name,
      email: values.email,
      password,
      owner_mobile_e164: values.owner_mobile_e164,
      industry_vertical: values.industry_vertical ?? "GENERAL",
    });
    await setCustomerSession(created.access_token, created.tenant_id);
  } catch (err) {
    return { ...friendly(err instanceof Error ? err.message : ""), values };
  }
  redirect("/portal/onboarding?welcome=1");
}

async function googleRegisterAction(_prev: RegisterState, form: FormData): Promise<RegisterState> {
  "use server";
  const jar = await cookies();
  const profile = decodeGooglePendingCookie(jar.get(GOOGLE_PENDING_COOKIE)?.value);
  if (!profile) {
    redirect("/register?error=google_expired");
  }
  const values = typedValues(form);
  const ownerName = values.owner_name || profile.fullName;
  if (!values.business_name || !ownerName || !values.owner_mobile_e164) {
    return { error: "Fill in your business name, your name and your mobile number.", values };
  }
  try {
    const created = await googleRegisterBusiness({
      email: profile.email,
      sub: profile.sub,
      owner_name: ownerName,
      business_name: values.business_name,
      legal_name: values.legal_name || values.business_name,
      owner_mobile_e164: values.owner_mobile_e164,
      industry_vertical: values.industry_vertical ?? "GENERAL",
    });
    jar.delete(GOOGLE_PENDING_COOKIE);
    await setCustomerSession(created.access_token, created.tenant_id);
  } catch (err) {
    return { ...friendly(err instanceof Error ? err.message : ""), values };
  }
  redirect("/portal/onboarding?welcome=1");
}

const PAGE_ERRORS: Record<string, string> = {
  google_expired: "Your Google sign-in timed out. Continue with Google again.",
};

export default async function CustomerRegisterPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; google?: string }>;
}) {
  const { error, google } = await searchParams;
  const jar = await cookies();
  const googleProfile = google === "1" ? decodeGooglePendingCookie(jar.get(GOOGLE_PENDING_COOKIE)?.value) : null;
  // Only known codes are shown, so a crafted link cannot put its own words on this page.
  const pageError =
    google === "1" && !googleProfile ? PAGE_ERRORS.google_expired : error ? (PAGE_ERRORS[error] ?? null) : null;

  return (
    <AuthShell
      aside={
        <>
          <h2>Set up your first employee and hear it today.</h2>
          <ol className="auth-aside-steps">
            <li>
              <span>
                <strong>Create your account</strong>
                One short form. No card needed.
              </span>
            </li>
            <li>
              <span>
                <strong>Hire your employee</strong>
                Pick its job, language and voice in about two minutes.
              </span>
            </li>
            <li>
              <span>
                <strong>Teach it your business</strong>
                Services, prices, hours and address. It quotes only these.
              </span>
            </li>
            <li>
              <span>
                <strong>Hear it on a practice call</strong>
                Free in your browser, or let it ring your mobile.
              </span>
            </li>
          </ol>
        </>
      }
    >
      <div className="auth-intro">
        <h1>{googleProfile ? "Finish creating your account" : "Create your business account"}</h1>
        <p>
          {googleProfile
            ? "A few details about your business and you are in."
            : "Takes a minute. Practice calls in your browser are free."}
        </p>
      </div>

      {pageError ? (
        <p className="notice" data-tone="bad" role="alert">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <span>{pageError}</span>
        </p>
      ) : null}

      {googleProfile ? (
        <RegisterForm
          mode="google"
          action={googleRegisterAction}
          verticals={VERTICALS}
          googleEmail={googleProfile.email}
          defaultOwnerName={googleProfile.fullName}
        />
      ) : (
        <>
          <a href="/api/auth/google" className="btn btn-lg btn-block">
            <GoogleLogo size={18} weight="bold" aria-hidden />
            Continue with Google
          </a>
          <div className="divider-text">or use your email</div>
          <RegisterForm mode="email" action={registerAction} verticals={VERTICALS} />
        </>
      )}

      <p className="auth-switch">
        Already have an account? <Link href="/login">Sign in</Link>
      </p>
    </AuthShell>
  );
}
