import { NextResponse } from "next/server";

import { BackendError, creditTenantWallet } from "@/lib/backend";

export async function POST(request: Request): Promise<Response> {
  try {
    const body = (await request.json().catch(() => null)) as {
      tenant_id?: unknown;
      amount_inr?: unknown;
    } | null;
    const tenantId = typeof body?.tenant_id === "string" ? body.tenant_id.trim() : "";
    const amountInr = Number(body?.amount_inr);
    const amountPaise = Math.round(amountInr * 100);
    if (!tenantId || !Number.isFinite(amountInr) || amountPaise <= 0) {
      return NextResponse.json({ error: "Provide tenant_id and a positive amount_inr." }, { status: 400 });
    }
    const result = await creditTenantWallet(tenantId, amountPaise);
    return NextResponse.json({ ok: true, ...result });
  } catch (error) {
    const message = error instanceof BackendError ? error.message : "Could not credit tenant wallet.";
    const status = error instanceof BackendError && error.status ? error.status : 502;
    return NextResponse.json({ error: message }, { status });
  }
}
