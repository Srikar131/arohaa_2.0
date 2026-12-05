"use client";

import { BookOpenText, CheckCircle, PhoneOutgoing, WarningCircle } from "@phosphor-icons/react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useActionState, useState } from "react";

import { SubmitButton } from "@/components/submit-button";
import { formatDateTimeIST } from "@/lib/format";

/** What the reply action reports back: a problem to fix, or what the saved reply set off. */
export interface ReplyOutcome {
  error?: string;
  /** What the owner typed, so a refused reply keeps it. */
  values?: { text: string; topic: string };
  done?: boolean;
  askedFact?: boolean;
  factVersion?: number | null;
  factReason?: string | null;
  askedCallback?: boolean;
  callbackAt?: string | null;
  callbackReason?: string | null;
}

const LINK_STYLE = { fontWeight: 600, textDecoration: "underline" } as const;

/**
 * The owner's answer to one Needs you item. The page does not refresh on save, so what the
 * reply set off stays in view until the owner moves on.
 */
export function NeedsYouReplyForm({
  action,
  escalationId,
  isAlert,
  callerLabel,
}: {
  action: (prev: ReplyOutcome, form: FormData) => Promise<ReplyOutcome>;
  escalationId: string;
  /** A balance alert has no answer to save and nobody to call back with one. */
  isAlert: boolean;
  /** The caller's number as shown, when it was kept. Without it there is no call back. */
  callerLabel: string | null;
}) {
  const router = useRouter();
  const [state, formAction] = useActionState(action, {});
  const [saveFact, setSaveFact] = useState(!isAlert);
  const [callBack, setCallBack] = useState(false);

  if (state.done) {
    return (
      <div className="stack-sm" role="status">
        <p className="notice" data-tone="ok">
          <CheckCircle size={18} weight="fill" aria-hidden />
          <span>Answer saved. This question is closed.</span>
        </p>
        {state.askedFact ? (
          state.factVersion != null ? (
            <p className="notice" data-tone="ok">
              <BookOpenText size={18} aria-hidden />
              <span>
                Saved to your business knowledge as version {state.factVersion}. Every employee can say it from
                the next call.{" "}
                <Link href="/portal/knowledge" style={LINK_STYLE}>
                  Open Business knowledge
                </Link>
              </span>
            </p>
          ) : (
            <p className="notice" data-tone="warn">
              <WarningCircle size={18} weight="fill" aria-hidden />
              <span>
                Not saved as a fact. {state.factReason ?? ""}{" "}
                <Link href="/portal/knowledge" style={LINK_STYLE}>
                  Add it in Business knowledge
                </Link>
              </span>
            </p>
          )
        ) : null}
        {state.askedCallback ? (
          state.callbackAt ? (
            <p className="notice" data-tone="ok">
              <PhoneOutgoing size={18} aria-hidden />
              <span>
                Call back queued. Your employee rings them from {formatDateTimeIST(state.callbackAt)}, only between
                9 am and 9 pm.
              </span>
            </p>
          ) : (
            <p className="notice" data-tone="warn">
              <WarningCircle size={18} weight="fill" aria-hidden />
              <span>No call back. {state.callbackReason ?? ""}</span>
            </p>
          )
        ) : null}
        <div className="cluster" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn btn-sm" onClick={() => router.refresh()}>
            Done
          </button>
        </div>
      </div>
    );
  }

  return (
    <form action={formAction} className="stack-sm">
      <input type="hidden" name="escalation_id" value={escalationId} />
      {state.error ? (
        <p className="notice" data-tone="bad" role="alert">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <span>{state.error}</span>
        </p>
      ) : null}
      <label className="field">
        <span>{isAlert ? "Note" : "Your answer"}</span>
        <textarea
          className="textarea"
          name="owner_response_text"
          rows={2}
          maxLength={2000}
          required
          defaultValue={state.values?.text}
          placeholder={isAlert ? "Added credits and called them back." : "Yes, we accept gift vouchers at every branch."}
        />
        {!isAlert ? (
          <small>
            Saved as a fact, your employees say these exact words. Prices, timings and other numbers are only said
            from Business knowledge, so add those there.
          </small>
        ) : null}
      </label>
      {!isAlert ? (
        <>
          <label className="check">
            <input
              type="checkbox"
              name="promote_to_fact_graph"
              checked={saveFact}
              onChange={(event) => {
                setSaveFact(event.target.checked);
                if (!event.target.checked) setCallBack(false);
              }}
            />
            <span>Save as a fact, so every employee can say it from the next call</span>
          </label>
          {saveFact ? (
            <label className="field">
              <span>Topic, in English letters (optional)</span>
              <input
                className="input"
                name="fact_topic"
                maxLength={80}
                placeholder="gift vouchers"
                defaultValue={state.values?.topic}
              />
              <small>
                Arohha names the fact from the caller&apos;s question. Name it yourself if they did not ask in English
                letters.
              </small>
            </label>
          ) : null}
          {callerLabel ? (
            <label className="check">
              <input
                type="checkbox"
                name="schedule_callback"
                checked={callBack}
                disabled={!saveFact}
                onChange={(event) => setCallBack(event.target.checked)}
              />
              <span>
                Have your employee call {callerLabel} back with this answer, between 9 am and 9 pm
                {!saveFact ? (
                  <small className="field-hint" style={{ display: "block" }}>
                    Needs the answer saved as a fact, so it can be said on the call.
                  </small>
                ) : null}
              </span>
            </label>
          ) : null}
        </>
      ) : null}
      <div className="cluster" style={{ justifyContent: "flex-end" }}>
        <SubmitButton className="btn btn-primary btn-sm" pendingLabel="Saving...">
          <CheckCircle size={14} weight="fill" aria-hidden /> Save answer
        </SubmitButton>
      </div>
    </form>
  );
}
