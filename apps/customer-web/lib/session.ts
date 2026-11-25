import { cookies } from "next/headers";

export const CUSTOMER_TOKEN_COOKIE = "arohha_customer_token";
export const CUSTOMER_TENANT_COOKIE = "arohha_customer_tenant";

export async function getCustomerToken(): Promise<string | null> {
  const jar = await cookies();
  const value = jar.get(CUSTOMER_TOKEN_COOKIE)?.value?.trim();
  return value ? value : null;
}

export async function getCustomerTenantId(): Promise<string | null> {
  const jar = await cookies();
  const value = jar.get(CUSTOMER_TENANT_COOKIE)?.value?.trim();
  return value ? value : null;
}

export async function setCustomerSession(token: string, tenantId: string): Promise<void> {
  const jar = await cookies();
  const isProd = process.env.NODE_ENV === "production";
  const opts = {
    httpOnly: true,
    sameSite: "lax" as const,
    secure: isProd,
    path: "/",
    maxAge: 8 * 3600,
  };
  jar.set(CUSTOMER_TOKEN_COOKIE, token, opts);
  jar.set(CUSTOMER_TENANT_COOKIE, tenantId, opts);
}

export async function clearCustomerSession(): Promise<void> {
  const jar = await cookies();
  jar.delete(CUSTOMER_TOKEN_COOKIE);
  jar.delete(CUSTOMER_TENANT_COOKIE);
}
