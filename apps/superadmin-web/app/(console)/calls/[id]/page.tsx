import { ArrowLeft } from "@phosphor-icons/react/dist/ssr";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { CallReview } from "@/components/call-review";
import { attempt, Metric, PageHead, Problem, StatusBadge } from "@/components/ui";
import { BackendError, getCall } from "@/lib/backend";
import { clock, dateTime, duration, language, rupees, source, waitTone } from "@/lib/format";
import type { EndedEntry } from "@/lib/types";

export const metadata: Metadata = { title: "Call" };
export const dynamic = "force-dynamic";

export default async function CallPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^[0-9a-f-]{36}$/i.test(id)) notFound();
  const loaded = await attempt(() => getCall(id));
  if (loaded.error instanceof BackendError && loaded.error.status === 404) notFound();
  const call = loaded.data;
  const back = (
    <Link className="btn btn-quiet btn-small" href="/calls" style={{ marginBottom: 10, marginLeft: -8 }}>
      <ArrowLeft size={14} />
      Calls
    </Link>
  );
  if (!call) {
    return (
      <>
        {back}
        <Problem error={loaded.error} />
      </>
    );
  }
  const ended = call.transcript.find(
    (entry): entry is EndedEntry => entry.speaker === "system" && entry.kind === "ENDED",
  );
  const engine = call.engine;

  return (
    <>
      {back}
      <PageHead
        title={`${call.tenant_name}, ${dateTime(call.started_at)}`}
        lead={`${source(call.direction)}${call.caller_last4 ? `, caller ending ${call.caller_last4}` : ""}`}
      >
        <StatusBadge status={call.call_status} />
      </PageHead>

      <dl className="metrics">
        <Metric label="Length" value={clock(call.duration_seconds)} />
        <Metric label="Turns" value={String(call.turns)} />
        <Metric
          label="Caller wait, P50"
          value={duration(call.p50_turn_latency_ms)}
          tone={waitTone(call.p50_turn_latency_ms)}
        />
        <Metric label="Caller wait, P95" value={duration(call.p95_turn_latency_ms)} />
        <Metric
          label="Safe-script turns"
          value={String(call.zero_guess_intercepts)}
          tone={call.zero_guess_intercepts > 0 ? "warn" : undefined}
        />
        <Metric
          label="Billed"
          value={rupees(call.charged_amount_paise)}
          note={call.settled_at ? `${call.billed_pulses} pulses` : "Not settled yet"}
        />
      </dl>

      <div className="split split-right section">
        <CallReview callId={call.call_id} entries={call.transcript} hasRecording={call.has_recording} />
        <aside className="stack">
          <div className="panel">
            <div className="panel-head">
              <h2>Engines on this call</h2>
            </div>
            <div className="panel-body">
              {engine ? (
                <dl className="kv">
                  <dt>Model</dt>
                  <dd className="mono">{engine.llm_model}</dd>
                  <dt>Speech to text</dt>
                  <dd className="mono">{engine.asr_model}</dd>
                  <dt>Listening for</dt>
                  <dd>
                    {language(engine.asr_language)}
                    {engine.asr_language === "auto" && !engine.redetect_language ? ", first sentence only" : ""}
                  </dd>
                  <dt>End of speech</dt>
                  <dd className="mono">{engine.silence_ms} ms silence</dd>
                  <dt>Interruption</dt>
                  <dd>{engine.barge_in === undefined ? "not built yet" : engine.barge_in ? "on" : "off"}</dd>
                  <dt>Voice engine</dt>
                  <dd className="mono">
                    {engine.tts_engine ?? "sarvam"}, {engine.tts_model}
                  </dd>
                  {Object.entries(engine.voices).map(([code, voice]) => (
                    <div key={code} style={{ display: "contents" }}>
                      <dt>{language(code)} voice</dt>
                      <dd className="mono">{voice}</dd>
                    </div>
                  ))}
                </dl>
              ) : (
                <p className="muted">Not recorded for this call.</p>
              )}
            </div>
          </div>
          <div className="panel">
            <div className="panel-head">
              <h2>Record</h2>
            </div>
            <div className="panel-body">
              <dl className="kv">
                <dt>Started</dt>
                <dd className="mono">{dateTime(call.started_at)}</dd>
                <dt>Ended</dt>
                <dd className="mono">{dateTime(call.ended_at) || "still open"}</dd>
                <dt>How it ended</dt>
                <dd>{ended?.reason ?? "not recorded"}</dd>
                <dt>Route</dt>
                <dd className="mono">{call.route}</dd>
                <dt>Call id</dt>
                <dd className="mono" style={{ fontSize: 12 }}>
                  {call.call_id}
                </dd>
              </dl>
            </div>
          </div>
        </aside>
      </div>
    </>
  );
}
