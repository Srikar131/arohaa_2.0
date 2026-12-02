import { NextResponse } from "next/server";

import { gatewayBaseUrl } from "@/lib/gateway";
import { getCustomerToken } from "@/lib/session";

const PASSED_HEADERS = [
  "content-type",
  "content-length",
  "content-range",
  "accept-ranges",
  "last-modified",
  "etag",
];

/** Stream a tenant's call recording through the customer portal with byte-range seeking support. */
export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const token = await getCustomerToken();
  if (!token) {
    return NextResponse.json({ error: "Not signed in to the business portal." }, { status: 401 });
  }
  const { id } = await params;
  const range = request.headers.get("range");
  try {
    const response = await fetch(`${gatewayBaseUrl()}/customer/v1/calls/${encodeURIComponent(id)}/recording`, {
      cache: "no-store",
      redirect: "error",
      headers: {
        Authorization: `Bearer ${token}`,
        ...(range ? { Range: range } : {}),
      },
      signal: AbortSignal.timeout(30000),
    });
    if (!response.ok && response.status !== 206) {
      return NextResponse.json({ error: "This call has no recording." }, { status: response.status });
    }
    const headers = new Headers({ "Cache-Control": "private, max-age=3600" });
    for (const name of PASSED_HEADERS) {
      const value = response.headers.get(name);
      if (value !== null) headers.set(name, value);
    }
    return new Response(response.body, { status: response.status, headers });
  } catch {
    return NextResponse.json({ error: "The recording could not be loaded." }, { status: 502 });
  }
}
