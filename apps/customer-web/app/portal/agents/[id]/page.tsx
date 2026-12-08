import {
  BookOpenText,
  ChatText,
  CheckCircle,
  Circle,
  Gauge,
  Lightning,
  PhoneIncoming,
  PhoneOutgoing,
  Play,
  PlugsConnected,
  SimCard,
  SpeakerHigh,
} from "@phosphor-icons/react/dist/ssr";
// Types only: the ssr entry does not re-export them, and a type import adds no client code.
import type { IconProps } from "@phosphor-icons/react";
import Link from "next/link";
import { revalidatePath } from "next/cache";
import type { ComponentType, ReactNode } from "react";
import { notFound, redirect } from "next/navigation";

import { AgentToolsEditor } from "@/components/agent-tools-editor";
import { AgentVoiceEditor } from "@/components/agent-voice-editor";
import { CustomerPlayground } from "@/components/customer-playground";
import {
  KnowledgeStudio,
  type CatalogItemRow,
} from "@/components/knowledge-studio";
import { factFormInitial } from "@/lib/fact-form";
import { VoiceTextarea } from "@/components/mic-input";
import {
  Avatar,
  EmptyState,
  Panel,
  StatusPill,
  tryLoad,
} from "@/components/portal-ui";
import {
  createManualFactGraph,
  deleteAgent,
  extractEntityPrice,
  getAgent,
  getMe,
  getTelephonyOverview,
  getVoiceCatalog,
  listAgents,
  listCalls,
  listFactGraphs,
  updateAgent,
} from "@/lib/customer-api";
import {
  formatDuration,
  formatPhone,
  formatRelativeIST,
  languageName,
} from "@/lib/format";

export const dynamic = "force-dynamic";

const TABS: ReadonlyArray<{
  id: string;
  label: string;
  icon: ComponentType<IconProps>;
}> = [
  { id: "overview", label: "Overview", icon: Gauge },
  { id: "script", label: "Call script", icon: ChatText },
  { id: "knowledge", label: "Knowledge", icon: BookOpenText },
  { id: "voice", label: "Voice and language", icon: SpeakerHigh },
  { id: "tools", label: "Live data", icon: PlugsConnected },
  { id: "test", label: "Test and routing", icon: Play },
];

const ROLE_LABELS: Record<string, string> = {
  SPEED_TO_LEAD: "Instant lead caller",
  INBOUND_RECEPTIONIST: "24/7 receptionist",
  OUTBOUND_SALES: "Campaign caller",
  FOLLOW_UP: "Follow-up specialist",
  APPOINTMENT_REMINDER: "Appointment reminders",
  FEEDBACK_RECOVERY: "Feedback and recovery",
};

type TabId = "overview" | "script" | "knowledge" | "voice" | "tools" | "test";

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
    redirect(
      `/portal/agents/${encodeURIComponent(id)}?tab=${encodeURIComponent(tab)}&error=${encodeURIComponent(errMsg)}`,
    );
  }
  revalidatePath(`/portal/agents/${id}`);
  revalidatePath("/portal/agents");
  redirect(
    `/portal/agents/${encodeURIComponent(id)}?tab=${encodeURIComponent(tab)}&saved=status`,
  );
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
  const guardrailRaw = String(
    form.get("guardrail_mode") ?? "CONVERSATIONAL_GROUNDED",
  )
    .trim()
    .toUpperCase();
  const guardrailMode =
    guardrailRaw === "STRICT_TEMPLATE"
      ? "STRICT_TEMPLATE"
      : "CONVERSATIONAL_GROUNDED";
  if (!id || !name || !personaName) {
    redirect(
      `/portal/agents/${encodeURIComponent(id)}?tab=script&error=Title%20and%20name%20are%20required.`,
    );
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
  const primaryLanguage = String(
    form.get("primary_language") ?? "en-IN",
  ).trim();
  const languageMode = String(form.get("language_mode") ?? "AUTO").trim();
  let voiceConfig: Record<string, unknown> = {};
  try {
    voiceConfig = JSON.parse(
      String(form.get("voice_config_json") ?? "{}"),
    ) as Record<string, unknown>;
  } catch {
    voiceConfig = {};
  }
  let parsedSupported: string[] = [primaryLanguage, "en-IN", "hi-IN", "te-IN"];
  try {
    const rawSup = JSON.parse(
      String(form.get("supported_languages_json") ?? "[]"),
    ) as unknown;
    if (Array.isArray(rawSup) && rawSup.length > 0) {
      parsedSupported = rawSup.map((s) => String(s));
    }
  } catch {
    parsedSupported = [primaryLanguage, "en-IN", "hi-IN", "te-IN"];
  }
  const supported =
    languageMode === "STRICT"
      ? [primaryLanguage]
      : Array.from(new Set([primaryLanguage, ...parsedSupported]));
  let errMsg: string | null = null;
  try {
    await updateAgent(id, {
      primary_language: primaryLanguage,
      supported_languages: supported,
      voice_config: voiceConfig,
    });
  } catch (err) {
    errMsg = err instanceof Error ? err.message : "The voice could not be saved.";
  }
  if (errMsg) {
    redirect(
      `/portal/agents/${encodeURIComponent(id)}?tab=voice&error=${encodeURIComponent(errMsg)}`,
    );
  }
  revalidatePath(`/portal/agents/${id}`);
  redirect(`/portal/agents/${encodeURIComponent(id)}?tab=voice&saved=voice`);
}

async function saveToolsAction(form: FormData) {
  "use server";
  const id = String(form.get("agent_id") ?? "").trim();
  let liveTools: unknown[] = [];
  let parseOk = false;
  try {
    const parsed = JSON.parse(
      String(form.get("live_tools_json") ?? "[]"),
    ) as unknown;
    if (Array.isArray(parsed)) {
      liveTools = parsed;
      parseOk = true;
    }
  } catch {
    parseOk = false;
  }
  if (!parseOk) {
    redirect(
      `/portal/agents/${encodeURIComponent(id)}?tab=tools&error=${encodeURIComponent("The lookups could not be read. Reload the page and try again.")}`,
    );
  }
  let ok = false;
  let errMsg = "The lookups could not be saved. Try again.";
  try {
    const existing = await getAgent(id);
    const currentTrigger = existing.trigger_config ?? {};
    const toolNames = liveTools
      .map((t) =>
        t && typeof t === "object" && "name" in t
          ? String((t as { name?: unknown }).name ?? "")
          : "",
      )
      .filter(Boolean);
    // Keep every skill already turned on (transfers, do-not-call, WhatsApp) and drop only the old lookup names,
    // the same way the Control Room saves this employee.
    const priorLookupNames = new Set(
      (currentTrigger.live_tools ?? [])
        .map((t) => String(t?.name ?? "").trim())
        .filter(Boolean),
    );
    const retainedTools = (existing.tools_enabled ?? []).filter(
      (name) => !priorLookupNames.has(name),
    );
    await updateAgent(id, {
      trigger_config: { ...currentTrigger, live_tools: liveTools },
      tools_enabled: Array.from(
        new Set([
          ...retainedTools,
          "capture_lead_details",
          "book_appointment",
          "schedule_callback",
          ...toolNames,
        ]),
      ),
    });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(
      `/portal/agents/${encodeURIComponent(id)}?tab=tools&error=${encodeURIComponent(errMsg)}`,
    );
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
    const durationMins = parts[2]
      ? Number(parts[2].replace(/[^0-9]/g, "")) || undefined
      : undefined;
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
      items.push({
        name,
        price_inr: priceInr,
        duration_mins: durationMins,
        synonyms,
      });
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
    out.push({
      key,
      label: key.replaceAll("_", " "),
      value,
      sentence_en: parts[2] || "",
    });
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
    business_phone:
      String(form.get("business_phone") ?? "").trim() || undefined,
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
  redirect(
    `/portal/agents/${encodeURIComponent(agentId)}?tab=knowledge&saved=knowledge`,
  );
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
    redirect(
      `/portal/agents/${encodeURIComponent(id)}?tab=overview&error=${encodeURIComponent(errMsg)}`,
    );
  }
  revalidatePath("/portal/agents");
  redirect("/portal/agents?saved=deleted");
}

/** Voice ids look like "kavitha_te_conversation"; people only need the name. */
function voiceLabel(voiceId: string): string {
  const first = voiceId.split(/[_-]/)[0] ?? voiceId;
  return first.charAt(0).toUpperCase() + first.slice(1);
}

function CheckRow({
  done,
  title,
  detail,
  action,
}: {
  done: boolean;
  title: string;
  detail: string;
  action: ReactNode;
}) {
  return (
    <div className="list-row">
      <span className="glyph" data-tone={done ? "ok" : undefined} aria-hidden>
        {done ? <CheckCircle size={16} weight="fill" /> : <Circle size={16} />}
      </span>
      <span className="list-row-main">
        <span className="list-row-title">{title}</span>
        <span className="list-row-sub" style={{ whiteSpace: "normal" }}>
          {detail}
        </span>
      </span>
      {action}
    </div>
  );
}

export default async function AgentWorkspacePage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{
    tab?: string;
    hired?: string;
    saved?: string;
    error?: string;
  }>;
}) {
  const { id } = await params;
  const { tab: rawTab, hired, saved, error } = await searchParams;
  const tab: TabId = TABS.some((t) => t.id === rawTab)
    ? (rawTab as TabId)
    : "overview";

  const [
    agentRes,
    meRes,
    catalogRes,
    graphsRes,
    telephonyRes,
    agentsRes,
    callsRes,
  ] = await Promise.all([
    tryLoad(() => getAgent(id)),
    tryLoad(() => getMe()),
    tryLoad(() => getVoiceCatalog(id)),
    tryLoad(() => listFactGraphs()),
    tryLoad(() => getTelephonyOverview()),
    tryLoad(() => listAgents()),
    tab === "overview"
      ? tryLoad(() => listCalls(undefined, 50))
      : Promise.resolve({ data: null, error: null }),
  ]);

  if (!agentRes.data) {
    notFound();
  }

  const agent = agentRes.data;
  const me = meRes.data;
  const catalog = catalogRes.data;
  const activeGraph =
    (graphsRes.data ?? []).find((g) => g.status === "ACTIVE") ??
    (graphsRes.data ?? [])[0];
  const assignedNumbers = (telephonyRes.data?.assigned_numbers ?? []).filter(
    (n) => n.assigned_agent_id === agent.agent_id,
  );
  const forwardsHere =
    telephonyRes.data?.forwarding?.forwarding_agent_id === agent.agent_id;
  const isInstant = agent.role === "SPEED_TO_LEAD";
  const hasRouting = assignedNumbers.length > 0 || forwardsHere || isInstant;
  const liveTools = Array.isArray(agent.trigger_config?.live_tools)
    ? agent.trigger_config.live_tools
    : [];
  const myCalls = (callsRes.data ?? []).filter(
    (c) => c.agent_id === agent.agent_id,
  );
  const serviceCount = activeGraph
    ? Object.keys(activeGraph.entity_price_map ?? {}).length
    : 0;
  const switchesLanguage = (agent.supported_languages ?? []).length > 1;
  const savedVoiceId = agent.voice_config?.voices?.[agent.primary_language];
  const voiceName =
    catalog?.current?.name ??
    agent.voice_config?.voice_name ??
    (savedVoiceId ? voiceLabel(savedVoiceId) : undefined);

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

  const routingText = assignedNumbers.length
    ? `Answers ${assignedNumbers.map((n) => formatPhone(n.e164_number)).join(", ")}`
    : forwardsHere
      ? "Answers calls forwarded from your mobile"
      : isInstant
        ? "Calls new leads from your forms and API"
        : "Not on a number yet";

  return (
    <>
      <header className="page-head" style={{ alignItems: "center" }}>
        <div
          className="cluster"
          style={{ gap: 16, flexWrap: "nowrap", minWidth: 0 }}
        >
          <Avatar
            name={agent.persona_name}
            paused={!agent.is_active}
            size="lg"
          />
          <div style={{ minWidth: 0 }}>
            <div className="cluster" style={{ gap: 10 }}>
              <h1 style={{ margin: 0 }}>{agent.persona_name}</h1>
              {agent.is_active ? (
                <span className="live">Live</span>
              ) : (
                <span className="live" data-off="true">
                  Paused
                </span>
              )}
            </div>
            <p style={{ marginTop: 4 }}>{agent.name}</p>
            <p className="faint" style={{ fontSize: 13, marginTop: 2 }}>
              {ROLE_LABELS[agent.role] ?? agent.role} ·{" "}
              {languageName(agent.primary_language)}
              {switchesLanguage ? ", switches language" : " only"}
              {voiceName ? ` · ${voiceName} voice` : ""} ·{" "}
              {routingText}
            </p>
          </div>
        </div>
        <div className="page-actions">
          <form action={toggleAgentAction}>
            <input type="hidden" name="agent_id" value={agent.agent_id} />
            <input type="hidden" name="tab" value={tab} />
            <input
              type="hidden"
              name="next_active"
              value={agent.is_active ? "false" : "true"}
            />
            <button className="btn" type="submit">
              {agent.is_active ? "Pause" : "Go live"}
            </button>
          </form>
          <Link
            className="btn btn-primary"
            href={`/portal/agents/${agent.agent_id}?tab=test`}
          >
            <Play size={15} weight="fill" aria-hidden />
            Test call
          </Link>
        </div>
      </header>

      {hired ? (
        <p className="notice" data-tone="ok">
          <CheckCircle size={18} weight="fill" aria-hidden />
          <span>
            <strong>{agent.persona_name}</strong> is hired. Talk to{" "}
            {agent.persona_name} in your browser below, or let{" "}
            {agent.persona_name} ring your own phone.
          </span>
        </p>
      ) : null}
      {saved ? (
        <p className="notice" data-tone="ok">
          <CheckCircle size={18} weight="fill" aria-hidden />
          <span>
            Saved. {agent.persona_name} uses the change from the next call.
          </span>
        </p>
      ) : null}
      {error ? (
        <p className="notice" role="alert">
          <span>{error}</span>
        </p>
      ) : null}

      <nav className="tabs" aria-label={`${agent.persona_name} sections`}>
        {TABS.map((t) => {
          const TabIcon = t.icon;
          return (
            <Link
              key={t.id}
              href={`/portal/agents/${agent.agent_id}?tab=${t.id}`}
              className="tab-link"
              aria-current={tab === t.id ? "page" : undefined}
            >
              <TabIcon
                size={16}
                weight={tab === t.id ? "fill" : "regular"}
                aria-hidden
              />
              {t.label}
              {t.id === "tools" && liveTools.length > 0 ? (
                <span className="nav-count">{liveTools.length}</span>
              ) : null}
            </Link>
          );
        })}
      </nav>

      {tab === "overview" ? (
        <div className="grid-main-aside">
          <div className="stack">
            <Panel
              title="Ready to take real calls?"
              sub="Three things decide whether customers can reach this employee."
              flush
            >
              <div className="list">
                <CheckRow
                  done={me?.active_fact_version != null}
                  title="Knows your business"
                  detail={
                    me?.active_fact_version != null
                      ? `Speaking from knowledge version ${me.active_fact_version}, with ${serviceCount} priced ${serviceCount === 1 ? "service" : "services"}.`
                      : "Add services and prices so it never has to guess."
                  }
                  action={
                    <Link
                      className="btn btn-sm"
                      href={`/portal/agents/${agent.agent_id}?tab=knowledge`}
                    >
                      {me?.active_fact_version != null
                        ? "Review"
                        : "Add knowledge"}
                    </Link>
                  }
                />
                <CheckRow
                  done={myCalls.length > 0}
                  title="Tested on a call"
                  detail={
                    myCalls.length > 0
                      ? `${myCalls.length} recent ${myCalls.length === 1 ? "call" : "calls"} handled.`
                      : `Hear ${agent.persona_name} in your browser or on your own mobile first.`
                  }
                  action={
                    <Link
                      className="btn btn-sm"
                      href={`/portal/agents/${agent.agent_id}?tab=test`}
                    >
                      Test
                    </Link>
                  }
                />
                <CheckRow
                  done={hasRouting}
                  title="Reachable by customers"
                  detail={
                    hasRouting
                      ? `${routingText}.`
                      : "Give it a number, or forward your business phone to it."
                  }
                  action={
                    <Link className="btn btn-sm" href="/portal/numbers">
                      {hasRouting ? "Numbers" : "Connect"}
                    </Link>
                  }
                />
              </div>
            </Panel>

            <Panel
              title="Recent calls"
              actions={
                <Link className="btn btn-ghost btn-sm" href="/portal/calls">
                  All conversations
                </Link>
              }
              flush
            >
              {myCalls.length === 0 ? (
                <EmptyState
                  title={`No calls for ${agent.persona_name} yet`}
                  detail="Test calls and real calls both appear here with transcripts and recordings."
                />
              ) : (
                <div className="list">
                  {myCalls.slice(0, 6).map((c) => {
                    const inbound = c.direction?.toUpperCase().startsWith("IN");
                    return (
                      <Link
                        key={c.call_id}
                        className="list-row"
                        href={`/portal/calls/${c.call_id}`}
                      >
                        <span className="glyph" aria-hidden>
                          {inbound ? (
                            <PhoneIncoming size={16} />
                          ) : (
                            <PhoneOutgoing size={16} />
                          )}
                        </span>
                        <span className="list-row-main">
                          <span className="list-row-title">
                            {formatPhone(c.caller_e164)}
                          </span>
                          <span className="list-row-sub">
                            {formatDuration(c.duration_seconds)}
                            {c.detected_languages.length
                              ? ` · ${c.detected_languages.map((l) => languageName(l)).join(", ")}`
                              : ""}
                          </span>
                        </span>
                        <span className="list-row-meta">
                          <StatusPill status={c.call_status} />
                          <span>{formatRelativeIST(c.started_at)}</span>
                        </span>
                      </Link>
                    );
                  })}
                </div>
              )}
            </Panel>
          </div>

          <div className="stack">
            <Panel
              title="How it talks"
              actions={
                <Link
                  className="btn btn-sm"
                  href={`/portal/agents/${agent.agent_id}?tab=script`}
                >
                  Edit script
                </Link>
              }
            >
              <div className="stack-sm">
                <p style={{ fontSize: 13.5, lineHeight: 1.6 }}>
                  {agent.system_instructions ||
                    "Uses the standard verified-facts assistant script."}
                </p>
                <dl className="kv" style={{ marginTop: 8, fontSize: 13 }}>
                  <dt>Opening line</dt>
                  <dd>
                    {agent.voice_config?.custom_greeting ||
                      "Natural greeting for its role"}
                  </dd>
                  <dt>Style</dt>
                  <dd>
                    {agent.voice_config?.guardrail_mode === "STRICT_TEMPLATE"
                      ? "Fixed templates only"
                      : "Natural, fact-guarded"}
                  </dd>
                  <dt>Says it is AI</dt>
                  <dd>
                    {agent.voice_config?.disclose_ai_identity === false
                      ? "No"
                      : "Yes, in the greeting"}
                  </dd>
                </dl>
              </div>
            </Panel>

            <Panel title="Connected to" flush>
              <div className="list">
                <Link
                  className="list-row"
                  href={`/portal/agents/${agent.agent_id}?tab=knowledge`}
                >
                  <span className="glyph" aria-hidden>
                    <BookOpenText size={16} />
                  </span>
                  <span className="list-row-main">
                    <span className="list-row-title">Business knowledge</span>
                    <span className="list-row-sub">
                      {activeGraph
                        ? `Version ${activeGraph.version_number} · ${serviceCount} services`
                        : "Not added yet"}
                    </span>
                  </span>
                </Link>
                <Link className="list-row" href="/portal/numbers">
                  <span className="glyph" aria-hidden>
                    {isInstant && !assignedNumbers.length ? (
                      <Lightning size={16} />
                    ) : (
                      <SimCard size={16} />
                    )}
                  </span>
                  <span className="list-row-main">
                    <span className="list-row-title">Routing</span>
                    <span className="list-row-sub">{routingText}</span>
                  </span>
                </Link>
                <Link
                  className="list-row"
                  href={`/portal/agents/${agent.agent_id}?tab=tools`}
                >
                  <span className="glyph" aria-hidden>
                    <PlugsConnected size={16} />
                  </span>
                  <span className="list-row-main">
                    <span className="list-row-title">Live data</span>
                    <span className="list-row-sub">
                      {liveTools.length
                        ? `${liveTools.length} ${liveTools.length === 1 ? "lookup" : "lookups"} it can run during a call`
                        : "No live lookups yet"}
                    </span>
                  </span>
                </Link>
              </div>
            </Panel>
          </div>
        </div>
      ) : null}

      {tab === "script" ? (
        <form action={saveScriptAction} className="stack">
          <input type="hidden" name="agent_id" value={agent.agent_id} />
          <Panel
            title="Identity"
            sub="What callers hear and which job this employee does."
          >
            <div className="form-grid">
              <label className="field">
                <span>Job title</span>
                <input name="name" defaultValue={agent.name} required />
              </label>
              <label className="field">
                <span>Name callers hear</span>
                <input
                  name="persona_name"
                  defaultValue={agent.persona_name}
                  required
                />
              </label>
              <label className="field">
                <span>Job</span>
                <select name="role" defaultValue={agent.role}>
                  <option value="SPEED_TO_LEAD">Instant lead caller</option>
                  <option value="INBOUND_RECEPTIONIST">
                    24/7 receptionist
                  </option>
                  <option value="OUTBOUND_SALES">Campaign caller</option>
                  <option value="FOLLOW_UP">Follow-up specialist</option>
                  <option value="APPOINTMENT_REMINDER">
                    Appointment reminders
                  </option>
                  <option value="FEEDBACK_RECOVERY">
                    Feedback and recovery
                  </option>
                </select>
              </label>
              <label className="field">
                <span>Conversation style</span>
                <select
                  name="guardrail_mode"
                  defaultValue={
                    agent.voice_config?.guardrail_mode ??
                    "CONVERSATIONAL_GROUNDED"
                  }
                >
                  <option value="CONVERSATIONAL_GROUNDED">
                    Natural sales and support, fact-guarded
                  </option>
                  <option value="STRICT_TEMPLATE">
                    Fixed templates only, for regulated businesses
                  </option>
                </select>
              </label>
            </div>
          </Panel>

          <Panel title="Opening" sub="The first thing a caller hears.">
            <div className="stack">
              <label className="field">
                <span>Custom greeting</span>
                <input
                  name="custom_greeting"
                  defaultValue={agent.voice_config?.custom_greeting ?? ""}
                  placeholder={`Leave empty for a natural greeting as ${agent.persona_name} from ${me?.spoken_brand_name ?? "your business"}`}
                />
                <small>
                  Optional. Use {"{brand}"} and {"{persona}"} to insert your
                  business name and {agent.persona_name}.
                </small>
              </label>
              <label className="check">
                <input
                  type="checkbox"
                  name="disclose_ai_identity"
                  defaultChecked={
                    agent.voice_config?.disclose_ai_identity !== false
                  }
                />
                <span>
                  Say it is an AI assistant in the greeting
                  <span
                    className="muted"
                    style={{ display: "block", fontSize: 12.5 }}
                  >
                    Turn off for a plain business introduction.
                  </span>
                </span>
              </label>
            </div>
          </Panel>

          <Panel
            title="Conversation guide"
            sub="Plain instructions. Prices and facts always come from Business knowledge."
          >
            <VoiceTextarea
              label={`Script in ${languageName(agent.primary_language)}`}
              name="system_instructions"
              rows={7}
              defaultValue={agent.system_instructions}
              defaultLang={
                agent.primary_language === "te-IN" ||
                agent.primary_language === "hi-IN"
                  ? agent.primary_language
                  : "en-IN"
              }
            />
          </Panel>

          <div className="cluster">
            <button className="btn btn-primary" type="submit">
              Save script
            </button>
            <span className="muted" style={{ fontSize: 13 }}>
              Applies from the next call.
            </span>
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
          personaName={agent.persona_name}
          builtInTools={agent.tools_enabled ?? []}
          initialTools={liveTools}
          saveAction={saveToolsAction}
        />
      ) : null}

      {tab === "test" ? (
        <div className="stack-lg">
          <CustomerPlayground
            brandName={me?.spoken_brand_name ?? "Your Business"}
            hasFacts={me?.active_fact_version !== null}
            agents={agentsRes.data ?? [agent]}
            initialAgentId={agent.agent_id}
            ownerMobile={me?.owner_mobile_e164}
          />
          <details className="disclosure">
            <summary>
              <span>
                Remove {agent.persona_name}
                <span
                  className="muted"
                  style={{ display: "block", fontSize: 12.5, fontWeight: 400 }}
                >
                  For employees you no longer need. Past calls stay in your
                  records; campaigns using it lose their employee.
                </span>
              </span>
            </summary>
            <div className="disclosure-body">
              <form action={deleteAgentAction} className="cluster">
                <input type="hidden" name="agent_id" value={agent.agent_id} />
                <button className="btn btn-danger" type="submit">
                  Delete {agent.persona_name}
                </button>
                <span className="muted" style={{ fontSize: 13 }}>
                  {agent.persona_name} stops taking calls straight away.
                </span>
              </form>
            </div>
          </details>
        </div>
      ) : null}
    </>
  );
}
