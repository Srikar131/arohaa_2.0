import { Check } from "@phosphor-icons/react/dist/ssr";
import type { Metadata } from "next";
import { revalidatePath } from "next/cache";
import Link from "next/link";

import { attempt, Badge, Empty, PageHead, Problem } from "@/components/ui";
import { closeEscalation, getEscalations, replyToEscalation } from "@/lib/backend";
import { dateTime, language, source } from "@/lib/format";

export const metadata: Metadata = { title: "Needs you" };
export const dynamic = "force-dynamic";

const VIEWS = [
  { status: "PENDING", label: "Open" },
  { status: "CLOSED", label: "Closed" },
];

async function close(form: FormData) {
  "use server";
  const id = form.get("id");
  if (typeof id === "string" && /^[0-9a-f-]{36}$/i.test(id)) {
    // A question someone else closed a moment ago is already where it should be.
    await closeEscalation(id).catch(() => undefined);
  }
  revalidatePath("/needs-you");
}

async function replyAction(form: FormData) {
  "use server";
  const id = form.get("id");
  const text = form.get("reply_text");
  if (typeof id === "string" && /^[0-9a-f-]{36}$/i.test(id) && typeof text === "string" && text.trim()) {
    await replyToEscalation(id, {
      reply_text: text.trim(),
      save_to_fact_graph: form.get("save_to_fact_graph") === "on",
      schedule_callback: form.get("schedule_callback") === "on",
    }).catch(() => undefined);
  }
  revalidatePath("/needs-you");
}

export default async function NeedsYouPage({ searchParams }: { searchParams: Promise<{ status?: string }> }) {
  const asked = (await searchParams).status;
  const status = VIEWS.some((view) => view.status === asked) ? (asked as string) : "PENDING";
  const loaded = await attempt(() => getEscalations(status));
  const open = status === "PENDING";

  return (
    <>
      <PageHead
        title="Needs you"
        lead="Questions an employee would not guess at because the answer was not in the business's saved facts, plus low-balance alerts. A reply closes the question and goes to the business's webhook. The fact and callback flags are stored with it, but nothing adds the fact or places the call yet."
      >
        <div className="segmented" role="group" aria-label="Show">
          {VIEWS.map((view) => (
            <Link
              key={view.status}
              href={view.status === "PENDING" ? "/needs-you" : `/needs-you?status=${view.status}`}
              aria-current={view.status === status ? "true" : undefined}
            >
              {view.label}
            </Link>
          ))}
        </div>
      </PageHead>

      {loaded.error ? <Problem error={loaded.error} /> : null}
      {loaded.data && loaded.data.length === 0 ? (
        <Empty title={open ? "Nothing is waiting" : "Nothing has been closed yet"}>
          {open
            ? "When the agent cannot confirm an answer on a call, the caller's question appears here."
            : "Questions you mark as done are kept here."}
        </Empty>
      ) : null}
      {loaded.data && loaded.data.length > 0 ? (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Asked (IST)</th>
                <th>Business</th>
                <th>What the caller asked</th>
                <th>Language</th>
                <th>Why</th>
                <th>Caller</th>
                <th>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {loaded.data.map((item) => (
                <tr key={item.escalation_id}>
                  <td className="mono">{dateTime(item.created_at)}</td>
                  <td>{item.tenant_name}</td>
                  <td style={{ whiteSpace: "normal", minWidth: 280, fontSize: 15 }} lang={item.caller_language}>
                    {item.question ?? <span className="faint">erased</span>}
                  </td>
                  <td className="muted">{language(item.caller_language)}</td>
                  <td>
                    {item.intent_category === "MODEL_DID_NOT_ANSWER" ? (
                      <Badge tone="bad">model did not answer</Badge>
                    ) : item.intent_category === "CALL_REFUSED_NO_BALANCE" ? (
                      <Badge tone="bad">not answered: no balance</Badge>
                    ) : item.intent_category === "CALL_ENDED_LOW_BALANCE" ? (
                      <Badge tone="bad">balance ran out mid-call</Badge>
                    ) : (
                      <Badge tone="warn">not in the facts</Badge>
                    )}
                  </td>
                  <td className="muted">
                    {item.caller_last4 ? <span className="mono">ending {item.caller_last4}</span> : source(item.direction)}
                  </td>
                  <td>
                    <div className="row" style={{ flexWrap: "wrap", justifyContent: "flex-end", gap: 8 }}>
                      <Link className="btn btn-small" href={`/calls/${item.call_id}`}>
                        Open call
                      </Link>
                      {open ? (
                        <>
                          <form action={replyAction} className="row" style={{ gap: 6 }}>
                            <input type="hidden" name="id" value={item.escalation_id} />
                            <input
                              name="reply_text"
                              className="input"
                              placeholder="Verified reply..."
                              style={{ minWidth: 160 }}
                              required
                            />
                            <label className="row" style={{ fontSize: 12, gap: 4 }}>
                              <input type="checkbox" name="save_to_fact_graph" defaultChecked />
                              Flag as fact
                            </label>
                            <label className="row" style={{ fontSize: 12, gap: 4 }}>
                              <input type="checkbox" name="schedule_callback" />
                              Flag for callback
                            </label>
                            <button className="btn btn-small btn-primary" type="submit">
                              Reply
                            </button>
                          </form>
                          <form action={close}>
                            <input type="hidden" name="id" value={item.escalation_id} />
                            <button className="btn btn-small" type="submit">
                              <Check size={13} weight="bold" />
                              Done
                            </button>
                          </form>
                        </>
                      ) : null}
                    </div>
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
