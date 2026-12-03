import { NextResponse } from "next/server";

import { gatewayBaseUrl } from "@/lib/gateway";
import { getCustomerToken } from "@/lib/session";

export async function POST(request: Request): Promise<Response> {
  const token = await getCustomerToken();
  if (!token) {
    return NextResponse.json({ error: "Not signed in to the business portal." }, { status: 401 });
  }
  const body = await request.text();
  try {
    const response = await fetch(`${gatewayBaseUrl()}/customer/v1/integrations/test-trigger`, {
      method: "POST",
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body,
      signal: AbortSignal.timeout(15000),
    });
    const parsed = (await response.json().catch(() => null)) as Record<string, unknown> | null;
    if (!response.ok) {
      return NextResponse.json(
        { error: (parsed?.detail as string) ?? `Trigger test failed (HTTP ${response.status})` },
        { status: response.status },
      );
    }
    return NextResponse.json(parsed ?? {});
  } catch {
    return NextResponse.json({ error: "Cannot reach API gateway to test lead trigger." }, { status: 502 });
  }
}
