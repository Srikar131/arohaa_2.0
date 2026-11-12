import { NextResponse } from "next/server";

import { BackendError, gatewayFetch } from "@/lib/backend";

const PASSED_HEADERS = ["content-type", "content-length", "content-range", "accept-ranges", "last-modified", "etag"];

/** Streams a call's recording from the gateway, range requests included, so the player can seek. */
export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const range = request.headers.get("range");
  try {
    const response = await gatewayFetch(
      `/calls/${encodeURIComponent(id)}/recording`,
      range ? { headers: { Range: range } } : {},
      30000,
    );
    if (!response.ok && response.status !== 206) {
      return NextResponse.json({ error: "This call has no recording." }, { status: response.status });
    }
    const headers = new Headers({ "Cache-Control": "private, max-age=3600" });
    for (const name of PASSED_HEADERS) {
      const value = response.headers.get(name);
      if (value !== null) headers.set(name, value);
    }
    return new Response(response.body, { status: response.status, headers });
  } catch (error) {
    const message = error instanceof BackendError ? error.message : "The recording could not be loaded.";
    return NextResponse.json({ error: message }, { status: 502 });
  }
}
