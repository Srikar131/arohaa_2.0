import Link from "next/link";
import { redirect } from "next/navigation";

import { registerBusiness } from "@/lib/customer-api";
import { setCustomerSession } from "@/lib/session";

export const dynamic = "force-dynamic";

const VERTICALS = [
  { key: "REAL_ESTATE", label: "Real Estate" },
  { key: "CLINICS_HOSPITALS", label: "Clinics & Hospitals" },
  { key: "EDTECH_COACHING", label: "EdTech & Coaching" },
  { key: "AUTOMOTIVE_DEALERSHIPS", label: "Automotive Dealerships" },
  { key: "SALONS_LOCAL_SERVICES", label: "Salons & Local Services" },
  { key: "B2B_SAAS_AGENCIES", label: "B2B SaaS & Agencies" },
  { key: "GENERAL", label: "General Business" },
] as const;

async function registerAction(form: FormData) {
  "use server";
  const businessName = String(form.get("business_name") ?? "").trim();
  const legalName = String(form.get("legal_name") ?? "").trim();
  const ownerName = String(form.get("owner_name") ?? "").trim();
  const email = String(form.get("email") ?? "").trim();
  const ownerMobile = String(form.get("owner_mobile_e164") ?? "").trim();
  const vertical = String(form.get("industry_vertical") ?? "GENERAL").trim();
  const password = String(form.get("password") ?? "");

  if (!businessName || !ownerName || !email || !ownerMobile || password.length < 8) {
    redirect("/register?error=Fill%20all%20fields%20and%20use%20at%20least%208%20characters%20for%20password.");
  }

  let ok = false;
  let errMsg = "Could not create business account.";
  try {
    const created = await registerBusiness({
      business_name: businessName,
      legal_name: legalName || businessName,
      owner_name: ownerName,
      email,
      password,
      owner_mobile_e164: ownerMobile,
      industry_vertical: vertical,
    });
    await setCustomerSession(created.access_token, created.tenant_id);
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/register?error=${encodeURIComponent(errMsg)}`);
  }
  redirect("/portal/knowledge?welcome=1");
}

export default async function CustomerRegisterPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string }>;
}) {
  const { error } = await searchParams;

  return (
    <main style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24 }}>
      <section className="card" style={{ maxWidth: 520, width: "100%" }}>
        <h1 style={{ margin: "0 0 6px", fontSize: 22 }}>Create Your Business Account</h1>
        <p className="muted" style={{ margin: "0 0 18px", fontSize: 14 }}>
          Start fresh with your business profile. Next, add your services, prices, and policies so your AI voice agent can answer and place test calls.
        </p>

        {error ? (
          <p className="notice" role="alert">
            {error}
          </p>
        ) : null}

        <form action={registerAction} style={{ display: "grid", gap: 12 }}>
          <label className="field">
            <span>Business Brand Name (spoken on calls)</span>
            <input name="business_name" placeholder="Smile Dental Clinic" required />
          </label>
          <label className="field">
            <span>Legal Business Name (optional)</span>
            <input name="legal_name" placeholder="Smile Dental Care Pvt Ltd" />
          </label>
          <div className="form-grid">
            <label className="field">
              <span>Your Full Name</span>
              <input name="owner_name" placeholder="Srikar Reddy" required />
            </label>
            <label className="field">
              <span>Owner Mobile (+91...)</span>
              <input name="owner_mobile_e164" placeholder="+919876543210" required />
            </label>
          </div>
          <div className="form-grid">
            <label className="field">
              <span>Business Email</span>
              <input type="email" name="email" placeholder="owner@smiledental.in" required />
            </label>
            <label className="field">
              <span>Industry</span>
              <select name="industry_vertical" defaultValue="GENERAL">
                {VERTICALS.map((v) => (
                  <option key={v.key} value={v.key}>
                    {v.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="field">
            <span>Password (min 8 characters)</span>
            <input type="password" name="password" minLength={8} required autoComplete="new-password" />
          </label>
          <button className="btn btn-primary" type="submit">
            Create Business & Continue →
          </button>
        </form>

        <div style={{ marginTop: 16, fontSize: 14 }}>
          Already have an account?{" "}
          <Link href="/login" style={{ fontWeight: 600 }}>
            Sign in →
          </Link>
        </div>
      </section>
    </main>
  );
}
