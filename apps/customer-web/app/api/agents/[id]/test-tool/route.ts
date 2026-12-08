import { NextResponse } from "next/server";

import { gatewayBaseUrl } from "@/lib/gateway";
import { getCustomerToken } from "@/lib/session";

export async function POST(
  request: Request,
  context: { params: Promise<{ id: string }> },
): Promise<Response> {
  const token = await getCustomerToken();
  if (!token) {
    return NextResponse.json(
      { error: "Not signed in to the business portal." },
      { status: 401 },
    );
  }
  const { id } = await context.params;
  const body = await request.text();
  try {
    const response = await fetch(
      `${gatewayBaseUrl()}/customer/v1/agents/${encodeURIComponent(id)}/test-tool`,
      {
        method: "POST",
        cache: "no-store",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body,
        signal: AbortSignal.timeout(10000),
      },
    );
    const data = (await response.json().catch(() => null)) as Record<
      string,
      unknown
    > | null;
    if (!response.ok) {
      // FastAPI validation errors arrive as a list of { msg } objects; flatten them into one readable line.
      const detail = data?.detail;
      const message =
        typeof detail === "string"
          ? detail
          : Array.isArray(detail)
            ? detail
                .map((d) =>
                  d && typeof d === "object" && "msg" in d
                    ? String((d as { msg: unknown }).msg)
                    : "",
                )
                .filter(Boolean)
                .join("; ")
            : "";
      return NextResponse.json(
        {
          error: message || `The test could not run (HTTP ${response.status}).`,
        },
        { status: response.status },
      );
    }
    return NextResponse.json(data ?? { ok: true });
  } catch {
    return NextResponse.json(
      {
        error:
          "Arohha could not run the test right now. Try again in a minute.",
      },
      { status: 502 },
    );
  }
}
