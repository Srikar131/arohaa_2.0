export type BadgeTone = "ok" | "warn" | "bad" | "neutral";

export function formatRupeesFromPaise(paise: number | null | undefined): string {
  const safe = typeof paise === "number" && Number.isFinite(paise) ? paise : 0;
  const rupees = safe / 100;
  return `₹${rupees.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function formatDuration(seconds: number | null | undefined): string {
  const safe = typeof seconds === "number" && Number.isFinite(seconds) ? Math.max(0, Math.round(seconds)) : 0;
  const mins = Math.floor(safe / 60);
  const rem = safe % 60;
  return mins > 0 ? `${mins}m ${rem}s` : `${rem}s`;
}

export function formatDateTimeIST(iso: string | null | undefined): string {
  if (!iso) return "—";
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
      return "ok";
    case "ESCALATED_NEEDS_YOU":
    case "MISSED_1601_WA_SENT":
    case "PENDING":
    case "PREFLIGHT_VERIFIED":
    case "DRAFT":
      return "warn";
    case "FAILED":
    case "BLOCKED_BY_COMPLIANCE":
    case "REJECTED_INSUFFICIENT_FUNDS":
    case "ERROR":
    case "SUSPENDED":
      return "bad";
    default:
      return "neutral";
  }
}

export function humanizeStatus(status: string): string {
  return status.toLowerCase().replaceAll("_", " ");
}
