import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { AgentStudio } from "@/components/agent-studio";
import { EmptyState, ErrorNotice, PageHeader, tryLoad } from "@/components/portal-ui";
import {
  createAgent,
  deleteAgent,
  getMe,
  getVoiceCatalog,
  listAgents,
  updateAgent,
  type VoiceCatalogResponse,
} from "@/lib/customer-api";

export const dynamic = "force-dynamic";

const FALLBACK_CATALOG: VoiceCatalogResponse = {
  voices: {
    "te-IN": [{ id: "tarun_te_narration", name: "Tarun", gender: "male", style: "Narration" }],
    "hi-IN": [{ id: "aditya_hi_sales", name: "Aditya", gender: "male", style: "Sales" }],
    "en-IN": [{ id: "dev_en_conversational", name: "Dev", gender: "male", style: "Conversational" }],
  },
  presets: {
    male: {
      gender: "male",
      voices: {
        "te-IN": "tarun_te_narration",
        "hi-IN": "aditya_hi_sales",
        "en-IN": "dev_en_conversational",
      },
    },
    female: {
      gender: "female",
      voices: {
        "te-IN": "kavitha_te_conversation",
        "hi-IN": "simran_hi_conversation",
        "en-IN": "simran_en_conversation",
      },
    },
  },
};

function parseVoiceConfig(raw: FormDataEntryValue | null): Record<string, unknown> {
  if (typeof raw !== "string" || !raw.trim()) return {};
  try {
    const parsed = JSON.parse(raw) as unknown;
    return parsed && typeof parsed === "object" && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : {};
  } catch {
    return {};
  }
}

async function saveAgentAction(form: FormData) {
  "use server";
  const agentId = String(form.get("agent_id") ?? "").trim();
  const primaryLanguage = String(form.get("primary_language") ?? "en-IN").trim() || "en-IN";
  const voiceConfig = parseVoiceConfig(form.get("voice_config_json"));
  const modeRaw = String(form.get("language_mode") ?? voiceConfig.language_mode ?? "STRICT")
    .trim()
    .toUpperCase();
  const languageMode: "STRICT" | "AUTO" = modeRaw === "AUTO" ? "AUTO" : "STRICT";
  const payload = {
    name: String(form.get("name") ?? "").trim(),
    role: String(form.get("role") ?? "OUTBOUND_SALES").trim(),
    vertical: String(form.get("vertical") ?? "GENERAL").trim(),
    persona_name: String(form.get("persona_name") ?? "Sunny").trim(),
    primary_language: primaryLanguage,
    supported_languages: languageMode === "STRICT" ? [primaryLanguage] : ["en-IN", "hi-IN", "te-IN"],
    voice_config: {
      ...voiceConfig,
      language_mode: languageMode,
      asr_language: languageMode === "STRICT" ? primaryLanguage : "auto",
    },
    system_instructions: String(form.get("system_instructions") ?? "").trim(),
    tools_enabled: ["capture_lead_details", "book_appointment", "schedule_callback"],
  };
  let ok = false;
  let errMsg = "Could not save agent.";
  try {
    if (agentId) {
      await updateAgent(agentId, payload);
    } else {
      await createAgent(payload);
    }
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/portal/agents?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal/agents");
  redirect(`/portal/agents?saved=${agentId ? "updated" : "created"}`);
}

async function toggleAgentAction(form: FormData) {
  "use server";
  const agentId = String(form.get("agent_id") ?? "").trim();
  const nextActive = form.get("next_active") === "true";
  if (agentId) {
    await updateAgent(agentId, { is_active: nextActive });
  }
  revalidatePath("/portal/agents");
}

async function deleteAgentAction(form: FormData) {
  "use server";
  const agentId = String(form.get("agent_id") ?? "").trim();
  let ok = false;
  let errMsg = "Could not delete agent.";
  try {
    if (agentId) {
      await deleteAgent(agentId);
      ok = true;
    }
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/portal/agents?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal/agents");
  redirect("/portal/agents?saved=deleted");
}

export default async function AgentsPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; saved?: string }>;
}) {
  const { error, saved } = await searchParams;
  const [loaded, meRes, catalogRes] = await Promise.all([
    tryLoad(() => listAgents()),
    tryLoad(() => getMe()),
    tryLoad(() => getVoiceCatalog()),
  ]);
  const agents = loaded.data ?? [];
  const me = meRes.data;
  const catalog = catalogRes.data ?? FALLBACK_CATALOG;

  return (
    <>
      <PageHeader
        title="Step 2: AI Agent Team & Voices"
        subtitle="Create agents, choose each agent's Male or Female Sarvam voice, listen to a sample line right here, and manage or delete agents."
      >
        {agents.length > 0 ? (
          <Link className="btn btn-primary" href="/portal/playground">
            Next: Step 3 — Test in Playground →
          </Link>
        ) : null}
      </PageHeader>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {saved === "created" ? (
        <p className="notice">Agent created and published live! Proceed to Step 3 to assign calling tasks.</p>
      ) : null}
      {saved === "updated" ? <p className="notice">Agent and voice configuration updated.</p> : null}
      {saved === "deleted" ? <p className="notice">Agent deleted.</p> : null}
      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}
      {meRes.error ? <ErrorNotice error={meRes.error} /> : null}

      <AgentStudio
        brandName={me?.spoken_brand_name ?? "our business"}
        plan={
          me?.plan ?? {
            slug: "pilot-payg",
            display_name: "Pilot Pay-As-You-Go",
            billing_mode: "PREPAID_WALLET",
            rate_per_minute_paise: 600,
            voice_profile: {},
          }
        }
        catalog={catalog}
        agents={agents}
        saveAgentAction={saveAgentAction}
        toggleAgentAction={toggleAgentAction}
        deleteAgentAction={deleteAgentAction}
      />

      {agents.length === 0 ? (
        <EmptyState
          title="No AI agents saved yet"
          detail="Pick a template, choose Male/Female Sarvam voices, listen to a preview line, and click Save & Publish Agent."
        />
      ) : null}
    </>
  );
}
