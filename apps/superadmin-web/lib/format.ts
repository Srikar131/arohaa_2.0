/** How the Control Room writes times, durations, languages and states. India time throughout. */

export type Tone = "ok" | "warn" | "bad" | "accent" | "neutral";

/** Milestone 1's working target for the caller's wait: P50 under 1.2 s (FR-20). */
export const WAIT_TARGET_MS = 1200;

const IST_DATE = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

const IST_DAY = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  day: "numeric",
  month: "short",
  year: "numeric",
});

export function dateTime(iso: string | null): string {
  return iso ? IST_DATE.format(new Date(iso)) : "";
}

export function day(iso: string | null): string {
  return iso ? IST_DAY.format(new Date(iso)) : "";
}

/** 75 -> "1:15". */
export function clock(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

/** 840 -> "840 ms", 1956 -> "1.96 s". */
export function duration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "n/a";
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(2)} s`;
}

export function waitTone(ms: number | null | undefined): Tone {
  if (ms === null || ms === undefined) return "neutral";
  if (ms <= WAIT_TARGET_MS) return "ok";
  return ms <= WAIT_TARGET_MS * 1.75 ? "warn" : "bad";
}

const LANGUAGES: Record<string, string> = {
  "te-IN": "Telugu",
  "hi-IN": "Hindi",
  "en-IN": "English",
  auto: "Auto-detect",
};

export function language(code: string): string {
  return LANGUAGES[code] ?? code;
}

const STATUSES: Record<string, { label: string; tone: Tone }> = {
  IN_PROGRESS: { label: "In progress", tone: "accent" },
  COMPLETED_RESOLVED: { label: "Answered", tone: "ok" },
  ESCALATED_NEEDS_YOU: { label: "Needs you", tone: "warn" },
  FAILED: { label: "Failed", tone: "bad" },
  BYPASSED_TO_HUMAN: { label: "Sent to a person", tone: "warn" },
  NO_ANSWER: { label: "No answer", tone: "neutral" },
  RINGING: { label: "Ringing", tone: "accent" },
  REJECTED_INSUFFICIENT_FUNDS: { label: "No balance", tone: "bad" },
  ENDED_LOW_BALANCE: { label: "Balance ran out", tone: "bad" },
  BLOCKED_BY_COMPLIANCE: { label: "Blocked", tone: "bad" },
  QUEUED_COMPLIANCE_VERIFIED: { label: "Queued", tone: "neutral" },
  MISSED_1601_WA_SENT: { label: "Missed", tone: "neutral" },
};

export const CALL_STATUS_OPTIONS = Object.entries(STATUSES).map(([value, { label }]) => ({ value, label }));

export function callStatus(status: string): { label: string; tone: Tone } {
  return STATUSES[status] ?? { label: status, tone: "neutral" };
}

const LEAD_STATUSES: Record<string, { label: string; tone: Tone }> = {
  PENDING: { label: "Waiting to be rung", tone: "accent" },
  DIALLED: { label: "Ringing now", tone: "accent" },
  ANSWERED: { label: "Spoken to", tone: "ok" },
  NOT_ANSWERED: { label: "No answer", tone: "warn" },
  FAILED: { label: "Failed", tone: "bad" },
  COMPLIANCE_BLOCKED: { label: "Blocked", tone: "bad" },
};

export function leadStatus(status: string): { label: string; tone: Tone } {
  return LEAD_STATUSES[status] ?? { label: status, tone: "neutral" };
}

export function source(direction: string): string {
  if (direction === "WEBRTC_SIM") return "Browser test";
  return direction === "INBOUND" ? "Phone, inbound" : "Phone, outbound";
}

const REASONS: Record<string, string> = {
  LLM_FAILED: "The model did not answer in time",
  EMPTY_ANSWER: "The model returned nothing",
};

/** A verifier or turn-loop reason code in plain words. Unknown codes are shown as they are. */
export function reason(code: string): string {
  return REASONS[code] ?? code.replaceAll("_", " ").toLowerCase();
}

export function rupees(paise: number): string {
  return `₹${(paise / 100).toFixed(2)}`;
}

/** 1 paisa = 10,000 subpaise (10^6 subpaise = ₹1). Shows 4 decimals for exact internal COGS. */
export function rupeesFromSubpaise(subpaise: number): string {
  const safe = Number.isFinite(subpaise) ? subpaise : 0;
  return `₹${(safe / 1_000_000).toFixed(4)}`;
}

export function percent(value: number): string {
  const safe = Number.isFinite(value) ? value : 0;
  return `${safe.toFixed(2)}%`;
}

export function shortModel(model: string): string {
  return model.replace(/^gemini-/, "").replace(/^saaras:/, "");
}
