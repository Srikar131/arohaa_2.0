import { NextResponse } from "next/server";

import { gatewayBaseUrl } from "@/lib/gateway";
import { setCustomerSession } from "@/lib/session";

function trustedSuperadminOrigins(): Set<string> {
  const configured = process.env.SUPERADMIN_WEB_URL?.trim() || "http://localhost:3001";
  const origins = new Set<string>();
  for (const candidate of configured.split(",")) {
    const trimmed = candidate.trim();
    if (!trimmed) continue;
    try {
      origins.add(new URL(trimmed).origin);
    } catch {
      // ignore invalid entries
    }
  }
  return origins;
}

export async function POST(request: Request): Promise<Response> {
  const reqOrigin = request.headers.get("origin")?.trim() ?? "";
  const allowedOrigins = trustedSuperadminOrigins();
  let sameOrigin = "";
  try {
    sameOrigin = new URL(request.url).origin;
  } catch {
    sameOrigin = "";
  }
  if (!reqOrigin || (!allowedOrigins.has(reqOrigin) && reqOrigin !== sameOrigin)) {
    return NextResponse.json({ error: "Untrusted impersonation origin." }, { status: 403 });
  }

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

  let verifiedTenantId = "";
  try {
    const verify = await fetch(`${gatewayBaseUrl()}/customer/v1/auth/me`, {
      cache: "no-store",
      headers: { Authorization: `Bearer ${token}` },
      signal: AbortSignal.timeout(5000),
    });
    if (!verify.ok) {
      return NextResponse.redirect(new URL("/login", request.url), 303);
    }
    const me = (await verify.json().catch(() => null)) as { tenant_id?: string } | null;
    verifiedTenantId = String(me?.tenant_id ?? "").trim();
  } catch {
    return NextResponse.redirect(new URL("/login", request.url), 303);
  }

  if (!verifiedTenantId || verifiedTenantId !== tenantId) {
    return NextResponse.redirect(new URL("/login", request.url), 303);
  }

  await setCustomerSession(token, verifiedTenantId);
  return NextResponse.redirect(new URL("/portal", request.url), 303);
}
