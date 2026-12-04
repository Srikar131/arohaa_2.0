import { ArrowLeft } from "@phosphor-icons/react/dist/ssr";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { CallReview } from "@/components/call-review";
import { attempt, Metric, PageHead, Problem, StatusBadge } from "@/components/ui";
import { BackendError, getCall } from "@/lib/backend";
import {
  clock,
  dateTime,
  duration,
  language,
  percent,
  rupees,
  rupeesFromSubpaise,
  source,
  waitTone,
} from "@/lib/format";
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

          <div className="panel">
            <div className="panel-head">
              <h2>What this call cost us</h2>
            </div>
            <div className="panel-body">
              {call.cogs ? (() => {
                const cogs = call.cogs;
                const actualMins = Math.max(cogs.call_duration_seconds, 1) / 60;
                const billedMins = Math.max(cogs.billed_pulses, 1) * 0.5;
                const costPerActualMinSub = cogs.total_cogs_subpaise / actualMins;
                const costPerBilledMinSub = cogs.total_cogs_subpaise / billedMins;
                const costInrPerActualMin = costPerActualMinSub / 1_000_000;
                return (
                  <dl className="kv">
                    <dt>Total cost</dt>
                    <dd className="mono">
                      <strong>{rupeesFromSubpaise(cogs.total_cogs_subpaise)}</strong>
                    </dd>
                    <dt>Cost / actual min</dt>
                    <dd className="mono">
                      <strong>{rupeesFromSubpaise(costPerActualMinSub)}/min</strong>
                    </dd>
                    <dt>Cost / billed min</dt>
                    <dd className="mono">{rupeesFromSubpaise(costPerBilledMinSub)}/min</dd>
                    <dt>Gross margin</dt>
                    <dd className="mono">{percent(cogs.gross_margin_percentage)}</dd>
                    <dt>Break-even price</dt>
                    <dd className="mono">₹{costInrPerActualMin.toFixed(2)}/min</dd>
                    <dt>50%-margin floor</dt>
                    <dd className="mono">₹{(costInrPerActualMin * 2).toFixed(2)}/min</dd>
                    <dt>Telco ({cogs.telco_pulses} pulse)</dt>
                    <dd className="mono">{rupeesFromSubpaise(cogs.telco_cost_subpaise)}</dd>
                    <dt>ASR ({cogs.asr_audio_seconds}s audio)</dt>
                    <dd className="mono">{rupeesFromSubpaise(cogs.asr_cost_subpaise)}</dd>
                    <dt>LLM ({cogs.llm_input_tokens_uncached}+{cogs.llm_input_tokens_cached}→{cogs.llm_output_tokens} tok)</dt>
                    <dd className="mono">{rupeesFromSubpaise(cogs.llm_cost_subpaise)}</dd>
                    <dt>TTS ({cogs.tts_characters} chars)</dt>
                    <dd className="mono">{rupeesFromSubpaise(cogs.tts_cost_subpaise)}</dd>
                    <dt>Infra ({cogs.infra_worker_seconds}s)</dt>
                    <dd className="mono">{rupeesFromSubpaise(cogs.infra_cost_subpaise)}</dd>
                    <dt>Rate card</dt>
                    <dd className="mono">{cogs.rate_card_version}</dd>
                  </dl>
                );
              })() : (
                <p className="muted" style={{ margin: 0 }}>
                  No cost was recorded for this call. It ran before cost tracking started, or it did not finish.
                </p>
              )}
            </div>
          </div>
        </aside>
      </div>
    </>
  );
}
