import {
  ArrowRight,
  BookOpenText,
  ChatCircleDots,
  CheckCircle,
  Phone,
  Question,
  Wallet,
  WarningCircle,
} from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { EmptyState, ErrorNotice, PageHeader, Panel, StatusPill, tryLoad } from "@/components/portal-ui";
import { type EscalationItem, listEscalations, replyEscalation } from "@/lib/customer-api";
import { formatPhone, formatRelativeIST, languageName } from "@/lib/format";

export const dynamic = "force-dynamic";

async function replyAction(form: FormData) {
  "use server";
  const escalationId = String(form.get("escalation_id") ?? "").trim();
  const replyText = String(form.get("owner_response_text") ?? "").trim();
  const promote = form.get("promote_to_fact_graph") === "on";
  if (!escalationId || !replyText) {
    redirect("/portal/escalations?error=Write%20what%20you%20told%20the%20caller%20first.");
  }
  let errMsg: string | null = null;
  try {
    await replyEscalation(escalationId, { owner_response_text: replyText, promote_to_fact_graph: promote });
  } catch (err) {
    errMsg = err instanceof Error ? err.message : "Could not save your answer.";
  }
  if (errMsg) {
    redirect(`/portal/escalations?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal/escalations");
  revalidatePath("/portal");
  redirect(`/portal/escalations?saved=1${promote ? "&flagged=1" : ""}`);
}

// What raised the item (apps/voice-orchestrator/call_log.py: needs_you and alert).
const KINDS: Record<string, { label: string; icon: "question" | "warn" | "wallet" }> = {
  UNVERIFIED_QUESTION: { label: "Not in your business knowledge", icon: "question" },
  MODEL_DID_NOT_ANSWER: { label: "Your employee could not answer in time", icon: "warn" },
  CALL_REFUSED_NO_BALANCE: { label: "Call missed, credits too low", icon: "wallet" },
  CALL_ENDED_LOW_BALANCE: { label: "Call cut short, credits ran out", icon: "wallet" },
};

function kindOf(item: EscalationItem) {
  return KINDS[item.intent_category] ?? { label: "Needs your attention", icon: "warn" as const };
}

function KindIcon({ icon }: { icon: "question" | "warn" | "wallet" }) {
  if (icon === "wallet") return <Wallet size={16} aria-hidden />;
  if (icon === "question") return <Question size={16} aria-hidden />;
  return <WarningCircle size={16} aria-hidden />;
}

export default async function CustomerEscalationsPage({
  searchParams,
}: {
  searchParams: Promise<{ view?: string; saved?: string; flagged?: string; error?: string }>;
}) {
  const { view = "waiting", saved, flagged, error } = await searchParams;
  const loaded = await tryLoad(() => listEscalations());
  const all = loaded.data ?? [];
  const waiting = all.filter((e) => e.status === "PENDING");
  const answered = all.filter((e) => e.status !== "PENDING");
  const shown = view === "answered" ? answered : view === "all" ? all : waiting;

  return (
    <>
      <PageHeader
        title="Needs you"
        subtitle="When a caller asks something your employee cannot confirm, it refuses to guess, promises a call back and puts the question here."
      />

      {error ? (
        <p className="notice" data-tone="bad" role="alert">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <span>{error}</span>
        </p>
      ) : null}
      {saved ? (
        <p className="notice" data-tone="ok">
          <CheckCircle size={18} weight="fill" aria-hidden />
          <span>
            Answer saved.
            {flagged ? (
              <>
                {" "}
                Add it to{" "}
                <Link href="/portal/knowledge" style={{ fontWeight: 600, textDecoration: "underline" }}>
                  Business knowledge
                </Link>{" "}
                so your employees can say it next time.
              </>
            ) : null}
          </span>
        </p>
      ) : null}

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}

      <div className="grid-main-aside">
        <div className="stack">
          {all.length > 0 ? (
            <div className="segmented" role="group" aria-label="Show" style={{ alignSelf: "start" }}>
              <Link href="/portal/escalations" aria-current={view === "waiting" ? "true" : undefined}>
                Waiting <span className="nav-count">{waiting.length}</span>
              </Link>
              <Link
                href="/portal/escalations?view=answered"
                aria-current={view === "answered" ? "true" : undefined}
              >
                Answered <span className="nav-count">{answered.length}</span>
              </Link>
              <Link href="/portal/escalations?view=all" aria-current={view === "all" ? "true" : undefined}>
                All
              </Link>
            </div>
          ) : null}

          {!loaded.error && shown.length === 0 ? (
            <EmptyState
              icon={<CheckCircle size={20} />}
              title={view === "answered" ? "Nothing answered yet" : all.length > 0 ? "You are all caught up" : "Nothing needs you"}
              detail={
                view === "answered"
                  ? "Questions you answer move here, so you can see what callers asked and what you told them."
                  : "Your employees answered everything from your business knowledge. Anything they cannot confirm will appear here."
              }
            />
          ) : null}

          {shown.map((item) => {
            const kind = kindOf(item);
            const isBalance = kind.icon === "wallet";
            const pending = item.status === "PENDING";
            return (
              <section key={item.escalation_id} className="panel">
                <div className="panel-head">
                  <div style={{ minWidth: 0 }}>
                    <div className="cluster" style={{ gap: 8, color: "var(--muted)", fontSize: 12.5 }}>
                      <KindIcon icon={kind.icon} />
                      <span>{kind.label}</span>
                      <span aria-hidden>·</span>
                      <span>{formatRelativeIST(item.created_at)}</span>
                    </div>
                    <p
                      style={{ margin: "8px 0 0", fontSize: 16, fontWeight: 600, lineHeight: 1.45 }}
                      lang={item.caller_language || undefined}
                    >
                      {isBalance
                        ? (item.unverified_question_summary ?? "A call was affected by your balance.")
                        : `“${item.unverified_question_summary ?? "The caller's question was not captured."}”`}
                    </p>
                    <p className="panel-sub" style={{ marginTop: 6 }}>
                      {item.caller_phone ? formatPhone(item.caller_phone) : "Number withheld"}
                      {item.caller_language ? ` · Spoke ${languageName(item.caller_language)}` : ""}
                    </p>
                  </div>
                  <StatusPill status={item.status} />
                </div>

                <div className="panel-body stack-sm">
                  {pending ? (
                    <>
                      <div className="cluster">
                        {item.caller_phone ? (
                          <a className="btn btn-sm btn-primary" href={`tel:${item.caller_phone}`}>
                            <Phone size={14} weight="fill" aria-hidden /> Call {formatPhone(item.caller_phone)}
                          </a>
                        ) : null}
                        {isBalance ? (
                          <Link className="btn btn-sm" href="/portal/billing">
                            <Wallet size={14} aria-hidden /> Add credits
                          </Link>
                        ) : null}
                        <Link className="btn btn-sm btn-ghost" href={`/portal/calls/${item.call_id}`}>
                          <ChatCircleDots size={14} aria-hidden /> Open the conversation
                        </Link>
                      </div>
                      <form action={replyAction} className="stack-sm">
                        <input type="hidden" name="escalation_id" value={item.escalation_id} />
                        <label className="field">
                          <span>{isBalance ? "Note" : "What you told the caller"}</span>
                          <textarea
                            className="textarea"
                            name="owner_response_text"
                            rows={2}
                            maxLength={2000}
                            required
                            placeholder={
                              isBalance
                                ? "Added credits and called them back."
                                : "Sunday consultations are 9 am to 1 pm and cost ₹500."
                            }
                          />
                        </label>
                        <div className="spread">
                          {!isBalance ? (
                            <label className="check">
                              <input type="checkbox" name="promote_to_fact_graph" defaultChecked />
                              <span>Flag this answer for my business knowledge</span>
                            </label>
                          ) : (
                            <span />
                          )}
                          <button className="btn btn-primary btn-sm" type="submit">
                            <CheckCircle size={14} weight="fill" aria-hidden /> Mark as answered
                          </button>
                        </div>
                      </form>
                    </>
                  ) : (
                    <>
                      <div className="inset" style={{ fontSize: 14 }}>
                        <div className="faint" style={{ fontSize: 12, marginBottom: 4 }}>
                          You answered
                        </div>
                        {item.owner_response_text ?? "Marked as handled."}
                      </div>
                      <div className="cluster" style={{ fontSize: 13 }}>
                        <Link className="btn btn-sm btn-ghost" href={`/portal/calls/${item.call_id}`}>
                          <ChatCircleDots size={14} aria-hidden /> Open the conversation
                        </Link>
                        {item.promoted_to_fact_graph ? (
                          <Link className="btn btn-sm btn-ghost" href="/portal/knowledge">
                            <BookOpenText size={14} aria-hidden /> Flagged for business knowledge. Add it
                            <ArrowRight size={13} aria-hidden />
                          </Link>
                        ) : null}
                      </div>
                    </>
                  )}
                </div>
              </section>
            );
          })}
        </div>

        <div className="stack">
          <Panel title="How this works">
            <ol className="steps" data-direction="vertical" style={{ margin: 0 }}>
              <li className="step">
                <span className="step-index">1</span>
                <span>
                  <strong>Your employee will not guess.</strong>
                  <span className="muted" style={{ display: "block", fontSize: 13 }}>
                    If a price, timing or policy is not in your business knowledge, it tells the caller someone will call back.
                  </span>
                </span>
              </li>
              <li className="step">
                <span className="step-index">2</span>
                <span>
                  <strong>You call them back.</strong>
                  <span className="muted" style={{ display: "block", fontSize: 13 }}>
                    Then note what you said here, so the question is closed and your team can see it.
                  </span>
                </span>
              </li>
              <li className="step">
                <span className="step-index">3</span>
                <span>
                  <strong>Teach it once.</strong>
                  <span className="muted" style={{ display: "block", fontSize: 13 }}>
                    Add the answer to your business knowledge and every employee can say it on the next call.
                  </span>
                </span>
              </li>
            </ol>
          </Panel>
          <Link className="btn" href="/portal/knowledge">
            <BookOpenText size={16} aria-hidden /> Open Business knowledge
          </Link>
        </div>
      </div>
    </>
  );
}
