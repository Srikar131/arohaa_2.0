export type BadgeTone = "ok" | "warn" | "bad" | "neutral";

export function formatRupeesFromPaise(
  paise: number | null | undefined,
): string {
  const safe = typeof paise === "number" && Number.isFinite(paise) ? paise : 0;
  const rupees = safe / 100;
  return `₹${rupees.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** Whole rupees for headline figures where paise add noise, e.g. "₹1,240". */
export function formatRupeesShort(paise: number | null | undefined): string {
  const safe = typeof paise === "number" && Number.isFinite(paise) ? paise : 0;
  return `₹${Math.round(safe / 100).toLocaleString("en-IN")}`;
}

export function formatDuration(seconds: number | null | undefined): string {
  const safe =
    typeof seconds === "number" && Number.isFinite(seconds)
      ? Math.max(0, Math.round(seconds))
      : 0;
  const mins = Math.floor(safe / 60);
  const rem = safe % 60;
  return mins > 0 ? `${mins}m ${rem}s` : `${rem}s`;
}

export function formatDateTimeIST(iso: string | null | undefined): string {
  if (!iso) return "Not yet";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** "4 min ago", "3 h ago", "2 days ago", falling back to the IST date for anything older than a week. */
export function formatRelativeIST(
  iso: string | null | undefined,
  now: Date = new Date(),
): string {
  if (!iso) return "Not yet";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  const seconds = Math.round((now.getTime() - dt.getTime()) / 1000);
  if (seconds < 0) return formatDateTimeIST(iso);
  if (seconds < 60) return "Just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.floor(hours / 24);
  if (days < 7) return days === 1 ? "Yesterday" : `${days} days ago`;
  return formatDateTimeIST(iso);
}

/** Relative time that reads well mid-sentence: "added just now", "last used yesterday", "updated 3 Dec". */
export function relativeLower(
  iso: string | null | undefined,
  now: Date = new Date(),
): string {
  const rel = formatRelativeIST(iso, now);
  return rel === "Just now" || rel === "Yesterday" || rel === "Not yet"
    ? rel.toLowerCase()
    : rel;
}

/** "Today", "Yesterday", or a short IST date such as "Mon, 2 Dec", for grouping lists by day. */
export function formatDayIST(
  iso: string | null | undefined,
  now: Date = new Date(),
): string {
  if (!iso) return "Undated";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "Undated";
  const key = (d: Date) =>
    d.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  if (key(dt) === key(now)) return "Today";
  if (key(dt) === key(new Date(now.getTime() - 86_400_000))) return "Yesterday";
  return dt.toLocaleDateString("en-IN", {
    timeZone: "Asia/Kolkata",
    weekday: "short",
    day: "numeric",
    month: "short",
  });
}

/** Clock time in IST, e.g. "4:05 pm". */
export function formatTimeIST(iso: string | null | undefined): string {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "";
  return dt.toLocaleTimeString("en-IN", {
    timeZone: "Asia/Kolkata",
    hour: "numeric",
    minute: "2-digit",
  });
}

/** Call direction as a caller would say it. WEBRTC_SIM is a test from the browser. */
export function directionLabel(direction: string | null | undefined): string {
  switch (direction) {
    case "INBOUND":
      return "Incoming";
    case "OUTBOUND":
      return "Outgoing";
    case "WEBRTC_SIM":
      return "Browser test";
    default:
      return direction ? humanizeStatus(direction) : "Call";
  }
}

/** Groups an Indian mobile for reading: +91 98765 43210. Other numbers are returned unchanged. */
export function formatPhone(e164: string | null | undefined): string {
  if (!e164) return "Withheld";
  const match = /^\+91(\d{5})(\d{5})$/.exec(e164);
  return match ? `+91 ${match[1]} ${match[2]}` : e164;
}

/** Morning, afternoon or evening in India, for the workspace greeting. */
export function greetingIST(now: Date = new Date()): string {
  const hour = Number(
    now.toLocaleString("en-IN", {
      timeZone: "Asia/Kolkata",
      hour: "2-digit",
      hour12: false,
    }),
  );
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

export function statusTone(status: string): BadgeTone {
  switch (status) {
    case "COMPLETED_RESOLVED":
    case "ACTIVE":
    case "CONNECTED":
    case "CAPTURED":
    case "OWNER_REPLIED":
    case "AUTO_CALLBACK_COMPLETED":
    case "VERIFIED":
    case "ISSUED":
    case "RUNNING":
    case "COMPLETED":
    case "HEALTHY":
      return "ok";
    case "ESCALATED_NEEDS_YOU":
    case "MISSED_1601_WA_SENT":
    case "MISSED_SERVICE_CALL":
    case "PENDING":
    case "PREFLIGHT_VERIFIED":
    case "DRAFT":
    case "NO_ANSWER":
    case "ENDED_LOW_BALANCE":
      return "warn";
    case "FAILED":
    case "BLOCKED_BY_COMPLIANCE":
    case "REJECTED_INSUFFICIENT_FUNDS":
    case "ERROR":
    case "SUSPENDED":
    case "REJECTED":
      return "bad";
    default:
      return "neutral";
  }
}

const STATUS_LABELS: Record<string, string> = {
  COMPLETED_RESOLVED: "Resolved",
  ESCALATED_NEEDS_YOU: "Needs you",
  MISSED_1601_WA_SENT: "Missed, WhatsApp sent",
  MISSED_SERVICE_CALL: "Missed",
  AUTO_CALLBACK_COMPLETED: "Called back",
  BLOCKED_BY_COMPLIANCE: "Blocked by compliance",
  REJECTED_INSUFFICIENT_FUNDS: "Out of credits",
  OWNER_REPLIED: "You replied",
  IN_PROGRESS: "In progress",
  NO_ANSWER: "No answer",
  PREFLIGHT_VERIFIED: "Checks passed",
  DIALLED: "Called",
  QUEUED_COMPLIANCE_VERIFIED: "Queued",
  RINGING: "Ringing",
  BYPASSED_TO_HUMAN: "Passed to your team",
  ENDED_LOW_BALANCE: "Ended, credits ran low",
  FAILED: "Failed",
};

/** Plain-language status for people, e.g. "ESCALATED_NEEDS_YOU" becomes "Needs you". */
export function humanizeStatus(status: string): string {
  const known = STATUS_LABELS[status];
  if (known) return known;
  const words = status.toLowerCase().replaceAll("_", " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : status;
}

/** Language codes to names a business owner recognises. */
export function languageName(code: string | null | undefined): string {
  switch ((code ?? "").slice(0, 2)) {
    case "te":
      return "Telugu";
    case "hi":
      return "Hindi";
    case "en":
      return "English";
    case "ta":
      return "Tamil";
    case "kn":
      return "Kannada";
    case "ml":
      return "Malayalam";
    case "mr":
      return "Marathi";
    case "bn":
      return "Bengali";
    default:
      return code || "Unknown";
  }
}

export type OutcomeTone = "ok" | "warn" | "bad" | "accent" | "neutral";

// The outcomes the post-call extractor writes (apps/voice-orchestrator/agents/post_call.py), in the
// words a business owner would use.
const OUTCOME_LABELS: Record<string, { label: string; tone: OutcomeTone }> = {
  APPOINTMENT_BOOKED: { label: "Appointment booked", tone: "ok" },
  QUALIFIED_HOT: { label: "Hot lead", tone: "ok" },
  RESOLVED_ENQUIRY: { label: "Question answered", tone: "ok" },
  QUALIFIED_WARM: { label: "Warm lead", tone: "accent" },
  CALLBACK_SCHEDULED: { label: "Callback booked", tone: "accent" },
  NEEDS_HUMAN_FOLLOWUP: { label: "Needs your follow-up", tone: "warn" },
  NOT_INTERESTED: { label: "Not interested", tone: "neutral" },
  VOICEMAIL_OR_NO_ANSWER: { label: "No conversation", tone: "neutral" },
  NO_ANSWER: { label: "No answer", tone: "neutral" },
  WRONG_NUMBER: { label: "Wrong number", tone: "neutral" },
  DO_NOT_CALL: { label: "Do not call", tone: "bad" },
};

/** "Hot lead", "Callback booked" and so on, or null when no outcome was recorded. */
export function outcomeLabel(outcome: unknown): string | null {
  if (typeof outcome !== "string" || !outcome) return null;
  return (
    OUTCOME_LABELS[outcome.toUpperCase()]?.label ??
    humanizeStatus(outcome.toUpperCase())
  );
}

export function outcomeTone(outcome: unknown): OutcomeTone {
  if (typeof outcome !== "string") return "neutral";
  return OUTCOME_LABELS[outcome.toUpperCase()]?.tone ?? "neutral";
}

export function sentimentLabel(sentiment: unknown): string | null {
  switch (sentiment) {
    case "POSITIVE":
      return "Positive";
    case "NEUTRAL":
      return "Neutral";
    case "FRUSTRATED":
      return "Frustrated";
    default:
      return null;
  }
}

// The extractor opens every summary with a machine line such as "Inbound call (45s, te) -> RESOLVED_ENQUIRY."
// (apps/voice-orchestrator/agents/post_call.py). The page already shows those facts, so only the rest is kept.
export function readableSummary(summary: unknown): string | null {
  if (typeof summary !== "string") return null;
  const rest = summary
    .replace(/^\S+ call \([^)]*\) -> [A-Z_]+\.\s*/, "")
    .trim();
  return rest || null;
}

/** Plain names for the knowledge readiness checks the gateway reports. */
export const READINESS_LABELS: Record<string, string> = {
  active_knowledge: "Knowledge saved and live",
  services_and_prices: "Services with prices",
  business_address: "Address with PIN code",
  operating_hours: "Opening hours",
  business_overview: "Why callers should choose you",
  active_offers: "At least one offer",
  policies: "Answers to common questions",
};

export function readinessLabel(id: string): string {
  return READINESS_LABELS[id] ?? humanizeStatus(id.toUpperCase());
}

/** Where a lead stands in the calling queue, in the owner's words. */
export const LEAD_STATUS: Record<
  string,
  { label: string; tone?: "ok" | "warn" | "bad" }
> = {
  PENDING: { label: "Waiting to call" },
  DIALLED: { label: "Calling" },
  ANSWERED: { label: "Answered", tone: "ok" },
  NOT_ANSWERED: { label: "No answer", tone: "warn" },
  FAILED: { label: "Call failed", tone: "bad" },
  COMPLIANCE_BLOCKED: { label: "Blocked by compliance", tone: "bad" },
};

export function leadStatus(status: string): {
  label: string;
  tone?: "ok" | "warn" | "bad";
} {
  return LEAD_STATUS[status] ?? { label: humanizeStatus(status) };
}
