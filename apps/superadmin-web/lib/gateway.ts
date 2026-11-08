const DEFAULT_GATEWAY_URL = "http://localhost:8000";
const PROBE_TIMEOUT_MS = 1500;

export interface GatewayProbeResult {
  reachable: boolean;
  httpStatus: number | null;
  latencyMs: number;
  detail: string;
}

export function gatewayBaseUrl(): string {
  const configured = process.env.API_GATEWAY_URL?.trim();
  return (configured ? configured : DEFAULT_GATEWAY_URL).replace(/\/+$/, "");
}

/** Sends a real request to the gateway's liveness endpoint and reports what happened. */
export async function probeGateway(
  fetchImpl: typeof fetch = fetch,
  timeoutMs: number = PROBE_TIMEOUT_MS,
): Promise<GatewayProbeResult> {
  const started = performance.now();
  const elapsed = () => Math.round(performance.now() - started);
  try {
    const response = await fetchImpl(`${gatewayBaseUrl()}/healthz`, {
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (!response.ok) {
      return {
        reachable: false,
        httpStatus: response.status,
        latencyMs: elapsed(),
        detail: `gateway answered with HTTP ${response.status}`,
      };
    }
    return {
      reachable: true,
      httpStatus: response.status,
      latencyMs: elapsed(),
      detail: "gateway answered /healthz",
    };
  } catch (error) {
    return { reachable: false, httpStatus: null, latencyMs: elapsed(), detail: describeFailure(error, timeoutMs) };
  }
}

function describeFailure(error: unknown, timeoutMs: number): string {
  if (error instanceof Error) {
    if (error.name === "TimeoutError" || error.name === "AbortError") {
      return `no response within ${timeoutMs} ms`;
    }
    const code = (error.cause as { code?: unknown } | undefined)?.code;
    if (typeof code === "string") {
      return `connection failed (${code})`;
    }
  }
  return "connection failed";
}
