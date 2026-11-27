import { NextResponse } from "next/server";

import { BackendError, gatewayFetch } from "@/lib/backend";

export async function GET(
  _request: Request,
  context: { params: Promise<{ slug: string }> },
) {
  const { slug } = await context.params;
  try {
    const response = await gatewayFetch(`/tenants/${encodeURIComponent(slug)}/agents`);
    const body = await response.json().catch(() => ({ agents: [] }));
    return NextResponse.json(body, { status: response.status });
  } catch (error) {
    const message = error instanceof BackendError ? error.message : "Failed to load tenant agents.";
    return NextResponse.json({ error: message, agents: [] }, { status: 502 });
  }
}
