import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { BulkUploadForm } from "@/components/bulk-upload-form";
import { EmptyState, ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import {
  bulkUploadCampaignLeads,
  createCampaign,
  getKnowledgeReadiness,
  getMe,
  listAgents,
  listCampaignLeads,
  listCampaigns,
  listNumbers,
  updateCampaignStatus,
} from "@/lib/customer-api";
import { formatDateTimeIST, formatDuration } from "@/lib/format";

export const dynamic = "force-dynamic";

function parseBulkLines(raw: string): Array<{ phone: string; name?: string; note?: string }> {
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
  const initialLeads = parseBulkLines(String(form.get("initial_leads_text") ?? ""));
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
    createErr = err instanceof Error ? err.message : "Could not create campaign.";
  }
  if (!createdId) {
    redirect(`/portal/campaigns?error=${encodeURIComponent(createErr)}`);
  }
  if (initialLeads.length > 0) {
    try {
      const up = await bulkUploadCampaignLeads(createdId, initialLeads);
      uploadedSummary = `${up.added}:${up.updated}:${up.invalid.length}`;
    } catch (err) {
      uploadErr = err instanceof Error ? err.message : "Campaign created, but lead upload failed.";
    }
  }
  revalidatePath("/portal/campaigns");
  if (uploadErr) {
    redirect(
      `/portal/campaigns?campaign=${encodeURIComponent(createdId)}&error=${encodeURIComponent(
        `Campaign created, but initial lead upload failed: ${uploadErr}`,
      )}`,
    );
  }
  if (uploadedSummary) {
    redirect(
      `/portal/campaigns?campaign=${encodeURIComponent(createdId)}&uploaded=${encodeURIComponent(uploadedSummary)}`,
    );
  }
  redirect(`/portal/campaigns?campaign=${encodeURIComponent(createdId)}&saved=created`);
}

async function bulkUploadAction(form: FormData) {
  "use server";
  const campaignId = String(form.get("campaign_id") ?? "").trim();
  const rows = parseBulkLines(String(form.get("leads_text") ?? ""));
  if (!campaignId || rows.length === 0) {
    redirect("/portal/campaigns?error=Select%20a%20campaign%20and%20enter%20at%20least%20one%20number.");
  }
  let summary = "";
  let errMsg = "Could not upload numbers.";
  try {
    const res = await bulkUploadCampaignLeads(campaignId, rows);
    summary = `${res.added}:${res.updated}:${res.invalid.length}`;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!summary) {
    redirect(`/portal/campaigns?campaign=${encodeURIComponent(campaignId)}&error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal/campaigns");
  redirect(
    `/portal/campaigns?campaign=${encodeURIComponent(campaignId)}&uploaded=${encodeURIComponent(summary)}`,
  );
}

async function toggleCampaignStatusAction(form: FormData) {
  "use server";
  const campaignId = String(form.get("campaign_id") ?? "").trim();
  const nextStatus = String(form.get("next_status") ?? "RUNNING").trim() as "DRAFT" | "RUNNING" | "PAUSED";
  let ok = false;
  let errMsg = "Could not update campaign status.";
  try {
    await updateCampaignStatus(campaignId, nextStatus);
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/portal/campaigns?campaign=${encodeURIComponent(campaignId)}&error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal/campaigns");
  redirect(`/portal/campaigns?campaign=${encodeURIComponent(campaignId)}&saved=status`);
}

async function toggleWindowAction(form: FormData) {
  "use server";
  const campaignId = String(form.get("campaign_id") ?? "").trim();
  const currentStatus = String(form.get("current_status") ?? "DRAFT").trim() as "DRAFT" | "RUNNING" | "PAUSED";
  const nextWindow = String(form.get("next_window") ?? "ANYTIME_24X7").trim() as
    | "TRAI_09_21_IST"
    | "ANYTIME_24X7";
  let ok = false;
  let errMsg = "Could not update calling schedule.";
  try {
    await updateCampaignStatus(campaignId, currentStatus, nextWindow);
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/portal/campaigns?campaign=${encodeURIComponent(campaignId)}&error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal/campaigns");
  redirect(`/portal/campaigns?campaign=${encodeURIComponent(campaignId)}&saved=window`);
}

export default async function CampaignsPage({
  searchParams,
}: {
  searchParams: Promise<{ campaign?: string; error?: string; saved?: string; uploaded?: string }>;
}) {
  const { campaign: selectedCampaignId, error, saved, uploaded } = await searchParams;
  const [campaignsRes, numbersRes, agentsRes, meRes, readinessRes, selectedLeadsRes] = await Promise.all([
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
  const me = meRes.data;
  const readiness = readinessRes.data;
  const uploadedParts = uploaded ? uploaded.split(":") : null;

  return (
    <>
      <PageHeader
        title="Outbound Campaigns"
        subtitle="Assign an AI employee to a campaign, upload phone lists (CSV or paste), choose your calling schedule, and start calling."
      >
        <Link className="btn" href="/portal/leads">
          View Leads →
        </Link>
      </PageHeader>

      <section className="card" style={{ borderColor: "var(--warn, #d97706)" }}>
        <strong>TRAI Outbound Calling Hours Advisory:</strong>
        <p className="muted" style={{ margin: "6px 0 0", fontSize: 13 }}>
          Under Indian TRAI TCCCPR regulations, commercial outbound calls should only be placed between{" "}
          <strong>09:00 and 21:00 IST</strong>. You may still select <strong>24/7 Anytime</strong> below
          for service callbacks, international numbers, or testing at your own compliance discretion.
        </p>
      </section>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {saved === "created" ? (
        <p className="notice">Campaign created! Upload phone numbers in Card 2 below, then click Start Calling.</p>
      ) : null}
      {saved === "status" ? (
        <p className="notice">
          Campaign status updated. Running campaigns dial pending leads automatically according to their selected calling schedule.
        </p>
      ) : null}
      {saved === "window" ? (
        <p className="notice">Campaign calling schedule updated.</p>
      ) : null}
      {uploadedParts ? (
        <p className="notice">
          Uploaded! Added: <strong>{uploadedParts[0]}</strong> • Updated: <strong>{uploadedParts[1]}</strong> • Invalid:{" "}
          <strong>{uploadedParts[2]}</strong>. Click <strong>Start Calling</strong> on the campaign row below to begin dialing.
        </p>
      ) : null}

      {me && (!me.a2p_declaration_ref || me.active_fact_version === null || (readiness && !readiness.ready)) ? (
        <section className="card" style={{ borderColor: "var(--warn)" }}>
          <strong>Golden Data &amp; Compliance Gate — Before Starting a Live Campaign:</strong>
          <ul style={{ margin: "6px 0 0", paddingLeft: 20, fontSize: 14 }}>
            {me.active_fact_version === null ? (
              <li>
                Add your services &amp; prices under{" "}
                <Link href="/portal/knowledge" style={{ textDecoration: "underline", fontWeight: 600 }}>
                  Business Knowledge
                </Link>
                .
              </li>
            ) : null}
            {readiness && !readiness.ready ? (
              <li>
                Complete Golden Data ({readiness.score_pct}%) — missing:{" "}
                <strong>{readiness.missing_required.join(", ")}</strong>.{" "}
                <Link href="/portal/knowledge" style={{ textDecoration: "underline", fontWeight: 600 }}>
                  Finish in Business Knowledge →
                </Link>
              </li>
            ) : null}
            {!me.a2p_declaration_ref ? (
              <li>
                Complete{" "}
                <Link href="/portal/numbers?tab=buy" style={{ textDecoration: "underline", fontWeight: 600 }}>
                  Business KYC &amp; Verification
                </Link>{" "}
                to unlock outbound dialing to customer lists.
              </li>
            ) : null}
          </ul>
        </section>
      ) : null}

      <div className="kpi-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(340px, 1fr))", marginBottom: 20 }}>
        <section className="card" style={{ marginBottom: 0 }}>
          <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>1. Create Outbound Calling Campaign</h2>
          <form action={createCampaignAction} style={{ display: "grid", gap: 12 }}>
            <label className="field">
              <span>Campaign Name</span>
              <input name="name" placeholder="November Outbound Sales List" required />
            </label>
            <div className="form-grid">
              <label className="field">
                <span>Assign AI Agent</span>
                <select name="agent_id" defaultValue={agents[0]?.agent_id ?? ""}>
                  <option value="">Default Active Agent</option>
                  {agents.map((a) => (
                    <option key={a.agent_id} value={a.agent_id}>
                      {a.name} ({a.persona_name} • {a.role})
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Call Category</span>
                <select name="call_category" defaultValue="SERVICE">
                  <option value="SERVICE">Service / Enquiry Follow-up</option>
                  <option value="PROMOTIONAL">Promotional / Sales</option>
                </select>
              </label>
              <label className="field">
                <span>TRAI Series Route</span>
                <select name="trai_route" defaultValue="1600">
                  <option value="1600">1600 Service/Transactional</option>
                  <option value="A2P_DECLARED_NUMBER">A2P Declared Number</option>
                  <option value="140">140 Promotional</option>
                </select>
              </label>
              <label className="field">
                <span>Calling Schedule</span>
                <select name="calling_window" defaultValue="TRAI_09_21_IST">
                  <option value="TRAI_09_21_IST">TRAI Recommended (09:00–21:00 IST)</option>
                  <option value="ANYTIME_24X7">24/7 Anytime</option>
                </select>
              </label>
            </div>
            <label className="field">
              <span>Phone Numbers (optional — paste one per line to upload &amp; start in 1 step)</span>
              <textarea
                name="initial_leads_text"
                rows={4}
                placeholder={"+919848012345, Ravi, Plot visit enquiry\n+919900011223, Priya"}
              />
            </label>
            <label className="row" style={{ gap: 8, fontSize: 14 }}>
              <input type="checkbox" name="start_immediately" />
              <span>Start calling automatically as soon as numbers are uploaded</span>
            </label>
            <div>
              <button className="btn btn-primary" type="submit">
                Create Campaign
              </button>
            </div>
          </form>
        </section>

        <section className="card" style={{ marginBottom: 0 }}>
          <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>2. Upload Bulk Phone Numbers (CSV / Paste)</h2>
          <BulkUploadForm
            campaigns={campaigns}
            defaultCampaignId={selectedCampaignId}
            action={bulkUploadAction}
          />
        </section>
      </div>

      {campaignsRes.error ? <ErrorNotice error={campaignsRes.error} /> : null}
      {campaigns.length === 0 ? (
        <EmptyState
          title="No campaigns created yet"
          detail="Create an Outbound Sales campaign above, upload phone numbers, and click Start Calling."
        />
      ) : (
        <div className="table-wrap" style={{ marginBottom: 24 }}>
          <table className="table">
            <thead>
              <tr>
                <th>Campaign</th>
                <th>Category &amp; Route</th>
                <th>Schedule</th>
                <th>Status</th>
                <th>Leads / Answered</th>
                <th>Created (IST)</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {campaigns.map((c) => {
                const isRunning = c.status === "RUNNING";
                const is24x7 = c.calling_window === "ANYTIME_24X7";
                return (
                  <tr key={c.campaign_id}>
                    <td>
                      <strong>{c.name}</strong>
                    </td>
                    <td className="mono">
                      {c.call_category} • {c.trai_route}
                    </td>
                    <td>
                      <span className="badge" data-tone={is24x7 ? "warn" : "ok"}>
                        {is24x7 ? "24/7 Anytime" : "09:00–21:00 IST"}
                      </span>
                    </td>
                    <td>
                      <StatusPill status={c.status} />
                    </td>
                    <td className="mono">
                      {c.lead_count} leads • {c.answered_count} answered
                    </td>
                    <td className="mono">{formatDateTimeIST(c.created_at)}</td>
                    <td>
                      <div className="row" style={{ gap: 8 }}>
                        <Link
                          className="btn"
                          href={`/portal/campaigns?campaign=${encodeURIComponent(c.campaign_id)}`}
                        >
                          View Numbers ({c.lead_count})
                        </Link>
                        <form action={toggleWindowAction}>
                          <input type="hidden" name="campaign_id" value={c.campaign_id} />
                          <input type="hidden" name="current_status" value={c.status} />
                          <input
                            type="hidden"
                            name="next_window"
                            value={is24x7 ? "TRAI_09_21_IST" : "ANYTIME_24X7"}
                          />
                          <button className="btn" type="submit">
                            {is24x7 ? "Use 09–21 IST" : "Enable 24/7"}
                          </button>
                        </form>
                        <form action={toggleCampaignStatusAction}>
                          <input type="hidden" name="campaign_id" value={c.campaign_id} />
                          <input type="hidden" name="next_status" value={isRunning ? "PAUSED" : "RUNNING"} />
                          <button className={isRunning ? "btn" : "btn btn-primary"} type="submit">
                            {isRunning ? "Pause" : "Start Calling"}
                          </button>
                        </form>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {selectedCampaignId ? (
        <section className="card" style={{ marginBottom: 24 }}>
          <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
            <h2 style={{ margin: 0, fontSize: 16 }}>Numbers in Selected Campaign</h2>
            <Link className="btn" href="/portal/campaigns">
              Close List
            </Link>
          </div>
          {selectedLeadsRes.error ? <ErrorNotice error={selectedLeadsRes.error} /> : null}
          {selectedLeadsRes.data && selectedLeadsRes.data.length === 0 ? (
            <p className="muted" style={{ margin: 0, fontSize: 14 }}>
              No phone numbers uploaded to this campaign yet. Use Card 2 above to upload a CSV or paste numbers.
            </p>
          ) : null}
          {selectedLeadsRes.data && selectedLeadsRes.data.length > 0 ? (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Contact</th>
                    <th>Note</th>
                    <th>Status</th>
                    <th>Attempts</th>
                    <th>Call Proof</th>
                  </tr>
                </thead>
                <tbody>
                  {selectedLeadsRes.data.map((lead) => (
                    <tr key={lead.lead_id}>
                      <td>
                        <strong>{lead.customer_name ?? "—"}</strong>
                        <div className="mono muted" style={{ fontSize: 12 }}>
                          {lead.phone_e164}
                        </div>
                      </td>
                      <td>{lead.note ?? "—"}</td>
                      <td>
                        <StatusPill status={lead.status} />
                      </td>
                      <td className="mono">{lead.attempts}</td>
                      <td>
                        {lead.call_id ? (
                          <Link href={`/portal/calls/${lead.call_id}`} style={{ fontWeight: 600 }}>
                            Transcript ({formatDuration(lead.duration_seconds ?? 0)})
                          </Link>
                        ) : (
                          <span className="muted">Pending</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </section>
      ) : null}

      <section className="card">
        <div className="row" style={{ justifyContent: "space-between", alignItems: "center", marginBottom: 12, gap: 8 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>Assigned Phone Numbers (DIDs)</h2>
          <Link className="btn" href="/portal/numbers">
            Claim DID / Setup Forwarding / BYOC →
          </Link>
        </div>
        {numbersRes.error ? <ErrorNotice error={numbersRes.error} /> : null}
        {numbersRes.data && numbersRes.data.length === 0 ? (
          <p className="muted" style={{ margin: 0, fontSize: 14 }}>
            No dedicated DID assigned yet.{" "}
            <Link href="/portal/numbers">Claim an instant number, forward your mobile, or connect BYOC SIP →</Link>
          </p>
        ) : null}
        {numbersRes.data && numbersRes.data.length > 0 ? (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Number</th>
                  <th>Type</th>
                  <th>Circle</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {numbersRes.data.map((n) => (
                  <tr key={n.number_id}>
                    <td className="mono">{n.e164_number}</td>
                    <td>{n.number_type}</td>
                    <td>{n.telecom_circle}</td>
                    <td>
                      <StatusPill status={n.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </section>
    </>
  );
}
