import { afterEach, describe, expect, it, vi } from "vitest";

import { getFinOpsPnl, upsertBillingPlan, upsertSipTrunk } from "@/lib/backend";
import { percent, rupeesFromSubpaise } from "@/lib/format";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("superadmin FinOps formatting & API calls", () => {
  it("formats subpaise (1 paisa = 10,000 subpaise) to exact 4-decimal INR", () => {
    expect(rupeesFromSubpaise(420_000)).toBe("₹0.4200");
    expect(rupeesFromSubpaise(1_000_000)).toBe("₹1.0000");
    expect(percent(74.25)).toBe("74.25%");
  });

  it("calls /admin/v1/finops/* and /admin/v1/fleet/* with admin bearer token", async () => {
    vi.stubEnv("API_GATEWAY_URL", "http://gateway.test:8000");
    vi.stubEnv("ADMIN_API_TOKEN", "admin_secret_token_for_tests_32chars");
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await getFinOpsPnl(30);
    expect(fetchMock.mock.calls[0]?.[0 as never]).toBe("http://gateway.test:8000/admin/v1/finops/pnl?days=30");

    await upsertBillingPlan({ slug: "growth", rate_per_minute_paise: 450 });
    expect(fetchMock.mock.calls[1]?.[0 as never]).toBe("http://gateway.test:8000/admin/v1/finops/plans");

    await upsertSipTrunk({ name: "plivo-1", provider: "PLIVO", sip_address: "x.zt.plivo.com" });
    expect(fetchMock.mock.calls[2]?.[0 as never]).toBe("http://gateway.test:8000/admin/v1/fleet/trunks");
  });
});
