import Link from "next/link";
import { revalidatePath } from "next/cache";

import { EmptyState, ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import { listEscalations, replyEscalation } from "@/lib/customer-api";
import { formatDateTimeIST } from "@/lib/format";

export const dynamic = "force-dynamic";

async function replyAction(form: FormData) {
  "use server";
  const escalationId = String(form.get("escalation_id") ?? "").trim();
  const replyText = String(form.get("owner_response_text") ?? "").trim();
  const promote = form.get("promote_to_fact_graph") === "on";
  if (escalationId && replyText) {
    await replyEscalation(escalationId, {
      owner_response_text: replyText,
      promote_to_fact_graph: promote,
    }).catch(() => undefined);
  }
  revalidatePath("/portal/escalations");
}

export default async function CustomerEscalationsPage() {
  const loaded = await tryLoad(() => listEscalations());

  return (
    <>
      <PageHeader
        title="Needs You — Closed-Loop Escalations"
        subtitle="Questions callers asked that were not yet in your Fact-Graph. Reply once and teach all agents permanently."
      />

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}
      {loaded.data && loaded.data.length === 0 ? (
        <EmptyState
          title="No escalations waiting"
          detail="Whenever an agent avoids guessing an unverified price or policy, the question lands here and on WhatsApp."
        />
      ) : null}

      {loaded.data && loaded.data.length > 0 ? (
        <div style={{ display: "grid", gap: 14 }}>
          {loaded.data.map((esc) => (
            <section key={esc.escalation_id} className="card" style={{ marginBottom: 0 }}>
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
                <div>
                  <span className="mono muted" style={{ fontSize: 12 }}>
                    {formatDateTimeIST(esc.created_at)} • {esc.caller_language} • {esc.caller_phone ?? "Withheld"}
                  </span>
                  <div style={{ fontSize: 16, fontWeight: 600, marginTop: 4 }}>
                    {esc.unverified_question_summary ?? "Unverified caller question"}
                  </div>
                </div>
                <div className="row">
                  <StatusPill status={esc.status} />
                  <Link className="btn" href={`/portal/calls/${esc.call_id}`}>
                    View Call
                  </Link>
                </div>
              </div>

              {esc.status === "PENDING" ? (
                <form action={replyAction} style={{ display: "grid", gap: 10, marginTop: 12 }}>
                  <input type="hidden" name="escalation_id" value={esc.escalation_id} />
                  <label className="field">
                    <span>Your Verified Answer</span>
                    <input
                      name="owner_response_text"
                      placeholder="e.g., Sunday consultations are 9 AM to 1 PM at Rs 500."
                      required
                    />
                  </label>
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <label className="row" style={{ fontSize: 13 }}>
                      <input type="checkbox" name="promote_to_fact_graph" defaultChecked />
                      <span>Promote answer into Fact-Graph permanently</span>
                    </label>
                    <button className="btn btn-primary" type="submit">
                      Send Reply &amp; Trigger Callback
                    </button>
                  </div>
                </form>
              ) : (
                <div
                  style={{
                    marginTop: 10,
                    padding: "10px 12px",
                    borderRadius: 8,
                    background: "var(--surface-alt)",
                    fontSize: 14,
                  }}
                >
                  <strong>Owner Reply:</strong> {esc.owner_response_text ?? "Resolved"}
                  {esc.promoted_to_fact_graph ? (
                    <span className="muted"> • Promoted to Fact-Graph</span>
                  ) : null}
                </div>
              )}
            </section>
          ))}
        </div>
      ) : null}
    </>
  );
}
