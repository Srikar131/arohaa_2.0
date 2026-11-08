import { NextResponse } from "next/server";

import { appEnvironment } from "@/lib/environment";

export const dynamic = "force-dynamic";

export function GET() {
  return NextResponse.json(
    { status: "ok", service: "customer-web", environment: appEnvironment() },
    { headers: { "Cache-Control": "no-store" } },
  );
}
