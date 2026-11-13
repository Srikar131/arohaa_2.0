/** Passes a browser request on to the voice worker and its answer back, errors included. */
import { NextResponse } from "next/server";

import { BackendError, workerFetch } from "@/lib/backend";

const PASSED_HEADERS = [
  "content-type",
  "x-connect-ms",
  "x-first-audio-ms",
  "x-total-ms",
  "x-audio-seconds",
  "x-characters",
];

export async function relayToWorker(path: string, request?: Request, timeoutMs?: number): Promise<Response> {
  try {
    const response = await workerFetch(
      path,
      request
        ? { method: "POST", headers: { "content-type": "application/json" }, body: await request.text() }
        : {},
      timeoutMs,
    );
    const headers = new Headers({ "Cache-Control": "no-store" });
    for (const name of PASSED_HEADERS) {
      const value = response.headers.get(name);
      if (value !== null) headers.set(name, value);
    }
    return new Response(response.body, { status: response.status, headers });
  } catch (error) {
    const message = error instanceof BackendError ? error.message : "The voice worker cannot be reached.";
    return NextResponse.json({ error: message }, { status: 502 });
  }
}
