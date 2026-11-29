import crypto from "node:crypto";

export const GOOGLE_OAUTH_STATE_COOKIE = "arohha_google_state";
export const GOOGLE_PENDING_COOKIE = "arohha_google_pending";

export interface GoogleUserProfile {
  email: string;
  fullName: string;
  sub: string;
  picture?: string;
}

interface PendingPayload extends GoogleUserProfile {
  exp: number;
}

function signingSecret(): string {
  return process.env.CUSTOMER_SESSION_SECRET?.trim() || "";
}

export function isGoogleOAuthConfigured(): boolean {
  return Boolean(
    process.env.GOOGLE_CLIENT_ID?.trim() &&
      process.env.GOOGLE_CLIENT_SECRET?.trim() &&
      signingSecret(),
  );
}

export function googleRedirectUri(origin: string): string {
  const explicit = process.env.GOOGLE_REDIRECT_URI?.trim();
  if (explicit) return explicit;
  return `${origin.replace(/\/+$/, "")}/api/auth/google/callback`;
}

export function requestOrigin(request: Request): string {
  const configured =
    process.env.PUBLIC_CUSTOMER_ORIGIN?.trim() || process.env.NEXT_PUBLIC_APP_URL?.trim();
  if (configured) {
    try {
      return new URL(configured).origin;
    } catch {
      // fall through to request origin
    }
  }
  const url = new URL(request.url);
  if (process.env.TRUST_PROXY_HEADERS === "true") {
    const proto = request.headers.get("x-forwarded-proto")?.split(",")[0]?.trim() || url.protocol.replace(":", "");
    const host = request.headers.get("x-forwarded-host")?.split(",")[0]?.trim() || request.headers.get("host") || url.host;
    return `${proto}://${host}`;
  }
  return url.origin;
}

export function signValue(payload: string): string {
  const secret = signingSecret();
  if (!secret) throw new Error("CUSTOMER_SESSION_SECRET is not configured.");
  const body = Buffer.from(payload, "utf-8").toString("base64url");
  const sig = crypto.createHmac("sha256", secret).update(body).digest("base64url");
  return `${body}.${sig}`;
}

export function verifySignedValue(token: string | undefined | null): string | null {
  if (!token || !token.includes(".")) return null;
  const secret = signingSecret();
  if (!secret) return null;
  const [body, sig] = token.split(".", 2);
  if (!body || !sig) return null;
  const expected = crypto.createHmac("sha256", secret).update(body).digest("base64url");
  const a = Buffer.from(sig, "utf-8");
  const b = Buffer.from(expected, "utf-8");
  if (a.length !== b.length || !crypto.timingSafeEqual(a, b)) {
    return null;
  }
  return Buffer.from(body, "base64url").toString("utf-8");
}

export function encodeGooglePendingCookie(profile: GoogleUserProfile): string {
  const payload: PendingPayload = {
    ...profile,
    exp: Date.now() + 15 * 60 * 1000,
  };
  return signValue(JSON.stringify(payload));
}

export function decodeGooglePendingCookie(token: string | undefined | null): GoogleUserProfile | null {
  const raw = verifySignedValue(token);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as PendingPayload;
    if (!parsed.email || !parsed.sub || !parsed.exp || Date.now() > parsed.exp) return null;
    return {
      email: parsed.email,
      fullName: parsed.fullName || "",
      sub: parsed.sub,
      picture: parsed.picture,
    };
  } catch {
    return null;
  }
}

export function buildGoogleAuthUrl(params: { state: string; redirectUri: string }): string {
  const clientId = process.env.GOOGLE_CLIENT_ID?.trim() || "";
  const url = new URL("https://accounts.google.com/o/oauth2/v2/auth");
  url.searchParams.set("client_id", clientId);
  url.searchParams.set("redirect_uri", params.redirectUri);
  url.searchParams.set("response_type", "code");
  url.searchParams.set("scope", "openid email profile");
  url.searchParams.set("state", params.state);
  url.searchParams.set("prompt", "select_account");
  return url.toString();
}

export async function exchangeGoogleCodeForProfile(params: {
  code: string;
  redirectUri: string;
}): Promise<GoogleUserProfile> {
  const clientId = process.env.GOOGLE_CLIENT_ID?.trim() || "";
  const clientSecret = process.env.GOOGLE_CLIENT_SECRET?.trim() || "";
  if (!clientId || !clientSecret) {
    throw new Error("Google OAuth client credentials are not configured.");
  }

  const tokenRes = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST",
    cache: "no-store",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      code: params.code,
      client_id: clientId,
      client_secret: clientSecret,
      redirect_uri: params.redirectUri,
      grant_type: "authorization_code",
    }),
    signal: AbortSignal.timeout(10000),
  });
  if (!tokenRes.ok) {
    throw new Error(`Google token exchange failed (HTTP ${tokenRes.status}).`);
  }
  const tokenBody = (await tokenRes.json()) as { access_token?: string };
  if (!tokenBody.access_token) {
    throw new Error("Google did not return an access token.");
  }

  const infoRes = await fetch("https://openidconnect.googleapis.com/v1/userinfo", {
    cache: "no-store",
    headers: { Authorization: `Bearer ${tokenBody.access_token}` },
    signal: AbortSignal.timeout(10000),
  });
  if (!infoRes.ok) {
    throw new Error(`Google profile lookup failed (HTTP ${infoRes.status}).`);
  }
  const info = (await infoRes.json()) as {
    sub?: string;
    email?: string;
    email_verified?: boolean;
    name?: string;
    picture?: string;
  };
  if (!info.email || info.email_verified !== true) {
    throw new Error("Your Google account must have a verified email address.");
  }
  return {
    email: info.email.trim().toLowerCase(),
    fullName: (info.name || info.email.split("@")[0] || "").trim(),
    sub: info.sub || "",
    picture: info.picture,
  };
}
