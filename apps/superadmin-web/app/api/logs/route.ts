import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { BackendError, getSystemLogs } from "@/lib/backend";
import { SESSION_COOKIE, sessionIsValid } from "@/lib/session";

export async function GET(request: Request): Promise<Response> {
  const jar = await cookies();
  if (!(await sessionIsValid(jar.get(SESSION_COOKIE)?.value))) {
    return NextResponse.json({ error: "Operator sign-in required." }, { status: 401 });
  }
  const url = new URL(request.url);
  const rawLimit = Number(url.searchParams.get("limit") ?? "200");
  const limit = Number.isFinite(rawLimit) ? Math.max(10, Math.min(500, Math.round(rawLimit))) : 200;
  const source = url.searchParams.get("source") ?? undefined;
  const level = url.searchParams.get("level") ?? undefined;
  try {
    const data = await getSystemLogs({ limit, source, level });
    return NextResponse.json(data, { headers: { "Cache-Control": "no-store" } });
  } catch (err) {
    const status = err instanceof BackendError && err.status ? err.status : 502;
    const message = err instanceof Error ? err.message : "Could not load live logs.";
    return NextResponse.json({ error: message }, { status });
  }
}
