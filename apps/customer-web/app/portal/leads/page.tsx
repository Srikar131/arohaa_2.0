import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { EmptyState, ErrorNotice, KpiCard, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import { createLead, getMe, listAgents, listLeads } from "@/lib/customer-api";
import { formatDateTimeIST, formatDuration } from "@/lib/format";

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
  searchParams: Promise<{ error?: string; queued?: string; view?: string }>;
}) {
  const { error, queued, view = "pipeline" } = await searchParams;
  const [leadsRes, meRes, agentsRes] = await Promise.all([
    tryLoad(() => listLeads()),
    tryLoad(() => getMe()),
    tryLoad(() => listAgents()),
  ]);
  const me = meRes.data;
  const agents = agentsRes.data ?? [];
  const leads = leadsRes.data ?? [];
  const canDialExternal = Boolean(me?.a2p_declaration_ref && me?.active_fact_version !== null);

  const queuedLeads = leads.filter((l) => l.status === "PENDING");
  const dialingLeads = leads.filter((l) => l.status === "DIALLED");
  const answeredLeads = leads.filter((l) => l.status === "ANSWERED");
  const retryLeads = leads.filter((l) => l.status !== "PENDING" && l.status !== "DIALLED" && l.status !== "ANSWERED");

  const columns = [
    { title: "Queued", items: queuedLeads },
    { title: "In Progress", items: dialingLeads },
    { title: "Answered", items: answeredLeads },
    { title: "Retry / Closed", items: retryLeads },
  ];

  return (
    <>
      <PageHeader
        title="Leads & Results"
        subtitle="Everyone your AI employees have queued or spoken with. Switch between Pipeline and List views."
      >
        <div className="segmented" role="group" aria-label="View mode">
          <Link href="/portal/leads?view=pipeline" aria-current={view !== "list" ? "true" : undefined}>
            Pipeline
          </Link>
          <Link href="/portal/leads?view=list" aria-current={view === "list" ? "true" : undefined}>
            List
          </Link>
        </div>
      </PageHeader>

      <div className="kpi-grid">
        <KpiCard label="Total Leads" value={String(leads.length)} />
        <KpiCard label="Queued" value={String(queuedLeads.length)} />
        <KpiCard label="Answered" value={String(answeredLeads.length)} />
        <KpiCard label="Needs Retry / Failed" value={String(retryLeads.length)} />
      </div>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {queued ? (
        <p className="notice" data-tone="ok">
          Lead queued! Your AI employee will ring them shortly.
        </p>
      ) : null}

      {me && !canDialExternal ? (
        <section className="notice" data-tone="warn" style={{ display: "grid", gap: 4 }}>
          <strong>Complete setup before dialing customer leads:</strong>
          {!me.a2p_declaration_ref ? (
            <span>
              1. Complete{" "}
              <Link href="/portal/numbers?tab=buy" style={{ textDecoration: "underline", fontWeight: 600 }}>
                Business KYC &amp; Phone Setup
              </Link>{" "}
              to activate outbound caller declaration.
            </span>
          ) : null}
          {me.active_fact_version === null ? (
            <span>
              {!me.a2p_declaration_ref ? "2. " : ""}Add and activate{" "}
              <Link href="/portal/knowledge" style={{ textDecoration: "underline", fontWeight: 600 }}>
                Business Knowledge &amp; Prices
              </Link>{" "}
              so your AI employee has verified facts to speak.
            </span>
          ) : null}
          <span>
            You can test in Browser Rehearsal anytime inside any{" "}
            <Link href="/portal/agents" style={{ textDecoration: "underline", fontWeight: 600 }}>
              AI Employee&apos;s Test tab
            </Link>
            .
          </span>
        </section>
      ) : null}

      <section className="card">
        <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Add Lead / Trigger Instant Call</h2>
        <form action={addLeadAction} style={{ display: "grid", gap: 12 }}>
          <div className="form-grid">
            <label className="field">
              <span>Customer Mobile (+91...)</span>
              <input name="phone" placeholder="+919876543210" required />
            </label>
            <label className="field">
              <span>Customer Name</span>
              <input name="name" placeholder="Ravi Kumar" />
            </label>
            <label className="field">
              <span>Source</span>
              <input name="source" defaultValue="website" placeholder="website / instagram" />
            </label>
            <label className="field">
              <span>Assigned AI Employee</span>
              <select name="agent_id" defaultValue={agents[0]?.agent_id ?? ""}>
                <option value="">Default Active Employee</option>
                {agents.map((a) => (
                  <option key={a.agent_id} value={a.agent_id}>
                    {a.persona_name} — {a.name} ({a.primary_language})
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="field">
            <span>Enquiry Context (optional)</span>
            <input name="note" placeholder="Asked about pricing and available slots" />
          </label>
          <div>
            <button className="btn btn-primary" type="submit" disabled={!canDialExternal}>
              Queue Instant Call
            </button>
          </div>
        </form>
      </section>

      {leadsRes.error ? <ErrorNotice error={leadsRes.error} /> : null}
      {leads.length === 0 ? (
        <EmptyState
          title="No leads yet"
          detail="Connect your website or CRM under Instant Leads, or add a lead above."
        />
      ) : view === "list" ? (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Lead</th>
                <th>Context</th>
                <th>Status</th>
                <th>Attempts</th>
                <th>Last Attempt (IST)</th>
                <th>Call</th>
              </tr>
            </thead>
            <tbody>
              {leads.map((lead) => (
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
                        Transcript ({formatDuration(lead.duration_seconds ?? 0)})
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
      ) : (
        <div className="pipeline-grid">
          {columns.map((col) => (
            <div key={col.title} className="pipeline-col">
              <div className="row" style={{ justifyContent: "space-between" }}>
                <strong style={{ fontSize: 14 }}>{col.title}</strong>
                <span className="badge">{col.items.length}</span>
              </div>
              {col.items.length === 0 ? (
                <div className="muted" style={{ fontSize: 12 }}>
                  No leads in this stage.
                </div>
              ) : (
                col.items.map((lead) => (
                  <div
                    key={lead.lead_id}
                    className="card"
                    style={{ marginBottom: 0, padding: "10px 12px", display: "grid", gap: 4 }}
                  >
                    <strong style={{ fontSize: 13 }}>{lead.customer_name ?? lead.phone_e164}</strong>
                    <div className="mono muted" style={{ fontSize: 12 }}>
                      {lead.phone_e164}
                    </div>
                    {lead.note ? (
                      <div className="muted" style={{ fontSize: 12 }}>
                        {lead.note}
                      </div>
                    ) : null}
                    <div className="row" style={{ justifyContent: "space-between", marginTop: 4, fontSize: 12 }}>
                      <span className="muted">{lead.source ?? "portal"}</span>
                      {lead.call_id ? (
                        <Link href={`/portal/calls/${lead.call_id}`} style={{ fontWeight: 600 }}>
                          View call →
                        </Link>
                      ) : (
                        <span className="muted">{formatDateTimeIST(lead.created_at)}</span>
                      )}
                    </div>
                  </div>
                ))
              )}
            </div>
          ))}
        </div>
      )}
    </>
  );
}
