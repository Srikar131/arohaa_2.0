import Link from "next/link";
import { revalidatePath } from "next/cache";
import { notFound, redirect } from "next/navigation";

import { AgentToolsEditor } from "@/components/agent-tools-editor";
import { AgentVoiceEditor } from "@/components/agent-voice-editor";
import { CustomerPlayground } from "@/components/customer-playground";
import { KnowledgeStudio, type CatalogItemRow } from "@/components/knowledge-studio";
import { factFormInitial } from "@/lib/fact-form";
import { VoiceTextarea } from "@/components/mic-input";
import { PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import {
  createManualFactGraph,
  deleteAgent,
  extractEntityPrice,
  getAgent,
  getMe,
  getTelephonyOverview,
  getVoiceCatalog,
  listAgents,
  listFactGraphs,
  updateAgent,
} from "@/lib/customer-api";
import { humanizeStatus } from "@/lib/format";

export const dynamic = "force-dynamic";

const TABS = [
  { id: "overview", label: "Overview" },
  { id: "script", label: "Call Script" },
  { id: "knowledge", label: "Verified Knowledge" },
  { id: "voice", label: "Voice & Language" },
  { id: "tools", label: "Live Data Connectors" },
  { id: "test", label: "Test & Routing" },
] as const;

type TabId = (typeof TABS)[number]["id"];

async function toggleAgentAction(form: FormData) {
  "use server";
  const id = String(form.get("agent_id") ?? "").trim();
  const nextActive = form.get("next_active") === "true";
  const tab = String(form.get("tab") ?? "overview").trim();
  if (!id) {
    redirect("/portal/agents?error=Missing%20employee%20ID.");
  }
  let ok = false;
  let errMsg = "Could not update AI employee status.";
  try {
    await updateAgent(id, { is_active: nextActive });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/portal/agents/${encodeURIComponent(id)}?tab=${encodeURIComponent(tab)}&error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath(`/portal/agents/${id}`);
  revalidatePath("/portal/agents");
  redirect(`/portal/agents/${encodeURIComponent(id)}?tab=${encodeURIComponent(tab)}&saved=status`);
}

async function saveScriptAction(form: FormData) {
  "use server";
  const id = String(form.get("agent_id") ?? "").trim();
  const name = String(form.get("name") ?? "").trim();
  const personaName = String(form.get("persona_name") ?? "").trim();
  const role = String(form.get("role") ?? "SPEED_TO_LEAD").trim();
  const instructions = String(form.get("system_instructions") ?? "").trim();
  const discloseAi = form.get("disclose_ai_identity") === "on";
  const customGreeting = String(form.get("custom_greeting") ?? "").trim();
  const guardrailRaw = String(form.get("guardrail_mode") ?? "CONVERSATIONAL_GROUNDED").trim().toUpperCase();
  const guardrailMode =
    guardrailRaw === "STRICT_TEMPLATE" ? "STRICT_TEMPLATE" : "CONVERSATIONAL_GROUNDED";
  if (!id || !name || !personaName) {
    redirect(`/portal/agents/${encodeURIComponent(id)}?tab=script&error=Title%20and%20name%20are%20required.`);
  }
  const existing = await getAgent(id);
  const nextVoiceConfig: Record<string, unknown> = {
    ...(existing.voice_config ?? {}),
    disclose_ai_identity: discloseAi,
    custom_greeting: customGreeting || null,
    guardrail_mode: guardrailMode,
  };
  await updateAgent(id, {
    name,
    persona_name: personaName,
    role,
    system_instructions: instructions,
    voice_config: nextVoiceConfig,
  });
  revalidatePath(`/portal/agents/${id}`);
  redirect(`/portal/agents/${encodeURIComponent(id)}?tab=script&saved=script`);
}

async function saveVoiceAction(form: FormData) {
  "use server";
  const id = String(form.get("agent_id") ?? "").trim();
  const primaryLanguage = String(form.get("primary_language") ?? "en-IN").trim();
  const languageMode = String(form.get("language_mode") ?? "AUTO").trim();
  let voiceConfig: Record<string, unknown> = {};
  try {
    voiceConfig = JSON.parse(String(form.get("voice_config_json") ?? "{}")) as Record<string, unknown>;
  } catch {
    voiceConfig = {};
  }
  let parsedSupported: string[] = [primaryLanguage, "en-IN", "hi-IN", "te-IN"];
  try {
    const rawSup = JSON.parse(String(form.get("supported_languages_json") ?? "[]")) as unknown;
    if (Array.isArray(rawSup) && rawSup.length > 0) {
      parsedSupported = rawSup.map((s) => String(s));
    }
  } catch {
    parsedSupported = [primaryLanguage, "en-IN", "hi-IN", "te-IN"];
  }
  const supported =
    languageMode === "STRICT" ? [primaryLanguage] : Array.from(new Set([primaryLanguage, ...parsedSupported]));
  await updateAgent(id, {
    primary_language: primaryLanguage,
    supported_languages: supported,
    voice_config: voiceConfig,
  });
  revalidatePath(`/portal/agents/${id}`);
  redirect(`/portal/agents/${encodeURIComponent(id)}?tab=voice&saved=voice`);
}

async function saveToolsAction(form: FormData) {
  "use server";
  const id = String(form.get("agent_id") ?? "").trim();
  let liveTools: unknown[] = [];
  let parseOk = false;
  try {
    const parsed = JSON.parse(String(form.get("live_tools_json") ?? "[]")) as unknown;
    if (Array.isArray(parsed)) {
      liveTools = parsed;
      parseOk = true;
    }
  } catch {
    parseOk = false;
  }
  if (!parseOk) {
    redirect(`/portal/agents/${encodeURIComponent(id)}?tab=tools&error=${encodeURIComponent("Invalid live connector data.")}`);
  }
  let ok = false;
  let errMsg = "Could not save live connectors.";
  try {
    const existing = await getAgent(id);
    const currentTrigger = existing.trigger_config ?? {};
    const toolNames = liveTools
      .map((t) => (t && typeof t === "object" && "name" in t ? String((t as { name?: unknown }).name ?? "") : ""))
      .filter(Boolean);
    await updateAgent(id, {
      trigger_config: { ...currentTrigger, live_tools: liveTools },
      tools_enabled: Array.from(
        new Set(["capture_lead_details", "book_appointment", "schedule_callback", ...toolNames]),
      ),
    });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/portal/agents/${encodeURIComponent(id)}?tab=tools&error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath(`/portal/agents/${id}`);
  redirect(`/portal/agents/${encodeURIComponent(id)}?tab=tools&saved=tools`);
}

function parseItemsText(raw: string): Array<Record<string, unknown>> {
  const items: Array<Record<string, unknown>> = [];
  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    const parts = trimmed.split("|").map((p) => p.trim());
    const name = parts[0];
    if (!name) continue;
    const priceRaw = (parts[1] ?? "0").trim();
    const rangeMatch = priceRaw.match(/^(\d+)\s*-\s*(\d+)$/);
    const durationMins = parts[2] ? Number(parts[2].replace(/[^0-9]/g, "")) || undefined : undefined;
    const synonyms = parts[3]
      ? parts[3]
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean)
      : [name.toLowerCase()];
    if (rangeMatch) {
      items.push({
        name,
        min_price_inr: Number(rangeMatch[1]),
        max_price_inr: Number(rangeMatch[2]),
        duration_mins: durationMins,
        synonyms,
      });
    } else {
      const priceInr = Number(priceRaw.replace(/[^0-9]/g, "")) || 0;
      items.push({ name, price_inr: priceInr, duration_mins: durationMins, synonyms });
    }
  }
  return items;
}

function parsePoliciesText(raw: string): Array<Record<string, unknown>> {
  const out: Array<Record<string, unknown>> = [];
  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    const parts = trimmed.split("|").map((p) => p.trim());
    const key = parts[0];
    if (!key) continue;
    const rawVal = (parts[1] ?? "yes").toLowerCase();
    const value =
      rawVal === "escalate" || rawVal === "unsure"
        ? "UNSPECIFIED_ESCALATE"
        : rawVal === "yes" || rawVal === "true" || rawVal === "1";
    out.push({ key, label: key.replaceAll("_", " "), value, sentence_en: parts[2] || "" });
  }
  return out;
}

async function saveKnowledgeFromAgentAction(form: FormData) {
  "use server";
  const agentId = String(form.get("agent_id") ?? "").trim();
  const openTime = String(form.get("open_time") ?? "09:30").trim();
  const closeTime = String(form.get("close_time") ?? "20:00").trim();
  const sundayOpen = form.get("sunday_open") === "yes";
  const dayWin = [{ open: openTime, close: closeTime }];
  await createManualFactGraph({
    brand_name: String(form.get("brand_name") ?? "").trim() || undefined,
    persona_name: String(form.get("persona_name") ?? "Sri").trim(),
    primary_language: String(form.get("primary_language") ?? "en-IN"),
    business_phone: String(form.get("business_phone") ?? "").trim() || undefined,
    address: {
      line1: String(form.get("address_line1") ?? "").trim(),
      city: String(form.get("address_city") ?? "").trim(),
      state: String(form.get("address_state") ?? "").trim(),
      pincode: String(form.get("address_pincode") ?? "").trim(),
    },
    schedule: {
      mon: dayWin,
      tue: dayWin,
      wed: dayWin,
      thu: dayWin,
      fri: dayWin,
      sat: dayWin,
      sun: sundayOpen ? dayWin : [],
    },
    items: parseItemsText(String(form.get("items_text") ?? "")),
    policies: parsePoliciesText(String(form.get("policies_text") ?? "")),
    bargaining_policy: String(form.get("bargaining_policy") ?? "ZERO_DISCOUNT"),
    max_discount_pct: Number(form.get("max_discount_pct") ?? 0) || 0,
    callback_sla_minutes: Number(form.get("callback_sla_minutes") ?? 30) || 30,
    about_lines: String(form.get("about_text") ?? "")
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean),
    activate: true,
  });
  revalidatePath(`/portal/agents/${agentId}`);
  revalidatePath("/portal/knowledge");
  redirect(`/portal/agents/${encodeURIComponent(agentId)}?tab=knowledge&saved=knowledge`);
}

async function deleteAgentAction(form: FormData) {
  "use server";
  const id = String(form.get("agent_id") ?? "").trim();
  if (!id) {
    redirect("/portal/agents?error=Missing%20employee%20ID.");
  }
  let ok = false;
  let errMsg = "Could not delete AI employee.";
  try {
    await deleteAgent(id);
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/portal/agents/${encodeURIComponent(id)}?tab=overview&error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal/agents");
  redirect("/portal/agents?saved=deleted");
}

export default async function AgentWorkspacePage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ tab?: string; hired?: string; saved?: string; error?: string }>;
}) {
  const { id } = await params;
  const { tab: rawTab, hired, saved, error } = await searchParams;
  const tab: TabId = TABS.some((t) => t.id === rawTab) ? (rawTab as TabId) : "overview";

  const [agentRes, meRes, catalogRes, graphsRes, telephonyRes, agentsRes] = await Promise.all([
    tryLoad(() => getAgent(id)),
    tryLoad(() => getMe()),
    tryLoad(() => getVoiceCatalog()),
    tryLoad(() => listFactGraphs()),
    tryLoad(() => getTelephonyOverview()),
    tryLoad(() => listAgents()),
  ]);

  if (!agentRes.data) {
    notFound();
  }

  const agent = agentRes.data;
  const me = meRes.data;
  const catalog = catalogRes.data;
  const activeGraph = (graphsRes.data ?? []).find((g) => g.status === "ACTIVE") ?? (graphsRes.data ?? [])[0];
  const assignedNumbers = (telephonyRes.data?.assigned_numbers ?? []).filter(
    (n) => n.assigned_agent_id === agent.agent_id,
  );
  const hasRouting =
    assignedNumbers.length > 0 ||
    telephonyRes.data?.forwarding?.forwarding_agent_id === agent.agent_id ||
    agent.role === "SPEED_TO_LEAD";

  const initialItems: CatalogItemRow[] = activeGraph
    ? Object.entries(activeGraph.entity_price_map ?? {}).map(([key, val]) => {
        const extracted = extractEntityPrice(val);
        return {
          name: key.replaceAll("_", " "),
          priceInr: extracted.priceInr || "0",
          durationMins: extracted.durationMins,
          synonyms: key.replaceAll("_", ", "),
        };
      })
    : [];

  return (
    <>
      <PageHeader
        title={`${agent.persona_name} — ${agent.name}`}
        subtitle={`${humanizeStatus(agent.role)} · ${agent.primary_language} · ${agent.voice_config?.voices?.[agent.primary_language] ?? "Plan voice"}`}
      >
        <div className="row" style={{ gap: 8 }}>
          <StatusPill status={agent.is_active ? "ACTIVE" : "PAUSED"} />
          <form action={toggleAgentAction}>
            <input type="hidden" name="agent_id" value={agent.agent_id} />
            <input type="hidden" name="tab" value={tab} />
            <input type="hidden" name="next_active" value={agent.is_active ? "false" : "true"} />
            <button className="btn" type="submit">
              {agent.is_active ? "Pause Employee" : "Activate Employee"}
            </button>
          </form>
          <Link className="btn btn-primary" href={`/portal/agents/${agent.agent_id}?tab=test`}>
            Test Call
          </Link>
        </div>
      </PageHeader>

      {hired ? (
        <p className="notice" data-tone="ok">
          <strong>{agent.persona_name}</strong> is ready! Try calling your own phone or rehearsing in the browser
          below.
        </p>
      ) : null}
      {saved ? (
        <p className="notice" data-tone="ok">
          Changes saved and applied to {agent.persona_name}.
        </p>
      ) : null}
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}

      <nav className="tabs" aria-label="Employee workspace sections">
        {TABS.map((t) => (
          <Link
            key={t.id}
            href={`/portal/agents/${agent.agent_id}?tab=${t.id}`}
            className="tab-link"
            aria-current={tab === t.id ? "page" : undefined}
          >
            {t.label}
          </Link>
        ))}
      </nav>

      {tab === "overview" ? (
        <div style={{ display: "grid", gap: 16 }}>
          <section className="card" style={{ marginBottom: 0, display: "grid", gap: 10 }}>
            <strong style={{ fontSize: 15 }}>Readiness Checklist</strong>
            <div className="checklist-row">
              <div>
                <strong>1. Verified Business Knowledge</strong>
                <div className="muted" style={{ fontSize: 13 }}>
                  {me?.active_fact_version
                    ? "Your services, prices, and hours are active."
                    : "Add your services and prices so your employee never guesses."}
                </div>
              </div>
              <Link className="btn" href={`/portal/agents/${agent.agent_id}?tab=knowledge`}>
                {me?.active_fact_version ? "Edit Knowledge" : "Add Knowledge"}
              </Link>
            </div>
            <div className="checklist-row">
              <div>
                <strong>2. Rehearse &amp; Test Call</strong>
                <div className="muted" style={{ fontSize: 13 }}>
                  Test in your browser or ring your own mobile to hear {agent.persona_name} speak.
                </div>
              </div>
              <Link className="btn btn-primary" href={`/portal/agents/${agent.agent_id}?tab=test`}>
                Open Test Studio
              </Link>
            </div>
            <div className="checklist-row">
              <div>
                <strong>3. Connect Phone Number or Lead Source</strong>
                <div className="muted" style={{ fontSize: 13 }}>
                  {hasRouting
                    ? "Ready to handle calls or leads."
                    : "Attach a phone number or forward your business phone."}
                </div>
              </div>
              <Link className="btn" href="/portal/numbers">
                Manage Numbers
              </Link>
            </div>
          </section>

          <section className="card" style={{ marginBottom: 0 }}>
            <strong style={{ fontSize: 15 }}>Current Instructions</strong>
            <p className="muted" style={{ margin: "8px 0 12px", fontSize: 14 }}>
              {agent.system_instructions || "Default verified business assistant instructions."}
            </p>
            <Link className="btn" href={`/portal/agents/${agent.agent_id}?tab=script`}>
              Edit Call Script →
            </Link>
          </section>
        </div>
      ) : null}

      {tab === "script" ? (
        <form action={saveScriptAction} className="card" style={{ display: "grid", gap: 14 }}>
          <input type="hidden" name="agent_id" value={agent.agent_id} />
          <div className="form-grid">
            <label className="field">
              <span>Job Title</span>
              <input name="name" defaultValue={agent.name} required />
            </label>
            <label className="field">
              <span>Spoken Persona Name</span>
              <input name="persona_name" defaultValue={agent.persona_name} required />
            </label>
            <label className="field">
              <span>Job Mode</span>
              <select name="role" defaultValue={agent.role}>
                <option value="SPEED_TO_LEAD">Instant Lead Caller</option>
                <option value="INBOUND_RECEPTIONIST">24/7 Inbound Receptionist</option>
                <option value="OUTBOUND_SALES">Bulk Campaign Caller</option>
                <option value="FOLLOW_UP">Follow-Up Specialist</option>
                <option value="APPOINTMENT_REMINDER">Appointment Reminder</option>
                <option value="FEEDBACK_RECOVERY">Feedback &amp; Recovery</option>
              </select>
            </label>
            <label className="field">
              <span>Conversation Mode</span>
              <select
                name="guardrail_mode"
                defaultValue={agent.voice_config?.guardrail_mode ?? "CONVERSATIONAL_GROUNDED"}
              >
                <option value="CONVERSATIONAL_GROUNDED">
                  Natural Persuasive Sales &amp; Support (Fact-Guarded)
                </option>
                <option value="STRICT_TEMPLATE">Strict Fixed Templates Only (Regulated)</option>
              </select>
            </label>
          </div>
          <label className="field">
            <span>Custom Opening Greeting (Optional — supports {"{brand}"} and {"{persona}"})</span>
            <input
              name="custom_greeting"
              defaultValue={agent.voice_config?.custom_greeting ?? ""}
              placeholder={`Leave blank for natural role-aware greeting as ${agent.persona_name} from ${me?.spoken_brand_name ?? "your business"}`}
            />
          </label>
          <label className="row" style={{ gap: 8, fontSize: 13 }}>
            <input
              type="checkbox"
              name="disclose_ai_identity"
              defaultChecked={agent.voice_config?.disclose_ai_identity !== false}
            />
            <span>
              Disclose AI identity in the opening greeting (uncheck for a natural human-style business intro)
            </span>
          </label>
          <VoiceTextarea
            label={`Conversation Guide & Call Script (${agent.primary_language})`}
            name="system_instructions"
            rows={6}
            defaultValue={agent.system_instructions}
            defaultLang={
              agent.primary_language === "te-IN" || agent.primary_language === "hi-IN"
                ? agent.primary_language
                : "en-IN"
            }
          />
          <div>
            <button className="btn btn-primary" type="submit">
              Save &amp; Apply to Live Calls
            </button>
          </div>
        </form>
      ) : null}

      {tab === "knowledge" ? (
        <KnowledgeStudio
          brandName={me?.spoken_brand_name ?? ""}
          ownerMobile={me?.owner_mobile_e164 ?? ""}
          hasActiveFacts={me?.active_fact_version !== null}
          initialItems={initialItems}
          initial={factFormInitial(activeGraph)}
          saveManualFactsAction={async (formData: FormData) => {
            "use server";
            formData.set("agent_id", id);
            await saveKnowledgeFromAgentAction(formData);
          }}
        />
      ) : null}

      {tab === "voice" && catalog ? (
        <AgentVoiceEditor
          brandName={me?.spoken_brand_name ?? "Your Business"}
          agent={agent}
          catalog={catalog}
          saveAction={saveVoiceAction}
        />
      ) : null}

      {tab === "tools" ? (
        <AgentToolsEditor
          agentId={agent.agent_id}
          initialTools={Array.isArray(agent.trigger_config?.live_tools) ? agent.trigger_config.live_tools : []}
          saveAction={saveToolsAction}
        />
      ) : null}

      {tab === "test" ? (
        <div style={{ display: "grid", gap: 16 }}>
          <CustomerPlayground
            brandName={me?.spoken_brand_name ?? "Your Business"}
            hasFacts={me?.active_fact_version !== null}
            agents={agentsRes.data ?? [agent]}
            initialAgentId={agent.agent_id}
            ownerMobile={me?.owner_mobile_e164}
          />
          <section className="card" style={{ marginBottom: 0 }}>
            <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
              <div>
                <strong style={{ fontSize: 14 }}>Danger Zone</strong>
                <div className="muted" style={{ fontSize: 12 }}>
                  Remove this AI employee if it is no longer needed.
                </div>
              </div>
              <form action={deleteAgentAction}>
                <input type="hidden" name="agent_id" value={agent.agent_id} />
                <button className="btn" type="submit">
                  Delete Employee
                </button>
              </form>
            </div>
          </section>
        </div>
      ) : null}
    </>
  );
}
