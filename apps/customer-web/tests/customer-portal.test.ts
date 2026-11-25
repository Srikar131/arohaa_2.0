import { afterEach, describe, expect, it, vi } from "vitest";

import { CustomerApiError, customerFetch, exchangeApiKey } from "@/lib/customer-api";
import { formatDuration, formatRupeesFromPaise, statusTone } from "@/lib/format";

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("customer portal helpers & API client", () => {
  it("formats whole paise in INR and call durations cleanly", () => {
    expect(formatRupeesFromPaise(600)).toBe("₹6.00");
    expect(formatRupeesFromPaise(12550)).toBe("₹125.50");
    expect(formatDuration(125)).toBe("2m 5s");
    expect(statusTone("COMPLETED_RESOLVED")).toBe("ok");
    expect(statusTone("ESCALATED_NEEDS_YOU")).toBe("warn");
    expect(statusTone("FAILED")).toBe("bad");
  });

  it("exchanges API keys and sends tenant bearer auth strictly to /customer/v1", async () => {
    vi.stubEnv("API_GATEWAY_URL", "http://gateway.test:8000");
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify({ access_token: "jwt_tok_1", tenant_id: "t-1" }), {
          status: 200,
        }),
    );

    const session = await exchangeApiKey("arohha_live_demo", fetchMock as unknown as typeof fetch);
    expect(session.access_token).toBe("jwt_tok_1");
    expect(fetchMock.mock.calls[0]?.[0 as never]).toBe("http://gateway.test:8000/customer/v1/auth/session");

    let capturedUrl = "";
    let capturedHeaders: Record<string, string> = {};
    const roiFetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      capturedUrl = String(url);
      capturedHeaders = (init?.headers ?? {}) as Record<string, string>;
      return new Response(JSON.stringify({ total: 5 }), { status: 200 });
    });
    await customerFetch(
      "/roi?days=30",
      {},
      { token: "jwt_tok_1", fetchImpl: roiFetch as unknown as typeof fetch },
    );
    expect(capturedUrl).toBe("http://gateway.test:8000/customer/v1/roi?days=30");
    expect(capturedHeaders.Authorization).toBe("Bearer jwt_tok_1");
  });

  it("throws CustomerApiError on unauthenticated calls", async () => {
    vi.stubEnv("API_GATEWAY_URL", "http://gateway.test:8000");
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ detail: "expired" }), { status: 401 }));
    await expect(
      customerFetch("/roi", {}, { token: "bad", fetchImpl: fetchMock as unknown as typeof fetch }),
    ).rejects.toBeInstanceOf(CustomerApiError);
  });
});
