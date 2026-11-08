import { afterEach, describe, expect, it, vi } from "vitest";

import { gatewayBaseUrl, probeGateway } from "@/lib/gateway";

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("gatewayBaseUrl", () => {
  it("defaults to the local gateway", () => {
    vi.stubEnv("API_GATEWAY_URL", "");
    expect(gatewayBaseUrl()).toBe("http://localhost:8000");
  });

  it("uses API_GATEWAY_URL and removes a trailing slash", () => {
    vi.stubEnv("API_GATEWAY_URL", "http://api-gateway:8000/");
    expect(gatewayBaseUrl()).toBe("http://api-gateway:8000");
  });
});

describe("probeGateway", () => {
  it("requests the liveness endpoint with no caching and a timeout", async () => {
    vi.stubEnv("API_GATEWAY_URL", "http://gateway.test:8000");
    const fetchImpl = vi.fn(async () => new Response("{}", { status: 200 }));

    const result = await probeGateway(fetchImpl as typeof fetch);

    expect(fetchImpl).toHaveBeenCalledOnce();
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://gateway.test:8000/healthz");
    expect(init.cache).toBe("no-store");
    expect(init.signal).toBeInstanceOf(AbortSignal);
    expect(result).toMatchObject({ reachable: true, httpStatus: 200 });
  });

  it("reports an unhealthy answer as not reachable", async () => {
    const fetchImpl = vi.fn(async () => new Response("down", { status: 503 }));

    const result = await probeGateway(fetchImpl as typeof fetch);

    expect(result).toMatchObject({ reachable: false, httpStatus: 503 });
    expect(result.detail).toContain("503");
  });

  it("reports a refused connection with its error code", async () => {
    const failure = new TypeError("fetch failed", { cause: { code: "ECONNREFUSED" } });
    const fetchImpl = vi.fn(async () => {
      throw failure;
    });

    const result = await probeGateway(fetchImpl as typeof fetch);

    expect(result).toMatchObject({ reachable: false, httpStatus: null });
    expect(result.detail).toBe("connection failed (ECONNREFUSED)");
  });

  it("reports a timeout", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new DOMException("The operation timed out.", "TimeoutError");
    });

    const result = await probeGateway(fetchImpl as typeof fetch, 25);

    expect(result).toMatchObject({ reachable: false, httpStatus: null });
    expect(result.detail).toBe("no response within 25 ms");
  });

  it("does not put the gateway URL in failure details", async () => {
    vi.stubEnv("API_GATEWAY_URL", "http://internal-host.example:8000");
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("fetch failed");
    });

    const result = await probeGateway(fetchImpl as typeof fetch);

    expect(result.detail).not.toContain("internal-host");
  });
});
