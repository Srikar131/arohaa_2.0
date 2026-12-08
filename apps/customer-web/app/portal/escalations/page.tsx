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

import { NeedsYouReplyForm, type ReplyOutcome } from "@/components/needs-you-reply-form";
import { EmptyState, ErrorNotice, PageHeader, Panel, StatusPill, tryLoad } from "@/components/portal-ui";
import { CustomerApiError, type EscalationItem, listEscalations, replyEscalation } from "@/lib/customer-api";
import { formatPhone, formatRelativeIST, languageName } from "@/lib/format";

export const dynamic = "force-dynamic";

/**
 * Saves the owner's answer and reports what it set off. It does not revalidate: that would
 * re-render the list at once and move the answered card away before the owner reads the result.
 */
async function replyAction(_prev: ReplyOutcome, form: FormData): Promise<ReplyOutcome> {
  "use server";
  const escalationId = String(form.get("escalation_id") ?? "").trim();
  const text = String(form.get("owner_response_text") ?? "").trim();
  const topic = String(form.get("fact_topic") ?? "").trim();
  const saveFact = form.get("promote_to_fact_graph") === "on";
  const callBack = saveFact && form.get("schedule_callback") === "on";
  const values = { text, topic };
  if (!/^[0-9a-f-]{36}$/i.test(escalationId)) {
    return { error: "This question could not be found. Reload the page and try again.", values };
  }
  if (!text) return { error: "Write your answer first.", values };
  // The gateway refuses a saved fact with a number in it and still closes the question, so the
  // owner would lose the chance to fix it. Catch the common case here, before anything is saved.
  if (saveFact && /\d/.test(text)) {
    return {
      error:
        "A saved fact cannot contain numbers. Prices, timings and other numbers are only said from your business knowledge. Remove the number, or untick Save as a fact.",
      values,
    };
  }
  try {
    const result = await replyEscalation(escalationId, {
      owner_response_text: text,
      promote_to_fact_graph: saveFact,
      schedule_callback: callBack,
      ...(saveFact && topic ? { fact_topic: topic } : {}),
    });
    return {
      done: true,
      askedFact: saveFact,
      factVersion: result.fact?.version_number ?? null,
      factReason: result.fact_not_saved_reason ?? null,
      askedCallback: callBack,
      callbackAt: result.callback?.next_attempt_at ?? null,
      callbackReason: result.callback_not_scheduled_reason ?? null,
    };
  } catch (err) {
    if (err instanceof CustomerApiError && err.status === 404) {
      return { error: "This question was already answered or closed. Reload the page to see it.", values };
    }
    if (err instanceof CustomerApiError && err.status === 422) {
      return { error: "Check your answer and the topic, then try again.", values };
    }
    console.error("Needs you reply failed", err);
    return { error: "Your answer could not be saved right now. Try again in a minute.", values };
  }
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
  searchParams: Promise<{ view?: string }>;
}) {
  const { view = "waiting" } = await searchParams;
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
                      <NeedsYouReplyForm
                        action={replyAction}
                        escalationId={item.escalation_id}
                        isAlert={isBalance}
                        callerLabel={item.caller_phone ? formatPhone(item.caller_phone) : null}
                      />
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
                            <BookOpenText size={14} aria-hidden /> Saved to business knowledge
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
                  <strong>You answer it here, once.</strong>
                  <span className="muted" style={{ display: "block", fontSize: 13 }}>
                    Save the answer as a fact and every employee can say it from the next call. Prices, timings and
                    other numbers go in Business knowledge.
                  </span>
                </span>
              </li>
              <li className="step">
                <span className="step-index">3</span>
                <span>
                  <strong>The caller hears back.</strong>
                  <span className="muted" style={{ display: "block", fontSize: 13 }}>
                    Have your employee call them back with your answer between 9 am and 9 pm, or call them yourself.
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
