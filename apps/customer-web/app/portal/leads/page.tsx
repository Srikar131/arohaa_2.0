import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { EmptyState, ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import { createLead, getMe, listAgents, listLeads } from "@/lib/customer-api";
import { formatDateTimeIST, formatDuration, formatRupeesFromPaise } from "@/lib/format";

export const dynamic = "force-dynamic";

async function addLeadAction(form: FormData) {
  "use server";
  const phone = String(form.get("phone") ?? "").trim();
  const name = String(form.get("name") ?? "").trim();
  const source = String(form.get("source") ?? "portal").trim();
  const note = String(form.get("note") ?? "").trim();
  const agentId = String(form.get("agent_id") ?? "").trim();

  let ok = false;
  let errMsg = "Could not queue lead call.";
  try {
    await createLead({
      phone,
      name: name || undefined,
      source: source || "portal",
      note: note || undefined,
      agent_id: agentId || undefined,
    });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/portal/leads?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal/leads");
  redirect("/portal/leads?queued=1");
}

export default async function CustomerLeadsPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; queued?: string }>;
}) {
  const { error, queued } = await searchParams;
  const [leadsRes, meRes, agentsRes] = await Promise.all([
    tryLoad(() => listLeads()),
    tryLoad(() => getMe()),
    tryLoad(() => listAgents()),
  ]);
  const me = meRes.data;
  const agents = agentsRes.data ?? [];

  const missingRequirements: string[] = [];
  if (me) {
    if (me.active_fact_version === null) {
      missingRequirements.push("Activate a Fact-Graph under Business & Facts");
    }
    if (!me.a2p_declaration_ref) {
      missingRequirements.push("Approve Outbound A2P declaration in Control Room → Tenants");
    }
    if (me.wallet_balance_paise < 300 && me.plan.billing_mode === "PREPAID_WALLET") {
      missingRequirements.push("Credit test wallet funds in Control Room → Tenants");
    }
  }

  return (
    <>
      <PageHeader
        title="Leads & Real-Time Test Calls"
        subtitle="Add an Indian mobile number (+91...) to trigger an immediate outbound AI call (runs 24/7 for enquiries & testing)."
      />

      <section className="card" style={{ borderColor: "var(--warn, #d97706)" }}>
        <strong>TRAI Calling Hours Notice:</strong>
        <p className="muted" style={{ margin: "6px 0 0", fontSize: 13 }}>
          Under TRAI guidelines, commercial outbound calls are recommended only between{" "}
          <strong>09:00 and 21:00 IST</strong>. Instant lead callbacks and test calls here can still be
          placed <strong>24/7</strong> at your discretion.
        </p>
      </section>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {queued ? (
        <p className="notice">
          Lead queued! The voice worker rings within seconds (24/7). Refresh in a moment to see call status and transcript.
        </p>
      ) : null}

      {missingRequirements.length > 0 ? (
        <section className="card" style={{ borderColor: "var(--warn, #d97706)" }}>
          <strong>Before your first outbound call can ring:</strong>
          <ul style={{ margin: "8px 0 0", paddingLeft: 20, fontSize: 14 }}>
            {missingRequirements.map((req) => (
              <li key={req}>{req}</li>
            ))}
          </ul>
          {me ? (
            <div className="muted" style={{ marginTop: 8, fontSize: 13 }}>
              Wallet: {formatRupeesFromPaise(me.wallet_balance_paise)} • KYC: {me.kyc_status} • Facts:{" "}
              {me.active_fact_version ? `v${me.active_fact_version}` : "None"}
            </div>
          ) : null}
        </section>
      ) : null}

      <section className="card">
        <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Add Lead / Trigger Test Call</h2>
        <form action={addLeadAction} style={{ display: "grid", gap: 12 }}>
          <div className="form-grid">
            <label className="field">
              <span>Phone Number (India)</span>
              <input name="phone" placeholder="+919876543210" defaultValue={me?.owner_mobile_e164 ?? ""} required />
            </label>
            <label className="field">
              <span>Caller Name</span>
              <input name="name" placeholder="Srikar" />
            </label>
            <label className="field">
              <span>Lead Source</span>
              <input name="source" defaultValue="portal-test" placeholder="website / instagram" />
            </label>
            <label className="field">
              <span>AI Agent for Call</span>
              <select name="agent_id" defaultValue={agents[0]?.agent_id ?? ""}>
                <option value="">Latest Active Agent (Auto)</option>
                {agents.map((a) => (
                  <option key={a.agent_id} value={a.agent_id}>
                    {a.name} — {a.primary_language}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="field">
            <span>Enquiry Note (what they asked about)</span>
            <input name="note" placeholder="Asked about consultation timings and pricing" />
          </label>
          <div>
            <button className="btn btn-primary" type="submit">
              Queue & Call Now
            </button>
          </div>
        </form>
      </section>

      {leadsRes.error ? <ErrorNotice error={leadsRes.error} /> : null}
      {leadsRes.data && leadsRes.data.length === 0 ? (
        <EmptyState
          title="No leads queued yet"
          detail="Enter your own mobile number above to test a real phone call right away (24/7)."
        />
      ) : null}

      {leadsRes.data && leadsRes.data.length > 0 ? (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Lead</th>
                <th>Enquiry Note</th>
                <th>Status</th>
                <th>Attempts</th>
                <th>Last Attempt (IST)</th>
                <th>Call</th>
              </tr>
            </thead>
            <tbody>
              {leadsRes.data.map((lead) => (
                <tr key={lead.lead_id}>
                  <td>
                    <strong>{lead.customer_name ?? "—"}</strong>
                    <div className="mono muted" style={{ fontSize: 12 }}>
                      {lead.phone_e164}
                    </div>
                  </td>
                  <td>
                    <div>{lead.note ?? "—"}</div>
                    <div className="muted" style={{ fontSize: 12 }}>
                      {lead.source ?? "portal"}
                    </div>
                  </td>
                  <td>
                    <StatusPill status={lead.status} />
                  </td>
                  <td className="mono">{lead.attempts}</td>
                  <td className="mono">{formatDateTimeIST(lead.last_attempt_at)}</td>
                  <td>
                    {lead.call_id ? (
                      <Link href={`/portal/calls/${lead.call_id}`} style={{ fontWeight: 600 }}>
                        View transcript ({formatDuration(lead.duration_seconds ?? 0)})
                      </Link>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </>
  );
}
