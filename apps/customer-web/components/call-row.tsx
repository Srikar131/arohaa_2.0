import { Browser, PhoneIncoming, PhoneOutgoing } from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";

import { StatusPill } from "@/components/portal-ui";
import type { CustomerCallSummary } from "@/lib/customer-api";
import {
  formatDuration,
  formatPhone,
  formatRelativeIST,
  formatRupeesFromPaise,
  formatTimeIST,
  languageName,
  outcomeLabel,
} from "@/lib/format";

/** One call in a list: who, which employee, how long, what came of it. Used on Home and Conversations. */
export function CallRow({
  call,
  employee,
  time = "relative",
}: {
  call: CustomerCallSummary;
  employee?: string | null;
  time?: "relative" | "clock";
}) {
  const direction = (call.direction ?? "").toUpperCase();
  const who = employee || "your employee";
  const title = direction === "WEBRTC_SIM" ? "Test from your browser" : formatPhone(call.caller_e164);
  const relation =
    direction === "INBOUND" ? `called ${who}` : direction === "OUTBOUND" ? `called by ${who}` : `with ${who}`;
  const facts = [
    formatDuration(call.duration_seconds),
    call.detected_languages.length > 0 ? call.detected_languages.map((l) => languageName(l)).join(", ") : null,
    call.charged_amount_paise > 0 ? formatRupeesFromPaise(call.charged_amount_paise) : null,
    outcomeLabel(call.structured_extraction?.outcome),
  ].filter(Boolean);

  return (
    <Link className="list-row" href={`/portal/calls/${call.call_id}`}>
      <span className="glyph" aria-hidden>
        {direction === "INBOUND" ? (
          <PhoneIncoming size={16} />
        ) : direction === "WEBRTC_SIM" ? (
          <Browser size={16} />
        ) : (
          <PhoneOutgoing size={16} />
        )}
      </span>
      <span className="list-row-main">
        <span className="list-row-title">
          <span className="tabular">{title}</span>
          <span className="muted" style={{ fontWeight: 400 }}>
            {" "}
            · {relation}
          </span>
        </span>
        <span className="list-row-sub">{facts.join(" · ")}</span>
      </span>
      <span className="list-row-meta">
        <StatusPill status={call.call_status} />
        <span className="tabular">
          {time === "clock" ? formatTimeIST(call.started_at) : formatRelativeIST(call.started_at)}
        </span>
      </span>
    </Link>
  );
}
