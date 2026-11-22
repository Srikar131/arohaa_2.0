import { Plus, WarningCircle } from "@phosphor-icons/react/dist/ssr";
import type { Metadata } from "next";
import { revalidatePath } from "next/cache";
import Link from "next/link";
import { redirect } from "next/navigation";

import { attempt, Badge, Empty, PageHead, Problem, StatusBadge } from "@/components/ui";
import { addLead, getLeads, getTenants } from "@/lib/backend";
import { dateTime, leadStatus, rupees } from "@/lib/format";

export const metadata: Metadata = { title: "Leads" };
export const dynamic = "force-dynamic";

function text(form: FormData, name: string): string | undefined {
  const value = form.get(name);
  return typeof value === "string" && value.trim() ? value.trim() : undefined;
}

async function add(form: FormData) {
  "use server";
  let problem = "";
  try {
    await addLead({
      tenant: text(form, "tenant") ?? "",
      phone: text(form, "phone") ?? "",
      name: text(form, "name"),
      note: text(form, "note"),
      source: "control room",
    });
  } catch (error) {
    problem = error instanceof Error ? error.message : "The lead was not added.";
  }
  revalidatePath("/leads");
  redirect(problem ? `/leads?problem=${encodeURIComponent(problem)}` : "/leads?added=1");
}

function waited(seconds: number | null): string {
  if (seconds === null) return "";
  if (seconds < 90) return `${seconds} s`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min`;
  return `${Math.round(seconds / 3600)} h`;
}

export default async function LeadsPage({
  searchParams,
}: {
  searchParams: Promise<{ added?: string; problem?: string }>;
}) {
  const asked = await searchParams;
  const [leads, tenants] = await Promise.all([attempt(() => getLeads()), attempt(() => getTenants())]);

  return (
    <>
      <PageHead
        title="Leads"
        lead="People who enquired with a business. Each one is rung by the agent as soon as it arrives, between 09:00 and 21:00 India time, and tried again twice if nobody answers."
      />

      <form className="filters" action={add} aria-label="Add a lead">
        <div className="field">
          <label htmlFor="tenant">Business</label>
          <select id="tenant" name="tenant" className="select" required>
            {(tenants.data ?? []).map((tenant) => (
              <option key={tenant.slug} value={tenant.slug}>
                {tenant.spoken_brand_name}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="phone">Mobile number</label>
          <input
            id="phone"
            name="phone"
            className="input mono"
            type="tel"
            inputMode="tel"
            autoComplete="off"
            placeholder="+91 98765 43210"
            required
          />
        </div>
        <div className="field">
          <label htmlFor="name">Name</label>
          <input id="name" name="name" className="input" autoComplete="off" maxLength={120} />
        </div>
        <div className="field" style={{ flex: "2 1 260px" }}>
          <label htmlFor="note">What they asked about</label>
          <input id="note" name="note" className="input" autoComplete="off" maxLength={500} />
        </div>
        <button className="btn btn-primary" type="submit">
          <Plus size={14} weight="bold" />
          Add and call
        </button>
      </form>

      {asked.problem ? (
        <p className="notice" data-tone="bad" role="alert">
          <WarningCircle size={16} weight="bold" />
          <span>{asked.problem}</span>
        </p>
      ) : null}
      {asked.added ? (
        <p className="notice" data-tone="info" role="status">
          <span>The lead is in the queue. The agent rings it within seconds during calling hours.</span>
        </p>
      ) : null}

      {leads.error ? <Problem error={leads.error} /> : null}
      {leads.data && leads.data.length === 0 ? (
        <Empty title="No leads yet">
          A lead arrives when a business&apos;s website, ad form or CRM posts it to the lead webhook, or when you add
          one above.
        </Empty>
      ) : null}
      {leads.data && leads.data.length > 0 ? (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Arrived (IST)</th>
                <th>Business</th>
                <th>Person</th>
                <th>From</th>
                <th>What they asked about</th>
                <th>Status</th>
                <th>Rung after</th>
                <th>Call</th>
              </tr>
            </thead>
            <tbody>
              {leads.data.map((lead) => {
                const status = leadStatus(lead.status);
                return (
                  <tr key={lead.lead_id}>
                    <td className="mono">{dateTime(lead.created_at)}</td>
                    <td>{lead.tenant_name}</td>
                    <td>
                      {lead.customer_name ?? <span className="faint">no name</span>}
                      {lead.phone_last4 ? <span className="mono muted"> · ending {lead.phone_last4}</span> : null}
                    </td>
                    <td className="muted">{lead.source ?? ""}</td>
                    <td style={{ whiteSpace: "normal", minWidth: 220 }}>{lead.note ?? ""}</td>
                    <td>
                      <Badge tone={status.tone}>{status.label}</Badge>
                      {lead.attempts > 1 ? <span className="muted"> · try {lead.attempts}</span> : null}
                    </td>
                    <td className="mono">{lead.last_attempt_at ? waited(lead.seconds_to_call) : ""}</td>
                    <td>
                      {lead.call_id ? (
                        <div className="row" style={{ flexWrap: "nowrap" }}>
                          {lead.call_status ? <StatusBadge status={lead.call_status} /> : null}
                          {lead.charged_amount_paise ? (
                            <span className="mono muted">{rupees(lead.charged_amount_paise)}</span>
                          ) : null}
                          <Link className="btn btn-small" href={`/calls/${lead.call_id}`}>
                            Open call
                          </Link>
                        </div>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
    </>
  );
}
