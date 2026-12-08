import { NextResponse } from "next/server";

import { listLeads, type LeadItem } from "@/lib/customer-api";
import { getCustomerToken } from "@/lib/session";

export const dynamic = "force-dynamic";

const QUALIFIED_OUTCOMES = new Set([
  "QUALIFIED_HOT",
  "APPOINTMENT_BOOKED",
  "CALLBACK_SCHEDULED",
  "QUALIFIED_WARM",
]);

function matchesLeadFilter(lead: LeadItem, filter: string): boolean {
  const outcome = (lead.outcome ?? "").toUpperCase();
  switch (filter) {
    case "qualified":
      return QUALIFIED_OUTCOMES.has(outcome);
    case "hot":
      return outcome === "QUALIFIED_HOT" || outcome === "APPOINTMENT_BOOKED";
    case "callback":
      return outcome === "CALLBACK_SCHEDULED";
    case "warm":
      return outcome === "QUALIFIED_WARM";
    case "queued":
      return lead.status === "PENDING" || lead.status === "DIALLED";
    default:
      return true;
  }
}

function csvCell(value: unknown): string {
  const raw = value === null || value === undefined ? "" : String(value);
  const safe = raw.replace(/\r?\n/g, " ");
  if (/[",]/.test(safe)) {
    return `"${safe.replace(/"/g, '""')}"`;
  }
  return safe;
}

export async function GET(request: Request): Promise<NextResponse> {
  const token = await getCustomerToken();
  if (!token) {
    return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  }
  const url = new URL(request.url);
  const filter = (url.searchParams.get("filter") ?? "all").toLowerCase();
  const leads = (await listLeads()).filter((lead) => matchesLeadFilter(lead, filter));

  const header =
    "name,phone,source,direction,status,outcome,qualification_score,sentiment,next_action,summary,note,duration_seconds,created_at";
  const rows = leads.map((l) =>
    [
      l.customer_name ?? "",
      l.phone_e164,
      l.source ?? "portal",
      l.direction ?? "OUTBOUND",
      l.status,
      l.outcome ?? "",
      l.qualification_score ?? "",
      l.sentiment ?? "",
      l.next_action ?? "",
      l.summary_en ?? "",
      l.note ?? "",
      l.duration_seconds ?? 0,
      l.created_at,
    ]
      .map(csvCell)
      .join(","),
  );

  return new NextResponse([header, ...rows].join("\n"), {
    status: 200,
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": `attachment; filename="arohha-leads-${filter}.csv"`,
    },
  });
}
