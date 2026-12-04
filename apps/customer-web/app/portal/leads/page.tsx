import {
  ArrowRight,
  CheckCircle,
  DownloadSimple,
  Kanban,
  Lightning,
  ListBullets,
  PhoneOutgoing,
  Funnel,
  WarningCircle,
} from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { EmptyState, ErrorNotice, PageHeader, Panel, Stat, tryLoad } from "@/components/portal-ui";
import { createLead, getMe, type LeadItem, listAgents, listLeads } from "@/lib/customer-api";
import {
  formatDuration,
  formatPhone,
  formatRelativeIST,
  leadStatus,
  outcomeLabel,
  outcomeTone,
  readableSummary,
} from "@/lib/format";

export const dynamic = "force-dynamic";

async function addLeadAction(form: FormData) {
  "use server";
  const phone = String(form.get("phone") ?? "").trim();
  const name = String(form.get("name") ?? "").trim();
  const source = String(form.get("source") ?? "portal").trim();
  const note = String(form.get("note") ?? "").trim();
  const agentId = String(form.get("agent_id") ?? "").trim();

  let ok = false;
  let errMsg = "Could not queue the call.";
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

const QUALIFIED_OUTCOMES = new Set(["QUALIFIED_HOT", "APPOINTMENT_BOOKED", "CALLBACK_SCHEDULED", "QUALIFIED_WARM"]);

const FILTERS = [
  { id: "all", label: "All" },
  { id: "qualified", label: "Qualified" },
  { id: "hot", label: "Hot and booked" },
  { id: "callback", label: "Callbacks" },
  { id: "warm", label: "Warm" },
  { id: "queued", label: "Waiting to call" },
] as const;

// campaign_leads.status (packages/database/migrations/001_init_arohha_schema.sql).
function matchesFilter(lead: LeadItem, filter: string): boolean {
  const outcome = (lead.outcome ?? "").toUpperCase();
  switch (filter) {
    case "qualified":
      return QUALIFIED_OUTCOMES.has(outcome);
    case "hot":
      return outcome === "QUALIFIED_HOT" || outcome === "APPOINTMENT_BOOKED";
    case "callback":
      return outcome === "CALLBACK_SCHEDULED";
    case "warm":
      return outcome === "QUALIFIED_WARM";
    case "queued":
      return lead.status === "PENDING" || lead.status === "DIALLED";
    default:
      return true;
  }
}

function sourceLabel(lead: LeadItem): string {
  if (lead.direction === "INBOUND" || lead.source === "inbound_call") return "Called in";
  const src = (lead.source ?? "portal").replaceAll("_", " ");
  return src.charAt(0).toUpperCase() + src.slice(1);
}

function LeadBadges({ lead }: { lead: LeadItem }) {
  const status = leadStatus(lead.status);
  const outcome = outcomeLabel(lead.outcome);
  return (
    <span className="cluster" style={{ gap: 6 }}>
      {outcome ? (
        <span className="badge" data-tone={outcomeTone(lead.outcome)}>
          {outcome}
          {typeof lead.qualification_score === "number" ? ` · ${lead.qualification_score}` : ""}
        </span>
      ) : null}
      <span className="badge" data-tone={status.tone}>
        {status.label}
      </span>
    </span>
  );
}

function LeadCard({ lead }: { lead: LeadItem }) {
  const summary = readableSummary(lead.summary_en) ?? lead.note;
  return (
    <article className="lead-card">
      <div className="spread" style={{ gap: 8, alignItems: "flex-start" }}>
        <div style={{ minWidth: 0 }}>
          <strong className="truncate" style={{ display: "block", fontSize: 14 }}>
            {lead.customer_name || formatPhone(lead.phone_e164)}
          </strong>
          {lead.customer_name ? (
            <span className="muted tabular" style={{ fontSize: 12.5 }}>
              {formatPhone(lead.phone_e164)}
            </span>
          ) : null}
        </div>
        {outcomeLabel(lead.outcome) ? (
          <span className="badge" data-tone={outcomeTone(lead.outcome)}>
            {outcomeLabel(lead.outcome)}
          </span>
        ) : null}
      </div>
      {summary ? <p className="lead-card-text">{summary}</p> : null}
      {lead.next_action ? (
        <p className="lead-card-text">
          <span className="faint">Next: </span>
          {lead.next_action}
        </p>
      ) : null}
      <div className="spread" style={{ fontSize: 12, color: "var(--muted)" }}>
        <span>
          {sourceLabel(lead)}
          {lead.attempts > 1 ? ` · ${lead.attempts} tries` : ""}
        </span>
        {lead.call_id ? (
          <Link href={`/portal/calls/${lead.call_id}`} style={{ fontWeight: 600, color: "var(--text)" }}>
            Open call <ArrowRight size={12} aria-hidden />
          </Link>
        ) : (
          <span>{formatRelativeIST(lead.created_at)}</span>
        )}
      </div>
    </article>
  );
}

export default async function CustomerLeadsPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; queued?: string; view?: string; filter?: string }>;
}) {
  const { error, queued, view = "pipeline", filter = "all" } = await searchParams;
  const activeFilter = FILTERS.some((t) => t.id === filter) ? filter : "all";
  const [leadsRes, meRes, agentsRes] = await Promise.all([
    tryLoad(() => listLeads()),
    tryLoad(() => getMe()),
    tryLoad(() => listAgents()),
  ]);
  const me = meRes.data;
  const agents = agentsRes.data ?? [];
  const allLeads = leadsRes.data ?? [];
  const qualifiedLeads = allLeads.filter((l) => QUALIFIED_OUTCOMES.has((l.outcome ?? "").toUpperCase()));
  const leads = allLeads.filter((l) => matchesFilter(l, activeFilter));
  const canDialExternal = Boolean(me?.a2p_declaration_ref && me?.active_fact_version !== null);
  const isList = view === "list";
  const hrefFor = (next: { view?: string; filter?: string }) =>
    `/portal/leads?view=${encodeURIComponent(next.view ?? view)}&filter=${encodeURIComponent(next.filter ?? activeFilter)}`;

  const columns = [
    { title: "Waiting to call", items: leads.filter((l) => l.status === "PENDING") },
    { title: "Calling", items: leads.filter((l) => l.status === "DIALLED") },
    { title: "Answered", items: leads.filter((l) => l.status === "ANSWERED") },
    {
      title: "Retry or closed",
      items: leads.filter((l) => !["PENDING", "DIALLED", "ANSWERED"].includes(l.status)),
    },
  ];

  return (
    <>
      <PageHeader
        title="Leads"
        subtitle="People your employees called, or who called in ready to buy, with what they said and what should happen next."
      >
        <a className="btn" href={`/api/export/leads?filter=${encodeURIComponent(activeFilter)}`}>
          <DownloadSimple size={16} aria-hidden /> Download this view
        </a>
        <a className="btn btn-primary" href="/api/export/leads?filter=qualified">
          <DownloadSimple size={16} aria-hidden /> Qualified sheet ({qualifiedLeads.length})
        </a>
      </PageHeader>

      {error ? (
        <p className="notice" data-tone="bad" role="alert">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <span>{error}</span>
        </p>
      ) : null}
      {queued ? (
        <p className="notice" data-tone="ok">
          <CheckCircle size={18} weight="fill" aria-hidden />
          <span>Lead added. Your employee will call them within a minute.</span>
        </p>
      ) : null}

      <div className="stat-strip" style={{ marginBottom: 20 }}>
        <Stat label="Leads" value={String(allLeads.length)} meta="All sources" />
        <Stat
          label="Qualified"
          value={String(qualifiedLeads.length)}
          meta={allLeads.length ? `${Math.round((qualifiedLeads.length / allLeads.length) * 100)}% of leads` : "Hot, warm, booked or callback"}
          tone={qualifiedLeads.length > 0 ? "ok" : undefined}
        />
        <Stat
          label="Waiting to call"
          value={String(allLeads.filter((l) => l.status === "PENDING").length)}
          meta="Called in order, within minutes"
        />
        <Stat
          label="Answered"
          value={String(allLeads.filter((l) => l.status === "ANSWERED").length)}
          meta="Picked up and spoke"
        />
      </div>

      <div className="grid-main-aside">
        <div className="stack">
          <div className="filter-bar" style={{ marginBottom: 0 }}>
            <div className="segmented" role="group" aria-label="Filter leads">
              {FILTERS.map((f) => (
                <Link key={f.id} href={hrefFor({ filter: f.id })} aria-current={activeFilter === f.id ? "true" : undefined}>
                  {f.label}
                </Link>
              ))}
            </div>
            <div className="segmented" role="group" aria-label="Layout" style={{ marginLeft: "auto" }}>
              <Link href={hrefFor({ view: "pipeline" })} aria-current={!isList ? "true" : undefined}>
                <Kanban size={14} aria-hidden /> Board
              </Link>
              <Link href={hrefFor({ view: "list" })} aria-current={isList ? "true" : undefined}>
                <ListBullets size={14} aria-hidden /> List
              </Link>
            </div>
          </div>

          {leadsRes.error ? <ErrorNotice error={leadsRes.error} /> : null}

          {!leadsRes.error && leads.length === 0 ? (
            allLeads.length > 0 ? (
              <EmptyState
                icon={<Funnel size={20} />}
                title="No leads in this view"
                detail="Try another filter to see the rest of your leads."
                action={
                  <Link className="btn btn-sm" href={hrefFor({ filter: "all" })}>
                    Show all leads
                  </Link>
                }
              />
            ) : (
              <EmptyState
                icon={<Lightning size={20} />}
                title="No leads yet"
                detail="Send leads from your website form, ads or CRM and an employee calls each one within a minute. You can also add one by hand."
                action={
                  <Link className="btn btn-sm" href="/portal/integrations">
                    Connect a lead source <ArrowRight size={14} aria-hidden />
                  </Link>
                }
              />
            )
          ) : null}

          {leads.length > 0 && isList ? (
            <section className="panel">
              <div className="list">
                {leads.map((lead) => {
                  const summary = readableSummary(lead.summary_en) ?? lead.note;
                  const inner = (
                    <>
                      <span className="list-row-main">
                        <span className="list-row-title">
                          {lead.customer_name || formatPhone(lead.phone_e164)}
                          <span className="muted" style={{ fontWeight: 400 }}>
                            {lead.customer_name ? ` · ${formatPhone(lead.phone_e164)}` : ""} · {sourceLabel(lead)}
                          </span>
                        </span>
                        <span className="list-row-sub">
                          {[summary, lead.next_action ? `Next: ${lead.next_action}` : null].filter(Boolean).join(" · ") ||
                            "No conversation yet"}
                        </span>
                      </span>
                      <span className="list-row-meta">
                        <LeadBadges lead={lead} />
                        <span className="tabular">
                          {lead.call_id && lead.duration_seconds
                            ? `${formatDuration(lead.duration_seconds)} · ${formatRelativeIST(lead.last_attempt_at ?? lead.created_at)}`
                            : formatRelativeIST(lead.last_attempt_at ?? lead.created_at)}
                        </span>
                      </span>
                    </>
                  );
                  return lead.call_id ? (
                    <Link key={lead.lead_id} className="list-row" href={`/portal/calls/${lead.call_id}`}>
                      {inner}
                    </Link>
                  ) : (
                    <div key={lead.lead_id} className="list-row">
                      {inner}
                    </div>
                  );
                })}
              </div>
            </section>
          ) : null}

          {leads.length > 0 && !isList ? (
            <div className="pipeline-grid">
              {columns.map((col) => (
                <div key={col.title} className="pipeline-col">
                  <div className="spread">
                    <strong style={{ fontSize: 13 }}>{col.title}</strong>
                    <span className="nav-count">{col.items.length}</span>
                  </div>
                  {col.items.length === 0 ? (
                    <p className="faint" style={{ margin: 0, fontSize: 12.5 }}>
                      No one here.
                    </p>
                  ) : (
                    col.items.map((lead) => <LeadCard key={lead.lead_id} lead={lead} />)
                  )}
                </div>
              ))}
            </div>
          ) : null}
        </div>

        <div className="stack">
          <Panel title="Call a lead now" icon={<PhoneOutgoing size={16} aria-hidden />}>
            {me && !canDialExternal ? (
              <div className="notice" data-tone="warn" style={{ marginBottom: 14 }}>
                <span>
                  <strong style={{ display: "block", marginBottom: 4 }}>
                    {!me.a2p_declaration_ref && me.active_fact_version === null ? "Two steps" : "One step"} before your
                    employees can call new people
                  </strong>
                  {!me.a2p_declaration_ref ? (
                    <>
                      <Link href="/portal/numbers?tab=buy" style={{ fontWeight: 600, textDecoration: "underline" }}>
                        Verify your business
                      </Link>{" "}
                      so outgoing calls are allowed.{" "}
                    </>
                  ) : null}
                  {me.active_fact_version === null ? (
                    <>
                      <Link href="/portal/knowledge" style={{ fontWeight: 600, textDecoration: "underline" }}>
                        Add your business knowledge
                      </Link>{" "}
                      so they have facts to speak from.
                    </>
                  ) : null}
                </span>
              </div>
            ) : null}
            <form action={addLeadAction} className="stack-sm">
              <label className="field">
                <span>Mobile number</span>
                <input className="input" name="phone" placeholder="+91 98765 43210" inputMode="tel" required />
              </label>
              <label className="field">
                <span>Name</span>
                <input className="input" name="name" placeholder="Ravi Kumar" />
              </label>
              <label className="field">
                <span>Where they came from</span>
                <input className="input" name="source" defaultValue="website" placeholder="website, instagram, walk-in" />
              </label>
              <label className="field">
                <span>Employee who calls</span>
                <select className="select" name="agent_id" defaultValue={agents[0]?.agent_id ?? ""}>
                  <option value="">Your default employee</option>
                  {agents.map((a) => (
                    <option key={a.agent_id} value={a.agent_id}>
                      {a.persona_name}, {a.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>What they asked about</span>
                <input className="input" name="note" placeholder="Prices and free slots this week" />
              </label>
              <button className="btn btn-primary" type="submit" disabled={!canDialExternal}>
                <PhoneOutgoing size={16} aria-hidden /> Call this lead
              </button>
            </form>
          </Panel>
          <Link className="btn" href="/portal/integrations">
            <Lightning size={16} aria-hidden /> Send leads automatically
          </Link>
        </div>
      </div>
    </>
  );
}
