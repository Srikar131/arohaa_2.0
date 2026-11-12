import { SpeakerHigh } from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";

import { Badge, StatusBadge } from "@/components/ui";
import { clock, dateTime, duration, language, shortModel, source, waitTone } from "@/lib/format";
import type { Call } from "@/lib/types";

export function CallsTable({ calls }: { calls: Call[] }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>Started (IST)</th>
            <th>Tenant</th>
            <th>Source</th>
            <th>Outcome</th>
            <th className="num">Length</th>
            <th className="num">Turns</th>
            <th>Spoken in</th>
            <th className="num">Wait P50</th>
            <th className="num">Wait P95</th>
            <th className="num">Safe script</th>
            <th>Model, listening for</th>
            <th>
              <span className="sr-only">Recording</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {calls.map((call) => {
            const href = `/calls/${call.call_id}`;
            return (
              <tr key={call.call_id} className="row-link">
                <td>
                  <Link className="cell-link mono" href={href}>
                    {dateTime(call.started_at)}
                  </Link>
                </td>
                <td>{call.tenant_name}</td>
                <td className="muted">{source(call.direction)}</td>
                <td>
                  <StatusBadge status={call.call_status} />
                </td>
                <td className="num">{clock(call.duration_seconds)}</td>
                <td className="num">{call.turns}</td>
                <td>{call.detected_languages.map(language).join(", ") || <span className="faint">none heard</span>}</td>
                <td className="num">
                  {call.p50_turn_latency_ms === null ? (
                    <span className="faint">n/a</span>
                  ) : (
                    <Badge tone={waitTone(call.p50_turn_latency_ms)}>{duration(call.p50_turn_latency_ms)}</Badge>
                  )}
                </td>
                <td className="num">{duration(call.p95_turn_latency_ms)}</td>
                <td className="num">{call.zero_guess_intercepts}</td>
                <td className="mono muted">
                  {call.engine ? `${shortModel(call.engine.llm_model)}, ${call.engine.asr_language}` : ""}
                </td>
                <td>
                  {call.has_recording ? (
                    <SpeakerHigh size={15} className="muted" aria-label="Has a recording" />
                  ) : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
