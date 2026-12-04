import { Confetti, WarningCircle } from "@phosphor-icons/react/dist/ssr";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { PageHeader, tryLoad } from "@/components/portal-ui";
import { QuickHireWizard } from "@/components/quick-hire-wizard";
import { getMe, quickSetupEmployee } from "@/lib/customer-api";
import { formatRupeesFromPaise } from "@/lib/format";

export const dynamic = "force-dynamic";

async function hireAction(form: FormData) {
  "use server";
  const jobMode = String(form.get("job_mode") ?? "INSTANT").trim() as "INSTANT" | "INBOUND" | "BULK";
  const employeeName = String(form.get("employee_name") ?? "Kavya").trim();
  const roleTitle = String(form.get("role_title") ?? "AI Voice Assistant").trim();
  const primaryLanguage = String(form.get("primary_language") ?? "te-IN").trim() as
    | "te-IN"
    | "hi-IN"
    | "en-IN";
  const languageMode =
    String(form.get("language_mode") ?? "AUTO").trim() === "STRICT" ? "STRICT" : "AUTO";
  const gender = String(form.get("gender") ?? "female").trim() as "male" | "female";
  const promptSummary = String(form.get("prompt_summary") ?? "").trim();
  const rawCity = String(form.get("city") ?? "").trim();
  const city = rawCity || undefined;
  const websiteUrl = String(form.get("website_url") ?? "").trim() || null;
  const updateFacts = form.get("update_facts") === "on";

  let items: Array<{ name: string; price_inr: number }> = [];
  try {
    const parsed = JSON.parse(String(form.get("items_json") ?? "[]")) as Array<{
      name?: string;
      price_inr?: number;
    }>;
    items = parsed
      .filter((i) => typeof i.name === "string" && i.name.trim())
      .map((i) => ({ name: String(i.name).trim(), price_inr: Math.max(0, Number(i.price_inr) || 0) }));
  } catch {
    items = [];
  }

  let createdAgentId = "";
  let errMsg = "Could not create AI employee.";
  try {
    const res = await quickSetupEmployee({
      job_mode: jobMode,
      employee_name: employeeName,
      role_title: roleTitle,
      primary_language: primaryLanguage,
      language_mode: languageMode,
      gender,
      prompt_summary: promptSummary,
      items,
      city,
      website_url: websiteUrl,
      update_facts: updateFacts,
    });
    createdAgentId = res.agent.agent_id;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }

  if (!createdAgentId) {
    redirect(`/portal/onboarding?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal");
  revalidatePath("/portal/agents");
  redirect(`/portal/agents/${encodeURIComponent(createdAgentId)}?tab=test&hired=1`);
}

export default async function OnboardingPage({
  searchParams,
}: {
  searchParams: Promise<{ welcome?: string; error?: string }>;
}) {
  const { welcome, error } = await searchParams;
  const meRes = await tryLoad(() => getMe());
  const me = meRes.data;

  return (
    <>
      <PageHeader
        title="Hire an AI employee"
        subtitle="Set it up on one screen, then hear it speak in your browser or let it ring your own phone."
      />

      {welcome && me ? (
        <p className="notice" data-tone="ok">
          <Confetti size={18} weight="fill" aria-hidden />
          <span>
            Your account is ready. You have <strong>{formatRupeesFromPaise(me.wallet_balance_paise)}</strong> in
            starter credits to build and test your first employee.
          </span>
        </p>
      ) : null}
      {error ? (
        <p className="notice" role="alert">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <span>{error}</span>
        </p>
      ) : null}

      <QuickHireWizard
        brandName={me?.spoken_brand_name ?? "Your Business"}
        hasActiveFacts={me?.active_fact_version !== null}
        hireAction={hireAction}
      />
    </>
  );
}
