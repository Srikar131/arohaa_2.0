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
    const response = await fetch(`${gatewayBaseUrl()}/customer/v1/voice/preview`, {
      method: "POST",
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body,
      signal: AbortSignal.timeout(25000),
    });
    if (!response.ok) {
      const parsed = (await response.json().catch(() => null)) as { detail?: string } | null;
      return NextResponse.json(
        { error: parsed?.detail ?? `Voice preview failed (HTTP ${response.status})` },
        { status: response.status },
      );
    }
    const audioHeaders = new Headers({
      "Content-Type": response.headers.get("content-type") ?? "audio/wav",
      "Cache-Control": "no-store",
    });
    for (const key of ["x-first-audio-ms", "x-total-ms", "x-audio-seconds"]) {
      const val = response.headers.get(key);
      if (val) audioHeaders.set(key, val);
    }
    return new Response(response.body, { status: 200, headers: audioHeaders });
  } catch {
    return NextResponse.json({ error: "Cannot reach API gateway for voice preview." }, { status: 502 });
  }
}
