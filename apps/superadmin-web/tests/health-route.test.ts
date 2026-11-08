import { afterEach, describe, expect, it, vi } from "vitest";

import { GET } from "@/app/api/health/route";

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("GET /api/health", () => {
  it("reports the service as healthy in the configured environment", async () => {
    vi.stubEnv("APP_ENV", "staging");

    const response = GET();

    expect(response.status).toBe(200);
    expect(response.headers.get("cache-control")).toBe("no-store");
    await expect(response.json()).resolves.toEqual({
      status: "ok",
      service: "superadmin-web",
      environment: "staging",
    });
  });

  it("defaults the environment to development", async () => {
    vi.stubEnv("APP_ENV", "");

    await expect(GET().json()).resolves.toMatchObject({ environment: "development" });
  });
});
