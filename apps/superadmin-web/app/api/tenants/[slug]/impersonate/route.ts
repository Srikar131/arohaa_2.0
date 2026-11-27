import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { BackendError, impersonateTenant } from "@/lib/backend";
import { SESSION_COOKIE, sessionIsValid } from "@/lib/session";

function escapeHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

export async function POST(
  _request: Request,
  context: { params: Promise<{ slug: string }> },
): Promise<Response> {
  const jar = await cookies();
  if (!(await sessionIsValid(jar.get(SESSION_COOKIE)?.value))) {
    return NextResponse.json({ error: "Operator sign-in required." }, { status: 401 });
  }
  const { slug: id } = await context.params;
  try {
    const issued = await impersonateTenant(id);
    const customerUrl = (process.env.CUSTOMER_WEB_URL?.trim() || "http://localhost:3000").replace(
      /\/+$/,
      "",
    );
    const target = `${customerUrl}/api/auth/impersonate`;
    const html = `<!doctype html>
<html>
  <head><meta charset="utf-8" /><title>Opening Business Workspace…</title></head>
  <body>
    <p>Opening workspace for ${escapeHtml(issued.slug)}…</p>
    <form id="imp" method="POST" action="${escapeHtml(target)}">
      <input type="hidden" name="access_token" value="${escapeHtml(issued.access_token)}" />
      <input type="hidden" name="tenant_id" value="${escapeHtml(issued.tenant_id)}" />
    </form>
    <script>document.getElementById("imp").submit();</script>
  </body>
</html>`;
    return new Response(html, {
      status: 200,
      headers: {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store",
      },
    });
  } catch (err) {
    const status = err instanceof BackendError && err.status ? err.status : 500;
    const message = err instanceof Error ? err.message : "Could not open tenant workspace.";
    return NextResponse.json({ error: message }, { status });
  }
}
