import { NextResponse } from "next/server";

import { gatewayBaseUrl } from "@/lib/gateway";
import { setCustomerSession } from "@/lib/session";

export async function POST(request: Request): Promise<Response> {
  let token = "";
  let tenantId = "";
  const ct = request.headers.get("content-type") ?? "";
  if (ct.includes("application/json")) {
    const parsed = (await request.json().catch(() => null)) as {
      access_token?: string;
      tenant_id?: string;
    } | null;
    token = String(parsed?.access_token ?? "").trim();
    tenantId = String(parsed?.tenant_id ?? "").trim();
  } else {
    const form = await request.formData().catch(() => null);
    token = String(form?.get("access_token") ?? "").trim();
    tenantId = String(form?.get("tenant_id") ?? "").trim();
  }

  if (!token || !tenantId) {
    return NextResponse.redirect(new URL("/login", request.url), 303);
  }

  try {
    const verify = await fetch(`${gatewayBaseUrl()}/customer/v1/auth/me`, {
      cache: "no-store",
      headers: { Authorization: `Bearer ${token}` },
      signal: AbortSignal.timeout(5000),
    });
    if (!verify.ok) {
      return NextResponse.redirect(new URL("/login", request.url), 303);
    }
  } catch {
    return NextResponse.redirect(new URL("/login", request.url), 303);
  }

  await setCustomerSession(token, tenantId);
  return NextResponse.redirect(new URL("/portal", request.url), 303);
}
