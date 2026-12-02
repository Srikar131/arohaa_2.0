import { NextResponse } from "next/server";

import { gatewayBaseUrl } from "@/lib/gateway";
import { getCustomerToken } from "@/lib/session";

export async function POST(request: Request): Promise<Response> {
  const token = await getCustomerToken();
  if (!token) {
    return NextResponse.json({ detail: "Not signed in to the business portal." }, { status: 401 });
  }
  const body = await request.text();
  try {
    const response = await fetch(`${gatewayBaseUrl()}/customer/v1/playground/call-owner`, {
      method: "POST",
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: body || "{}",
      signal: AbortSignal.timeout(30000),
    });
    const text = await response.text();
    return new Response(text, {
      status: response.status,
      headers: {
        "Content-Type": response.headers.get("content-type") ?? "application/json",
        "Cache-Control": "no-store",
      },
    });
  } catch {
    return NextResponse.json({ detail: "Cannot reach API gateway for phone test call." }, { status: 502 });
  }
}
