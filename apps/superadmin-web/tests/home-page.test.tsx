import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import HomePage from "@/app/page";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("home page", () => {
  it("shows the app name, environment and a reachable gateway from a real request", async () => {
    vi.stubEnv("APP_ENV", "development");
    vi.stubEnv("API_GATEWAY_URL", "http://gateway.test:8000");
    const fetchMock = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const html = renderToStaticMarkup(await HomePage());

    expect(fetchMock).toHaveBeenCalledOnce();
    expect(fetchMock.mock.calls[0]?.[0 as never]).toBe("http://gateway.test:8000/healthz");
    expect(html).toContain("Arohha Superadmin Web");
    expect(html).toContain("development");
    expect(html).toContain("Reachable");
    expect(html).not.toContain("Not reachable");
  });

  it("says so when the gateway cannot be reached", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("fetch failed", { cause: { code: "ECONNREFUSED" } });
      }),
    );

    const html = renderToStaticMarkup(await HomePage());

    expect(html).toContain("Not reachable");
    expect(html).toContain("ECONNREFUSED");
  });
});
