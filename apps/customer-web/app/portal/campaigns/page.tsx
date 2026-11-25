import { revalidatePath } from "next/cache";

import { EmptyState, ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import { createCampaign, listAgents, listCampaigns, listNumbers } from "@/lib/customer-api";
import { formatDateTimeIST } from "@/lib/format";

export const dynamic = "force-dynamic";

async function createCampaignAction(form: FormData) {
  "use server";
  const agentId = String(form.get("agent_id") ?? "").trim();
  await createCampaign({
    name: String(form.get("name") ?? "").trim(),
    call_category: String(form.get("call_category") ?? "SERVICE"),
    trai_route: String(form.get("trai_route") ?? "1600"),
    agent_id: agentId || null,
  }).catch(() => undefined);
  revalidatePath("/portal/campaigns");
}

export default async function CampaignsPage() {
  const [campaignsRes, numbersRes, agentsRes] = await Promise.all([
    tryLoad(() => listCampaigns()),
    tryLoad(() => listNumbers()),
    tryLoad(() => listAgents()),
  ]);

  return (
    <>
      <PageHeader
        title="Campaigns & Assigned Phone Numbers"
        subtitle="Manage outbound calling campaigns and view your verified TRAI-compliant DIDs."
      />

      <section className="card">
        <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Create Calling Campaign</h2>
        <form action={createCampaignAction} style={{ display: "grid", gap: 12 }}>
          <div className="form-grid">
            <label className="field">
              <span>Campaign Name</span>
              <input name="name" placeholder="Q4 Renewal Outreach" required />
            </label>
            <label className="field">
              <span>Call Category</span>
              <select name="call_category" defaultValue="SERVICE">
                <option value="SERVICE">Service / Inquiry Follow-up</option>
                <option value="PROMOTIONAL">Promotional</option>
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
              <span>Assigned AI Agent</span>
              <select name="agent_id" defaultValue="">
                <option value="">Default Agent</option>
                {(agentsRes.data ?? []).map((a) => (
                  <option key={a.agent_id} value={a.agent_id}>
                    {a.name} ({a.persona_name})
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div>
            <button className="btn btn-primary" type="submit">
              Create Campaign
            </button>
          </div>
        </form>
      </section>

      {campaignsRes.error ? <ErrorNotice error={campaignsRes.error} /> : null}
      {campaignsRes.data && campaignsRes.data.length === 0 ? (
        <EmptyState
          title="No campaigns created yet"
          detail="Create a campaign above or post leads via CRM webhooks for <30s Speed-to-Lead."
        />
      ) : null}

      {campaignsRes.data && campaignsRes.data.length > 0 ? (
        <div className="table-wrap" style={{ marginBottom: 24 }}>
          <table className="table">
            <thead>
              <tr>
                <th>Campaign</th>
                <th>Category & Route</th>
                <th>Status</th>
                <th>Leads / Answered</th>
                <th>Created (IST)</th>
              </tr>
            </thead>
            <tbody>
              {campaignsRes.data.map((c) => (
                <tr key={c.campaign_id}>
                  <td>
                    <strong>{c.name}</strong>
                  </td>
                  <td className="mono">
                    {c.call_category} • {c.trai_route}
                  </td>
                  <td>
                    <StatusPill status={c.status} />
                  </td>
                  <td className="mono">
                    {c.lead_count} leads • {c.answered_count} answered
                  </td>
                  <td className="mono">{formatDateTimeIST(c.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      <section className="card">
        <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Assigned Phone Numbers (DIDs)</h2>
        {numbersRes.error ? <ErrorNotice error={numbersRes.error} /> : null}
        {numbersRes.data && numbersRes.data.length === 0 ? (
          <p className="muted" style={{ margin: 0, fontSize: 14 }}>
            No dedicated DID assigned yet. Platform operations allocates city/TRAI numbers during KYC onboarding.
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
