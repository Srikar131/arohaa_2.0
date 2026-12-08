"use client";

import { useRouter } from "next/navigation";
import { useActionState, useState } from "react";
import { useFormStatus } from "react-dom";

import { dateTime } from "@/lib/format";

/** What the reply action reports back: a problem to fix, or what the reply set off. */
export interface ReplyResult {
  error?: string;
  /** What was typed, so a refused reply keeps it. */
  text?: string;
  topic?: string;
  done?: boolean;
  askedFact?: boolean;
  factVersion?: number | null;
  factReason?: string | null;
  askedCallback?: boolean;
  callbackAt?: string | null;
  callbackReason?: string | null;
}

/**
 * Reply to one open question. The list is not refreshed on save, so the result stays in the
 * row until the operator refreshes it.
 */
export function EscalationReplyForm({
  action,
  id,
}: {
  action: (prev: ReplyResult, form: FormData) => Promise<ReplyResult>;
  id: string;
}) {
  const router = useRouter();
  const [state, formAction] = useActionState(action, {});
  const [saveFact, setSaveFact] = useState(true);
  const [callBack, setCallBack] = useState(false);

  if (state.done) {
    return (
      <div className="stack" style={{ gap: 4, fontSize: 12.5, maxWidth: 360, whiteSpace: "normal" }} role="status">
        <span>
          <span className="badge" data-tone="ok">
            replied
          </span>
        </span>
        {state.askedFact ? (
          state.factVersion != null ? (
            <span>Saved as a fact in knowledge version {state.factVersion}.</span>
          ) : (
            <span style={{ color: "var(--warn)" }}>Fact not saved. {state.factReason ?? ""}</span>
          )
        ) : null}
        {state.askedCallback ? (
          state.callbackAt ? (
            <span>Call back queued from {dateTime(state.callbackAt)} IST, inside 09:00 to 21:00.</span>
          ) : (
            <span style={{ color: "var(--warn)" }}>No call back. {state.callbackReason ?? ""}</span>
          )
        ) : null}
        <span>
          <button type="button" className="btn btn-small" onClick={() => router.refresh()}>
            Refresh list
          </button>
        </span>
      </div>
    );
  }

  return (
    <form action={formAction} className="row" style={{ gap: 6, flexWrap: "wrap", justifyContent: "flex-end" }}>
      <input type="hidden" name="id" value={id} />
      <input
        name="reply_text"
        className="input"
        placeholder="Verified reply..."
        style={{ minWidth: 160 }}
        required
        defaultValue={state.text}
      />
      {saveFact ? (
        <input
          name="fact_topic"
          className="input"
          placeholder="Topic (optional)"
          title="What the fact is about, in English letters. Needed when the question is not in English letters."
          maxLength={80}
          style={{ width: 130 }}
          defaultValue={state.topic}
        />
      ) : null}
      <label className="row" style={{ fontSize: 12, gap: 4 }}>
        <input
          type="checkbox"
          name="save_to_fact_graph"
          checked={saveFact}
          onChange={(event) => {
            setSaveFact(event.target.checked);
            if (!event.target.checked) setCallBack(false);
          }}
        />
        Save as fact
      </label>
      <label
        className="row"
        style={{ fontSize: 12, gap: 4 }}
        title={saveFact ? undefined : "A call back needs the reply saved as a fact."}
      >
        <input
          type="checkbox"
          name="schedule_callback"
          checked={callBack}
          disabled={!saveFact}
          onChange={(event) => setCallBack(event.target.checked)}
        />
        Call back
      </label>
      <ReplyButton />
      {state.error ? (
        <span role="alert" style={{ flexBasis: "100%", textAlign: "right", fontSize: 12, color: "var(--bad)" }}>
          {state.error}
        </span>
      ) : null}
    </form>
  );
}

function ReplyButton() {
  const { pending } = useFormStatus();
  return (
    <button className="btn btn-small btn-primary" type="submit" disabled={pending} aria-busy={pending || undefined}>
      {pending ? "Replying..." : "Reply"}
    </button>
  );
}
