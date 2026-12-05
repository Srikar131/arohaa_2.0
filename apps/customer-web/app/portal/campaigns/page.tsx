import {
  ArrowRight,
  CheckCircle,
  Clock,
  ListChecks,
  Megaphone,
  Pause,
  Phone,
  Play,
  Plus,
  UsersThree,
  WarningCircle,
  X,
} from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { BulkUploadForm } from "@/components/bulk-upload-form";
import {
  EmptyState,
  ErrorNotice,
  PageHeader,
  Panel,
  Stat,
  tryLoad,
} from "@/components/portal-ui";
import {
  bulkUploadCampaignLeads,
  type CampaignItem,
  createCampaign,
  getKnowledgeReadiness,
  getMe,
  listAgents,
  listCampaignLeads,
  listCampaigns,
  listNumbers,
  updateCampaignStatus,
} from "@/lib/customer-api";
import {
  type BadgeTone,
  formatDuration,
  formatPhone,
  humanizeStatus,
  languageName,
  leadStatus,
  outcomeLabel,
  outcomeTone,
  readinessLabel,
  relativeLower,
} from "@/lib/format";

export const dynamic = "force-dynamic";

const CATEGORY: Record<string, string> = {
  SERVICE: "Service follow-ups",
  PROMOTIONAL: "Offers and sales",
};

const ROUTE: Record<string, string> = {
  "1600": "1600 series",
  A2P_DECLARED_NUMBER: "Declared business number",
  "140": "140 series",
};

const CAMPAIGN_STATUS: Record<string, { label: string; tone: BadgeTone }> = {
  DRAFT: { label: "Not started", tone: "neutral" },
  RUNNING: { label: "Calling", tone: "ok" },
  PAUSED: { label: "Paused", tone: "warn" },
};

const NUMBER_TYPES: Record<string, string> = {
  DEDICATED_CITY_DID: "City landline",
  DEDICATED_MOBILE_VMN: "Mobile number",
};

function hoursLabel(window: string | undefined) {
  return window === "ANYTIME_24X7" ? "Any time" : "9 am to 9 pm IST";
}

function campaignStatus(status: string) {
  return (
    CAMPAIGN_STATUS[status] ?? {
      label: humanizeStatus(status),
      tone: "neutral" as BadgeTone,
    }
  );
}

function pct(part: number, whole: number) {
  return whole > 0 ? Math.round((part / whole) * 100) : 0;
}

/** Gateway messages are written for operators; say the same thing in the owner's words. */
function friendlyError(message: string) {
  if (/a2p/i.test(message)) {
    return "Arohha has not approved outgoing calls for your business yet. Verify your business under Phone numbers and our team will approve it.";
  }
  if (/fact.?graph|no active fact/i.test(message)) {
    return "Save your business knowledge first. Your employee needs it before it can call anyone.";
  }
  const missing = /missing (.+?)\.?$/i.exec(message);
  if (missing?.[1] && /business knowledge/i.test(message)) {
    const items = missing[1]
      .split(",")
      .map((id) => readinessLabel(id.trim()))
      .join(", ");
    return `Finish your business knowledge before starting calls. Still missing: ${items}.`;
  }
  return message;
}

function parseBulkLines(
  raw: string,
): Array<{ phone: string; name?: string; note?: string }> {
  const rows: Array<{ phone: string; name?: string; note?: string }> = [];
  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    const parts = trimmed.split(/[\t,|]/).map((p) => p.trim());
    const phone = parts[0];
    if (!phone) continue;
    rows.push({
      phone,
      name: parts[1] || undefined,
      note: parts.slice(2).join(" ") || undefined,
    });
  }
  return rows;
}

async function createCampaignAction(form: FormData) {
  "use server";
  const agentId = String(form.get("agent_id") ?? "").trim();
  const startNow = form.get("start_immediately") === "on";
  const initialLeads = parseBulkLines(
    String(form.get("initial_leads_text") ?? ""),
  );
  let createdId = "";
  let uploadedSummary = "";
  let createErr = "";
  let uploadErr = "";
  try {
    const created = await createCampaign({
      name: String(form.get("name") ?? "").trim(),
      call_category: String(form.get("call_category") ?? "SERVICE"),
      trai_route: String(form.get("trai_route") ?? "1600"),
      calling_window: String(form.get("calling_window") ?? "TRAI_09_21_IST"),
      agent_id: agentId || null,
      start_immediately: startNow,
    });
    createdId = created.campaign_id;
  } catch (err) {
    createErr = friendlyError(
      err instanceof Error
        ? err.message
        : "We could not create that campaign. Try again.",
    );
  }
  if (!createdId) {
    redirect(
      `/portal/campaigns?error=${encodeURIComponent(createErr)}#new-campaign`,
    );
  }
  if (initialLeads.length > 0) {
    try {
      const up = await bulkUploadCampaignLeads(createdId, initialLeads);
      uploadedSummary = `${up.added}:${up.updated}:${up.invalid.length}`;
    } catch (err) {
      uploadErr =
        err instanceof Error ? err.message : "the list could not be added";
    }
  }
  revalidatePath("/portal/campaigns");
  if (uploadErr) {
    redirect(
      `/portal/campaigns?campaign=${encodeURIComponent(createdId)}&error=${encodeURIComponent(
        `Campaign created, but the people you pasted were not added: ${uploadErr}. Add them again below.`,
      )}`,
    );
  }
  if (uploadedSummary) {
    redirect(
      `/portal/campaigns?campaign=${encodeURIComponent(createdId)}&uploaded=${encodeURIComponent(uploadedSummary)}`,
    );
  }
  redirect(
    `/portal/campaigns?campaign=${encodeURIComponent(createdId)}&saved=created`,
  );
}

async function bulkUploadAction(form: FormData) {
  "use server";
  const campaignId = String(form.get("campaign_id") ?? "").trim();
  const rows = parseBulkLines(String(form.get("leads_text") ?? ""));
  if (!campaignId || rows.length === 0) {
    redirect(
      `/portal/campaigns${campaignId ? `?campaign=${encodeURIComponent(campaignId)}&` : "?"}error=${encodeURIComponent(
        "Choose a campaign and add at least one phone number.",
      )}`,
    );
  }
  let summary = "";
  let errMsg = "We could not add those people. Try again.";
  try {
    const res = await bulkUploadCampaignLeads(campaignId, rows);
    summary = `${res.added}:${res.updated}:${res.invalid.length}`;
  } catch (err) {
    errMsg = err instanceof Error ? friendlyError(err.message) : errMsg;
  }
  if (!summary) {
    redirect(
      `/portal/campaigns?campaign=${encodeURIComponent(campaignId)}&error=${encodeURIComponent(errMsg)}`,
    );
  }
  revalidatePath("/portal/campaigns");
  redirect(
    `/portal/campaigns?campaign=${encodeURIComponent(campaignId)}&uploaded=${encodeURIComponent(summary)}`,
  );
}

async function toggleCampaignStatusAction(form: FormData) {
  "use server";
  const campaignId = String(form.get("campaign_id") ?? "").trim();
  const nextStatus = String(form.get("next_status") ?? "RUNNING").trim() as
    "DRAFT" | "RUNNING" | "PAUSED";
  let ok = false;
  let errMsg = "We could not change this campaign. Try again.";
  try {
    await updateCampaignStatus(campaignId, nextStatus);
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? friendlyError(err.message) : errMsg;
  }
  if (!ok) {
    redirect(
      `/portal/campaigns?campaign=${encodeURIComponent(campaignId)}&error=${encodeURIComponent(errMsg)}`,
    );
  }
  revalidatePath("/portal/campaigns");
  redirect(
    `/portal/campaigns?campaign=${encodeURIComponent(campaignId)}&saved=status`,
  );
}

async function toggleWindowAction(form: FormData) {
  "use server";
  const campaignId = String(form.get("campaign_id") ?? "").trim();
  const currentStatus = String(form.get("current_status") ?? "DRAFT").trim() as
    "DRAFT" | "RUNNING" | "PAUSED";
  const nextWindow = String(
    form.get("next_window") ?? "ANYTIME_24X7",
  ).trim() as "TRAI_09_21_IST" | "ANYTIME_24X7";
  let ok = false;
  let errMsg = "We could not change the calling hours. Try again.";
  try {
    await updateCampaignStatus(campaignId, currentStatus, nextWindow);
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? friendlyError(err.message) : errMsg;
  }
  if (!ok) {
    redirect(
      `/portal/campaigns?campaign=${encodeURIComponent(campaignId)}&error=${encodeURIComponent(errMsg)}`,
    );
  }
  revalidatePath("/portal/campaigns");
  redirect(
    `/portal/campaigns?campaign=${encodeURIComponent(campaignId)}&saved=window`,
  );
}

function StartPauseButton({
  campaign,
  size,
}: {
  campaign: CampaignItem;
  size?: "sm";
}) {
  const running = campaign.status === "RUNNING";
  return (
    <form action={toggleCampaignStatusAction}>
      <input type="hidden" name="campaign_id" value={campaign.campaign_id} />
      <input
        type="hidden"
        name="next_status"
        value={running ? "PAUSED" : "RUNNING"}
      />
      <button
        className={`btn${running ? "" : " btn-primary"}${size === "sm" ? " btn-sm" : ""}`}
        type="submit"
        aria-label={`${running ? "Pause" : "Start calling for"} ${campaign.name}`}
      >
        {running ? (
          <Pause size={14} weight="fill" aria-hidden />
        ) : (
          <Play size={14} weight="fill" aria-hidden />
        )}
        {running ? "Pause" : "Start calling"}
      </button>
    </form>
  );
}

export default async function CampaignsPage({
  searchParams,
}: {
  searchParams: Promise<{
    campaign?: string;
    error?: string;
    saved?: string;
    uploaded?: string;
  }>;
}) {
  const {
    campaign: selectedCampaignId,
    error,
    saved,
    uploaded,
  } = await searchParams;
  const [
    campaignsRes,
    numbersRes,
    agentsRes,
    meRes,
    readinessRes,
    selectedLeadsRes,
  ] = await Promise.all([
    tryLoad(() => listCampaigns()),
    tryLoad(() => listNumbers()),
    tryLoad(() => listAgents()),
    tryLoad(() => getMe()),
    tryLoad(() => getKnowledgeReadiness()),
    selectedCampaignId
      ? tryLoad(() => listCampaignLeads(selectedCampaignId))
      : Promise.resolve({ data: null, error: null }),
  ]);

  const campaigns = campaignsRes.data ?? [];
  const agents = agentsRes.data ?? [];
  const nameOf = new Map(agents.map((a) => [a.agent_id, a.persona_name]));
  const me = meRes.data;
  const readiness = readinessRes.data;
  const numbers = numbersRes.data ?? [];
  const selected = selectedCampaignId
    ? (campaigns.find((c) => c.campaign_id === selectedCampaignId) ?? null)
    : null;
  const leads = selectedLeadsRes.data ?? [];
  const uploadedParts = uploaded
    ? uploaded.split(":").map((n) => Number(n) || 0)
    : null;

  const knowledgeReady =
    Boolean(readiness?.ready) && me?.active_fact_version !== null;
  const approved = Boolean(me?.a2p_declaration_ref);
  const gateKnown = Boolean(me && readiness);
  const running = campaigns.filter((c) => c.status === "RUNNING").length;
  const totalPeople = campaigns.reduce((sum, c) => sum + c.lead_count, 0);
  const totalAnswered = campaigns.reduce((sum, c) => sum + c.answered_count, 0);
  const employeeOf = (c: CampaignItem) =>
    c.agent_id
      ? (nameOf.get(c.agent_id) ?? "An employee")
      : "Your default employee";

  const savedText: Record<string, string> = {
    created:
      "Campaign created. Add the people to call, then press Start calling.",
    status:
      selected?.status === "RUNNING"
        ? "Calling started. Your employee works through the people waiting in this list during its calling hours."
        : "Campaign paused. Nobody new is called until you start it again.",
    window: "Calling hours updated.",
  };

  const uploadedText = uploadedParts
    ? [
        `${uploadedParts[0]} added`,
        uploadedParts[1]
          ? `${uploadedParts[1]} already in the list and updated`
          : null,
        uploadedParts[2]
          ? `${uploadedParts[2]} skipped because the number was not valid`
          : null,
      ]
        .filter(Boolean)
        .join(", ") +
      (selected && selected.status !== "RUNNING"
        ? ". Press Start calling when you are ready."
        : ". Your employee calls them during the calling hours.")
    : null;

  const waiting = leads.filter((l) => l.status === "PENDING").length;

  return (
    <>
      <PageHeader
        title="Campaigns"
        subtitle="Give an employee a list of people to call. It works through the list during your calling hours and saves every conversation."
      >
        <Link className="btn" href="/portal/leads">
          <UsersThree size={16} aria-hidden /> Leads
        </Link>
        <a className="btn btn-primary" href="#new-campaign">
          <Plus size={16} weight="bold" aria-hidden /> New campaign
        </a>
      </PageHeader>

      {error ? (
        <p className="notice" data-tone="bad" role="alert">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <span>{error}</span>
        </p>
      ) : null}
      {saved && savedText[saved] ? (
        <p className="notice" data-tone="ok">
          <CheckCircle size={18} weight="fill" aria-hidden />
          <span>{savedText[saved]}</span>
        </p>
      ) : null}
      {uploadedText ? (
        <p className="notice" data-tone="ok">
          <CheckCircle size={18} weight="fill" aria-hidden />
          <span>{uploadedText}</span>
        </p>
      ) : null}

      <div className="stack">
        {gateKnown && !(knowledgeReady && approved) ? (
          <Panel
            title="Before a campaign can call"
            icon={<ListChecks size={16} aria-hidden />}
            sub="You can create campaigns and add people now. Calls start once both of these are done."
            flush
          >
            <div className="list">
              <div className="list-row">
                <span
                  className="glyph"
                  data-tone={knowledgeReady ? "ok" : "warn"}
                  aria-hidden
                >
                  {knowledgeReady ? (
                    <CheckCircle size={16} weight="fill" />
                  ) : (
                    <Clock size={16} />
                  )}
                </span>
                <span className="list-row-main">
                  <span className="list-row-title">
                    Business knowledge complete
                  </span>
                  <span className="list-row-sub">
                    {knowledgeReady
                      ? "Your employee knows your prices, hours and policies."
                      : readiness && readiness.missing_required.length > 0
                        ? `Still missing: ${readiness.missing_required.map(readinessLabel).join(", ")}.`
                        : "Save your business knowledge so your employee has facts to share."}
                  </span>
                </span>
                {knowledgeReady ? null : (
                  <Link className="btn btn-sm" href="/portal/knowledge">
                    Finish it <ArrowRight size={12} aria-hidden />
                  </Link>
                )}
              </div>
              <div className="list-row">
                <span
                  className="glyph"
                  data-tone={approved ? "ok" : "warn"}
                  aria-hidden
                >
                  {approved ? (
                    <CheckCircle size={16} weight="fill" />
                  ) : (
                    <Clock size={16} />
                  )}
                </span>
                <span className="list-row-main">
                  <span className="list-row-title">
                    Outgoing calls approved by Arohha
                  </span>
                  <span className="list-row-sub">
                    {approved
                      ? "Your business can call people on its lists."
                      : me?.kyc_status === "VERIFIED" || me?.kyc_submitted
                        ? "We have your verification details. Our team approves outgoing calls after checking them."
                        : "Verify your business first. Our team approves outgoing calls after checking it."}
                  </span>
                </span>
                {approved ||
                me?.kyc_status === "VERIFIED" ||
                me?.kyc_submitted ? null : (
                  <Link
                    className="btn btn-sm"
                    href="/portal/numbers?tab=buy#verify"
                  >
                    Verify your business <ArrowRight size={12} aria-hidden />
                  </Link>
                )}
              </div>
            </div>
          </Panel>
        ) : null}

        {campaigns.length > 0 ? (
          <div className="stat-strip">
            <Stat
              label="Campaigns"
              value={campaigns.length}
              meta={running > 0 ? `${running} calling now` : "None calling now"}
            />
            <Stat label="People in lists" value={totalPeople} />
            <Stat
              label="Answered"
              value={totalAnswered}
              meta={
                totalPeople > 0
                  ? `${pct(totalAnswered, totalPeople)}% of people called`
                  : undefined
              }
            />
          </div>
        ) : null}

        <div className="grid-main-aside">
          <div className="stack">
            {selectedCampaignId && !selected && campaignsRes.data ? (
              <p className="notice" data-tone="warn">
                <WarningCircle size={18} aria-hidden />
                <span>
                  That campaign could not be found. It may belong to another
                  account.
                </span>
              </p>
            ) : null}

            {selected ? (
              <Panel
                id="campaign"
                title={selected.is_lead_inbox ? "Lead inbox" : selected.name}
                icon={<Megaphone size={16} aria-hidden />}
                sub={`${employeeOf(selected)} calls · ${CATEGORY[selected.call_category] ?? humanizeStatus(selected.call_category)} · ${
                  ROUTE[selected.trai_route] ?? selected.trai_route
                } · ${hoursLabel(selected.calling_window)}`}
                actions={
                  <>
                    <span
                      className="badge"
                      data-tone={campaignStatus(selected.status).tone}
                    >
                      {campaignStatus(selected.status).label}
                    </span>
                    <Link
                      className="btn btn-ghost btn-sm"
                      href="/portal/campaigns"
                      aria-label="Close this campaign"
                    >
                      <X size={14} aria-hidden />
                    </Link>
                  </>
                }
                flush
              >
                <div className="panel-body stack">
                  <div className="stack-sm">
                    <div className="spread" style={{ fontSize: 13.5 }}>
                      <span>
                        <strong className="tabular">
                          {selected.answered_count}
                        </strong>{" "}
                        of{" "}
                        <span className="tabular">{selected.lead_count}</span>{" "}
                        answered
                      </span>
                      <span className="muted tabular">
                        {selectedLeadsRes.data
                          ? `${waiting} waiting to be called`
                          : ""}
                      </span>
                    </div>
                    <span className="meter" data-tone="ok" aria-hidden>
                      <span
                        style={{
                          width: `${pct(selected.answered_count, selected.lead_count)}%`,
                        }}
                      />
                    </span>
                  </div>
                  <div className="cluster">
                    <StartPauseButton campaign={selected} />
                    <form action={toggleWindowAction}>
                      <input
                        type="hidden"
                        name="campaign_id"
                        value={selected.campaign_id}
                      />
                      <input
                        type="hidden"
                        name="current_status"
                        value={selected.status}
                      />
                      <input
                        type="hidden"
                        name="next_window"
                        value={
                          selected.calling_window === "ANYTIME_24X7"
                            ? "TRAI_09_21_IST"
                            : "ANYTIME_24X7"
                        }
                      />
                      <button className="btn" type="submit">
                        <Clock size={14} aria-hidden />
                        {selected.calling_window === "ANYTIME_24X7"
                          ? "Call 9 am to 9 pm only"
                          : "Allow calls any time"}
                      </button>
                    </form>
                  </div>
                  <details
                    className="disclosure"
                    open={selected.lead_count === 0}
                  >
                    <summary>Add people to this campaign</summary>
                    <div className="disclosure-body">
                      <BulkUploadForm
                        campaigns={campaigns}
                        defaultCampaignId={selected.campaign_id}
                        lockCampaign
                        action={bulkUploadAction}
                      />
                    </div>
                  </details>
                </div>

                {selectedLeadsRes.error ? (
                  <div className="panel-body">
                    <ErrorNotice error={selectedLeadsRes.error} />
                  </div>
                ) : leads.length === 0 ? null : (
                  <>
                    <div className="list-group-label">
                      People in this campaign
                    </div>
                    <div className="list">
                      {leads.map((lead) => {
                        const status = leadStatus(lead.status);
                        const outcome = outcomeLabel(lead.outcome);
                        const row = (
                          <>
                            <span className="list-row-main">
                              <span className="list-row-title">
                                {lead.customer_name ??
                                  formatPhone(lead.phone_e164)}
                              </span>
                              <span className="list-row-sub">
                                {[
                                  lead.customer_name
                                    ? formatPhone(lead.phone_e164)
                                    : null,
                                  lead.note,
                                  lead.attempts > 0
                                    ? `${lead.attempts} ${lead.attempts === 1 ? "try" : "tries"}`
                                    : null,
                                  lead.last_attempt_at
                                    ? `last tried ${relativeLower(lead.last_attempt_at)}`
                                    : null,
                                ]
                                  .filter(Boolean)
                                  .join(" · ")}
                              </span>
                            </span>
                            <span
                              className="cluster"
                              style={{ gap: 6, flexShrink: 0 }}
                            >
                              {outcome ? (
                                <span
                                  className="badge"
                                  data-tone={outcomeTone(lead.outcome)}
                                >
                                  {outcome}
                                </span>
                              ) : null}
                              <span className="badge" data-tone={status.tone}>
                                {status.label}
                              </span>
                              {lead.call_id ? (
                                <span
                                  className="tabular muted"
                                  style={{ fontSize: 12.5 }}
                                >
                                  {formatDuration(lead.duration_seconds ?? 0)}
                                </span>
                              ) : null}
                            </span>
                          </>
                        );
                        return lead.call_id ? (
                          <Link
                            key={lead.lead_id}
                            className="list-row"
                            href={`/portal/calls/${lead.call_id}`}
                          >
                            {row}
                          </Link>
                        ) : (
                          <div key={lead.lead_id} className="list-row">
                            {row}
                          </div>
                        );
                      })}
                    </div>
                  </>
                )}
              </Panel>
            ) : null}

            {campaignsRes.error ? (
              <ErrorNotice error={campaignsRes.error} />
            ) : null}

            {campaignsRes.data && campaigns.length === 0 ? (
              <EmptyState
                icon={<Megaphone size={20} />}
                title="No campaigns yet"
                detail="A campaign is a list of people for one employee to call, such as last month's enquiries or patients due for a check-up."
                action={
                  <a className="btn btn-primary btn-sm" href="#new-campaign">
                    <Plus size={14} weight="bold" aria-hidden /> Create your
                    first campaign
                  </a>
                }
              />
            ) : null}

            {campaigns.length > 0 ? (
              <Panel
                title={selected ? "All campaigns" : "Your campaigns"}
                flush
              >
                <div className="list">
                  {campaigns.map((c) => {
                    const status = campaignStatus(c.status);
                    const isSelected = c.campaign_id === selected?.campaign_id;
                    return (
                      <div
                        key={c.campaign_id}
                        className="list-row"
                        data-active={isSelected || undefined}
                      >
                        <span
                          className="glyph"
                          data-tone={c.status === "RUNNING" ? "ok" : undefined}
                          aria-hidden
                        >
                          <Megaphone size={16} />
                        </span>
                        <span className="list-row-main">
                          <Link
                            className="list-row-title"
                            href={`/portal/campaigns?campaign=${encodeURIComponent(c.campaign_id)}#campaign`}
                            aria-current={isSelected ? "true" : undefined}
                          >
                            {c.is_lead_inbox ? "Lead inbox" : c.name}
                          </Link>
                          <span className="list-row-sub">
                            {c.is_lead_inbox ? "New leads from Instant leads and API · " : null}
                            {employeeOf(c)} · {hoursLabel(c.calling_window)} ·
                            created {relativeLower(c.created_at)}
                          </span>
                        </span>
                        <span
                          className="stack-sm"
                          style={{ width: 120, flexShrink: 0 }}
                        >
                          <span className="tabular" style={{ fontSize: 12.5 }}>
                            {c.answered_count} of {c.lead_count} answered
                          </span>
                          <span className="meter" data-tone="ok" aria-hidden>
                            <span
                              style={{
                                width: `${pct(c.answered_count, c.lead_count)}%`,
                              }}
                            />
                          </span>
                        </span>
                        <span className="badge" data-tone={status.tone}>
                          {status.label}
                        </span>
                        <StartPauseButton campaign={c} size="sm" />
                      </div>
                    );
                  })}
                </div>
              </Panel>
            ) : null}
          </div>

          <div className="stack">
            <Panel
              id="new-campaign"
              title="New campaign"
              icon={<Plus size={16} weight="bold" aria-hidden />}
            >
              <form action={createCampaignAction} className="stack">
                <label className="field">
                  <span>Name</span>
                  <input
                    className="input"
                    name="name"
                    placeholder="December follow-ups"
                    required
                  />
                </label>
                <label className="field">
                  <span>Employee who calls</span>
                  <select
                    className="select"
                    name="agent_id"
                    defaultValue={agents[0]?.agent_id ?? ""}
                  >
                    <option value="">Your default employee</option>
                    {agents.map((a) => (
                      <option key={a.agent_id} value={a.agent_id}>
                        {a.persona_name}, {a.name} (
                        {languageName(a.primary_language)})
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span>Kind of calls</span>
                  <select
                    className="select"
                    name="call_category"
                    defaultValue="SERVICE"
                  >
                    <option value="SERVICE">
                      Service follow-ups and reminders
                    </option>
                    <option value="PROMOTIONAL">Offers and sales</option>
                  </select>
                </label>
                <label className="field">
                  <span>Calling route</span>
                  <select
                    className="select"
                    name="trai_route"
                    defaultValue="1600"
                  >
                    <option value="1600">1600 series, for service calls</option>
                    <option value="A2P_DECLARED_NUMBER">
                      Your declared business number
                    </option>
                    <option value="140">
                      140 series, for promotional calls
                    </option>
                  </select>
                </label>
                <label className="field">
                  <span>Calling hours</span>
                  <select
                    className="select"
                    name="calling_window"
                    defaultValue="TRAI_09_21_IST"
                  >
                    <option value="TRAI_09_21_IST">
                      9 am to 9 pm IST (recommended)
                    </option>
                    <option value="ANYTIME_24X7">Any time</option>
                  </select>
                </label>
                <label className="field">
                  <span>People to call (optional)</span>
                  <textarea
                    className="textarea"
                    name="initial_leads_text"
                    rows={4}
                    spellCheck={false}
                    placeholder={
                      "+919848012345, Ravi, Asked about plots\n+919900011223, Priya"
                    }
                  />
                  <span className="field-hint">
                    One per line: number, name, note. You can add more later.
                  </span>
                </label>
                <label className="check">
                  <input type="checkbox" name="start_immediately" />
                  <span>Start calling as soon as it is created</span>
                </label>
                <div>
                  <button className="btn btn-primary" type="submit">
                    Create campaign
                  </button>
                </div>
              </form>
            </Panel>

            <Panel title="Calling hours" icon={<Clock size={16} aria-hidden />}>
              <p className="muted" style={{ margin: 0, fontSize: 13.5 }}>
                Indian telecom rules (TRAI) ask businesses to make commercial
                calls between 9 am and 9 pm IST. Choose Any time only for
                service callbacks people asked for, or for testing.
              </p>
            </Panel>

            <Panel
              title="Your phone lines"
              icon={<Phone size={16} aria-hidden />}
              actions={
                <Link className="btn btn-ghost btn-sm" href="/portal/numbers">
                  Manage <ArrowRight size={12} aria-hidden />
                </Link>
              }
              flush
            >
              {numbersRes.error ? (
                <div className="panel-body">
                  <ErrorNotice error={numbersRes.error} />
                </div>
              ) : numbers.length === 0 ? (
                <p
                  className="muted"
                  style={{ margin: 0, padding: "14px 18px", fontSize: 13.5 }}
                >
                  No number of your own yet.{" "}
                  <Link
                    href="/portal/numbers"
                    style={{ fontWeight: 600, color: "var(--text)" }}
                  >
                    Get one or forward your mobile
                  </Link>
                  .
                </p>
              ) : (
                <div className="list">
                  {numbers.map((n) => (
                    <div key={n.number_id} className="list-row">
                      <span className="list-row-main">
                        <span className="list-row-title tabular">
                          {formatPhone(n.e164_number)}
                        </span>
                        <span className="list-row-sub">
                          {[
                            NUMBER_TYPES[n.number_type] ??
                              humanizeStatus(n.number_type),
                            n.telecom_circle,
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </span>
                      </span>
                      <span
                        className="badge"
                        data-tone={n.status === "ACTIVE" ? "ok" : undefined}
                      >
                        {n.status === "ACTIVE"
                          ? "Active"
                          : humanizeStatus(n.status)}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          </div>
        </div>
      </div>
    </>
  );
}
