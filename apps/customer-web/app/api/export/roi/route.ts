import { NextResponse } from "next/server";

import { getRoiReport } from "@/lib/customer-api";
import { getCustomerToken } from "@/lib/session";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<NextResponse> {
  const token = await getCustomerToken();
  if (!token) {
    return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  }
  const url = new URL(request.url);
  const days = Math.max(1, Math.min(365, Number(url.searchParams.get("days")) || 30));
  const report = await getRoiReport(days);

  const lines = [
    "day,calls,resolved,spend_inr",
    ...report.daily_series.map(
      (row) => `${row.day},${row.calls},${row.resolved},${(row.spend_paise / 100).toFixed(2)}`,
    ),
  ];
  return new NextResponse(lines.join("\n"), {
    status: 200,
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": `attachment; filename="arohha-roi-${days}d.csv"`,
    },
  });
}
